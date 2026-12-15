r"""The indicator search's page from the command line (designs/indicators_design.md):

    python -m src.report.indicators data/*fut*.dem --roster roster.txt --side T --out dir

Runs layer 3's indicator search (src/layer3_reads/indicators/result.py: formation matching's types at its page
lambda, every indicator the other team could perceive before each round's setup moment, P(Y | indicator) with its
chance at three levels: the formation type, its family, the plant site), adds the team's rounds in full for the
page's round reviewer (src/report/review_rounds.py, cached per demo) and writes dir/indicators_<side>.json and
dir/indicators_<side>.html. Prints the counts and, per level, the top rows by k.
"""
from __future__ import annotations

import argparse
import json
import pickle
from pathlib import Path

from src.layer3_reads.indicators.result import level_rows, result
from src.layer3_reads.indicators.tendencies import readers, tendencies
from src.layer3_reads.players import ct_cards
from src.layer3_reads.players.setups import positions
from src.layer3_reads.players.signs import player_levels
from src.layer3_reads.playmatch.load import SIDES
from src.layer3_reads.playmatch.result import Stages, read_roster
from src.report.ct_cards import hold_spots
from src.report.indicators_page import render
from src.report import review_rounds

TOP = 10


def summary(res: dict) -> str:
    c, cat = res["counts"], res["indicators"]
    lines = [f"[indicators] {res['side']}: {c['rounds']} rounds ({c['typed']} in a type of {len(res['types'])}), "
             f"{c['instances']} indicator occurrences before the setup, {c['variants']} variants, {c['searched']} "
             f"with n >= {res['config']['INDICATOR_MIN_N']}"]
    for key, lv in res["levels"].items():
        k, rows = lv["counts"], level_rows(lv)
        lines.append(f"  {key} ({lv['what']}, {k['ys']} Ys: " + ", ".join(f"{y['name']} {y['size']}" for y in lv["ys"])
                     + f"): {k['rows']} rows with k >= {res['config']['INDICATOR_MIN_K']}, {k['strong']} with k >= 10 "
                     f"and a ratio >= {res['config']['INDICATOR_PAGE_MIN_RATIO']:g}, {k['q05']} with q <= 0.05, "
                     f"{k['excluded']} circular pairs left out; pruned: {k['pruned_nodes']} tree nodes never visited, "
                     f"{k['pruned_signature']} rows' signature column")
        cfg, seq = res["config"], [w for w in rows if w["order_null"]]
        shown = [w for w in rows if w["lead"] >= cfg["INDICATOR_PAGE_MIN_LEAD_SEC"] and w["p_yx"] > w["base"]
                 and w["k"] >= cfg["INDICATOR_PAGE_MIN_K"] and w["px"] < cfg["INDICATOR_PAGE_MAX_PX"]]
        lines.append(f"    trust over every row: {k['trust']}; round-history rows {len(seq)}, Strong "
                     f"{sum(w['trust'] == 2 for w in seq)}, Maybe {sum(w['trust'] == 1 for w in seq)}")
        lines.append("    page defaults, Strong / Maybe per play: " + ", ".join(
            f"{y['name']} {sum(w['trust'] == 2 for w in shown if w['y'] == i)} / "
            f"{sum(w['trust'] == 1 for w in shown if w['y'] == i)}" for i, y in enumerate(lv["ys"])))
        for label, key_col, lim in (("P(Y|X)", "p_yx", 0.8), ("P(X|Y)", "p_xy", 0.9)):
            top = [w for w in rows if w[key_col] >= lim][:TOP]
            lines.append(f"    top {TOP} by k with {label} >= {lim:g}:")
            lines += [f"    {i:2d}. {cat[w['x']]['words']} -> {lv['ys'][w['y']]['name']}: k {w['k']}, P(Y|X) "
                      f"{w['p_yx']:.2f} ({w['k']}/{w['nx']}), P(X|Y) {w['p_xy']:.2f} ({w['k']}/{w['ny']}), base "
                      f"{w['base'] * 100:.0f}%, {w['matches']} matches, lead {w['lead']:.0f} s, q {w['q']:.2g}"
                      for i, w in enumerate(top, 1)]
        for depth in sorted({w["depth"] for w in rows}):
            top = [w for w in rows if w["depth"] == depth and (w["p_yx"] >= 0.8 or (w["p_xy"] >= 0.8 and
                                                                                 not w["sig_pruned"]))][:5]
            lines.append(f"    depth {depth}, top {len(top)} by k with a ratio >= 0.8:")
            lines += [f"      {cat[w['x']]['words']} -> {lv['ys'][w['y']]['name']}: k {w['k']}, P(Y|X) {w['p_yx']:.2f}, "
                      f"P(X|Y) {w['p_xy']:.2f}, base {w['base'] * 100:.0f}%, {w['matches']} matches, lead "
                      f"{w['lead']:.0f} s, q {w['q']:.2g}" for w in top]
    return "\n".join(lines + extras(res))


