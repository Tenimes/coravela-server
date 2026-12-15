"""Who can see whom across a map: the walkable floor as points, and a sightline table between every pair.

The floor is the nav mesh sampled every CONTROL_GRID_U (a small nav area keeps its centre), each point standing for
its share of the area's floor. A point i sees a point j when the line from a standing eye at i to a standing eye or a
crouched chest at j (CONTROL_BODY_HEIGHT_U) crosses no triangle of awpy's collision mesh, out to CONTROL_SIGHT_MAX_U.
Traced once per map with Embree (embreex) and cached in output/.cache. A player rarely stands on a point: the
engine traces his own eye to what the points around him see (`candidates`, `clear_lines`; on 474 kills the exact
line was open 95 % of the time, the nearest point's only 86 %). Smokes, guns and facing are applied per sample by
src/data/control.py, never here.

Known limit: the collision mesh holds player clips (invisible walls that stop players, not bullets or eyes), so a few
sightlines over a box edge are blocked here that are open in the game.
"""
from __future__ import annotations

import functools
import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from matplotlib.path import Path as MplPath
from scipy.spatial import cKDTree

from src import config
from src.data.nav_field import AreaTable
from src.data.nav_manager import NavManager
from src.data.subregions import load_subregion_map
from src.data.view_geometry import CACHE_DIR, tri_path

_ROWS_PER_BATCH = 64       # source points traced per Embree call (keeps one call's arrays near 50 MB)


@dataclass(frozen=True)
class VisGrid:
    """The floor points of one map and the sightlines between them."""
    map_name: str
    pts: np.ndarray            # (n, 3) floor points, game units
    weight: np.ndarray         # (n,) floor area each point stands for, square units
    area_row: np.ndarray       # (n,) nav AreaTable row of each point
    region: np.ndarray         # (n,) index into `regions`, -1 outside every polygon
    regions: list[str]         # subregion names, the editor's order
    sees: np.ndarray           # (n, n) bool: an eye at i sees a body at j
    tree: cKDTree              # over pts with height scaled by z_weight
    z_weight: float            # CONTROL_Z_WEIGHT when the tree was built

    def nearest(self, xs: np.ndarray, ys: np.ndarray, zs: np.ndarray) -> np.ndarray:
        """The floor point under each position (feet), preferring points on the same level."""
        q = np.column_stack([xs, ys, np.asarray(zs, dtype=float) * self.z_weight])
        return self.tree.query(q)[1].astype(np.int64)

    def candidates(self, x: float, y: float, z: float) -> np.ndarray:
        """Points that may be in sight from a player standing at (x, y, z): those seen from any of the
        CONTROL_NEAR_POINTS floor points around him (he stands between them; src/data/control.py traces each)."""
        near = self.tree.query([x, y, z * self.z_weight], k=config.CONTROL_NEAR_POINTS)[1]
        return np.nonzero(self.sees[np.atleast_1d(near)].any(axis=0))[0]


def _area_points(table: AreaTable, grid: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(points, area row, weight): a grid inside each footprint, its centre when no grid point falls inside."""
    pts, rows, weights = [], [], []
    for row in range(len(table.ids)):
        corners = table.corners[row]
        corners = corners[np.r_[True, np.any(np.diff(corners, axis=0) != 0, axis=1)]]   # drop the padding
        lo, hi = corners.min(axis=0), corners.max(axis=0)
        gx = np.arange(np.ceil(lo[0] / grid) * grid, hi[0] + 1e-6, grid)
        gy = np.arange(np.ceil(lo[1] / grid) * grid, hi[1] + 1e-6, grid)
        xy = np.array(np.meshgrid(gx, gy)).reshape(2, -1).T if len(gx) and len(gy) else np.empty((0, 2))
        if len(xy):
            xy = xy[MplPath(corners).contains_points(xy)]
        if not len(xy):
            xy = table.centroids[row, :2][None]
        pts.append(np.column_stack([xy, _plane_z(table, row, xy)]))
        rows.append(np.full(len(xy), row))
        weights.append(np.full(len(xy), table.size[row] / len(xy)))
    return np.vstack(pts), np.concatenate(rows), np.concatenate(weights)


def _plane_z(table: AreaTable, row: int, xy: np.ndarray) -> np.ndarray:
    """Floor height under xy: the least-squares plane through the area's corners (a nav area is flat or one
    slope), kept within the corners' heights."""
    c, zc = table.corners[row], table.corner_z[row]
    if np.ptp(zc) < 1.0:
        return np.full(len(xy), float(zc.mean()))
    coef = np.linalg.lstsq(np.column_stack([c, np.ones(len(c))]), zc, rcond=None)[0]
    return np.clip(xy @ coef[:2] + coef[2], zc.min(), zc.max())


