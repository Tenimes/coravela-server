"""The Ask chat's claim audit (designs/chat_design.md section 4c): the numbers of an answer are references the code
printed (section 4b), but the words around them were checked by nothing. After an answer passes the checker
(src/app/chat/verify.py), one more call to the same client (config.CHAT_AUDIT_MODEL, else the chat's model) reads the
coach's question, the answer as the coach reads it and this turn's results as compact tables (the cells the narrator
saw), and must call the `audit` tool (its only tool; not forced: the chat's models refuse tool_choice): every claim the answer makes about the data, each with its exact words
(`span`), a verdict (supported / contradicted / unsupported) and the cells it rests on.

The model proposes, the code decides: a claim whose span does not stand in the answer is dropped; a cited cell must
exist (a successful result of this turn, a row it has, a column it has, or one of the result's own fields), and a
supported or contradicted claim with no such cell becomes unsupported. A contradicted claim sends the answer back to
the narrator with the claim and the cell's value as the code reads it (config.CHAT_AUDIT_RETRIES, a budget of its
own); the corrected answer goes through the checker and the audit again. Unsupported claims cost no retry: they come
back as `audit` [{span, at, verdict, why, cells}] (UTF-16 offsets, as `soft`), and the page underlines them. A
failing audit (the client raises, no tool call, a malformed reply) never blocks the answer: `audit_ok` false and the
answer as it is; `audit_ok` is null when no audit ran (config.CHAT_AUDIT off, or the answer did not pass the
checker).

Cost: the system prompt and the tool are the same for every question, so they carry the prompt-cache breakpoint
(config.CHAT_CACHE_TTL, as the narrator's prefix); the question, the answer and the tables are new every time and go
at full price (a cache write costs more than it saves when, as usually, the audit runs once). Each call's usage is
counted by the turn (`count`), so it is in the response's usage and the day's ledger."""
from __future__ import annotations

import ast
import json
import logging
import re
from collections import Counter
from typing import Any, Callable

from src import config
from src.app.chat import board_user, render
from src.app.chat import moment as moments

_LOG = logging.getLogger(__name__)
VERDICTS = ("supported", "contradicted", "unsupported")
FLAGGED = ("contradicted", "unsupported")       # what the page underlines
# a result's own fields a claim may cite as its `col` (a column of no row): the column word -> the result's key
RESULT_FIELDS = {"describe": "describe", "total": "total_rounds", "p": "test", "warnings": "warnings", "lead": "lead",
                 "at_base": "at_base", "unclear": "unclear"}
NO_CELL = "it cites no cell the results have"
CONSTANT = "a constant the program wrote, read from no data"      # a lookup column filled so (_filled)
ON_CONSTANT = f"it rests only on {CONSTANT}"
Count = Callable[[Any, str], None]
TOOL = {
    "name": "audit",
    "description": "Report every claim of the answer about the data, each with its verdict and the cells it rests on.",
    "input_schema": {
        "type": "object",
        "properties": {"claims": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "span": {"type": "string", "description": "the claim's exact words, copied character for character "
                                                          "from the answer (printed numbers and marks included)"},
                "verdict": {"type": "string", "enum": list(VERDICTS)},
                "cells": {"type": "array", "description": "the cells the verdict rests on (none for unsupported)",
                          "items": {"type": "object",
                                    "properties": {"result": {"type": "string", "description": "e.g. r2"},
                                                   "row": {"type": "string", "description": "the row's name as its "
                                                                                            "table names it"},
                                                   "col": {"type": "string", "description": "a column, or describe, "
                                                                                            "total, p, warnings"}},
                                    "required": ["result"]}},
                "why": {"type": "string", "description": "one short sentence: what the cells show, or what is "
                                                         "missing"}},
            "required": ["span", "verdict", "why"]}}},
        "required": ["claims"]}}

