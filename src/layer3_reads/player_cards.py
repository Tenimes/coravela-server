"""Per-player profiles over a team's T rounds (the scouting report's player cards).

For every roster player: rounds played, how often they were the entry (per site, died, traded), carried the
bomb, lurked (where), played the other site, held an AWP; opening duels taken and won (and where); kills and deaths per
round and how often they died first, where they die and where their killer stood; grenades thrown per round by kind
and the lineups they throw most;
where they stood before the commit (modal regions, and their positions at the commit for the map, in game
units, with the site the round went to); their main gun per round type. Clutches are clutches.py's. Counts only: shares are computed by the page, never stated as habits
(habits.py decides what passes the bar).
"""
from __future__ import annotations

from collections import Counter

from src import config

from src.layer2_round.lineups import Throw
from src.layer2_round.model import TRound
from src.layer2_round.round_reading import RoundReading

GRENADE_KINDS = ("smoke", "flash", "molotov", "he")


def player_profiles(rounds: list[TRound], readings: list[RoundReading], throws: dict[str, list[Throw]],
                    roster: set[str], top_lineups: int = 3) -> list[dict]:
    """One profile per roster player who played at least one of these T rounds, most rounds first."""
    by_key = {r.key: r for r in rounds}
    pairs = [(by_key[rd.key], rd) for rd in readings if rd.key in by_key]
    out = []
    for p in roster:
        mine = [(r, rd) for r, rd in pairs if p in r.players]
        if mine:
            out.append({"player": p, "rounds": len(mine), **_roles(p, mine), **_duels(p, mine),
                        **_utility(p, mine, throws, top_lineups), **_positions(p, mine),
                        **_guns(p, mine), **_way_out(p, mine)})
    return sorted(out, key=lambda x: -x["rounds"])


def _roles(p: str, mine: list[tuple[TRound, RoundReading]]) -> dict:
    entries = [rd for _, rd in mine if rd.roles.entry == p and rd.primary is not None]
    lurks = [lk for _, rd in mine for lk in rd.roles.lurkers if lk.player == p]
    return {
        "entry": len(entries), "entry_sites": dict(Counter(rd.primary.site for rd in entries)),
        "entry_died": sum(rd.roles.entry_died for rd in entries),
        "entry_traded": sum(rd.roles.entry_died and rd.roles.traded_by is not None for rd in entries),
        "bomb": sum(rd.roles.bomb == p for _, rd in mine),
        "lurk": len(lurks), "lurk_regions": dict(Counter(lk.region for lk in lurks).most_common(3)),
        "other_site": sum(p in rd.roles.o_players for _, rd in mine),
        "sniper": sum(any(s[0] == p for s in rd.roles.snipers) for _, rd in mine),
    }


def _duels(p: str, mine: list[tuple[TRound, RoundReading]]) -> dict:
    opening = [rd.opening for _, rd in mine if rd.opening is not None and rd.opening.player == p]
    first_deaths = 0
    for r, _ in mine:
        team_deaths = sorted((d for d in r.deaths if d.player in r.players), key=lambda d: d.t)
        first_deaths += bool(team_deaths) and team_deaths[0].player == p
    return {
        "opening": len(opening), "opening_won": sum(c.kind == "kill" for c in opening),
        "opening_at": _opening_at(opening), **_deaths(p, mine),
        "kills": sum(c.player == p and c.kind == "kill" for r, _ in mine for c in r.contacts),
        "deaths": sum(r.death_t(p) is not None for r, _ in mine),
        "first_death": first_deaths,
        "survived": sum(r.death_t(p) is None for r, _ in mine),
    }


def _deaths(p: str, mine: list[tuple[TRound, RoundReading]]) -> dict:
    """Where he dies (his region at the death) and where the CT who killed him stood (the CT tracks at that time),
    the three most common of each."""
    died, killer = Counter(), Counter()
    for r, _ in mine:
        for c in r.contacts:
            if c.player != p or c.kind != "death":
                continue
            died[c.region] += 1
            ct = r.ct
            if c.other and ct is not None and c.other in ct.regions:
                killer[str(ct.regions[c.other][ct.sample(c.t)])] += 1
    return {"died_at": [{"region": k, "k": v} for k, v in died.most_common(3)],
            "killed_from": [{"region": k, "k": v} for k, v in killer.most_common(3)]}


