"""Many-to-one travel distances on the NavMesh: one Dijkstra per target, then array lookups.

`NavManager.get_nav_distance` answers one pair at a time. Layer 2 needs every player sample's
distance to a site (10 players x 8 Hz x a whole demo), so here the mesh is turned into arrays once:
  * AreaTable     every nav area as rows (centroid, footprint polygon, height range, outgoing links)
  * distances_to  travel distance FROM every area TO one target area. The mesh's links are one-way
                  (drop-downs), so the search runs on the reversed graph. Edge length = 3D distance
                  between area centres, the same metric get_nav_distance sums along its path.
  * all_pairs     travel distance between every two areas (one Dijkstra from every area), so comparing two
                  whole paths is a table lookup (layer 3's pattern similarity)
  * continuous    a position's distance: through its own area or a neighbour, whichever is shorter,
                  so the value does not jump by a whole area length at area borders.
Rows are indices into the AreaTable (not nav area ids). Unreachable = inf; a non-finite position = nan.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

_CANDIDATES = 8         # nearest area centres tested for containing a position
_CHUNK = 50_000         # positions per vectorised batch (bounds memory)


@dataclass(frozen=True)
class AreaTable:
    ids: np.ndarray            # (n,) nav area id of each row
    centroids: np.ndarray      # (n, 3)
    corners: np.ndarray        # (n, k, 2) footprint polygon, padded by repeating the last corner
    corner_z: np.ndarray       # (n, k) height of each corner, padded the same way
    z_lo: np.ndarray           # (n,) lowest corner height
    z_hi: np.ndarray           # (n,) highest corner height
    size: np.ndarray           # (n,) footprint area (square units)
    successors: np.ndarray     # (n, m) rows reachable in one step, -1 padded
    graph: csr_matrix          # (n, n) edge row i -> row j, weight = centre-to-centre 3D distance
    tree: cKDTree              # over centroids


def build_area_table(nav) -> AreaTable:
    """Arrays of an awpy Nav (areas sorted by id, so row order is stable across runs)."""
    ids = np.array(sorted(nav.areas), dtype=np.int64)
    row_of = {int(a): i for i, a in enumerate(ids)}
    areas = [nav.areas[int(a)] for a in ids]
    centroids = np.array([[a.centroid.x, a.centroid.y, a.centroid.z] for a in areas], dtype=float)
    width = max(len(a.corners) for a in areas)
    corners = np.array([[(c.x, c.y) for c in a.corners] + [(a.corners[-1].x, a.corners[-1].y)] * (width - len(a.corners))
                        for a in areas], dtype=float)
    heights = [[c.z for c in a.corners] for a in areas]
    corner_z = np.array([h + [h[-1]] * (width - len(h)) for h in heights], dtype=float)
    # a set: csr_matrix would add up the weights of a duplicated link
    edges = sorted({(row_of[u], row_of[v]) for u, v in nav.graph.edges() if u in row_of and v in row_of and u != v})
    src = np.array([e[0] for e in edges], dtype=np.int64)
    dst = np.array([e[1] for e in edges], dtype=np.int64)
    weight = np.maximum(np.linalg.norm(centroids[dst] - centroids[src], axis=1), 1e-6)   # 0 would mean "no edge"
    n = len(ids)
    return AreaTable(ids=ids, centroids=centroids, corners=corners, corner_z=corner_z,
                     z_lo=np.array([min(h) for h in heights]), z_hi=np.array([max(h) for h in heights]),
                     size=_shoelace(corners), successors=_padded_successors(n, src, dst),
                     graph=csr_matrix((weight, (src, dst)), shape=(n, n)), tree=cKDTree(centroids))


def _shoelace(corners: np.ndarray) -> np.ndarray:
    x, y = corners[..., 0], corners[..., 1]
    return 0.5 * np.abs((x * np.roll(y, -1, axis=-1) - np.roll(x, -1, axis=-1) * y).sum(axis=-1))


def _padded_successors(n: int, src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    lists: list[list[int]] = [[] for _ in range(n)]
    for s, d in zip(src, dst):
        lists[s].append(int(d))
    width = max((len(x) for x in lists), default=0)
    return np.array([x + [-1] * (width - len(x)) for x in lists], dtype=np.int64).reshape(n, width)


def _inside(px: np.ndarray, py: np.ndarray, poly: np.ndarray) -> np.ndarray:
    """Even-odd point-in-polygon, vectorised: px/py shape S, poly shape S + (k, 2)."""
    xi, yi = poly[..., 0], poly[..., 1]
    xj, yj = np.roll(xi, 1, axis=-1), np.roll(yi, 1, axis=-1)
    px, py = px[..., None], py[..., None]
    dy = np.where(yj != yi, yj - yi, 1e-12)
    crosses = ((yi > py) != (yj > py)) & (px < (xj - xi) * (py - yi) / dy + xi)
    return np.count_nonzero(crosses, axis=-1) % 2 == 1


def footprint_row(table: AreaTable, x: float, y: float) -> int:
    """The largest area whose footprint contains (x, y), ignoring height (the anchor of a site);
    the area with the nearest centre in XY when none contains it."""
    inside = _inside(np.full(len(table.ids), x), np.full(len(table.ids), y), table.corners)
    if inside.any():
        rows = np.flatnonzero(inside)
        return int(rows[np.argmax(table.size[rows])])
    return int(np.argmin(np.hypot(table.centroids[:, 0] - x, table.centroids[:, 1] - y)))


def distances_to(table: AreaTable, target_row: int) -> np.ndarray:
    """Travel distance from every area to `target_row` (inf where there is no path)."""
    return dijkstra(table.graph.T.tocsr(), directed=True, indices=target_row)


def route_rows(table: AreaTable, start_row: int, end_row: int) -> list[int]:
    """The rows of the shortest walk from `start_row` to `end_row` (both included; [] when there is none)."""
    if start_row == end_row:
        return [start_row]
    dist, pred = dijkstra(table.graph, directed=True, indices=start_row, return_predecessors=True)
    if not np.isfinite(dist[end_row]):
        return []
    rows = [end_row]
    while rows[-1] != start_row:
        rows.append(int(pred[rows[-1]]))
    return rows[::-1]


def all_pairs(table: AreaTable) -> np.ndarray:
    """(n, n) float32 travel distance between every two areas, the shorter of the two directions (a drop-down
    makes the graph one-way; a path compared with another has no direction). inf where there is no path."""
    d = dijkstra(table.graph, directed=True)          # d[i, j]: from row i to row j
    return np.minimum(d, d.T).astype(np.float32)


def locate_rows(table: AreaTable, xs, ys, zs, z_tol: float) -> np.ndarray:
    """Row of the area containing each position (footprint and height within z_tol), else the nearest
    centre; -1 for a non-finite position. The last positions located are kept: a path is located once for both
    sites' distances (`continuous` per site)."""
    xs, ys, zs = (np.asarray(v, dtype=float) for v in (xs, ys, zs))
    key = (z_tol, xs.tobytes(), ys.tobytes(), zs.tobytes())
    if _LAST.get("table") is table and _LAST.get("key") == key:
        return _LAST["rows"].copy()
    out = _locate(table, xs, ys, zs, z_tol)
    _LAST.update(table=table, key=key, rows=out.copy())
    return out


