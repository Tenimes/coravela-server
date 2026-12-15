r"""The tell engine on a team's demos: the reads (the coach's fixed questions, against the other teams of the same
matches) and the leads (the open search), with the rounds behind each.

    python -m src.layer3_reads.tells data/*.dem --roster roster.txt --out tells.json [--runs 250]

`--roster`: a file with the team's steamids (comma or newline separated); its T rounds are read (TELLS_ROSTER_MIN of
them on the T side), and their opponents' T rounds are the field. `--out` writes everything the coach viewer's
reads mode shows (`python -m src.viewer ... --tells tells.json`; the scouting report that also read it is archived).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src import config
from src.pipeline import load_demo_bundle
from src.layer1_states.engine import compute_macrostates
from src.layer3_reads.tells.inputs import demo_inputs
from src.layer3_reads.tells.reads import reads
from src.layer3_reads.tells.wording import read_sentence, record
from src.layer3_reads.tells.lead_search import search


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path("tells.json"))
    ap.add_argument("--runs", type=int, default=None)
    ap.add_argument("--show", type=int, default=25)
    args = ap.parse_args()
    roster = {s.strip() for s in args.roster.read_text().replace("\n", ",").split(",") if s.strip()}
    rounds, field = [], []
    for path in args.demos:
        bundle = load_demo_bundle(path)
        mv, _ = compute_macrostates(bundle)
        rounds += demo_inputs(bundle, mv, roster)
        field += demo_inputs(bundle, mv, roster, field=True)
        print(f"[tells] {path.stem}: {len(rounds)} rounds so far, {len(field)} of the other teams", flush=True)
    found = reads(rounds, field)
    for x in found:
        x["sentence"] = read_sentence(x)
    leads, tb = search(rounds, args.runs, field_rounds=field)
    out = {"rounds": len(rounds), "field_rounds": len(field), "reads": found,
           "pairs": len(tb.cues) * len(config.TELLS_CLASSES), "leads": [record(t, tb) for t in leads]}
    args.out.write_text(json.dumps(out, indent=1))
    for x in found[:args.show]:
        print(x["sentence"])
    print(f"{len(found)} reads, {sum(t['q'] <= config.TELLS_LEAD_Q for t in leads)} leads over {len(rounds)} rounds: "
          f"{args.out}")


if __name__ == "__main__":
    main()
