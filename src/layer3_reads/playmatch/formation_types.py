"""Formation types: rounds grouped around prototype rounds, chance and the field (designs/formation_design.md, 4-5).

Types (`prototypes`): k-medoids with a novelty threshold lambda over the combined distance. Rounds are taken densest
first (most rounds within lambda; ties: the lower index); a round with no medoid within lambda opens a type (it is
its medoid). Then, to a fixed point: every round joins its nearest medoid when within lambda (ties: the earlier
medoid), a round left out opens a new type, each type's medoid becomes the member nearest to the others (the least
summed distance; ties: the lower index). A lone round then folds into the nearest type of two or more within
FORMATION_FOLD_RELAX x lambda (the medoids unchanged); what stays alone is a one-off, not a type. Deterministic.
Built at every lambda of the grid (`lambdas`), the page's slider. `linkage`: average-linkage clusters cut at the same
lambda, for comparison (each named by its medoid).

Chance (`pseudo`): pseudo-rounds of five of the team's players, each from another round, each placed at his own
round's setup moment and his own path from freeze end (the team's habits without one call behind them). A type's
CORE is its medoid and the members closer to it than FORMATION_CHANCE_Q of the pseudo-rounds are ("core k of n";
none when no member is); `expected` is how many of the team's other rounds chance alone would put within lambda of
the medoid. The page's opening lambda is FORMATION_LAMBDA_Q of all the team's distances to pseudo-rounds.

The field (`badge`): the opponents' rounds on the side, a field round holding a type when it lies within lambda of
its medoid; the team's rate against the field's, Fisher one-sided (the medoid left out), Benjamini-Hochberg over the
types at the lambda, labelled as play matching's field.py does (theirs / shared / standard / unclear). Information
only, never a filter.
"""
from __future__ import annotations

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage as scipy_linkage
from scipy.spatial.distance import squareform
from scipy.stats import false_discovery_control

from src import config
from src.layer3_reads.playmatch.field import _p as fisher_greater, label  # the same test and labels as the paths' badge

EPS = 1e-9


def lambdas() -> list[float]:
    lo, hi, step = config.FORMATION_LAMBDA_MIN, config.FORMATION_LAMBDA_MAX, config.FORMATION_LAMBDA_STEP
    return [round(lo + k * step, 4) for k in range(int(round((hi - lo) / step)) + 1)]


def prototypes(d: np.ndarray, lam: float) -> list[list[tuple[int, float]]]:
    """Types at lambda over the distance matrix d: [[(medoid, 0), (member, distance), ...] nearest first], biggest
    type first (ties: the lower medoid). One-off rounds are left out."""
    n = len(d)
    if not n:
        return []
    within = d <= lam + EPS
    order = sorted(range(n), key=lambda i: (-int(within[i].sum()), i))
    medoids = _open([], order, d, lam)
    seen = set()
    for _ in range(config.FORMATION_MAX_ITER):
        assign = _assign(d, medoids, lam)
        medoids = _open(medoids, [i for i in order if assign[i] < 0], d, lam)
        assign = _assign(d, medoids, lam)
        new = [_medoid(d, [i for i in range(n) if assign[i] == k]) for k in range(len(medoids))]
        state = tuple(new)
        if new == medoids or state in seen:
            medoids = new
            break
        seen.add(state)
        medoids = new
    assign = _assign(d, medoids, lam)
    groups = {k: [i for i in range(n) if assign[i] == k] for k in range(len(medoids))}
    big = [k for k, g in groups.items() if len(g) >= 2]
    for k, g in list(groups.items()):
        if len(g) == 1 and big:
            near = min(big, key=lambda b: (d[g[0], medoids[b]], b))
            if d[g[0], medoids[near]] <= config.FORMATION_FOLD_RELAX * lam + EPS:
                groups[near] = groups[near] + g
    out = [[(medoids[k], 0.0)] + sorted(((i, float(d[i, medoids[k]])) for i in groups[k] if i != medoids[k]),
                                        key=lambda x: (x[1], x[0])) for k in big]
    return sorted(out, key=lambda t: (-len(t), t[0][0]))


def _open(medoids: list[int], order: list[int], d: np.ndarray, lam: float) -> list[int]:
    """Medoids plus every round of `order` (in order) with no medoid within lambda."""
    out = list(medoids)
    for i in order:
        if not out or d[i, out].min() > lam + EPS:
            out.append(i)
    return out


def _assign(d: np.ndarray, medoids: list[int], lam: float) -> np.ndarray:
    """Each round's type (index into medoids) or -1; a medoid is its own type."""
    sub = d[:, medoids]
    k = np.argmin(sub, axis=1)
    out = np.where(sub[np.arange(len(d)), k] <= lam + EPS, k, -1)
    out[medoids] = np.arange(len(medoids))
    return out


def _medoid(d: np.ndarray, members: list[int]) -> int:
    sums = d[np.ix_(members, members)].sum(axis=1)
    return members[int(np.flatnonzero(sums <= sums.min() + EPS)[0])]