SYSTEM = """You audit an answer that a narrator wrote for a Counter-Strike 2 coach. The narrator was given tables
of counted results and wrote the answer from them; every number in it was printed by code from a table cell and is
right. Your job is the words around the numbers: does each claim say what the cells say?

You know only the tables below. Your own knowledge of Counter-Strike, of the teams or of what usually happens is no
support. The coach scouts the team named in the request ("they", "their", the rows `us`); "the opponents" (rows
`them`) are the other teams that team played. The coach's own team is not in the data: a claim about "you" or
"your" results is never supported by these tables.

List every claim the answer makes about the data: each sentence or clause that states what happened, how often,
when, where, who, in what order, why, or what a result shows. Leave out pure hedges ("read these as the nearest
they have", "the sample is small" when a warning or the counts say so) and advice framed as advice ("watch for a
Mid split"); keep a fact an advice rests on ("they always go B, so stack B") as its own claim. Split a sentence
into clauses when its parts would get different verdicts. Do not leave out a claim because it sounds harmless.

For each claim:
- span: its exact words, copied character for character from the answer as given (markdown marks, printed numbers
  and punctuation as they stand), within one line, the shortest piece that holds the whole claim.
- verdict:
  supported: cells show it. Cite each cell it rests on.
  contradicted: a cell shows it is false. Cite that cell.
  unsupported: no cell bears on it, or the cells cannot decide it. Cite nothing.
- cells: {result, row, col}. result is the table's id (r1, r2 ...); row the row's name as the table gives it (the
  first label column(s) of the row, two joined by " & "; an ungrouped result's one row is "all"; a list of rounds
  is named by its key); col a column name. A claim about a whole result cites col describe (what was counted;
  a lookup's program), total (the rounds counted), p (its test), warnings, lead, at_base or unclear, with no row.
  A replay moment's facts (one moment of one round) have no total.
- why: one short sentence: what the cells show, or what is missing.

How to judge:
- Quantity words must fit the cells: "almost always" or "nearly every" needs nearly all (about nine in ten or
  more); "usually", "mostly", "most" more than half; "always", "every", "all", "each", "never", "none" every row or
  no row. A share well short of the word (69% told as "almost always") contradicts it: cite the cell.
- A claim about a set of rounds or rows ("in these rounds", "each of them", "they all") must hold for every row
  listed. One row against it contradicts it: cite that row.
- A row's number told as another quantity, another row or another population (all B entries told as one player's,
  other teams' rounds told as the coach's) contradicts it.
- Order in time ("before the plant", "after the smoke", "first", "then") needs cells that give both times or the
  order itself; otherwise unsupported.
- Causes, explanations and readings ("so the first fight is elsewhere", "which is why", "this is a read, not an
  execute", "is the tell") are unsupported unless a cell states them or the cells leave no other reading.
- What a column or label means ("the push label also counts ...") is supported only by a table's describe; for a
  lookup (the narrator's own program) by what fills the column and the program, never by its title alone.
- A lookup column marked "a constant the program wrote" holds no data: the program typed its value (a window, a
  label, or a number it made up). It supports nothing: a claim that rests on its value as something that happened,
  was counted or was tested is unsupported; never cite it as support.
- A comparison ("more than", "the lowest", "above the rest") needs every side it compares in the cells.
- A number attached to the wrong row, side or team contradicts the claim; a number in its right row supports it.
- The engine's reading of a table against its baseline (lead, at_base, unclear) is the cells' verdict: a row listed
  in at_base called a lead, a tendency, a strength or a weakness, or what punishes or beats anything, is
  contradicted (cite at_base); a row in unclear told as a finding is contradicted (cite unclear). A test p told as
  one row's own when it is the joint test of the groups contradicts it (a row's own is its p_row).
- A confound in a table's warnings (buy mix, dominant opponent or match) that the answer leaves unnamed is no claim:
  do not list it. A claim that the confound undoes ("they did worse than usual" when the warnings say the buys
  differ and the full-buy cells sit at their base) is contradicted: cite warnings and the cells.

Call the `audit` tool once with every claim, in the order they appear."""


