r"""Player habits: each roster player's tendencies on both sides, stated only when they pass a test against his
teammates, each with the counts behind it.

A tendency is a yes / no per player and round ("is the entry", "throws a smoke before the plant", "plays B on full
buys") or per event ("wins the opening duel", "is traded when he dies"). The player is compared with his teammates in
the same rounds by a Mantel-Haenszel statistic, one stratum per round for a share of rounds (the round's own margins
are fixed, so a one-per-round role and a busy round cancel) and one per match for an event rate, and its p-value comes
from relabelling the team's players inside each match (stats.relabel_p): the null is "who he is does not matter
across matches", so a role that persists inside one match, or a spot he took in 3 of 10 matches by chance, is not a
habit. A chi-square reference stated a line on half of FUT's shuffled pages, an F reference with matches as clusters
on 1 simulated page in 6. Teammates, not the field: the other teams of these demos play the other side in the same
rounds and would need their own readings.
Calibration on FUT (10 demos, 79 tendencies a player): the roster's ids shuffled within each match (roles stay,
identity across matches goes), 100 pages: a stated line for 12 of 500 players (2.4 %), on 12 pages; simulated teams
with no player different: 5 of 150 players (src/tests/test_player_habits.py). Benjamini-Hochberg per player bounds
that at about TACTICS_PLAYER_HABIT_Q per player, so on a five-man page a false line turns up about once in eight.

Tried for a player: every tendency with TACTICS_PLAYER_HABIT_MIN_ROUNDS on each side of the comparison and
TACTICS_HABIT_MIN_DEMOS effective demos of his. A region is tried when the TEAM stood there
TACTICS_PLAYER_HABIT_REGION_MIN times (picking regions by his own count would test what was picked for being high).
Benjamini-Hochberg over everything tried for the player, both sides: "stated" at q <= TACTICS_PLAYER_HABIT_Q,
"leaning" at q <= TACTICS_PLAYER_HABIT_LEAN_Q, and a gap of TACTICS_PLAYER_HABIT_MIN_GAP or more. "Less often than his
teammates" is an absence claim: stated only (never leaning), only on TACTICS_BRIEF_RULES["absence_min"] of his
rounds (or events), and never for a place (where he is not says little); a tendency with a complement ("enters on A"
/ "on B") states the complement instead. Not stated means these rounds cannot tell him from his teammates, not that
he plays like them (`detectable`: with ~110 rounds a one-in-five share must differ by about 18 points to be found).
Clutches are clutches.py's.

    python -m src.layer3_reads.player_habits data/*fut*.dem --roster roster.txt
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from src import config
from src.layer2_round.ct_round import CTReading, area, hold
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import TRound
from src.layer2_round.round_reading import RoundReading
from src.layer2_round.stats import bh_qvalues, detectable_gap, kish_clusters, mh_terms, relabel_p
from src.layer3_reads.habits import demo_of
from src.layer3_reads.player_cards import GRENADE_KINDS
from src.clock import clock

Row = tuple[str, str, bool]             # (round key, player, yes / no)
AREAS = ("A", "Mid", "B")


@dataclass
class Spec:
    side: str                           # "T" / "CT"
    text: str                           # "is the entry"
    rows: list[Row]
    per_round: bool = True              # one stratum per round (a share of rounds), else per match (an event rate)
    unit: str = ""                      # an event rate: what is counted ("opening duels")
    other: str = ""                     # the complement, said instead of "less often" ("enters on B")
    lower: bool = True                  # "less often" may be said (not for a place: where he is not says little)


def _first(times: dict[str, float], players: list[str]) -> str | None:
    mine = {p: t for p, t in times.items() if p in players}
    return min(mine, key=mine.get) if mine else None


def _fights(r: TRound, side: str) -> tuple[list[tuple[float, str, str]], list[tuple[float, str, str]]]:
    """The side's deaths (t, victim, killer) and kills (t, killer, victim). Contacts are the T players' records, so
    on the CT side a T kill is a CT death and a T death a CT kill."""
    deaths, kills = [], []
    for c in r.contacts:
        if c.other is None or c.kind not in ("kill", "death"):
            continue
        ours = (c.kind == "death") == (side == "T")
        mine, theirs = (c.player, c.other) if side == "T" else (c.other, c.player)
        (deaths if ours else kills).append((c.t, mine, theirs))
    return deaths, kills


def _trades(r: TRound, side: str) -> tuple[list[tuple[str, bool]], set[str]]:
    """Each death of the side with whether a teammate killed the killer within TACTICS_TRADE_SEC, and the traders."""
    deaths, kills = _fights(r, side)
    out, traders = [], set()
    for t, victim, killer in deaths:
        by = [k for tk, k, v in kills if v == killer and t <= tk <= t + config.TACTICS_TRADE_SEC and k != victim]
        out.append((victim, bool(by)))
        traders.update(by)
    return out, traders


def _threw(grenades: list, p: str, kind: str | None, t0: float, t1: float) -> bool:
    return any(g.thrower == p and (kind is None and g.kind in GRENADE_KINDS or g.kind == kind) and t0 <= g.throw_t < t1
               for g in grenades)


# ---------------------------------------------------------------- T side

def _t_shares(r: TRound, rd: RoundReading, p: str) -> dict[str, bool | None]:
    attempt = rd.primary is not None
    first_death = _first({d.player: d.t for d in r.deaths}, r.players)
    cut = r.plant[0] if r.plant is not None else np.inf
    commit = rd.commit_t
    out = {
        "is the entry": rd.roles.entry == p if attempt else None,
        "lurks": any(lk.player == p for lk in rd.roles.lurkers) if attempt else None,
        "plays the other site": p in rd.roles.o_players if attempt else None,
        "carries the bomb": rd.roles.bomb == p if rd.roles.bomb else None,
        "holds the AWP as his main gun": any(s[0] == p for s in rd.roles.snipers),
        "takes his team's first fight": _first(r.first_contact, r.players) == p if r.first_contact else None,
        "is his team's first death": first_death == p if first_death else None,
        "trades a teammate": p in _trades(r, "T")[1],
        "throws a grenade before the commit": _threw(r.grenades, p, None, 0.0, commit) if commit is not None else None,
        "throws a grenade after the commit": _threw(r.grenades, p, None, commit, cut) if commit is not None else None,
    }
    out |= {f"throws a {kind} before the plant": _threw(r.grenades, p, kind, 0.0, cut) for kind in GRENADE_KINDS}
    return out


def t_specs(rounds: list[TRound], readings: list[RoundReading]) -> list[Spec]:
    """Every T-side tendency of these rounds, as rows for all the team's players."""
    by = {r.key: r for r in rounds}
    pairs = [(by[rd.key], rd) for rd in readings if rd.key in by]
    rows: dict[str, list[Row]] = defaultdict(list)
    for r, rd in pairs:
        for p in r.players:
            for text, y in _t_shares(r, rd, p).items():
                if y is not None:
                    rows[text].append((r.key, p, bool(y)))
    specs = [Spec("T", text, rs) for text, rs in rows.items()]
    opening = [(r.key, rd.opening.player, rd.opening.kind == "kill") for r, rd in pairs if rd.opening is not None]
    entries = [(r.key, rd.roles.entry, rd.primary.site == "A") for r, rd in pairs
               if rd.primary is not None and rd.roles.entry and rd.primary.site in ("A", "B")]
    traded = [(r.key, p, ok) for r, _ in pairs for p, ok in _trades(r, "T")[0]]
    lurks = [(r.key, lk.player, lk.region) for _, rd in pairs for lk in rd.roles.lurkers for r in [by[rd.key]]]
    specs += [Spec("T", "wins the opening duel", opening, False, "opening duels"),
              Spec("T", "enters on A", entries, False, "site entries", "enters on B"),
              Spec("T", "is traded when he dies", traded, False, "deaths")]
    specs += _region_specs("T", lurks, "lurks at {}", False, "lurks")
    for a, b in config.TACTICS_PLAYER_HABIT_TIME_BINS:
        spots = [(r.key, p, reg) for r, rd in pairs for p, reg in _bin_regions(r, rd, a, b).items()]
        specs += _region_specs("T", spots, f"is at {{}} between {clock(a, None)} and {clock(b, None)} before the commit")
    return specs


