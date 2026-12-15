"""The Ask chat's numbers by reference (designs/chat_design.md section 4b): the model never writes a digit, it writes
cell references, and this module prints each one from its result's row, once, the same way every time. Every digit
the coach reads in an answer comes from here, and each printed number carries its span (result, row, column and the
printed text) so the page links it to its cell.

Syntax inside the answer text: `{r1|<row>|<col>}`, or `{r1|total}` / `{r1|p}` for the result itself.

Rows (`row_labels`):
  - a grouped result: the label of its first `label_cols` columns as in the result's `rounds` keys (their printed
    values joined " | "; the model writes a two-column group with " & ": `{r4|T & A|rate}`; null is `null`, an
    exists flag's rows `<name>` / `not <name>`, a bool column's `true` / `false`). `label_cols` is the result's own
    field; without it, the group_by columns (plus the per-round count of a per_round distribution). Exact match
    first, then a case-, space- and underscore-insensitive one only when it is unique.
  - a row of a true / false group COLUMN (won, pistol, prev_won, ...) prints no cell: "true" and "false" are named by
    no word, so the checker could not tie the number to its row; the `why` tells the model to group by an exists
    flag with a readable name (rows "<name>" / "not <name>") or filter on the column instead. Its rounds (`round`)
    still print.
  - an ungrouped result: `all`.
  - the `rounds` tool's list (measure "list"): the round key.
  - column `round`: any round key the result lists (in `rounds` or `rounds_when`), printed as its label from the
    rounds index.

Columns and how they print:
  - count columns (count, rounds, rounds_when, n, rows): integers. A rate result's rounds and rounds_when are refused
    (a bare denominator or numerator reads as some other count): its numbers are rate, ci and k_of_n.
  - share, rate, and a column whose unit is "%" (a lookup's `*_share`, `*_rate`, `pct` columns: analyst_tools.py
    marks them; a fraction 0..1, any other value is refused): a whole percent, the one rule every percent follows
    (`percent`; the page's chat_cards.js prints the same). Above 0 but printing 0 is "<1%", below 1 but printing 100
    is ">99%" (a 0% or 100% is read as none or all). Two rows may print the same percent: at these sample sizes a
    decimal is noise, and the k of n tells them apart.
  - ci: the row's Wilson interval "29-49%" (ci_low and ci_high, whole percents).
  - k_of_n: a rate's "rounds_when of rounds", a share's "rounds of total_rounds": "46 of 117". Any other result
    whose share is rounds / total_rounds on every row (a per_round distribution without groups) has it too.
  - value columns (mean, median, min, max, sum, q<n>; `median` also names a quantiles result's q50): with the unit
    of the column, from the result's `units` ({column: "s" | "$" | null}); a result without `units` takes the
    measured column's unit from `units` given to render() (schema_units of the facts schema), else none. Seconds:
    "47.5 s" (1 decimal, trailing zeros dropped: "20 s", not "20.0 s"); dollars: "$4,100"; else a plain number (2
    decimals at most, trailing zeros dropped). Decimals grow, up to 2 more, for a column where two rows would print
    alike.
  - a label column (a group's value) is refused: the row already names it, and a numeric group value printed as a
    cell would be any number the model picks a row for. The one exception is a per_round distribution's per-round
    count (`count_label`: "{r7|5|count} smokes"), an integer; src/app/chat/verify.py lets it stand only beside a
    share, k_of_n or ci of the same row, so the number is told as what it is.
  - `{r1|total}`: total_rounds with its noun, "117 rounds" ("1 round"), so it cannot be labelled as another count.
    `{r1|p}`: the result's test, "p = 0.031", or "p < 0.001" when it rounds to 0 (config.CHAT_ROUND_DIGITS).
    A row's own test (column p_row, src/app/chat/findings.py) prints the same way: `{r1|fast|p_row}`.
  - the list's own columns (side, buy, won, plant, opponent) print their cell; key and label are refused (use round).
    A true / false cell prints a word that reads in prose (query_words.yes_no): "won" / "lost" for the won columns
    (query_words.BOOL_WORDS), else "yes" / "no" (the page's chat_cards.js prints yes / no in its tables).
  - `ord`: an event's order in its round (the events column `nth`) as an English ordinal, "first" to "tenth" in
    words, then "11th", "22nd" ... Only where the row's nth is known: a label column `nth` (`{r1|2 & B Site|ord}`
    prints the row's nth), or the query's `where` pins it (`nth == k`, or `in` one value: every row has it, so any
    row of the result prints k). Anywhere else it is refused with a `why` that says how to get one; the label column
    `nth` itself stays refused (its why points to `ord`). The model cannot write an ordinal itself (verify.py refuses
    "second" and "2nd"): this is the one way an order is told.

A reference that cannot be printed (unknown or failed result, unknown row, a column the row does not have or that
is refused above, an empty cell, malformed) stays in the text as its raw `{...}` token and is reported in `bad` with a
`why` the model can act on (the valid rows or columns, truncated). Offsets (`spans`, `bad[].at`) are Python string
indices in the rendered text (src/app/chat/llm.py converts them for the page). Every reference gives exactly one span
or one bad entry, in text order (src/app/chat/verify.py relies on it to map offsets).

Imports nothing from the engine: the results are plain dicts."""
from __future__ import annotations