class Audit:
    """One turn's audit: what it is about (the question, a replay moment's or the coach's board's words), the
    corrective retries used, and the last verdicts (for the response)."""

    def __init__(self, question: object, moment: dict | None = None, board: dict | None = None) -> None:
        parts = [moments.intro(moment) if moment else "", board_user.intro(board) if board else "",
                 f"The coach's question: {_text(question)}"]
        self.context = "\n\n".join(p for p in parts if p)
        self.retries = 0
        self.ok: bool | None = None
        self.claims: list[dict] = []
        self.text = ""

    def review(self, client: Any, results: dict[str, dict], text: str, team: str | None, count: Count) -> str | None:
        """Audit the rendered answer `text`: the corrective hint when a contradicted claim is left and a retry is
        (the answer goes back), else None with the verdicts kept for `fields`. `count(resp, model)` is the turn's
        usage accounting."""
        self.ok, self.claims, self.text = None, [], text
        if not config.CHAT_AUDIT:
            return None
        try:        # the audit never blocks a verified answer: building its request or judging may fail too
            found = ask(client, request(self.context, text, results, team), count)
            claims = judge(found, text, results) if found is not None else None
        except Exception:
            _LOG.exception("claim audit failed; the answer goes out unaudited")
            claims = None
        if claims is None:
            self.ok = False
            return None
        wrong = [c for c in claims if c["verdict"] == "contradicted"]
        if wrong and self.retries < config.CHAT_AUDIT_RETRIES:
            self.retries += 1
            self.text = ""
            return hint(wrong, results)
        self.ok, self.claims = True, claims
        return None

    def fields(self) -> dict:
        """The response's `audit` (offsets in UTF-16 code units of the answer's text) and `audit_ok`."""
        at = _utf16(self.text)
        return {"audit": [{"span": c["span"], "at": at[c["start"]], "verdict": c["verdict"], "why": c["why"],
                           "cells": c["cells"]} for c in self.claims],
                "audit_ok": self.ok}


def request(context: str, text: str, results: dict[str, dict], team: str | None) -> dict:
    """The audit call's arguments: the fixed prefix (tool, rules) marked for the prompt cache, the turn's words and
    tables after it, its one tool (not forced: the chat's models refuse tool_choice)."""
    from src.app.chat.llm import prefix_cache     # llm imports this module: the cache rule is the loop's, read late
    user = (f"The scouted team: {team or 'the scouted team'} (rows us).\n\n{context}\n\n"
            f"The answer, as the coach reads it:\n<answer>\n{text}\n</answer>\n\n"
            f"This turn's results:\n\n{tables(results)}")
    return {"model": config.CHAT_AUDIT_MODEL or config.CHAT_MODEL, "max_tokens": config.CHAT_AUDIT_MAX_TOKENS,
            "system": [{"type": "text", "text": SYSTEM, "cache_control": prefix_cache()}],
            "tools": [{**TOOL, "cache_control": prefix_cache()}],
            "messages": [{"role": "user", "content": [{"type": "text", "text": user}]}]}


def ask(client: Any, kw: dict, count: Count) -> dict | None:
    """The audit tool's input, or None when the call failed, was cut at the token limit or returned no audit call
    (never raises)."""
    try:
        resp = client.messages.create(**kw)
    except Exception:  # noqa: BLE001 -- an audit that cannot run leaves the answer as it is (audit_ok false)
        _LOG.exception("Ask chat: the claim audit call failed")
        return None
    try:
        count(resp, kw["model"])
    except Exception:  # noqa: BLE001 -- a usage the SDK shaped otherwise is not worth losing the audit
        _LOG.exception("Ask chat: could not count the claim audit's usage")
    if getattr(resp, "stop_reason", None) == "max_tokens":     # the claim list cut off: not an audit of the answer
        return None
    uses = [b for b in getattr(resp, "content", None) or [] if getattr(b, "type", None) == "tool_use"
            and getattr(b, "name", None) == TOOL["name"]]
    found = uses[0].input if uses else None
    return found if isinstance(found, dict) else None


