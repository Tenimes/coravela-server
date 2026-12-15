"""The search (designs/indicators_design.md, section 3): the full table of one level (levels.py: the formation type,
its family, the plant site). For every indicator X seen in INDICATOR_MIN_N or more of the team's rounds (before each
round's setup moment) and every Y of the level, k = the rounds with both; every pair with k >= INDICATOR_MIN_K is a
row, both directions:

  P(Y | X) = k / n_X   "X -> Y", predictive;      P(X | Y) = k / n_Y   "Y has X", signature;
  the base rates P(Y) = n_Y / N and P(X) = n_X / N, the lift P(Y | X) / P(Y), the distinct matches among the k rounds,
  the lead (median seconds from X's first occurrence to the setup moment over the k rounds; before the round counts
  as -1), the luck check p (`match_p`: k or more of the n_X rounds being Y when each match's Ys are dealt at random
  among that match's own rounds) and Benjamini-Hochberg's q over every row of the level. Fisher's exact p over the
  pooled rounds stays as `p_pool` (information): it treats the 117 rounds as one bag, so a sign that only names a
  match (the opponent, a score reached in two matches) borrows that match's taste for a play. The matches are the
  sample, the rounds of one match are not independent draws.

A circular pair (`blocked`: X may not predict that Y) is no row. Chance: the Ys shuffled among each match's own rounds
INDICATOR_NULL_RUNS times (n_X and n_Y stay, the same pairs blocked); for each row, the mean number of rows per
shuffle at least as strong: k' >= k and P(Y | X)' >= P(Y | X) (`chance_pred`), k' >= k and P(X | Y)' >= P(X | Y)
(`chance_sig`). Information only, nothing is filtered by it.

The round-history signs (`OrderNull`, sequence.py) are read from the order of the rounds, so their luck check is the
order shuffled within each half instead (`order_null` 1): p is the share of shuffles where the same (X, Y) has
k' >= k and P(Y | X)' >= P(Y | X) (one added above and below), and the chance columns count the sequence rows per
shuffle at least as strong. BH runs over every row of the level, both kinds of p together.

Pruning on tree.py's refinement tree (`visit`, `_sig_pruned`): a child is a subset of its parent, so k, n_X and
P(X | Y) can only fall when narrowing while P(Y | X) can rise. A node's children are visited only when the node has
k >= INDICATOR_MIN_K for some Y (never pruned on P(Y | X)); a child's signature column for Y is marked pruned when
its parent's P(X | Y) is under INDICATOR_SIG_BAR. Neither loses a row that meets the thresholds (the brute force,
`parents=None`, is the check)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy.stats import hypergeom

from src import config


@dataclass
class Rounds:
    """The team's rounds on one side: `first[i]` indicator key -> its first time before round i's setup moment,
    `y[i]` the round's Y index (-1: none, e.g. in no type), `setup[i]` the setup moment, `match[i]` the demo."""
    keys: list[str]
    first: list[dict[str, float]]
    y: list[int]
    setup: list[float]
    match: list[str]


@dataclass
class OrderNull:
    """The round-history signs' luck check (sequence.py): `is_seq` tells a sequence key; `runs`, per shuffle of the
    round order within each half, each round's sequence keys (rounds in `Rounds.keys` order)."""
    is_seq: Callable[[str], bool]
    runs: list[list[set[str]]]


def before_setup(instances: list[dict], setup_t: float) -> dict[str, float]:
    """Indicator key ("id:variant") -> its first time strictly before the setup moment."""
    out: dict[str, float] = {}
    for x in instances:
        if x["t"] < setup_t:
            k = f"{x['id']}:{x['variant']}"
            out[k] = min(out.get(k, np.inf), float(x["t"]))
    return out


