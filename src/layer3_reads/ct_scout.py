"""Their CT side, for the team that will play T against them: who plays where, who plays forward early and what
happens to him there, who holds the AWP, who dies first, who moves first to a hit, and how the attackers' plants ended.

Read from the roster's CT rounds (adapter.team_ct_rounds: the opponents' T rounds with the roster in `.ct`) and
their CT readings (ctside.read_ct). The rounds of the lineup they played most are read; a stand-in's rounds are
only counted in the footnote (with a stand-in, players move: dem0n played B in 63 of 80 rounds with xfl0ud, 3 of 24
with lauNX). Per player and round:
  position   the majority area (A / Mid / B, the region editor's groups, T-side regions included) and region of his
             living samples in TACTICS_CTSCOUT_POS_SEC, and whether he spent most of it up on the T side; the side of
             the map he plays is the area he holds in TACTICS_CTSCOUT_ANCHOR_SHARE of
             TACTICS_CTSCOUT_MIN_ROUNDS+ rounds. (ctside's settle is not used: grenade damage ends it, so a third of
             the rounds had none.)
  forward    alive on the T side past its entrances (beyond(): staging, mid excluded) before TACTICS_CTSCOUT_FORWARD_SEC:
             when, where most, and
             whether he died there or got a kill there (firearm duels) by the end of the position window
  AWP        he held an AWP in the position window (also counted on the team's own full buys)
  pistol     on their CT pistol rounds, his majority region in TACTICS_CTSCOUT_PISTOL_SEC (before most pistol fights)
  mid duel   his first firearm duel of the round, by the end of the position window, fought in mid (the region
             editor's mid zone), and whether he won it
  dies first the first CT death of the round (the CT tracks' death record), tested against 1 in 5 (one-sided
             exact binomial, Bonferroni over the five): only a rate that passes TACTICS_HABIT_LEAN_P is a read
  adjust     after losing a round on a site (the attackers planted there and won): a player's share on A, on B or up
             on the T side the next round against his other rounds; only changes that pass a false-discovery test
  triggers   per site, the attackers' first show there before the plant (a fight or a grenade landing) and whether
             a CT outside that site's area started rotating toward it within TACTICS_CTSCOUT_TRIGGER_SEC
  your hit   per site the attackers planted on: who was alive on the bombsite at the plant, who rotated to it close
             to the plant and when, and their retakes (how soon, how many, through which door, defused)
  utility    their CT grenades by kind, throw and landing spot, thrower, throw and pop time; early, and after a plant
             per site
  rotations  each rotation (ctside) followed to the site: the regions he passed (rotation_route), his two most
             common ways and the median seconds from leaving his spot to reaching the site's area
  together   rounds where TACTICS_CTSCOUT_TEAM_FORWARD or more of them were forward together, per the attackers'
             buy, and the CTs' record in them against all their rounds with that buy
  first move the first CT rotation toward a site (ctside): mostly a reaction to the hit (it follows the first
             contact in nine rounds of ten on FUT), so "first to the hit", not a pre-set rotation.
Counts otherwise: a CT's spot is a role, not a habit to discover. CT setups as A-Mid-B counts are not shown: 62 full-buy
setups on FUT used 14 different strings, and every CT region falls in one of the three areas (CT spawn reads as A); the
report's setups read who holds which area per player instead (ct_setups.py).
"""
from __future__ import annotations

import math
from collections import Counter

import numpy as np

from src import config
from src.layer2_round.ct_round import CTReading, area, rotation_route, t_side
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import TRound
from src.layer2_round.stats import benjamini_hochberg, binomial_p, design_effect, lift_p, shrunk_icc
from src.layer2_round.tactical_map import SITES

AREAS = (SITES[0], "Mid", SITES[1])
AWP = "AWP"


