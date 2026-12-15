"""The Ask chat's query engine (designs/chat_design.md section 3): the LLM sends a typed query over the team's facts
(results/general/facts.json), this module checks it against the schema and counts. Every number the chat shows is
made here, rounded once to config.CHAT_ROUND_DIGITS; the LLM only phrases it.

    facts = Facts(load(path))
    run(facts, {"table": "rounds", "where": [{"col": "buy", "op": "==", "value": "eco"}],
                "measure": {"fn": "rate", "when": [{"col": "won", "op": "==", "value": True}]}}, "r1")

The unit of every share and rate is the ROUND (distinct keys), also on the players and events tables, where one
round has many rows: "the share of rounds with a P250 buyer that end in a B plant", never a share of player rows.
`exists` / `not_exists` act at round level too. A null (a NaN cell too) matches nothing but `is_null` (`!=` and
`not_in` leave nulls out as well, and the result warns how many rounds that left out), and grouping keeps nulls as
their own group. A group's label (its `rounds` key) is its printed values as the page's String() writes them. A bad
query never raises: it comes back as
{"id", "ok": False, "error"} with the valid tables, columns, ops or values, so the LLM can correct itself.

Reads the facts dict only; imports nothing from the engine."""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from src import config
from src.app.chat import findings, query_hints, query_rows, query_words, stats, words
from src.report.match_names import round_labels

TABLES = ("rounds", "players", "events")
OPS = ("==", "!=", "<", "<=", ">", ">=", "in", "not_in", "is_null", "not_null", "contains")
NUMERIC = ("int", "float", "time")
OPS_BY_TYPE = {"list[str]": ("contains", "is_null", "not_null"),
               "str": ("==", "!=", "in", "not_in", "is_null", "not_null"),
               "bool": ("==", "!=", "in", "not_in", "is_null", "not_null")}
COUNT_FNS = ("count", "rounds", "share", "rate")
VALUE_FNS = ("mean", "median", "min", "max", "sum", "quantiles")
ROUND_FNS = ("per_round",)
MEASURE_FNS = COUNT_FNS + VALUE_FNS + ROUND_FNS
PER_ROUND_STATS = ("mean", "median", "quantiles", "max", "distribution")
SUB_FIELDS = ("table", "where", "min", "max", "same")
PER_ROUND_K = "count"           # the distribution's column: a round's number of matching rows
ALL_ROW = "all"                 # an ungrouped result's one row; a grouped rate's row of every group together
BASE_COL = "base"               # a rate's / share's baseline column (_baseline)
NOT_FLAG = "not "               # an exists flag's other row: "not <name>"
_FLAG_FIRST_REFUSED = frozenset({"not", "no", "non", "without", "has", "have", "had", "is", "with"})
ROUND_PREFIX = "round."
QUERY_FIELDS = ("table", "where", "where_round", "exists", "not_exists", "group_by", "measure", "test", "order",
                "limit")
ROUNDS_FIELDS = ("table", "where", "where_round", "exists", "not_exists", "limit")
ROUNDS_TOOL_COLS = ("side", "buy", "won", "plant", "opponent")
ORDERS = ("desc", "asc", "group")
DEFAULT_Q = [0.25, 0.5, 0.75]


class QueryError(ValueError):
    """A query the facts cannot answer as sent; the message tells the LLM what is valid."""


@dataclass
class Column:
    """One column prepared once: the raw values, the null mask, numbers for numeric and bool columns, and integer
    codes into the sorted distinct values for every scalar column (equality, `in` and grouping all run on them)."""
    name: str
    type: str
    doc: str
    values: list | None
    unit: str | None
    raw: np.ndarray
    null: np.ndarray
    num: np.ndarray | None = None
    codes: np.ndarray | None = None
    levels: list = field(default_factory=list)


def _sort_key(v: Any) -> tuple:
    """Orders the values of one column: numbers (and bools) by value, text by text, null last."""
    if v is None:
        return (2, 0, "")
    if isinstance(v, (bool, int, float)):
        return (0, float(v), "")
    return (1, 0, str(v))


def _make_column(name: str, meta: dict, values: list) -> Column:
    # A NaN cell (a writer that emits NaN for a missing value) is a null: as a value it would pass `!=`, become a
    # level of its own and print as a number no query counted.
    values = [None if isinstance(v, float) and math.isnan(v) else v for v in values]
    n = len(values)
    raw = np.empty(n, dtype=object)
    for i, v in enumerate(values):     # element-wise: a list cell must stay one object, never a numpy axis
        raw[i] = v
    null = np.fromiter((v is None for v in values), dtype=bool, count=n)
    col = Column(name, meta.get("type", "str"), meta.get("doc", ""), meta.get("values"), meta.get("unit"), raw,
                 null)
    if col.type in NUMERIC or col.type == "bool":
        col.num = np.array([np.nan if v is None else float(v) for v in values], dtype=float)
    if col.type != "list[str]":
        col.levels = sorted({v for v in values if v is not None}, key=_sort_key)
        code_of = {v: i for i, v in enumerate(col.levels)}
        col.codes = np.array([-1 if v is None else code_of[v] for v in values], dtype=np.int64)
    return col


def _natural(key: str) -> tuple:
    """Round keys "<demo stem>:<round>" in match order, round 2 before round 10."""
    stem, _, rnd = key.rpartition(":")
    return (stem, int(rnd)) if rnd.isdigit() else (stem, 10 ** 9, rnd)


class Facts:
    """A prepared, cached view of one team's facts dict: each column turned into arrays once, the rounds table's
    columns joined onto the players and events rows by key (`round.<col>`), round keys as integer codes."""

    def __init__(self, facts: dict):
        self.data = facts
        self.team = facts.get("team")
        self.maps = list(facts.get("maps") or [])
        self.index = facts.get("rounds_index") or {}
        self.schema = facts.get("schema") or {}
        data = facts.get("tables") or {}
        self.tables = [t for t in TABLES if t in data and t in self.schema]
        self.tables += sorted(t for t in data if t in self.schema and t not in TABLES)
        for t in self.tables:
            missing = [c for c in self.schema[t]["columns"] if c not in data[t]["columns"]]
            if missing or "key" not in data[t]["columns"]:
                raise ValueError(f"facts table {t}: schema columns without data {missing or ['key']}")
        self.n = {t: len(data[t]["columns"]["key"]) for t in self.tables}
        all_keys = set(self.index)
        for t in self.tables:
            all_keys.update(data[t]["columns"]["key"])
        self.keys = sorted(all_keys, key=_natural)
        code = {k: i for i, k in enumerate(self.keys)}
        self.key_codes = {t: np.array([code[k] for k in data[t]["columns"]["key"]], dtype=np.int64)
                          for t in self.tables}
        self.round_row = np.full(len(self.keys), -1, dtype=np.int64)
        if "rounds" in self.tables:
            self.round_row[self.key_codes["rounds"]] = np.arange(self.n["rounds"])
        self._cols: dict[tuple[str, str], Column] = {}
        self._contains: dict[tuple[str, str, str], np.ndarray] = {}
        self._name_words: set[str] | None = None
        self._printed: list[str] | None = None

    def columns(self, table: str) -> list[str]:
        return list(self.schema[table]["columns"])

    def has(self, table: str, name: str) -> bool:
        if name.startswith(ROUND_PREFIX) and table != "rounds" and "rounds" in self.tables:
            return name[len(ROUND_PREFIX):] in self.schema["rounds"]["columns"]
        return name in self.schema[table]["columns"]

    def column(self, table: str, name: str) -> Column:
        """The column `name` of `table`, or the round's column for `round.<col>` (null where a row's key has no
        round), built on first use."""
        hit = self._cols.get((table, name))
        if hit is not None:
            return hit
        if name.startswith(ROUND_PREFIX) and table != "rounds":
            base = self.column("rounds", name[len(ROUND_PREFIX):])
            rows = self.round_row[self.key_codes[table]]
            values = [None if r < 0 else base.raw[r] for r in rows]
            meta = self.schema["rounds"]["columns"][base.name]
        else:
            values = self.data["tables"][table]["columns"][name]
            meta = self.schema[table]["columns"][name]
        col = _make_column(name, meta, values)
        self._cols[(table, name)] = col
        return col

    def contains(self, table: str, name: str, item: str) -> np.ndarray:
        """Rows whose list cell holds `item`, cached per item (a list column has no codes)."""
        k = (table, name, item)
        if k not in self._contains:
            raw = self.column(table, name).raw
            self._contains[k] = np.fromiter((v is not None and item in v for v in raw), dtype=bool,
                                            count=len(raw))
        return self._contains[k]

    def name_words(self) -> set[str]:
        """Every word with a letter and a digit the facts print as a name (a categorical value, the team, a map, a
        weapon of config.WEAPON_ICON_FILE, a round key's demo stem), normalised by _name_norm: the words a flag's name
        may hold digits in."""
        if self._name_words is None:
            texts = self.printed_names()
            # a word whole ("AK-47") and each of its parts ("m1" of a match stem), as the answer's checker reads
            words = {w for x in texts for w in x.replace(",", " ").split()}
            words |= {p for w in words for p in re.split(r"[-_/.]", w)}
            self._name_words = {_name_norm(w) for w in words
                                if any(ch.isdigit() for ch in w) and any(ch.isalpha() for ch in w)}
        return self._name_words

    def printed_names(self) -> list[str]:
        """Every name the facts print: a categorical value, the team, a map, a weapon of config.WEAPON_ICON_FILE, a
        round key's demo stem."""
        if self._printed is None:
            texts = [self.team or "", *self.maps, *config.WEAPON_ICON_FILE,
                     *(k.rpartition(":")[0] for k in self.keys)]
            for t in self.tables:
                for c, meta in self.schema[t]["columns"].items():
                    if meta.get("type", "str") == "str" and c not in ("key", "label"):
                        texts += [v for v in self.column(t, c).levels if isinstance(v, str)]
            self._printed = texts
        return self._printed

    def round_columns(self) -> list[str]:
        return [ROUND_PREFIX + c for c in self.columns("rounds")] if "rounds" in self.tables else []


def _name_norm(w: str) -> str:
    return "".join(ch for ch in w.lower() if ch.isalnum())


def load(path: str | Path) -> dict:
    """A facts.json as written by the facts step, its rounds named as the pages name them now."""
    with open(path, encoding="utf-8") as f:
        return _named(json.load(f))


def _named(data: object) -> object:
    """The rounds index's labels from round_labels and the store's own opponents (the rounds table's), not the ones
    written at build: a store built before a naming fix reads like a new one without a rebuild."""
    if not isinstance(data, dict) or not isinstance(data.get("rounds_index"), dict):
        return data
    cols = ((data.get("tables") or {}).get("rounds") or {}).get("columns") or {}
    names = {m: o for m, o in zip(cols.get("match") or [], cols.get("opponent") or []) if o}
    index = data["rounds_index"]
    for k, label in round_labels([k for k, e in index.items() if isinstance(e, dict)], names).items():
        index[k]["label"] = label
    return data


# ---------------------------------------------------------------- validation


def _table_name(facts: Facts, table: Any) -> str:
    if table not in facts.tables:
        hint = query_hints.did_you_mean(table, facts.tables) if isinstance(table, str) else ""
        raise QueryError(f"unknown table {table!r}; {hint}tables: {', '.join(facts.tables)}")
    return table


