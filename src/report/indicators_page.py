"""The page of the indicator search (designs/indicators_design.md, section 6), written for a coach: one self-contained
HTML file that opens offline, in the Coravela theme, with a round reviewer (review.js, drawn by the replay's renderer).

One view of one level at a time (Site, Play family, Exact setup; Play family first): the badges' record on unseen
matches (held_strip: claimed against held up, always in view), the coach's hypotheses (each tested alone), then one
section per play, most frequent first (a play's eco rounds after it from INDICATOR_SPLIT_MIN rounds): its name (it
stays in view over its table), a mini-map of its average setup, how it ends, the buys, and one table of its signs:
badge, sign, sign then play (the count and the rate to expect, never the raw percentage), normally, play had sign,
held up, warning, tell score; sortable by any column (default: badge, then score), at most INDICATOR_PAGE_CARD_MAX
rows at first. A narrower sign is a row only when it beats its parent by INDICATOR_TREE_GAIN. Filters on one line:
the badges (Strong and Maybe at first), min warning, a search; behind "More filters": min rounds, min sign to play,
the sign's family, signs there in nearly every round, the other teams. A play with no row says which filter hides
its signs. A row opens its full sentence ("When the CTs hear 3 or more Ts
running on B, FUT runs the B stack in 34 of 41 rounds (normally 51%). Warning: about 6 s before the hit. Seen in 10
matches."), the score's breakdown, its place in the tree and its rounds; Play opens a round in the reviewer: one round,
both teams, the whole round on its clock, from INDICATOR_REVIEW_LEAD_SEC before the sign, the sign and the setup moment
marked on the seek bar, the sign's people ringed; Previous / Next through its list, the three lists as tabs.
"""
from __future__ import annotations

import hashlib
import json
import re
from html import escape
from pathlib import Path

from src import config, theme
from src.layer3_reads.indicators.public import HOW
from src.layer3_reads.indicators.words import ct_raw, play
from src.report.glossary import badge_tips, other_teams_line, verdict_rule, verdicts, words_js
from src.report.highlights import sign_id, sign_items
from src.replay.builder import RADAR_DIR, RADAR_PX, radar_data_uri
from src.report.overlay import MOMENT, OVERLAY_CSS, area_labels
from src.report.playmatch_page import PAGE_CSS, help_pop, round_labels
from src.report.review_rounds import REVIEW_CSS, REVIEW_JS, reviewer
from src.viewer.page import DECODE_JS, HIGHLIGHT_CSS, HIGHLIGHT_JS, renderer

HERE = Path(__file__).parent
INDICATORS_JS = HERE / "indicators_page.js"
INDICATORS_CSS = HERE / "indicators_page.css"
COMMENTS_JS = HERE / "indicators_comments.js"      # the founder's comments on each sign and play
COMMENTS_CSS = HERE / "indicators_comments.css"
PLAYERS_JS = HERE / "indicators_players.js"        # the players' levels and the Player filter
BASE_LEVELS = ("coarse", "site", "fine")          # the level switch, in this order; Play family first
COLS = ("x", "y", "k", "nx", "ny", "p_yx", "p_xy", "base", "px", "lift", "matches", "lead", "q", "chance_pred",
        "order_null", "score", "s_gain", "s_pts", "s_hat", "s_low", "trust", "ho_m", "ho_up", "ho_keep", "ho_k", "ho_n",
        "ho_by", "parent", "f_n", "f_nx", "f_k",
        "f_ny", "f_px", "f_py", "f_pyx", "f_pxy", "f_q", "f_label")
HYP_NOTE = ("An idea a coach named for a Counter-Strike reason is judged on its own, not dug out of thousands of signs; "
            "with a handful of rounds it proves nothing yet: new demos are the real test.")


def build_info(result: dict) -> dict:
    """The build a page's comments belong to: the side, the demos and a hash of the config (`hash` also covers the
    demos: the key the comments are saved under in the browser)."""
    cfg = json.dumps(result.get("config", {}), sort_keys=True, default=str)
    demos = [Path(d).name for d in result.get("demos", [])]
    return {"side": result["side"], "team": result.get("team"), "map": result.get("map"), "built": result.get("built"),
            "demos": demos, "config_hash": hashlib.sha1(cfg.encode()).hexdigest()[:10],
            "hash": hashlib.sha1(json.dumps([result["side"], demos, cfg]).encode()).hexdigest()[:10]}


