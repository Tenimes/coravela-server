"""Subregion polygon resolver — loads polygon data from database/sub_regions/.

Provides point-in-polygon testing to determine which subregion a player is in,
and whether that subregion is a terminal point for a given side.
"""

from __future__ import annotations

import json
from pathlib import Path
from matplotlib.path import Path as MplPath
import numpy as np

from src import config

SUB_REGIONS_DIR = config.DATABASE_DIR / "sub_regions"
# The regions that stand for each site and the T spawn: the one with this name, else the largest region of the
# Valve place (parent_region), for a map whose editor named them otherwise (Anubis's A site is "A-Side")
ANCHOR_NAMES = {"A": "A-Site", "B": "B-Site", "T": "T-Spawn"}
ANCHOR_PLACES = {"A": "BombsiteA", "B": "BombsiteB", "T": "TSpawn"}


def _area(polygon: list) -> float:
    """A polygon's area (shoelace)."""
    xy = np.asarray(polygon, dtype=float)
    x, y = xy[:, 0], xy[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1))))


class SubRegion:
    """Single subregion with polygon and metadata."""

    __slots__ = ("id", "name", "parent_region", "polygon", "mpl_path",
                 "affinity", "flag", "zone_type", "terminal_point", "connections", "entrance", "z_min", "z_max")

    def __init__(self, data: dict):
        self.id: str = data["id"]
        self.name: str = data["name"]
        self.parent_region: str = data.get("parent_region", "")
        self.polygon: list[list[float]] = data["polygon"]
        self.mpl_path: MplPath = MplPath(np.array(self.polygon))
        self.affinity: str = data.get("affinity", data.get("side_affinity", "contested"))
        self.flag: str = data.get("flag", "none")  # none | A | B | Mid
        self.zone_type: str = data.get("zone_type", "")
        self.terminal_point: str | None = data.get("terminal_point", None)
        self.connections: list[str] = data.get("connections", [])
        # Id of the subregion this one is an entrance to; None = not an entrance.
        entrance = data.get("entrance", "none")
        self.entrance: str | None = None if entrance in ("none", "", None) else entrance
        # Floor heights (game units) for maps with areas stacked on top of each other (Nuke): a position inside the
        # polygon belongs here only when its Z is within [z_min, z_max]. None = any height (every Ancient region).
        self.z_min: float | None = _height(data.get("z_min"))
        self.z_max: float | None = _height(data.get("z_max"))

    def at_height(self, zs: np.ndarray) -> np.ndarray:
        """(n,) bool: these heights are on this region's floor (always true without a height range)."""
        zs = np.asarray(zs, dtype=float)
        ok = np.ones(zs.shape, dtype=bool)
        if self.z_min is not None:
            ok &= zs >= self.z_min
        if self.z_max is not None:
            ok &= zs <= self.z_max
        return ok

    def contains(self, x: float, y: float) -> bool:
        """Check if game coordinate (x, y) is inside this polygon."""
        return bool(self.mpl_path.contains_point((x, y)))

    @property
    def centroid(self) -> tuple[float, float, float]:
        """Calculates the geometric center of the polygon (Z is assumed 0.0 unless provided)."""
        pts = np.array(self.polygon)
        cx = float(np.mean(pts[:, 0]))
        cy = float(np.mean(pts[:, 1]))
        # We don't have Z in the 2D polygon data from the frontend, but we'll return 0.0 as fallback.
        # When finding nearest NavArea, the X, Y will be accurate and Z=0 will still likely find the ground level area.
        return (cx, cy, 0.0)


