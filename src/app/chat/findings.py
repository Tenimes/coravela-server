"""The engine's reading of a rate or a share against its baseline (designs/chat_design.md section 3c): which rows
really stand off their own base, which sit at it, and what in the rounds could explain a gap. The engine concludes,
the narrator tells: it never decides on its own that a number is a lead.

    add(res, facts, q, groups, shown, all_row, base, label)
        A query result (query.run) of a rate or share with a `base` column, or a grouped rate with the row `all`
        (then each group's reference is that row: the other groups together), gains:
          - column p_row (before `base`): the row's own test, Fisher exact on the row's rounds against the rest of
            its reference's rounds (a rate: outcome / not; a share: in the group / not), Benjamini-Hochberg adjusted
            over the rows tested. The result's `test` is a joint test of the groups, never one row's.
          - `lead` {rows, words}: the rows off their reference beyond luck (p_row < CHAT_FINDING_P and a gap of
            CHAT_FINDING_GAP or more), largest gap first, each with its words (above / below baseline) and the
            references that tell it; `words` says it in a sentence, also when no row leads.
          - `at_base`: the rows within CHAT_FINDING_GAP of their reference (never a lead or a tendency);
            `unclear`: the rows off it by the gap or more but within luck, and the rows on fewer than
            CHAT_FEW_ROUNDS rounds whatever their gap.
          - warnings: the buy mix (the share of eco / force / half buys of the result's rounds against the base's;
            a rate then gains rounds_full, rate_full and base_full: each row on full buys only) and a dominant
            opponent or match (more than half of the result's or a lead row's rounds, well above its share of the
            base's).
    dominant(counts, total, what, base, base_total, kind)
        The "dominant opponent" warning, shared with the analyst tools (analyst_tools.py).

Duck-typed on the query engine's groups (`values`, `shown`, `keys`, `hit_keys`, `sort`) and its baseline (`by`,
`groups`, `whole`): query.py imports this module, never the reverse."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

from src import config
from src.app.chat import stats
from src.layer2_round.stats import bh_qvalues

P_COL = "p_row"
FULL_COLS = ("rounds_full", "rate_full", "base_full")
FULL_PCT = FULL_COLS[1:]                 # printed as percents
ABOVE, BELOW = "above baseline", "below baseline"
_BUY_WORDS = {"buy": "their own buy", "opp_buy": "the opponents' buy"}
_HABIT = {"opponent": "against everyone", "match": "in every match"}


@dataclass
class _Row:
    """One listed row against its reference: the cells it is read by and its 2x2 table (row; rest)."""
    group: Any
    ref: Any
    written: str
    value: float | None
    base: float | None
    table: list[list[int]] | None
    p: float | None = None


def add(res: dict, facts: Any, q: dict, groups: list, shown: list, all_row: Any, base: Any,
        label: Callable[[tuple], str]) -> None:
    """The findings of a rate / share result `res` (see the module doc), in place; nothing for any other result."""
    fn = q["measure"]["fn"]
    pairs = _pairs(fn, shown, all_row, base)
    if not pairs:
        return
    cond = _union(groups)
    rows = [_row(fn, g, ref, cond, base, label) for g, ref in pairs]
    tested = [r for r in rows if r.table is not None]
    for r, qv in zip(tested, bh_qvalues([stats.fisher_2x2(r.table) for r in tested])):
        r.p = round(float(qv), config.CHAT_ROUND_DIGITS)
    listed = shown + ([all_row] if all_row else [])
    _insert(res, listed, {P_COL: None}, {id(r.group): [r.p] for r in rows})
    lead, at_base, unclear = _classify(rows)
    rid = res["id"]
    res["lead"] = {"rows": [_lead_entry(rid, fn, r, base is not None) for r in lead],
                   "words": _lead_words(lead, at_base, unclear)}
    res["at_base"] = [r.written for r in at_base]
    res["unclear"] = [{"row": r.written, "words": _unclear_words(r)} for r in unclear]
    res["describe"] += _describe(len(tested), base is not None)
    if isinstance(res.get("test"), dict) and q["group_by"]:
        res["test"]["note"] += f"; a joint test of the groups, no row's own p (that is {P_COL})"
    if base is not None:
        scope, asked = np.asarray(base.whole.keys), _asked(q)
        res["warnings"] += _buy_mix(res, facts, fn, (listed, rows), (cond, scope), asked)
        res["warnings"] += _dominance(facts, (cond, scope), lead, asked)


def _pairs(fn: str, shown: list, all_row: Any, base: Any) -> list[tuple[Any, Any]]:
    """Each listed row with its reference group: the base's group of the same values (the row all: the base's
    whole); without a base, a grouped rate's groups against the row all."""
    if fn not in ("rate", "share"):
        return []
    if base is not None:
        listed = shown + ([all_row] if all_row else [])
        return [(g, base.groups[g.values]) for g in listed if g.values in base.groups]
    if fn == "rate" and all_row is not None:
        return [(g, all_row) for g in shown]
    return []


