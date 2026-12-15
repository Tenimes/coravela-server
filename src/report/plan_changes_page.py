"""The plan changes page, one per side (designs/plan_changes_design.md): the indicators page (indicators_page.py: the
same tables, filters, tell score, badges, comments, round labels and round reviewer) on one side's result, its level
switch the two lists (what the other side sees, what the changing side knew) at the three levels of the change's
tree, with one section of its own above the tables: the T / CT tabs (links to the other side's page), and every plan
change of the side, each playable in the reviewer from its moment (the change shaded on the seek bar). A reviewed
sign's round opens at its change too, the sign marked before it."""
from __future__ import annotations

import json
from html import escape
from pathlib import Path

from src import config
from src.layer3_reads.findings import questions
from src.report.highlights import move_item
from src.report.indicators_page import held_line, render as indicators_render

HERE = Path(__file__).parent
PAGE_JS = HERE / "plan_changes_page.js"
FILES = {"T": "plan_changes_T.html", "CT": "plan_changes_CT.html"}
# the section in the indicator page's design language (indicators_page.css .play / .ph, formation's table.mem): one
# card, the changes' count as its hero, the side tabs above it; on a phone the players and the plan go
CSS = ("#pc { margin: 0 0 16px; } #pc .ph h3 { font-size: var(--fs-xl); } #pc .lede { margin: 0; font-size: var(--fs-sm); } "
       "#pc ul.faint { margin: 0; padding-left: 18px; font-size: var(--fs-sm); } "
       "nav.pc-tabs { display: flex; gap: 6px; margin: 0 0 10px; } "
       "nav.pc-tabs a { padding: 6px 14px; border: 1px solid var(--line); border-radius: 999px; color: var(--text-2); "
       "text-decoration: none; font-size: var(--fs-sm); } "
       "nav.pc-tabs a[aria-current=page] { background: var(--surface-2); color: var(--text-1); border-color: var(--text-3); } "
       "#pc .tablewrap { border-top: 1px solid var(--line-soft); padding: 2px 16px 10px; overflow-x: auto; } "
       "#pc table { width: 100%; border-collapse: collapse; font-size: var(--fs-sm); } "
       "#pc th { text-align: left; font-weight: 500; color: var(--text-3); padding: 8px 8px 6px 0; "
       "border-bottom: 1px solid var(--line); white-space: nowrap; } "
       "#pc td { padding: 5px 8px 5px 0; border-bottom: 1px solid var(--line-soft); vertical-align: middle; } "
       "#pc tbody tr:last-child td { border-bottom: 0; } #pc tbody tr:hover td { background: var(--surface-2); } "
       "#pc td.bt { text-align: right; white-space: nowrap; } "
       "@media (max-width: 700px) { #pc .tablewrap { padding: 2px 12px 8px; } "
       "#pc table th:nth-child(4), #pc table td:nth-child(4), #pc table th:nth-child(6), "
       "#pc table td:nth-child(6) { display: none; } }")
KIND_WORDS = {"any": "plan changes", "failed attempt": "failed attempts, then the other site",
              "possible fake": "possible fakes", "late change": "late changes of site",
              "before the T hit": "changes before the T hit", "after the T hit": "changes after the T hit"}
FEW_ROUNDS = 10              # a count under this many rounds is too few to call, whatever the other teams do


def _setup(posts: dict) -> str:
    return "-".join(str(posts.get(a, 0)) for a in ("A", "Mid", "B"))


def data(result: dict) -> dict:
    """The section's rows: every plan change with its round's index on the page, the players by name, the plan and
    its highlight (the movers' move, highlights.py)."""
    out = []
    for i, r in enumerate(result["rounds"]):
        c = r.get("change")
        if c is None:
            continue
        names = r.get("names") or {}
        row = {"i": i, "players": [names.get(p, p) for p in c["players"]]} | {k: c[k] for k in ("t", "t1", "src", "dst",
                                                                                                  "kind")}
        row["hl"] = [move_item(row["players"], c["t"], max(c["t"], c["t1"]), "plan change")]
        plan, ch = r["plan"], r["plan"]["change"]
        if result["side"] == "T":
            row |= {"how": plan["how"], "plan_t": plan["plan_t"], "by": ch["by"], "outcome": ch["outcome"],
                    "losses": ch["losses"]}
        else:
            row |= {"setup": _setup(plan["setup"]), "hit_t": ch["hit_t"], "hit_site": ch["hit_site"]}
        out.append(row)
    return {"side": result["side"], "changes": out, "round_time": config.GAME_ROUND_TIME_SEC}


