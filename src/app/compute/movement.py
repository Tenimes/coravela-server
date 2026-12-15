r"""How the team moves on one map, per side, each number next to the other teams (their opponents in the same demos,
on the same side): the Team overview's movement panel and the Map overview's movement maps.

    python -m src.app.compute.movement data/*.dem --roster roster.txt --out workspace/teams/<id>/results
    python -m src.app.compute.movement --team workspace/teams/<id>/team.json

writes results/<map>/movement_T.json and _CT.json, and results/general/movement.json: every map's rounds read
together for the Team overview (each round on its own map's geometry; the key areas then Mid, an A entrance, a B
entrance and on CT T ground, no heat). Every round is read up to the plant (or its end), living players
only, distances on foot (the region matrix of nav_geometry, AGENTS 1.7):
  reach    when the side's first player stood in each key area (and how often by APP_MOVE_EARLY_SEC): Mid (the editor's mid regions that are nobody's
           ground), each T entrance of a site (A Main, Donut, Ramp, Cave on Ancient); on CT also T ground
  spread   the mean distance on foot between the living players (APP_MOVE_MIN_ALIVE or more), every APP_MOVE_BIN_SEC
  shape    at each APP_MOVE_SHAPE_AT_SEC: a pack (all but one within APP_MOVE_PACK_U of each other, chained), a split
           (two groups of two or more) or spread out
  lanes    where each player stood APP_MOVE_LANE_SEC in: spawn, or the region editor's A / Mid / B
  ground   the regions outside their spawn that one of them had stood in, every APP_MOVE_BIN_SEC
  stop     the first moment after leaving spawn (pace.py) when no more than APP_MOVE_STILL_MOVING of them ran
           (APP_MOVE_STILL_SPEED) for APP_MOVE_STILL_SEC; on T against the hit (pace.py): a default then a hit when
           the stop came APP_MOVE_DEFAULT_WAIT_SEC or more before it, else a straight hit (shares of the rounds with a hit)
  lurk     (T) the rounds with a lurker in the site attempt (layer 2's round roles)
  rotate   (CT) in the rounds the Ts hit a site: when the first CT who was elsewhere at the hit reached it, and the
           trips on foot of the CT reading's rotations to it from the hit on (ct_round.py)
  heat     where they spent the first APP_MOVE_PHASES_SEC[0] s, up to [1], and after (movement_heat.py)
`findings` are the gaps to the other teams that are large for their counts, largest first, with the rounds behind
each (the page opens them in the replay)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from src import config
from src.app.compute import movement_heat, movement_words
from src.app.compute.data import MapRounds, TeamRounds, map_key, parser, rate, spread, stamp, team_from_args, write
from src.app.compute.pace import t_row
from src.layer2_round.ct_round import area, read_ct, rotation_route
from src.layer2_round.geometry import Geometry, nav_geometry
from src.layer2_round.model import TRound
from src.layer2_round.tactical_map import CONTESTED, SITES, load_tactical_map

LANES = ("Spawn", "A", "Mid", "B")
SHAPES = ("pack", "split", "loose")


@dataclass
class Side:
    """One round of one side: `tr` the side's players, `r` the round (the T side's record), `limit` the plant or end;
    its map's rounds, geometry and the side's spawn, so the rounds of several maps can be read together."""
    key: str
    tr: TRound
    r: TRound
    limit: float
    mr: MapRounds
    geo: Geometry
    spawn: frozenset[str]

    def live(self, p: str) -> np.ndarray:
        return np.asarray(self.tr.alive[p], dtype=bool) & (self.tr.times <= self.limit)

    def at(self, t: float) -> int | None:
        """The sample at t, None when t is past the plant or the round."""
        return None if t > self.limit or t > self.tr.times[-1] else self.tr.sample(t)


def side_rounds(mr: MapRounds, side: str, geo: Geometry) -> dict[str, list[Side]]:
    """{"team": [...], "others": [...]}: the team's rounds on `side` and the other teams' on the same side."""
    spawn = geo.zones.spawn_t if side == "T" else geo.zones.spawn_ct

    def one(r: TRound, tr: TRound | None) -> Side | None:
        if tr is None or not tr.players or not len(tr.times):
            return None
        return Side(r.key, tr, r, float(r.plant[0]) if r.plant else float(r.end_t or tr.times[-1]), mr, geo, spawn)
    pick = (lambda r: r) if side == "T" else (lambda r: r.ct)
    mine, other = (mr.t, mr.ct) if side == "T" else (mr.ct, mr.t)
    return {w: [s for s in (one(r, pick(r)) for r in rs) if s is not None] for w, rs in (("team", mine), ("others", other))}


# ── key areas ──────────────────────────────────────────────────────────────────────────────────────────────────

def key_areas(geo: Geometry, side: str) -> list[tuple[str, str, frozenset[str]]]:
    """(id, label, regions): Mid (mid regions nobody's ground), each T entrance by its printed name, on CT T ground."""
    tm, z = geo.tmap, geo.zones
    out = [("mid", "Mid", frozenset(n for n in z.mid if tm.flags[n].side == CONTESTED))]
    for s in SITES:
        for e in sorted({z.entry_name.get(n, n) for n in z.entry[s]}):
            out.append((e.lower().replace(" ", "_"), e, frozenset(n for n in z.entry[s] if z.entry_name.get(n, n) == e)))
    if side == "CT":
        out.append(("t_ground", "T ground", frozenset(tm.territory("T") - z.spawn_t)))
    return [a for a in out if a[2]]


def generic_areas(geo: Geometry, side: str) -> list[tuple[str, str, frozenset[str]]]:
    """The key areas every map has, for rounds of several maps read together: Mid; on T each site's entrance (all of
    its T entrances), on CT T ground."""
    z = geo.zones
    by = {a[0]: a for a in key_areas(geo, side)}
    out = [by.get("mid")]
    if side == "T":
        out += [(f"{s.lower()}_entrance", f"{s}'s entrance", frozenset(z.entry[s])) for s in SITES]
    else:
        # the regions by the sites are where a CT setup stands (a CT reaches them nearly every round): not a push.
        # How many hold each site is the lanes' (the panel's "Players holding each site")
        out.append(by.get("t_ground"))
    return [a for a in out if a and a[2]]


def first_in(s: Side, regions: frozenset[str]) -> float | None:
    """When the side's first living player stood in one of `regions` (None: nobody, up to the plant or the end)."""
    best = None
    want = list(regions)
    for p in s.tr.players:
        m = s.live(p) & np.isin(np.asarray(s.tr.regions[p], dtype=object), want)
        if m.any():
            t = float(s.tr.times[int(np.argmax(m))])
            best = t if best is None else min(best, t)
    return best


def reach(rounds: dict[str, list[Side]], side: str, areas=key_areas) -> list[dict]:
    """Each key area (`areas(geo, side)`, of each round's own map; the ids name the same area on every map)."""
    one = next(s for rs in rounds.values() for s in rs)
    out = []
    for aid, label, regions in areas(one.geo, side):
        row = {"id": aid, "label": label, "regions": sorted(regions)}
        own = lambda s: next((a[2] for a in areas(s.geo, side) if a[0] == aid), frozenset())  # noqa: E731
        for w, rs in rounds.items():
            ts = [(s.key, first_in(s, own(s))) for s in rs]
            got = [(k, t) for k, t in ts if t is not None]
            early = sum(t <= config.APP_MOVE_EARLY_SEC for _, t in got)
            row[w] = {"time": spread([t for _, t in got]), "reached": rate(len(got), len(rs)), "early": rate(early, len(rs)),
                      "rounds": sorted(([k, round(t, 1)] for k, t in got), key=lambda x: x[1])}
        out.append(row)
    return out


# ── spread, shape and ground over the round ───────────────────────────────────────────────────────────────────

def _living(s: Side, i: int) -> list[int]:
    """Region-matrix indexes of the living players at sample i."""
    idx = [s.geo.tmap.index.get(str(s.tr.regions[p][i])) for p in s.tr.players if s.tr.alive[p][i]]
    return [j for j in idx if j is not None]


def spread_at(s: Side, t: float) -> float | None:
    """Mean distance on foot between the living players at t (None: past the plant or too few alive)."""
    i = s.at(t)
    idx = [] if i is None else _living(s, i)
    if len(idx) < config.APP_MOVE_MIN_ALIVE:
        return None
    d = s.geo.rn[np.ix_(idx, idx)][np.triu_indices(len(idx), 1)]
    d = d[np.isfinite(d)]
    return float(d.mean()) if len(d) else None


def groups(idx: list[int], geo: Geometry) -> list[int]:
    """Group sizes, largest first: players within APP_MOVE_PACK_U on foot of each other, chained."""
    n = len(idx)
    near = geo.rn[np.ix_(idx, idx)] <= config.APP_MOVE_PACK_U
    seen, sizes = set(), []
    for a in range(n):
        if a in seen:
            continue
        stack, size = [a], 0
        seen.add(a)
        while stack:
            b = stack.pop()
            size += 1
            for c in np.flatnonzero(near[b]):
                if int(c) not in seen:
                    seen.add(int(c))
                    stack.append(int(c))
        sizes.append(size)
    return sorted(sizes, reverse=True)


def shape_of(sizes: list[int]) -> str:
    n = sum(sizes)
    if sizes[0] >= n - 1:
        return "pack"
    return "split" if sum(x >= 2 for x in sizes) >= 2 else "loose"


def shape_at(s: Side, t: float) -> str | None:
    i = s.at(t)
    idx = [] if i is None else _living(s, i)
    return shape_of(groups(idx, s.geo)) if len(idx) >= config.APP_MOVE_MIN_ALIVE else None


def ground_by(s: Side, bins: np.ndarray) -> list[int | None]:
    """Per bin, the regions outside their spawn that one of the living players had stood in (None past the plant)."""
    first: dict[str, float] = {}
    for p in s.tr.players:
        live = s.live(p)
        for reg, t in zip(np.asarray(s.tr.regions[p], dtype=object)[live], s.tr.times[live]):
            reg = str(reg)
            if reg not in s.spawn and reg not in first:
                first[reg] = float(t)
    ts = np.array(sorted(first.values()))
    return [None if t > s.limit else int(np.searchsorted(ts, t, side="right")) for t in bins]


def clock(rounds: dict[str, list[Side]]) -> dict:
    """Spread and ground every APP_MOVE_BIN_SEC up to APP_MOVE_CLOCK_SEC: median and middle half per bin."""
    bins = np.arange(0.0, config.APP_MOVE_CLOCK_SEC + 1e-9, config.APP_MOVE_BIN_SEC)
    out = {"t": [float(t) for t in bins]}
    for w, rs in rounds.items():
        sp = [[spread_at(s, t) for t in bins] for s in rs]
        gr = [ground_by(s, bins) for s in rs]
        out[w] = {"spread": [spread([r[j] for r in sp]) for j in range(len(bins))],
                  "ground": [spread([r[j] for r in gr]) for j in range(len(bins))]}
    return out


def shapes(rounds: dict[str, list[Side]]) -> list[dict]:
    out = []
    for t in config.APP_MOVE_SHAPE_AT_SEC:
        row = {"t": float(t)}
        for w, rs in rounds.items():
            got = [(s.key, shape_at(s, t)) for s in rs]
            got = [(k, x) for k, x in got if x is not None]
            row[w] = {x: rate(sum(y == x for _, y in got), len(got)) for x in SHAPES}
            row[w]["rounds"] = {x: [[k, float(t)] for k, y in got if y == x] for x in SHAPES}
        out.append(row)
    return out


# ── lanes ─────────────────────────────────────────────────────────────────────────────────────────────────────

def lane_of(region: str, geo: Geometry, spawn: frozenset[str]) -> str:
    if region in spawn:
        return "Spawn"
    g = geo.tmap.group_of(region)
    return g if g in LANES else "Mid"


def lanes(rounds: dict[str, list[Side]], team: TeamRounds) -> dict:
    """Per player of the team: his lane and region at APP_MOVE_LANE_SEC; per side of the table, the lanes' shares
    over every living player then."""
    t = config.APP_MOVE_LANE_SEC
    per: dict[str, dict] = {}
    total = {w: {x: 0 for x in LANES} for w in rounds}
    keys = {x: [] for x in LANES}
    for w, rs in rounds.items():
        for s in rs:
            i = s.at(t)
            if i is None:
                continue
            for p in s.tr.players:
                if not s.tr.alive[p][i]:
                    continue
                reg = str(s.tr.regions[p][i])
                ln = lane_of(reg, s.geo, s.spawn)
                total[w][ln] += 1
                if w == "team":
                    if not keys[ln] or keys[ln][-1][0] != s.key:
                        keys[ln].append([s.key, float(t)])
                    if p in team.players:
                        _count(per.setdefault(p, {"lanes": {}, "regions": {}, "rounds": {}, "n": 0}), ln, reg, s.key, t)
    shares = {w: {x: rate(v[x], sum(v.values())) for x in LANES} for w, v in total.items()}
    players = [{"id": p, "name": team.who(p), "standin": p in team.standins, "n": c["n"],
                "lanes": [{"lane": x, **rate(c["lanes"].get(x, 0), c["n"])} for x in LANES],
                "regions": [{"region": k, "k": v} for k, v in sorted(c["regions"].items(), key=lambda kv: -kv[1])[:3]],
                "rounds": c["rounds"]} for p, c in per.items()]
    players.sort(key=lambda x: (-x["n"], x["name"].lower()))
    return {"t": float(t), "team": shares["team"], "others": shares["others"], "players": players, "rounds": keys}


def _count(c: dict, lane: str, region: str, key: str, t: float) -> None:
    c["n"] += 1
    c["lanes"][lane] = c["lanes"].get(lane, 0) + 1
    c["regions"][region] = c["regions"].get(region, 0) + 1
    c["rounds"].setdefault(lane, []).append([key, float(t)])


# ── the stop, the hit, lurks ──────────────────────────────────────────────────────────────────────────────────

def stop(s: Side, start: float | None) -> float | None:
    """The first APP_MOVE_STILL_SEC stretch from max(start, APP_MOVE_STILL_FROM_SEC) up to the plant in which at most
    APP_MOVE_STILL_MOVING living players ran faster than APP_MOVE_STILL_SPEED; its start."""
    tr = s.tr
    alive = np.array([tr.alive[p] for p in tr.players], dtype=bool)
    fast = np.array([np.nan_to_num(np.asarray(tr.speed[p], dtype=float)) > config.APP_MOVE_STILL_SPEED
                     for p in tr.players]) & alive
    t0 = max(start or 0.0, config.APP_MOVE_STILL_FROM_SEC)
    still = (fast.sum(axis=0) <= config.APP_MOVE_STILL_MOVING) & (alive.sum(axis=0) > 0) \
        & (tr.times >= t0) & (tr.times <= s.limit)
    need = max(1, int(round(config.APP_MOVE_STILL_SEC * config.TACTICS_SAMPLE_HZ)))
    run = 0
    for i, ok in enumerate(still):
        run = run + 1 if ok else 0
        if run >= need:
            return float(tr.times[i - need + 1])
    return None


def tempo_kind(stop_t: float | None, hit: float | None) -> str:
    if hit is None:
        return "no hit"
    if stop_t is not None and hit - stop_t >= config.APP_MOVE_DEFAULT_WAIT_SEC:
        return "default"
    return "straight"


def stops(rounds: dict[str, list[Side]], side: str) -> dict:
    """The stop and, on T, the hit: default then hit, straight hit or no hit, each with its rounds."""
    out = {}
    for w, rs in rounds.items():
        rows = []
        for s in rs:
            row = t_row(s.mr, s.r, s.geo.zones.spawn_t) if side == "T" else {"spawn": None, "hit": None}
            st = stop(s, row["spawn"])
            rows.append((s.key, st, row["hit"], tempo_kind(st, row["hit"]) if side == "T" else None))
        block = {"stop": spread([x[1] for x in rows]), "n": len(rows),
                 "stopped": {"rounds": [[k, st] for k, st, _, _ in rows if st is not None]}}
        if side == "T":         # default and straight over the rounds with a hit (no hit is pace's)
            kinds = ("default", "straight", "no hit")
            hits = sum(r[3] != "no hit" for r in rows)
            block |= {x: rate(sum(r[3] == x for r in rows), hits if x != "no hit" else len(rows)) for x in kinds}
            block["wait"] = spread([h - st for _, st, h, kd in rows if kd == "default"])
            block["rounds"] = {x: [[k, st if x == "default" else h] for k, st, h, kd in rows if kd == x and (h or st)]
                               for x in kinds[:2]}
        out[w] = block
    return out


def lurks(rounds: dict[str, list[Side]], team: TeamRounds) -> dict:
    """(T) rounds with a lurker among the rounds with a site attempt (layer 2), where they lurked, who."""
    out = {}
    for w, rs in rounds.items():
        reads = [s.mr.reads.get(s.key) for s in rs]
        att = [rd for rd in reads if rd is not None and rd.primary is not None]
        with_lurk = [rd for rd in att if rd.roles.lurkers]
        regions, who = {}, {}
        for rd in with_lurk:
            for lk in rd.roles.lurkers:
                regions[lk.region] = regions.get(lk.region, 0) + 1
                who[lk.player] = who.get(lk.player, 0) + 1
        out[w] = {**rate(len(with_lurk), len(att)),
                  "regions": [{"region": k, "k": v} for k, v in sorted(regions.items(), key=lambda kv: -kv[1])[:3]],
                  "rounds": [[rd.key, float(rd.commit_t or 0.0)] for rd in with_lurk]}
        if w == "team":
            out[w]["players"] = [{"name": team.who(p), "k": v} for p, v in sorted(who.items(), key=lambda kv: -kv[1])]
    return out


# ── CT rotations ──────────────────────────────────────────────────────────────────────────────────────────────

def help_after(ct: TRound, hit_t: float, site: str, geo: Geometry) -> float | None:
    """Seconds from the Ts' hit on `site` to the first CT who was elsewhere at the hit (outside the site's area, the CT
    reading's A / Mid / B) standing in it; None when none of them came while alive."""
    i0 = ct.sample(hit_t)
    away = [p for p in ct.players if ct.alive[p][i0] and area(geo, str(ct.regions[p][i0])) != site]
    best = None
    for p in away:
        on = np.asarray(ct.alive[p], dtype=bool)[i0:] & np.array([area(geo, str(x)) == site for x in ct.regions[p][i0:]])
        if on.any():
            t = float(ct.times[i0 + int(np.argmax(on))]) - hit_t
            best = t if best is None else min(best, t)
    return best


def rotations(rounds: dict[str, list[Side]]) -> dict:
    """(CT) per side of the table, in the rounds the Ts hit a site (layer 2's primary attempt, one-man hits left out):
    the help (help_after) and whether it came before the plant; the trips on foot (rotation_route) of the CT reading's
    rotations to that site read at the hit or after it."""
    out = {}
    for w, rs in rounds.items():
        trips, help_, keys, hits, before = [], [], [], 0, 0
        for s in rs:
            rd = s.mr.reads.get(s.key)
            ep = rd.primary if rd is not None else None
            if ep is None or ep.solo:
                continue
            hits += 1
            gap = help_after(s.tr, ep.hit_t, ep.site, s.geo)
            if gap is not None:
                help_.append(gap)
                before += s.r.plant is None or ep.hit_t + gap <= s.r.plant[0]
                keys.append([s.key, round(float(ep.hit_t), 1)])
            for x in read_ct(s.r, s.geo, s.geo.zones).rotations:
                if x.dst == ep.site and x.t >= ep.hit_t:
                    secs = rotation_route(s.tr, x, s.geo)[1]
                    if secs is not None:
                        trips.append(secs)
        out[w] = {"hits": hits, "help": spread(help_), "came": rate(len(help_), hits),
                  "before_plant": rate(before, hits), "trip": spread(trips), "help_rounds": keys}
    return out


# ── the result ────────────────────────────────────────────────────────────────────────────────────────────────

def result(team: TeamRounds, mr: MapRounds, side: str) -> dict:
    geo = nav_geometry(load_tactical_map(mr.map_name))
    rounds = side_rounds(mr, side, geo)
    res = {"side": side, "map": map_key(mr.map_name), "map_name": mr.map_name,
           "n": {w: len(rs) for w, rs in rounds.items()}, "matches": len(mr.demos), **_read(rounds, side, team, key_areas),
           "heat": movement_heat.heat(rounds, mr.map_name, geo.zones.spawn_t if side == "T" else geo.zones.spawn_ct)}
    res["findings"] = movement_words.findings(res, team.name)
    return stamp(team, "movement") | res | {"rule": rule()}


def _read(rounds: dict[str, list[Side]], side: str, team: TeamRounds, areas) -> dict:
    """Every part but the heat (a map's own picture), for one map's rounds or every map's."""
    return {"reach": reach(rounds, side, areas), "clock": clock(rounds), "shapes": shapes(rounds),
            "lanes": lanes(rounds, team), "stop": stops(rounds, side),
            "lurk": lurks(rounds, team) if side == "T" else None,
            "rotations": rotations(rounds) if side == "CT" else None}


def general(team: TeamRounds) -> dict:
    """Every map's rounds read together, per side: the Team overview's movement (module doc)."""
    out = stamp(team, "movement") | {"maps": sorted(map_key(mr.map_name) for mr in team.maps.values()), "sides": {},
                                     "rule": rule()}
    for side in ("T", "CT"):
        rounds: dict[str, list[Side]] = {"team": [], "others": []}
        for mr in team.maps.values():
            for w, rs in side_rounds(mr, side, nav_geometry(load_tactical_map(mr.map_name))).items():
                rounds[w] += rs
        if not rounds["team"]:
            continue
        res = {"side": side, "n": {w: len(rs) for w, rs in rounds.items()},
               "matches": sum(len(mr.demos) for mr in team.maps.values()), **_read(rounds, side, team, generic_areas)}
        res["findings"] = movement_words.findings(res, team.name)
        out["sides"][side] = res
    return out


def rule() -> dict:
    return {k.removeprefix("APP_MOVE_").lower(): getattr(config, k) for k in dir(config) if k.startswith("APP_MOVE_")} \
        | {"round_sec": config.GAME_ROUND_TIME_SEC, "rotate_window": config.TACTICS_CT_ROTATE_WINDOW_SEC}


def main(argv: list[str] | None = None) -> int:
    args = parser("python -m src.app.compute.movement", __doc__).parse_args(argv)
    team = team_from_args(args)
    for mr in team.maps.values():
        for side in ("T", "CT"):
            res = result(team, mr, side)
            write(args.out / res["map"] / f"movement_{side}.json", res)
            for f in res["findings"]:
                print(f"  {side}: {f['text']}")
    write(args.out / "general" / "movement.json", general(team))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