def _column_name(facts: Facts, table: str, col: Any, round_only: bool = False) -> str:
    """The column as the engine names it: `round.x` on players/events, plain `x` on rounds."""
    if not isinstance(col, str) or not col:
        raise QueryError(f"a condition needs 'col' (a column name), got {col!r}")
    if table == "rounds" and col.startswith(ROUND_PREFIX):
        col = col[len(ROUND_PREFIX):]
    if round_only and table != "rounds" and not col.startswith(ROUND_PREFIX):
        col = ROUND_PREFIX + col
    if facts.has(table, col):
        return col
    if col.startswith(ROUND_PREFIX):
        hint = query_hints.did_you_mean(col, facts.round_columns())
        raise QueryError(f"unknown round column {col!r}; {hint}round columns: {', '.join(facts.round_columns())}")
    options = facts.columns(table) + ([] if table == "rounds" else facts.round_columns())
    hint = query_hints.did_you_mean(col, options)
    extra = "" if table == "rounds" else f"; the round's columns are reachable as round.<col>: " \
                                        f"{', '.join(facts.columns('rounds'))}"
    raise QueryError(f"unknown column {col!r} in table {table}; {hint}columns: {', '.join(facts.columns(table))}"
                     f"{extra}")


def _scalar(col: Column, v: Any, op: str) -> Any:
    """One value checked against the column's type and, for a categorical column, its values (any case accepted,
    the stored spelling returned)."""
    if v is None:
        raise QueryError(f"{col.name}: a null value is matched with op is_null / not_null, not {op!r}")
    if col.type == "bool":
        if isinstance(v, str) and v.lower() in ("true", "false"):
            return v.lower() == "true"
        if not isinstance(v, bool):
            raise QueryError(f"{col.name} is true/false; got {v!r}")
        return v
    if col.type in NUMERIC:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise QueryError(f"{col.name} is a number ({col.type}{', ' + col.unit if col.unit else ''}); "
                             f"got {v!r}")
        if col.values is not None and op in ("==", "!=", "in", "not_in") and v not in col.values:
            raise QueryError(f"{v!r} is not a value of {col.name}; values: {col.values}")
        return v
    if not isinstance(v, str):
        raise QueryError(f"{col.name} is text; give the value as a string, got {v!r}")
    if col.values is None or v in col.values:
        return v
    hits = [x for x in col.values if str(x).lower() == v.lower()]
    if not hits:
        raise QueryError(f"{v!r} is not a value of {col.name}; {query_hints.did_you_mean(v, col.values)}values: "
                         f"{_values_text(col.values)}")
    if len(hits) > 1:       # guessing one of two spellings would count the other value's rounds silently
        raise QueryError(f"{v!r} matches {', '.join(map(repr, hits))} of {col.name}, which differ only in case; "
                         f"give the exact spelling")
    return hits[0]


def _values_text(values: list) -> str:
    """A column's values as one line: ", " between them, " ; " when a value holds ", " itself (a formation name),
    so the list stays readable as a list."""
    sep = " ; " if any(", " in str(v) for v in values) else ", "
    return sep.join(map(str, values))


def _derived(facts: Facts) -> list[tuple[str, str, str]]:
    """The derived columns these facts have, as (table, column, doc)."""
    return [(t, c, facts.schema[t]["columns"][c].get("doc", "")) for t in facts.tables for c in query_hints.DERIVED
            if c in facts.schema[t]["columns"]]


def _column_ref(facts: Facts, table: str, col: Column, op: str, v: Any) -> None:
    """Refuses a value that names a column (`{"col": ...}`, or a column's name that is not one of this column's
    values): the DSL compares a column with constants only."""
    for x in v if isinstance(v, list) else [v]:
        other = x.get("col") if isinstance(x, dict) else x
        named = facts.has(table, other) or (table != "rounds" and facts.has(table, ROUND_PREFIX + other)) \
            if isinstance(other, str) and other else False
        if not isinstance(other, str) or not (isinstance(x, dict) or named):
            continue
        if not isinstance(x, dict) and col.values is not None and other.lower() in {str(a).lower()
                                                                                     for a in col.values}:
            continue
        raise QueryError(query_hints.column_compare(col.name, op, other, _derived(facts)))


def _condition(facts: Facts, table: str, c: Any, round_only: bool = False) -> dict:
    """One condition {"col", "op", "value"} checked and normalised."""
    if not isinstance(c, dict):
        raise QueryError(f"a condition is an object {{'col', 'op', 'value'}}, got {c!r}")
    if "or" in c or "any" in c:
        raise QueryError(query_hints.OR_MESSAGE)
    extra = sorted(set(c) - {"col", "op", "value"})
    if extra:
        raise QueryError(f"a condition has only the fields col, op, value; got {extra}")
    name = _column_name(facts, table, c.get("col"), round_only)
    col = facts.column(table, name)
    op = c.get("op")
    allowed = OPS_BY_TYPE.get(col.type, tuple(o for o in OPS if o != "contains"))
    if op not in OPS:
        raise QueryError(f"unknown op {op!r}; ops: {', '.join(OPS)}")
    if op not in allowed:
        raise QueryError(f"op {op!r} does not apply to {name} ({col.type}); ops for it: {', '.join(allowed)}")
    if op in ("is_null", "not_null"):
        return {"col": name, "op": op}
    v = c.get("value")
    _column_ref(facts, table, col, op, v)
    if op in ("in", "not_in"):
        vals = v if isinstance(v, list) else [v]
        if not vals:
            raise QueryError(f"{name} {op}: give a non-empty list of values")
        return {"col": name, "op": op, "value": [_scalar(col, x, op) for x in vals]}
    if op == "contains":
        item_col = Column(col.name, "str", col.doc, col.values, col.unit, col.raw, col.null)
        return {"col": name, "op": op, "value": _scalar(item_col, v, op)}
    return {"col": name, "op": op, "value": _scalar(col, v, op)}


def _conditions(facts: Facts, table: str, cs: Any, what: str, round_only: bool = False) -> list[dict]:
    if cs is None:
        return []
    if isinstance(cs, dict):
        cs = [cs]
    if not isinstance(cs, list):
        raise QueryError(f"'{what}' is a list of conditions {{'col', 'op', 'value'}}, got {cs!r}")
    return [_condition(facts, table, c, round_only) for c in cs]


def _bound(s: dict, name: str, what: str) -> int | None:
    v = s.get(name)
    if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 0):
        raise QueryError(f"{what}.{name} is a whole number >= 0 (rows of that table in the round), got {v!r}")
    return v


def _same(facts: Facts, table: str, sub_table: str, same: Any, what: str) -> list[str]:
    """The `same` columns: plain columns of both tables (not lists), which the other table's row must share with
    the row being filtered, on top of the round."""
    if same is None:
        return []
    if isinstance(same, str):
        same = [same]
    shared = [c for c in facts.columns(table) if c in facts.schema[sub_table]["columns"] and c != "key"
              and facts.column(table, c).type != "list[str]"]
    if not isinstance(same, list) or not all(isinstance(c, str) for c in same) or len(set(same)) != len(same):
        raise QueryError(f"{what}.same is a list of distinct column names, e.g. ['player'], got {same!r}")
    for c in same:
        if c not in shared:
            raise QueryError(f"{what}.same: {c!r} is not a column of both {table} and {sub_table}; "
                             f"{query_hints.did_you_mean(c, shared)}shared columns: {', '.join(shared) or '-'}")
    return list(same)


def _subquery(facts: Facts, table: str, s: Any, what: str) -> dict:
    """One `exists`-like entry {"table", "where", "min", "max", "same"}: the round has min..max rows of that table
    passing `where` (min 1, no max by default), sharing the `same` columns with the row being filtered. Only fields
    away from their default are kept, so a plain entry stays {"table", "where"}."""
    if not isinstance(s, dict) or set(s) - set(SUB_FIELDS):
        raise QueryError(f"each '{what}' entry is {{'table': one of {', '.join(facts.tables)}, 'where': "
                         f"[conditions], optional 'min' / 'max' (rows in the round), 'same': [columns]}}, got {s!r}")
    t = _table_name(facts, s.get("table"))
    out: dict = {"table": t, "where": _conditions(facts, t, s.get("where"), f"{what}.where")}
    lo, hi = _bound(s, "min", what), _bound(s, "max", what)
    if hi is not None and hi < (1 if lo is None else lo):
        raise QueryError(f"{what}: max {hi} is below min {1 if lo is None else lo}")
    if lo == 0 and hi is None:
        raise QueryError(f"{what}: min 0 without max keeps every round; give max, or use not_exists")
    if lo is not None and lo != 1:
        out["min"] = lo
    if hi is not None:
        out["max"] = hi
    same = _same(facts, table, t, s.get("same"), what)
    if same:
        out["same"] = same
    return out


def _subqueries(facts: Facts, table: str, subs: Any, what: str) -> list[dict]:
    """The `exists` / `not_exists` entries, each checked by _subquery against the query's table."""
    if subs is None:
        return []
    if isinstance(subs, dict):
        subs = [subs]
    if not isinstance(subs, list):
        raise QueryError(f"'{what}' is a list of {{'table', 'where'}} objects, got {subs!r}")
    return [_subquery(facts, table, s, what) for s in subs]


def _gname(g: str | dict) -> str:
    """A group_by entry's name: the column, or an existence flag's `name`."""
    return g if isinstance(g, str) else g["name"]


def flag_rows(name: str, other: str | None = None) -> tuple[str, str]:
    """An exists flag's two row labels: "<name>" (its rounds have such a row) and its `else` name, by default
    "not <name>"."""
    return name, other or NOT_FLAG + name


def _flag_name(facts: Facts, table: str, name: Any, other_row: bool = False) -> str:
    """A flag's name as its rows print it: plain words the coach reads and the answer can write before a number
    (an underscore read as a space). A word holding a digit must be a name the facts print (a weapon, a team), as
    the answer's checker allows digits only inside such names; no number word, ordinal, quantity word, Roman numeral
    or character outside plain English (src/app/chat/words.py): the checker never takes a flag's name as a name, so
    "three smokes" would be refused in the answer (and would claim a count the filter does not make); no "|" / "&"
    (they join a row's label parts)."""
    if not isinstance(name, str) or not name.strip():
        raise QueryError(f"a group_by flag's name is a non-empty string, got {name!r}")
    words_ = name.replace("_", " ").split()
    clean = " ".join(words_)
    hint = (f"name the flag with plain words for what its rounds have, as a coach reads it (\"lurk\", \"mid smoke\", "
            f"\"vs MOUZ\", \"after a pistol win\"): its rows print as \"<name>\" and \"not <name>\"; got {name!r}")
    if not any(ch.isalpha() for ch in clean) or not all(ch.isalnum() or ch in " -'." for ch in clean) \
            or len(clean) > config.CHAT_FLAG_NAME_MAX:
        raise QueryError(hint)
    if (words_[0].lower() in _FLAG_FIRST_REFUSED and not other_row) or clean.lower() in ("all", "null", "true",
                                                                                           "false"):
        raise QueryError(f"{hint} (no leading {words_[0]!r}: the other row already says \"not\")")
    known = facts.name_words()
    odd = [w for w in words_ if any(ch.isdigit() for ch in w) and _name_norm(w) not in known]
    if odd:
        raise QueryError(f"{hint}; {', '.join(map(repr, odd))} holds a digit and is no name the facts print "
                         f"(say the count in words without a number, e.g. \"stacked B\", or filter with min / max)")
    counted = _flag_counts(facts, clean)
    if counted:
        raise QueryError(f"{hint}; {', '.join(map(repr, counted))} counts, orders or rounds (or is no plain English): "
                         f"the answer writes the flag's name before its numbers and may hold no number or quantity "
                         f"word; name what the rounds have (\"smoke\", \"stacked B\") and put a count in the filter "
                         f"(min / max, per_round)")
    if facts.has(table, name) or facts.has(table, clean):
        raise QueryError(f"group_by flag name {name!r} is a column of {table}; give the flag another name")
    return clean