def _union(groups: list) -> np.ndarray:
    return np.unique(np.concatenate([np.asarray(g.keys) for g in groups])) if groups else np.array([], dtype=int)


def _row(fn: str, g: Any, ref: Any, cond: np.ndarray, base: Any, label: Callable) -> _Row:
    """A rate row: its rounds (outcome, not) against the reference's other rounds; a share row: the result's rounds
    (in the group, not) against the base's rounds outside the result."""
    keys = np.asarray(g.keys)
    if fn == "rate":
        rest = np.setdiff1d(ref.keys, keys)
        hit = len(np.intersect1d(ref.hit_keys, rest))
        table = [[len(g.hit_keys), len(keys) - len(g.hit_keys)], [hit, len(rest) - hit]]
        ref_value = base.by.get(g.values) if base is not None else ref.sort
    else:
        rest = np.setdiff1d(base.whole.keys, cond)
        inside = len(np.intersect1d(ref.keys, rest))
        table = [[len(keys), len(cond) - len(keys)], [inside, len(rest) - inside]]
        ref_value = base.by.get(g.values)
    value = _rounded(g.sort)
    ok = value is not None and ref_value is not None and len(keys) > 0
    return _Row(g, ref, label(g.shown).replace(" | ", " & "), value, _rounded(ref_value), table if ok else None)


def _rounded(v: Any) -> float | None:
    return None if v is None else round(float(v), config.CHAT_ROUND_DIGITS)


def _insert(res: dict, listed: list, units: dict[str, str | None], by: dict[int, list]) -> None:
    """New columns (`units`: name -> unit, in order) into the result before `base` (it stays last), else last; each
    listed row's cells from `by` (its group's id -> the cells), null where it has none."""
    cols = res["columns"]
    at = cols.index(_base_col()) if _base_col() in cols else len(cols)
    cols[at:at] = list(units)
    res["units"] |= units
    for cells, g in zip(res["rows"], listed):
        cells[at:at] = by.get(id(g), [None] * len(units))


def _percent() -> str:
    from src.app.chat import render     # render imports this module: its percent unit read late
    return render.PERCENT


def _base_col() -> str:
    from src.app.chat import query      # query imports this module: its column name read late
    return query.BASE_COL


def _classify(rows: list[_Row]) -> tuple[list[_Row], list[_Row], list[_Row]]:
    """Leads (beyond luck and the gap), largest gap first; rows at their base; rows off it but within luck."""
    lead, at_base, unclear = [], [], []
    for r in rows:
        if r.value is None or r.base is None:
            continue
        gap = round(abs(r.value - r.base), config.CHAT_ROUND_DIGITS)     # 0.5 against 0.6 is a gap of 0.1
        if r.table is not None and sum(r.table[0]) < config.CHAT_FEW_ROUNDS:   # a handful of rounds reads nothing
            unclear.append(r)
        elif gap < config.CHAT_FINDING_GAP:
            at_base.append(r)
        elif r.p is not None and r.p < config.CHAT_FINDING_P:
            lead.append(r)
        else:
            unclear.append(r)
    lead.sort(key=lambda r: -abs(r.value - r.base))
    return lead, at_base, unclear


