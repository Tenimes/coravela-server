r"""The CT pushes page from the command line (designs/ct_pushes_design.md):

    python -m src.report.ct_pushes data/*fut*.dem --roster roster.txt --out dir

Runs the CT push detection (src/layer2_round/ct_pushes.py, cached per demo: a CT entering T territory) for the team
and the field, and layer 3's reading of it (src/layer3_reads/ct_pushes.py: the push tree any -> area -> exact region
as event outcomes, what the Ts can see before it and what the CTs knew right before), adds the team's rounds in full
for the round reviewer (src/report/review_rounds.py) and writes dir/ct_pushes.json and dir/ct_pushes.html. Prints
the counts (team and field: rounds with a push, solo / group, by area and exact region), the tree against the field,
the pushes per round, ten examples to check, and the top signs of each list.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from src.clock import clock
from src.layer3_reads.ct_pushes import LISTS, result
from src.layer3_reads.indicators.result import level_rows
from src.layer3_reads.players import ct_cards
from src.layer3_reads.playmatch.result import Stages, read_roster
from src.report import review_rounds
from src.report.ct_cards import push_context
from src.report.ct_pushes_page import render, versus_rows
from src.report.playmatch_page import round_labels

TOP = 5
EXAMPLES = 10


def examples(res: dict, n: int = EXAMPLES) -> list[dict]:
    """n pushes to check by eye, spread over the regions and kinds (the most frequent first) and over the matches."""
    labels = round_labels([r["key"] for r in res["rounds"]])
    every = [(labels[r["key"]], p) for r in res["rounds"] for p in r["pushes"]]
    by: dict[tuple, list] = {}
    for lab, p in every:
        by.setdefault((p["to_region"], p["kind"]), []).append((lab, p))
    out, queues = [], sorted(by.values(), key=len, reverse=True)
    while len(out) < n and any(queues):
        for q in queues:
            if q and len(out) < n:      # from the match least shown so far
                used = Counter(lab.rpartition(" ")[0] for lab, _ in out)
                out.append(q.pop(min(range(len(q)), key=lambda i: (used[q[i][0].rpartition(" ")[0]], i))))
    return [{"round": lab, "clock": clock(p["t0"]), "t0": p["t0"], "t1": p["t1"], "players": p["players"],
             "from": p["from"], "to": p["to"], "from_region": p["from_region"], "to_region": p["to_region"],
             "kind": p["kind"], "outcome": p["outcome"], "retreated": p["retreated"]} for lab, p in out]


def _top(res: dict, key: str) -> list[str]:
    """The list's best rows over its depths: above normal, by badge then tell score, one row per sign and Y."""
    rows = [(k, w) for k, lv in res["levels"].items() if k.startswith(f"{key}_") for w in level_rows(lv)
            if w["p_yx"] > w["base"]]
    rows.sort(key=lambda kw: (-kw[1]["trust"], -kw[1]["score"]))
    seen, out = set(), []
    for k, w in rows:
        ys = res["levels"][k]["ys"][w["y"]]
        name = (re.sub(r" @ by [\d.]+ s", "", res["indicators"][w["x"]]["x"]), ys["noun"])    # one of its times
        if name in seen:
            continue
        seen.add(name)
        out.append(f"    {['Weak', 'Maybe', 'Strong'][w['trust']]:6} {res['indicators'][w['x']]['words']} -> "
                   f"{ys['noun']}: {w['k']} of {w['nx']} ({w['p_yx'] * 100:.0f}%, normally {w['base'] * 100:.0f}%), "
                   f"{w['matches']} matches, lead {w['lead']:.0f} s, q {w['q']:.2g}, score {w['score']:.2f}")
        if len(out) == TOP:
            break
    return out