import math
import re
from typing import Iterator

from src import config
from src.app.chat import findings, query, query_words

REF_RE = re.compile(r"\{\s*([rR]\d+)\s*(?:\|([^{}\n]*))?\}")
COUNT_COLS = frozenset({"count", "rounds", "rounds_when", "n", "rows"})
FRACTION_COLS = frozenset({"share", "rate"})
PERCENT = "%"           # a result's unit for a column of fractions printed as percents (a lookup's shares)
VALUE_FNS = frozenset({"mean", "median", "min", "max", "sum"})
RATE_HIDDEN = frozenset({"rounds", "rounds_when"})
RESULT_COLS = ("total", "p")
ORD_COL, NTH = "ord", "nth"
_ORD_WORDS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
LIST_HIDDEN = frozenset({"key", "label"})
_QCOL_RE = re.compile(r"q\d+(?:\.\d+)?")


def refs(raw: str) -> Iterator[re.Match]:
    """Every reference of `raw`, in order (the one pattern render and verify share)."""
    return REF_RE.finditer(raw)


def schema_units(schema: dict) -> dict[str, str]:
    """{"<table>.<col>": unit} of every column with a unit in the facts schema (query.schema): the fallback for a
    result without its own `units`."""
    return {f"{t}.{c}": m["unit"] for t, s in (schema.get("tables") or {}).items()
            for c, m in (s.get("columns") or {}).items() if m.get("unit")}


def label_cols(res: dict) -> int:
    """How many leading columns of `res` form its row label (the result's `label_cols`, else worked out)."""
    if isinstance(res.get("label_cols"), int):
        return res["label_cols"]
    if res.get("measure") == "list":
        return 1
    q = res.get("query") or {}
    m = q.get("measure") or {}
    extra = 1 if m.get("fn") == "per_round" and m.get("stat") == "distribution" else 0
    return len(q.get("group_by") or []) + extra


def count_label(res: dict) -> str | None:
    """The per-round count column of a per_round distribution (the last of its label columns), else None."""
    m = (res.get("query") or {}).get("measure") or {}
    n, cols = label_cols(res), res.get("columns") or []
    if res.get("measure") == "list" or m.get("fn") != "per_round" or m.get("stat") != "distribution" \
            or not 0 < n <= len(cols):
        return None
    return cols[n - 1]


def row_labels(res: dict) -> list[str]:
    """The row labels of a successful result, in row order (as the model writes a row, with " | " joins)."""
    n = label_cols(res)
    rows = res.get("rows") or []
    if res.get("measure") == "list":
        return [str(r[0]) for r in rows]
    return [query._label(tuple(r[:n])) for r in rows]


def render(raw: str, results: dict[str, dict], index: dict, units: dict[str, str] | None = None) -> dict:
    """The answer `raw` with every reference printed from `results` (this turn's, failed ones included, so the
    reason can name the failure) and `index` (the rounds index, for round labels); `units` the schema's
    (schema_units), used only for a result without its own `units`.
    Returns {text, spans: [{start, end, result, row, col, text}], bad: [{token, at, why}]}."""
    out, spans, bad, pos, at = [], [], [], 0, 0
    tables: dict[str, _Table] = {}
    for m in refs(raw):
        lit = raw[pos:m.start()]
        out.append(lit)
        at += len(lit)
        try:
            text, span = _one(m, results, index, tables, units or {})
        except _Bad as e:
            text, span = m.group(0), None
            bad.append({"token": text, "at": at, "why": str(e)})
        if span is not None:
            spans.append({"start": at, "end": at + len(text), **span, "text": text})
        out.append(text)
        at += len(text)
        pos = m.end()
    out.append(raw[pos:])
    return {"text": "".join(out), "spans": spans, "bad": bad}