def ct_scout(rounds: list[TRound], readings: list[CTReading], roster: set[str], geo: Geometry, who) -> dict:
    """The page's CT section: the main lineup's players, the other lineups, plant outcomes, anti-eco pushes."""
    pairs = [(r, c) for r, c in zip(rounds, readings) if r.ct is not None and r.ct.players]
    lineups = Counter(frozenset(r.ct.players) for r, _ in pairs)
    if not lineups:
        return {"rounds": 0}
    main = lineups.most_common(1)[0][0]
    mine = [(r, c) for r, c in pairs if frozenset(r.ct.players) == main]
    return {"rounds": len(pairs), "main": len(mine), "players": _players(mine, roster, geo, who),
            "others": [{"in": sorted(who(p) for p in lu - main), "out": sorted(who(p) for p in main - lu), "n": n}
                       for lu, n in lineups.most_common() if lu != main],
            "plants": _plants(rounds, readings), "push": _push(rounds, readings), "team_forward": _team_forward(mine, geo), "utility": _utility([r for r, _ in mine], geo, who),
            "hits": _hits(mine, geo, who), "adjust": _adjust(mine, geo, who), "triggers": _triggers(mine, geo, who),
            "rules": {"anchor": config.TACTICS_CTSCOUT_ANCHOR_SHARE, "min": config.TACTICS_CTSCOUT_MIN_ROUNDS,
                      "window": list(config.TACTICS_CTSCOUT_POS_SEC), "forward": config.TACTICS_CTSCOUT_FORWARD_SEC,
                      "team_forward": config.TACTICS_CTSCOUT_TEAM_FORWARD,
                      "lean_p": config.TACTICS_HABIT_LEAN_P, "pistol": list(config.TACTICS_CTSCOUT_PISTOL_SEC),
                      "trigger": config.TACTICS_CTSCOUT_TRIGGER_SEC, "up_regions": sorted(beyond(geo.tmap.site_zones())),
                      "entrances": sorted(geo.tmap.site_zones().entry[SITES[0]] | geo.tmap.site_zones().entry[SITES[1]])}}


def _players(mine: list[tuple[TRound, CTReading]], roster: set[str], geo: Geometry, who) -> list[dict]:
    z = geo.tmap.site_zones()
    forward_regions = beyond(z)
    first_dead = Counter(_first_death(r) for r, _ in mine)
    died = [r for r, _ in mine if r.ct.deaths]                  # a round with no CT death has no first CT to die
    deff = _deff(mine)
    first_move = [(c.rotations[0].player, c.rotations[0].t) for _, c in mine if c.rotations]
    out = []
    for p in sorted({p for r, _ in mine for p in r.ct.players}, key=who):
        keyed = [(_demo(r), _position(r, p, geo, forward_regions)) for r, _ in mine]
        pos = [x for _, x in keyed if x is not None]
        areas = Counter(a for a, _, _ in pos)
        top, k = areas.most_common(1)[0] if areas else (None, 0)
        full = [r for r, _ in mine if r.round_type_ct == "full"]
        fwd_keyed = [(_demo(r), _forward(r, p, forward_regions)) for r, _ in mine]
        fwd_at = [[r.key, f["t"]] for (r, _), (_, f) in zip(mine, fwd_keyed) if f is not None]   # for the replay links
        fwd = [x for _, x in fwd_keyed if x is not None]
        dies = first_dead.get(p, 0)
        five = len(mine[0][0].ct.players)
        p_dies = binomial_p(dies, len(died), 1 / five, deff, five)
        moves = [t for q, t in first_move if q == p]
        mid = [d for d in (_first_duel(r, p) for r, _ in mine) if d is not None and d[1] in z.mid]
        routes = [rotation_route(r.ct, rot, geo) for r, c in mine for rot in c.rotations if rot.player == p]
        arrived = [(path, sec) for path, sec in routes if sec is not None]
        out.append({
            "player": who(p), "roster": p in roster, "n": len(mine), "placed": len(pos),
            "areas": {a: areas.get(a, 0) for a in AREAS},
            "anchor": top if len(pos) >= config.TACTICS_CTSCOUT_MIN_ROUNDS
            and k / len(pos) >= config.TACTICS_CTSCOUT_ANCHOR_SHARE else None,
            "up": sum(up for _, _, up in pos), "spots": _top(Counter(reg for _, reg, _ in pos)),
            "xy": _usual_xy([r for (r, _), (_, x) in zip(mine, keyed) if x is not None and x[0] == top], p),
            "demos": len({d for d, x in keyed if x is not None}),
            "anchor_demos": _demos_where([(d, x is not None and x[0] == top) for d, x in keyed if x is not None]),
            "forward_demos": _demos_where([(d, x is not None) for d, x in fwd_keyed]),
            "forward": len(fwd), "forward_at_keys": fwd_at, "forward_t": float(np.median([f["t"] for f in fwd])) if fwd else None,
            "forward_at": _top(Counter(f["region"] for f in fwd)),
            "forward_died": sum(f["died"] for f in fwd), "forward_kills": sum(f["kills"] for f in fwd),
            "awp": sum(_awp(r, p) for r, _ in mine), "full": len(full), "awp_full": sum(_awp(r, p) for r in full),
            "dies_first": dies, "dies_first_of": len(died), "lineup": five, "dies_first_p": round(p_dies, 4),
            "moves_first": len(moves), "moves_first_t": float(np.median(moves)) if moves else None,
            "mid_duels": len(mid), "mid_won": sum(won for _, _, won in mid),
            "rotations": len(routes), "rotations_arrived": len(arrived),
            "rotate_sec": float(np.median([sec for _, sec in arrived])) if arrived else None,
            "rotate_routes": [{"route": k, "k": v} for k, v in Counter(" > ".join(path) for path, _ in arrived).most_common(2)],
            "pistol": _top(Counter(x[1] for x in (_position(r, p, geo, forward_regions, config.TACTICS_CTSCOUT_PISTOL_SEC)
                                                  for r, _ in mine if r.round_type_ct == "pistol") if x is not None))})
    return out


