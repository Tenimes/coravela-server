"""The query engine's hints for a query it rejects (src/app/chat/query.py): the closest valid names to a misspelt
value, column or table ("did you mean 'Team Spirit'?"), and the messages for what the DSL cannot express (one column
compared with another, an OR across conditions), which point the LLM at what it can send instead. Plain text only;
imports nothing from the engine."""
from __future__ import annotations

import difflib
from collections.abc import Sequence

from src import config

# Columns the facts step derives so that a comparison between two columns becomes a filter on one.
DERIVED = ("score_diff", "man_adv", "t_from_hit", "before_hit")

OR_MESSAGE = ("a condition cannot be an OR: 'where' is an AND of conditions. For several values of ONE column use "
              "op 'in' with a list, e.g. {'col': 'buy', 'op': 'in', 'value': ['eco', 'force']}; an OR across two "
              "columns is not supported: run one query per condition and say so in the answer")


def close(word: str, options: Sequence) -> list[str]:
    """Up to config.CHAT_NEAR_MISSES options nearest to `word`, case ignored: those containing it (or contained in
    it) first, the shorter first, then difflib's closest above config.CHAT_NEAR_MISS_CUTOFF. "Spirit" finds
    "Team Spirit", "site" finds "hit_site"."""
    n = config.CHAT_NEAR_MISSES
    cutoff = config.CHAT_NEAR_MISS_CUTOFF
    w = str(word).lower()
    texts = [str(o) for o in options if str(o).lower() != w]
    inside = sorted((t for t in texts if w and (w in t.lower() or t.lower() in w)), key=lambda t: (len(t), t))
    lower = {t.lower(): t for t in texts}
    fuzzy = [lower[t] for t in difflib.get_close_matches(w, list(lower), n=n, cutoff=cutoff)]
    out: list[str] = []
    for t in inside + fuzzy:
        if t not in out:
            out.append(t)
    return out[:n]


def did_you_mean(word: str, options: Sequence) -> str:
    """"did you mean 'x' or 'y'? " for the closest options, or "" when none is close."""
    hits = close(word, options)
    return f"did you mean {' or '.join(repr(h) for h in hits)}? " if hits else ""


def column_compare(name: str, op: str, other: str, derived: Sequence[tuple[str, str, str]]) -> str:
    """The message for `name op <column>`; `derived` lists (table, column, doc) of the derived columns the facts
    have."""
    head = (f"{name} {op} {other}: a value is a constant, and comparing one column with another is not "
            f"supported")
    if not derived:
        return head + "; these facts have no derived column for it: run separate queries, or say it cannot be counted"
    cols = "; ".join(f"{t}.{c} ({doc.split('.')[0].strip()})" if doc else f"{t}.{c}" for t, c, doc in derived)
    return f"{head}; filter a derived column against a constant instead: {cols}"