def _per_round(res: dict) -> list[str]:
    """Pushes per round, one line a match ("3dmax m2: R13 2, R14 1, ...")."""
    labels = round_labels([r["key"] for r in res["rounds"]])
    by: dict[str, list[str]] = {}
    for r in res["rounds"]:
        match, _, rnd = labels[r["key"]].rpartition(" ")
        by.setdefault(match, []).append(f"{rnd} {len(r['pushes'])}")
    return ["  per round:"] + [f"    {m}: {', '.join(v)}" for m, v in by.items()]


def _counts(c: dict, who: str) -> list[str]:
    return [f"  {who}: {c['rounds']} CT rounds, {c['with_push']} with a push ({c['with_solo']} with a solo push, "
            f"{c['with_group']} with a group push); {c['pushes']} pushes, {c['solo']} solo, {c['group']} group",
            "    by area: " + ", ".join(f"{a} {n}" for a, n in c["by_area"].items()),
            "    by region: " + ", ".join(f"{a} {n}" for a, n in c["by_region"].items())]


def summary(res: dict) -> str:
    c, team = res["counts"], res.get("team") or "they"
    every = [p for r in res["rounds"] for p in r["pushes"]]
    lines = ["[ct pushes] a push: a CT entering T territory (regions the region editor labels T)",
             *_counts(c, team), *_counts(c["field"], "other teams"),
             "  outcome: " + ", ".join(f"{a} {n}" for a, n in Counter(p["outcome"] for p in every).most_common())
             + f"; retreated {sum(p['retreated'] for p in every)}",
             "  rounds with a push there, against the other teams:"]
    lines += [f"    {'  ' * (len(w['path']) - 1)}{w['words']}: {w['k']} of {w['n']} v {w['fk']} of {w['fn']} "
              f"(p {w.get('p', 1.0):.2g}; {w['verdict']})" for w in versus_rows(res)]
    lines += [*_per_round(res), "  the Y tree (each round by its first push): "
              + ", ".join(f"{y['words']} {y['size']}" for y in res["ys"]), f"  {EXAMPLES} examples:"]
    lines += [f"    {e['round']} {e['clock']} ({e['t0']:.1f}-{e['t1']:.1f} s) {', '.join(e['players'])}: {e['from']} "
              f"({e['from_region']}) -> {e['to']} ({e['to_region']}), {e['kind']}, {e['outcome']}"
              f"{', retreated' if e['retreated'] else ''}" for e in examples(res)]
    for key, label in LISTS.items():
        lines.append(f"  top {TOP}, {label} ({sum(len(lv['rows']) for k, lv in res['levels'].items() if k.startswith(key + '_'))} rows):")
        lines += _top(res, key)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.report.ct_pushes", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True, help="the team's steamids, comma or newline separated")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--name", help="the team's name in the result and page (default: read from the demos' names)")
    args = ap.parse_args(argv)
    stages = Stages()
    roster = read_roster(args.roster)
    res = result(args.demos, roster, stages)
    if args.name:
        res["team"] = args.name
    res["ct_holds"] = push_context(ct_cards.result(args.demos, roster))     # the pages' one unit: rounds, with the base rate
    print(summary(res), flush=True)
    full, killed = review_rounds.rounds(args.demos, {r["key"] for r in res["rounds"]})
    stages.done("rounds")
    page = render(res, {"rounds": full, "config": review_rounds.page_config(killed)})
    stages.done("page")
    args.out.mkdir(parents=True, exist_ok=True)
    res["seconds"], res["stage_seconds"], res["examples"] = stages.total(), dict(stages.seconds), examples(res)
    js, html = args.out / "ct_pushes.json", args.out / "ct_pushes.html"
    js.write_text(json.dumps(res, separators=(",", ":")), encoding="utf-8")
    html.write_text(page, encoding="utf-8")
    print(f"[ct pushes] page {html.stat().st_size / 1e6:.1f} MB -> {html}")
    print(f"[ct pushes] total {stages.total():.1f} s ({', '.join(f'{k} {v:.1f}' for k, v in stages.seconds.items())})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