def _side(r: _Row) -> str:
    return ABOVE if r.value > r.base else BELOW


def _unclear_words(r: _Row) -> str:
    """Too few rounds to read at all (whatever its gap or p), or off its base within luck."""
    if r.table is not None and sum(r.table[0]) < config.CHAT_FEW_ROUNDS:
        return f"{_side(r)}, too few rounds to read"
    return _side(r) + ", within luck"


def _lead_entry(rid: str, fn: str, r: _Row, has_base: bool) -> dict:
    w = r.written
    ref = f"{{{rid}|{w}|base}}" if has_base else f"{{{rid}|all|rate}}"
    refs = ([f"{{{rid}|{w}|k_of_n}}"] if fn == "rate" else []) + [f"{{{rid}|{w}|{fn}}}", ref, f"{{{rid}|{w}|{P_COL}}}"]
    return {"row": w, "words": _side(r), "refs": refs}


def _lead_words(lead: list[_Row], at_base: list[_Row], unclear: list[_Row]) -> str:
    """The reading in a sentence: what leads, what sits at its base, what is off it within luck."""
    gap, p = f"{config.CHAT_FINDING_GAP * 100:g} points", f"{config.CHAT_FINDING_P:g}"
    if lead:
        text = "Off their baseline beyond luck: " + "; ".join(f"{r.written} ({_side(r)})" for r in lead) + "."
    else:
        text = (f"No row stands off its baseline beyond luck (p_row under {p} with a gap of {gap} or more): nothing "
                f"here sets these rounds apart from their usual.")
    if at_base:
        text += (f" At their baseline (within {gap}; never a lead or a tendency): "
                 + ", ".join(r.written for r in at_base) + ".")
    if unclear:
        text += (" Off their baseline but within luck (too few rounds to call): "
                 + "; ".join(f"{r.written} ({_unclear_words(r)})" for r in unclear) + ".")
    return text


def _describe(n: int, has_base: bool) -> str:
    ref = "its base" if has_base else "row all (the other groups together)"
    return (f"; {P_COL} = the row's own test against {ref}: Fisher exact on the row's rounds against the rest of the "
            f"reference's, Benjamini-Hochberg adjusted over the {n} row(s) tested (cite it for one row; the result's "
            f"test p is never one row's); lead / at_base / unclear = the engine's reading of each row against "
            f"{ref}")


# ---------------------------------------------------------------- confounds


def _per_key(facts: Any, col: str) -> np.ndarray:
    """A rounds-table column's value for every round code (None where the round has no row)."""
    rr = facts.round_row
    out = np.empty(len(rr), dtype=object)
    out[:] = None
    ok = rr >= 0
    out[ok] = facts.column("rounds", col).raw[rr[ok]]
    return out


def _round_cols(facts: Any, cols: tuple, asked: set[str]) -> list[str]:
    """The round columns of `cols` the facts have and the query neither filters nor groups on (there the mix is
    the question itself)."""
    return [c for c in cols if c not in asked and "rounds" in facts.tables and facts.has("rounds", c)]


def _asked(q: dict) -> set[str]:
    """The round columns the query filters or groups on, by their rounds-table names."""
    return {c["col"].removeprefix("round.") for c in q["where"] + q["where_round"]} \
        | {g.removeprefix("round.") for g in q["group_by"] if isinstance(g, str)}


