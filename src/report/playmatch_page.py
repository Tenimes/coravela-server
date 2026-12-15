"""The review page of play matching (designs/play_match_design.md, section 4): one self-contained HTML file that opens
offline, in the Coravela theme (src/theme), where the founder sets "how alike is the same" by eye.

v7: a play is a round's OPENING, matched from freeze end (a node: the round). A slider sets the minimum score S, a cut
c, and shows every group at it (Python's centre groups, built at every cut the slider offers, merged), biggest first: a
play above its chance threshold c(n) (null.py), a group under it greyed ("could be chance"), each with its statistic,
c(n), the chance groups expected and its badge against the field; "Only above chance" hides the grey). Four views:
Plays, Tree (each play's branches: when its rounds part, the branch points, how they ended), Pairs (every match best
first, the cut marked) and Rounds (one round's play). Clicking a pair, or L / R, Check weakest, Play best two, Next
member on a play, Play the branches on a branch point, plays two rounds side by side from their own match (an edge's
alignment; two rounds never matched are said to be so), each pane from PLAYMATCH_PAGE_LEAD_SEC before freeze end, shaded
on the seek bar to its split, with the two-pane player (src/report/playmatch_player.js, its .duo) on the replay's
renderer and the result's playmatch_tracks round tracks. Python lays out the static parts; the script regroups, draws
the plays and the rounds and moves the marker.
A fifth view, Label (section 4b; playmatch_label.js), plays the result's label set one pair at a time for the founder
to answer Same play / Partly / Different, the pair's S and sentence hidden until he has; the answers export as
labels.json for layer 3's fit.py.
"""
from __future__ import annotations

import json
from collections import Counter
from html import escape
from pathlib import Path
from urllib.parse import quote

from src import config, theme
from src.clock import moment
from src.layer2_round.tactical_map import load_tactical_map
from src.layer3_reads.indicators.result import team as team_of
from src.layer3_reads.playmatch.formation import area_names
from src.layer3_reads.playmatch.rules import min_stretch_sec
from src.layer3_reads.playmatch.spans import ordered, page_cut as default_cut  # the viewer's and the spans' numbering
from src.replay.builder import RADAR_PX, icon_map, radar_data_uri
from src.report import playmatch_tracks
from src.report.match_names import round_labels   # the pages' one round naming, imported from here by many
from src.report.glossary import other_teams_line, verdict_rule, words_js
from src.viewer.page import renderer

HERE = Path(__file__).parent
PAGE_JS = HERE / "playmatch_page.js"
PAGE_CSS = HERE / "playmatch_page.css"
LABEL_JS = HERE / "playmatch_label.js"
PLAYER_JS = HERE / "playmatch_player.js"
SYNC_JS = HERE / "sync_player.js"                # panes synced at the hit (the formation page's pair)