def _bin_regions(r: TRound, rd: RoundReading, a: float, b: float) -> dict[str, str]:
    """Each living player's most used region from a to b seconds, cut at the commit (or the hit)."""
    commit = rd.commit_t if rd.commit_t is not None else rd.primary.hit_t if rd.primary is not None else r.end_t
    idx = np.flatnonzero((r.times >= a) & (r.times < min(b, commit)))
    out = {}
    for p in r.players:
        names = [str(x) for x in r.regions[p][idx][r.alive[p][idx]] if str(x)]
        if names:
            out[p] = Counter(names).most_common(1)[0][0]
    return out


def _region_specs(side: str, spots: list[tuple[str, str, str]], text: str, per_round: bool = True,
                  unit: str = "") -> list[Spec]:
    """One tendency per region the team used often enough: yes where the player was there, no elsewhere."""
    used = Counter(reg for _, _, reg in spots)
    return [Spec(side, text.format(reg), [(k, p, x == reg) for k, p, x in spots], per_round, unit, lower=False)
            for reg, n in sorted(used.items()) if n >= config.TACTICS_PLAYER_HABIT_REGION_MIN]


# ---------------------------------------------------------------- CT side

def _ct_shares(r: TRound, c: CTReading, p: str) -> dict[str, bool | None]:
    ct = r.ct
    first_death = _first({d.player: d.t for d in ct.deaths}, ct.players)
    out = {
        "peeks onto the T side before settling": any(x[0] == p for x in c.peeks),
        "rotates": any(x.player == p for x in c.rotations),
        "is the first to rotate": c.rotations[0].player == p if c.rotations else None,
        "takes his team's first fight": _first(ct.first_contact, ct.players) == p if ct.first_contact else None,
        "is his team's first death": first_death == p if first_death else None,
        "trades a teammate": p in _trades(r, "CT")[1],
    }
    out |= {f"throws a {kind}": _threw(r.ct_grenades, p, kind, 0.0, np.inf) for kind in GRENADE_KINDS}
    return out


