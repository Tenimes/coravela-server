"""Walking distance between nav areas, without the nav mesh's centre-to-centre zigzag.

The nav mesh's own graph measures a path as hops between area centres. On Ancient most areas are small (1,528 of
1,988 hold a single 48-unit floor point), so those hops zigzag: over 5,314 four-second running stretches in 10 FUT
demos, the centre path between where a player started and where he ended was 1.21 times the route he actually ran
(median; 1.48 at the 95th percentile). Anything that turns travel time into distance on that graph (the fog's
wave) then needs a speed well above the game's 250 u/s to keep up.

Here the graph gets shortcuts: from each area to every area it reaches within WALK_HOPS links (in the mesh's
direction, so drop-downs stay one-way) and WALK_SHORTCUT_U units, when a player could walk the straight line:
nothing of the collision mesh in the way at knee and chest height (WALK_EYE_Z_U), and floor under the line every
WALK_FLOOR_STEP_U (no shortcut over a gap). A shortcut is as long as the straight line. Cached per map.
"""
from __future__ import annotations

import hashlib

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from src import config
from src.data.nav_manager import NavManager
from src.data.view_geometry import CACHE_DIR, tri_path
from src.data.visibility import clear_lines, embree_scene

_WALK: dict[str, tuple[csr_matrix, np.ndarray] | None] = {}


def _candidates(table) -> tuple[np.ndarray, np.ndarray]:
    """(src, dst) area pairs reachable within WALK_HOPS links and WALK_SHORTCUT_U units, not already linked."""
    hops = dijkstra(table.graph, unweighted=True, limit=config.WALK_HOPS)
    src, dst = np.nonzero(np.isfinite(hops) & (hops >= 2))
    flat = np.linalg.norm(table.centroids[dst, :2] - table.centroids[src, :2], axis=1)
    keep = flat <= config.WALK_SHORTCUT_U
    return src[keep], dst[keep]


def _walkable(map_name: str, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """(m,) bool: the straight line from each a to each b (feet positions) is clear at knee and chest height and
    has floor under it all the way."""
    ok = np.ones(len(a), dtype=bool)
    for z in config.WALK_EYE_Z_U:
        lift = np.array([0.0, 0.0, z])
        ok &= clear_lines(map_name, a + lift, b + lift)
    n = np.maximum(np.ceil(np.linalg.norm(b - a, axis=1) / config.WALK_FLOOR_STEP_U).astype(int), 1)
    scene = embree_scene(tri_path(map_name))
    down = np.array([0.0, 0.0, -1.0], dtype=np.float32)
    reach = config.WALK_EYE_Z_U[0] + config.WALK_FLOOR_DROP_U
    for k in range(1, int(n.max())):
        on = ok & (k < n)
        if not on.any():
            break
        f = (k / n[on])[:, None]
        p = (a[on] + (b[on] - a[on]) * f + np.array([0.0, 0.0, config.WALK_EYE_Z_U[0]])).astype(np.float32)
        hit = scene.run(p, np.repeat(down[None], len(p), axis=0), dists=np.full(len(p), reach, dtype=np.float32),
                        query="OCCLUDED")
        ok[np.flatnonzero(on)[hit == -1]] = False          # nothing below: a gap
    return ok


def area_walk(map_name: str) -> tuple[csr_matrix, np.ndarray] | None:
    """(graph, dist): the nav graph with its walkable shortcuts (edge = length in units) and the walking distance
    from each nav area to each other (inf: unreachable); None without the map's collision mesh."""
    if map_name in _WALK:
        return _WALK[map_name]
    if not tri_path(map_name).exists():
        _WALK[map_name] = None
        return None
    table = NavManager.area_table(map_name)
    key = repr((2, config.WALK_HOPS, config.WALK_SHORTCUT_U, config.WALK_EYE_Z_U, config.WALK_FLOOR_STEP_U,
                config.WALK_FLOOR_DROP_U, hashlib.md5(table.centroids.tobytes()).hexdigest()))
    path = CACHE_DIR / f"walk_{map_name}_{hashlib.md5(key.encode()).hexdigest()[:12]}.npz"
    n = len(table.ids)
    if path.exists():
        z = np.load(path)
        _WALK[map_name] = (csr_matrix((z["w"], (z["s"], z["d"])), shape=(n, n)), z["dist"])
        return _WALK[map_name]
    src, dst = _candidates(table)
    c = table.centroids
    ok = _walkable(map_name, c[src], c[dst])
    g = table.graph.tocoo()
    s = np.concatenate([g.row, src[ok]])
    d = np.concatenate([g.col, dst[ok]])
    w = np.concatenate([g.data, np.maximum(np.linalg.norm(c[dst[ok]] - c[src[ok]], axis=1), 1e-6)])
    order = np.lexsort((w, d, s))                           # one edge per pair: the shortest
    s, d, w = s[order], d[order], w[order]
    first = np.r_[True, (np.diff(s) != 0) | (np.diff(d) != 0)]
    s, d, w = s[first], d[first], w[first]
    graph = csr_matrix((w, (s, d)), shape=(n, n))
    dist = dijkstra(graph).astype(np.float32)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    np.savez(path, s=s, d=d, w=w, dist=dist)
    _WALK[map_name] = (graph, dist)
    return _WALK[map_name]


def area_walk_dist(map_name: str) -> np.ndarray | None:
    """(areas, areas) walking distance from each nav area to each other (inf: unreachable)."""
    walk = area_walk(map_name)
    return None if walk is None else walk[1]
