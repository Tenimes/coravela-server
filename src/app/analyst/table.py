"""`Table`: the one thing the lookup API returns and the sandbox's code hands back (designs/analyst_design.md
section 2), and its result: `to_result` turns a Table into a result of exactly the query engine's shape
(src/app/chat/query.py run(), designs/chat_design.md sections 3 and 4b), so src/app/chat/render.py prints references
to its cells and src/app/chat/verify.py checks the text as for any query.

A Table is columns, rows (lists of cells) and, per row, the round keys it stands for (`keys`: a key, a list of keys,
or None), plus a title and units ({column: "s" | "$" | None}). A cell is a number, text, true / false or None; numpy
numbers become plain ones, NaN and infinities None. Columns print as render.py prints any result's: `share` and
`rate` (fractions 0..1) as percents, `count` / `rounds` / `n` as whole numbers, a column with unit "s" as seconds, "$"
as money, anything else as a plain number.

The result (`to_result`):
    {"id", "ok": true, "query": null, "measure": "lookup", "title", "describe", "total_rounds", "columns", "units",
     "label_cols", "rows", "rows_total", "test": null, "rounds": {<row label>: [<round key>, ...]}, "warnings", "notes"}
  - `label_cols`: how many leading columns name a row (the cells the model cannot reference, only name): 1 when the
    first column alone tells every row apart (the usual case: the round key, the player, the event), else the
    fewest leading columns that do; 0 for a single row whose first column is not text (its row is "all"). A true /
    false column never names a row (render refuses such rows). Rows that no leading columns tell apart are refused:
    the code must put a column that does first.
  - `rounds`: each row label's round keys (its `keys`), so the page's round chips and `{rN|<key>|round}` work;
    `total_rounds` the distinct keys of the whole table.
  - every number rounded once, here, with config.CHAT_ROUND_DIGITS (query._round, the engine's one rounding).
  - an error Table (`Table.failed(msg)`, or a refused one) gives `{"id", "ok": false, "error"}`, as a failed query.

Light on purpose: the sandbox's child imports it before running the code (query is imported only by to_result,
which runs in the server)."""
from __future__ import annotations

import math
import re
from collections.abc import Iterable, Iterator
from typing import Any

COL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,39}$")
# Column names a lookup may not take: render.py's own column words, and the names the query engine and the claim
# audit give what the ENGINE computed (a row's own p, the baseline, the full-buy cells, the Wilson bounds, a result's
# own fields), so no table the code wrote reads as if the engine had tested it. Written out here, not imported: this
# module is the sandbox child's and stays light (findings / query / audit import scipy and pandas);
# test_analyst_sandbox checks these equal findings.P_COL, FULL_COLS, query.BASE_COL and audit.RESULT_FIELDS.
RENDER_WORDS = ("round", "total", "p", "ci", "k_of_n", "ord")
ENGINE_COLS = ("p_row", "base", "rounds_full", "rate_full", "base_full", "ci_low", "ci_high")
RESULT_FIELDS = ("describe", "total", "p", "warnings", "lead", "at_base", "unclear")
RESERVED = frozenset(RENDER_WORDS + ENGINE_COLS + RESULT_FIELDS)
UNITS = (None, "s", "$")
DEFAULT_TITLE = "Computed from their rounds"     # a result's title when the table has none


class TableError(ValueError):
    """A table the code built wrong; the message tells the code's author what to change."""


def cell(v: Any, where: str = "") -> Any:
    """One cell as a plain JSON value: numpy numbers made plain, NaN and infinities None; TableError otherwise, and
    for a number beyond config.CHAT_LOOKUP_INT_MAX (whole) or CHAT_LOOKUP_FLOAT_MAX (no float prints it, render.py
    cannot) and for text that is no UTF-8 (a lone surrogate: nothing downstream could send it)."""
    from src import config
    if type(v).__module__ == "numpy":           # a numpy scalar: its Python value (np.bool_ to bool)
        item = getattr(v, "item", None)
        v = item() if callable(item) else v
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, str):
        return text(v, where)
    if isinstance(v, int):
        if abs(v) > config.CHAT_LOOKUP_INT_MAX:
            raise TableError(f"{where}a whole number beyond {config.CHAT_LOOKUP_INT_MAX:.0e}: no count is that large")
        return v
    if isinstance(v, float):
        if not math.isfinite(v):
            return None
        if abs(v) > config.CHAT_LOOKUP_FLOAT_MAX:
            raise TableError(f"{where}a number beyond {config.CHAT_LOOKUP_FLOAT_MAX:.0e}: no value is that large")
        return v
    raise TableError(f"{where}a cell is a number, text, true / false or None, not {type(v).__name__}")