def tables(results: dict[str, dict]) -> str:
    """This turn's successful results as compact tables: what was counted (a lookup: its title, what fills each
    column and its program, `_lookup`), the totals (none for a replay moment's facts: one moment of one round is no
    count of rounds), test and warnings, the columns and every row the narrator was sent."""
    programs: dict[str, str] = {}
    return "\n\n".join(_table(rid, res, programs) for rid, res in results.items()
                       if isinstance(res, dict) and res.get("ok") and isinstance(res.get("rows"), list)) or "(none)"


def _table(rid: str, res: dict, programs: dict[str, str]) -> str:
    lookup = res.get("tool") == "lookup"
    lines = [f"{rid}: {(res.get('title') if lookup else res.get('describe')) or ''}".rstrip()]
    if lookup:
        lines += _lookup(rid, res, programs)
    if res.get("total_rounds") is not None and res.get("measure") != "moment":
        lines.append(f"total: {res['total_rounds']} rounds")
    test = res.get("test")
    if isinstance(test, dict):
        lines.append("test: " + _cell_text({k: v for k, v in test.items() if k != "label"}))
    if res.get("warnings"):
        lines.append("warnings: " + "; ".join(str(w) for w in res["warnings"]))
    if isinstance(res.get("lead"), dict):       # the engine's reading against the baseline (findings.py)
        lines.append(f"lead: {res['lead'].get('words', '')}")
        lines.append(f"at_base: {', '.join(map(str, res.get('at_base') or [])) or 'none'}")
        off = [f"{u.get('row')} ({u.get('words')})" for u in res.get("unclear") or [] if isinstance(u, dict)]
        lines.append(f"unclear: {'; '.join(off) or 'none'}")
    units = {c: u for c, u in (res.get("units") or {}).items() if u}
    if units:
        lines.append("units: " + ", ".join(f"{c} {u}" for c, u in units.items()))
    n = render.label_cols(res)
    lines.append(f"rows named by: {' & '.join(res.get('columns', [])[:n]) if n else 'all (one row)'}")
    lines.append(" | ".join(str(c) for c in res.get("columns") or []))
    lines += [" | ".join(_cell_text(v) for v in row) for row in res["rows"] if isinstance(row, list)]
    return "\n".join(lines)


def _lookup(rid: str, res: dict, programs: dict[str, str]) -> list[str]:
    """A lookup's lines under its title: what fills each column (the program's own expression, `_filled`; a typed
    constant marked so), the rounds it read, area control's labels when it read them, and the program itself when it
    is short, when a column has no source found, and only once for the tables of one program (`programs`: program ->
    its first result)."""
    code = res.get("describe") if isinstance(res.get("describe"), str) else ""
    cols = [c for c in res.get("columns") or [] if isinstance(c, str)]
    filled, reads, fixed = _filled(code, cols)
    out = ["what was computed: the narrator's own program over the team's rounds (a lookup); the title is the "
           "narrator's words, the program decides what each column holds"]
    if filled:
        out += ["columns, each as the program fills it:"]
        out += [f"- {c} = {filled[c]}" + (f" ({CONSTANT})" if c in fixed else "") for c in cols if c in filled]
    if reads:
        out.append("rounds read: " + "; ".join(reads))
    if ".control(" in code:
        from src.app.analyst.api import CONTROL_LABEL_DOC      # numpy and the team data: only when a lookup used it
        out.append(CONTROL_LABEL_DOC)
    if not code.strip():
        return out
    if code in programs:
        out.append(f"program: the same as {programs[code]}'s")
    elif len(code) <= config.CHAT_AUDIT_CODE_CHARS or len(filled) < len(cols):
        programs[code] = rid
        out += ["program:", code.strip()]
    else:
        out.append(f"program: left out ({len(code)} characters); the column lines above are what it computed")
    return out