def _buy_mix(res: dict, facts: Any, fn: str, read: tuple[list, list[_Row]], rounds: tuple[np.ndarray, np.ndarray],
             asked: set[str]) -> list[str]:
    """The warning for each buy column whose weak-buy share differs between the result's rounds and the base's; a
    rate gains each row's numbers on full buys only (every such column full). `read`: the listed groups and their
    rows; `rounds`: the result's rounds and the base's."""
    cond, scope = rounds
    if not len(cond) or not len(scope):
        return []
    off, out = [], []
    for col in _round_cols(facts, config.CHAT_FINDING_BUY_COLS, asked):
        vals = _per_key(facts, col)
        weak = np.isin(vals, list(config.CHAT_FINDING_WEAK_BUYS))
        a, b = int(weak[cond].sum()), int(weak[scope].sum())
        if abs(a / len(cond) - b / len(scope)) >= config.CHAT_FINDING_MIX_GAP:
            off.append(col)
            out.append(f"buy mix ({_BUY_WORDS.get(col, col)}): {a} of these {len(cond)} rounds are "
                       f"{'/'.join(config.CHAT_FINDING_WEAK_BUYS)} buys against {b} of the base's {len(scope)}, so a "
                       f"gap from base is partly the buys")
    if not off:
        return []
    full = np.ones(len(facts.round_row), dtype=bool)
    for col in off:
        full &= _per_key(facts, col) == config.CHAT_FINDING_FULL_BUY
    n_full = int(full[cond].sum())
    how = " and ".join(off) + f" == {config.CHAT_FINDING_FULL_BUY}"
    if fn == "rate" and n_full:
        _full_columns(res, *read, full)
        out.append(f"name the buy mix; on full buys only ({how}): columns {', '.join(FULL_COLS)}")
    elif fn == "rate":
        out.append(f"name the buy mix: none of these rounds has {how}, so no like-for-like rate")
    else:
        out.append(f"name the buy mix; to compare like with like, run it again with {how}")
    return out


def _full_columns(res: dict, listed: list, rows: list[_Row], full: np.ndarray) -> None:
    """rounds_full, rate_full and base_full on every listed row (null where it has no full-buy round or no
    reference)."""
    by = {}
    for r in rows:
        keys = np.asarray(r.group.keys)
        n, k = int(full[keys].sum()), int(full[np.asarray(r.group.hit_keys)].sum())
        rk = np.asarray(r.ref.keys)
        bn, bk = int(full[rk].sum()), int(full[np.asarray(r.ref.hit_keys)].sum())
        by[id(r.group)] = [n, _rounded(k / n) if n else None, _rounded(bk / bn) if bn else None]
    _insert(res, listed, {FULL_COLS[0]: None} | {c: _percent() for c in FULL_PCT}, by)


def _dominance(facts: Any, rounds: tuple[np.ndarray, np.ndarray], lead: list[_Row], asked: set[str]) -> list[str]:
    """A dominant opponent or match among the result's rounds or a lead row's, well above its share of the base's
    (`rounds`: the result's and the base's)."""
    cond, scope = rounds
    out = []
    for col in _round_cols(facts, config.CHAT_FINDING_DOMINANT_COLS, asked):
        vals = _per_key(facts, col)
        in_base = Counter(vals[scope])
        sets = [(cond, "rounds of this result")] + [(np.asarray(r.group.keys), f"rounds of row {r.written}")
                                                    for r in lead]
        for keys, what in sets:
            counts = Counter(vals[keys])
            w = dominant(counts, len(keys), what, in_base.get, len(scope), col)
            top = max(counts, key=lambda v: (counts[v], str(v))) if counts else None
            if w and counts[top] / len(keys) - in_base.get(top, 0) / len(scope) >= config.CHAT_FINDING_MIX_GAP:
                out.append(w)
    return out


def dominant(counts: dict, total: int, what: str, base: Any = None, base_total: int = 0,
             kind: str = "opponent") -> str | None:
    """The warning when more than half of a result's `what` (rows, round keys) come from one opponent (`kind`: or
    one match) and there are at least CHAT_SIMILAR_DOMINANT_MIN of them: the result then mostly tells that
    opponent's games. `base(opponent)` with `base_total`: that opponent's share of everything searched, so the
    narrator sees whether it is only the data's own weight."""
    if total < config.CHAT_SIMILAR_DOMINANT_MIN or not counts:
        return None
    opp, n = max(counts.items(), key=lambda x: (x[1], str(x[0])))
    if opp is None or 2 * n <= total:
        return None
    of = ""
    if base is not None and base_total:
        of = f" (they are {base(opp) or 0} of the {base_total} rounds searched)"
    return (f"dominant {kind}: {n} of the {total} {what} come from {opp}{of}; say so, and do not read it as the "
            f"team's habit {_HABIT.get(kind, 'everywhere')}.")