def beyond(z) -> frozenset[str]:
    """The T side past the T entrances (staging and spawn side, mid excluded): a CT in Cave or on A Short holds a
    doorway, a CT in Lamp Room or Mid Donut has taken the Ts' space."""
    return frozenset(t_side(z) - z.entry[SITES[0]] - z.entry[SITES[1]])


def _usual_xy(rounds: list[TRound], p: str) -> list[float] | None:
    """Where he usually stands, in game units: the medoid of his per-round median positions in the position window,
    over the rounds he played his usual area (the dot on the page's map; a real spot he stood at)."""
    meds = []
    for r in rounds:
        xy = r.ct.pos[p][_window(r, p), :2]
        xy = xy[np.isfinite(xy).all(axis=1)]
        if len(xy):
            meds.append(np.median(xy, axis=0))
    if not meds:
        return None
    m = np.array(meds)          # the medoid, not the median: two spots must not average into a wall between them
    return [float(v) for v in m[np.argmin(np.linalg.norm(m[:, None] - m[None], axis=2).sum(axis=1))]]


def _demo(r: TRound) -> str:
    return r.key.rsplit(":", 1)[0]


def _demos_where(flags: list[tuple[str, bool]]) -> int:
    """Demos in which the trait held in at least half of the player's rounds: a role that is his in every match,
    not one match's plan."""
    per: dict[str, list[bool]] = {}
    for d, ok in flags:
        per.setdefault(d, []).append(ok)
    return sum(2 * sum(v) >= len(v) for v in per.values())


def _window(r: TRound, p: str, span: tuple[float, float] | None = None) -> np.ndarray:
    t0, t1 = span or config.TACTICS_CTSCOUT_POS_SEC
    ct = r.ct
    return np.flatnonzero((ct.times >= t0) & (ct.times <= t1) & ct.alive[p])


