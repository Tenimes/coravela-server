"""How often each trigger fired on a team's rounds:

    python -m src.layer2_round.triggers data/*.dem --roster roster.txt [--side T|CT|both] [--out triggers.json]
        [--whole-round]

`--roster`: the team's steamids (comma or newline separated). Per trigger and variant: the rounds it fired in out of
N and the median first time, before the plant (the tell engine's horizon) unless `--whole-round`; then the round
conditions. `--out` writes every round's record (triggers and conditions)."""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

from src.layer2_round.triggers.demo import demo_triggers
from src.layer2_round.triggers.model import CONDITIONS, SPECS, Trigger
from src.layer2_round.triggers.round import first_times


def _firsts(rec: dict, whole: bool) -> dict[str, float]:
    plant = rec["plant"]["t"] if rec["plant"] and not whole else float("inf")
    trig = [Trigger(x["id"], x["variant"], x["t"], x["side"], x["perceived_by"]) for x in rec["triggers"]]
    return first_times(trig, plant)


def summary(records: list[dict], whole: bool = False) -> list[tuple[str, int, float]]:
    """(trigger[:variant], rounds fired, median first time), in SPECS order."""
    by_key: dict[str, list[float]] = {}
    for rec in records:
        for k, t in _firsts(rec, whole).items():
            by_key.setdefault(k, []).append(t)
    order = {tid: i for i, tid in enumerate(SPECS)}
    keys = sorted(by_key, key=lambda k: (order[k.split(":")[0]], k))
    return [(k, len(by_key[k]), statistics.median(by_key[k])) for k in keys]


def _print(side: str, records: list[dict], whole: bool) -> None:
    n = len(records)
    print(f"\n{side}: {n} rounds ({'whole round' if whole else 'before the plant'})")
    print(f"{'trigger':14} {'tier':4} {'name':30} {'rounds':>9} {'median s':>9}")
    for k, hits, med in summary(records, whole):
        s = SPECS[k.split(":")[0]]
        print(f"{k:14} {s.tier:4} {s.name:30} {hits:>4}/{n:<4} {med:>9.1f}")
    print("conditions:")
    for cid in CONDITIONS:
        values = Counter(json.dumps(r["conditions"].get(cid), sort_keys=True) for r in records)
        print(f"  {cid:4} " + ", ".join(f"{v} {c}" for v, c in values.most_common()))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True)
    ap.add_argument("--side", choices=("T", "CT", "both"), default="both")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--whole-round", action="store_true")
    args = ap.parse_args(argv)
    roster = {s.strip() for s in args.roster.read_text().replace("\n", ",").split(",") if s.strip()}
    sides = ("T", "CT") if args.side == "both" else (args.side,)
    out = {s: [] for s in sides}
    for path in args.demos:
        t0 = time.time()
        d = demo_triggers(path, roster)
        for s in sides:
            out[s] += d[s]
        print(f"{path.stem}: T {len(d['T'])}, CT {len(d['CT'])} rounds ({time.time() - t0:.1f} s)", flush=True)
    for s in sides:
        _print(s, out[s], args.whole_round)
    if args.out:
        args.out.write_text(json.dumps({"demos": [p.stem for p in args.demos], **out}, indent=1), encoding="utf-8")
        print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