def _flag_counts(facts: Facts, clean: str) -> list[str]:
    """The words of a flag's name the answer's checker refuses (words.refused), less those inside a name the facts
    print whole ("vs Three Kings" when a team is so named; a player's name in another script)."""
    found = words.refused(clean)
    if not found:
        return []
    text = clean
    for n in sorted(facts.printed_names(), key=len, reverse=True):
        if n.strip() and not words.NUMBER_RE.fullmatch(n.strip()):     # a name that is only a number word protects
            text = re.sub(rf"(?<![\w-]){re.escape(n)}(?![\w-])", lambda m: " " * len(m.group(0)), text,
                          flags=re.IGNORECASE)                         # nothing, as in the checker
    return list(dict.fromkeys(clean[a:b] for a, b, _, _ in words.refused(text)))


def _group_flag(facts: Facts, table: str, g: dict) -> dict:
    """{"exists": {...}, "name": "lurk"}: rows "lurk" / "not lurk" per row, whether its round has such a row (with
    `same`, a row sharing those columns with it). An `else` names the other row in the coach's words ("name": "Mid
    player died first", "else": "someone else died first"), checked as the name is (it may open with no / not)."""
    if set(g) - {"exists", "name", "else"} or "exists" not in g:
        raise QueryError(f"a group_by flag is {{'exists': {{'table', 'where', ...}}, 'name': 'lurk'}} (and an "
                         f"optional 'else': the other row's name), got {g!r}")
    name = _flag_name(facts, table, g.get("name", "exists"))
    out = {"exists": _subquery(facts, table, g["exists"], "group_by.exists"), "name": name}
    if g.get("else") is not None:
        other = _flag_name(facts, table, g["else"], other_row=True)
        if other.casefold() == name.casefold():
            raise QueryError(f"a group_by flag's else names the other row: give it other words than {name!r}")
        out["else"] = other
    return out


def _group_by(facts: Facts, table: str, g: Any) -> list[str | dict]:
    if g is None:
        return []
    if isinstance(g, (str, dict)):
        g = [g]
    if not isinstance(g, list) or len(g) > 2:
        raise QueryError(f"group_by is a list of 0 to 2 column names or exists flags, got {g!r}")
    out: list[str | dict] = []
    for entry in g:
        if isinstance(entry, dict):
            out.append(_group_flag(facts, table, entry))
            continue
        name = _column_name(facts, table, entry)
        if facts.column(table, name).type == "list[str]":
            raise QueryError(f"{name} is a list column and cannot be grouped; filter it with op 'contains', or "
                             f"group by an exists flag")
        out.append(name)
    if len(out) == 2 and _gname(out[0]) == _gname(out[1]):
        raise QueryError("group_by names the same column twice")
    return out


def _measure(facts: Facts, table: str, m: Any) -> dict:
    """The measure normalised: {"fn"} plus "when" for rate, "col" for the value measures, "q" for quantiles."""
    if m is None:
        m = {"fn": "count"}
    if isinstance(m, str):
        m = {"fn": m}
    fn = m.get("fn") if isinstance(m, dict) else None
    if fn not in MEASURE_FNS:
        raise QueryError(f"unknown measure {m!r}; measure.fn is one of {', '.join(MEASURE_FNS)}")
    allowed = {"fn"} | ({"when", "when_exists", "when_not_exists"} if fn == "rate" else set()) \
        | ({"col"} if fn in VALUE_FNS else set()) | ({"q"} if fn in ("quantiles", "per_round") else set()) \
        | ({"stat"} if fn == "per_round" else set())
    if set(m) - allowed:
        raise QueryError(f"measure {fn} takes the fields {sorted(allowed)}; got {sorted(m)}")
    if fn == "rate":
        return _rate_measure(facts, table, m)
    if fn == "per_round":
        return _per_round_measure(table, m)
    out: dict = {"fn": fn}
    if fn in VALUE_FNS:
        name = _column_name(facts, table, m.get("col"))
        typ = facts.column(table, name).type
        if typ not in NUMERIC + ("bool",):
            nums = [c for c in facts.columns(table) if facts.column(table, c).type in NUMERIC]
            raise QueryError(f"measure {fn} needs a numeric column; {name} is {typ}; numeric columns: "
                             f"{', '.join(nums)}")
        out["col"] = name
    if fn == "quantiles":
        out["q"] = _q_list(m)
    return out


def _q_list(m: dict) -> list[float]:
    q = m.get("q", DEFAULT_Q)
    ok = isinstance(q, list) and 0 < len(q) <= config.CHAT_QUANTILES_MAX and all(
        isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x <= 1 for x in q)
    if not ok:
        raise QueryError(f"quantiles' q is a list of 1 to {config.CHAT_QUANTILES_MAX} numbers in 0..1, got {q!r}")
    return [float(x) for x in q]


def _rate_measure(facts: Facts, table: str, m: dict) -> dict:
    """rate: the outcome is `when` (conditions on the group's rows) and / or `when_exists` / `when_not_exists`
    (the round has, or lacks, such rows of a table); all ANDed. The two lists are kept only when given."""
    out: dict = {"fn": "rate", "when": _conditions(facts, table, m.get("when"), "measure.when")}
    for name in ("when_exists", "when_not_exists"):
        subs = _subqueries(facts, table, m.get(name), f"measure.{name}")
        if subs:
            out[name] = subs
    if not (out["when"] or out.get("when_exists") or out.get("when_not_exists")):
        raise QueryError("measure rate needs 'when' (the outcome's conditions, e.g. [{'col': 'won', 'op': '==', "
                         "'value': true}]) and / or 'when_exists' / 'when_not_exists' (e.g. [{'table': 'players', "
                         "'where': [{'col': 'primary', 'op': '==', 'value': 'AWP'}]}])")
    return out


def _per_round_measure(table: str, m: dict) -> dict:
    """per_round: the matching rows counted in each round of the population (rounds with none count 0), then one
    statistic over the rounds."""
    if table == "rounds":
        raise QueryError("measure per_round counts players or events rows per round; on the rounds table use "
                         "exists with min / max (rows of another table in the round), or mean of a column")
    stat = m.get("stat", "mean")
    if stat not in PER_ROUND_STATS:
        raise QueryError(f"per_round's stat is one of {', '.join(PER_ROUND_STATS)}, got {stat!r}")
    if "q" in m and stat != "quantiles":
        raise QueryError("per_round takes q only with stat quantiles")
    out: dict = {"fn": "per_round", "stat": stat}
    if stat == "quantiles":
        out["q"] = _q_list(m)
    return out


def _per_round_groups_ok(q: dict) -> None:
    """per_round groups ROUNDS, so its groups are round-level: round.<col>, or an exists flag without `same`."""
    for g in q["group_by"]:
        if (isinstance(g, str) and not g.startswith(ROUND_PREFIX)) or (isinstance(g, dict) and g["exists"].get("same")):
            raise QueryError(f"per_round groups rounds: group_by takes round.<col> or an exists flag without 'same', "
                             f"got {g!r}; to split by a row column (e.g. player) use measure count grouped by it")


def _check_test(q: dict) -> None:
    """Which measures can be tested, and how: the test always compares groups on one thing."""
    fn, g = q["measure"]["fn"], q["group_by"]
    if fn == "per_round":
        if q["measure"]["stat"] not in ("mean", "median", "quantiles") or len(g) != 1:
            raise QueryError("test on per_round needs stat mean, median or quantiles and group_by with one column of "
                             "exactly two groups (Mann-Whitney on the per-round counts)")
        return
    if fn == "rate" and len(g) > 1:
        raise QueryError("test needs a rate grouped by one column (the groups compared on the rate), or an ungrouped "
                         "rate (the filter's rounds against the rest of the scope, its base)")
    if fn == "share" and len(g) != 2:
        raise QueryError("test on a share needs group_by with two columns (is the second independent of the "
                         "first?); to compare groups on one outcome use measure rate with 'when' and one group_by "
                         "column")
    if fn in ("mean", "median", "quantiles") and len(g) != 1:
        raise QueryError(f"test on {fn} needs group_by with one column of exactly two groups (Mann-Whitney)")
    if fn in ("count", "rounds", "min", "max", "sum"):
        raise QueryError(f"test does not apply to measure {fn}; it applies to rate (one group_by column), share "
                         f"(two group_by columns), and mean / median / quantiles (two groups)")


def _limit(v: Any) -> int:
    top = config.CHAT_ROWS_MAX
    if v is None:
        return top
    if isinstance(v, bool) or not isinstance(v, int) or v < 1:
        raise QueryError(f"limit is a whole number from 1 to {top}, got {v!r}")
    return min(v, top)


def _normalise(facts: Facts, spec: Any, fields: tuple[str, ...]) -> dict:
    """The query checked against the schema, every default filled in, so it can be shown and rerun as is."""
    if not isinstance(spec, dict):
        raise QueryError(f"the query is a JSON object with the fields {', '.join(fields)}")
    extra = sorted(set(spec) - set(fields))
    if extra:
        raise QueryError(f"unknown field(s) {extra}; fields: {', '.join(fields)}")
    table = _table_name(facts, spec.get("table"))
    q: dict = {"table": table,
               "where": _conditions(facts, table, spec.get("where"), "where"),
               "where_round": _conditions(facts, table, spec.get("where_round"), "where_round", round_only=True),
               "exists": _subqueries(facts, table, spec.get("exists"), "exists"),
               "not_exists": _subqueries(facts, table, spec.get("not_exists"), "not_exists")}
    if "group_by" in fields:
        q["group_by"] = _group_by(facts, table, spec.get("group_by"))
        q["measure"] = _measure(facts, table, spec.get("measure"))
        if q["measure"]["fn"] == "per_round":
            _per_round_groups_ok(q)
        test = spec.get("test", False)
        if not isinstance(test, bool):
            raise QueryError(f"test is true or false, got {test!r}")
        q["test"] = test
        if test:
            _check_test(q)
        order = spec.get("order")
        if order is None:
            order = "desc" if q["measure"]["fn"] in COUNT_FNS else "group"
        if order not in ORDERS:
            raise QueryError(f"order is one of {', '.join(ORDERS)}, got {order!r}")
        q["order"] = order
    q["limit"] = _limit(spec.get("limit"))
    return q


# ---------------------------------------------------------------- execution


