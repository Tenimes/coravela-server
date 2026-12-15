"""Formation matching's route component (designs/formation_design.md, section 3): the order of the areas each player
went through, no clock, so a hybrid with the setup still hears how the team got there.

  route        per player, the areas he stood in from freeze end to the setup moment, runs collapsed (A Main held 20 s
               is one step), the side's spawn he starts in left out (every route starts there), cut at his death.
  edit         edit distance between two routes, a substitution costing the ground cost between the two areas
               (NavMesh travel between their anchors, formation.py) and an insertion or deletion 1, over the longer
               route's length: in [0, 1] (substituting the shorter and inserting the rest never costs more).
  route dist   the players of two rounds paired one to one at the least summed edit distance (Hungarian, blind to who
               is who: every pairing of TEAM_SIZE tried), the sum over TEAM_SIZE.
"""
from __future__ import annotations

from itertools import permutations

import numpy as np

from src import config
from src.layer3_reads.playmatch.formation import Areas

Route = tuple[int, ...]


def routes(tok: np.ndarray, k: int, areas: Areas, side: str) -> tuple[Route, ...]:
    """Each column's route over samples [0, k] of the per-player tokens (TEAM_SIZE routes; () for a missing player)."""
    spawn = areas.spawn(side)
    out = []
    for c in range(tok.shape[1]):
        col = tok[:k + 1, c]
        dead = np.flatnonzero(col == areas.dead)
        col = col[:dead[0]] if len(dead) else col
        steps = [int(a) for i, a in enumerate(col) if i == 0 or a != col[i - 1]]
        while steps and steps[0] == spawn:
            steps.pop(0)
        out.append(tuple(steps))
    return tuple(out)


def edit_matrix(a: list[Route], b: list[Route], areas: Areas, chunk: int = 20_000) -> np.ndarray:
    """The normalised edit distance between every route of a and of b (len(a) x len(b))."""
    out = np.zeros((len(a), len(b)))
    ia, ib = (x.ravel() for x in np.meshgrid(np.arange(len(a)), np.arange(len(b)), indexing="ij"))
    for s in range(0, len(ia), chunk):
        i, j = ia[s:s + chunk], ib[s:s + chunk]
        out[i, j] = edit([a[x] for x in i], [b[y] for y in j], areas.ground)
    return out


def edit(sa: list[Route], sb: list[Route], ground: np.ndarray) -> np.ndarray:
    """Edit distances of the pairs (sa[k], sb[k]), substitution at the ground cost, indels 1, over the longer length
    (0 for two empty routes). Vectorised over the pairs."""
    p = len(sa)
    la, lb = np.array([len(x) for x in sa], dtype=int), np.array([len(x) for x in sb], dtype=int)
    if not p:
        return np.zeros(0)
    na, nb = max(1, la.max()), max(1, lb.max())
    pad = ground.shape[0] - 1                       # the dead's index: never a route step, any cost will do
    pa, pb = np.full((p, na), pad, dtype=np.int64), np.full((p, nb), pad, dtype=np.int64)
    for k in range(p):
        pa[k, :la[k]], pb[k, :lb[k]] = sa[k], sb[k]
    d = np.zeros((p, na + 1, nb + 1))
    d[:, :, 0] = np.arange(na + 1)
    d[:, 0, :] = np.arange(nb + 1)
    for i in range(1, na + 1):
        for j in range(1, nb + 1):
            sub = d[:, i - 1, j - 1] + ground[pa[:, i - 1], pb[:, j - 1]]
            d[:, i, j] = np.minimum(np.minimum(d[:, i - 1, j] + 1.0, d[:, i, j - 1] + 1.0), sub)
    return d[np.arange(p), la, lb] / np.maximum(1, np.maximum(la, lb))


def paired(ra: np.ndarray, rb: np.ndarray, e: np.ndarray) -> np.ndarray:
    """Route distance of round pairs: ra, rb (pairs, TEAM_SIZE) route indices into e's rows and columns; the least
    summed edit distance over every one-to-one pairing of the players, over TEAM_SIZE."""
    if not len(ra):
        return np.zeros(0)
    size = ra.shape[1]
    cost = e[ra[:, :, None], rb[:, None, :]]                       # (pairs, size, size)
    perms = np.array(list(permutations(range(size))))
    best = np.full(len(ra), np.inf)
    rows = np.arange(size)
    for s in range(0, len(perms), 24):
        part = perms[s:s + 24]
        best = np.minimum(best, cost[:, rows[None, :], part].sum(axis=2).min(axis=1))
    return best / size


def distances(a: list[tuple[Route, ...]], b: list[tuple[Route, ...]], areas: Areas, ia: np.ndarray, ib: np.ndarray
              ) -> np.ndarray:
    """Route distance between rounds a[ia[k]] and b[ib[k]] (each round TEAM_SIZE routes)."""
    ua = sorted({r for x in a for r in x})
    ub = sorted({r for x in b for r in x})
    at_a, at_b = {r: i for i, r in enumerate(ua)}, {r: i for i, r in enumerate(ub)}
    e = edit_matrix(ua, ub, areas)
    size = config.TEAM_SIZE
    xa = np.array([[at_a[r] for r in x[:size]] for x in a], dtype=np.int64).reshape(len(a), size)
    xb = np.array([[at_b[r] for r in x[:size]] for x in b], dtype=np.int64).reshape(len(b), size)
    out = np.zeros(len(ia))
    for s in range(0, len(ia), 50_000):
        out[s:s + 50_000] = paired(xa[ia[s:s + 50_000]], xb[ib[s:s + 50_000]], e)
    return out