_LAST: dict = {}        # the last call of `locate_rows`: its table, its positions and their rows


def _locate(table: AreaTable, xs: np.ndarray, ys: np.ndarray, zs: np.ndarray, z_tol: float) -> np.ndarray:
    out = np.full(len(xs), -1, dtype=np.int64)
    ok = np.flatnonzero(np.isfinite(xs) & np.isfinite(ys) & np.isfinite(zs))
    k = min(_CANDIDATES, len(table.ids))
    for start in range(0, len(ok), _CHUNK):
        idx = ok[start:start + _CHUNK]
        x, y, z = xs[idx], ys[idx], zs[idx]
        _, cand = table.tree.query(np.c_[x, y, z], k=k)
        cand = cand.reshape(len(idx), k)
        inside = (_inside(np.repeat(x[:, None], k, 1), np.repeat(y[:, None], k, 1), table.corners[cand])
                  & (z[:, None] >= table.z_lo[cand] - z_tol) & (z[:, None] <= table.z_hi[cand] + z_tol))
        first = np.argmax(inside, axis=1)
        out[idx] = np.where(inside.any(axis=1), cand[np.arange(len(idx)), first], cand[:, 0])
    return out


def continuous(table: AreaTable, dist: np.ndarray, xs, ys, zs, z_tol: float) -> np.ndarray:
    """Distance of each position to the field's target: min over its area and that area's successors
    of (straight step to the area centre + the area's field value)."""
    xs, ys, zs = (np.asarray(v, dtype=float) for v in (xs, ys, zs))
    rows = locate_rows(table, xs, ys, zs, z_tol)
    out = np.full(len(xs), np.nan)
    ok = np.flatnonzero(rows >= 0)
    for start in range(0, len(ok), _CHUNK):
        idx = ok[start:start + _CHUNK]
        cand = np.concatenate([rows[idx, None], table.successors[rows[idx]]], axis=1)
        valid = cand >= 0
        safe = np.where(valid, cand, 0)
        pos = np.c_[xs[idx], ys[idx], zs[idx]][:, None, :]
        d = np.linalg.norm(table.centroids[safe] - pos, axis=2) + dist[safe]
        out[idx] = np.where(valid, d, np.inf).min(axis=1)
    return out


def region_matrix(table: AreaTable, rows: list[int]) -> np.ndarray:
    """Travel distance between every pair of given areas, the shorter of the two directions."""
    to = np.array([distances_to(table, r)[rows] for r in rows])     # to[j, i] = distance from rows[i] to rows[j]
    return np.minimum(to, to.T)