def _cond_mask(facts: Facts, table: str, c: dict) -> np.ndarray:
    col = facts.column(table, c["col"])
    op, v = c["op"], c.get("value")
    if op == "is_null":
        return col.null.copy()
    if op == "not_null":
        return ~col.null
    if op == "contains":
        return facts.contains(table, c["col"], v)
    if col.num is not None:
        x = col.num
        vals = np.array(v if isinstance(v, list) else [v], dtype=float)
        if op in ("in", "not_in"):
            hit = np.isin(x, vals)
            return hit if op == "in" else ~hit & ~col.null
        fv = float(v)
        res = {"==": x == fv, "!=": x != fv, "<": x < fv, "<=": x <= fv, ">": x > fv, ">=": x >= fv}[op]
        return res & ~col.null      # NaN != v is true: nulls must still be left out
    code_of = {lv: i for i, lv in enumerate(col.levels)}
    wanted = np.array([code_of.get(x, -2) for x in (v if isinstance(v, list) else [v])], dtype=np.int64)
    hit = np.isin(col.codes, wanted)
    return hit if op in ("==", "in") else ~hit & ~col.null


def _where_mask(facts: Facts, table: str, conds: list[dict]) -> np.ndarray:
    m = np.ones(facts.n[table], dtype=bool)
    for c in conds:
        m &= _cond_mask(facts, table, c)
    return m


def _exists_mask(facts: Facts, table: str, sub: dict) -> np.ndarray:
    """Per row of `table`: its round has min..max rows of sub's table passing sub's `where`, counting only rows
    that share the `same` columns with it."""
    st, same = sub["table"], sub.get("same", [])
    m = _where_mask(facts, st, sub["where"])
    counts = query_rows.row_counts(facts.key_codes[table], [facts.column(table, c).raw for c in same],
                                   facts.key_codes[st][m], [facts.column(st, c).raw[m] for c in same])
    return query_rows.in_bounds(counts, sub.get("min", 1), sub.get("max"))


def _exists_all(facts: Facts, table: str, has: list[dict], lacks: list[dict]) -> np.ndarray:
    m = np.ones(facts.n[table], dtype=bool)
    for s in has:
        m &= _exists_mask(facts, table, s)
    for s in lacks:
        m &= ~_exists_mask(facts, table, s)
    return m


def _select(facts: Facts, q: dict) -> np.ndarray:
    """The rows of the query's table that pass every filter; exists / not_exists keep a row when its ROUND has
    (or lacks) rows of the other table passing that table's conditions (min..max of them; with `same`, rows sharing
    those columns with the row)."""
    t = q["table"]
    return _where_mask(facts, t, q["where"] + q["where_round"]) & _exists_all(facts, t, q["exists"],
                                                                              q["not_exists"])


def _rate_mask(facts: Facts, table: str, m: dict) -> np.ndarray:
    """The rows meeting a rate's outcome: `when`, and the round has / lacks the when_exists / when_not_exists
    rows."""
    return _where_mask(facts, table, m["when"]) & _exists_all(facts, table, m.get("when_exists", []),
                                                              m.get("when_not_exists", []))


@dataclass
class Group:
    """One group of the result: its values, its rows (indices into the table) and their distinct round codes."""
    values: tuple
    rows: np.ndarray
    keys: np.ndarray
    order: int
    cells: list = field(default_factory=list)
    sort: Any = None
    hit_keys: np.ndarray | None = None
    shown: tuple = ()
    counts: np.ndarray | None = None        # per_round: each of the group's rounds' number of matching rows
    of: int | None = None                   # per_round distribution: the rounds of the group the k row splits


def _flag_column(facts: Facts, table: str, g: dict) -> Column:
    """An exists flag as a column of `table` (never null) whose values are its two row labels, the rows that have
    such a round first: the labels are words, so the text names a row by them (true / false name nothing)."""
    has = _exists_mask(facts, table, g["exists"])
    levels = list(flag_rows(g["name"], g.get("else")))
    raw = np.empty(len(has), dtype=object)
    raw[:] = [levels[0] if x else levels[1] for x in has]
    return Column(g["name"], "str", "", None, None, raw, np.zeros(len(has), dtype=bool), None,
                  (~has).astype(np.int64), levels)


def _group_column(facts: Facts, table: str, g: str | dict) -> Column:
    return facts.column(table, g) if isinstance(g, str) else _flag_column(facts, table, g)


