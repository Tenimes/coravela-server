"""The setup cross-check's page (src/layer3_reads/setup_check/): the counts of both methods, team against the other
teams, then every round where method 2 (the setups read without the hit detector) and formation matching disagree:
its timeline on the round clock, the formation's reading, plan changes' plan, the hit detector's cause and what to
watch. Each setup moment (method 2's sets, the formation's setup moment, the first hit) opens the round reviewer
(review.js on the replay's renderer, the indicators page's shell) there, the set's span shaded and its players
ringed. One self-contained file: it opens offline."""
from __future__ import annotations

import json
from html import escape
from pathlib import Path

from src import config, theme
from src.clock import clock
from src.replay.builder import RADAR_DIR, RADAR_PX, radar_data_uri
from src.report.glossary import words_js
from src.report.indicators_page import INDICATORS_CSS
from src.report.overlay import OVERLAY_CSS
from src.report.playmatch_page import PAGE_CSS, round_labels
from src.report.review_rounds import REVIEW_CSS, REVIEW_JS, page_config, reviewer, rounds as review_rounds
from src.viewer.page import DECODE_JS, renderer

HERE = Path(__file__).parent
PAGE_JS = HERE / "setup_check_page.js"
PAGE_CSS_OWN = HERE / "setup_check_page.css"
SIDES = (("team", "FUT"), ("field", "Other teams"))


def payload(res: dict, team: str = "FUT") -> dict:
    """The page's data: per list (team, field) the disagreeing rounds with their moments for the reviewer."""
    keys = [x["key"] for s, _ in SIDES for x in res[s]]
    labels = round_labels(keys)
    lists = []
    for side, name in SIDES:
        want = set(res["disagree"][side])
        rows = [_row(x, labels[x["key"]]) for x in res[side] if x["key"] in want]
        lists.append({"name": team if side == "team" else name, "rows": rows})
    return {"team": team, "lists": lists}


def _row(x: dict, label: str) -> dict:
    plant_t = x["plant_t"]
    moments = [{"t": s["t0"], "t1": s["t1"], "what": f"Set {s['site']} {clock(s['t0'])}",
                "span": f"set {s['site']} {clock(s['t0'])}-{clock(s['t1'])}: {', '.join(s['names'])} "
                        f"({', '.join(s['regions'][:3])})", "subj": s["names"]} for s in x["sets"]]
    moments.append({"t": x["setup_t"], "t1": None, "what": f"Formation {clock(x['setup_t'], plant_t)}",
                    "span": f"formation's setup moment ({x['rule']})", "subj": []})
    if x["hit_t"] is not None:
        moments.append({"t": x["hit_t"], "t1": None, "what": f"Hit {x['hit_site']} {clock(x['hit_t'], plant_t)}",
                        "span": f"the formation's first hit ({x['hit_site']})", "subj": []})
    moments.sort(key=lambda m: m["t"])
    return {"key": x["key"], "label": label, "buy": x["buy"], "won": x["won"], "plant": x["plant"],
            "formation": x["formation"], "first": x["first"], "plan": x["plan"], "timeline": x["timeline"],
            "causes": x["causes"], "watch": x["watch"] or _no_cause(x), "utility": x["utility"], "moments": moments}


def _no_cause(x: dict) -> str:
    return (f"the first set is at {x['first']}, the formation reads {x['formation']}: the formation's setup moment "
            f"comes before the set at {x['first']}")


def render(res: dict, review: dict | None = None, team: str = "FUT") -> str:
    data = payload(res, team)
    blobs = (review or {}).get("rounds") or {}
    body = (f'{_top(res, team)}<section class="main"><aside class="left">{reviewer("setup") if blobs else ""}'
            f'<p id="in-note" class="hint" role="status"></p>{_method(res)}</aside><div class="right">'
            f'{_counts(res, team)}<section class="dis"><h2>Where the two methods disagree</h2>'
            f'<div class="seg lists" role="tablist" aria-label="Whose rounds"></div><div class="tablewrap"><table '
            f'class="finds sc"><thead><tr><th>Round</th><th>Formation</th><th>Method 2 first</th><th>Plant</th>'
            f'<th>Plan changes</th><th>Timeline (round clock)</th><th>Cause</th><th>What to watch</th>'
            f'<th>Open at</th></tr></thead><tbody></tbody></table></div></section></div></section>')
    script = (f'<script type="application/json" id="sc-data">{_json(data)}</script>\n'
              f'<script type="application/json" id="rv-rounds">{_json(blobs)}</script>\n'
              f'<script type="application/json" id="rv-config">{_json((review or {}).get("config") or {})}</script>\n'
              f'<script>\n{words_js(team, "T")}\n{renderer()}\n{DECODE_JS.read_text(encoding="utf-8")}\n'
              f'{REVIEW_JS.read_text(encoding="utf-8")}\n{PAGE_JS.read_text(encoding="utf-8")}</script>')
    css = "\n".join(p.read_text(encoding="utf-8") for p in (PAGE_CSS, INDICATORS_CSS, OVERLAY_CSS, RADAR_DIR / "radar.css",
                                                             REVIEW_CSS, PAGE_CSS_OWN))
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(team)} T setups</title>'
            f'<style>\n{theme.css()}\n{css}</style></head><body class="in-T sc"><svg width="0" height="0" '
            f'style="position:absolute" aria-hidden="true"><defs><image id="radar" href="{radar_data_uri(res["map"])}" '
            f'x="0" y="0" width="{RADAR_PX}" height="{RADAR_PX}"/></defs></svg>{body}\n{script}\n</body></html>\n')