def versus_line(result: dict) -> str:
    """Each kind against the other teams, one clause each, with a verdict: "possible fakes 2 of 117 v 9 of 109 (like
    other teams)". The verdict is the coach's questions' rule (questions.versus_levels: exact within matches, BH over
    the kinds, QUESTIONS_MIN_GAIN, the matches), so this line never contradicts the tab's questions."""
    def has(w: dict, r: dict) -> bool:
        c = r.get("change")
        return c is not None and w["kind"] in ("any", c["kind"])
    rows = questions.versus_levels(result.get("versus") or [], result.get("rounds") or [],
                                   result.get("field_rounds") or [], has)
    return "; ".join(f"{KIND_WORDS.get(w['kind'], w['kind'])} {w['k']} of {w['n']} v {w['fk']} of {w['fn']} "
                     f"({w['verdict']})" for w in rows)


def tabs(side: str) -> str:
    """The T / CT tabs: links to each side's page (the files sit side by side)."""
    return '<nav class="pc-tabs" aria-label="Side">' + "".join(
        f'<a href="{FILES[s]}"{" aria-current=page" if s == side else ""}>{s} side</a>' for s in FILES) + "</nav>"


def _rounds(n: int) -> str:
    return f"{n} round{'' if n == 1 else 's'}"


def _lede(result: dict) -> str:
    c, side = result["counts"], result["side"]
    # a kind that never happened is left out of the list, not printed with a 0
    kinds = ", ".join(f"{KIND_WORDS.get(k, k)} {n}" for k, n in c["kinds"].items() if n)
    kinds = f" ({kinds})" if kinds else ""
    few = (f"{c['changed']} of {c['rounds']} v {c['field_changed']} of {c['field_rounds']} for the other teams: "
           + ("no change to call" if not c["changed"] else
              f"{_rounds(c['changed'])} {'is' if c['changed'] == 1 else 'are'} too few to call"
              if c["changed"] < FEW_ROUNDS else "see the verdicts below"))
    if side == "T":
        head = (f"{_rounds(c['changed'])} where the plan changed{kinds}. The plan is the first site they committed "
                f"to; {_rounds(c['no_plan'])} committed to none (a default or a split) and "
                f"count{'s' if c['no_plan'] == 1 else ''} as no change.")
    else:
        head = (f"{_rounds(c['changed'])} where 2 or more CTs left the site they held for the other one, before the "
                f"plant{kinds}.")
    return f"{head} {few}. Play opens the round at the change, shaded on the seek bar."


def section(result: dict) -> str:
    c, side = result["counts"], result["side"]
    versus = versus_line(result)
    versus = f'<p class="faint lede">Against the other teams: {escape(versus)}.</p>' if versus else ""
    lists = result.get("lists") or {}
    held = "".join(held_line(h, lists.get(k, k)) for k, h in (result.get("heldout_lists") or {}).items())
    held = f'<ul class="faint">{held}</ul>' if held else ""
    blob = json.dumps(data(result)).replace("</", "<\\/")
    cols = (("round", "moment", "from, to", "plan", "how", "moved", "then", "") if side == "T" else
            ("round", "moment", "from, to", "setup (A-Mid-B)", "when", "players", "the T hit", ""))
    head = "".join(f'<th scope="col">{escape(x)}</th>' for x in cols)
    n = c["rounds"] or 1
    hero = (f'<div class="ph-n" title="{c["changed"]} of {c["rounds"]} {side} rounds with a plan change"><b class="num">'
            f'{c["changed"]}</b><span class="num">of {c["rounds"]}</span><span class="num pc">'
            f'{c["changed"] / n * 100:.0f}%</span></div>')
    return (f'<style>{CSS}</style>{tabs(side)}<section id="pc" class="play" aria-label="{side} plan changes">'
            f'<header class="ph">{hero}<div class="ph-main"><div class="hl"><h3>{side} plan changes</h3></div>'
            f'<p class="faint lede">{escape(_lede(result))}</p>{versus}{held}</div></header>'
            f'<div class="tablewrap"><table class="pcs"><thead><tr>{head}</tr></thead><tbody id="pc-rows"></tbody>'
            f'</table></div></section><script type="application/json" id="pc-data">{blob}</script>')


def render(result: dict, review: dict | None = None) -> str:
    team = result.get("team") or "this team"
    side = result["side"]
    head = (f"{team}'s {side} plan changes", f"{result['counts']['rounds']} {side} rounds: where the plan changed "
                                             f"during the round, and what comes before it")
    # the result's "tendencies" are per-round flags for the indicator page's Tendencies, not that section's statements
    page = {k: v for k, v in result.items() if k != "tendencies"}
    return indicators_render(page, review, (section(result), PAGE_JS.read_text(encoding="utf-8")), head)
