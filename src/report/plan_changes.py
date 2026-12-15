r"""The plan changes pages from the command line (designs/plan_changes_design.md):

    python -m src.report.plan_changes data/*fut*.dem --roster roster.txt --out dir [--side T|CT|both] [--layer1]

Finds each round's plan and its change (layer 2, src/layer2_round/plan_changes.py), searches what the other side could
see and what the changing side knew before each change, with Y = the change (src/layer3_reads/rotations/result.py:
any plan change, from where to where, then how), adds the rounds in full for the page's reviewer and writes
dir/plan_changes_<side>.json and dir/plan_changes_<side>.html for each side (the pages link to each other: the T and
CT tabs). Prints the counts against the field, every change, the top signs of each list and, with --layer1, the T
side against layer 1's Rotating macrostate (runs layer 1, ~30 s a demo).
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from src.clock import clock
from src.layer3_reads.indicators.result import level_rows
from src.layer3_reads.playmatch.result import Stages, read_roster
from src.layer3_reads.rotations.result import LISTS, SIDES, result
from src.layer3_reads.rotations.validate import agreement, layer1
from src.report import review_rounds
from src.report.plan_changes_page import FILES, data, render, versus_line

TOP = 5
EXAMPLES = 10


def top(res: dict, lst: str, n: int = TOP) -> list[str]:
    """The list's best rows over its levels: raising the change over normal, by tell score, then k."""
    rows = [(k, w) for k, lv in res["levels"].items() if k.startswith(f"{lst}_") for w in level_rows(lv)
            if w["p_yx"] > w["base"]]
    rows.sort(key=lambda kw: (-kw[1]["score"], -kw[1]["k"], kw[1]["q"]))
    cat, out, seen = res["indicators"], [], set()
    for k, w in rows:
        y = res["levels"][k]["ys"][w["y"]]["name"]
        name = (re.sub(r" @ by [\d.]+ s", "", cat[w["x"]]["x"]), y)       # one of a sign's cumulative times
        if name in seen:
            continue
        seen.add(name)
        out.append(f"{cat[w['x']]['words']} -> {y}: {w['k']} of {w['nx']} (normally {w['base'] * 100:.0f}%), "
                   f"{w['matches']} matches, lead {w['lead']:.0f} s, q {w['q']:.2g}, score {w['score']:.2f}, "
                   f"{['Weak', 'Maybe', 'Strong'][w['trust']]}")
        if len(out) == n:
            break
    return out


def summary(res: dict, l1: dict | None = None) -> str:
    c, d, side = res["counts"], data(res), res["side"]
    rounds = res["rounds"]
    kinds = ", ".join(f"{k} {n} v {c['field_kinds'][k]}" for k, n in c["kinds"].items())
    lines = [f"[plan changes {side}] {c['rounds']} rounds: {c['changed']} plan changes; the field {c['field_changed']} "
             f"of {c['field_rounds']}; by kind (team v field): {kinds}"
             + (f"; no plan (default / split): {c['no_plan']}" if side == "T" else ""),
             "  against the other teams: " + versus_line(res)]
    lines.append(f"  examples (first {EXAMPLES}):")
    for x in d["changes"][:EXAMPLES]:
        lines.append(f"    {rounds[x['i']]['key']} {clock(x['t'])} ({x['t']:.1f} s) {x['src']} -> {x['dst']}, {x['kind']}"
                     + (f", plan {x['how']} at {x['plan_t']:.0f} s, by {x['by']}, {x['outcome']}" if side == "T" else
                        f", setup {x['setup']}") + f"; {', '.join(x['players'])}")
    for lst, name in LISTS[side].items():
        lines.append(f"  top {TOP}, {name}:")
        lines += [f"    {i}. {s}" for i, s in enumerate(top(res, lst), 1)]
    if l1 is not None:
        a = agreement(rounds, l1)
        lines.append("  layer 1 (3+ players start ROTATING within the sync window, before the plant): "
                     + ", ".join(f"{k} {len(v)}" for k, v in a.items()))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.report.plan_changes", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True, help="the team's steamids, comma or newline separated")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--side", choices=("T", "CT", "both"), default="both")
    ap.add_argument("--layer1", action="store_true", help="compare the T side with layer 1's Rotating macrostate")
    ap.add_argument("--name", help="the team's name in the result and page (default: read from the demos' names)")
    args = ap.parse_args(argv)
    roster = read_roster(args.roster)
    args.out.mkdir(parents=True, exist_ok=True)
    for side in (SIDES if args.side == "both" else (args.side,)):
        stages = Stages()
        res = result(args.demos, roster, side, stages)
        if args.name:
            res["team"] = args.name
        l1 = layer1(args.demos, roster) if args.layer1 and side == "T" else None
        if l1 is not None:
            res["layer1"] = {k: v for k, v in agreement(res["rounds"], l1).items() if k != "neither"}
            stages.done("layer 1")
        print(summary(res, l1), flush=True)
        keys = {r["key"] for r in res["rounds"]} | {r["key"] for r in res["field_rounds"]}
        full, killed = review_rounds.rounds(args.demos, keys)
        stages.done("rounds")
        page = render(res, {"rounds": full, "config": review_rounds.page_config(killed)})
        stages.done("page")
        res["seconds"], res["stage_seconds"] = stages.total(), dict(stages.seconds)
        html = args.out / FILES[side]
        html.with_suffix(".json").write_text(json.dumps(res, separators=(",", ":")), encoding="utf-8")
        html.write_text(page, encoding="utf-8")
        print(f"[plan changes {side}] page {html.stat().st_size / 1e6:.1f} MB -> {html}")
        print(f"[plan changes {side}] total {stages.total():.1f} s "
              f"({', '.join(f'{k} {v:.1f}' for k, v in stages.seconds.items())})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