def _position(r: TRound, p: str, geo: Geometry, forward_regions: frozenset[str],
              span: tuple[float, float] | None = None) -> tuple[str, str, bool] | None:
    """(majority area, majority region, mostly up on the T side) of the player's living samples in the position
    window. The area is the region editor's group, T-side regions included (Lamp Room and Heaven are B's on
    Ancient): the side of the map he plays; being up on the T side is how he plays it."""
    idx = _window(r, p, span)
    if not len(idx):
        return None
    regions = Counter(str(x) for x in r.ct.regions[p][idx])
    areas = Counter()
    for reg, n in regions.items():
        areas[area(geo, reg)] += n
    up = sum(n for reg, n in regions.items() if reg in forward_regions) * 2 > len(idx)
    return areas.most_common(1)[0][0], regions.most_common(1)[0][0], up


def _forward(r: TRound, p: str, forward_regions: frozenset[str]) -> dict | None:
    """His first time alive on the T side before the forward cut, the region, and the duels he had there. He must
    spend TACTICS_CTSCOUT_FORWARD_MIN_SEC up there (elapsed time, not samples; the tracks are 2 Hz): one half-second
    sample on the edge counted a round (xfl0ud 52 rounds, 42 with two seconds). Whether Mid Donut is the T side is
    the region editor's call."""
    ct = r.ct
    early = np.flatnonzero((ct.times <= config.TACTICS_CTSCOUT_FORWARD_SEC) & ct.alive[p]
                           & np.isin(ct.regions[p], list(forward_regions)))
    if not len(early):
        return None
    step = np.diff(ct.times, append=ct.times[-1])
    if float(step[early].sum()) < config.TACTICS_CTSCOUT_FORWARD_MIN_SEC:
        return None
    i, until = int(early[0]), config.TACTICS_CTSCOUT_POS_SEC[1]
    deepest = Counter(str(x) for x in ct.regions[p][early]).most_common(1)[0][0]     # where he spends it, not where he steps in
    death = next((d for d in ct.deaths if d.player == p), None)
    kills = [c for c in r.contacts if c.kind == "death" and c.other == p and c.firearm and c.t <= until
             and _at(r, p, c.t) in forward_regions]
    return {"t": float(ct.times[i]), "region": deepest, "kills": len(kills),
            "died": death is not None and death.t <= until and death.region in forward_regions}


def plays_forward(r: TRound, p: str, geo: Geometry) -> bool:
    """He was up past the T entrances early in this CT round (the forward read above), for the deductions."""
    return _forward(r, p, beyond(geo.tmap.site_zones())) is not None


def fights_mid(r: TRound, p: str, geo: Geometry) -> bool:
    """His first gunfight of this CT round was in mid (the mid duel read above), for the deductions."""
    duel = _first_duel(r, p)
    return duel is not None and duel[1] in geo.tmap.site_zones().mid


def _first_duel(r: TRound, p: str) -> tuple[float, str, bool] | None:
    """His first firearm duel of the round, before the end of the position window: (time, his region, won)."""
    duels = [c for c in r.contacts if c.other == p and c.firearm and c.kind in ("kill", "death")
             and c.t <= config.TACTICS_CTSCOUT_POS_SEC[1]]
    if not duels:
        return None
    c = min(duels, key=lambda x: x.t)
    return c.t, _at(r, p, c.t), c.kind == "death"       # the attacker's death is his kill


def _at(r: TRound, p: str, t: float) -> str:
    i = min(int(np.searchsorted(r.ct.times, t)), len(r.ct.times) - 1)
    return str(r.ct.regions[p][i])


def _awp(r: TRound, p: str) -> bool:
    idx = _window(r, p)
    held = r.ct.weapon.get(p)
    return held is not None and len(idx) > 0 and any(str(w) == AWP for w in held[idx])


def _deff(mine: list[tuple[TRound, CTReading]]) -> float:
    """Rounds of one match are alike: the design effect of their matches on a CT dying first in the round (the
    habits' shrunk ICC), so a first-death count is worth less than its size."""
    by: dict[str, list[float]] = {}
    for r, _ in mine:
        by.setdefault(_demo(r), []).append(float(bool(r.ct.deaths)))
    groups = list(by.values())
    rho = shrunk_icc(groups, config.TACTICS_HABIT_ICC_PRIOR, config.TACTICS_HABIT_ICC_PRIOR_DEMOS)
    return max(1.0, design_effect(groups, rho))


