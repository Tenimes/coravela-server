r"""Highlights: what a sign, a push or a plan change points at in its round, as items the round reviewer
(src/report/review.js) and the coach viewer (src/viewer, --highlights) draw in the Coravela amber with one script,
src/viewer/static/highlight.js. Written once from a result's evidence (indicators/perceived.py, the layer-2
triggers' details), never re-derived in the browser.

    python -m src.report.highlights dir/indicators_T.json [dir/ct_pushes.json dir/plan_changes_T.json ...] --out hl.json

The file (FORMAT): {"format": "coravela-highlights/1", "sources": [the results read], "rounds": {"<demo stem>:<round
number>": [item, ...]}}. An item names players as the demo does, times in round seconds since freeze end:

  {"k": "nade",  "t", "label", "by": [thrower], "nade": kind, "land": t landed, "throw": t thrown}
        a ring and the label on the grenade's landing spot (the round's grenade by that thrower, kind and time)
  {"k": "kill",  "t", "label", "by": [killer], "to": [victim]}        the killer -> victim line, emphasised
  {"k": "hit",   "t", "label", "by": [attacker], "to": [victim]}      the first damage between them, the same line dashed
  {"k": "sight", "t", "label", "by": [who saw], "to": [who was seen]} the pair connected
  {"k": "sound", "t", "label", "by": [who heard], "to": [who made it]} the pair connected, waves on the source
  {"k": "move",  "t", "t1", "label", "to": [players]}                 their trails thickened from t to t1
  {"k": "who",   "t", "label", "to": [players]}                       ringed: a sign naming a player and nothing more
and, in the file, "signs": the words of every sign pointing at it (one moment is many signs: the player seen, seen
in his area, seen there in a time bin...; or the push's, the plan change's line) and "src": "sign" / "push" / "plan change".
Before-the-round and round-history signs give none: nothing in the round to point at.

Only the signs the page's tables list are kept (a row at any level, whatever its trust: with two demos every row is
Weak), unless --all (every sign occurrence).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src import config
from src.layer3_reads.indicators.model import family
from src.layer3_reads.indicators.perceived import SIGHT_TRIGGERS, SOUND_TRIGGERS
from src.layer3_reads.indicators.result import level_rows

FORMAT = "coravela-highlights/1"
KINDS = ("nade", "kill", "hit", "sight", "sound", "move", "who")
FLASH_TRIGGERS = ("U3", "C5")              # flash triggers whose detail names the thrower but not the grenade kind
# what a "who" ring says, by sign: the player it names and why
WHO_LABEL = {"B1": "bomb carrier", "B2": "bomb dropped", "I3": "AWP", "C3": "untraded death", "C6": "AWP pick",
             "U3": "blinded", "C5": "killed after a flash", "M2": "AWPer dead", "weapon": "weapon shown"}


def page_config(viewer: bool = False) -> dict:
    """What highlight.js needs besides the items: how long an item stays lit, Focus's window, a jump's lead, the
    grenade match's tolerance, above how many items it waits for a pick (config.HIGHLIGHT_*, INDICATOR_REVIEW_MARK_SEC;
    the coach viewer always waits: `viewer`)."""
    return {"hold": config.INDICATOR_REVIEW_MARK_SEC, "focus": config.HIGHLIGHT_FOCUS_SEC,
            "lead": config.HIGHLIGHT_JUMP_LEAD_SEC, "match": config.HIGHLIGHT_NADE_MATCH_SEC,
            "pick_over": 0 if viewer else config.HIGHLIGHT_PICK_OVER}


def _names(v) -> list[str]:
    """A name or a list of names (anything else dropped)."""
    return [x for x in (v if isinstance(v, list) else [v]) if isinstance(x, str) and x]


def _t(v, default: float) -> float:
    return round(float(v), 3) if isinstance(v, (int, float)) else round(float(default), 3)


def sign_items(ind_id: str, t: float, ev: dict | None) -> list[dict]:
    """The highlight items of one sign occurrence at `t` from its evidence (module doc); [] before the round."""
    ev = ev or {}
    if t is None or t < 0 or family(ind_id) in ("before", "history"):
        return []
    out: list[dict] = []
    kind = ev.get("kind") or ("flash" if ind_id in FLASH_TRIGGERS else None)
    thrower = _names(ev.get("thrower"))
    if thrower and isinstance(kind, str):
        land = ev.get("t_land", ev.get("flash_t"))
        out.append({"k": "nade", "t": _t(t, t), "label": kind, "by": thrower, "nade": kind, "land": _t(land, t)}
                   | ({"throw": _t(ev["t_throw"], t)} if "t_throw" in ev else {}))
    victim = _names(ev.get("victim"))
    killer = _names(ev.get("killer")) or (_names(ev.get("player")) if ev.get("how") == "kill feed" else [])
    subject = _names(ev.get("player")) + _names(ev.get("players"))
    if killer and victim:
        out.append({"k": "kill", "t": _t(t, t), "label": "kill", "by": killer, "to": victim})
    elif ev.get("attacker") and victim:
        out.append({"k": "hit", "t": _t(t, t), "label": "first damage", "by": _names(ev["attacker"]), "to": victim})
    elif ("seen_by" in ev or ind_id in SIGHT_TRIGGERS) and subject:
        out.append({"k": "sight", "t": _t(t, t), "label": "seen", "by": _names(ev.get("seen_by")), "to": subject})
    elif "heard_by" in ev or "made_by" in ev or ind_id in SOUND_TRIGGERS:
        makers = _names(ev.get("made_by")) or subject
        label = "shot heard" if ev.get("how") == "shot heard" or ind_id == "S3" else "heard"
        out.append({"k": "sound", "t": _t(t, t), "label": label, "by": _names(ev.get("heard_by")), "to": makers})
    else:
        who = victim if out else subject + victim
        if who:
            out.append({"k": "who", "t": _t(ev.get("death_t"), t), "label": WHO_LABEL.get(ind_id, ""), "to": who})
    return out


def sign_id(sign: dict) -> str:
    """A catalogue sign's id: its own, else its key's ("seen:dem0n @ Ramp" -> "seen")."""
    return sign.get("id") or sign["x"].split(":", 1)[0]


def move_item(players: list[str], t0: float, t1: float, label: str) -> dict:
    """A movement span: these players' trails from t0 to t1 (a push, a plan change)."""
    return {"k": "move", "t": _t(t0, t0), "t1": _t(t1, t1), "label": label, "to": _names(players)}