class _Bad(ValueError):
    """A reference that cannot be printed; the message is the model's fix."""


def _one(m: re.Match, results: dict, index: dict, tables: dict, units: dict) -> tuple[str, dict]:
    rid = m.group(1).lower()
    parts = [p.strip() for p in m.group(2).split("|")] if m.group(2) is not None else []
    res = results.get(rid)
    if res is None:
        known = ", ".join(results) or "none yet"
        raise _Bad(f"no result {rid} in this turn (results: {known}); run the query first")
    if not res.get("ok"):
        raise _Bad(f"{rid} failed ({_short(res.get('error', ''), 160)}); fix the query or do not reference it")
    if len(parts) == 1:
        return _result_level(rid, res, parts[0]), {"result": rid, "row": None, "col": parts[0]}
    if not parts or not parts[-1]:
        raise _Bad("write a reference as {r1|<row>|<col>}, {r1|total} or {r1|p}")
    tab = tables.get(rid) or tables.setdefault(rid, _Table(res, units))
    col = parts[-1]
    if col in RESULT_COLS:
        raise _Bad(f"'{col}' belongs to the whole result: write {{{rid}|{col}}} with no row")
    row = " | ".join(parts[:-1])
    if col == "round":
        key = tab.round_key(rid, row)
        return _round_label(key, index, tab), {"result": rid, "row": key, "col": "round"}
    label = tab.row(rid, row)
    return tab.cell(rid, label, col), {"result": rid, "row": label, "col": col}


def _result_level(rid: str, res: dict, col: str) -> str:
    if col == "total":
        n = _count(res.get("total_rounds"))
        return f"{n} {'round' if n == '1' else 'rounds'}"
    if col == "p":
        test = res.get("test") or {}
        if test.get("p") is None:
            raise _Bad(f"{rid} has no test p (run the query again with \"test\": true; the result's warnings say "
                       f"when a test cannot run)")
        return _p(float(test["p"]))
    raise _Bad(f"{{{rid}|{col}}}: a reference without a row is {{{rid}|total}} or {{{rid}|p}}; a cell needs "
               f"{{{rid}|<row>|<col>}}")