def matrix(r: Rounds, n_ys: int) -> tuple[list[str], np.ndarray, np.ndarray]:
    """(indicator keys with n >= INDICATOR_MIN_N, X (rounds, keys) bool, Y (rounds, Ys) one-hot; -1 rows empty)."""
    counts: dict[str, int] = {}
    for f in r.first:
        for k in f:
            counts[k] = counts.get(k, 0) + 1
    keys = sorted(k for k, c in counts.items() if c >= config.INDICATOR_MIN_N)
    col = {k: j for j, k in enumerate(keys)}
    x = np.zeros((len(r.keys), len(keys)), dtype=bool)
    for i, f in enumerate(r.first):
        for k in f:
            if k in col:
                x[i, col[k]] = True
    y = np.zeros((len(r.keys), n_ys), dtype=bool)
    for i, t in enumerate(r.y):
        if t >= 0:
            y[i, t] = True
    return keys, x, y


def mask(keys: list[str], n_ys: int, blocked: dict[str, set[int]] | None) -> np.ndarray:
    """(keys, Ys) True where the indicator may not predict that Y (circular)."""
    out = np.zeros((len(keys), n_ys), dtype=bool)
    for j, key in enumerate(keys):
        out[j, sorted((blocked or {}).get(key, ()))] = True
    return out