def ct_specs(rounds: list[TRound], readings: list[CTReading], geo: Geometry) -> list[Spec]:
    """Every CT-side tendency of the roster's CT rounds (TRound with the roster in .ct, its read_ct reading). His
    spot is ct_round.hold (contact does not end it, unlike the settle), its area ct_round.area, per HIS team's buy."""
    pairs = [(r, c) for r, c in zip(rounds, readings) if r.ct is not None]
    rows: dict[str, list[Row]] = defaultdict(list)
    for r, c in pairs:
        for p in r.ct.players:
            for text, y in _ct_shares(r, c, p).items():
                if y is not None:
                    rows[text].append((r.key, p, bool(y)))
    specs = [Spec("CT", text, rs) for text, rs in rows.items()]
    zones = geo.tmap.site_zones()
    held = [(r, p, spot[1]) for r, _ in pairs for p in r.ct.players for spot in [hold(r.ct, p, zones)] if spot]
    for group, kinds in config.TACTICS_PLAYER_HABIT_CT_BUYS.items():
        mine = [(r.key, p, area(geo, reg)) for r, p, reg in held if r.round_type_ct in kinds]
        specs += [Spec("CT", f"holds {a} on {group}", [(k, p, x == a) for k, p, x in mine], lower=False) for a in AREAS]
    specs += _region_specs("CT", [(r.key, p, reg) for r, p, reg in held], "holds {}")
    traded = [(r.key, p, ok) for r, _ in pairs for p, ok in _trades(r, "CT")[0]]
    saves = [(r.key, p, p not in c.retake["doors"] and bool(r.ct.alive[p][-1])) for r, c in pairs if c.retake
             for p in c.retake.get("outside", [])]
    return specs + [Spec("CT", "is traded when he dies", traded, False, "deaths"),
                    Spec("CT", "saves instead of retaking", saves, False, "plants he was away from the site")]


# ---------------------------------------------------------------- the test

MatchTerms = dict[str, tuple[list[str], np.ndarray, np.ndarray]]    # demo -> (players, MH num, MH var) per player


def _match_terms(spec: Spec) -> MatchTerms:
    """Per match, each player's Mantel-Haenszel terms against the rest of his team: one stratum per round for a share
    of rounds, the whole match for an event rate. Independent of who is tested, so built once per tendency."""
    stratum = (lambda key: key) if spec.per_round else demo_of
    matches: dict[str, dict[str, list[tuple[str, bool]]]] = defaultdict(lambda: defaultdict(list))
    for k, q, y in spec.rows:
        matches[demo_of(k)][stratum(k)].append((q, y))
    out = {}
    for demo, strata in matches.items():
        players = sorted({q for rows in strata.values() for q, _ in rows})
        terms = [mh_terms([[(q == p, y) for q, y in rows] for rows in strata.values()]) for p in players]
        out[demo] = (players, np.array([t[0] for t in terms]), np.array([t[1] for t in terms]))
    return out