def _split(cols: list[Column], rows: np.ndarray, keys: np.ndarray) -> list[Group]:
    """`rows` (indices into the columns) split by the columns' values, in value order with null last; `keys` are
    the rows' round codes."""
    if not cols:
        return [Group((), rows, np.unique(keys[rows]), 0)]
    if len(rows) == 0:
        return []
    # Null (-1) recoded past the last level, so it sorts as the last group of its column.
    stack = np.stack([np.where(c.codes[rows] < 0, len(c.levels), c.codes[rows]) for c in cols], axis=1)
    uniq, inv = np.unique(stack, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    out = []
    for gi, codes in enumerate(uniq):
        r = rows[inv == gi]
        vals = tuple(None if k == len(c.levels) else c.levels[k] for c, k in zip(cols, codes))
        out.append(Group(vals, r, np.unique(keys[r]), gi))
    return out


def _groups(facts: Facts, q: dict, mask: np.ndarray) -> list[Group]:
    """The selected rows split by the group_by entries."""
    t = q["table"]
    cols = [_group_column(facts, t, g) for g in q["group_by"]]
    return _split(cols, np.nonzero(mask)[0], facts.key_codes[t])


def _population(facts: Facts, q: dict) -> np.ndarray:
    """per_round's rounds: the rows of the rounds table passing the query's ROUND-level filters (where_round, any
    round.<col> condition in where, exists / not_exists without `same`). Row-level filters (the table's own
    columns, `same` joins) only pick which rows are counted, so a round they leave empty still counts 0."""
    if "rounds" not in facts.tables:
        raise QueryError("measure per_round needs the rounds table, which these facts do not have")
    conds = [dict(c, col=c["col"][len(ROUND_PREFIX):]) for c in q["where"] + q["where_round"]
             if c["col"].startswith(ROUND_PREFIX)]
    has = [s for s in q["exists"] if not s.get("same")]
    lacks = [s for s in q["not_exists"] if not s.get("same")]
    return np.nonzero(_where_mask(facts, "rounds", conds) & _exists_all(facts, "rounds", has, lacks))[0]


def _per_round_groups(facts: Facts, q: dict, mask: np.ndarray) -> tuple[list[Group], np.ndarray]:
    """per_round's groups over the population's rounds (rows of the rounds table), each with its rounds' counts;
    stat distribution splits each group again by the count. Returns the groups and the population's round codes."""
    pop = _population(facts, q)
    per_key = np.bincount(facts.key_codes[q["table"]][mask], minlength=len(facts.keys))
    rkeys = facts.key_codes["rounds"]
    cols = [facts.column("rounds", g[len(ROUND_PREFIX):]) if isinstance(g, str) else
            _flag_column(facts, "rounds", g) for g in q["group_by"]]
    groups = _split(cols, pop, rkeys)
    for g in groups:
        g.counts = per_key[rkeys[g.rows]]
    if q["measure"]["stat"] == "distribution":
        groups = [Group(g.values + (k,), g.rows[at], np.unique(rkeys[g.rows[at]]), 0, counts=g.counts[at],
                        of=len(g.keys)) for g in groups for k, at in query_rows.distribution(g.counts)]
        for i, g in enumerate(groups):
            g.order = i
    return groups, rkeys[pop]


def _measure_groups(facts: Facts, q: dict, groups: list[Group], total: int) -> list[str]:
    """Fills each group's cells and sort value; returns the measure's column names."""
    m, t = q["measure"], q["table"]
    fn, level = m["fn"], config.CHAT_CI_LEVEL
    if fn == "per_round":
        return _per_round_cells(m, groups)
    when = _rate_mask(facts, t, m) if fn == "rate" else None
    for g in groups:
        n = len(g.keys)
        if fn == "count":
            g.cells, g.sort = [len(g.rows), n], len(g.rows)
        elif fn == "rounds":
            g.cells, g.sort = [n], n
        elif fn == "share":
            # no rounds at all: no share and no interval (a (0, 1) interval would hand the answer a 0 and a 1)
            share = n / total if total else None
            ci = stats.wilson(n, total, level) if total else (None, None)
            g.cells, g.sort = [n, share, *ci], share
        elif fn == "rate":
            g.hit_keys = np.unique(facts.key_codes[t][g.rows[when[g.rows]]])
            k = len(g.hit_keys)
            ci = stats.wilson(k, n, level) if n else (None, None)
            g.cells, g.sort = [n, k, k / n if n else None, *ci], k / n if n else None
        else:
            _value_cells(facts, q, g)
    if fn == "count":
        return ["count", "rounds"]
    if fn in ("rounds", "share"):
        return ["rounds"] if fn == "rounds" else ["rounds", "share", "ci_low", "ci_high"]
    if fn == "rate":
        return ["rounds", "rounds_when", "rate", "ci_low", "ci_high"]
    if fn == "quantiles":
        return ["n", "rounds"] + [_q_name(x) for x in m["q"]]
    return ["n", "rounds", fn]


def _per_round_cells(m: dict, groups: list[Group]) -> list[str]:
    """per_round's cells: "rounds, rows, <stat>" (rows = the matching rows in those rounds); distribution: each
    count's rounds and their share of the group's rounds, with the Wilson interval."""
    stat = m["stat"]
    for g in groups:
        n, rows = len(g.keys), int(g.counts.sum())
        if stat == "distribution":
            share = n / g.of if g.of else None
            g.cells, g.sort = [n, share, *stats.wilson(n, g.of, config.CHAT_CI_LEVEL)], share
            continue
        cells, g.sort = query_rows.stat_cells(g.counts, stat, m.get("q", DEFAULT_Q))
        g.cells = [n, rows, *cells]
    if stat == "distribution":
        return [PER_ROUND_K, "rounds", "share", "ci_low", "ci_high"]
    if stat == "quantiles":
        return ["rounds", "rows"] + [_q_name(x) for x in m["q"]]
    return ["rounds", "rows", stat]


def _q_name(q: float) -> str:
    return f"q{q * 100:g}"


def _valued(facts: Facts, q: dict, g: Group) -> tuple[np.ndarray, np.ndarray]:
    """The group's non-null values of the measure's column, and the rows they come from."""
    x = facts.column(q["table"], q["measure"]["col"]).num[g.rows]
    ok = ~np.isnan(x)
    return x[ok], g.rows[ok]


def _value_cells(facts: Facts, q: dict, g: Group) -> None:
    m = q["measure"]
    x, rows = _valued(facts, q, g)
    n_rounds = len(np.unique(facts.key_codes[q["table"]][rows]))
    if m["fn"] == "quantiles":
        qs = stats.quantiles(x, m["q"])
        g.cells, g.sort = [len(x), n_rounds, *qs], qs[0]
        return
    if len(x) == 0:
        val = None
    else:
        val = {"mean": np.mean, "median": np.median, "min": np.min, "max": np.max, "sum": np.sum}[m["fn"]](x)
        val = float(val)
    g.cells, g.sort = [len(x), n_rounds, val], val


def _order(groups: list[Group], order: str) -> list[Group]:
    """Sorted by the measure (null last, ties in group order), or in group order."""
    if order == "group":
        return sorted(groups, key=lambda g: g.order)
    sign = -1.0 if order == "desc" else 1.0
    return sorted(groups, key=lambda g: (g.sort is None, 0.0 if g.sort is None else sign * float(g.sort),
                                         g.order))


def _round(v: Any) -> Any:
    """The one rounding of every number a result carries; numpy scalars become plain JSON values."""
    if v is None or isinstance(v, (bool, np.bool_)):
        return None if v is None else bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        f = float(v)
        return None if np.isnan(f) else round(f, config.CHAT_ROUND_DIGITS)
    return v


def _js(v: Any) -> str:
    """A printed cell as the page's String() writes it: null, true / false, a whole float without ".0", JavaScript's
    exponent form."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        if v.is_integer() and abs(v) < 1e21:
            return str(int(v))
        if 1e-6 <= abs(v) < 1e21:
            return np.format_float_positional(v, trim="-")
        mant, _, exp = repr(v).partition("e")
        return f"{mant}e{int(exp):+d}"
    return str(v)


def _label(shown: tuple) -> str:
    """A group's name in the result's `rounds` map: its printed values joined by " | " as the page's String()
    writes them (the page finds a row's rounds by this label)."""
    return " | ".join(_js(v) for v in shown) if shown else ALL_ROW


def _show_values(groups: list[Group]) -> None:
    """Each group's values as the result prints them: numbers rounded to config.CHAT_ROUND_DIGITS, or to more digits
    for a column where that rounding would print two distinct values alike (two rows, one label)."""
    if not groups:
        return
    digits = []
    for j in range(len(groups[0].values)):
        nums = {v for g in groups if isinstance(v := g.values[j], (int, float)) and not isinstance(v, bool)}
        d = config.CHAT_ROUND_DIGITS
        while d < 17 and len({round(float(v), d) for v in nums}) < len(nums):
            d += 1
        digits.append(d)
    for g in groups:
        g.shown = tuple(round(float(v), d) if isinstance(v, float) else _round(v)
                        for v, d in zip(g.values, digits))


def _keys(facts: Facts, codes: np.ndarray) -> list[str]:
    return [facts.keys[int(c)] for c in np.sort(codes)]


# ---------------------------------------------------------------- the baseline


def _whole(facts: Facts, q: dict, rows: np.ndarray, total: int, values: tuple = ()) -> Group:
    """All of `rows` as one group, its measure filled (a rate's k of n and interval over every group together)."""
    g = Group(values, rows, np.unique(facts.key_codes[q["table"]][rows]), 0, shown=values)
    _measure_groups(facts, {**q, "group_by": []}, [g], total)
    return g


def _all_row(facts: Facts, q: dict, groups: list[Group], total: int) -> Group | None:
    """A rate grouped by one column gets the row "all": every group's rounds together, the rate the groups split
    (each group's reference point). Only when the groups share no round (else they split nothing: a player's rounds
    overlap his teammates'), and none is itself named "all"."""
    if q["measure"]["fn"] != "rate" or len(q["group_by"]) != 1 or len(groups) < 2 or _disjoint(groups) \
            or any(_label(g.shown) == ALL_ROW for g in groups):
        return None
    return _whole(facts, q, np.concatenate([g.rows for g in groups]), total, (ALL_ROW,))


def _round_col(table: str, col: str) -> str | None:
    """A condition's or group's round column (its rounds-table name); None for a players / events row column. Every
    table's `key` is its round's key, so a round column."""
    if table == "rounds" or col == "key":
        return col
    return col[len(ROUND_PREFIX):] if col.startswith(ROUND_PREFIX) else None


def _scoped(table: str, conds: list[dict]) -> list[dict]:
    """The conditions a baseline keeps: row columns (what is counted), the scope's round columns and the round key
    (a list of rounds is the population itself, not a condition on one: without it the base would be every round of
    the team, both sides and every buy)."""
    return [c for c in conds if (r := _round_col(table, c["col"])) is None or r in config.CHAT_BASE_SCOPE
            or r == "key"]


def _base_query(q: dict) -> dict | None:
    """The baseline's query: the same table, groups and measure with the condition dropped, i.e. every round-level
    filter but the scope's (where / where_round on other round columns, exists / not_exists without `same`). When
    that drops nothing, a players / events query with row filters is measured on the scope's rounds instead
    (_base_on_rounds). None when there is no condition to drop."""
    t = q["table"]
    base = dict(q, where=_scoped(t, q["where"]), where_round=_scoped(t, q["where_round"]), test=False,
                exists=[s for s in q["exists"] if s.get("same")],
                not_exists=[s for s in q["not_exists"] if s.get("same")])
    if any(len(base[k]) < len(q[k]) for k in ("where", "where_round", "exists", "not_exists")):
        return base
    return None if t == "rounds" else _base_on_rounds(q)


def _base_on_rounds(q: dict) -> dict | None:
    """A players / events query's baseline on the rounds table: the scope's rounds, the same round-level groups and
    outcome. None when the query filters no row (its rounds are the scope's already), or a group or the rate's
    outcome reads a row column (no round has one value of it)."""
    t, m = q["table"], q["measure"]
    rowly = [c for c in q["where"] if _round_col(t, c["col"]) is None]
    if not rowly and not any(s.get("same") for s in q["exists"] + q["not_exists"]):
        return None
    groups = [g if isinstance(g, dict) else _round_col(t, g) for g in q["group_by"]]
    subs = [g["exists"] for g in q["group_by"] if isinstance(g, dict)] \
        + m.get("when_exists", []) + m.get("when_not_exists", [])
    when = [dict(c, col=_round_col(t, c["col"])) for c in m.get("when", [])]
    if None in groups or any(s.get("same") for s in subs) or any(c["col"] is None for c in when):
        return None
    scope = [dict(c, col=_round_col(t, c["col"])) for c in _scoped(t, q["where"] + q["where_round"])
             if _round_col(t, c["col"]) is not None]
    measure = dict(m, when=when) if m["fn"] == "rate" else m
    return dict(q, table="rounds", where=scope, where_round=[], exists=[], not_exists=[], group_by=groups,
                measure=measure, test=False)


@dataclass
class Baseline:
    """A result's reference point: the query without its condition (`q`), each group's measure there by its
    values, and every group together (`whole`: a rate's rounds and outcome rounds, for the test); `groups` the
    groups themselves by their values, the row all's the whole (findings.py tests each row against its own)."""
    q: dict
    by: dict
    whole: Group
    groups: dict = field(default_factory=dict)


def _baseline(facts: Facts, q: dict) -> Baseline | None:
    """The baseline of a rate (grouped or not) or of a grouped share whose filter has a condition to drop."""
    fn = q["measure"]["fn"]
    if fn not in ("rate", "share") or (fn == "share" and not q["group_by"]):
        return None
    bq = _base_query(q)
    if bq is None:
        return None
    mask = _select(facts, bq)
    total = len(np.unique(facts.key_codes[bq["table"]][mask]))
    groups = _groups(facts, bq, mask)
    _measure_groups(facts, bq, groups, total)
    whole = _whole(facts, bq, np.nonzero(mask)[0], total)
    return Baseline(bq, {**{g.values: g.sort for g in groups}, (ALL_ROW,): whole.sort}, whole,
                    {**{g.values: g for g in groups}, (ALL_ROW,): whole})


def _base_text(q: dict, base: Baseline, all_row: bool) -> str:
    """The baseline and the row "all" in the model's words (its `describe`)."""
    m, bq = base.q["measure"], base.q
    what = "the same rate" if m["fn"] == "rate" else "each group's share"
    text = (f"; {BASE_COL} = {what} over the scope without the condition, {_filter_text(bq)}"
            f"{' (counted on the rounds)' if bq['table'] != q['table'] else ''}: the reference point to set each "
            f"number against")
    return text + (f"; row {ALL_ROW} = every group together, its {BASE_COL} the scope's" if all_row else "")


def _no_base_text(q: dict) -> str:
    """Why a rate or grouped share over a list of rounds has no base: the list is the population (_scoped)."""
    fn, t = q["measure"]["fn"], q["table"]
    if fn not in ("rate", "share") or (fn == "share" and not q["group_by"]) \
            or not any(_round_col(t, c["col"]) == "key" for c in q["where"] + q["where_round"]):
        return ""
    return (f"; no {BASE_COL}: the listed rounds are the population itself, so there is no wider scope to set them "
            f"against")


def _percent_unit() -> str:
    """The unit that prints a column of fractions as percents (render imports this module: read at call time)."""
    from src.app.chat import render
    return render.PERCENT


def _rest_test(base: Baseline, g: Group, what: str) -> dict:
    """An ungrouped rate against the rest of its scope: the filter's rounds (outcome, not) against the baseline's
    other rounds (outcome, not), Fisher on the 2x2."""
    rest = np.setdiff1d(base.whole.keys, g.keys)
    hit = np.intersect1d(base.whole.hit_keys, rest)
    table = [[len(g.hit_keys), len(g.keys) - len(g.hit_keys)], [len(hit), len(rest) - len(hit)]]
    return _contingency(table, f"rate of ({what}) in the filter's rounds against the rest of the scope's")


# ---------------------------------------------------------------- the tests


def _disjoint(groups: list[Group]) -> int:
    """How many rounds sit in more than one group: a test needs each round counted once."""
    if not groups:
        return 0
    allk = np.concatenate([g.keys for g in groups])
    _, counts = np.unique(allk, return_counts=True)
    return int((counts > 1).sum())


def _test(facts: Facts, q: dict, groups: list[Group], base: Baseline | None = None) -> tuple[dict | None, list[str]]:
    """The test of the groups' difference, or None with the reason as a warning. The groups' rounds must not
    overlap (a round in two groups would be counted twice, and the test assumes independent rounds). An ungrouped
    rate is tested against the rest of its scope (`base`)."""
    shared = _disjoint(groups)
    if shared:
        return None, [(f"no test: {shared} round(s) fall in more than one group, and a test needs each round "
                       f"counted once; group by a round column, or filter to one row per round (e.g. first == true)")]
    fn = q["measure"]["fn"]
    if fn == "rate" and not q["group_by"]:
        if base is None or not len(groups[0].keys):
            return None, ["no test: an ungrouped rate is tested against the rest of its scope, and this filter has "
                          "no condition beyond the scope (or no rounds); group by a column to compare groups"]
        return _rest_test(base, groups[0], _when_text(q["measure"])), []
    if fn == "rate":
        live = [g for g in groups if len(g.keys) > 0]
        if len(live) < 2:
            return None, [f"no test: it needs two or more groups with rounds, got {len(live)}"]
        table = [[len(g.hit_keys), len(g.keys) - len(g.hit_keys)] for g in live]
        what = f"rate of ({_when_text(q['measure'])}) across {_gname(q['group_by'][0])}"
        return _contingency(table, what), []
    if fn == "share":
        return _share_test(facts, q, groups), []
    if fn == "per_round":
        return _per_round_test(q, groups)
    return _mw_test(facts, q, groups)


def _contingency(table: list[list[int]], what: str) -> dict:
    """Fisher's exact test on a 2x2 table, the chi-square test on a larger one. `note` names the test and its table
    (the model's and the audit's); `label` is the coach's line."""
    if len(table) == 2 and len(table[0]) == 2:
        p, name, note = stats.fisher_2x2(table), "fisher", "Fisher exact test, two-sided"
    else:
        p, extra = stats.chi2(table)
        name, note = "chi2", "chi-square test of independence, no continuity correction" + \
            (f"; {extra}" if extra else "")
    rp = _round(p)
    if rp == 0.0:
        note += f"; p < {10 ** -config.CHAT_ROUND_DIGITS:g}"
    return {"name": name, "p": rp, "note": f"{note}, on the {what} (rows: groups, columns: outcome counts in "
                                           f"rounds): {table}", "label": query_words.test_label(rp, len(table))}


def _share_test(facts: Facts, q: dict, groups: list[Group]) -> dict:
    """Two group_by columns as a contingency table of rounds: is the second independent of the first?"""
    a_levels = sorted({g.values[0] for g in groups}, key=_sort_key)
    b_levels = sorted({g.values[1] for g in groups}, key=_sort_key)
    table = [[0] * len(b_levels) for _ in a_levels]
    for g in groups:
        table[a_levels.index(g.values[0])][b_levels.index(g.values[1])] = len(g.keys)
    return _contingency(table, f"{_gname(q['group_by'][0])} x {_gname(q['group_by'][1])}")


def _mw_test(facts: Facts, q: dict, groups: list[Group]) -> tuple[dict | None, list[str]]:
    """Mann-Whitney on the two groups' values, one value per round."""
    vals = [_valued(facts, q, g) for g in groups]
    live = sum(1 for x, _ in vals if len(x))
    # a third group without values would be dropped silently, and the p would read as a test of all the groups
    if len(groups) != 2 or live != 2:
        return None, [(f"no test: Mann-Whitney compares exactly two groups, both with values; got {len(groups)} "
                       f"group(s), {live} with values (filter the query down to the two groups to compare)")]
    keys = facts.key_codes[q["table"]]
    if any(len(np.unique(keys[r])) != len(r) for _, r in vals):
        return None, [("no test: a round gives more than one value; the test needs one value per round "
                       "(e.g. filter first == true, or use the rounds table)")]
    return _mw_result(vals[0][0], vals[1][0], f"{q['measure']['col']} across {_gname(q['group_by'][0])}"), []


def _mw_result(a: np.ndarray, b: np.ndarray, what: str) -> dict:
    rp = _round(stats.mann_whitney(a, b))
    note = f"Mann-Whitney U test, two-sided, on {what}"
    if rp == 0.0:
        note += f"; p < {10 ** -config.CHAT_ROUND_DIGITS:g}"
    return {"name": "mann_whitney", "p": rp, "note": note, "label": query_words.test_label(rp, 2)}


def _per_round_test(q: dict, groups: list[Group]) -> tuple[dict | None, list[str]]:
    """Mann-Whitney on the two groups' per-round counts (one value per round by construction, zeros included)."""
    live = sum(1 for g in groups if len(g.counts))
    if len(groups) != 2 or live != 2:
        return None, [(f"no test: Mann-Whitney compares exactly two groups, both with rounds; got {len(groups)} "
                       f"group(s), {live} with rounds (filter the query down to the two groups to compare)")]
    return _mw_result(groups[0].counts.astype(float), groups[1].counts.astype(float),
                      f"the matching rows per round across {_gname(q['group_by'][0])}"), []


# ---------------------------------------------------------------- words


def _value_text(v: Any) -> str:
    if isinstance(v, list):
        return "[" + ", ".join(_value_text(x) for x in v) + "]"
    if isinstance(v, bool) or v is None:
        return json.dumps(v)
    return str(v)


def _conds_text(conds: list[dict]) -> str:
    parts = []
    for c in conds:
        if c["op"] in ("is_null", "not_null"):
            parts.append(f"{c['col']} {'is null' if c['op'] == 'is_null' else 'is not null'}")
        else:
            parts.append(f"{c['col']} {c['op']} {_value_text(c['value'])}")
    return " and ".join(parts)


def _sub_text(s: dict) -> str:
    """An exists entry in words: "at least 3 players rows where ... (same player as the row)"."""
    lo, hi = s.get("min", 1), s.get("max")
    if hi is None:
        many = ("an" if s["table"][:1] in "aeiou" else "a") if lo == 1 else f"at least {lo}"
    else:
        many = f"exactly {lo}" if lo == hi else f"{lo} to {hi}"
    text = f"{many} {s['table']} row{'' if lo == 1 and hi in (None, 1) else 's'}"
    text += f" where {_conds_text(s['where'])}" if s["where"] else ""
    return text + (f" (same {', '.join(s['same'])} as the row)" if s.get("same") else "")


def _when_text(m: dict) -> str:
    """A rate's outcome in words: its conditions and the rows its round must have or lack."""
    parts = [_conds_text(m["when"])] if m["when"] else []
    parts += [f"the round has {_sub_text(s)}" for s in m.get("when_exists", [])]
    parts += [f"the round has not {_sub_text(s)}" for s in m.get("when_not_exists", [])]
    return " and ".join(parts)


def _filter_text(q: dict) -> str:
    """The rows counted, in words."""
    unit = {"rounds": "rounds", "players": "player rows (one per player per round)",
            "events": "event rows"}.get(q["table"], q["table"] + " rows")
    conds = q["where"] + q["where_round"]
    text = unit + (f" where {_conds_text(conds)}" if conds else "")
    for s, word in [(s, "with") for s in q["exists"]] + [(s, "without") for s in q["not_exists"]]:
        text += f"; only {'rows' if s.get('same') else 'rounds'} {word} {_sub_text(s)}"
    return text


def _groups_text(q: dict) -> str:
    if not q["group_by"]:
        return ""
    flags = [f"\"{g['name']}\" = the round has {_sub_text(g['exists'])}, else \"{flag_rows(g['name'], g.get('else'))[1]}\""
             for g in q["group_by"] if isinstance(g, dict)]
    return f", grouped by {', '.join(_gname(g) for g in q['group_by'])}" + (f" ({'; '.join(flags)})" if flags
                                                                             else "")


def _per_round_text(m: dict, total: int) -> str:
    what = {"distribution": "how many rounds have each count, as a share of the group's rounds",
            "quantiles": f"its quantiles over the rounds (q = {m.get('q')})"}.get(m["stat"], f"its {m['stat']} over "
                                                                                       f"the rounds")
    return (f"; per_round = the matching rows counted in each of the {total} rounds passing the round filters "
            f"(where_round, round.<col> conditions, exists without same), a round without any counting 0; {what}")


def _describe(q: dict, total: int, shared: int = 0) -> str:
    m = q["measure"]
    text = _filter_text(q) + _groups_text(q)
    per_round = q["table"] != "rounds"
    fn = m["fn"]
    if fn == "count":
        text += "; count = rows" + ("; rounds = distinct rounds" if per_round else "")
    elif fn == "rounds":
        text += "; rounds = distinct rounds"
    elif fn == "share":
        text += f"; share = the group's distinct rounds / all {total} matching rounds"
        text += f" ({shared} round(s) are in several groups, so the shares add up past 1)" if shared else ""
    elif fn == "rate":
        text += f"; rate = distinct rounds in the group with a row where {_when_text(m)} / the group's " \
                f"distinct rounds" if per_round else \
            f"; rate = the group's rounds where {_when_text(m)} / the group's rounds"
    elif fn == "per_round":
        text += _per_round_text(m, total)
    else:
        text += f"; {fn} of {m['col']} over the non-null values" + (f" (q = {m['q']})" if fn == "quantiles"
                                                                       else "")
    if fn in ("share", "rate") or (fn == "per_round" and m["stat"] == "distribution"):
        text += f", Wilson {config.CHAT_CI_LEVEL * 100:g}% interval"
    return text


def _null_warnings(facts: Facts, q: dict, mask: np.ndarray,
                   kept: np.ndarray | None = None) -> tuple[list[str], list[str]]:
    """How many rounds each `!=` / `not_in` left out only because their value is null: "plant != A" reads as "B or
    no plant" to a coach, and the engine counts only B. `kept`: the rounds the result covers (default: the rounds
    of the selected rows). The warnings (the model's) and the same facts as the coach's notes."""
    t, keys = q["table"], facts.key_codes[q["table"]]
    kept = np.unique(keys[mask]) if kept is None else kept
    conds, out, notes = q["where"] + q["where_round"], [], []
    for i, c in enumerate(conds):
        if c["op"] not in ("!=", "not_in"):
            continue
        rest = _select(facts, {**q, "where": conds[:i] + conds[i + 1:], "where_round": []})
        left = np.setdiff1d(np.unique(keys[rest & facts.column(t, c["col"]).null]), kept)
        if len(left):
            out.append(f"{len(left)} round{'' if len(left) == 1 else 's'} with no {c['col']} left out (a null "
                       f"never passes {c['op']}; count them with is_null)")
            notes.append(query_words.left_out(len(left), c["col"]))
    return out, notes


def _when_warning(q: dict, groups: list[Group]) -> list[str]:
    """A rate of 0 whose `when` sets a column the filter also sets: likely the two exclude each other (e.g. where
    died == false, when died == true), a 0 by construction rather than a finding."""
    m = q["measure"]
    if m["fn"] != "rate":
        return []
    both = sorted({c["col"] for c in m["when"]} & {c["col"] for c in q["where"] + q["where_round"]})
    if not both or not any(len(g.keys) and not len(g.hit_keys) for g in groups):
        return []
    return [f"the rate's 'when' and the filter both set {', '.join(both)}: the conditions may exclude each other, "
            f"so a rate of 0 can hold by construction; put the outcome only in 'when'"]


def _rests_on(m: dict, g: Group) -> int | None:
    """The rounds a group's number is worked out over: a rate's or a value's own rounds (a value's: those with a
    value), a per_round distribution's group; None for a share or count, which divide by all the result's rounds
    (the total's own warning covers them)."""
    if m["fn"] == "rate" or (m["fn"] == "per_round" and m["stat"] != "distribution"):
        return len(g.keys)
    if m["fn"] == "per_round":
        return g.of
    if m["fn"] in VALUE_FNS:
        return int(g.cells[1])
    return None


def _warnings(q: dict, groups: list[Group], total: int, listed: int) -> tuple[list[str], list[str]]:
    """The model's warnings, and the coach's notes: the same limits in plain words, without the model's how-to."""
    out, notes = _when_warning(q, groups), []
    if total == 0:
        out.append("no rounds match these conditions" + (": no groups" if q["group_by"] else
                                                          ": zero rounds, no rate, share or value"))
    elif total < config.CHAT_FEW_ROUNDS:
        out.append(f"only {total} round(s) match: every interval is wide: no call rests on these rows alone")
    if total < config.CHAT_FEW_ROUNDS:
        notes.append(query_words.few_rounds(total))
    fn = q["measure"]["fn"]
    if q["group_by"] and total >= config.CHAT_FEW_ROUNDS:
        few = [(g.shown, n) for g in groups
               if (n := _rests_on(q["measure"], g)) is not None and n < config.CHAT_FEW_ROUNDS]
        if few:
            out.append(f"groups resting on fewer than {config.CHAT_FEW_ROUNDS} rounds, wide intervals (no call rests on "
                       f"them alone): {', '.join(f'{_label(s)} ({n})' for s, n in few)}")
            notes += query_words.few_rows(few)
    bools = sorted({_gname(q["group_by"][j]) for g in groups for j, v in enumerate(g.values[:len(q["group_by"])])
                    if isinstance(v, bool)})
    if bools:   # render prints no cell of such a row: say so before the answer is written
        out.append(f"{', '.join(bools)} is true / false: rows 'true' / 'false' print no number in the answer; group "
                   f"by an exists flag with a readable name instead (rows '<name>' / 'not <name>')")
    if fn == "share" and not q["group_by"] and total:
        out.append("a share without group_by is 1 by definition; group_by a column, or use measure rate")
    if listed < len(groups):
        out.append(f"{len(groups) - listed} of {len(groups)} rows not listed (limit {q['limit']}); "
                   f"narrow the query or group by fewer values")
        notes.append(query_words.not_listed(listed, len(groups)))
    return out, notes


# ---------------------------------------------------------------- the tools


def _error(result_id: str, msg: str) -> dict:
    return {"id": result_id, "ok": False, "error": msg}


def _group_unit(facts: Facts, table: str, g: str | dict) -> str | None:
    return facts.column(table, g).unit if isinstance(g, str) else None


def _units(facts: Facts, q: dict, mcols: list[str]) -> dict[str, str | None]:
    """Each result column's unit: a group column its own; a value measure's cells (the statistic, its quantiles)
    the measured column's; counts, shares, rates and per_round's counts none."""
    m = q["measure"]
    units = {_gname(g): _group_unit(facts, q["table"], g) for g in q["group_by"]}
    valued = set()
    if m["fn"] in VALUE_FNS:
        valued = {m["fn"]} | {_q_name(x) for x in m.get("q") or []}
    unit = facts.column(q["table"], m["col"]).unit if valued else None
    units.update({c: unit if c in valued else None for c in mcols})
    return units


def run(facts: Facts, spec: dict, result_id: str) -> dict:
    """The `query` tool: checks and runs one query, returns the result of design section 3 (or the error form;
    never raises). Besides the model's `describe` and `warnings`, a result carries the page's `title` and `notes`
    (src/app/chat/query_words.py), which src/app/chat/llm.py keeps from the model."""
    try:
        q = _normalise(facts, spec, QUERY_FIELDS)
        mask = _select(facts, q)
        kept = None
        if q["measure"]["fn"] == "per_round":
            groups, kept = _per_round_groups(facts, q, mask)
            total = len(kept)
        else:
            total = len(np.unique(facts.key_codes[q["table"]][mask]))
            groups = _groups(facts, q, mask)      # ungrouped: one group, also of zero rounds (a row of zeros)
        _show_values(groups)
        mcols = _measure_groups(facts, q, groups, total)
        base = _baseline(facts, q) if total else None
        test, test_warn = (None, [])
        if q["test"]:
            test, test_warn = _test(facts, q, groups, base)
        shown = _order(groups, q["order"])[:q["limit"]]
        warns, notes = _warnings(q, groups, total, len(shown))
        null_warns, null_notes = _null_warnings(facts, q, mask, kept)
        all_row = _all_row(facts, q, groups, total)
        listed = shown + ([all_row] if all_row else [])
        for g in listed if base else []:
            g.cells.append(base.by.get(g.values))
        m = q["measure"]
        unit = facts.column(q["table"], m["col"]).unit if m["fn"] in VALUE_FNS else None
        res = {"id": result_id, "ok": True, "query": q, "title": query_words.title(q, unit),
               "describe": _describe(q, total, _disjoint(groups)) + (_base_text(q, base, bool(all_row)) if base
                                                                     else _no_base_text(q)),
               "measure": q["measure"]["fn"], "total_rounds": total,
               "columns": [_gname(g) for g in q["group_by"]] + mcols + ([BASE_COL] if base else []),
               "units": _units(facts, q, mcols) | ({BASE_COL: _percent_unit()} if base else {}),
               # the row label's columns, as its `rounds` key is built (a distribution's count is one of them)
               "label_cols": len(q["group_by"]) + int(q["measure"]["fn"] == "per_round"
                                                      and q["measure"]["stat"] == "distribution"),
               "rows": [[*g.shown, *(_round(v) for v in g.cells)] for g in listed],
               "rows_total": len(groups) + int(bool(all_row)),
               # the groups' round lists only: the row all's are all of them (no round twice on the page)
               "test": test, "rounds": {_label(g.shown): _keys(facts, g.keys) for g in shown},
               "warnings": warns + null_warns + test_warn, "notes": notes + null_notes}
        if q["measure"]["fn"] == "rate":
            res["rounds_when"] = {_label(g.shown): _keys(facts, g.hit_keys) for g in shown}
        findings.add(res, facts, q, groups, shown, all_row, base, _label)
        return res
    except QueryError as e:
        return _error(result_id, str(e))
    except Exception as e:  # noqa: BLE001 -- the LLM's tool call must get an answer, never a crash
        return _error(result_id, f"internal error while running the query ({type(e).__name__}: {e}); "
                                 f"try a simpler query")


def rounds(facts: Facts, spec: dict, result_id: str) -> dict:
    """The `rounds` tool: the rounds a filter matches, in match order, with their label and a few round columns;
    at most config.CHAT_ROWS_MAX listed (or `limit`), all counted. Its `rounds` map is keyed by each row's own key
    (`rounds[<key>] = [<key>]`), so the page finds a row's round as it finds a group's."""
    try:
        q = _normalise(facts, spec, ROUNDS_FIELDS)
        mask = _select(facts, q)
        codes = np.unique(facts.key_codes[q["table"]][mask])
        shown = codes[:q["limit"]]
        cols = [c for c in ROUNDS_TOOL_COLS if "rounds" in facts.tables and facts.has("rounds", c)]
        rows = []
        for c in shown:
            key, r = facts.keys[int(c)], int(facts.round_row[int(c)])
            label = (facts.index.get(key) or {}).get("label", key)
            vals = [None if r < 0 else facts.column("rounds", col).raw[r] for col in cols]
            rows.append([key, label, *[_round(v) for v in vals]])
        total = len(codes)
        warns = [] if total else ["no round matches these conditions: the list is empty"]
        notes = [] if total else [query_words.few_rounds(0)]
        if len(shown) < total:
            warns.append(f"{total - len(shown)} of {total} rounds not listed (limit {q['limit']})")
            notes.append(query_words.not_listed(len(shown), total, "rounds"))
        null_warns, null_notes = _null_warnings(facts, q, mask)
        # the rounds table's filter already says "rounds where ..."; the others' rows are what the rounds have
        what = _filter_text(q) if q["table"] == "rounds" else "rounds with " + _filter_text(q)
        return {"id": result_id, "ok": True, "query": q, "title": query_words.title(q), "describe": what,
                "measure": "list", "total_rounds": total, "columns": ["key", "label", *cols],
                "units": {"key": None, "label": None, **{c: facts.column("rounds", c).unit for c in cols}},
                "label_cols": 1, "rows": rows,
                "rows_total": total, "test": None, "rounds": {row[0]: [row[0]] for row in rows},
                "warnings": warns + null_warns, "notes": notes + null_notes}
    except QueryError as e:
        return _error(result_id, str(e))
    except Exception as e:  # noqa: BLE001 -- as run()
        return _error(result_id, f"internal error while listing rounds ({type(e).__name__}: {e})")


def schema(facts: Facts) -> dict:
    """The `schema` tool: every table with its doc, row count and columns (type, doc, values, unit)."""
    tables = {}
    for t in facts.tables:
        s = facts.schema[t]
        tables[t] = {"doc": s.get("doc", ""), "n": facts.n[t], "key": s.get("key", ["key"]),
                     "columns": {c: {k: m.get(k) for k in ("type", "doc", "values", "unit")}
                                 for c, m in s["columns"].items()}}
    return {"ok": True, "team": facts.team, "maps": facts.maps, "tables": tables,
            "round_columns": "players and events reach every rounds column as round.<col> (joined on key)",
            "ops": list(OPS), "measures": list(MEASURE_FNS)}


def schema_lookup(facts: Facts, spec: Any) -> dict:
    """The `schema` tool: the named columns' type, unit and every value (the system prompt's schema lists a long
    value list only by its count, and a repeated one by the column it repeats); `rounds.side`, `round.side` or a bare
    `side` (every table that has it). Without columns, each table's column names. The docs are in the prompt, so
    they are not repeated here: the tool result is resent with every later step of the question."""
    names = spec.get("columns") if isinstance(spec, dict) else None
    if not names:
        return {"ok": True, "tables": {t: facts.columns(t) for t in facts.tables},
                "note": "name the columns whose values you need, e.g. {\"columns\": [\"formation\"]}"}
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        return {"ok": False, "error": "columns must be a list of column names, e.g. [\"formation\", \"events.region\"]"}
    found, unknown = {}, []
    for name in names:
        table, _, col = name.rpartition(".")
        table = "rounds" if table + "." == ROUND_PREFIX else table
        hits = [t for t in facts.tables if (not table or t == table) and col in facts.schema[t]["columns"]]
        for t in hits:
            m = facts.schema[t]["columns"][col]
            found[f"{t}.{col}"] = {k: m.get(k) for k in ("type", "unit", "values")}
        if not hits:
            every = sorted({c for t in facts.tables for c in facts.schema[t]["columns"]})
            unknown.append(f"{name}: {query_hints.did_you_mean(col, every) or 'no such column'}".rstrip("; "))
    return {"ok": True, "columns": found, **({"unknown": unknown} if unknown else {})}


def _value_homes(facts: Facts) -> dict[tuple[str, str], tuple[str, str]]:
    """(table, column) -> the column whose value list holds all of its values, the largest such (the first on a tie),
    of the same type, and holding at most 1 / config.CHAT_SCHEMA_AMONG_SHARE times as many (a gun list is not sent
    to the weapons-and-grenades one); the column itself when none is larger. The player columns then share one list,
    players.player."""
    lists = [(t, c, m.get("type"), set(map(str, m["values"]))) for t in facts.tables
             for c, m in facts.schema[t]["columns"].items() if m.get("values") is not None]
    homes = {}
    for t, c, typ, vals in lists:
        best = max((x for x in lists if x[2] == typ and vals <= x[3]
                    and len(vals) >= config.CHAT_SCHEMA_AMONG_SHARE * len(x[3])), key=lambda x: len(x[3]))
        homes[(t, c)] = (best[0], best[1])
    return homes


def schema_text(facts: Facts, max_chars: int | None = None) -> str:
    """The schema as compact text for the system prompt: one line per table and per column. A categorical column's
    values are listed when they fit in `max_chars` (config.CHAT_SCHEMA_VALUES_CHARS by default); a longer list
    prints its count (the `schema` tool lists it, and a refused value gets the closest ones), and a list that
    another column's holds whole names that column ("as" the same list, "among" a larger one) when that is shorter.
    The prompt is read by every model call, so each line costs on every step."""
    max_chars = config.CHAT_SCHEMA_VALUES_CHARS if max_chars is None else max_chars
    homes = _value_homes(facts)
    lines = [(f"Team {facts.team}; maps: {', '.join(facts.maps) or '-'}. Every table has key "
              f"(\"<demo stem>:<round>\"); players and events reach the rounds columns as round.<col>. A long "
              f"value list is given by its count: the schema tool lists it.")]
    said: dict[str, str] = {}
    for t in facts.tables:
        s = facts.schema[t]
        lines.append(f"\n{t} ({facts.n[t]} rows): {s.get('doc', '')}")
        for c, m in s["columns"].items():
            typ = m.get("type", "str") + (f", {m['unit']}" if m.get("unit") else "")
            vals = m.get("values")
            vtxt = ""
            if vals is not None:
                text, home = _values_text(vals), homes[(t, c)]
                same = set(map(str, vals)) == set(map(str, facts.schema[home[0]]["columns"][home[1]]["values"]))
                ref = f"{'as' if same else 'among'} {home[1] if home[0] == t else '.'.join(home)}"
                if home != (t, c) and len(ref) < min(len(text), max_chars + 1):
                    vtxt = f" values: {ref}"
                elif len(text) > max_chars:
                    vtxt = f" values: {len(vals)} (schema tool)"
                else:
                    vtxt = " values: " + text
            lines.append(f"  {c} [{typ}] {_said_once(said, t, c, m.get('doc', '')).rstrip('.')}.{vtxt}")
    return "\n".join(lines)


# the per-map list of a formation column's area groups (src/app/compute/facts.py writes it into each such doc)
_AREAS_TAIL = re.compile(r"\s*(?:Areas by group, per map\.|The \w+ group's areas, per map:)\s.*$", re.DOTALL)


def _said_once(said: dict[str, str], table: str, col: str, doc: str) -> str:
    """A column's doc as the schema text prints it, each long text once: a doc an earlier table's column of the
    same name has is "as <table>.<col>", and the per-map list of the area groups, repeated by every formation
    column, stands in full only on the first one that lists them all (`said`: what is printed, by text)."""
    if doc in said and said[doc].split(".")[-1] == col:
        return f"as {said[doc]}"
    said.setdefault(doc, f"{table}.{col}")
    tail = _AREAS_TAIL.search(doc)
    if tail is None:
        return doc
    if "areas" not in said:
        if not tail.group(0).lstrip().startswith("Areas by group"):
            return doc
        said["areas"] = col
        return doc
    return f"{doc[:tail.start()]} Areas by group as {said['areas']}"


def _condition_schema() -> dict:
    return {"type": "object", "required": ["col", "op"], "additionalProperties": False,
            "properties": {"col": {"type": "string", "description": "a column of the table, or round.<col>"},
                           "op": {"type": "string", "enum": list(OPS)},
                           "value": {"description": "a value of the column's type (a list for in / not_in); "
                                                    "omitted for is_null / not_null"}}}


def _sub_schema() -> dict:
    return {"type": "object", "required": ["table"], "additionalProperties": False,
            "properties": {"table": {"type": "string", "enum": list(TABLES)},
                           "where": {"type": "array", "items": _condition_schema()},
                           "min": {"type": "integer", "minimum": 0,
                                   "description": "at least this many such rows in the round (default 1)"},
                           "max": {"type": "integer", "minimum": 0, "description": "at most this many"},
                           "same": {"type": "array", "items": {"type": "string"},
                                    "description": "columns the other row must share with the filtered row, e.g. "
                                                   "[\"player\"]: the same player in that round"}}}


def _filter_props() -> dict:
    conds = {"type": "array", "items": _condition_schema()}
    sub = {"type": "array", "items": _sub_schema()}
    return {"table": {"type": "string", "enum": list(TABLES)},
            "where": dict(conds, description="conditions on the table's rows, all ANDed; a value is a constant, "
                                             "never another column (use the derived columns, e.g. score_diff)"),
            "where_round": dict(conds, description="conditions on the row's round (rounds columns, without the "
                                                   "round. prefix)"),
            "exists": dict(sub, description="keep rows whose ROUND has min..max rows of that table matching its "
                                            "where, e.g. rounds with 3+ P250s: [{\"table\": \"players\", "
                                            "\"where\": [{\"col\": \"secondary\", \"op\": \"==\", \"value\": "
                                            "\"P250\"}], \"min\": 3}]; with same, rows of the same player"),
            "not_exists": dict(sub, description="keep rows whose ROUND has no such rows (with min / max: not that "
                                                "many)"),
            "limit": {"type": "integer", "minimum": 1, "maximum": config.CHAT_ROWS_MAX}}


def _measure_schema() -> dict:
    subs = {"type": "array", "items": _sub_schema()}
    return {"type": "object", "required": ["fn"], "additionalProperties": False,
            "properties": {
                "fn": {"type": "string", "enum": list(MEASURE_FNS)},
                "when": {"type": "array", "items": _condition_schema(),
                         "description": "rate only: the outcome conditions"},
                "when_exists": dict(subs, description="rate only: the outcome is that the round has such rows, "
                                                      "e.g. CT full buys with an AWP: [{\"table\": \"players\", "
                                                      "\"where\": [{\"col\": \"primary\", \"op\": \"==\", "
                                                      "\"value\": \"AWP\"}]}]"),
                "when_not_exists": dict(subs, description="rate only: the outcome is that the round lacks such rows"),
                "col": {"type": "string", "description": "the numeric column (value measures)"},
                "stat": {"type": "string", "enum": list(PER_ROUND_STATS),
                         "description": "per_round only: the statistic over the rounds' counts (distribution: "
                                        "rounds per count), e.g. smokes per T round: {\"fn\": \"per_round\", "
                                        "\"stat\": \"mean\"}"},
                "q": {"type": "array", "items": {"type": "number", "minimum": 0, "maximum": 1}}}}


def _group_schema() -> dict:
    flag = {"type": "object", "required": ["exists", "name"], "additionalProperties": False,
            "properties": {"exists": _sub_schema(), "name": {"type": "string"},
                           "else": {"type": "string", "description": "the other row's name (default \"not <name>\")"}}}
    return {"type": "array", "items": {"anyOf": [{"type": "string"}, flag]}, "maxItems": 2,
            "description": "0 to 2 columns (round.<col> allowed; null is its own group) or exists flags with a "
                           "short readable name (rows \"<name>\" and \"not <name>\", or the `else` name), e.g. "
                           "lurk rounds vs not: "
                           "{\"exists\": {\"table\": \"events\", \"where\": [{\"col\": \"kind\", \"op\": \"==\", "
                           "\"value\": \"lurk\"}]}, \"name\": \"lurk\"}; a column of the query's own table works too "
                           "(rounds: {\"exists\": {\"table\": \"rounds\", \"where\": [{\"col\": \"prev_won\", "
                           "\"op\": \"==\", \"value\": true}]}, \"name\": \"after a win\"})"}


QUERY_DOC = (
    "Count over the team's facts. Filter rows of one table (rounds, players: one per player per round, events), "
    "optionally group by up to 2 columns or exists flags, and measure: count (rows), rounds (distinct rounds), share "
    "(each group's rounds / all matching rounds; grouped by two columns it is a JOINT share, each pair's rounds over "
    "ALL matching rounds, not within the first column's group: for \"within group X, how often Y\" use rate grouped "
    "by X with when on Y), rate (P(outcome | filter) per group; the outcome is when and / or "
    "when_exists / when_not_exists), mean / median / min / max / sum / quantiles of a numeric column, per_round "
    "(players / events: matching rows per round, rounds with none count 0; stat mean, median, max, quantiles or "
    "distribution; a round filter such as the side goes in where_round: in where it only drops rows, and the other "
    "side's rounds stay in as zeros). Shares and rates always count DISTINCT ROUNDS, also on players and events, and "
    "carry a Wilson interval. Baseline: a rate, or a grouped share, whose filter holds a condition beyond the scope "
    "(round filters on {scope}, and key: a list of rounds is the population itself, so key in [...] alone gives no "
    "base) also returns the column base, the same measure over the scope without the condition (describe names it; "
    "on players / events with only row filters, over the scope's rounds), and a rate "
    "grouped by one column whose groups share no round the row all, every group together: cite {rN|all|rate} "
    "against {rN|all|base}. test on an ungrouped rate: Fisher of the filter's rounds against the rest of the scope. "
    "Ops: " + ", ".join(OPS) + " (contains for list columns; nulls match only is_null, also under != and "
    "not_in). Categorical values must be among the schema's values. No OR (use in for one column) and no column "
    "against column (use the derived columns). Example, which site the team plants when one of them buys a P250: "
    "{\"table\": \"players\", \"where\": [{\"col\": \"team\", \"op\": \"==\", \"value\": \"us\"}, {\"col\": "
    "\"secondary\", \"op\": \"==\", \"value\": \"p250\"}], \"where_round\": [{\"col\": \"side\", \"op\": \"==\", "
    "\"value\": \"T\"}], \"group_by\": [\"round.plant\"], \"measure\": {\"fn\": \"share\"}}. Cite the result's id "
    "for every number you use.")


def tool_specs() -> list[dict]:
    """The Anthropic tool definitions of `schema`, `query` and `rounds` (the loop adds `answer`)."""
    props = _filter_props() | {
        "group_by": _group_schema(),
        "measure": _measure_schema(),
        "test": {"type": "boolean", "description": "compare the groups: rate by one column (Fisher on 2 groups, "
                                                   "else chi-square) or ungrouped (the filter's rounds against "
                                                   "the rest of its scope), share by two columns (independence), "
                                                   "mean/median/quantiles or per_round mean/median/quantiles of 2 "
                                                   "groups (Mann-Whitney)"},
        "order": {"type": "string", "enum": list(ORDERS),
                  "description": "sort rows by the measure (desc/asc) or by group value; default desc for "
                                 "counts, shares and rates, group for value measures and per_round"}}
    rounds_doc = (
        "List the rounds a filter matches (match order) with key, label, side, buy, won, plant and opponent, for "
        "'show me those rounds'. Same filter fields as query. Example, the eco rounds they won: {\"table\": "
        "\"rounds\", \"where\": [{\"col\": \"buy\", \"op\": \"==\", \"value\": \"eco\"}, {\"col\": \"won\", "
        "\"op\": \"==\", \"value\": true}]}.")
    schema_doc = ("Every value of the columns you name (the prompt's schema gives a long value list only by its "
                  "count), with type and unit; \"table.col\" for one table. Example input: {\"columns\": "
                  "[\"formation\", \"events.region\"]}.")
    return [
        {"name": "schema", "description": schema_doc,
         "input_schema": {"type": "object", "additionalProperties": False,
                          "properties": {"columns": {"type": "array", "items": {"type": "string"},
                                                     "description": "column names, e.g. player or events.region"}}}},
        {"name": "query", "description": QUERY_DOC.replace("{scope}", ", ".join(config.CHAT_BASE_SCOPE)),
         "input_schema": {"type": "object", "required": ["table"], "additionalProperties": False,
                          "properties": props}},
        {"name": "rounds", "description": rounds_doc,
         "input_schema": {"type": "object", "required": ["table"], "additionalProperties": False,
                          "properties": _filter_props()}},
    ]