def moment(side: str) -> dict:
    """What the warning time counts to, per side, and its one-line definition. On T it is the set moment, `hit`
    seconds before the hit (the first of them goes onto the site): the warning says both."""
    lead = float(config.FORMATION_SETUP_LEAD_SEC)
    if side == "T":
        return {"word": "they are set", "hit": lead,
                "def": f"set: the last of them is in position, about {lead:g} s before the hit (the first of them goes "
                       f"onto the site)"}
    return {"word": MOMENT[side], "def": "set: the last of their players is in position"}


def _untimed(key: str) -> str:
    """A sign's key without its "by t" part: the signs a card shows once (the best of its times)."""
    return re.sub(r" @ by [\d.]+ s", "", key)


def back(sign: dict) -> int:
    """How many rounds before the round a round-history sign reads (the reviewer lists them): the last round, the last
    two ("two rounds ago", "the last two rounds ended ..."), up to three ("2 or 3 rounds ago"); 0 for any other sign."""
    if sign["family"] != "history":
        return 0
    sid = sign["id"]
    return 3 if sid.endswith("_gap") else 2 if sid.startswith("prev2_") or sid.endswith("_repeat") else 1


def _review_facts(r: dict) -> dict:
    """A round's facts for the reviewer: the round before it in the half, how it ended, kills for and against, the
    other side's buy, the scoreboard before it."""
    f = r.get("facts") or {}
    return {"prev": r.get("prev"), "how": HOW.get(f.get("end_reason") or "", f.get("end_reason")),
            "kf": f.get("kills_for"), "ka": f.get("kills_against"), "ob": f.get("opp_buy"), "board": f.get("board")}


def field_payload(result: dict) -> dict:
    """The other teams' rounds on the side (field.py): each round's label, setup moment, buy, ending, and its Y per
    level; the examples a row shows."""
    rounds = result.get("field_rounds", [])
    labels = round_labels([r["key"] for r in rounds]) if rounds else {}
    return {"rounds": [{"label": labels[r["key"]], "key": r["key"], "st": r["setup_t"], "buy": r["buy"], "won": r["won"],
                        "plant": r["plant"]} | _span(r) for r in rounds],
            "y": result.get("field_y", {}),
            "examples": result["config"].get("INDICATOR_FIELD_EXAMPLES", config.INDICATOR_FIELD_EXAMPLES)}


def _span(r: dict) -> dict:
    """A round's event to shade on the reviewer's seek bar (`sp`: [t0, t1]) and the time it opens at (`op`), when the
    result has them (a timed-event Y: src/layer3_reads/rotations/result.py)."""
    return {k: r[k] for k in ("sp", "op") if r.get(k) is not None}


def match_labels(result: dict, labels: dict[str, str]) -> list[dict[str, str]]:
    """The result's matches (what a row's `ho_by` indexes): each match's demo and its name as the round labels give it
    ("mouz m1"), for the stability dots."""
    named = {r["key"].rsplit(":", 1)[0]: labels[r["key"]].rsplit(" R", 1)[0] for r in result["rounds"]}
    return [{"key": m, "label": named.get(m, m)} for m in result.get("matches", [])]


def levels_order(result: dict) -> list[str]:
    """The level switch in order: the result's own (`level_order`), else BASE_LEVELS."""
    return [k for k in result.get("level_order", BASE_LEVELS) if k in result["levels"]]