def _test(spec: Spec, terms: MatchTerms, p: str, rng: np.random.Generator) -> dict | None:
    """The player against his teammates in the strata he played; None when either side or his demos are too few."""
    stratum = (lambda key: key) if spec.per_round else demo_of
    mine = [row for row in spec.rows if row[1] == p]
    his = {stratum(k) for k, _, _ in mine}
    others = [row for row in spec.rows if row[1] != p and stratum(row[0]) in his]
    by_demo: dict[str, list[float]] = defaultdict(list)
    for k, _, y in mine:
        by_demo[demo_of(k)].append(float(y))
    need = config.TACTICS_PLAYER_HABIT_MIN_ROUNDS
    if len(mine) < need or len(others) < need or kish_clusters(list(by_demo.values())) < config.TACTICS_HABIT_MIN_DEMOS:
        return None
    slots = [(num, var, players.index(p)) for players, num, var in (terms[d] for d in by_demo)]
    return {"side": spec.side, "text": spec.text, "unit": spec.unit, "other": spec.other, "lower": spec.lower,
            "k": sum(y for _, _, y in mine), "n": len(mine), "others_k": sum(y for _, _, y in others),
            "others_n": len(others), "p": relabel_p(slots, config.TACTICS_PLAYER_HABIT_RUNS, rng),
            "demos": sum(any(v) for v in by_demo.values()), "keys": sorted({k for k, _, y in mine if y}),
            "not_keys": sorted({k for k, _, y in mine if not y})}


def _level(x: dict) -> str:
    """Stated / leaning / "" for a worded tendency: "less often" is an absence claim, stated only on
    TACTICS_BRIEF_RULES["absence_min"] of his rounds (or events) and never leaning."""
    gap = x["k"] / x["n"] - x["others_k"] / x["others_n"]
    if abs(gap) < config.TACTICS_PLAYER_HABIT_MIN_GAP:
        return ""
    if gap > 0:
        return "stated" if x["q"] <= config.TACTICS_PLAYER_HABIT_Q else "leaning" if x["q"] <= config.TACTICS_PLAYER_HABIT_LEAN_Q else ""
    absence_ok = x["lower"] and x["n"] >= config.TACTICS_BRIEF_RULES["absence_min"]
    return "stated" if absence_ok and x["q"] <= config.TACTICS_PLAYER_HABIT_Q else ""


def _word(x: dict, who: str) -> dict:
    """The sentence, said as the complement ("enters on B more often") when the player is below his teammates on a
    tendency that has one; the counts follow the sentence."""
    more = x["k"] / x["n"] >= x["others_k"] / x["others_n"]
    if not more and x["other"]:
        x |= {"text": x["other"], "k": x["n"] - x["k"], "others_k": x["others_n"] - x["others_k"],
              "keys": x["not_keys"]}
        more = True
    of = f" (of {x['unit']})" if x["unit"] else ""
    x["tendency"] = f"{who} {x['text']} {'more' if more else 'less'} often than his teammates{of}"
    return x


def judge_players(specs: list[Spec], roster: set[str], names: dict[str, str]) -> dict[str, list[dict]]:
    """Every tendency tried per roster player with its p, q and level ("stated", "leaning" or "": not stated)."""
    out = {}
    rng = np.random.default_rng(config.TACTICS_PLAYER_HABIT_SEED)
    terms = [_match_terms(s) for s in specs]
    for p in sorted(roster, key=lambda q: names.get(q, q)):
        tried = [x for x in (_test(s, t, p, rng) for s, t in zip(specs, terms)) if x is not None]
        for x, q in zip(tried, bh_qvalues([x["p"] for x in tried])):
            x["q"] = q
            _word(x, names.get(p, p))
            x["level"] = _level(x)
            for key in ("not_keys", "other", "lower"):
                x.pop(key)
        if tried:
            out[p] = sorted(tried, key=lambda x: ({"stated": 0, "leaning": 1}.get(x["level"], 2), x["p"]))
    return out


