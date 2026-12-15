"""Each demo's own work, done once per demo and in parallel before the team's results (the job's "Prepare the
demos" step): the reads the builders keep per demo under output/.cache, for the team's roster and for the other team
of the demo (the field), so the builders that follow only read them back.

    python -m src.app.pipeline.prepare data/a.dem data/b.dem --roster roster.txt [--workers N]

Four passes: (0) per map, what all its demos share (the floor's sightlines, walking distances, nav fields), built
once rather than by every worker at once; (1) per demo, in a process pool: area control, the fog, triggers,
indicators, what each side knew, the CT holds and pushes, the plays and setup moments, the packed rounds and tracks;
(2) per map, the opening utility learned over the map's demos together (rotations/openers.py; it needs every demo of
the map); (3) per demo again, in the pool, the plan changes that read those openers. Every read is the builders' own
function with the builders' own arguments: the cache files are the ones they would write themselves, so their
results do not change. A demo already read by the current code and roster costs only the cache lookups."""
from __future__ import annotations

import argparse
import os
import time
from collections import defaultdict
from pathlib import Path

from src import workers
from src.app.pipeline import parallel


def _rosters(path: Path, roster: frozenset[str]) -> tuple[frozenset[str], frozenset[str]]:
    """The team's roster and the demo's other team, as the builders tell them apart (playmatch/load.py)."""
    from src.layer3_reads.playmatch.load import opponents
    return roster, frozenset(opponents([path], set(roster))[path.stem])


def map_of(path: Path) -> str:
    """The demo's map, from its parse's cache (intake parsed it) or, without it, from the demo."""
    from src.pipeline import CACHE_DIR, _cache_key, load_demo_bundle
    info = CACHE_DIR / f"{_cache_key(path)}_info.txt"
    return info.read_text().strip() if info.exists() else load_demo_bundle(path).map_name


def map_setup(map_name: str) -> float:
    """Pass 0 for one map: what every demo of the map reads and the first one would build (the floor's sightlines,
    the walking distances, the nav fields of the sites), built once before the demos run side by side; seconds."""
    from src.data.control import control_tools
    from src.data.nav_manager import NavManager
    from src.layer2_round.fog import fog_map
    from src.layer2_round.geometry import nav_geometry
    from src.layer2_round.tactical_map import load_tactical_map
    start = time.perf_counter()
    control_tools(map_name)
    fog_map(map_name)
    nav_geometry(load_tactical_map(map_name))
    NavManager.all_pairs(map_name)
    NavManager.save_cache()
    return time.perf_counter() - start


READ_MARK = "[prepare] read "      # a demo's pass 1 has ended (the job runner counts these lines)


def demo_reads(job: tuple[str, tuple[str, ...]]) -> tuple[str, str, float]:
    """Pass 1 for one demo: (stem, map, seconds)."""
    from src.app.api.rounds import demo_rounds
    from src.layer2_round.ct_holds_demo import demo_ct_holds
    from src.layer2_round.ct_pushes_demo import demo_ct_pushes
    from src.layer2_round.triggers.demo import demo_triggers
    from src.layer3_reads.indicators.extract import demo_indicators
    from src.layer3_reads.indicators.own import demo_knowledge
    from src.layer3_reads.playmatch.formation_setup import moments
    from src.pipeline import load_demo_bundle
    from src.report import review_rounds
    from src.report.playmatch import _demo_tracks
    start = time.perf_counter()
    path, roster = Path(job[0]), frozenset(job[1])
    bundle = load_demo_bundle(path)
    map_name, keys = bundle.map_name, {f"{path.stem}:{int(r) + 1}" for r in bundle.mv["round"].unique()}
    del bundle
    for who in _rosters(path, roster):
        demo_triggers(path, set(who))
        demo_indicators(path, set(who))
        demo_knowledge(path, set(who))
        demo_ct_pushes(path, set(who))
    for side in ("CT", "T"):
        demo_ct_holds(path, set(roster), side)
    moments([path])
    demo_rounds(path)
    review_rounds.rounds([path], keys)            # every round packed: the pages' builders then only read them
    _demo_tracks(path, keys, set(roster))
    print(f"{READ_MARK}{path.stem}", flush=True)       # as it ends (the pool's results come back together): the job's progress
    return path.stem, map_name, time.perf_counter() - start


def map_openers(job: tuple[tuple[str, ...], tuple[str, ...]]) -> dict:
    """Pass 2 for one map's demos: {demo stem: its Openers}."""
    from src.layer3_reads.playmatch.load import opponents
    from src.layer3_reads.rotations.openers import map_openers as learn
    demos, roster = [Path(d) for d in job[0]], set(job[1])
    return learn(demos, roster, opponents(demos, roster))


def demo_plans(job: tuple[str, tuple[str, ...], object]) -> str:
    """Pass 3 for one demo: the plan changes of both teams with the map's openers."""
    from src.layer3_reads.rotations.extract import demo_plans as plans
    path, roster, openers = Path(job[0]), frozenset(job[1]), job[2]
    for who in _rosters(path, roster):
        plans(path, set(who), openers)
    return path.stem


def prepare(demos: list[Path], roster: set[str], n: int) -> dict[str, float]:
    """Every pass over the demos (module doc); {demo stem: seconds of its pass 1}."""
    team = tuple(sorted(roster))
    order = sorted(demos, key=lambda d: -d.stat().st_size)          # the longest first: the pool ends together
    maps = sorted({map_of(d) for d in order})
    for m, sec in zip(maps, workers.run_map(map_setup, maps, n)):
        print(f"[prepare] {m}: the map's own reads {sec:.0f} s (once per map)", flush=True)
    done = workers.run_map(demo_reads, [(str(d), team) for d in order], n)
    by_map: dict[str, list[str]] = defaultdict(list)
    for d, (stem, map_name, seconds) in zip(order, done):
        by_map[map_name].append(str(d))
        print(f"[prepare] {stem}: {seconds:.0f} s", flush=True)
    learned = workers.run_map(map_openers, [(tuple(v), team) for v in by_map.values()], n)
    openers = {stem: o for per_map in learned for stem, o in per_map.items()}
    workers.run_map(demo_plans, [(str(d), team, openers.get(d.stem)) for d in order], n)
    return {stem: s for stem, _, s in done}


def main(argv: list[str] | None = None) -> int:
    from src.layer3_reads.playmatch.result import read_roster
    ap = argparse.ArgumentParser(prog="python -m src.app.pipeline.prepare", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True)
    ap.add_argument("--workers", type=int, help="processes at once (default: the job's share, else "
                                                 "config.APP_PIPELINE_WORKERS)")
    args = ap.parse_args(argv)
    start = time.perf_counter()
    if args.workers is None:              # the job runner says how many (CORAVELA_STEP_WORKERS), else the app's knob
        n = (workers.step_workers(len(args.demos)) if workers.ENV in os.environ
             else parallel.workers(len(args.demos)))
    else:
        n = args.workers
    print(f"[prepare] {len(args.demos)} demos, {n} at once", flush=True)
    prepare(args.demos, read_roster(args.roster), n)
    print(f"[prepare] done in {time.perf_counter() - start:.0f} s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