def payload(result: dict, labels: dict[str, str]) -> dict:
    """What the page script reads: the levels with their plays in words and their rows, the signs, the rounds."""
    cfg = result["config"]
    bases = sorted({_untimed(c["x"]) for c in result["indicators"]})
    group = {c["x"]: bases.index(_untimed(c["x"])) for c in result["indicators"]}
    levels = {}
    players = result.get("players") or {}
    for k, v in (result["levels"] | players.get("levels", {})).items():
        at = [v["cols"].index(c) for c in COLS]
        levels[k] = {"label": v.get("label", k), "y": v["y"], "n": v.get("n"), "player": v.get("player"),
                     "rows": [[r[i] for i in at] for r in v["rows"]], "apart": v.get("apart", []),
                     "ys": [{"name": y["name"], "noun": y.get("noun", y["name"]), "verb": y.get("verb", y["name"]), "size": y["size"],
                             "parent": y.get("parent", -1),
                             "types": y.get("types", [])} | ({"type": y["type"]} if "type" in y else {})
                            for y in v["ys"]]} | ({"cuts": v["cuts"]} if v.get("cuts") else {})
    swap = _ct_names(result, levels) if result["side"] == "CT" else {}
    return {"side": result["side"], "team": result.get("team") or "this team", "families": result["families"],
            "ct_holds": result.get("ct_holds"),
            "moment": result.get("moment") or moment(result["side"]), "trust_rule": result.get("trust_rule", {}),
            "levels": levels, "base_levels": levels_order(result), "cols": list(COLS),
            "areas": [{"name": a["name"], "px": a["px"]} for a in area_labels(result["map"], result.get("areas", []))],
            "rpx": RADAR_PX, "held": result.get("heldout") or {}, "held_p": players.get("heldout") or {},
            "x": [{"k": c["x"], "w": _swap(c["words"], swap), "f": c["family"], "g": group[c["x"]], "occ": _occ(c), "back": back(c),
                   "fo": _occ(c | {"occ": c.get("focc", [])})} | ({"ng": 1} if c.get("neg") else {})
                  for c in result["indicators"]], "build": build_info(result),
            "rounds": [{"label": labels[r["key"]], "key": r["key"], "st": r["setup_t"], "buy": r["buy"],
                        "won": r["won"], "plant": r["plant"], "fast": bool(r.get("fast")), "eco": bool(r.get("eco")),
                         "su": r.get("setup")}
                       | _review_facts(r) | _span(r) for r in result["rounds"]],
            "field": field_payload(result), "matches": match_labels(result, labels),
            "round_time": config.GAME_ROUND_TIME_SEC,
            "min_lead": cfg.get("INDICATOR_PAGE_MIN_LEAD_SEC", config.INDICATOR_PAGE_MIN_LEAD_SEC),
            "min_k": cfg.get("INDICATOR_PAGE_MIN_K", config.INDICATOR_PAGE_MIN_K),
            "max_px": cfg.get("INDICATOR_PAGE_MAX_PX", config.INDICATOR_PAGE_MAX_PX),
            "min_pyx": cfg.get("INDICATOR_MIN_PYX", config.INDICATOR_MIN_PYX),
            "split_min": cfg.get("INDICATOR_SPLIT_MIN", config.INDICATOR_SPLIT_MIN),
            "fast_sec": cfg.get("INDICATOR_FAST_SETUP_SEC", config.INDICATOR_FAST_SETUP_SEC),
            "tree_gain": cfg.get("INDICATOR_TREE_GAIN", config.INDICATOR_TREE_GAIN),
            "card_max": cfg.get("INDICATOR_PAGE_CARD_MAX", config.INDICATOR_PAGE_CARD_MAX),
            "hypotheses": [{c: h[c] for c in COLS + ("level", "words", "found") if c in h}
                           for h in result.get("hypotheses", [])], "hyp_note": HYP_NOTE,
            "coach": result.get("coach", []),
            "players": players.get("players", []), "xp": players.get("xp", {}),
            "player_kinds": players.get("kinds", [])}


def _occ(sign: dict) -> list[list]:
    """A sign's occurrences [round, time, evidence] with, when it points at something in the round, its highlight
    items fourth (src/report/highlights.py: the reviewer draws them)."""
    out = []
    for o in sign["occ"]:
        hl = sign_items(sign_id(sign), o[1], o[2] if len(o) > 2 else {})
        out.append([*o[:3], hl] if hl else o[:3])
    return out