def player_habits(t_rounds: list[TRound], t_readings: list[RoundReading], ct_rounds: list[TRound],
                  ct_readings: list[CTReading], geo: Geometry, roster: set[str], names: dict[str, str]
                  ) -> dict[str, list[dict]]:
    """Player -> his stated and leaning tendencies: {side, tendency, k, n, others_k, others_n, p, q, level, keys}."""
    judged = judge_players(t_specs(t_rounds, t_readings) + ct_specs(ct_rounds, ct_readings, geo), roster, names)
    return {p: [x for x in xs if x["level"]] for p, xs in judged.items()}


def detectable(judged: dict[str, list[dict]], t_rounds: list[TRound], ct_rounds: list[TRound]) -> dict[str, dict]:
    """Per player and side: the smallest gap over his teammates these rounds find with TACTICS_DEDUCE_POWER for a
    one-in-five share (TACTICS_PLAYER_HABIT_POWER_SHARE), the strongest of his tried tendencies passing BH at q / tried."""
    out = {}
    for p, xs in judged.items():
        n = {"T": sum(p in r.players for r in t_rounds), "CT": sum(r.ct is not None and p in r.ct.players for r in ct_rounds)}
        alpha = config.TACTICS_PLAYER_HABIT_Q / max(len(xs), 1)
        out[p] = {"rounds": n, "tried": len(xs), "gap": {
            side: detectable_gap(m, 4 * m, config.TACTICS_PLAYER_HABIT_POWER_SHARE, 1.0, alpha, config.TACTICS_DEDUCE_POWER)
            for side, m in n.items()}}
    return out


# ---------------------------------------------------------------- command line

def read_roster(path: Path) -> set[str]:
    """Steamids: the first token of each line (commas also separate)."""
    return {line.replace(",", " ").split()[0] for line in path.read_text().splitlines() if line.strip()}


def _load(demos: list[str], roster: set[str]):
    from src.layer2_round.ct_round import read_ct
    from src.layer2_round.demo_rounds import player_names, team_ct_rounds, team_t_rounds
    from src.layer2_round.geometry import nav_geometry
    from src.layer2_round.tactical_map import load_tactical_map
    from src.layer3_reads.playbook import analyze_team
    from src.pipeline import load_demo_bundle
    bundles = [load_demo_bundle(d) for d in demos]
    if len({b.map_name for b in bundles}) != 1:
        raise SystemExit(f"demos are on different maps: {sorted({b.map_name for b in bundles})}")
    geo = nav_geometry(load_tactical_map(bundles[0].map_name))
    t_rounds = [r for b in bundles for r in team_t_rounds(b, roster, geo, tag=b.demo_path.stem)]
    ct_rounds = [r for b in bundles for r in team_ct_rounds(b, roster, geo, tag=b.demo_path.stem)]
    zones = geo.tmap.site_zones()
    readings = analyze_team(t_rounds, geo, lodo=True).readings
    return t_rounds, readings, ct_rounds, [read_ct(r, geo, zones) for r in ct_rounds], geo, player_names(bundles)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.layer3_reads.player_habits", description=__doc__.split("\n\n")[0])
    ap.add_argument("demos", nargs="+")
    ap.add_argument("--roster", type=Path, required=True, help="file: the first token of each line is a steamid")
    args = ap.parse_args(argv)
    roster = read_roster(args.roster)
    t_rounds, readings, ct_rounds, ct_readings, geo, names = _load(args.demos, roster)
    judged = judge_players(t_specs(t_rounds, readings) + ct_specs(ct_rounds, ct_readings, geo), roster, names)
    for p, power in detectable(judged, t_rounds, ct_rounds).items():
        n, gap = power["rounds"], power["gap"]
        print(f"\n{names.get(p, p)}: {n['T']} T rounds, {n['CT']} CT rounds, {power['tried']} tendencies tried; "
              f"a {config.TACTICS_PLAYER_HABIT_POWER_SHARE:.0%} share is found only {gap['T']:.0%} (T) / "
              f"{gap['CT']:.0%} (CT) above his teammates'")
        for x in judged[p]:
            if x["level"]:
                print(f"  [{x['level']}] {x['side']}: {x['tendency']}: {x['k']} of {x['n']} ({x['k'] / x['n']:.0%}) vs "
                      f"{x['others_k']} of {x['others_n']} ({x['others_k'] / x['others_n']:.0%}); "
                      f"{x['demos']} demos, p {x['p']:.4f}, q {x['q']:.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