def render(result: dict, viewer: str | None) -> str:
    """The page for one side's result (playmatch_<side>.json); `viewer` is the coach viewer's folder relative to the
    page, where each round opens at freeze end (None: no links)."""
    plays, matches, side = result["plays"], result["matches"], result["side"]
    fr = result.get("field_rounds") or {}
    labels = round_labels([p["key"] for p in plays] + list(fr))
    hrefs = [_href(viewer, p["key"], p["t0"]) for p in plays]
    tracks = result.get("tracks") or {}
    data = {"G": ordered(result), "cut0": default_cut(result), "E": result.get("edges") or [],
            "team": team_name(result), "names": opening_names(result),
            "chance_groups": (result.get("config") or {}).get("PLAYMATCH_CHANCE_GROUPS", config.PLAYMATCH_CHANCE_GROUPS),
            "nodes": [[n["play"], n["phase"], n["t0"], n["t1"], n["n"]] for n in result.get("nodes") or []],
            "round_time": config.GAME_ROUND_TIME_SEC, "plant_tol": 1.0 / config.TACTICS_SAMPLE_HZ,
            "plays": [{"label": labels[p["key"]], "buy": p["buy"], "rp": p.get("round_plant"), "won": p.get("won"),
                       "pt": p.get("plant_t"), "theirs": bool(p.get("theirs")), "href": h, "key": p["key"],
                       "t0": p["t0"], "t1": p["t1"]} for p, h in zip(plays, hrefs)],
            "fr": {k: {"label": labels[k], "buy": f["buy"], "rp": f.get("round_plant"), "won": f.get("won"),
                       "pt": f.get("plant_t"), "href": _href(viewer, k, f["t0"]), "key": k, "t0": f["t0"], "t1": f["t1"]}
                   for k, f in fr.items()}}
    to_label = label_data(result, labels) if tracks else None
    if to_label:
        data["label"] = to_label
    rows = "".join(_pair(q, plays, labels, hrefs, tracks) for q in sorted(matches, key=lambda q: -q["S"]))
    tab = lambda key, name, on="": (f'<button type="button"{on} data-tab="{key}">{name} '
                                    f'<span class="num" id="n-{key}"></span></button>')
    body = (f'{_header(result)}<section class="main"><aside class="left">'
            f'{_cutbar()}{duo(fit=True, lead=lead_sec(result)) if tracks and matches else ""}<p id="pm-note" '
            f'class="hint" role="status"></p>{chance_table(result)}'
            f'</aside><div class="right"><div class="seg" role="tablist">'
            f'{tab("plays", "Openings", " class=\"on\"")}{tab("tree", "Branches")}{tab("pairs", "Pairs")}{tab("rounds", "Rounds")}'
            f'{tab("label", "Label") if to_label else ""}</div>'
            f'<div id="plays-view"><label class="only-above"><input type="checkbox" id="only-above"> Hide what could be chance'
            f'</label><ol id="groups" class="groups"></ol></div>'
            f'<div id="tree-view" hidden><p class="faint">An opening\'s rounds share it from the start of the round; where '
            f'they part is a branch point, and its branches stay together longer. A round that leaves alone is listed '
            f'with the time it parts.</p><ol id="tree" class="groups tree"></ol></div>'
            f'<div id="pairs-view" hidden><ol id="pairs" class="pairs">{rows}<li id="cutmark" class="cutmark"><span>'
            f'</span></li></ol></div>'
            f'<div id="rounds-view" hidden><label class="label" for="round-pick">Round</label> <select id="round-pick" '
            f'class="pick"></select><ol id="sequence" class="groups"></ol></div>'
            f'{_label_view(to_label) if to_label else ""}</div></section>')
    panes = labels | {k: f"{labels[k]} (other team)" for k in fr}      # a pane says when it plays another team's round
    script = (f'<script type="application/json" id="pm-data">{_json(data)}</script>\n'
              f'<script type="application/json" id="brief-tracks">'
              f'{playmatch_tracks.payload(tracks, panes, icon_map(config.UTIL_ICON_FILE))}</script>\n'
              f'<script>\n{words_js(data["team"], side)}\n{renderer()}\n{PLAYER_JS.read_text(encoding="utf-8")}\n{PAGE_JS.read_text(encoding="utf-8")}'
              f'\n{LABEL_JS.read_text(encoding="utf-8")}</script>')
    title = escape(f"{data['team']} openings: {side} on {result.get('map', '')}")
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>'
            f'<style>\n{theme.css()}\n{PAGE_CSS.read_text(encoding="utf-8")}</style></head><body>'
            f'<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs><image id="radar" '
            f'href="{radar_data_uri(result["map"])}" x="0" y="0" width="{RADAR_PX}" height="{RADAR_PX}"/></defs></svg>'
            f'{body}\n{script}\n</body></html>\n')


def team_name(result: dict) -> str:
    """The result's team name (--name), else the short name from the demos (the indicators' rule), else "this team"."""
    name = result.get("team") or team_of([Path(d).stem for d in result.get("demos", [])])
    return "this team" if name == "they" else name


