"""The CT pushes page (designs/ct_pushes_design.md, section 4): the indicators page (indicators_page.py: the same tables,
filters, tell score, badges, comments and round labels, round reviewer) on the CT pushes' result, its level switch
the two lists (what the Ts can see, what the CTs knew) at the three depths of the push tree (any CT push, the area,
the exact region), with one section of its own above the tables: where they push against the other teams (every
node of the tree, the rounds with a push there, the verdict) and every push found, filterable by area, region, kind
and spot, each playable in the reviewer from INDICATOR_REVIEW_LEAD_SEC before it, the push shaded on the seek bar and
labelled there (did it really happen). The page carries the regions component (regions_layer.py): the reviewer's
Regions toggle draws the map's regions with their names and sides.
"""
from __future__ import annotations

import json
from html import escape
from pathlib import Path

from src import config
from src.layer3_reads.ct_pushes import path_of
from src.layer3_reads.findings import questions
from src.report.highlights import move_item
from src.report.indicators_page import held_line, render as indicators_render
from src.report.regions_layer import REGIONS_JS, blob as regions_blob, regions

HERE = Path(__file__).parent
PAGE_JS = HERE / "ct_pushes_page.js"
PAGE_CSS = HERE / "ct_pushes_page.css"


def spot_kind(key: str, push: dict, kinds: dict) -> str | None:
    """A push as the CT cards read it: "take" (an early take: his spot not yet held), "off" (off a held spot) or
    "both" (a group with one of each); None without the cards' reading. Each pusher's own push is the one starting
    nearest the push's start, within the push."""
    mine = (kinds or {}).get(key) or {}
    got = set()
    for name in push["players"]:
        near = [(abs(t0 - push["t0"]), k) for t0, k in mine.get(name, []) if push["t0"] - 1.0 <= t0 <= push["t1"]]
        if near:
            got.add(min(near)[1])
    return None if not got else got.pop() if len(got) == 1 else "both"


def versus_rows(result: dict) -> list[dict]:
    """The tree against the field (result["versus"]) judged by the coach's questions' rule (designs/coach_questions.md,
    questions.versus_levels), so the headline and the tab's questions never disagree. Each row gets `level`,
    `verdict` (the questions' words: "more than other teams", "like other teams") and `own`."""
    def has(w: dict, r: dict) -> bool:
        return any(path_of(p)[:len(w["path"])] == tuple(w["path"]) for p in r["pushes"])
    return questions.versus_levels(result.get("versus", []), result.get("rounds") or [], result.get("field_rounds") or [],
                                   has)


def data(result: dict) -> dict:
    """The section's rows: every push with its round's index on the page, its spot kind and its highlight (the
    move, highlights.py); the tree against the field with its verdicts (versus_rows)."""
    kinds = (result.get("ct_holds") or {}).get("kinds") or {}
    team = result.get("team") or "this team"
    pushes = [{"i": i} | p | {"sk": spot_kind(r["key"], p, kinds),
                              "hl": [move_item(p["players"], p["t0"], p["t1"], "push")]}
              for i, r in enumerate(result["rounds"]) for p in r["pushes"]]
    return {"pushes": pushes, "versus": versus_rows(result),
            "regions": {r["n"]: r["s"] for r in regions(result["map"])}}


def lede(result: dict) -> str:
    """The counts in the pages' one unit, rounds (pushes second: a group push counts once), the other teams beside
    them, then the CT cards' early takes and pushes off a held spot."""
    c, f = result["counts"], result["counts"].get("field") or {}
    line = (f"Pushes into T territory in {c['with_push']} of {c['rounds']} CT rounds ({c['pushes']} pushes: "
            f"{c['solo']} solo, {c['group']} group; a group push counts once).")
    if f.get("rounds"):
        line += (f" The other teams: {f['with_push']} of {f['rounds']} rounds ({f['pushes']} pushes: {f['solo']} solo, "
                 f"{f['group']} group).")
    ctx = result.get("ct_holds") or {}
    pr = ctx.get("rounds")
    if pr:
        every = data(result)["pushes"]
        n = {k: sum(p["sk"] == k for p in every) for k in ("take", "off", "both")}
        line += (f" Early takes (moving up to take a spot) in {pr['team']['take']} rounds, pushes off a held spot in "
                 f"{pr['team']['off']} rounds ({n['take']} and {n['off']} pushes, {n['both']} group pushes with one of "
                 f"each).")
    return line + " Play opens the round just before the push, the push shaded on the seek bar."


def section(result: dict) -> str:
    c = result["counts"]
    n = c["rounds"] or 1
    lists = result.get("lists") or {}
    held = "".join(held_line(h, lists.get(k, k)) for k, h in (result.get("heldout_lists") or {}).items())
    held = f'<ul class="faint">{held}</ul>' if held else ""
    head = lambda cols: "".join(f'<th scope="col">{escape(x)}</th>' for x in cols)    # noqa: E731
    hero = (f'<div class="ph-n" title="{c["with_push"]} of {c["rounds"]} CT rounds with a push"><b class="num">'
            f'{c["with_push"]}</b><span class="num">of {c["rounds"]}</span><span class="num pc">'
            f'{c["with_push"] / n * 100:.0f}%</span></div>')
    blob = json.dumps(data(result)).replace("</", "<\\/")
    return (f'<section id="cpush" class="play" aria-label="CT pushes"><header class="ph">{hero}'
            f'<div class="ph-main"><div class="hl"><h3>CT pushes into T territory</h3></div>'
            f'<p class="faint lede">{escape(lede(result))}</p>{held}</div></header>'
            f'<h4>Where they push, against the other teams</h4><div class="tablewrap"><table class="vs"><thead><tr>'
            f'{head(("push", result.get("team") or "they", "other teams", "", ""))}</tr></thead><tbody id="cp-vs">'
            f'</tbody></table></div><h4>Every push <span id="cp-shown" class="num faint" role="status"></span></h4>'
            f'<div class="opts cp-opts"><select id="cp-filter" aria-label="Which pushes"></select></div>'
            f'<div class="tablewrap cp-list"><table class="pushes"><thead><tr>'
            f'{head(("round", "start", "players", "from", "to", "kind", "spot", "outcome", "retreated", "depth", ""))}'
            f'</tr></thead><tbody id="cp-rows"></tbody></table></div></section>'
            f'<script type="application/json" id="cp-data">{blob}</script>{regions_blob(result["map"])}')


def render(result: dict, review: dict | None = None) -> str:
    team = result.get("team") or "this team"
    head = (f"{team}'s CT pushes", f"{result['counts']['rounds']} rounds: their pushes into T territory, and what "
                                   f"comes before them")
    css = f"<style>{PAGE_CSS.read_text(encoding='utf-8')}</style>"
    script = f"{REGIONS_JS.read_text(encoding='utf-8')}\n{PAGE_JS.read_text(encoding='utf-8')}"
    return indicators_render(result, review, (css + section(result), script), head)