def _opening_at(opening: list) -> list[dict]:
    """Where the player took his opening duels: per region, taken, won and the median time (seconds after freeze end)."""
    per: dict[str, list] = {}
    for c in opening:
        per.setdefault(c.region, []).append(c)
    rows = [{"region": reg, "n": len(cs), "won": sum(c.kind == "kill" for c in cs),
             "t": sorted(c.t for c in cs)[len(cs) // 2]} for reg, cs in per.items()]
    return sorted(rows, key=lambda x: (-x["n"], x["region"]))[:3]


def _utility(p: str, mine: list[tuple[TRound, RoundReading]], throws: dict[str, list[Throw]], top: int) -> dict:
    """Grenades thrown before the plant (or the round end), per kind, and the recurring lineups thrown most."""
    kinds = Counter()
    for r, _ in mine:
        cut = r.plant[0] if r.plant is not None else r.end_t
        kinds.update(g.kind for g in r.grenades if g.thrower == p and g.throw_t <= cut and g.kind in GRENADE_KINDS)
    lineups = Counter(t.token for r, _ in mine for t in throws.get(r.key, []) if t.thrower == p)
    return {"grenades": {k: kinds.get(k, 0) for k in GRENADE_KINDS},
            "lineups": [{"id": tok, "rounds": n} for tok, n in lineups.most_common(top)]}


def _guns(p: str, mine: list[tuple[TRound, RoundReading]]) -> dict:
    """His main gun per buy (the firearm he held most while alive before the commit, or by TACTICS_ECON_GUN_SEC when
    there was none), the three most common per round type: gun preferences."""
    per: dict[str, Counter] = {}
    for r, rd in mine:
        if p not in r.weapon:
            continue
        cut = rd.commit_t if rd.commit_t is not None else config.TACTICS_ECON_GUN_SEC
        held = [str(w) for w, a, t in zip(r.weapon[p], r.alive[p], r.times)
                if a and t <= cut and config.WEAPON_KIND.get(str(w)) in config.FIREARM_KINDS]
        if held:
            per.setdefault(r.round_type_t, Counter())[Counter(held).most_common(1)[0][0]] += 1
    return {"guns": {buy: [{"gun": g, "k": k} for g, k in c.most_common(3)] for buy, c in per.items()}}


def _way_out(p: str, mine: list[tuple[TRound, RoundReading]]) -> dict:
    """Where he is CARD_WAY_OUT_SEC into the round (rounds he is alive then), the two most common places, and for
    each the way he usually got there: the regions of his route (positions.route: stays of POS_MIN_LEG_SEC or more)
    between spawn and that place, loops erased."""
    from src.layer2_round.positions import route
    at, ways = Counter(), {}
    for r, _ in mine:
        if r.death_t(p) is not None and r.death_t(p) < config.CARD_WAY_OUT_SEC:
            continue
        legs = [leg.region for leg in route(r, p) if leg.t0 < config.CARD_WAY_OUT_SEC]
        if not legs:
            continue
        path: list[str] = []
        for reg in legs:
            path = path[:path.index(reg) + 1] if reg in path else path + [reg]
        at[path[-1]] += 1
        ways.setdefault(path[-1], Counter())[" > ".join(path[1:-1])] += 1
    return {"ways_out": [{"region": reg, "k": k, "via": ways[reg].most_common(1)[0][0], "via_k": ways[reg].most_common(1)[0][1]}
                         for reg, k in at.most_common(2)], "ways_out_of": sum(at.values()),
            "ways_out_t": config.CARD_WAY_OUT_SEC}


def _positions(p: str, mine: list[tuple[TRound, RoundReading]]) -> dict:
    """Modal pre-commit regions and the player's spot at each commit (alive then), with the round's final site."""
    regions = Counter(rd.roles.default_pos[p] for _, rd in mine if rd.roles.default_pos.get(p))
    spots = []
    for r, rd in mine:
        if rd.commit_t is None or p not in r.pos:
            continue
        i = r.sample(rd.commit_t)
        if r.alive[p][i]:
            spots.append({"xy": [float(r.pos[p][i][0]), float(r.pos[p][i][1])], "site": rd.final_site, "key": r.key})
    return {"default_regions": dict(regions.most_common(3)), "spots": spots}
