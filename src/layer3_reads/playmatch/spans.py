r"""Play matching's plays numbered, and as the replay's --extra spans (designs/play_match_design.md, section 4):

    python -m src.layer3_reads.playmatch.spans playmatch_T.json --out spans_T.json [--cut 0.7]

A play is a centre group (group.centres) at the page's cut: the result's chosen `cut`, else the side's
PLAYMATCH_PAGE_MIN_S_<side>, taken at the nearest cut the groups were built at, as the page's slider takes it. The
plays are numbered by size (most occurrences first), then by their earliest occurrence (the first round in the
result's order, then the earliest start); the review page (`ordered`) and the coach viewer (`numbered`) number them
the same way. Each occurrence is one round's stretch, on that round's clock (s since freeze end); as an --extra span
(src/replay/layers.py) it is {"demo": stem, "round": the movement table's round (0-based), "t0", "t1",
"label": "Play 3 (13): A 7 / B 3 / none 3"} (the plant sites of the play's rounds, most first). `demo` lets one file
cover every demo: the replay keeps its own demo's spans.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from src.layer3_reads.playmatch.rules import page_cut as side_cut


def page_cut(result: dict) -> float:
    """Where the page's slider starts (a minimum S): the result's chosen cut once there is one, else the side's
    PLAYMATCH_PAGE_MIN_S_<side> (rules.page_cut)."""
    if result.get("cut") is not None:
        return float(result["cut"])
    return side_cut(result["side"], result.get("config"))


def cut_index(cuts: list[float], c: float) -> int | None:
    """The cut the page's slider lands on for c: the nearest (the first of two as near); None without cuts."""
    return min(range(len(cuts)), key=lambda k: abs(cuts[k] - c)) if cuts else None


def play_order(result: dict) -> list[list[int]]:
    """Per cut the result's plays (groups.at) in play order: by size (centre and members), then by the earliest
    occurrence (round index in `plays`, then start). Play k + 1 at a cut is its group play_order[cut][k]."""
    g = result.get("groups") or {"cuts": [], "at": []}
    nodes = result.get("nodes") or []

    def key(entry: list) -> tuple:
        ids = _ids(entry)
        return -len(ids), min((nodes[i]["play"], nodes[i]["t0"]) for i in ids)
    return [sorted(range(len(at)), key=lambda j, at=at: key(at[j])) for at in g["at"]]


def ordered(result: dict) -> dict:
    """The result's groups ({"cuts", "at"}) with every cut's plays in play order (`play_order`): group k at a cut is
    Play k + 1. The per-play rows of `field` (field.py) and `stats` (group.py) follow their play into the same order;
    the `tree` nodes (tree.py) name their play by its new position; `below` and `field_below` stay as they are."""
    g = result.get("groups") or {"cuts": [], "at": []}
    orders = play_order(result)
    out = {"cuts": list(g["cuts"]), "at": [[at[j] for j in o] for at, o in zip(g["at"], orders)]}
    for key in ("field", "stats"):
        if key in g:
            out[key] = [[rows[j] for j in o] for rows, o in zip(g[key], orders)]
    if "tree" in g:
        out["tree"] = [[x | {"group": o.index(x["group"])} for x in nodes] for nodes, o in zip(g["tree"], orders)]
    for key in ("below", "field_below"):
        if key in g:
            out[key] = g[key]
    return out


def _ids(entry: list) -> list[int]:
    """A group's nodes: its centre, then its members."""
    centre, members = entry
    return [centre, *(m[0] for m in members)]


def numbered(result: dict, cut: float | None = None) -> list[dict]:
    """The plays at the page's cut (or `cut`), numbered: [{"number", "side", "phase", "size", "label", "occ":
    [{"key", "t0", "t1"}] in round order}]. Empty when nothing groups."""
    g = ordered(result)
    k = cut_index(g["cuts"], page_cut(result) if cut is None else cut)
    if k is None:
        return []
    nodes, plays, out = result["nodes"], result["plays"], []
    for n, entry in enumerate(g["at"][k], 1):
        ids = sorted(_ids(entry), key=lambda i: (nodes[i]["play"], nodes[i]["t0"]))
        sites = Counter(plays[nodes[i]["play"]].get("round_plant") or "none" for i in ids)
        where = " / ".join(f"{s} {c}" for s, c in sorted(sites.items(), key=lambda x: (-x[1], x[0])))
        out.append({"number": n, "side": result["side"], "phase": nodes[ids[0]]["phase"], "size": len(ids),
                    "label": f"Play {n} ({len(ids)}): {where}",
                    "occ": [{"key": plays[nodes[i]["play"]]["key"], "t0": nodes[i]["t0"], "t1": nodes[i]["t1"]}
                            for i in ids]})
    return out


def spans(result: dict, cut: float | None = None) -> dict:
    """The plays at the page's cut (or `cut`) as one --extra span file (src/replay/layers.py)."""
    out = []
    for play in numbered(result, cut):
        for o in play["occ"]:
            demo, rnd = o["key"].rsplit(":", 1)
            out.append({"demo": demo, "round": int(rnd) - 1, "t0": o["t0"], "t1": o["t1"], "label": play["label"]})
    c = page_cut(result) if cut is None else cut
    return {"name": f"playmatch {result['side']} (S >= {c:g})", "spans": out}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.layer3_reads.playmatch.spans", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("result", type=Path, help="playmatch_<side>.json (layer 3's or the report's)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--cut", type=float, help="the minimum S (default: the page's cut)")
    args = ap.parse_args(argv)
    res = json.loads(args.result.read_text(encoding="utf-8"))
    out = spans(res, args.cut)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    plays = len({s["label"] for s in out["spans"]})
    print(f"[playmatch spans] {plays} plays, {len(out['spans'])} occurrences -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