def text(v: str, where: str = "") -> str:
    """`v` when it is UTF-8 text (not a lone surrogate, "\\ud800"); TableError otherwise."""
    try:
        v.encode("utf-8")
    except UnicodeEncodeError:
        raise TableError(f"{where}the text holds a character that is no UTF-8 (a lone surrogate)") from None
    return v


def _keys(keys: Any, n: int) -> list[list[str]]:
    if keys is None:
        return [[] for _ in range(n)]
    if isinstance(keys, (str, bytes)) or not isinstance(keys, (list, tuple)):
        raise TableError("keys is a list with one entry per row (a round key, a list of round keys, or None)")
    if len(keys) != n:
        raise TableError(f"keys has {len(keys)} entries for {n} rows: give one per row")
    out = []
    for i, k in enumerate(keys):
        ks = [] if k is None else [k] if isinstance(k, str) else k
        if not isinstance(ks, (list, tuple)) or not all(isinstance(x, str) for x in ks):
            raise TableError(f"keys[{i}] is a round key, a list of round keys or None")
        out.append(list(dict.fromkeys(ks)))
    return out


class Table:
    """Columns, rows and each row's round keys (module doc). Read-only for the code: `columns`, `rows`, `keys`,
    `units` are copies; `col(name)` one column's values; `dicts()` (or iterating) the rows as {column: value};
    `len(t)` the rows."""

    def __init__(self, columns: Iterable[str], rows: Iterable[Iterable[Any]], keys: Any = None,
                 title: str | None = None, units: dict | None = None, cap: int | None = None) -> None:
        cols = list(columns) if not isinstance(columns, (str, bytes)) else None
        if not cols or not all(isinstance(c, str) for c in cols):
            raise TableError("columns is a non-empty list of column names")
        for c in cols:
            if not COL_RE.match(c) or c in RESERVED:
                raise TableError(f"column name {c!r}: letters, digits and _ (a letter first, at most 40), not one of "
                                 f"{', '.join(sorted(RESERVED))}")
        if len(set(cols)) != len(cols):
            raise TableError("two columns have the same name")
        out, total = [], 0
        for i, r in enumerate(rows):
            r = list(r) if isinstance(r, (list, tuple)) else None
            if r is None or len(r) != len(cols):
                raise TableError(f"row {i} must be a list of {len(cols)} cells (one per column)")
            total += 1
            if cap is None or i < cap:          # past the cap a row is only counted (nothing converted or checked)
                out.append([cell(v, f"row {i}, column {c!r}: ") for v, c in zip(r, cols)])
        units = dict(units or {})
        for c, u in units.items():
            if c not in cols or u not in UNITS:
                raise TableError(f"units maps a column to \"s\", \"$\" or None: {c!r} -> {u!r}")
        if title is not None and not isinstance(title, str):
            raise TableError("title is text")
        self._cols, self._rows, self._keys = cols, out, _keys(keys, total)[:len(out)]
        self._units = {c: units.get(c) for c in cols}
        self._title, self._error = None if title is None else text(title, "title: "), None
        self._total, self._by_api = total, False

    @classmethod
    def failed(cls, msg: str) -> Table:
        """A table that is an error: its result is ok false with `msg` (an API call the code cannot make)."""
        t = cls(["error"], [])
        t._error = str(msg)
        return t

    # ── what the code reads ──────────────────────────────────────────────────────────────────────────────────────
    @property
    def columns(self) -> list[str]:
        return list(self._cols)

    @property
    def rows(self) -> list[list]:
        return [list(r) for r in self._rows]

    @property
    def keys(self) -> list[list[str]]:
        return [list(k) for k in self._keys]

    @property
    def units(self) -> dict:
        return dict(self._units)

    @property
    def title(self) -> str | None:
        return self._title

    @property
    def error(self) -> str | None:
        return self._error

    @property
    def rows_total(self) -> int:
        """The rows the table was given; more than len(t) when a cap kept only the first (cv.table)."""
        return self._total

    def col(self, name: str) -> list:
        if self._error:
            raise TableError(f"this table is an error ({self._error})")
        if name not in self._cols:
            raise TableError(f"no column {name!r}; columns: {', '.join(self._cols)}")
        j = self._cols.index(name)
        return [r[j] for r in self._rows]

    def dicts(self) -> list[dict]:
        if self._error:
            raise TableError(f"this table is an error ({self._error})")
        return [dict(zip(self._cols, r), key=(k[0] if len(k) == 1 else list(k) or None))
                if "key" not in self._cols else dict(zip(self._cols, r)) for r, k in zip(self._rows, self._keys)]

    def __iter__(self) -> Iterator[dict]:
        return iter(self.dicts())

    def __len__(self) -> int:
        return len(self._rows)

    def __repr__(self) -> str:
        return f"Table({len(self._rows)} rows: {', '.join(self._cols)})" if not self._error else \
            f"Table(error: {self._error})"

    # ── the result ───────────────────────────────────────────────────────────────────────────────────────────────
    def payload(self) -> dict:
        """The table as plain data (what the sandbox's child sends back); `from_payload` reads it again."""
        if self._error:
            return {"error": self._error}
        return {"columns": self._cols, "rows": self._rows, "keys": self._keys, "title": self._title,
                "units": self._units, "rows_total": self._total}

    @classmethod
    def from_payload(cls, d: Any) -> Table:
        if not isinstance(d, dict):
            raise TableError("a table's data is an object")
        if "error" in d:
            return cls.failed(str(d["error"]))
        return cls(d.get("columns") or [], d.get("rows") or [], d.get("keys"), d.get("title"), d.get("units"))

    def to_result(self, rid: str | None, describe: str, warnings: list[str] | None = None,
                  notes: list[str] | None = None, rows_total: int | None = None) -> dict:
        """The result of this table (module doc); `rows_total` when the rows were cut to a cap (the rest counted)."""
        from src.app.chat import (
            query,  # the engine's rounding and row labels: the server's side only
        )
        if self._error:
            return {"id": rid, "ok": False, "error": self._error}
        rows = [[query._round(v) for v in r] for r in self._rows]
        k = label_cols(rows)
        if isinstance(k, str):
            return {"id": rid, "ok": False, "error": k}
        labels = [query._label(tuple(r[:k])) for r in rows] if k else ["all"] * len(rows)
        every = sorted({x for ks in self._keys for x in ks})
        return {"id": rid, "ok": True, "query": None, "measure": "lookup",
                "title": self._title or DEFAULT_TITLE, "describe": describe,
                "total_rounds": len(every), "columns": list(self._cols), "units": dict(self._units),
                "label_cols": k, "rows": rows, "rows_total": len(rows) if rows_total is None else rows_total,
                "test": None, "rounds": {lab: list(ks) for lab, ks in zip(labels, self._keys)},
                "warnings": list(warnings or []), "notes": list(notes or [])}


def label_cols(rows: list[list]) -> int | str:
    """The fewest leading columns whose values tell every row apart (none true / false), 0 for one row whose first
    cell is not text; the reason as text when no leading columns do."""
    if len(rows) == 1 and not isinstance(rows[0][0], str):
        return 0
    if not rows:
        return 1
    clash = (0, 0)
    for k in range(1, len(rows[0]) + 1):
        if any(isinstance(r[k - 1], bool) for r in rows):
            if k == 1:
                return ("the first column is true / false, which cannot name a row: put a column that tells the rows "
                        "apart first (the round key, the player, the event)")
            break
        seen: dict[tuple, int] = {}
        clash = next(((seen[tuple(r[:k])], i) for i, r in enumerate(rows)
                      if seen.setdefault(tuple(r[:k]), i) != i), None)
        if clash is None:
            return k
    a, b = clash
    return (f"rows {a} and {b} begin alike ({rows[b][0]!r} ...): a row is named by its first column(s), so put a "
            f"column that tells the rows apart first (the round key, the player, the event), with no true / false "
            f"column before it")
