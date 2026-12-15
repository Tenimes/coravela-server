r"""Play matching from the command line, the JSON only (designs/play_match_design.md):

    python -m src.layer3_reads.playmatch data/*fut*.dem --roster roster.txt --side T --out dir

`--roster`: the team's steamids (comma or newline separated). `--exclude-labels`: label files already answered (a fresh
label set shares no pair of rounds with them). Writes dir/playmatch_<side>.json without the playback
tracks; the review page (and the tracks) come from `python -m src.report.playmatch` with the same arguments.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.layer3_reads.playmatch.load import SIDES
from src.layer3_reads.playmatch.result import Stages, read_roster, result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True)
    ap.add_argument("--side", choices=SIDES, default="T")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--exclude-labels", nargs="+", type=Path, default=[], metavar="LABELS_JSON",
                    help="label files already answered: the new label set shares no pair of rounds with them")
    args = ap.parse_args()
    stages = Stages()
    res = result(args.demos, read_roster(args.roster), args.side, stages, args.exclude_labels)
    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / f"playmatch_{args.side}.json"
    out.write_text(json.dumps(res, separators=(",", ":")), encoding="utf-8")
    print(f"[playmatch] {len(res['plays'])} rounds, {len(res['matches'])} matches listed, {len(res['nodes'])} nodes -> {out} "
          f"({stages.total():.1f} s in total)")


if __name__ == "__main__":
    main()