def _first_death(r: TRound) -> str | None:
    deaths = sorted(r.ct.deaths, key=lambda d: d.t)
    return deaths[0].player if deaths else None


def _top(c: Counter, n: int = 3) -> list[dict]:
    return [{"region": k, "k": v} for k, v in c.most_common(n)]


def _utility(mine: list[TRound], geo: Geometry, who) -> dict:
    """Their CT grenades by kind, throw spot and landing spot, early (popped before TACTICS_CTSCOUT_EARLY_UTIL_SEC)
    over all their rounds, and after the attackers' plant per planted site; each with the rounds it was seen in,
    the usual thrower (a strict majority), and the median throw and pop times."""
    tmap = geo.tmap

    def table(rows: list[tuple[str, object]], top: int) -> list[dict]:
        per: dict[tuple[str, str, str], dict[str, object]] = {}
        for key, g in rows:
            frm = tmap.throw_region(g) if g.throw_known else "?"
            per.setdefault((g.kind, frm, tmap.land_region(g)), {}).setdefault(key, g)   # first in the round
        out = []
        for (kind, frm, to), v in per.items():
            gs = list(v.values())
            thrower, k = Counter(g.thrower for g in gs).most_common(1)[0]
            out.append({"kind": kind, "from": frm, "region": to, "rounds": len(gs),
                        "thrower": who(thrower) if thrower and 2 * k > len(gs) else None,
                        "throw_t": float(np.median([g.throw_t for g in gs])), "t": float(np.median([g.land_t for g in gs])),
                        "throw_xy": [float(v) for v in np.median([g.throw_xy for g in gs], axis=0)],
                        "land_xy": [float(v) for v in np.median([g.land_xy for g in gs], axis=0)],
                        "members": [(key, g.throw_t) for key, g in v.items()]})   # the report's real flight is one of these
        return sorted(out, key=lambda x: (-x["rounds"], x["t"]))[:top]
    early = [(r.key, g) for r in mine for g in r.ct_grenades
             if g.land_t < config.TACTICS_CTSCOUT_EARLY_UTIL_SEC and g.kind != "decoy"]
    retake = []
    for site in SITES:
        planted = [r for r in mine if r.plant is not None and r.plant[1] == site]
        rows = [(r.key, g) for r in planted for g in r.ct_grenades if g.throw_t >= r.plant[0] and g.kind != "decoy"]
        found = [x for x in table(rows, config.TACTICS_CTSCOUT_SHOW_RETAKE)
                 if x["rounds"] >= config.TACTICS_CTSCOUT_RETAKE_MIN]       # a lineup seen twice is not a retake habit
        if planted:
            retake.append({"site": site, "planted": len(planted), "nades": found})
    return {"rounds": len(mine), "early": table(early, config.TACTICS_CTSCOUT_SHOW_EARLY), "retake": retake,
            "early_sec": config.TACTICS_CTSCOUT_EARLY_UTIL_SEC}


