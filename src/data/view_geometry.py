"""How far a player can see along the view: distance to the first wall or floor, from the map's collision mesh.

awpy ships each map's collision triangles as a `.tri` file (raw float32, 9 per triangle). Its own ray checker
is pure Python and far too slow for every sample of a demo, so the surface is sampled once per map as points
about VIEW_SURFACE_SPACING_U apart and put in a KD-tree; a ray then steps forward VIEW_RAY_STEP_U at a time and
hits where a surface point lies within one step of it. Accuracy is about one step (checked: looking straight
down from eye height lands at 62 u for a true 64 u). The collision mesh also holds player clips, which block
movement but not sight, so a ray can stop at an invisible wall.

Cost (Ancient, a whole demo of ~120k living samples, 8 cores): building the tree takes ~11 s, so it is pickled
next to the parsed demos and loads in under a second; the queries run on every core; and each demo's
distances are cached by (tick, steamid), so reloading a demo (or a different --rounds subset of it) traces
only the samples it has not seen. Stepping by the distance to the nearest surface (sphere tracing) was tried
and was slower: unbounded nearest-point queries cost more than the short-radius ones saved.
"""
from __future__ import annotations

import functools
import hashlib
import pickle
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from src import config
from src.parsing.stamp import demo_stamp

CACHE_DIR = config.OUTPUT_DIR / ".cache"     # the parsed demos' folder (src/pipeline.py)
SPREAD_PASSES = 5                           # crosshair + left, right, up, down (open_view_distance)


def tri_path(map_name: str) -> Path:
    import awpy.data
    return Path(awpy.data.TRIS_DIR) / f"{map_name}.tri"


def _tag(*parts) -> str:
    return hashlib.md5(repr(parts).encode()).hexdigest()[:12]


def _tree_cache_file(map_name: str, mesh: Path) -> Path | None:
    stat = mesh.stat()
    return CACHE_DIR / f"view_surface_{map_name}_{_tag(stat.st_size, stat.st_mtime, config.VIEW_SURFACE_SPACING_U)}.pkl"


@functools.lru_cache(maxsize=1)
def surface_tree(map_name: str) -> cKDTree | None:
    """KD-tree over points sampled on the map's collision surface (disk-cached); None when the map has no mesh."""
    mesh = tri_path(map_name)
    if not mesh.exists():
        print(f"[view] no collision mesh for {map_name} ({mesh}); run `awpy get tris`")
        return None
    cache = _tree_cache_file(map_name, mesh)
    if cache is not None and cache.exists():
        try:
            return pickle.loads(cache.read_bytes())
        except Exception as exc:          # written by another scipy version, or cut short: rebuild it
            print(f"[view] rebuilding the surface cache ({type(exc).__name__})")
    tree = _build_tree(mesh)
    if cache is not None:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(pickle.dumps(tree, protocol=5))
    return tree


def _build_tree(mesh: Path) -> cKDTree:
    tri = np.fromfile(mesh, dtype=np.float32).reshape(-1, 3, 3).astype(np.float64)
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    # about two points per spacing^2 of area, at least one per triangle; seeded so every run builds the same cloud
    n = np.maximum(1, np.ceil(2.0 * area / config.VIEW_SURFACE_SPACING_U ** 2)).astype(np.int64)
    idx = np.repeat(np.arange(len(tri)), n)
    rng = np.random.default_rng(0)
    u, v = rng.random(len(idx)), rng.random(len(idx))
    outside = u + v > 1.0                    # fold into the triangle
    u[outside], v[outside] = 1.0 - u[outside], 1.0 - v[outside]
    return cKDTree(a[idx] + u[:, None] * (b[idx] - a[idx]) + v[:, None] * (c[idx] - a[idx]))


def view_directions(yaw_deg: np.ndarray, pitch_deg: np.ndarray) -> np.ndarray:
    """Unit view vectors. Source angles: yaw 0 = +X counter-clockwise, positive pitch looks DOWN."""
    yaw, pitch = np.radians(yaw_deg), np.radians(pitch_deg)
    return np.stack([np.cos(pitch) * np.cos(yaw), np.cos(pitch) * np.sin(yaw), -np.sin(pitch)], axis=1)