def _ct_names(result: dict, levels: dict) -> dict[str, str]:
    """A CT page's plans and setups named without the transit areas (walked through, not held: the CT cards'
    reading, `ct_holds`), in place in the payload's levels; returns old noun -> new noun for the signs naming a play."""
    transit = (result.get("ct_holds") or {}).get("transit") or []
    fam = [y["name"] for y in (result["levels"].get("coarse") or {}).get("ys", [])]
    parent = {y["name"]: y.get("parent", -1) for y in (result["levels"].get("fine") or {}).get("ys", [])}
    swap: dict[str, str] = {}
    for k, L in levels.items():
        if k.removesuffix("_eco") not in ("coarse", "fine"):
            continue
        for y in L["ys"]:
            f = parent.get(y["name"], -1) if k.startswith("fine") else -1
            w = play(k, ct_raw(y["name"], transit), "CT", ct_raw(fam[f], transit) if 0 <= f < len(fam) else None)
            swap[y["noun"]] = w["noun"]
            y["noun"], y["verb"] = w["noun"], w["verb"]
    for k, L in levels.items():           # a player's levels name the team's setups too ("<setup> with him in Cave")
        if k.removesuffix("_eco") not in ("coarse", "fine"):
            for y in L["ys"]:
                y["noun"], y["verb"] = _swap(y["noun"], swap), _swap(y["verb"], swap)
    return swap


def _swap(text: str, swap: dict[str, str]) -> str:
    for old, new in swap.items():
        if old and old in text:
            text = text.replace(old, new)
    return text


def render(result: dict, review: dict | None = None, extra: tuple[str, str] = ("", ""),
           head: tuple[str, str] | None = None) -> str:
    """The page for one side's result (indicators_<side>.json); `review`: the reviewer's rounds in full and its
    config (review_rounds.rounds / page_config), {"rounds": {key: blob}, "config": {...}}; None: no reviewer.
    `extra`: (HTML above the plays, a script after the page's), `head`: (title, facts line), for a page built on this
    one (src/report/plan_changes.py)."""
    side, rows = result["side"], result["rounds"]
    labels = round_labels([r["key"] for r in rows])
    data = payload(result, labels)
    rounds = (review or {}).get("rounds") or {}
    min_lead = result["config"].get("INDICATOR_PAGE_MIN_LEAD_SEC", config.INDICATOR_PAGE_MIN_LEAD_SEC)
    body = (f'{_top(result, *(head or (None, None)))}{_how(result)}<section class="main"><aside class="left">'
            f'{reviewer(data["moment"]["word"]) if rounds else ""}'
            f'<p id="in-note" class="hint" role="status"></p>'
            f'{_notes(result)}</aside><div class="right">{_levels(result)}{held_strip(result.get("heldout"), min_lead=min_lead)}'
            f'{held_strip((result.get("players") or {}).get("heldout"), "players", hidden=True, min_lead=min_lead)}'
            f'{tendencies_html(result.get("tendencies"), result.get("team") or "they")}'
            f'{_controls(result)}{extra[0]}<div id="plays" class="plays"></div><section id="hyps" class="hyps" '
            f'hidden></section></div></section>')
    script = (f'<script type="application/json" id="in-data">{_json(data)}</script>\n'
              f'<script type="application/json" id="rv-rounds">{_json(rounds)}</script>\n'
              f'<script type="application/json" id="rv-config">{_json((review or {}).get("config") or {})}</script>\n'
              f'<script>\n{words_js(data["team"], side)}\n{renderer()}\n{DECODE_JS.read_text(encoding="utf-8")}\n'
              f'{HIGHLIGHT_JS.read_text(encoding="utf-8")}\n{REVIEW_JS.read_text(encoding="utf-8")}\n{COMMENTS_JS.read_text(encoding="utf-8")}\n'
              f'{PLAYERS_JS.read_text(encoding="utf-8")}\n'
              f'{INDICATORS_JS.read_text(encoding="utf-8")}\n{extra[1]}</script>')
    title = escape(head[0] if head else f"Reading {data['team']} {side}")
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>'
            f'<style>\n{theme.css()}\n{PAGE_CSS.read_text(encoding="utf-8")}\n{INDICATORS_CSS.read_text(encoding="utf-8")}\n{COMMENTS_CSS.read_text(encoding="utf-8")}'
            f'\n{OVERLAY_CSS.read_text(encoding="utf-8")}\n{(RADAR_DIR / "radar.css").read_text(encoding="utf-8")}'
            f'\n{REVIEW_CSS.read_text(encoding="utf-8")}\n{HIGHLIGHT_CSS.read_text(encoding="utf-8")}'
            f'</style></head><body class="in-{escape(side)}"><svg width="0" height="0" style="position:absolute" '
            f'aria-hidden="true"><defs><image id="radar" href="{radar_data_uri(result["map"])}" x="0" y="0" '
            f'width="{RADAR_PX}" height="{RADAR_PX}"/></defs></svg>{body}\n{script}\n</body></html>\n')