def opening_names(result: dict) -> list[str]:
    """Each node's opening named by where its players are when it ends ("4 A Main, 1 Split"; the formation pages'
    areas), so an opening is told by its route, never by a number alone."""
    try:
        area_of = area_names(load_tactical_map(result["map"]))
    except (FileNotFoundError, KeyError):
        area_of = {}
    out = []
    for play, _, _, t1, _ in ([n["play"], n["phase"], n["t0"], n["t1"], n["n"]] for n in result.get("nodes") or []):
        p, c = result["plays"][play], Counter()
        for path in p["paths"]:
            at = [r for r, t in path["steps"] if p["t0"] + t <= t1 + 1e-6]
            if at:
                c[area_of.get(at[-1], at[-1])] += 1
        out.append(", ".join(f"{k} {a}" for a, k in sorted(c.items(), key=lambda x: (-x[1], x[0]))))
    return out


def lead_sec(result: dict) -> float:
    """How long before its own part of the stretch each pane starts (PLAYMATCH_PAGE_LEAD_SEC, as the result ran)."""
    return float((result.get("config") or {}).get("PLAYMATCH_PAGE_LEAD_SEC", config.PLAYMATCH_PAGE_LEAD_SEC))


def _href(viewer: str | None, key: str, t: float) -> str | None:
    """The coach viewer at this round and second since freeze end."""
    if not viewer:
        return None
    return f"{viewer.rstrip('/') or '.'}/index.html#m=round&r={quote(key, safe='')}&t={max(0.0, t):.1f}"


def _json(data) -> str:
    """JSON safe inside a <script> block ('</' cannot end it)."""
    return json.dumps(data, separators=(",", ":")).replace("</", "<\\/")


def _header(result: dict) -> str:
    side = result["side"]
    facts = f"{len(result['plays'])} rounds · {len(result['matches'])} pairs of rounds with a similar opening"
    player = (f"Click a pair, or a button on an opening, to play two rounds side by side from the start (from "
              f"{lead_sec(result):g} s before it), each shaded on the seek bar up to where it parts from the other "
              f"(top the left pane, bottom the right).")
    return _top_bar(result, side, facts, help_pop(f'<p>{escape(lede(result))}</p><p>{escape(player)}</p>'))


def help_pop(body: str, label: str = "How to read this page") -> str:
    """The page's explanations behind a "?" at the header's end (a disclosure, no script); `body` is HTML."""
    return (f'<details class="qhelp"><summary aria-label="{escape(label)}" title="{escape(label)}">?</summary>'
            f'<div class="pop qhelp-body">{body}</div></details>')


def lede(result: dict) -> str:
    """The page's plain sentences: what an opening is, how alike is scored, what is listed and how to read it (the
    method's terms stay in designs/play_match_design.md)."""
    cfg = result.get("config") or {}
    get = lambda k: cfg.get(k, getattr(config, k))
    n, k = len(result["plays"]), len(result["matches"])
    return (f"{n} rounds, {k} pairs of rounds with a similar opening, most alike first. Only the opening is matched, "
            f"the planned part of a round: both rounds from the start, up to the plant at the latest. Two openings "
            f"score more the longer their players stay together (routes and timing, the best 4 of 5 players, at "
            f"least {get('PLAYMATCH_QUORUM')} of them together) on ground the side rarely takes; spawn and its exits "
            f"add nothing. Timing may drift a little ({get('PLAYMATCH_BAND_MAX_SEC'):g} s at most). The match ends "
            f"where the two part, or when either round is down to fewer than {get('PLAYMATCH_MIN_ALIVE_START')} alive. "
            f"Grenades and buys are shown, never scored.{_rules_said(result)} The How alike slider sets how close two "
            f"openings must be to count as the same. An opening of several rounds is listed when its rounds are more "
            f"alike than chance would make them (rounds of the team that share no plan); a pair needs far more than "
            f"ten rounds do. One that could be chance is shown greyed.{_field_said(result)}")