def extras(res: dict) -> list[str]:
    """The absence rows shown at first, the best splits (what tells them apart) and the top tendencies."""
    cat, cfg, out = res["indicators"], res["config"], []
    for key, lv in res["levels"].items():
        rows = level_rows(lv)
        neg = [w for w in rows if cat[w["x"]].get("neg") and w["trust"] >= 1 and w["k"] >= cfg["INDICATOR_PAGE_MIN_K"]
               and w["p_yx"] > w["base"] and w["px"] < cfg["INDICATOR_PAGE_MAX_PX"]
               and w["lead"] >= cfg["INDICATOR_PAGE_MIN_LEAD_SEC"]]
        out.append(f"  {key}: absence rows (Strong or Maybe at the page's defaults) {len(neg)}; splits that held "
                   f"up {len(lv.get('apart', []))}")
        for a in sorted(lv.get("apart", []), key=lambda a: a["hk_lo"] / a["hn_lo"] - a["hk_hi"] / a["hn_hi"])[:3]:
            out.append(f"    {cat[a['x']]['words']} -> {lv['ys'][a['y']]['name']}: with {cat[a['z']]['words']} "
                       f"{a['k1']} of {a['n1']}, without {a['k2']} of {a['n2']}; held out {a['hk_hi']} of "
                       f"{a['hn_hi']} vs {a['hk_lo']} of {a['hn_lo']}, same sign in {a['same']} of {a['folds']}")
    t = res.get("tendencies")
    if t:
        out.append("  tendencies, top 5:")
        out += [f"    [{t['labels'][w['label']]}, q {w['q']:.2g}] {w['words']}" for w in t["rows"][:5]]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.report.indicators", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True, help="the team's steamids, comma or newline separated")
    ap.add_argument("--side", choices=SIDES, default="T")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--plan-changes", type=Path, help="plan_changes_<side>.json (src.report.plan_changes): its plan-change "
                                                      "flags for the tendencies (else read here)")
    ap.add_argument("--keep-result", type=Path, help="also pickle the search's result here as it comes out, for "
                                                     "src.report.formation --indicators (the same search, not run twice)")
    ap.add_argument("--name", help="the team's name in the result and page (default: read from the demos' names)")
    args = ap.parse_args(argv)
    roster = read_roster(args.roster)
    stages = Stages()
    res = result(args.demos, roster, args.side, stages)
    if args.name:
        res["team"] = args.name
    if args.keep_result:
        args.keep_result.parent.mkdir(parents=True, exist_ok=True)
        args.keep_result.write_bytes(pickle.dumps(res, protocol=pickle.HIGHEST_PROTOCOL))
    pc = json.loads(args.plan_changes.read_text(encoding="utf-8")) if args.plan_changes else None
    res["tendencies"] = tendencies(res, readers(args.demos, roster, args.side, [r["key"] for r in res["rounds"]], pc))
    stages.done("tendencies")
    res["players"] = player_levels(res, positions(args.demos, roster, args.side), args.side)
    if args.side == "CT":          # the CT cards' hold-based spots and transit areas name the CT page's players and setups
        res["ct_holds"] = hold_spots(ct_cards.result(args.demos, roster))
    stages.done("players")
    print(summary(res), flush=True)
    keys = {r["key"] for r in res["rounds"]} | {r["key"] for r in res.get("field_rounds", [])}   # + the field's examples
    full, killed = review_rounds.rounds(args.demos, keys)
    stages.done("rounds")
    page = render(res, {"rounds": full, "config": review_rounds.page_config(killed)})
    stages.done("page")
    args.out.mkdir(parents=True, exist_ok=True)
    res["seconds"], res["stage_seconds"] = stages.total(), dict(stages.seconds)
    js, html = args.out / f"indicators_{args.side}.json", args.out / f"indicators_{args.side}.html"
    js.write_text(json.dumps(res, separators=(",", ":")), encoding="utf-8")
    html.write_text(page, encoding="utf-8")
    print(f"[indicators] page {html.stat().st_size / 1e6:.1f} MB -> {html}")
    print(f"[indicators] total {stages.total():.1f} s ({', '.join(f'{k} {v:.1f}' for k, v in stages.seconds.items())})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