def _adjust(mine: list[tuple[TRound, CTReading]], geo: Geometry, who) -> list[dict]:
    """Do they change after losing a round on a site? Per player and lost site, his share of rounds on A, on B and up
    on the T side the round after a loss there, against all his other rounds (two-sample test, Benjamini-Hochberg
    over every pair tried: stated at TACTICS_CTSCOUT_ADJUST_Q, leaning at TACTICS_CTSCOUT_ADJUST_LEAN_Q; lift >=
    TACTICS_REACT_MIN_LIFT), with at least TACTICS_CTSCOUT_MIN_ROUNDS rounds after the lost site (the normal test is
    too kind to tiny counts). The next round is the following round number of the same demo among their usual five's
    rounds. The direction of a change is picked after looking, so each test counts twice (two-sided). Shuffling which
    rounds followed a lost site on FUT's 85 rounds (100 permutations): a stated change in 11 %, any in 23 %, as the
    false discovery rates promise (one-sided it was 19 % / 39 %, and FUT's one "leaning" change sat at that noise)."""
    forward_regions = beyond(geo.tmap.site_zones())
    by_key = {r.key: r for r, _ in mine}
    after: dict[str, str] = {}
    for r, _ in mine:
        demo, num = r.key.rsplit(":", 1)
        nxt = f"{demo}:{int(num) + 1}"
        # overtime resets money and starts its own halves: its first round does not follow regulation's last
        if nxt in by_key and by_key[nxt].is_ot == r.is_ot and r.won is True and r.plant is not None and r.plant[1] in SITES:
            after[nxt] = r.plant[1]                     # the attackers won it with a plant there
    tried = []
    for p in sorted({p for r, _ in mine for p in r.ct.players}, key=who):
        pos = {r.key: x for r, _ in mine if (x := _position(r, p, geo, forward_regions)) is not None}
        for site in SITES:
            yes = [k for k in pos if after.get(k) == site]
            rest = [k for k in pos if after.get(k) != site]
            if len(yes) < config.TACTICS_CTSCOUT_MIN_ROUNDS:        # "3 of 4 next rounds" once read solid on 3 demos
                continue
            for trait, test in ((f"on {SITES[0]}", lambda x: x[0] == SITES[0]), (f"on {SITES[1]}", lambda x: x[0] == SITES[1]),
                                ("up on the T side", lambda x: x[2])):
                k1, k0 = sum(test(pos[k]) for k in yes), sum(test(pos[k]) for k in rest)
                tried.append({"player": who(p), "after": site, "trait": trait, "k1": k1, "n1": len(yes), "k0": k0,
                              "n0": len(rest), "p": lift_p(k1, len(yes), 1.0, k0, len(rest), 1.0, 2)
                              if k1 / len(yes) >= k0 / max(len(rest), 1) else lift_p(k0, len(rest), 1.0, k1, len(yes), 1.0, 2)})
    ps = [t["p"] for t in tried]
    stated = benjamini_hochberg(ps, config.TACTICS_CTSCOUT_ADJUST_Q)
    leaning = benjamini_hochberg(ps, config.TACTICS_CTSCOUT_ADJUST_LEAN_Q)
    return [t | {"level": "stated" if i in stated else "leaning", "tried": len(tried)} for i, t in enumerate(tried)
            if i in leaning and abs(t["k1"] / t["n1"] - t["k0"] / max(t["n0"], 1)) >= config.TACTICS_REACT_MIN_LIFT]


def _show(r: TRound, site: str, geo: Geometry) -> tuple[float, str] | None:
    """When the attackers first showed themselves at a site before the plant: their first gunfight (a firearm hit,
    kill or death, by where the T stood) or first grenade landing, in that site's T entrances or on the site itself
    (the site zones: a smoke on CT spawn or Mid Donut is mid or deep utility, a T eating his own molotov is no show).
    Only once a window of TACTICS_CTSCOUT_TRIGGER_SEC fits before it inside the position window's start, so the
    same rounds give the baseline. (time, kind)."""
    z = geo.tmap.site_zones()
    zone = z.entry[site] | z.site[site]
    cut = r.plant[0] if r.plant is not None else r.end_t
    start = config.TACTICS_CTSCOUT_POS_SEC[0] + config.TACTICS_CTSCOUT_TRIGGER_SEC
    fights = [(c.t, "fight") for c in r.contacts if start <= c.t < cut and c.firearm and c.region in zone]
    nades = [(g.land_t, "grenade") for g in r.grenades
             if start <= g.land_t < cut and g.kind != "decoy" and geo.tmap.land_region(g) in zone]
    return min(fights + nades, default=None)