def chance_table(result: dict) -> str:
    """c(n) per group size, in plain words, from the result's `chance` (none for a result without it)."""
    ch = result.get("chance") or {}
    if not ch.get("c"):
        return ""
    sizes = sorted(ch["c"], key=int)
    shown = [n for n in sizes if int(n) <= 10] + ([sizes[-1]] if int(sizes[-1]) > 10 else [])
    cells = "".join(f'<tr><td class="num">{escape(n) if int(n) <= 10 or n != sizes[-1] else escape(n) + "+"}</td>'
                    f'<td class="num">{ch["c"][n]:.2f}</td></tr>' for n in shown)
    null = " and ".join(x for x in (f"{ch.get('field', 0)} other-team rounds" if ch.get("field") else "",
                                     f"{ch.get('pseudo', 0)} made-up rounds" if ch.get("pseudo") else "") if x)
    return (f'<details class="chance-table"><summary class="faint">How alike chance alone makes them</summary><p class="hint faint">'
            f'Each of the {ch.get("team_rounds", 0)} rounds as the example, against {escape(null or "no other rounds")} '
            f'that share no plan with it (made-up rounds: five players of the team, each from another round). An '
            f'opening of n rounds is listed when its rounds score above the line for n: fewer than '
            f'{ch.get("groups", 0.5):g} groups that alike are expected by chance over all the rounds.</p><table '
            f'class="ctab"><thead><tr><th>rounds</th><th>needs a score above</th></tr></thead><tbody>{cells}</tbody>'
            f'</table></details>')


def _field_said(result: dict) -> str:
    """How an opening's verdict was read (none for a result from before field.py)."""
    if "field" not in (result.get("groups") or {}):
        return ""
    return (" Each opening is also matched against the other teams' rounds on this side (the same score: one of "
            "their rounds runs it when it matches the example round and half the others), within each match, so a "
            f"match where both teams do it counts for nothing. {verdict_rule(team_name(result))} Information only, "
            "never a filter.")


def _rules_said(result: dict) -> str:
    """The length rule in one sentence, as the result ran (none when the side has none)."""
    cfg = result.get("config") or {}
    length = float(cfg.get(f"PLAYMATCH_MIN_STRETCH_SEC_{result['side']}", min_stretch_sec(result["side"])))
    n_out = (result.get("ruled_out") or {}).get("n", 0)
    if length <= 0:
        return ""
    return (f" A match counts only from {length:g} s long" + (f" ({n_out} pairs left out by this rule)." if n_out else "."))


def _top_bar(result: dict, side: str, facts: str, extra: str = "") -> str:
    team = team_name(result)
    matches = len({p["key"].rsplit(":", 1)[0] for p in result["plays"]})
    others = other_teams_line(team, len(result["plays"]), _field_count(result), matches)
    return (f'<header class="top"><span class="brand-logo">{theme.logo_svg()}</span><span class="what">{escape(team)} '
            f'openings</span><span class="side side-{escape(side)}">{escape(side)}</span><span class="dim">'
            f'{escape(result.get("map", ""))}</span><span class="faint facts">{escape(facts)}</span>{extra}'
            f'<span class="faint others">{escape(others)}</span><p id="pm-verdict" class="pm-verdict"></p></header>')


def _field_count(result: dict) -> int:
    """The other teams' rounds on the side the verdicts were read against."""
    rows = [r for rows in ((result.get("groups") or {}).get("field") or []) for r in rows]
    return rows[0]["field_rounds"] if rows else 0


def _cutbar() -> str:
    return ('<div class="cutbar"><label for="cut" class="label">How alike</label><span class="faint">looser</span>'
            '<input id="cut" type="range" min="0" step="1" value="0" aria-label="How alike two openings must be: '
            'looser to the left, stricter to the right"><span class="faint">stricter</span><span id="cut-value" '
            'class="num val" hidden></span><button type="button" class="btn" id="copy-cut" title="Copy this setting '
            '(for the analyst)">Copy setting</button><span id="cut-summary" class="dim"></span></div>')