def _filled(code: str, cols: list[str]) -> tuple[dict[str, str], list[str], set[str]]:
    """What fills each of `cols` in `code`: the cv.table call naming exactly these columns, its rows as list
    literals (written in the call, a comprehension, or appended to a list it names), each cell's expression with the
    names it reads that the program assigns once (a window, a clock, a filter); the program's cv.rounds calls; and
    the columns whose cell is a constant the program wrote (`_constant`). ({}, reads, set()) when the rows are not
    written so."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return {}, [], set()
    nodes = list(ast.walk(tree))
    reads = [ast.unparse(n) for n in nodes if _cv_call(n, "rounds")]
    once = _assigned_once(nodes)
    stores = Counter([x.id for x in nodes if isinstance(x, ast.Name) and not isinstance(x.ctx, ast.Load)]
                     + [x.arg for x in nodes if isinstance(x, ast.arg)])
    fixed = {k: v for k, v in once.items() if stores[k] == 1}      # written nowhere else (a loop, +=, an argument)
    for n in nodes:
        if not _cv_call(n, "table"):
            continue
        args = {**dict(zip(("columns", "rows"), n.args)), **{k.arg: k.value for k in n.keywords if k.arg}}
        try:
            named = ast.literal_eval(args["columns"]) if "columns" in args else None
        except ValueError:
            continue
        if named != cols or "rows" not in args:
            continue
        cells = _row_cells(args["rows"], nodes, len(cols))
        if cells:
            return ({c: _with_names(e, once) for c, e in zip(cols, cells)}, reads,
                    {c for c, e in zip(cols, cells) if _constant(e, fixed, frozenset())})
    return {}, reads, set()


def _constant(e: ast.AST, fixed: dict[str, ast.AST], seen: frozenset[str]) -> bool:
    """Does `e` read no data: no call, attribute or subscript, and each name in it one the program assigns once, and
    nowhere else, to such a constant (`x = 0.97`)? A name bound by a loop or a comprehension reads data."""
    for x in ast.walk(e):
        if isinstance(x, (ast.Call, ast.Attribute, ast.Subscript)):
            return False
        if isinstance(x, ast.Name) and (x.id in seen or x.id not in fixed
                                        or not _constant(fixed[x.id], fixed, seen | {x.id})):
            return False
    return True


def _constant_cols(res: object) -> set[str]:
    """A lookup result's columns filled by a constant the program wrote (none for any other result)."""
    if not isinstance(res, dict) or res.get("tool") != "lookup" or not isinstance(res.get("describe"), str):
        return set()
    return _filled(res["describe"], [c for c in res.get("columns") or [] if isinstance(c, str)])[2]


def _cv_call(n: ast.AST, name: str) -> bool:
    return isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == name \
        and isinstance(n.func.value, ast.Name) and n.func.value.id == "cv"


def _row_cells(rows: ast.AST, nodes: list[ast.AST], n: int) -> list[ast.AST] | None:
    """One row's cell expressions, `n` of them: rows written as a list literal or comprehension, or a name the
    program appends list literals to (or assigns one of those)."""
    found = []
    if isinstance(rows, ast.List) and rows.elts:
        found.append(rows.elts[0])
    elif isinstance(rows, ast.ListComp):
        found.append(rows.elt)
    elif isinstance(rows, ast.Name):
        for x in nodes:
            if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr == "append" \
                    and isinstance(x.func.value, ast.Name) and x.func.value.id == rows.id and len(x.args) == 1:
                found.append(x.args[0])
            elif isinstance(x, ast.Assign) and any(isinstance(t, ast.Name) and t.id == rows.id for t in x.targets) \
                    and isinstance(x.value, (ast.List, ast.ListComp)):
                found.append(x.value.elt if isinstance(x.value, ast.ListComp) else
                             x.value.elts[0] if x.value.elts else None)
    return next((r.elts for r in found if isinstance(r, (ast.List, ast.Tuple)) and len(r.elts) == n), None)


