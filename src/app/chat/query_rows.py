"""Array helpers of the query engine (src/app/chat/query.py): how many rows of another table each row "has" (the
`exists` join: same round, and same values in the `same` columns), and the per-round statistics of the `per_round`
measure. Numpy over arrays the engine hands in; imports nothing from the engine."""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from src.app.chat import stats


def _encode(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Two object arrays as integer codes over their joint values; a null is -1 (it never matches)."""
    code: dict = {}
    for v in (*a, *b):
        if v is not None and v not in code:
            code[v] = len(code)
    enc = [np.fromiter((-1 if v is None else code[v] for v in x), dtype=np.int64, count=len(x)) for x in (a, b)]
    return enc[0], enc[1]


def row_counts(q_keys: np.ndarray, q_same: Sequence[np.ndarray], s_keys: np.ndarray,
               s_same: Sequence[np.ndarray]) -> np.ndarray:
    """For each row of the query's table (its round codes `q_keys` and raw `same` values), the number of the other
    table's selected rows (`s_keys`, `s_same`) in the same round with equal values in every `same` column. A null in
    a `same` column matches nothing."""
    nq = len(q_keys)
    if nq == 0 or len(s_keys) == 0:
        return np.zeros(nq, dtype=np.int64)
    q_cols, s_cols = [q_keys.astype(np.int64)], [s_keys.astype(np.int64)]
    q_null = np.zeros(nq, dtype=bool)
    for a, b in zip(q_same, s_same):
        ea, eb = _encode(a, b)
        q_null |= ea < 0
        q_cols.append(ea)
        s_cols.append(eb)
    stack = np.concatenate([np.stack(q_cols, axis=1), np.stack(s_cols, axis=1)])
    _, inv = np.unique(stack, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    s_inv = inv[nq:]
    s_ok = np.all(np.stack(s_cols, axis=1) >= 0, axis=1)
    counts = np.bincount(s_inv[s_ok], minlength=int(inv.max()) + 1)
    out = counts[inv[:nq]]
    out[q_null] = 0
    return out


def in_bounds(counts: np.ndarray, lo: int, hi: int | None) -> np.ndarray:
    """Rows whose count is within lo..hi (hi None: no upper bound)."""
    m = counts >= lo
    return m if hi is None else m & (counts <= hi)


def stat_cells(counts: np.ndarray, stat: str, q: Sequence[float]) -> tuple[list, float | None]:
    """The cells after "rounds, rows" of one group of the per_round measure, and its sort value: mean / median / max
    of the per-round counts, or their quantiles."""
    if stat == "quantiles":
        qs = stats.quantiles(counts.astype(float), q)
        return qs, qs[0]
    if len(counts) == 0:
        return [None], None
    val = float({"mean": np.mean, "median": np.median, "max": np.max}[stat](counts))
    return [val], val


def distribution(counts: np.ndarray) -> list[tuple[int, np.ndarray]]:
    """Each count k that occurs with the positions of the rounds having it, k ascending."""
    return [(int(k), np.nonzero(counts == k)[0]) for k in np.unique(counts)]