def duo(fit: bool = False, lead: float | None = None, panes: int = 2) -> str:
    """The two-pane player (`panes` of them); `fit`: the whole map in view, wheel to zoom, drag to pan, double-click or
    Fit to reset; `lead`: seconds each pane starts before its own start (None: the player's own)."""
    pane = ('<div class="pane"><canvas role="img" aria-label="One occurrence replayed"></canvas>'
            '<div class="lab"><span class="which faint"></span><span class="clk num"></span></div></div>')
    return (f'<div class="duo"><div class="panes">{pane * panes}</div><div class="ctl"><button type="button" class="pp">Play'
            '</button><span class="clk num"></span><input type="range" min="0" value="0" aria-label="Time from the start">'
            '<button type="button" class="spd">1x</button>'
            f'{"<button type=\"button\" class=\"fit\">Fit</button>" if fit else ""}</div></div>').replace(
                'class="duo"', ('class="duo" data-fit="map"' if fit else 'class="duo"')
                + (f' data-lead="{lead:g}"' if lead is not None else ''), 1)


def _play(p: dict, label: str, href: str | None, letter: str) -> str:
    name = (f'<a href="{escape(href)}" target="_blank" title="Open in the viewer">{escape(label)}</a>' if href
            else escape(label))
    name = f'<b class="ab">{letter}</b>{name}'
    tag = '<span class="tag" title="Its opening is closer to one of the other teams\' rounds than to any of this team\'s">like another team\'s</span>' \
        if p.get("theirs") else ""
    return (f'<span class="pl">{name}{tag}<span class="faint">{escape(p["buy"])}</span>'
            f'<span class="dim">{escape(round_ending(p))}</span></span>')


def round_ending(p: dict) -> str:
    """How the play's ROUND ended (not the play): "round: planted B, won" / "round: no plant, lost"."""
    plant = f"planted {p['round_plant']}" if p.get("round_plant") else "no plant"
    won = {True: ", won", False: ", lost"}.get(p.get("won"), "")
    return f"round: {plant}{won}"


def stretch(seg: list[float], shift: float, a: dict, b: dict) -> str:
    """'A from 1:55 left (0 s in) for 30 s matches B from 1:55 left (0 s in) for 30 s (B 2 s later)': the shared stretch
    on each round's own clock (src/clock.py's moment), and B's shift against A; seg is [a0, a1, b0, b1] in s since
    freeze end."""
    when = f"B {abs(shift):.0f} s {'later' if shift > 0 else 'earlier'}" if round(shift) else "same timing"
    return (f"A from {moment(seg[0], a.get('plant_t'))} for {seg[1] - seg[0]:.0f} s matches B from "
            f"{moment(seg[2], b.get('plant_t'))} for {seg[3] - seg[2]:.0f} s ({when})")


def stretch_len(seg: list[float]) -> float:
    """The stretch's length on the shorter of the two clocks (s)."""
    return min(seg[1] - seg[0], seg[3] - seg[2])


def _pair(q: dict, plays: list[dict], labels: dict[str, str], hrefs: list, tracks: dict) -> str:
    a, b = plays[q["a"]], plays[q["b"]]
    seg = q["seg"]
    occ = [{"key": a["key"], "start": seg[0], "end": seg[1]}, {"key": b["key"], "start": seg[2], "end": seg[3]}]
    playable = " playable" if all(p["key"] in tracks for p in (a, b)) else ""
    drop = f'<p class="say faint">Dropped: {escape(q["dropped_text"])}</p>' if q.get("dropped_text") else ""
    rep = f'<p class="say faint">Not scored: {escape(q["reported"])}</p>' if q.get("reported") else ""
    return (f'<li class="pair{playable}" data-s="{q["S"]}" data-na="{q.get("na", -1)}" data-nb="{q.get("nb", -1)}" '
            f'data-len="{stretch_len(seg):g}" data-pair="{escape(json.dumps(occ))}"><span class="d num">{q["S"]:.2f}'
            f'</span><div class="two">{_play(a, labels[a["key"]], hrefs[q["a"]], "A")}'
            f'{_play(b, labels[b["key"]], hrefs[q["b"]], "B")}</div>'
            f'<p class="say"><b class="until">{escape(stretch(seg, q["shift"], a, b))}</b> · '
            f'{escape(q.get("text") or "")}</p>{drop}{rep}</li>')