@functools.lru_cache(maxsize=2)
def embree_scene(mesh_path: Path):
    from embreex import rtcore_scene as rtcs                 # only area control needs Embree
    from embreex.mesh_construction import TriangleMesh
    scene = rtcs.EmbreeScene()
    TriangleMesh(scene, np.fromfile(mesh_path, dtype=np.float32).reshape(-1, 3, 3))
    return scene


def clear_lines(map_name: str, starts: np.ndarray, ends: np.ndarray) -> np.ndarray:
    """(m,) bool: nothing of the collision mesh between each start and end (game units)."""
    d = np.asarray(ends, dtype=float) - starts
    length = np.linalg.norm(d, axis=1)
    out = length <= 1.0
    far = ~out
    if far.any():
        hit = embree_scene(tri_path(map_name)).run(np.asarray(starts, dtype=np.float32)[far],
                                             (d[far] / length[far, None]).astype(np.float32),
                                             dists=(length[far] - 1.0).astype(np.float32), query="OCCLUDED")
        out[far] = hit == -1
    return out


def _trace(mesh_path: Path, pts: np.ndarray) -> np.ndarray:
    """sees[i, j]: from a standing eye at i, a standing eye or a crouched chest at j is in clear line."""
    scene = embree_scene(mesh_path)
    n = len(pts)
    eye = pts + [0.0, 0.0, config.GAME_EYE_HEIGHT_U]
    sees = np.zeros((n, n), dtype=bool)
    for lo in range(0, n, _ROWS_PER_BATCH):
        src = np.arange(lo, min(n, lo + _ROWS_PER_BATCH))
        for height in (config.GAME_EYE_HEIGHT_U, config.CONTROL_BODY_HEIGHT_U):
            d = (pts + [0.0, 0.0, height])[None, :, :] - eye[src][:, None, :]
            length = np.linalg.norm(d, axis=2)
            todo = (length > 1e-3) & (length <= config.CONTROL_SIGHT_MAX_U) & ~sees[src]
            i, j = np.nonzero(todo)
            if not len(i):
                continue
            ln = length[i, j]
            hit = scene.run(eye[src][i].astype(np.float32), (d[i, j] / ln[:, None]).astype(np.float32),
                            dists=(ln - 1.0).astype(np.float32), query="OCCLUDED")
            sees[src[i[hit == -1]], j[hit == -1]] = True
        sees[src, src] = True
    return sees


def _region_index(map_name: str, pts: np.ndarray) -> tuple[np.ndarray, list[str]]:
    sr = load_subregion_map(map_name)
    if sr is None:
        return np.full(len(pts), -1), []
    names = [r.name for r in sr.all_regions]
    found = sr.find_subregions_vectorized(pts[:, 0], pts[:, 1], pts[:, 2])
    index = {n: i for i, n in enumerate(names)}
    return np.array([index.get(f, -1) for f in found], dtype=np.int64), names


def _cache_file(map_name: str, mesh_path: Path, pts: np.ndarray) -> Path:
    """Keyed by the mesh file, the floor points themselves (any nav or grid change moves them) and the heights."""
    stat = mesh_path.stat()
    key = (stat.st_size, stat.st_mtime, hashlib.md5(pts.tobytes()).hexdigest(), config.CONTROL_BODY_HEIGHT_U,
           config.CONTROL_SIGHT_MAX_U, config.GAME_EYE_HEIGHT_U)
    return CACHE_DIR / f"vis_{map_name}_{hashlib.md5(repr(key).encode()).hexdigest()[:12]}.npz"


@functools.lru_cache(maxsize=2)
def vis_grid(map_name: str) -> VisGrid | None:
    """The map's floor points and sightlines (traced once, then read from output/.cache); None without a mesh."""
    mesh = tri_path(map_name)
    if not mesh.exists():
        print(f"[vis] no collision mesh for {map_name} ({mesh}); run `awpy get tris`")
        return None
    table = NavManager.area_table(map_name)
    pts, rows, weight = _area_points(table, config.CONTROL_GRID_U)
    cache = _cache_file(map_name, mesh, pts)
    sees = None
    if cache.exists():
        with np.load(cache) as z:
            sees = np.unpackbits(z["sees"], axis=1, count=len(pts)).astype(bool)
        if sees.shape != (len(pts), len(pts)):      # cut short or written by other code: trace again
            sees = None
    if sees is None:
        print(f"[vis] tracing {len(pts)} floor points of {map_name} (once per map)")
        sees = _trace(mesh, pts)
        cache.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(cache, sees=np.packbits(sees, axis=1))
    region, names = _region_index(map_name, pts)
    tree = cKDTree(np.column_stack([pts[:, :2], pts[:, 2] * config.CONTROL_Z_WEIGHT]))
    return VisGrid(map_name, pts, weight, rows, region, names, sees, tree, config.CONTROL_Z_WEIGHT)