def _top(res: dict, team: str) -> str:
    n, f = len(res["team"]), len(res["field"])
    return (f'<header class="top"><span class="brand-logo">{theme.logo_svg()}</span><h1 class="what">'
            f'{escape(team)} T setups: two methods</h1><span class="side side-T">T</span><span class="dim">'
            f'{escape(res["map"])}</span><span class="faint facts">{n} {escape(team)} rounds, {f} rounds of the other '
            f'teams in the same matches</span></header>')


def _method(res: dict) -> str:
    appr = "; ".join(f"{s}: {', '.join(v)}" for s, v in sorted(res["approach"].items()))
    return (f'<details class="chance-table" open><summary class="faint">How the two methods read a setup</summary>'
            f'<ul class="notes"><li><b>Formation matching</b> reads one moment: {config.FORMATION_SETUP_LEAD_SEC:g} s '
            f'before the team\'s first hit (a one-man hit left out), capped at {config.FORMATION_SEQ_MAX_SEC:g} s into '
            f'the round. Its site is the setup\'s family (A stack or B stack).</li>'
            f'<li><b>Method 2</b> uses no hit detector: a set is {config.SETUP_TL_MIN_PLAYERS} or more living Ts '
            f'each holding still (within {config.SETUP_TL_HOLD_RADIUS_U:g} units of one point for '
            f'{config.SETUP_TL_MIN_HOLD_SEC:g} s) inside one site\'s approach at the same time, before the plant. '
            f'Approaches: {escape(appr)}.</li>'
            f'<li><b>Plan changes</b>: its plan is the first site the team committed to (mostly 3 set up in one '
            f'site\'s staging from 15 s).</li></ul></details>')


def _counts(res: dict, team: str) -> str:
    t, f = res["counts"]["team"], res["counts"]["field"]
    rows = [("First set and plant at the same site", "first_vs_plant", "same"),
            ("First set at one site, plant at the other", "first_vs_plant", "other"),
            ("First set, no plant", "first_vs_plant", "no plant"), ("No set at all", "first_vs_plant", "no setup"),
            ("Formation's site and plant the same", "formation_vs_plant", "same"),
            ("Formation's site and plant differ", "formation_vs_plant", "other"),
            ("Method 2 sets earlier at the formation's other site", "earlier", None),
            ("First set agrees with plan changes' plan", "first_vs_plan", "same"),
            ("First set against plan changes' plan", "first_vs_plan", "other")]
    cell = lambda c, k, v: c[k] if v is None else c[k].get(v, 0)
    body = "".join(f'<tr><td>{escape(w)}</td><td class="num">{cell(t, k, v)}</td><td class="num">{cell(f, k, v)}'
                   f'</td></tr>' for w, k, v in rows)
    return (f'<section class="counts"><h2>The counts</h2><div class="tablewrap"><table class="finds"><thead><tr><th>'
            f'Rounds</th><th>{escape(team)} ({t["rounds"]})</th><th>Other teams ({f["rounds"]})</th></tr></thead>'
            f'<tbody>{body}</tbody></table></div></section>')


def write_page(res: dict, out: Path, team: str = "FUT") -> Path:
    keys = {k for s, _ in SIDES for k in res["disagree"][s]}
    blobs, killed = review_rounds([Path(d) for d in res["demos"]], keys)
    out.write_text(render(res, {"rounds": blobs, "config": page_config(killed)}, team), encoding="utf-8")
    return out


def _json(data) -> str:
    return json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