def _top(result: dict, title: str | None = None, facts: str | None = None) -> str:
    """The header; `title` and `facts` for a page built on this one (plan changes)."""
    side, c = result["side"], result["counts"]
    team = result.get("team") or "this team"
    who = "CTs" if side == "T" else "Ts"
    head = title or f"How to read {team} on {side}"
    line = facts or (f"{c['rounds']} rounds: what the {who} can see coming" + (
        ". A plan is read when the last CT first stops; players still move after that" if side == "CT" else ""))
    matches = len(result.get("matches") or []) or len({r["key"].rsplit(":", 1)[0] for r in result["rounds"]})
    others = other_teams_line(team, c["rounds"], len(result.get("field_rounds") or []), matches)
    return (f'<header class="top"><span class="brand-logo">{theme.logo_svg()}</span><h1 class="what">{escape(head)}'
            f'</h1><span class="side side-{escape(side)}">{escape(side)}</span><span class="dim">'
            f'{escape(result.get("map", ""))}</span><span class="faint facts">{escape(line)}</span>'
            f'<span id="cm-count" class="cm-count faint" role="status"></span>'
            f'<span class="faint others">{escape(others)}</span></header>')


def _how(result: dict) -> str:
    """The short reading guide; its example is the page's own sign on its biggest plan (the script fills it, and
    drops the line when there is none)."""
    m = result.get("moment") or moment(result["side"])
    tips = badge_tips()
    team = result.get("team") or "this team"
    return help_pop(f'<ul class="how">'
            f'<li id="example" class="example"></li>'
            f'<li>A sign is something the other side can see, hear or know first. One section per plan, most frequent '
            f'first; its table lists the signs that give it away (Sign, then play: how often the sign was followed by '
            f'the play; Play had sign: how often the play showed the sign). Click a row for the full sentence, its '
            f'narrower and more general versions, and its rounds to watch.</li>'
            f'<li>Matches it showed in: of the matches where the sign came up, in how many the play then came more '
            f'often than normal. Its dots, one per match with the sign: <span class="dot d2" aria-hidden="true"></span> '
            f'the play came in most of its rounds with the sign, <span class="dot d1" aria-hidden="true"></span> more '
            f'often than normal but not most, <span class="dot d0" aria-hidden="true"></span> no more than normal; '
            f'<span class="dot d2 lean" aria-hidden="true"></span> ringed: without that match the sign would not be '
            f'listed. Found again: with each of those matches left out, in how many the search still listed the sign '
            f'(checked on a new match). Click a dot to watch the rounds of that match.</li>'
            f'{held_line(result.get("heldout"))}{held_line((result.get("players") or {}).get("heldout"), "Player signs")}'
            f'<li><span class="trust t2">Strong</span> {escape(tips["Strong"].split(": ", 1)[1])} '
            f'<span class="trust t1">Maybe</span> {escape(tips["Maybe"].split(": ", 1)[1])} Weak is off at first. '
            f'Warning time counts to the moment {escape(m["word"])} '
            f'<span class="tip" title="{escape(m["def"])}" tabindex="0">(what is that?)</span>.</li>'
            f'<li>{escape(verdict_rule(team))} Picked on {escape(team)}\'s own numbers, so a gap looks bigger than it is.</li>'
            f'<li>{escape(HYP_NOTE)}</li></ul>')