class _Table:
    """One result as rows by label, with each column's print decimals worked out once."""

    def __init__(self, res: dict, units: dict[str, str] | None = None) -> None:
        self.res = res
        self.measure = res.get("measure")
        self.cols = list(res.get("columns") or [])
        self.rows = [list(r) for r in res.get("rows") or []]
        self.groups = label_cols(res) if self.measure != "list" else 0
        self.labels = row_labels(res)
        self.count_label = count_label(res)
        self.units = self._units(res, units or {})
        self.digits = {c: self._digits(c) for c in self.cols}

    def _units(self, res: dict, schema: dict[str, str]) -> dict[str, str | None]:
        """Each column's unit: the result's own `units`, else the schema's for the measured column (value columns)
        or, in a list, for the rounds column itself."""
        if isinstance(res.get("units"), dict):
            return {c: res["units"].get(c) for c in self.cols}
        q = res.get("query") or {}
        if self.measure == "list":
            return {c: schema.get(f"rounds.{c}") for c in self.cols}
        mcol = (q.get("measure") or {}).get("col")
        unit = _schema_unit(schema, q.get("table"), mcol)
        return {c: unit if _is_value_col(c) else None for c in self.cols}

    def _unit_of(self, col: str) -> str | None:
        return self.units.get(col)

    def _digits(self, col: str) -> int:
        """The decimals of a column: a percent and a count none; a value its base, more while two different values
        of the result print alike."""
        if self.fraction(col) or col in ("ci_low", "ci_high") or col in COUNT_COLS:
            return 0
        j = self.cols.index(col)
        nums = {float(r[j]) for r in self.rows if _is_num(r[j])}
        unit = self._unit_of(col)
        d = base = 1 if unit == "s" else (0 if unit == "$" else 2)
        while d < base + config.CHAT_EXTRA_DIGITS and len({_half_up(v, d) for v in nums}) < len(nums):
            d += 1
        return d

    def fraction(self, col: str) -> bool:
        """A column printed as a percent: share, rate, or one whose unit is "%"."""
        return col in FRACTION_COLS or self._unit_of(col) == PERCENT

    def row(self, rid: str, written: str) -> str:
        """The row label `written` names (the model's " & " joins two group values)."""
        if not self.rows:
            raise _Bad(f"{rid} has no rows (no rounds matched); say so without a number, or use {{{rid}|total}}")
        cands = [written, " | ".join(p.strip() for p in written.split("&"))] if "&" in written else [written]
        for c in cands:
            if c in self.labels:
                return c
        for c in cands:
            hits = [lab for lab in self.labels if _fold(lab) == _fold(c)]
            if len(hits) == 1:
                return hits[0]
        cap = config.CHAT_WHY_LIST_MAX
        shown = ", ".join(repr(_written(lab)) for lab in self.labels[:cap])
        more = f" (and {len(self.labels) - cap} more)" if len(self.labels) > cap else ""
        what = "round keys" if self.measure == "list" else "rows"
        hint = " (an ungrouped result has the one row 'all')" if self.groups == 0 and self.measure != "list" else ""
        raise _Bad(f"{rid} has no row {written!r}; its {what}: {shown}{more}{hint}")

    def valid_cols(self) -> list[str]:
        if self.measure == "list":
            return [c for c in self.cols if c not in LIST_HIDDEN] + ["round"]
        hidden = {"ci_low", "ci_high", *self.cols[:self.groups], *(RATE_HIDDEN if self.measure == "rate" else ())}
        out = [c for c in self.cols if c not in hidden or c == self.count_label]
        if "ci_low" in self.cols and "ci_high" in self.cols:
            out.append("ci")
        if self.measure == "rate" or self._share_of_total():
            out.append("k_of_n")
        if "median" not in out and "q50" in self.cols:
            out.append("median")
        if self._has_ord():
            out.append(ORD_COL)
        return out + ["round"]

    def _has_ord(self) -> bool:
        return NTH in self.cols[:self.groups] or pinned_nth(self.res) is not None

    def ordinal(self, rid: str, label: str, r: list) -> str:
        """`ord`: the row's nth (a label column) or the pinned one, as an ordinal."""
        if NTH in self.cols[:self.groups]:
            return _ordinal(self._get(rid, label, r, NTH))
        k = pinned_nth(self.res)
        if k is None:
            raise _Bad(f"{rid} has no event order: {{{rid}|<row>|ord}} prints an event's nth, so the query must group "
                       f"by \"nth\" (rows like \"2 & B Site\" for group_by [\"nth\", \"region\"]) or keep one nth "
                       f"with a where {{\"col\": \"nth\", \"op\": \"==\", \"value\": <k>}}; run it again so")
        return _ordinal(k)

    def _share_of_total(self) -> bool:
        """The share column is rounds / total_rounds on every row (a share result; a per_round distribution without
        groups), so its k of n is "rounds of total_rounds". A grouped distribution's share is of its group's
        rounds, which no column holds: no k of n."""
        n = self.res.get("total_rounds")
        if self.measure == "share":
            return True
        if not ("rounds" in self.cols and "share" in self.cols and _is_num(n) and n > 0):
            return False
        jr, js = self.cols.index("rounds"), self.cols.index("share")
        tol = 0.5 * 10 ** -config.CHAT_ROUND_DIGITS + 1e-9      # the engine rounds a share once
        return all(_is_num(r[jr]) and _is_num(r[js]) and abs(r[jr] / n - r[js]) <= tol for r in self.rows)

    def cell(self, rid: str, label: str, col: str) -> str:
        r = self.rows[self.labels.index(label)]
        valid = self.valid_cols()
        name = "q50" if col == "median" and "median" not in self.cols and "q50" in self.cols else col
        if self.measure != "list" and col in self.cols[:self.groups] and col != self.count_label:
            how = f"write {{{rid}|{_written(label)}|{ORD_COL}}} for its order (\"second\")" if col == NTH else \
                "say it in words"
            raise _Bad(f"{rid}'s {col!r} is part of the row's label (row {_written(label)!r} already names it): {how}, "
                       f"or reference a count, share, rate or value of that row")
        flags = [c for c, v in zip(self.cols[:self.groups], r) if isinstance(v, bool)]
        if self.measure != "list" and flags:
            raise _Bad(_bool_row_why(rid, flags[0]))
        if col == ORD_COL and self.measure != "list":
            return self.ordinal(rid, label, r)
        if self.measure == "rate" and col in RATE_HIDDEN:
            raise _Bad(f"{rid} is a rate: write its numbers as {{{rid}|{_written(label)}|k_of_n}} (\"k of n\"), "
                       f"{{{rid}|{_written(label)}|rate}} or {{{rid}|{_written(label)}|ci}}, not its bare {col}")
        if col not in valid or (name not in self.cols and name not in ("ci", "k_of_n")):
            raise _Bad(f"{rid} has no column {col!r} (measure {self.measure}); its columns: {', '.join(valid)}")
        if name == "ci":
            lo, hi = self._get(rid, label, r, "ci_low"), self._get(rid, label, r, "ci_high")
            return f"{_pct_num(lo, self.digits['ci_low'])}-{_pct_num(hi, self.digits['ci_high'])}%"
        if name == "k_of_n":
            if self.measure == "rate":
                k, n = self._get(rid, label, r, "rounds_when"), self._get(rid, label, r, "rounds")
            else:
                k, n = self._get(rid, label, r, "rounds"), self.res.get("total_rounds")
            return f"{_count(k)} of {_count(n)}"
        v = self._get(rid, label, r, name)
        if name == self.count_label:
            return _count(v)
        if name == findings.P_COL and _is_num(v):
            return _p(float(v))
        if self.fraction(name):
            if not _is_num(v) or not 0 <= float(v) <= 1:
                raise _Bad(f"{rid}'s {name!r} prints a percent from a fraction 0..1, and this cell is {v!r}: compute "
                           f"it as a fraction (count / total) and run the lookup again")
            return percent(v)
        if name in COUNT_COLS:
            return _count(v)
        if isinstance(v, bool):
            return query_words.yes_no(name, v)
        return _value(v, self._unit_of(name), self.digits[name])

    def _get(self, rid: str, label: str, r: list, col: str) -> object:
        v = r[self.cols.index(col)]
        if v is None:
            raise _Bad(f"{rid} row {_written(label)!r} has no {col} (null: no rounds or no values there); say so "
                       f"in words, without a number")
        return v

    def round_key(self, rid: str, written: str) -> str:
        keys = self._listed()
        if written in keys:
            return written
        hits = [k for k in keys if _fold(k) == _fold(written)]
        if len(hits) == 1:
            return hits[0]
        cap = config.CHAT_WHY_LIST_MAX
        shown = ", ".join(keys[:cap]) + (f" (and {len(keys) - cap} more)" if len(keys) > cap else "")
        raise _Bad(f"{rid} lists no round {written!r}; the rounds it lists: {shown or 'none'}")

    def _listed(self) -> list[str]:
        seen: dict[str, None] = {}
        for name in ("rounds", "rounds_when"):
            for ks in (self.res.get(name) or {}).values():
                for k in ks if isinstance(ks, list) else []:
                    seen.setdefault(str(k), None)
        return list(seen)