def _moved(r: TRound, p: str, site: str, t0: float, geo: Geometry) -> float | None:
    """When a CT went toward a site within TACTICS_CTSCOUT_TRIGGER_SEC of t0: he starts on the CT side (not on the
    T side: walking back from a forward spot is no rotation) outside the site's area, his travel distance to it
    falls TACTICS_CTSCOUT_ROTATE_U, and he is still on the CT side then. Not ctside's rotation, which needs a settle."""
    ct, fwd = r.ct, t_side(geo.tmap.site_zones())
    i0 = ct.sample(t0)
    d = ct.navd.get(p, {}).get(site)
    here = str(ct.regions[p][i0])
    if d is None or not ct.alive[p][i0] or here in fwd or area(geo, here) == site or not np.isfinite(d[i0]):
        return None
    for i in range(i0 + 1, ct.sample(t0 + config.TACTICS_CTSCOUT_TRIGGER_SEC) + 1):
        if not ct.alive[p][i]:
            return None
        if np.isfinite(d[i]) and d[i0] - d[i] >= config.TACTICS_CTSCOUT_ROTATE_U and str(ct.regions[p][i]) not in fwd:
            return float(ct.times[i])
    return None


def _mcnemar(after_only: int, before_only: int) -> float:
    """Exact one-sided paired test that the show moves them more than the window before it does (the rounds where
    only one of the two windows moved someone decide it)."""
    n = after_only + before_only
    return sum(math.comb(n, k) for k in range(after_only, n + 1)) / 2 ** n if n else 1.0


def _triggers(mine: list[tuple[TRound, CTReading]], geo: Geometry, who) -> list[dict]:
    """What makes them rotate before your plant: per site and kind of first show (a gunfight, a grenade), the rounds
    it happened, in how many a CT went toward that site within TACTICS_CTSCOUT_TRIGGER_SEC after it, and in how many
    in the same length of time just before it (CTs drift without any show: about a quarter of any 15 s window on
    FUT). Only the paired difference is a reaction: an exact paired test per row, Benjamini-Hochberg over the rows
    at TACTICS_HABIT_FDR_Q; a row that fails is a count, not a read. Delay and who come from the rounds counted.
    "Plant elsewhere": of the rounds then planted on the other site, how often the show had moved someone."""
    rows_out, ps = [], []
    w = config.TACTICS_CTSCOUT_TRIGGER_SEC
    for site in SITES:
        for kind in ("fight", "grenade"):
            rows = []
            for r, _ in mine:
                show = _show(r, site, geo)
                if show is None or show[1] != kind:
                    continue
                moves = {p: t for p in r.ct.players if (t := _moved(r, p, site, show[0], geo)) is not None}
                before = any(_moved(r, p, site, show[0] - w, geo) is not None for p in r.ct.players)
                planted = r.plant is not None and r.plant[1] in SITES
                rows.append((r.key, show[0], moves, before, planted, planted and r.plant[1] != site))
            if not rows:
                continue
            went = [x for x in rows if x[2]]
            a_only = sum(bool(x[2]) and not x[3] for x in rows)
            b_only = sum(x[3] and not x[2] for x in rows)
            ps.append(_mcnemar(a_only, b_only))
            rows_out.append({"site": site, "kind": kind, "n": len(rows), "rotated": len(went),
                             "before": sum(x[3] for x in rows), "p": round(ps[-1], 4),
                             "delay": float(np.median([min(m.values()) - t for _, t, m, *_ in went])) if went else None,
                             "men": float(np.mean([len(m) for _, _, m, *_ in went])) if went else None,
                             "who": [{"player": who(p), "k": k}
                                     for p, k in Counter(p for _, _, m, *_ in went for p in m).most_common(3)],
                             "planted": sum(x[4] for x in rows), "fake": sum(x[5] for x in rows),
                             "fake_rotated": sum(x[5] and bool(x[2]) for x in rows),
                             "keys": [[x[0], x[1]] for x in went][:8]})
    kept = benjamini_hochberg(ps, config.TACTICS_HABIT_FDR_Q)
    return [t | {"read": i in kept} for i, t in enumerate(rows_out)]


