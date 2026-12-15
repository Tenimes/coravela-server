import atexit
import hashlib
import os
import pickle
from dataclasses import dataclass
from pathlib import Path

import awpy.data
import numpy as np
from awpy.nav import Nav

from src import config
from src.data.nav_field import (AreaTable, all_pairs, build_area_table, continuous, distances_to, footprint_row, locate_rows,
                                region_matrix, route_rows)


@dataclass(frozen=True)
class NavField:
    """Travel distance from every nav area (AreaTable row) to one anchor area, in game units."""
    map_name: str
    anchor_xy: tuple[float, float]
    anchor_row: int
    dist: np.ndarray

class NavManager:
    """Manages loading and caching of awpy Nav meshes for distance calculations.
    
    Caches are aggressive: since demo positions are fixed data, the first call
    for any position computes the result and all subsequent calls are O(1) lookups.
    This means the first recompute pays the cost, but all following recomputes
    with the same demo data are essentially instant.
    """
    
    _cache = {}           # map_name → Nav object
    _area_cache = {}      # (map_name, x_int, y_int, z_int) → area_id
    _path_cache = {}      # (map_name, start_area_id, end_area_id) → distance
    _kdtrees = {}         # map_name -> (cKDTree, [area_ids])
    _cache_loaded = False
    _cache_dir = None

    @classmethod
    def _cache_dir_path(cls) -> Path:
        if cls._cache_dir is None:
            d = config.OUTPUT_DIR / "nav_cache"
            d.mkdir(parents=True, exist_ok=True)
            cls._cache_dir = d
        return cls._cache_dir

    @classmethod
    def _cache_file(cls) -> Path:
        return cls._cache_dir_path() / "nav_cache.pkl"

    @classmethod
    def load_cache(cls) -> None:
        if cls._cache_loaded:
            return
        path = cls._cache_file()
        if not path.exists():
            cls._cache_loaded = True
            return
        try:
            with open(path, "rb") as f:
                data = pickle.load(f)
            cls._area_cache = data.get("area_cache", {})
            cls._path_cache = data.get("path_cache", {})
            print(f"[NavManager] loaded nav cache: area={len(cls._area_cache)} path={len(cls._path_cache)}")
        except Exception as e:
            print(f"[NavManager] failed to load nav cache: {e}")
        cls._cache_loaded = True

    @classmethod
    def save_cache(cls) -> None:
        if not cls._area_cache and not cls._path_cache:
            return
        path = cls._cache_file()
        try:
            tmp = path.with_name(f"{path.stem}.{os.getpid()}.tmp")     # processes may save it at once
            with open(tmp, "wb") as f:
                pickle.dump({"area_cache": cls._area_cache, "path_cache": cls._path_cache}, f, protocol=pickle.HIGHEST_PROTOCOL)
            os.replace(tmp, path)
            print(f"[NavManager] saved nav cache: area={len(cls._area_cache)} path={len(cls._path_cache)}")
        except Exception as e:
            print(f"[NavManager] failed to save nav cache: {e}")

    @classmethod
    def cache_sizes(cls) -> tuple[int, int]:
        cls.load_cache()
        return len(cls._area_cache), len(cls._path_cache)

    @classmethod
    def cache_since(cls, sizes: tuple[int, int]) -> dict:
        """The entries added since `cache_sizes` gave `sizes` (dicts keep insertion order), for `merge_cache`: a
        worker process ends without saving its cache, so it hands these to its parent."""
        return {"area_cache": dict(list(cls._area_cache.items())[sizes[0]:]),
                "path_cache": dict(list(cls._path_cache.items())[sizes[1]:])}

    @classmethod
    def merge_cache(cls, entries: dict) -> None:
        cls.load_cache()
        cls._area_cache.update(entries.get("area_cache", {}))
        cls._path_cache.update(entries.get("path_cache", {}))

    @classmethod
    def get_nav(cls, map_name: str) -> Nav | None:
        cls.load_cache()
        if map_name in cls._cache:
            return cls._cache[map_name]
            
        nav_path = os.path.join(awpy.data.NAVS_DIR, f"{map_name}.json")
        if not os.path.exists(nav_path):
            cls._cache[map_name] = None
            return None
            
        try:
            nav = Nav.from_json(nav_path)
            cls._cache[map_name] = nav
            return nav
        except Exception as e:
            print(f"[NavManager] Failed to load {map_name} nav mesh: {e}")
            cls._cache[map_name] = None
            return None

    @classmethod
    def get_kdtree(cls, map_name: str, nav: Nav):
        if map_name in cls._kdtrees:
            return cls._kdtrees[map_name]
        
        from scipy.spatial import cKDTree
        
        area_ids = list(nav.areas.keys())
        points = np.array([[nav.areas[aid].centroid.x, nav.areas[aid].centroid.y, nav.areas[aid].centroid.z] for aid in area_ids])
        
        tree = cKDTree(points)
        cls._kdtrees[map_name] = (tree, area_ids)
        return tree, area_ids

    @classmethod
    def find_nearest_area_id(cls, nav: Nav, map_name: str, x: float, y: float, z: float) -> int:
        # Round to nearest integer for cache key (game units, ~1 unit precision is fine)
        key = (map_name, int(round(x)), int(round(y)), int(round(z)))
        if key in cls._area_cache:
            return cls._area_cache[key]
        
        tree, area_ids = cls.get_kdtree(map_name, nav)
        _, idx = tree.query([x, y, z])
        best_id = area_ids[idx]
        
        cls._area_cache[key] = best_id
        return best_id

    @classmethod
    def _path_distance(cls, nav: Nav, map_name: str, start_id: int, end_id: int) -> float:
        """Cached pathfinding between two area IDs."""
        if start_id == end_id:
            return 0.0
        key = (map_name, start_id, end_id)
        if key in cls._path_cache:
            return cls._path_cache[key]
        
        path = nav.find_path(start_id, end_id, weight='dist')
        if not path:
            cls._path_cache[key] = -1.0
            return -1.0
        
        dist = 0.0
        for i in range(1, len(path)):
            dx = path[i].centroid.x - path[i-1].centroid.x
            dy = path[i].centroid.y - path[i-1].centroid.y
            dz = path[i].centroid.z - path[i-1].centroid.z
            dist += (dx**2 + dy**2 + dz**2)**0.5
        
        cls._path_cache[key] = dist
        return dist

    @classmethod
    def get_nav_distance(cls, map_name: str, p1: tuple[float, float, float], p2: tuple[float, float, float]) -> float:
        """Returns the walking distance between p1 and p2 using the NavMesh.
        
        Results are cached: same positions always return the same distance instantly.
        Returns -1.0 if path not found.
        """
        nav = cls.get_nav(map_name)
        if not nav:
            return -1.0
            
        start_id = cls.find_nearest_area_id(nav, map_name, p1[0], p1[1], p1[2])
        end_id = cls.find_nearest_area_id(nav, map_name, p2[0], p2[1], p2[2])
        
        if start_id == -1 or end_id == -1:
            return -1.0
        
        return cls._path_distance(nav, map_name, start_id, end_id)

    # ── many-to-one distances (layer 2): see src/data/nav_field.py ───────────

    _tables = {}          # map_name -> AreaTable
    _fields = {}          # (map_name, anchor x, anchor y) -> NavField
    _all_pairs = {}       # map_name -> (n, n) float32

    @classmethod
    def area_table(cls, map_name: str) -> AreaTable:
        """The map's nav areas as arrays. Raises when the nav file is missing (layer 2 cannot run without it)."""
        if map_name not in cls._tables:
            nav = cls.get_nav(map_name)
            if nav is None:
                raise FileNotFoundError(f"No NavMesh for {map_name} in {awpy.data.NAVS_DIR}: run `awpy get navs`")
            cls._tables[map_name] = build_area_table(nav)
        return cls._tables[map_name]

    @classmethod
    def nav_field(cls, map_name: str, anchor_xy: tuple[float, float]) -> NavField:
        """Travel distance from every nav area to the anchor point (e.g. a site's centre). The anchor's area
        is the largest one under that XY point, so the result does not depend on any demo. Cached in memory
        and in output/nav_cache (keyed by the nav file's size and date, so a new mesh rebuilds it)."""
        key = (map_name, round(anchor_xy[0]), round(anchor_xy[1]))
        if key not in cls._fields:
            table = cls.area_table(map_name)
            row = footprint_row(table, *anchor_xy)
            path = cls._field_file(map_name, key[1], key[2])
            dist = np.load(path) if path.exists() else distances_to(table, row)
            if not path.exists():
                np.save(path, dist)
            cls._fields[key] = NavField(map_name, anchor_xy, row, dist)
        return cls._fields[key]

    @classmethod
    def nav_route(cls, map_name: str, a_xy: tuple[float, float], b_xy: tuple[float, float]) -> np.ndarray | None:
        """The walk from a to b on the NavMesh as XY points (game units): a, the centres of the areas between, b.
        Each end's area is the largest under it (no height: a drawn route has none). None without a nav file or a
        path."""
        if cls.get_nav(map_name) is None:
            return None
        table = cls.area_table(map_name)
        rows = route_rows(table, footprint_row(table, *a_xy), footprint_row(table, *b_xy))
        if not rows:
            return None
        mid = table.centroids[rows[1:-1], :2]
        return np.vstack([np.asarray(a_xy, dtype=float)[None], mid, np.asarray(b_xy, dtype=float)[None]])

    @classmethod
    def all_pairs(cls, map_name: str) -> np.ndarray:
        """Travel distance between every two nav areas (AreaTable rows), the shorter direction; (n, n) float32.
        About a second and 16 MB on Ancient; cached in memory and in output/nav_cache like nav_field."""
        if map_name not in cls._all_pairs:
            path = cls._cache_dir_path() / f"{map_name}_all_pairs_{cls._mesh_tag(map_name)}.npy"
            dist = np.load(path) if path.exists() else all_pairs(cls.area_table(map_name))
            if not path.exists():
                np.save(path, dist)
            cls._all_pairs[map_name] = dist
        return cls._all_pairs[map_name]

    @classmethod
    def _mesh_tag(cls, map_name: str) -> str:
        """The nav file's size and date, so a new mesh rebuilds every cached array."""
        stat = os.stat(os.path.join(awpy.data.NAVS_DIR, f"{map_name}.json"))
        return hashlib.md5(f"{stat.st_size}|{stat.st_mtime}".encode()).hexdigest()[:8]

    @classmethod
    def _field_file(cls, map_name: str, x: int, y: int) -> Path:
        return cls._cache_dir_path() / f"{map_name}_field_{x}_{y}_{cls._mesh_tag(map_name)}.npy"

    @classmethod
    def area_ids(cls, map_name: str, xs, ys, zs) -> np.ndarray:
        """Nav area id containing each position (nearest area when none contains it; -1 when non-finite)."""
        table = cls.area_table(map_name)
        rows = locate_rows(table, xs, ys, zs, config.AREA_Z_TOL_U)
        return np.where(rows >= 0, table.ids[np.maximum(rows, 0)], -1)

    @classmethod
    def continuous_distance(cls, field: NavField, xs, ys, zs) -> np.ndarray:
        """Travel distance of each position to the field's anchor (inf = unreachable, nan = no position)."""
        return continuous(cls.area_table(field.map_name), field.dist, xs, ys, zs, config.AREA_Z_TOL_U)

    @classmethod
    def region_matrix(cls, map_name: str, points: list[tuple[float, float]]) -> np.ndarray:
        """Travel distance between every pair of points (region centres), the shorter direction of the two."""
        table = cls.area_table(map_name)
        return region_matrix(table, [footprint_row(table, x, y) for x, y in points])

    @classmethod
    def cache_stats(cls) -> dict:
        """Return cache hit statistics."""
        return {
            "area_cache_size": len(cls._area_cache),
            "path_cache_size": len(cls._path_cache),
        }


atexit.register(NavManager.save_cache)