ANSWERS = (("same", "Same play"), ("partly", "Partly"), ("different", "Different"))


def label_data(result: dict, labels: dict[str, str]) -> dict | None:
    """The label set as the Label view reads it (None without one): its id and side (the answers' storage key), and
    per pair what is played (the two occurrences), what is shown before the answer (the two rounds, the phase) and
    after it (S, the stretch on each round's clock, the sentence), and what is exported."""
    ls = result.get("label_set")
    tracks = result.get("tracks") or {}
    if not ls or not ls.get("pairs"):
        return None
    by_key = {p["key"]: p for p in result["plays"]}
    pairs = []
    for e in ls["pairs"]:
        a, b = e["a"], e["b"]
        if a["key"] not in tracks or b["key"] not in tracks:
            continue
        seg = [a["start"], a["end"], b["start"], b["end"]]
        pairs.append({"pair": e["pair"], "phase": e["phase"], "S": e["S"], "shift": e["shift"], "a": a, "b": b,
                      "la": labels.get(a["key"], a["key"]), "lb": labels.get(b["key"], b["key"]),
                      "stretch": stretch(seg, e["shift"], by_key[a["key"]], by_key[b["key"]]), "text": e["text"]})
    return {"id": ls["id"], "side": result["side"], "pairs": pairs} if pairs else None


def _label_view(d: dict) -> str:
    """The Label view's static parts (playmatch_label.js fills them) and one hidden [data-pair] row per pair: the
    player loads a pair from such a row."""
    rows = "".join(f'<li data-pair="{escape(json.dumps([e["a"], e["b"]]))}"></li>' for e in d["pairs"])
    answers = "".join(f'<button type="button" class="btn ans" data-answer="{k}"><kbd>{n + 1}</kbd> {name}</button>'
                      for n, (k, name) in enumerate(ANSWERS))
    return (f'<div id="label-view" hidden><div class="labhead"><span class="num" id="lab-progress"></span>'
            f'<span class="faint" id="lab-pos"></span><span class="sp"></span>'
            f'<button type="button" class="btn" id="lab-prev" title="Previous pair (left arrow)">Previous</button>'
            f'<button type="button" class="btn" id="lab-next" title="Next pair (right arrow)">Next</button>'
            f'<button type="button" class="btn" id="lab-open">Next unanswered</button></div>'
            f'<div class="labcard"><div id="lab-pair" class="labpair"></div><p class="faint labq">Are the shaded parts '
            f'the same play?</p><div class="labans">{answers}<button type="button" class="btn" id="lab-replay" '
            f'title="Play the pair again from the start (R)">Replay</button></div><input id="lab-note" class="labnote" '
            f'type="text" placeholder="Note (optional)" aria-label="Note on this pair"><div id="lab-reveal" '
            f'class="labreveal" hidden></div></div>'
            f'<p class="hint faint">Keys: 1 Same play, 2 Partly, 3 Different, left and right arrows for the previous and '
            f'next pair, Space to pause, R to replay. The pair\'s S and sentence show once you have answered. Answers '
            f'stay in this browser until exported.</p><div class="labexport"><button type="button" class="btn" '
            f'id="lab-copy">Copy labels</button><button type="button" class="btn" id="lab-download">Download '
            f'labels.json</button><span id="lab-msg" class="faint"></span></div><ol id="label-rows" hidden>{rows}</ol>'
            f'</div>')
