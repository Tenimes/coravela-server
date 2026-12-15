"""What the other side can know before the buy -> what the team buys: a small table, checked on matches left out.

A situation is what the other side reads before the buy (economy_ledger.py): the money it can estimate, in bands of
a full buy (`band`: poor, part, near, full, or last: the half's last round), and last round's result. The table answers
each situation with the buy the team made most often in it; a cell with fewer than APP_ECON_CELL_MIN rounds hands the
question to a coarser one (the money alone, then the team's usual buy):

    (band, last round won)  ->  (band)  ->  (the usual buy)

Chosen over the full / save / broken option and over adding the moment of the half or last round's buy: on 10 FUT
demos, both teams and sides, one match left out at a time, it called the most buys (config.APP_ECON_BANDS).
The table is learned on every map of the side together (`pool`: one map has too few matches for its cells, which
then fall back to the usual buy, a full buy, and miss the ecos; the money reads the same on every map).
It is checked one match at a time: fitted on the other matches, read on that one (`held`), against the plain guess of
the usual buy fitted the same way (`base`) and the money alone (`money`). Pistol rounds are left out (everyone knows
that buy). `expected` is the same table fitted on the other teams: what a team usually does there."""
from __future__ import annotations

from collections import Counter

from src import config
from src.app.compute.economy_ledger import BUYS

LEVELS = (("band", "prev_won"), ("band",), ())
ORDER = {b: i for i, b in enumerate(BUYS)}


def usable(rows: list[dict]) -> list[dict]:
    """The rounds a prediction is made for: not a pistol round, with an estimate (a round missing before it has none)."""
    return [r for r in rows if not r["pistol"] and r.get("option_est") is not None]


def features(r: dict) -> dict:
    prev = r.get("prev") or {}
    return {"band": r["band"], "prev_won": prev.get("won")}


def cell_key(r: dict, level: tuple[str, ...]) -> tuple:
    f = features(r)
    return tuple(f[k] for k in level)


def majority(counts: Counter) -> str | None:
    """The buy made most often; a tie goes to the cheaper buy (the order of BUYS)."""
    if not counts:
        return None
    return min(counts, key=lambda b: (-counts[b], ORDER.get(b, 99)))


def fit(rows: list[dict], levels=LEVELS) -> dict:
    """{level index: {cell: Counter of buys}} over the rounds."""
    table: dict[int, dict[tuple, Counter]] = {i: {} for i in range(len(levels))}
    for r in rows:
        for i, level in enumerate(levels):
            table[i].setdefault(cell_key(r, level), Counter())[r["buy"]] += 1
    return table


def predict(table: dict, r: dict, levels=LEVELS) -> tuple[str | None, int]:
    """(the buy the table answers for round r, the level that answered)."""
    for i, level in enumerate(levels):
        cell = table[i].get(cell_key(r, level))
        if cell and (sum(cell.values()) >= config.APP_ECON_CELL_MIN or i == len(levels) - 1):
            return majority(cell), i
    return None, len(levels) - 1


def left_out(rows: list[dict], levels=LEVELS, pool: list[dict] | None = None) -> list[tuple[dict, str | None]]:
    """Each round with the table's answer fitted on the other matches of `pool` (default: `rows`), one match left out
    at a time."""
    pool = rows if pool is None else pool
    out = []
    for demo in sorted({r["demo"] for r in rows}):
        train = [r for r in pool if r["demo"] != demo]
        table = fit(train, levels)
        out += [(r, predict(table, r, levels)[0]) for r in rows if r["demo"] == demo]
    return out


def score(pairs: list[tuple[dict, str | None]]) -> dict:
    k = sum(p == r["buy"] for r, p in pairs)
    return {"k": k, "n": len(pairs), "share": round(k / len(pairs), 3) if pairs else None}


def check(rows: list[dict], pool: list[dict] | None = None) -> dict:
    """The table, the money alone and the usual buy, each fitted on `pool` (every map of the side; default `rows`) and
    read on `rows` with the round's match left out; per buy, how many of the team's buys of that kind the table called
    and how often its call of that kind was right; every round's answer."""
    rows = usable(rows)
    pool = rows if pool is None else usable(pool)
    table = left_out(rows, pool=pool)
    money = left_out(rows, (("band",), ()), pool)
    base = left_out(rows, ((),), pool)
    by_buy = {}
    for b in BUYS[1:]:
        made = [(r, p) for r, p in table if r["buy"] == b]
        called = [(r, p) for r, p in table if p == b]
        if made or called:
            by_buy[b] = {"made": score(made), "called": {"k": sum(r["buy"] == b for r, _ in called), "n": len(called)}}
    not_full = [(r, p) for r, p in table if r["buy"] != "full"]
    return {"held": score(table), "money": score(money), "base": score(base), "not_full": score(not_full),
            "base_not_full": score([(r, p) for r, p in base if r["buy"] != "full"]),
            "matches": len({r["demo"] for r in rows}), "by_buy": by_buy,
            "calls": {r["key"]: p for r, p in table}}


def cells(rows: list[dict], others: list[dict]) -> list[dict]:
    """The table fitted on every match, as rows to read: each situation (money band and last round's result), the
    team's buys and the other teams' in the same situation."""
    rows, others = usable(rows), usable(others)
    out = []
    for level in LEVELS[:1]:
        team, field = fit(rows, (level,))[0], fit(others, (level,))[0]
        for key in sorted(team, key=lambda k: -sum(team[k].values())):
            n = sum(team[key].values())
            if n < config.APP_ECON_CELL_MIN:
                continue
            f = field.get(key, Counter())
            out.append({"when": dict(zip(level, key)), "n": n, "buys": dict(team[key]), "call": majority(team[key]),
                        "others": dict(f), "others_call": majority(f),
                        "keys": [r["key"] for r in rows if cell_key(r, level) == key],
                        "others_keys": [r["key"] for r in others if cell_key(r, level) == key]})
    return out


def expected_vs(rows: list[dict], others: list[dict]) -> dict:
    """The other teams' table (fitted on all their rounds) read on the team's rounds: how often the team bought what a
    team usually buys there, and the rounds it did not."""
    rows, table = usable(rows), fit(usable(others))
    pairs = [(r, predict(table, r)[0]) for r in rows]
    return {**score(pairs), "apart": [{"key": r["key"], "buy": r["buy"], "usual": p} for r, p in pairs if p != r["buy"]]}