def pinned_nth(res: dict) -> int | None:
    """The one nth the query's `where` keeps (nth == k, or nth in [k]); None when it keeps none or several."""
    pins = set()
    for c in (res.get("query") or {}).get("where") or []:
        if not isinstance(c, dict) or c.get("col") != NTH:
            continue
        v = c.get("value")
        vals = [v] if c.get("op") == "==" else (v if c.get("op") == "in" and isinstance(v, list) else None)
        if vals is not None and len(vals) == 1 and _is_num(vals[0]) and float(vals[0]).is_integer():
            pins.add(int(vals[0]))
    return pins.pop() if len(pins) == 1 else None


def row_nth(res: dict, row: object) -> str | None:
    """The event order (nth) of a row of `res` as its label prints it: its nth label column, else the pinned one,
    else None (src/app/chat/verify.py ties an `ord` reference to the numbers after it by this)."""
    if res.get("measure") == "list" or row is None:
        return None
    cols = (res.get("columns") or [])[:label_cols(res)]
    if NTH in cols:
        parts = str(row).split(" | ")
        return parts[cols.index(NTH)] if cols.index(NTH) < len(parts) else None
    k = pinned_nth(res)
    return None if k is None else str(k)


def _bool_row_why(rid: str, col: str) -> str:
    return (f"{rid} groups by the true / false column {col!r}: a row \"true\" or \"false\" is named by no word, so "
            f"its numbers cannot be tied to their row; run the query again grouped by an exists flag with a readable "
            f"name instead of {col!r}, e.g. {{\"exists\": {{\"table\": \"rounds\", \"where\": [{{\"col\": \"{col}\", "
            f"\"op\": \"==\", \"value\": true}}]}}, \"name\": \"<a few words for it>\"}} (rows \"<name>\" and "
            f"\"not <name>\"), or keep one side with a where on {col!r}")