def open_view_distance_cached(map_name: str, demo_path: Path | None, ident: pd.DataFrame | None,
                              eyes: np.ndarray, yaw_deg: np.ndarray, pitch_deg: np.ndarray,
                              progress: Callable[[int, int], None] | None = None) -> np.ndarray | None:
    """open_view_distance with a per-demo disk cache keyed by `ident` (columns tick, steamid; one row per eye).
    Without a demo path or ident it simply traces everything."""
    cache = _view_cache_file(map_name, demo_path) if ident is not None else None
    if cache is None:
        return open_view_distance(map_name, eyes, yaw_deg, pitch_deg, progress)
    ident = ident.reset_index(drop=True)
    old = pd.read_parquet(cache) if cache.exists() else None
    out = (ident.merge(old, on=["tick", "steamid"], how="left")["view_dist"].to_numpy(dtype=float)
           if old is not None else np.full(len(ident), np.nan))
    todo = np.flatnonzero(np.isnan(out))      # traced rows are never NaN (open = inf)
    if todo.size:
        traced = open_view_distance(map_name, eyes[todo], yaw_deg[todo], pitch_deg[todo], progress)
        if traced is None:
            return None
        out[todo] = traced
        new = ident.iloc[todo].assign(view_dist=traced)
        cache.parent.mkdir(parents=True, exist_ok=True)
        (pd.concat([old, new], ignore_index=True) if old is not None else new).to_parquet(cache, index=False)
    return out


def _view_cache_file(map_name: str, demo_path: Path | None) -> Path | None:
    mesh = tri_path(map_name) if map_name else None
    if demo_path is None or mesh is None or not mesh.exists() or not Path(demo_path).exists():
        return None
    tri = mesh.stat()
    tag = _tag(demo_stamp(demo_path), tri.st_size, tri.st_mtime,
               config.VIEW_SURFACE_SPACING_U, config.VIEW_RAY_STEP_U, config.VIEW_RAY_RANGE_U,
               config.VIEW_SPREAD_YAW_DEG, config.VIEW_SPREAD_PITCH_DEG,
               config.GAME_EYE_HEIGHT_U, config.GAME_EYE_HEIGHT_DUCK_U)
    return CACHE_DIR / f"view_{Path(demo_path).stem}_{tag}.parquet"


def open_view_distance(map_name: str, eyes: np.ndarray, yaw_deg: np.ndarray, pitch_deg: np.ndarray,
                       progress: Callable[[int, int], None] | None = None) -> np.ndarray | None:
    """How far the player can see anywhere across the middle of the view: the farthest first-surface distance of
    the crosshair ray and four rays VIEW_SPREAD_YAW_DEG left/right and VIEW_SPREAD_PITCH_DEG up/down (inf = open).
    A crosshair resting on a corner with open space beside it is therefore not "blocked". The side rays are only
    traced where the crosshair ray already hits something: elsewhere the answer is open anyway."""
    out = view_distances(map_name, eyes, view_directions(yaw_deg, pitch_deg))
    if out is None:
        return None
    if progress:
        progress(1, SPREAD_PASSES)
    rows = np.flatnonzero(np.isfinite(out))
    sy, sp = config.VIEW_SPREAD_YAW_DEG, config.VIEW_SPREAD_PITCH_DEG
    for k, (dy, dp) in enumerate(((sy, 0.0), (-sy, 0.0), (0.0, -sp), (0.0, sp)), start=2):
        if rows.size:
            side = view_distances(map_name, eyes[rows], view_directions(yaw_deg[rows] + dy,
                                                                        np.clip(pitch_deg[rows] + dp, -89.0, 89.0)))
            out[rows] = np.maximum(out[rows], side)
            rows = rows[np.isfinite(side)]
        if progress:
            progress(k, SPREAD_PASSES)
    return out


def view_distances(map_name: str, eyes: np.ndarray, dirs: np.ndarray) -> np.ndarray | None:
    """Distance along each ray to the first surface, inf when none within VIEW_RAY_RANGE_U; None without a mesh."""
    tree = surface_tree(map_name) if map_name else None
    if tree is None:
        return None
    step = config.VIEW_RAY_STEP_U
    out = np.full(len(eyes), np.inf)
    open_rays = np.arange(len(eyes))
    for s in np.arange(step, config.VIEW_RAY_RANGE_U + 1e-9, step):
        if open_rays.size == 0:
            break
        d, _ = tree.query(eyes[open_rays] + dirs[open_rays] * s, k=1, distance_upper_bound=step, workers=-1)
        hit = np.isfinite(d)
        out[open_rays[hit]] = s
        open_rays = open_rays[~hit]
    return out