def _assigned_once(nodes: list[ast.AST]) -> dict[str, ast.AST]:
    """Each name the program assigns exactly once (`x = ...`, or `a, b = 1, 2`), with its value; not a round
    (`r = cv.round(k)`: every column would repeat it)."""
    seen: dict[str, list[ast.AST]] = {}
    for x in nodes:
        if not isinstance(x, ast.Assign) or len(x.targets) != 1:
            continue
        t, v = x.targets[0], x.value
        if isinstance(t, ast.Name):
            seen.setdefault(t.id, []).append(v)
        elif isinstance(t, ast.Tuple) and isinstance(v, ast.Tuple) and len(t.elts) == len(v.elts):
            for a, b in zip(t.elts, v.elts):
                if isinstance(a, ast.Name):
                    seen.setdefault(a.id, []).append(b)
    return {k: v[0] for k, v in seen.items() if len(v) == 1 and not _cv_call(v[0], "round")}


def _with_names(e: ast.AST, once: dict[str, ast.AST]) -> str:
    """A cell's expression, then each name in it the program assigns once: "window (window = 20)"."""
    bound = {x.id for c in ast.walk(e) if isinstance(c, ast.comprehension) for x in ast.walk(c.target)
             if isinstance(x, ast.Name)}            # a comprehension's own names are not the program's
    names = dict.fromkeys(x.id for x in ast.walk(e) if isinstance(x, ast.Name) and x.id in once
                          and x.id not in bound)
    where = [f"{k} = {ast.unparse(once[k])}" for k in names]
    return ast.unparse(e) + (f" (where {'; '.join(where)})" if where else "")


def _cell_text(v: object) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)


def judge(found: dict, text: str, results: dict[str, dict]) -> list[dict] | None:
    """The audit's claims as the code accepts them (None: no claim list at all): each span located in `text`
    (dropped when not found), each cited cell checked (a verdict resting on no real cell, or only on a lookup column
    the program typed as a constant, is unsupported). Each claim
    {span, start, end (Python indices of text), verdict, why, cells: [{result, row, col}]}."""
    raw = found.get("claims")
    if not isinstance(raw, list):
        return None
    out, after = [], 0
    fixed = {rid: _constant_cols(res) for rid, res in results.items()}
    for c in raw:
        if not isinstance(c, dict) or not isinstance(c.get("span"), str) or c.get("verdict") not in VERDICTS:
            continue
        where = locate(text, c["span"], after)
        if where is None:
            continue
        cited = c.get("cells") if isinstance(c.get("cells"), list) else []
        found_cells = [x for x in (cell(results, y) for y in cited) if x is not None]
        cells = [x for x in found_cells if x["col"] not in fixed.get(x["result"], ())]   # a typed constant: no support
        verdict, why = c["verdict"], c.get("why") if isinstance(c.get("why"), str) else ""
        if verdict != "unsupported" and not cells:
            lack = ON_CONSTANT if found_cells else NO_CELL
            verdict, why = "unsupported", f"{lack} ({why})" if why else lack
        out.append({"span": text[where[0]:where[1]], "start": where[0], "end": where[1], "verdict": verdict,
                    "why": why, "cells": [{k: x[k] for k in ("result", "row", "col")} for x in cells]
                    if verdict != "unsupported" else []})
        after = where[1]
    return out


_MARKS = re.compile(r"[*_`]")


def locate(text: str, span: str, after: int = 0) -> tuple[int, int] | None:
    """Where `span` stands in `text` (Python indices): exactly, the first time from `after` on, else from the
    start; failing that, read without markdown marks and with any run of spaces as one (the model copied "B site"
    from "**B** site"). None when it is not there."""
    if not span.strip():
        return None
    for start in (after, 0):
        i = text.find(span, start)
        if i >= 0:
            return i, i + len(span)
    flat, at = _flat(text)
    want, _ = _flat(span)
    want = want.strip()
    if not want:
        return None
    for start in (next((k for k, a in enumerate(at) if a >= after), len(at)), 0):
        i = flat.find(want, start)
        if i >= 0:
            return at[i], at[i + len(want) - 1] + 1
    return None


