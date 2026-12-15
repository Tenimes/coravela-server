"""Pack the team's demos for the app's replay ahead of time (the job's last step), so a round's first open is fast;
and make the Ask chat's analyst data ready after the team's facts (`--analyst`), so a coach's first lookup or
situation search does not wait for it.

    python -m src.app.pipeline.warm data/a.dem data/b.dem
    python -m src.app.pipeline.warm --analyst workspace/teams/<id>/team.json

Each demo goes through the replay's own `rounds.demo_rounds` (one bundle load, then its cache under output/.cache);
a demo already packed by the current code only reads that cache back. `analyst(team_id)` builds the lookup API's
rounds (src/app/analyst/rounds.prepare: from the facts and those packed rounds) and the situation search's index
of every map (src/app/analyst/similar_cache.index), each cached on disk and kept while its inputs stay the same; the
app also runs it for every team in a background thread when it starts (src/app/server.py), which then holds the
indexes in memory. A team without facts is skipped."""
from __future__ import annotations

import argparse
import logging
import threading
from pathlib import Path

from src.app import workspace
from src.app.api import rounds

_LOG = logging.getLogger(__name__)


def analyst(team_id: str) -> bool:
    """The team's analyst data ready (module doc); False when the team has no facts yet."""
    from src.app.analyst import rounds as analyst_rounds
    from src.app.analyst import similar_cache, similar_next
    if not workspace.result_path(team_id, workspace.GENERAL, "facts").is_file():
        return False
    analyst_rounds.prepare(team_id, workspace.root())
    similar_next.facts(team_id)
    tj, _, _ = similar_cache.team_info(team_id)
    for m in similar_cache.team_maps(tj):
        try:
            similar_cache.index(team_id, m)
        except similar_cache.SimilarError as e:      # no demo of the map on disk: nothing to search there
            _LOG.info("analyst warm: %s", e)
    return True


def analyst_all() -> threading.Thread:
    """`analyst` for every team of the workspace, one after another, in a daemon thread (the app's start: a failure is
    logged, never raised)."""
    def run() -> None:
        base = workspace.teams_dir()
        for p in sorted(base.glob("*/team.json")) if base.exists() else []:
            if not workspace.visible(p.parent.name):       # a bundle's team its client does not see
                continue
            try:
                analyst(p.parent.name)
            except Exception:  # noqa: BLE001 -- warming is a convenience: the first question builds it otherwise
                _LOG.exception("analyst warm: team %s", p.parent.name)
    t = threading.Thread(target=run, name="analyst-warm", daemon=True)
    t.start()
    return t


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.app.pipeline.warm", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("demos", nargs="*", type=Path)
    ap.add_argument("--analyst", type=Path, metavar="TEAM_JSON", help="the team whose analyst data to make ready")
    args = ap.parse_args(argv)
    for demo in args.demos:
        n = len(rounds.demo_rounds(demo)["rounds"])
        print(f"{demo.name}: {n} rounds ready for the replay")
    if args.analyst:
        tj = args.analyst.resolve()
        workspace.set_root(tj.parent.parent.parent)
        ready = analyst(tj.parent.name)
        print(f"{tj.parent.name}: the analyst's rounds {'ready' if ready else 'skipped (no facts yet)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