def _both(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """k per (key, Y): the rounds with X and Y."""
    return (x.T.astype(np.int32) @ y.astype(np.int32)) if y.shape[1] else np.zeros((x.shape[1], 0), dtype=np.int32)


def bh(p: np.ndarray) -> np.ndarray:
    """Benjamini-Hochberg q values."""
    if not len(p):
        return p
    order = np.argsort(p)
    q = p[order] * len(p) / np.arange(1, len(p) + 1)
    q = np.minimum.accumulate(q[::-1])[::-1]
    out = np.empty_like(q)
    out[order] = np.minimum(q, 1.0)
    return out


@lru_cache(maxsize=None)
def _pmf(n: int, n_y: int, n_x: int) -> np.ndarray:
    """P(k rounds with both) for k = 0..min(n_y, n_x) when n_y of a match's n rounds are Y and n_x have X at random."""
    return hypergeom.pmf(np.arange(min(n_y, n_x) + 1), n, n_y, n_x)


def match_p(k: int, strata: list[tuple[int, int, int]]) -> float:
    """The luck check within matches, exact: P(K >= k) where K sums, over the matches, the rounds with both when
    each match (its rounds, its rounds of Y, its rounds with X: `strata`) deals its Ys at random among its own
    rounds. What `chance` shuffles, without the shuffles' resolution; with one match it is Fisher's test."""
    dist = np.ones(1)
    for n, n_y, n_x in strata:
        if n_y and n_x:
            dist = np.convolve(dist, _pmf(n, n_y, n_x))
    return float(min(1.0, dist[k:].sum()))


def _strata(r: Rounds, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per match: its rounds, its rounds with each X (matches, keys), its rounds of each Y (matches, Ys)."""
    match = np.array(r.match)
    groups = [match == m for m in sorted(set(r.match))]
    return (np.array([g.sum() for g in groups]), np.array([x[g].sum(axis=0) for g in groups]),
            np.array([y[g].sum(axis=0) for g in groups]))


def _fractions(n: int) -> np.ndarray:
    """Every ratio a / b (0 <= a <= b <= n, b >= 1), sorted and unique: a ratio's index ranks it exactly."""
    b = np.arange(1, max(n, 1) + 1)
    return np.unique(np.concatenate([np.arange(v + 1) / v for v in b]))


def _suffix(h: np.ndarray) -> np.ndarray:
    """h[k, r] -> the sum over k' >= k, r' >= r."""
    return h[::-1, ::-1].cumsum(axis=0).cumsum(axis=1)[::-1, ::-1]


def chance(r: Rounds, x: np.ndarray, y: np.ndarray, off: np.ndarray, rows: list[dict]) -> None:
    """Each row's chance_pred and chance_sig (module doc), added in place."""
    n_x, n_y = x.sum(axis=0), y.sum(axis=0)
    frac = _fractions(len(r.keys))
    hp = np.zeros((len(r.keys) + 2, len(frac)))
    hs = np.zeros_like(hp)
    groups = [np.flatnonzero(np.array(r.match) == m) for m in sorted(set(r.match))]
    rng = np.random.default_rng(config.INDICATOR_NULL_SEED)
    runs = max(1, int(config.INDICATOR_NULL_RUNS))
    for _ in range(runs):
        perm = np.arange(len(r.keys))
        for g in groups:
            perm[g] = rng.permutation(g)
        k = _both(x, y[perm])
        j, t = np.nonzero((k >= config.INDICATOR_MIN_K) & ~off)
        kk = k[j, t]
        np.add.at(hp, (kk, np.searchsorted(frac, kk / n_x[j])), 1)
        np.add.at(hs, (kk, np.searchsorted(frac, kk / n_y[t])), 1)
    sp, ss = _suffix(hp) / runs, _suffix(hs) / runs
    for row in rows:
        if row["order_null"]:
            continue
        row["chance_pred"] = round(float(sp[row["k"], np.searchsorted(frac, row["k"] / row["nx"])]), 3)
        row["chance_sig"] = round(float(ss[row["k"], np.searchsorted(frac, row["k"] / row["ny"])]), 3)


def order_luck(r: Rounds, y: np.ndarray, rows: list[dict], order: OrderNull) -> None:
    """Each sequence row's p, chance_pred and chance_sig under the order shuffles (module doc), in place."""
    seq = [w for w in rows if w["order_null"]]
    if not seq:
        return
    universe = sorted(set().union(*(s for run in order.runs for s in run)) | {w["x"] for w in seq})
    col = {k: j for j, k in enumerate(universe)}
    frac = _fractions(len(r.keys))
    hp = np.zeros((len(r.keys) + 2, len(frac)))
    hs = np.zeros_like(hp)
    cols, ys = np.array([col[w["x"]] for w in seq]), np.array([w["y"] for w in seq])
    k0, n0 = np.array([w["k"] for w in seq]), np.array([w["nx"] for w in seq])
    hits, n_y = np.zeros(len(seq)), y.sum(axis=0)
    for run in order.runs:
        x = np.zeros((len(r.keys), len(universe)), dtype=bool)
        for i, keys in enumerate(run):
            x[i, [col[k] for k in keys]] = True
        k, n_x = _both(x, y), x.sum(axis=0)
        kw, nw = k[cols, ys], n_x[cols]
        hits += (kw >= k0) & (kw * n0 >= k0 * nw)
        j, t = np.nonzero(k >= config.INDICATOR_MIN_K)
        kk = k[j, t]
        np.add.at(hp, (kk, np.searchsorted(frac, kk / n_x[j])), 1)
        np.add.at(hs, (kk, np.searchsorted(frac, kk / n_y[t])), 1)
    runs = len(order.runs)
    sp, ss = _suffix(hp) / runs, _suffix(hs) / runs
    for w, h in zip(seq, hits):
        w["p"] = (1.0 + h) / (1.0 + runs)
        w["chance_pred"] = round(float(sp[w["k"], np.searchsorted(frac, w["k"] / w["nx"])]), 3)
        w["chance_sig"] = round(float(ss[w["k"], np.searchsorted(frac, w["k"] / w["ny"])]), 3)


def _row(r: Rounds, x: np.ndarray, key: str, j: int, t: int, k: int, n_x: int, n_y: int,
         strata: tuple[np.ndarray, np.ndarray, np.ndarray]) -> dict:
    both = np.flatnonzero(x[:, j] & (np.asarray(r.y) == t))
    sizes, x_m, y_m = strata
    n = len(r.keys)
    p_yx, base = k / n_x, n_y / n
    return {"x": key, "y": int(t), "k": int(k), "nx": int(n_x), "ny": int(n_y), "p_yx": round(p_yx, 4),
            "p_xy": round(k / n_y, 4), "base": round(base, 4), "px": round(n_x / n, 4),
            "lift": round(p_yx / base, 3) if base else 0.0, "matches": len({r.match[i] for i in both}),
            "lead": round(float(np.median([r.setup[i] - r.first[i][key] for i in both])), 1),
            "p": match_p(int(k), [(int(a), int(b), int(c)) for a, b, c in zip(sizes, y_m[:, t], x_m[:, j])]),
            "p_pool": float(hypergeom.sf(k - 1, n, n_y, n_x)), "rounds": [int(i) for i in both]}


def visit(keys: list[str], parents: dict[str, str | None] | None, k: np.ndarray) -> tuple[np.ndarray, int]:
    """The nodes the refinement tree (tree.py) reaches from its roots: a node's children are visited only when it has
    k >= INDICATOR_MIN_K for some Y (a child is a subset: it cannot regain rounds, so no row is lost). Without
    `parents` every node (brute force). Returns (visited per key, nodes never visited)."""
    if parents is None:
        return np.ones(len(keys), dtype=bool), 0
    kids: dict[str | None, list[int]] = {}
    known = set(keys)
    for j, key in enumerate(keys):
        p = parents.get(key)
        kids.setdefault(p if p in known else None, []).append(j)
    seen = np.zeros(len(keys), dtype=bool)
    todo = list(kids.get(None, []))
    while todo:
        j = todo.pop()
        seen[j] = True
        if k.shape[1] and k[j].max() >= config.INDICATOR_MIN_K:
            todo += kids.get(keys[j], [])
    return seen, int((~seen).sum())


def _sig_pruned(keys: list[str], parents: dict[str, str | None] | None, k: np.ndarray, n_y: np.ndarray
                ) -> np.ndarray:
    """(keys, Ys) True where the parent's P(X | Y) is under INDICATOR_SIG_BAR: the child's signature column is
    pruned for that Y (its own P(X | Y) is at most the parent's, so it is under the bar too)."""
    out = np.zeros(k.shape, dtype=bool)
    if parents is None:
        return out
    col = {key: j for j, key in enumerate(keys)}
    for j, key in enumerate(keys):
        p = col.get(parents.get(key))
        if p is not None:
            out[j] = k[p] < config.INDICATOR_SIG_BAR * np.maximum(n_y, 1)
    return out


def search(r: Rounds, n_ys: int, blocked: dict[str, set[int]] | None = None,
           parents: dict[str, str | None] | None = None, order: OrderNull | None = None,
           chance_runs: bool = True) -> dict:
    """{"rows": every (X, Y) with k >= INDICATOR_MIN_K among the nodes `visit` reaches (`parents`: tree.py's; None:
    every node), largest k first, each with `sig_pruned`; "indicators": keys searched, "n": n_X per key, "ny": n_Y per
    Y, "excluded": the pairs with k >= INDICATOR_MIN_K left out as circular, "pruned": {"nodes" not visited,
    "signature" rows whose signature column is pruned}}."""
    keys, x, y = matrix(r, n_ys)
    off = mask(keys, n_ys, blocked)
    k = _both(x, y)
    n_x, n_y = x.sum(axis=0), y.sum(axis=0)
    seen, skipped = visit(keys, parents, np.where(off, 0, k))
    sig = _sig_pruned(keys, parents, k, n_y)
    strong = k >= config.INDICATOR_MIN_K
    strata = _strata(r, x, y)
    rows = [_row(r, x, keys[j], j, t, k[j, t], n_x[j], n_y[t], strata) | {"sig_pruned": int(sig[j, t]), "order_null":
            int(bool(order and order.is_seq(keys[j])))} for j, t in zip(*np.nonzero(strong & ~off & seen[:, None]))]
    if order:
        order_luck(r, y, rows, order)
    for row, q in zip(rows, bh(np.array([row["p"] for row in rows], dtype=float))):
        row["q"] = float(q)
    if chance_runs:                  # the chance columns are information only: heldout.py's folds skip them
        chance(r, x, y, off, rows)
    rows.sort(key=lambda w: (-w["k"], -w["p_yx"], -w["p_xy"], w["x"], w["y"]))
    return {"rows": rows, "indicators": keys, "n": {key: int(v) for key, v in zip(keys, n_x)},
            "ny": [int(v) for v in n_y], "excluded": int((strong & off).sum()),
            "pruned": {"nodes": skipped, "signature": sum(w["sig_pruned"] for w in rows)}}