def _round_label(key: str, index: dict, tab: _Table) -> str:
    entry = index.get(key) or {}
    if entry.get("label"):
        return str(entry["label"])
    if tab.measure == "list" and key in tab.labels and "label" in tab.cols:
        return str(tab.rows[tab.labels.index(key)][tab.cols.index("label")])
    return key


def _schema_unit(schema: dict[str, str], table: str | None, col: str | None) -> str | None:
    if not col or not table:
        return None
    if col.startswith(query.ROUND_PREFIX):
        table, col = "rounds", col[len(query.ROUND_PREFIX):]
    return schema.get(f"{table}.{col}")


def _is_value_col(col: str) -> bool:
    return col in VALUE_FNS or bool(_QCOL_RE.fullmatch(col))


def _is_num(v: object) -> bool:
    """A finite number; a whole number too large for a float (10 ** 400) is none (it cannot be printed as one)."""
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return False
    try:
        return math.isfinite(float(v))
    except OverflowError:
        return False


def _half_up(x: float, d: int) -> float:
    """x rounded half up at d decimals (Python's round is half to even); the epsilon absorbs 0.285 * 100."""
    f = 10 ** d
    return math.floor(abs(x) * f + 0.5 + 1e-9) / f * (1 if x >= 0 else -1)


def _fixed(x: float, d: int) -> str:
    return f"{_half_up(x, d):.{d}f}"


def _pct_num(x: float, d: int) -> str:
    return _fixed(float(x) * 100, d)


def percent(x: float) -> str:
    """A fraction as every percent prints (module doc): a whole percent, "<1%" above 0, ">99%" below 1."""
    return _pct(x, 0)


def _pct(x: float, d: int) -> str:
    x = float(x)
    s = _pct_num(x, d)
    if x > 0 and float(s) == 0:
        return f"<{_fixed(10 ** -d, d)}%"
    if x < 1 and float(s) == 100:
        return f">{_fixed(100 - 10 ** -d, d)}%"
    return s + "%"


def _count(v: object) -> str:
    if not _is_num(v):
        raise _Bad("that count is empty")
    return f"{int(round(float(v))):,}"


def _value(v: object, unit: str | None, d: int) -> str:
    if isinstance(v, str):
        return v
    if not _is_num(v):
        raise _Bad("that cell is not a number")
    x = float(v)
    if unit == "$":
        return ("-" if x < 0 else "") + f"${abs(_half_up(x, d)):,.{d}f}"
    if unit == "s":
        return f"{_trim(_fixed(x, d))} s"
    if isinstance(v, int):
        return str(v)
    return _trim(_fixed(x, d))


def _trim(s: str) -> str:
    """A printed number without trailing zeros after its point ("20.0" is "20", "41.50" is "41.5")."""
    return s.rstrip("0").rstrip(".") if "." in s else s


def _ordinal(v: object) -> str:
    """An event's nth as an ordinal: a word up to "tenth", then digits with their suffix ("11th", "21st")."""
    if not _is_num(v) or not float(v).is_integer() or v < 1:
        raise _Bad("that order is not a whole number from 1")
    n = int(v)
    if n <= len(_ORD_WORDS):
        return _ORD_WORDS[n - 1]
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _p(p: float) -> str:
    d = config.CHAT_ROUND_DIGITS
    if _half_up(p, d) == 0:
        return f"p < {_fixed(10 ** -d, d)}"
    s = _fixed(p, d)
    return "p = " + (s.rstrip("0").rstrip(".") if "." in s else s)


def _fold(s: str) -> str:
    # an underscore as a space: a flag named "vs_MOUZ" prints its rows "vs MOUZ" / "not vs MOUZ"
    return " ".join(s.lower().replace("_", " ").split())


def _written(label: str) -> str:
    """A row label as the model writes it in a reference (two group values joined by " & ")."""
    return label.replace(" | ", " & ")


def _short(s: str, n: int) -> str:
    return s if len(s) <= n else s[:n - 3] + "..."