def held_line(held: dict | None, what: str = "") -> str:
    """The badges checked on matches left out (heldout.py's calibration), as one line of the guide: every row, then
    the rows the page shows at first when `held` has them; `what` names the list it is about (a page with several)."""
    held = held or {}
    line = lambda c: (f'on paper {c["claimed"] * 100:.0f}%, on a new match {c["held"] * 100:.0f}% '    # noqa: E731
                      f'(normally {c["base"] * 100:.0f}%{"; worse than guessing: ignore them" if c["held"] < c["base"] else ""})')
    parts = []
    for t, name in ((2, "Strong"), (1, "Maybe")):
        every, shown = held.get("all", {}).get(name, {}), held.get("shown", {}).get(name, {})
        if every.get("rounds"):
            parts.append(f'<span class="trust t{t}">{name}</span> signs {line(every)}' + (
                "" if "shown" not in held else "; those shown at first "
                + (line(shown) if shown.get("rounds") else "had too few rounds to check")))
    if not parts:
        return ""
    head = f'{escape(what)}: checked' if what else 'Checked'
    return (f'<li class="heldout">{head} on a new match (each of the {held["matches"]} matches left out in turn, the '
            f'search run on the others): {". ".join(parts)}. Expect the new-match number, not the row\'s own.</li>')


STRIP_TIP = ("On paper: what the signs say on every match. On a new match: hiding one match at a time, searching the "
             "others and re-checking each sign on the hidden one, how often the sign was right.")
HELD_WEAK_POINTS = 0.15      # a badge that held up by less than this over normal on a new match is called a hint
HELD_FEW_ROUNDS = 30         # under this many checked rounds the strip says how few


def claimed_held(c: dict) -> str:
    """Claimed against held up in one plain sentence (the strip's tooltips): "The page says 79%; hiding one match at
    a time and re-checking on it, the sign was right 74% of the time (a guess: 43%).\""""
    return (f'The page says {c["claimed"] * 100:.0f}%; hiding one match at a time and re-checking on it, the sign was '
            f'right {c["held"] * 100:.0f}% of the time (a guess: {c["base"] * 100:.0f}%).')


def held_strip(held: dict | None, of: str = "", hidden: bool = False, min_lead: float | None = None) -> str:
    """The page's own record, in plain words and always in view. First, loud, the signs the page lists at first
    (the default filters, `min_lead` s of warning or more): what their badges said on paper against what a new match
    showed, or that too few could be checked (unproven). Then, smaller, every sign whatever its warning, on one scale
    from 0 to 100% with the plays' normal rate. "" without the check. `of`: the list it is the record of ("players":
    the script shows it on the Players level); `hidden`: not shown at first."""
    held = held or {}
    rows = []
    for t, name in ((2, "Strong"), (1, "Maybe")):
        c = held.get("all", {}).get(name, {})
        if not c.get("rounds"):
            continue
        pc = {k: c[k] * 100 for k in ("claimed", "held", "base")}
        gain = c["held"] - c["base"]
        verdict = ("worse than guessing: ignore" if gain < 0 else "no better than a guess" if gain == 0 else
                   "a hint, not a read" if gain < HELD_WEAK_POINTS else "")
        few = f' <span class="hs-few">only {c["rounds"]} rounds checked</span>' if c["rounds"] < HELD_FEW_ROUNDS else ""
        tip = f'{claimed_held(c)} ({c["tested"]} signs with the badge, checked {c["rounds"]:,} times.)'
        rows.append(
            f'<div class="hs-row{" weak" if verdict else ""}" title="{escape(tip)}"><span class="trust t{t}">{name}</span>'
            f'<p><span class="hs-c">on paper {pc["claimed"]:.0f}%</span>, <b class="hs-h">on a new match {pc["held"]:.0f}%</b> '
            f'<span class="hs-b">(a guess: {pc["base"]:.0f}%)</span>'
            f'{f" <em>{verdict}</em>" if verdict else ""}{few}</p>'
            f'<span class="hs-bar" aria-hidden="true"><i class="b" style="left:{pc["base"]:.1f}%"></i>'
            f'<i class="h" style="width:{pc["held"]:.1f}%"></i><i class="c" style="left:{pc["claimed"]:.1f}%"></i></span></div>')
    if not rows:
        return ""
    warn = f"With {min_lead:g} s of warning or more (the signs listed at first)" if min_lead else "The signs listed at first"
    shown, first = held.get("shown"), ""
    if shown is not None:
        parts, checked = [], False
        for name in ("Strong", "Maybe"):
            c = shown.get(name, {})
            if c.get("rounds"):
                checked = True
                low = " (worse than guessing)" if c["held"] < c["base"] else ""
                parts.append(f'{name} said {c["claimed"] * 100:.0f}% on paper, {c["held"] * 100:.0f}% on a new match '
                             f'(a guess: {c["base"] * 100:.0f}%){low}')
            elif c.get("rows"):
                parts.append(f'{name}: too few rounds to check, unproven')
        if parts:
            lead = "" if checked else " No sign could be checked: unproven."
            tips = " ".join(f"{name}: {claimed_held(shown[name])}" for name in ("Strong", "Maybe")
                            if shown.get(name, {}).get("rounds"))
            first = (f'<p class="hs-lead" title="{escape(tips)}"><b>{escape(warn)}:</b> {escape("; ".join(parts))}.'
                     f'{lead}</p>')
    legend = ('<p class="hs-key" aria-hidden="true"><i class="k-h"></i>on a new match <i class="k-c"></i>on paper '
              '<i class="k-b"></i>a guess</p>')
    under = ('<p class="hs-sub">Every sign, whatever its warning (most of the late ones confirm a play as it '
             'happens rather than warn of it):</p>')
    return (f'<section class="heldstrip" data-held="{escape(of or "team")}"{" hidden" if hidden else ""} '
            f'aria-label="The badges checked on a new match"><h2 title="{escape(STRIP_TIP)}">Checked on a new match'
            f'{" (player signs)" if of else ""} '
            f'<span class="faint">Each of the {held["matches"]} matches left out in turn, the search run on the others, '
            f'then checked on it. Expect these numbers, not a row\'s own.</span></h2>{first}{under}{"".join(rows)}{legend}'
            f'</section>')