class SubRegionMap:
    """All subregions for a map, with terminal polygon lookup."""

    def __init__(self, map_name: str, regions: list[SubRegion]):
        self.map_name = map_name
        self._regions = regions
        self._floor_z: dict[str, float] | None = None

        # Pre-build terminal lists per side
        self._terminal_ct = [r for r in regions if r.terminal_point == "ct"]
        self._terminal_t = [r for r in regions if r.terminal_point == "t"]

    @property
    def all_regions(self) -> list[SubRegion]:
        return self._regions

    def anchor_name(self, key: str) -> str | None:
        """The region standing for site "A" / "B" or the "T" spawn: ANCHOR_NAMES, else in its place (ANCHOR_PLACES) the
        largest region named a site ("B-Site", not "B-Side"), else its largest region; None when the map has neither."""
        if any(r.name == ANCHOR_NAMES[key] for r in self._regions):
            return ANCHOR_NAMES[key]
        group = [r for r in self._regions if r.parent_region == ANCHOR_PLACES[key]]
        named = [r for r in group if "site" in r.name.lower()] if key in ("A", "B") else []
        return max(named or group, key=lambda r: _area(r.polygon)).name if group else None

    def get_centroid(self, name: str) -> tuple[float, float, float] | None:
        """Finds a subregion by exact name and returns its centroid."""
        for r in self.all_regions:
            if r.name == name:
                return r.centroid
        return None

    def terminal_regions(self, side: str) -> list[SubRegion]:
        """Get terminal subregions for a side ('CT' or 'T')."""
        if side == "CT":
            return self._terminal_ct
        return self._terminal_t

    def floor_z(self) -> dict[str, float]:
        """Each region's typical floor height: the size-weighted mean height of the NavMesh areas whose centre lies in
        it at its height and in no other region (all of its areas when every one is shared). Overlapping polygons drawn without a
        height range (the bridge over Anubis's canal) are told apart by it. Built once per map, only when a lookup
        with heights meets an overlap; {} without a NavMesh."""
        if self._floor_z is None:
            from src.data.nav_manager import NavManager
            try:
                table = NavManager.area_table(self.map_name)
            except FileNotFoundError:
                self._floor_z = {}
                return self._floor_z
            # a region with a height range only owns the areas on its floor (Nuke's roof over Lobby)
            inside = np.array([r.mpl_path.contains_points(table.centroids[:, :2]) & r.at_height(table.centroids[:, 2])
                               for r in self._regions])
            alone = inside & (inside.sum(axis=0) == 1)
            self._floor_z = {}
            for r, own, any_ in zip(self._regions, alone, inside):
                rows = own if own.any() else any_
                if rows.any():
                    self._floor_z[r.name] = float(np.average(table.centroids[rows, 2], weights=table.size[rows]))
        return self._floor_z

    def find_subregion(self, x: float, y: float, z: float | None = None) -> SubRegion | None:
        """Find which subregion contains (x, y) (at height z, for regions with a floor range). None if outside all.
        Where polygons overlap, the region whose floor_z is nearest z wins; without z (or a floor), the first listed."""
        names = self.find_subregions_vectorized(np.array([x]), np.array([y]), None if z is None else np.array([z]))
        return next((r for r in self._regions if r.name == names[0]), None)

    def find_subregions_vectorized(self, xs: np.ndarray, ys: np.ndarray, zs: np.ndarray | None = None) -> np.ndarray:
        """Vectorized mapping of an array of coordinates to subregion names; with `zs`, regions with a floor range
        (z_min / z_max) only take the positions at their height, and where polygons overlap the region whose floor_z
        is nearest the position's height wins. Without `zs` (or a floor), the first region listed wins."""
        points = np.column_stack((xs, ys))
        holder = np.full(len(xs), -1)                        # index of the region each position is given to
        for i, r in enumerate(self._regions):
            mask = r.mpl_path.contains_points(points)
            if zs is not None:
                mask &= r.at_height(zs)
            both = mask & (holder >= 0)
            if zs is not None and both.any():
                holder[both] = self._nearer_floor(holder[both], i, np.asarray(zs, dtype=float)[both])
            holder[mask & (holder < 0)] = i
        names = np.array([r.name for r in self._regions] + ["Unknown"], dtype=object)
        return names[holder]

    def _nearer_floor(self, held: np.ndarray, i: int, zs: np.ndarray) -> np.ndarray:
        """For positions inside region i and already given to `held`: the one whose floor_z is nearer each height
        (ties and regions without a floor keep the earlier region)."""
        floors = self.floor_z()
        mine = floors.get(self._regions[i].name)
        if mine is None:
            return held
        theirs = np.array([floors.get(self._regions[h].name, np.nan) for h in held])
        nearer = np.abs(zs - mine) < np.abs(zs - theirs)     # NaN compares False: the earlier region keeps it
        return np.where(nearer, i, held)

    def is_terminal(self, x: float, y: float, side: str) -> tuple[bool, str | None]:
        """Check if (x, y) is inside a terminal polygon for the given side.

        Returns (is_terminal, subregion_name or None).
        """
        terminals = self.terminal_regions(side)
        for r in terminals:
            if r.contains(x, y):
                return True, r.name
        return False, None


def _height(value) -> float | None:
    """A floor height from the editor's JSON: a number, or None for empty / missing."""
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def load_subregion_map(map_name: str) -> SubRegionMap | None:
    """Load subregion polygons for a map. Returns None if file doesn't exist."""
    path = SUB_REGIONS_DIR / f"{map_name}_subregions.json"
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    regions = [SubRegion(sr) for sr in data.get("sub_regions", [])]
    return SubRegionMap(map_name, regions)