def linkage(d: np.ndarray, lam: float) -> list[list[tuple[int, float]]]:
    """Average-linkage clusters of two or more cut at lambda, in prototypes' shape (each led by its medoid)."""
    if len(d) < 2:
        return []
    labels = fcluster(scipy_linkage(squareform(d, checks=False), method="average"), t=lam + EPS, criterion="distance")
    out = []
    for c in sorted(set(labels)):
        members = [int(i) for i in np.flatnonzero(labels == c)]
        if len(members) >= 2:
            m = _medoid(d, members)
            out.append([(m, 0.0)] + sorted(((i, float(d[i, m])) for i in members if i != m), key=lambda x: (x[1], x[0])))
    return sorted(out, key=lambda t: (-len(t), t[0][0]))


# ── chance ───────────────────────────────────────────────────────────────────

def pseudo(tokens: list[np.ndarray], setups: list[int], ends: list[int], players: list[list[str]], k: int, seed: int,
           dead: int, rows: list[np.ndarray] | None = None) -> list[tuple[np.ndarray, np.ndarray, int, list]]:
    """k pseudo-rounds from the team's rounds: per round its per-player tokens (samples x TEAM_SIZE, unsorted), its
    setup sample, its opening's last sample and its players (a column each); `dead` is the dead token; `rows`, each
    round's setup row (formation.setup_row: the recently dead where they died), else the tokens at the setup sample.
    Each pseudo-round takes five rounds and a player not yet taken from each: (tokens (samples x TEAM_SIZE) as long
    as the shortest source, the setup row (each player at his own round's setup), the opening's end: the sources'
    median end, the sources as (round, column))."""
    rng = np.random.default_rng(seed)
    size = config.TEAM_SIZE
    out = []
    for _ in range(k if len(tokens) >= 2 else 0):
        picked = rng.choice(len(tokens), size=min(size, len(tokens)), replace=False)
        used: set[str] = set()
        cols, setup, end, src = [], [], [], []
        for r in picked:
            options = [c for c, p in enumerate(players[r]) if p not in used]
            if not options:
                continue
            c = options[int(rng.integers(len(options)))]
            used.add(players[r][c])
            cols.append(tokens[r][:, c])
            setup.append(int(rows[r][c] if rows is not None else tokens[r][min(setups[r], len(tokens[r]) - 1), c]))
            end.append(ends[r])
            src.append((int(r), c))
        length = min(len(c) for c in cols)
        tok = np.full((length, size), dead, dtype=np.int16)
        for c, col in enumerate(cols):
            tok[:, c] = col[:length]
        row = np.full(size, dead, dtype=np.int16)
        row[:len(setup)] = setup
        out.append((tok, row, int(min(length - 1, np.median(end))), src))
    return out


def chance_radius(null_d: np.ndarray) -> np.ndarray:
    """Per team round, the distance under which FORMATION_CHANCE_Q of the pseudo-rounds lie."""
    if not null_d.shape[1]:
        return np.zeros(len(null_d))
    return np.quantile(null_d, config.FORMATION_CHANCE_Q, axis=1)


def default_lambda(null_d: np.ndarray, grid: list[float]) -> float:
    """The grid's lambda nearest FORMATION_LAMBDA_Q of the team's distances to pseudo-rounds."""
    if not null_d.size:
        return grid[len(grid) // 2]
    q = float(np.quantile(null_d, config.FORMATION_LAMBDA_Q))
    return min(grid, key=lambda x: (abs(x - q), x))


def describe(types: list[list[tuple[int, float]]], lam: float, null_d: np.ndarray, field_d: np.ndarray) -> list[dict]:
    """Each type with its core (k of n, the chance radius), the chance members expected within lambda and its badge
    against the field (field_d: team x field distances); BH over the types."""
    radius = chance_radius(null_d)
    n_team, n_field = field_d.shape
    rows = []
    for t in types:
        m = t[0][0]
        close = sum(1 for i, x in t[1:] if x < radius[m] - EPS)
        hits = np.flatnonzero(field_d[m] <= lam + EPS) if n_field else np.zeros(0, dtype=int)
        p = fisher_greater(len(t) - 1, n_team - 1, len(hits), n_field)
        rows.append({"medoid": m, "members": [[i, round(x, 4)] for i, x in t], "core": close + 1 if close else 0,
                     "chance_r": round(float(radius[m]), 4),
                     "expected": round(float((n_team - 1) * np.mean(null_d[m] <= lam + EPS)) if null_d.shape[1] else 0.0, 2),
                     "field_hits": int(len(hits)), "field_rounds": int(n_field),
                     "team_rate": round(len(t) / n_team, 4) if n_team else 0.0,
                     "field_rate": round(len(hits) / n_field, 4) if n_field else None, "p": p,
                     "examples": [[int(f), round(float(field_d[m, f]), 4)] for f in
                                  sorted(hits, key=lambda f: (field_d[m, f], f))[:config.PLAYMATCH_FIELD_EXAMPLES]]})
    qs = false_discovery_control([r["p"] for r in rows], method="bh") if rows else []
    for r, q in zip(rows, qs):
        r["q"] = round(float(q), 4)
        r["label"] = label(r["q"], r["team_rate"], r["field_rate"], r["field_hits"])
    return rows