TEND_TIPS = ("The difference could well be chance (or too few rounds to say).",
             "The matches left out agree on the direction, but it could still be chance.",
             "Unlikely to be chance, and the matches left out showed it too.")


def _tend_facts(w: dict, when: dict[str, str]) -> str:
    """A tendency's numbers in words: its matches, the luck check, the matches left out, what explains it."""
    held = (f'on matches left out (the direction read on the others) {w["hk_hi"]} of {w["hn_hi"]} vs {w["hk_lo"]} '
            f'of {w["hn_lo"]}' if w["hn_hi"] and w["hn_lo"] else "too few rounds to check on a match left out")
    by = (f' Mostly because {when[w["by"]]}: with that held fixed, this alone no longer matters (p '
          f'{w["p_within"]:.2g}).' if w.get("by") else "")
    return (f'In {w["m"]} matches; could be chance: q {w["q"]:.2g} (the rounds dealt at random within each match); '
            f'{held}.{by}')


def _tend_item(t: dict, w: dict, mates: list, when: dict[str, str]) -> str:
    tag = lambda v: (f'<span class="tl l{v["label"]}" title="{escape(TEND_TIPS[v["label"]])}">'     # noqa: E731
                     f'{escape(t["labels"][v["label"]])}</span>')
    sub = "".join(f'<li class="mate"><span class="faint">Goes with it (the two situations overlap, phi {phi:.2f}):'
                  f'</span> {tag(m)} {escape(m["words"])} <span class="faint">{escape(_tend_facts(m, when))}</span></li>'
                  for m, phi in mates)
    return (f'<li>{tag(w)} <b>{escape(w["words"])}</b> <span class="faint">{escape(_tend_facts(w, when))}</span>'
            f'{f"<ul>{sub}</ul>" if sub else ""}</li>')


def tendencies_html(t: dict | None, team: str) -> str:
    """The tendencies (tendencies.py): general statements across the plays, most sure first, a statement's correlated
    situations under it ("goes with", and which one explains the other), the first INDICATOR_TEND_PAGE_TOP in view,
    the rest behind "More tendencies", all in one fold (the plays stay first); "" without any."""
    rows = (t or {}).get("rows") or []
    if not rows:
        return ""
    when = {c["id"]: c["when"] for c in t["contexts"]}
    taken, items = set(), []
    for i, w in enumerate(rows):
        if i in taken:
            continue
        mates = [(rows[j], phi) for j, phi in w.get("with", []) if j not in taken and j != i]
        taken |= {i} | {j for j, _ in w.get("with", [])}
        items.append(_tend_item(t, w, mates, when))
    top = config.INDICATOR_TEND_PAGE_TOP
    more = (f'<details class="tend-more"><summary>More tendencies ({len(items) - top})</summary><ol start="{top + 1}">'
            f'{"".join(items[top:])}</ol></details>' if len(items) > top else "")
    n = [sum(w["label"] == i for w in rows) for i in range(3)]
    return (f'<details class="tend" id="tend"><summary><b>Tendencies</b> <span class="faint">{n[2]} hold up, {n[1]} '
            f'lean, {n[0]} could be chance, of {len(rows)} checked</span></summary><p class="faint">What '
            f'{escape(team)} do more or less often in a situation (the score, a streak, last round, the half, the '
            f'buy), over every plan; pistol rounds left out. Situations that go together are listed together.</p><ol>'
            f'{"".join(items[:top])}</ol>{more}</details>')