def _hits(mine: list[tuple[TRound, CTReading]], geo: Geometry, who) -> list[dict]:
    """Per site the attackers planted on (their usual five's rounds): who was alive ON the bombsite at the plant
    (its site zone, not the area: CT spawn is in A's group), and who rotated toward it within
    TACTICS_CTSCOUT_HIT_SEC of the plant (ctside's rotations), with his median time."""
    z = geo.tmap.site_zones()
    out = []
    for site in SITES:
        planted = [(r, c) for r, c in mine if r.plant is not None and r.plant[1] == site]
        if not planted:
            continue
        there: Counter = Counter()
        came: dict[str, list[float]] = {}
        for r, c in planted:
            i = min(int(np.searchsorted(r.ct.times, r.plant[0])), len(r.ct.times) - 1)
            there.update(p for p in r.ct.players if r.ct.alive[p][i] and str(r.ct.regions[p][i]) in z.site[site])
            for rot in c.rotations:
                if rot.dst == site and abs(rot.t - r.plant[0]) <= config.TACTICS_CTSCOUT_HIT_SEC:
                    came.setdefault(rot.player, []).append(rot.t)
        retakes = [(r, c.retake) for r, c in planted if c.retake and c.retake["t"] is not None]
        doors = Counter(d for _, x in retakes for d in x.get("doors", {}).values())
        out.append({"site": site, "n": len(planted), "window": config.TACTICS_CTSCOUT_HIT_SEC,
                    "retakes": len(retakes), "defused": sum(bool(x["defused"]) for _, x in retakes),
                    "retake_delay": float(np.median([x["t"] - r.plant[0] for r, x in retakes])) if retakes else None,
                    "retake_men": float(np.mean([x["n"] for _, x in retakes])) if retakes else None,
                    "doors": [{"region": k, "k": v} for k, v in doors.most_common(3)],   # where they came from
                    "there": [{"player": who(p), "k": k} for p, k in there.most_common()],
                    "came": sorted(({"player": who(p), "k": len(ts), "t": float(np.median(ts))} for p, ts in came.items()),
                                   key=lambda x: (-x["k"], x["t"]))})
    return out


def _plants(rounds: list[TRound], readings: list[CTReading]) -> list[dict]:
    """Per site the attackers planted on: plants, rounds the CTs still won, retakes tried and defused."""
    out = []
    for site in SITES:
        mine = [(r, c) for r, c in zip(rounds, readings) if r.plant is not None and r.plant[1] == site]
        tried = [c.retake for _, c in mine if c.retake and c.retake["t"] is not None]
        out.append({"site": site, "planted": len(mine), "ct_won": sum(r.won is False for r, _ in mine),
                    "retakes": len(tried), "defused": sum(bool(t["defused"]) for t in tried)})
    open_ = [r for r in rounds if r.plant is None]
    out.append({"site": None, "planted": len(open_), "ct_won": sum(r.won is False for r in open_), "retakes": 0, "defused": 0})
    return out


def _team_forward(mine: list[tuple[TRound, CTReading]], geo: Geometry) -> dict:
    """Rounds where TACTICS_CTSCOUT_TEAM_FORWARD or more of them played forward together (each past the T entrances
    before TACTICS_CTSCOUT_FORWARD_SEC, as _forward), per the attackers' buy (full / not), and how those rounds ended
    for the CTs, against all their rounds with that buy."""
    forward_regions = beyond(geo.tmap.site_zones())
    out = {}
    for buy, test in (("full", lambda b: b == "full"), ("light", lambda b: b != "full")):
        rs = [r for r, _ in mine if test(r.round_type_t) and r.won is not None]
        up = [r for r in rs if sum(_forward(r, p, forward_regions) is not None for p in r.ct.players)
              >= config.TACTICS_CTSCOUT_TEAM_FORWARD]
        out[buy] = {"n": len(rs), "k": len(up), "won": sum(not r.won for r in up), "won_all": sum(not r.won for r in rs),
                    "keys": [r.key for r in up]}
    return out


def _push(rounds: list[TRound], readings: list[CTReading]) -> dict:
    light = [c.push for r, c in zip(rounds, readings) if r.round_type_t in ("eco", "force")]
    return {"n": len(light), "k": sum(light)}