def shown_signs(levels: dict) -> set[int]:
    """The signs a page lists: an index into the result's catalogue with a row at some level."""
    return {int(w["x"]) for lv in levels.values() if "cols" in lv for w in level_rows(lv)}


def _add(out: dict[str, list[dict]], key: str, items: list[dict]) -> None:
    """Items into a round's list: one per thing pointed at, the words of every sign pointing at it in "signs"."""
    have = out.setdefault(key, [])
    for x in items:
        same = next((y for y in have if _ident(y) == _ident(x)), None)
        if same is None:
            have.append(x)
        else:
            same["signs"] += [w for w in x["signs"] if w not in same["signs"]]


def _ident(x: dict) -> tuple:
    """What an item points at: a grenade by its thrower, kind and landing (a sign and a trigger time it apart), the
    others by kind, people and time."""
    if x["k"] == "nade":
        return x["k"], tuple(x["by"]), x["nade"], x["land"]
    return x["k"], tuple(x.get("by", ())), tuple(x.get("to", ())), x["t"], x.get("t1")


def from_indicators(res: dict, every: bool = False) -> dict[str, list[dict]]:
    """An indicator search's result (indicators_<side>.json, or the plan changes' plan_changes_<side>.json, which
    shares its shape): per round key its signs' items, each with its words, and a plan change's move."""
    keys = [r["key"] for r in res["rounds"]]
    keep = None if every else shown_signs(res.get("levels") or {})
    out: dict[str, list[dict]] = {}
    for n, c in enumerate(res.get("indicators") or []):
        if keep is not None and n not in keep:
            continue
        for i, t, ev in c["occ"]:
            _add(out, keys[i], [x | {"signs": [c["words"]], "src": "sign"} for x in sign_items(sign_id(c), t, ev)])
    for r in res["rounds"]:
        names = r.get("names") or {}
        x = r.get("change")
        if x:
            line = f"plan change {x['src']} to {x['dst']}"
            item = move_item([names.get(p, p) for p in x["players"]], x["t"], max(x["t"], x["t1"]), "plan change")
            _add(out, r["key"], [item | {"signs": [line], "src": "plan change"}])
    return out


def from_pushes(res: dict, every: bool = False) -> dict[str, list[dict]]:
    """The CT pushes' result (ct_pushes.json): every push as a move, and the signs of both lists."""
    keys = [r["key"] for r in res["rounds"]]
    out: dict[str, list[dict]] = {}
    for r in res["rounds"]:
        for p in r.get("pushes") or []:
            line = f"push {p.get('from', '')} to {p.get('to', '')}".replace("  ", " ").strip()
            _add(out, r["key"], [move_item(p["players"], p["t0"], p["t1"], "push") | {"signs": [line], "src": "push"}])
    for lst in (res.get("lists") or {}).values():
        keep = None if every else {int(w["x"]) for w in lst.get("rows") or []}
        for n, c in enumerate(lst.get("signs") or []):
            if keep is not None and n not in keep:
                continue
            for i, t in c["occ"].items():
                items = sign_items(sign_id(c), t, (c.get("ev") or {}).get(i))
                _add(out, keys[int(i)], [x | {"signs": [c["words"]], "src": "sign"} for x in items])
    return out


def from_result(res: dict, every: bool = False) -> dict[str, list[dict]]:
    """Any of the results above, or a highlights file itself (its rounds as they are)."""
    if res.get("format") == FORMAT:
        return {k: list(v) for k, v in res["rounds"].items()}
    lists = res.get("lists")
    if isinstance(lists, dict) and any(isinstance(v, dict) and "signs" in v for v in lists.values()):
        return from_pushes(res, every)
    return from_indicators(res, every)


def collect(results: list[dict], every: bool = False) -> dict[str, list[dict]]:
    """Several results merged, per round by time."""
    out: dict[str, list[dict]] = {}
    for res in results:
        for k, items in from_result(res, every).items():
            _add(out, k, items)
    return {k: sorted(v, key=lambda x: x["t"]) for k, v in sorted(out.items())}


def read(paths: list[Path], every: bool = False) -> dict[str, list[dict]]:
    return collect([json.loads(Path(p).read_text(encoding="utf-8")) for p in paths], every)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.report.highlights", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("results", nargs="+", type=Path, help="indicators_<side>.json, ct_pushes.json, plan_changes_<side>.json")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--all", action="store_true", help="every sign, not only those with a row in the page's tables")
    args = ap.parse_args(argv)
    rounds = read(args.results, args.all)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"format": FORMAT, "sources": [str(p) for p in args.results], "rounds": rounds},
                                   separators=(",", ":")), encoding="utf-8")
    n = sum(len(v) for v in rounds.values())
    by = {k: sum(x["k"] == k for v in rounds.values() for x in v) for k in KINDS}
    print(f"[highlights] {n} items in {len(rounds)} rounds ({', '.join(f'{k} {c}' for k, c in by.items() if c)}) "
          f"-> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
