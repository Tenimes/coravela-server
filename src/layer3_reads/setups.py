"""A team's setups: where its five stand at fixed moments of the round, grouped across rounds. The report reads the
T side this way; the CT side has its own read (ct_setups.py: who holds which area once set), which the CLI prints.

At each of SETUP_TIMES (round seconds after freeze end), every round with at least SETUP_MIN_ALIVE of the side
alive gives a shape (shapes.shape_at: each living player's region). Two shapes are as far apart as the fewest
region-to-region moves that turn one into the other (shapes.moves, each player capped at TACTICS_MOVE_CAP), so
"2 B Ramp 2 Mid 1 A Main" and "1 B Ramp 3 Mid 1 A Main" are one move apart. Rounds are grouped by average
linkage cut at SETUP_CUT_MOVES; a group of SETUP_MIN_ROUNDS or more is a setup. Each setup is shown by its most
typical round (the medoid), with who stood where (each player's region in the setup's rounds) and the side's
record in those rounds. Counts only: no claim that a setup is a habit.

    python -m src.layer3_reads.setups data/*.dem --team-of Krabeni [--routes N] [--throws smoke --eps 300]
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform

from src import config
from src.clock import clock
from src.layer2_round.model import TRound
from src.layer2_round.shapes import Shape, describe, moves, shape_at
from src.layer2_round.tactical_map import TacticalMap


@dataclass
class Setup:
    side: str
    t: float
    rounds: list[str]                      # round keys
    shape: str                             # the medoid round's shape, described
    players: dict[str, Counter]            # player -> regions he stood in at t, over the setup's rounds
    won: int                               # rounds the side won among them
    known: int                             # rounds whose winner is known


def _tracks(r: TRound, side: str) -> TRound | None:
    return r if side == "T" else r.ct


def _shapes(rounds: list[TRound], side: str, t: float) -> list[tuple[TRound, Shape]]:
    out = []
    for r in rounds:
        tr = _tracks(r, side)
        if tr is None or not len(tr.times) or tr.times[-1] < t:
            continue
        shape = tuple(s for s in shape_at(tr, t) if s.alive)
        if len(shape) >= config.SETUP_MIN_ALIVE:
            out.append((r, shape))
    return out


def setups(rounds: list[TRound], tmap: TacticalMap, side: str, t: float,
           names: dict[str, str] | None = None) -> tuple[list[Setup], int]:
    """(setups at round second t, most rounds first; how many rounds were read)."""
    pairs = _shapes(rounds, side, t)
    if len(pairs) < config.SETUP_MIN_ROUNDS:
        return [], len(pairs)
    n = len(pairs)
    dist = np.zeros((n, n))
    for i in range(n):
        for j in range(i + 1, n):
            dist[i, j] = dist[j, i] = moves(pairs[i][1], pairs[j][1], tmap)
    labels = fcluster(linkage(squareform(dist), method="average"), t=config.SETUP_CUT_MOVES, criterion="distance")
    names = names or {}
    out = []
    for lab in np.unique(labels):
        idx = np.flatnonzero(labels == lab)
        if len(idx) < config.SETUP_MIN_ROUNDS:
            continue
        medoid = int(idx[np.argmin(dist[np.ix_(idx, idx)].sum(axis=1))])
        players: dict[str, Counter] = {}
        for k in idx:
            for slot in pairs[k][1]:
                players.setdefault(names.get(slot.player, slot.player), Counter())[slot.region] += 1
        results = [pairs[k][0].won for k in idx if pairs[k][0].won is not None]
        won = sum(bool(w) == (side == "T") for w in results)
        out.append(Setup(side, t, [pairs[k][0].key for k in idx], describe(pairs[medoid][1]), players, won,
                         len(results)))
    out.sort(key=lambda s: -len(s.rounds))
    return out, n


def setup_text(s: Setup, read: int) -> list[str]:
    """Lines for one setup: the shape and its count, then who stood where."""
    head = (f"{s.shape}: {len(s.rounds)} of {read} rounds" +
            (f", won {s.won} of {s.known}" if s.known else ""))
    who = []
    for player, regions in sorted(s.players.items(), key=lambda kv: -sum(kv[1].values())):
        region, k = regions.most_common(1)[0]
        who.append(f"{player} {region} {k}/{len(s.rounds)}")
    return [head, "    " + ", ".join(who)]


def _main(argv: list[str]) -> int:
    from src.layer2_round.demo_rounds import player_names, rosters, team_ct_rounds, team_t_rounds, with_layer1
    from src.layer2_round.geometry import nav_geometry
    from src.layer2_round.positions import route, route_text
    from src.layer2_round.tactical_map import load_tactical_map
    from src.layer3_reads.ct_setups import ct_setup_text, ct_setups
    from src.pipeline import load_demo_bundle
    ap = argparse.ArgumentParser(description="A team's setups (T and CT) and, optionally, its players' routes.")
    ap.add_argument("demos", nargs="+")
    ap.add_argument("--team-of", required=True, help="a player's name: his team in each demo is the one read")
    ap.add_argument("--routes", type=int, default=0, help="also print the routes of the first N T rounds (runs layer 1)")
    ap.add_argument("--ct-story", type=int, default=0, help="also print the CT history of the first N CT rounds")
    ap.add_argument("--throws", help="also group the T side's grenades of this kind (smoke, molotov, flash, he)")
    ap.add_argument("--eps", type=float, help="--throws: tolerance in units (default: the kind's lineup spread)")
    ap.add_argument("--min-rounds", type=int, default=2, help="--throws: show groups thrown in this many rounds")
    args = ap.parse_args(argv)
    bundles = [load_demo_bundle(d) for d in args.demos]
    if args.routes:
        bundles = [with_layer1(b) for b in bundles]
    names = player_names(bundles)
    geo = nav_geometry(load_tactical_map(bundles[0].map_name))
    t_rounds, ct_rounds = [], []
    for b in bundles:
        mine = {sid for sid, n in names.items() if n == args.team_of}
        team = next((ros for ros in rosters(b).values() if ros & mine), None)
        if team is None:
            print(f"{b.demo_path.stem}: {args.team_of} not found")
            continue
        t_rounds += team_t_rounds(b, set(team), geo, tag=b.demo_path.stem)
        ct_rounds += team_ct_rounds(b, set(team), geo, tag=b.demo_path.stem)
    print(f"\n== T side, {len(t_rounds)} rounds ==")
    for t in config.SETUP_TIMES:
        found, read = setups(t_rounds, geo.tmap, "T", t, names)
        covered = sum(len(s.rounds) for s in found)
        print(f"-- at {clock(t)} on the clock ({read} rounds read, {covered} in a setup)")
        for s in found:
            print("\n".join("  " + line for line in setup_text(s, read)))
    found, read = ct_setups(ct_rounds, geo)
    print(f"\n== CT side, {len(ct_rounds)} rounds: who holds which area once set ({read} read, "
          f"{sum(len(s.rounds) for s in found)} in a setup, {sum(s.exact for s in found)} exactly) ==")
    for s in found:
        print("\n".join("  " + line for line in ct_setup_text(s, lambda p: names.get(p, p), clock)))
    if args.throws:
        from src.layer2_round.lineups import group_throws, throw_log
        log = throw_log(t_rounds, geo.tmap)
        groups = group_throws(log, args.throws, args.eps, args.min_rounds)
        print(f"\n== T {args.throws}s: {sum(t.kind == args.throws for t in log)} thrown, {len(groups)} spots in "
              f"{args.min_rounds}+ rounds ==")
        for g in groups:
            throwers = Counter(names.get(t.thrower, t.thrower) for t in g if t.thrower)
            land = Counter(t.land_region for t in g).most_common(1)[0][0]
            frm = Counter(t.throw_region for t in g if t.throw_region).most_common(1)
            print(f"  {frm[0][0] if frm else '?'} > {land}: {len({t.round for t in g})} rounds, "
                  f"median {np.median([t.throw_t for t in g]):.0f}s, by " +
                  ", ".join(f"{p} {n}" for p, n in throwers.most_common(3)))
    if args.ct_story:
        from src.layer2_round.ct_round import read_ct
        from src.layer2_round.ct_story import ct_story
        for r in ct_rounds[: args.ct_story]:
            print(f"\n{r.key} (CT)")
            for line in ct_story(r, read_ct(r, geo, geo.zones), geo, names):
                print("  " + line)
    for r in t_rounds[: args.routes]:
        print(f"\n{r.key}")
        for p in r.players:
            print(f"  {names.get(p, p)}: {route_text(route(r, p), r.plant[0] if r.plant else None)}")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