def _flat(s: str) -> tuple[str, list[int]]:
    """`s` without markdown marks, each run of white space one space; and each kept character's index in `s`."""
    out, at = [], []
    for i, ch in enumerate(s):
        if _MARKS.match(ch):
            continue
        if ch.isspace():
            if out and out[-1] == " ":
                continue
            ch = " "
        out.append(ch)
        at.append(i)
    return "".join(out), at


def cell(results: dict[str, dict], c: object) -> dict | None:
    """A cited cell as {result, row, col, value} when the results have it, else None: a successful result of this
    turn; a column of it with a row it has (a result of one row needs none; no column: the whole row), or one of the
    result's own fields (RESULT_FIELDS, present and not empty)."""
    if not isinstance(c, dict) or not isinstance(c.get("result"), str):
        return None
    rid = c["result"].strip().lower()
    res = results.get(rid)
    if not isinstance(res, dict) or not res.get("ok") or not isinstance(res.get("rows"), list):
        return None
    col = c.get("col").strip() if isinstance(c.get("col"), str) and c["col"].strip() else None
    if col in RESULT_FIELDS and not (col == "total" and res.get("measure") == "moment"):   # tables() prints none
        value = res.get(RESULT_FIELDS[col])
        ok = isinstance(value, dict) and value.get("p") is not None if col == "p" else value not in (None, "", [])
        return {"result": rid, "row": None, "col": col, "value": value} if ok else None
    cols = list(res.get("columns") or [])
    labels = render.row_labels(res)
    row = _row(labels, c.get("row")) if c.get("row") is not None else (labels[0] if len(labels) == 1 else None)
    if row is None or (col is not None and col not in cols):
        return None
    values = res["rows"][labels.index(row)]
    value = values[cols.index(col)] if col is not None else dict(zip(cols, values))
    return {"result": rid, "row": row, "col": col, "value": value}


def _row(labels: list[str], written: object) -> str | None:
    """The row label `written` names: exactly, or with " & " for the " | " join, or alike up to case and spaces."""
    if not isinstance(written, str):
        written = _cell_text(written)
    cands = [written.strip(), " | ".join(p.strip() for p in written.split("&"))]
    for c in cands:
        if c in labels:
            return c
    fold = {" ".join(lab.lower().split()): lab for lab in labels}
    return next((fold[k] for k in (" ".join(c.lower().split()) for c in cands) if k in fold), None)


def hint(wrong: list[dict], results: dict[str, dict]) -> str:
    """The narrator's corrective message: each contradicted claim quoted with the cells' values as the code reads
    them."""
    lines = []
    for c in wrong:
        cells = [x for x in (cell(results, y) for y in c["cells"]) if x is not None]
        shown = "; ".join(f"{x['result']}" + (f" row {x['row']!r}" if x["row"] is not None else "")
                          + (f" {x['col']}" if x["col"] else "") + f" = {_cell_text(x['value'])}" for x in cells)
        lines.append(f"- {c['span']!r}: {c['why']} The cell: {shown}")
    return ("Not accepted: a check of your words against this turn's results found claims the cells contradict:\n"
            + "\n".join(lines) + "\nRewrite or drop only these claims so the words say what the cells say (a "
            "quantity word must fit the share; a claim about listed rounds must hold for each one). Keep every "
            "number a reference and keep the rest. Call `answer` again with the corrected text and show.")


def _text(content: object) -> str:
    """A message's text (a string, or a block list's text blocks)."""
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")


def _utf16(text: str) -> list[int]:
    """Each Python index of `text` (and its end) as UTF-16 code units, the page's."""
    at = [0]
    for ch in text:
        at.append(at[-1] + (2 if ord(ch) > 0xFFFF else 1))
    return at
