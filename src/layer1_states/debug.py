"""Uniform debug payload that every macrostate attaches to the logs it emits.

The replay UI renders this schema generically, so a new algorithm needs ZERO UI code:
build the rows here, decide pass/fail from them, attach `debug=build(...)` to the log.

    log["debug"] = {
        "state":    "LURKING",            # algorithm that produced the log (not the label)
        "ok":       True,                 # did the segment qualify
        "verdict":  "Lurker",             # short badge text
        "sections": [{"title": ..., "rows": [row, ...], "compact"?: true}],   # fixed for the segment
        "live":     [{"t": 12.0, "rows": [row, ...]}],      # optional ~1 Hz series, UI shows nearest
    }

    row (check) = {"label", "value", "op", "limit", "unit", "ok", "param"?}   -> tick / cross
    row (fact)  = {"label", "value", "unit"}                                  -> no mark

`ok` on a check is computed from the raw values, never from rounded ones, and is the same
boolean the algorithm uses to decide, so the panel can never disagree with the result.
"""
from __future__ import annotations

import operator

import numpy as np

_OPS = {">=": operator.ge, ">": operator.gt, "<=": operator.le, "<": operator.lt, "==": operator.eq}


def _num(v):
    """JSON-safe scalar: numpy -> python, floats rounded to 1 decimal."""
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return round(float(v), 1)
    return v


def check(label: str, value, op: str, limit, *, unit: str = "", param: str | None = None,
          via: tuple[str, ...] = (), ok: bool | None = None) -> dict:
    """A pass/fail criterion: `value <op> limit`.

    `op` is one of >= > <= < ==, or free text (e.g. "target") when `ok` is supplied because the
    comparison is not numeric. `param` is the config constant that IS `limit` (a test asserts they are
    equal), so the Debug panel can jump to its slider. `via` lists constants the row depends on without
    being its limit (counts, time windows, on/off switches).
    """
    if ok is None:
        ok = _OPS[op](value, limit)
    row = {"label": label, "value": _num(value), "op": op, "limit": _num(limit), "unit": unit, "ok": bool(ok)}
    if param:
        row["param"] = param
    if via:
        row["via"] = list(via)
    return row


def yes_no(label: str, happened: bool) -> dict:
    """A boolean criterion that is met when `happened` is true."""
    return check(label, "yes" if happened else "no", "==", "yes", ok=happened)


def fact(label: str, value, *, unit: str = "") -> dict:
    """A context value shown without a pass/fail mark."""
    return {"label": label, "value": _num(value), "unit": unit}


def section(title: str, *rows: dict, compact: bool = False) -> dict:
    """A titled group of rows. `compact` renders the facts as one inline line (low-value context)."""
    sec = {"title": title, "rows": list(rows)}
    if compact:
        sec["compact"] = True
    return sec


def live(t: float, *rows: dict) -> dict:
    return {"t": round(float(t), 2), "rows": list(rows)}


def build(state: str, ok: bool, verdict: str, sections: list[dict] | None = None,
          live_rows: list[dict] | None = None) -> dict:
    return {"state": state, "ok": bool(ok), "verdict": verdict,
            "sections": sections or [], "live": live_rows or []}