def _levels(result: dict) -> str:
    """The level switch: what a play is."""
    levels, order = result["levels"], levels_order(result)
    lv_buttons = "".join(f'<button type="button" class="{"on" if k == order[0] else ""}" data-level="{k}">'
                         f'{escape(levels[k].get("label", k))}</button>' for k in order)
    return (f'<div class="bars"><div class="seg levels" role="tablist" aria-label="What a play is">{lv_buttons}</div>'
            f'</div>')


def _controls(result: dict) -> str:
    """The filters on one line: the badges, the warning, the search; the others behind "More filters"."""
    cfg = result["config"]
    kinds = "".join(f'<option value="{escape(k)}">{escape(v)}</option>' for k, v in result["families"].items())
    px = cfg.get("INDICATOR_PAGE_MAX_PX", config.INDICATOR_PAGE_MAX_PX)
    warn_tip = "seconds from the sign to the moment they are set; signs known before the round always pass"
    tips = badge_tips()
    v = verdicts(result.get("team") or "this team")
    badge = lambda t, name, on: (f'<label class="chk" title="{escape(tips.get(name, ""))}"><input type="checkbox" '
                                 f'data-badge="{t}"{" checked" if on else ""}><span class="trust t{t}">{name}</span></label>')
    field = lambda i, text, tip: (f'<label class="fld" for="{i}" title="{escape(tip)}">{text}<input id="{i}" '
                                  f'type="number" min="0" step="1"></label>')
    return (f'<div class="opts" role="group" aria-label="Filters">'
            f'<span class="grp">{badge(2, "Strong", True)}{badge(1, "Maybe", True)}{badge(0, "Weak", False)}</span>'
            f'{field("minw", "Min warning (s)", warn_tip)}'
            f'<input id="q" type="search" placeholder="Find a sign or a play" aria-label="Find a sign or a play">'
            f'<details class="moref" id="moref"><summary>More filters<span id="more-n" class="num"></span></summary>'
            f'<div class="pop moref-body">'
            f'{field("minr", "Min rounds", "rounds with the sign and the play")}'
            f'{field("minp", "Min sign to play (%)", "how often the sign must be followed by the play; Strong and Maybe need "
                    f"{cfg.get("INDICATOR_MIN_PYX", config.INDICATOR_MIN_PYX) * 100:g}% anyway")}'
            f'<select id="kind" aria-label="Sign family"><option value="">Every sign family</option>{kinds}</select>'
            f'<select id="field" aria-label="Against the other teams"><option value="">Against the other teams: any</option>'
            f'<option value="2">{escape(v[2])}</option><option value="1">{escape(v[1].capitalize())}'
            f'</option><option value="0">{escape(v[0].capitalize())}</option></select>'
            f'<label class="chk" title="signs there in {px * 100:g}% or more of their rounds"><input type="checkbox" '
            f'id="common">Include near-constant signs</label>'
            f'<span id="cm-tools" class="cm-tools"></span></div></details>'
            f'<span id="shown" class="shown" role="status"></span></div>')


def _notes(result: dict) -> str:
    items = "".join(f"<li>{escape(n)}</li>" for n in result["notes"])
    rules = "".join(f"<li>{escape(v)}</li>" for v in badge_tips().values())
    return (f'<details class="chance-table"><summary class="faint">What counts as a sign, and the badges</summary>'
            f'<ul class="notes">{rules}{items}</ul></details>')


def _json(data) -> str:
    return json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
