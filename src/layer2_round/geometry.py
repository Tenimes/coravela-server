"""Map geometry the round reading needs: site zones, anchors and travel distances.

Two builds of the same object:
  nav_geometry(tmap)   real demos: NavMesh travel distances (NavManager.nav_field, AGENTS 1.7)
  flat_geometry(tmap)  the simulator and tests without a nav file: straight-line distances
Travel distance is the only separation measure between players: walls make straight lines wrong on
real maps (Cave to Lower T is ~850 u through the air, ~1570 u on foot).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from src.data.nav_field import footprint_row
from src.data.nav_manager import NavManager
from src.data.site_geometry import SiteZones
from src.layer2_round.tactical_map import SITES, TacticalMap

ANCHORS = ("A", "B", "T")                         # the sites and the T spawn (SubRegionMap.anchor_name)


@dataclass
class Geometry:
    tmap: TacticalMap
    zones: SiteZones
    rn: np.ndarray                                    # region x region travel distance (shorter direction)
    t_spawn_to_site: dict[str, float]                 # D_S: travel distance from T spawn to each site
    distance: Callable[[str, np.ndarray], np.ndarray]  # (site, positions (n, 3)) -> distance, inf = no path

    def between(self, a: str, b: str) -> float:
        """Travel distance between two regions (inf when either is unknown)."""
        i, j = self.tmap.index.get(a), self.tmap.index.get(b)
        return float(self.rn[i, j]) if i is not None and j is not None else float("inf")

    def navd(self, site: str, xyz: np.ndarray, regions: np.ndarray) -> np.ndarray:
        """Distance of each position to the site; an unreachable position falls back to the region matrix."""
        d = self.distance(site, xyz)
        bad = np.isinf(d)
        if bad.any():
            d = d.copy()
            anchor = self.tmap.sr_map.anchor_name(site)
            d[bad] = [self.between(str(r), anchor) for r in regions[bad]]
        return d


def _anchors(tmap: TacticalMap) -> dict[str, tuple[float, float]]:
    names = {k: tmap.sr_map.anchor_name(k) for k in ANCHORS}
    missing = [k for k, n in names.items() if n not in tmap.index]
    if missing:
        raise ValueError(f"{tmap.map_name}: no region for {missing} (a site needs a region in BombsiteA / BombsiteB, "
                         f"the T spawn one in TSpawn, set in the editor)")
    return {k: tmap.anchor_xy(n) for k, n in names.items()}


def nav_geometry(tmap: TacticalMap) -> Geometry:
    """NavMesh geometry. Raises when the map's nav file is missing (`awpy get navs`)."""
    anchors = _anchors(tmap)
    fields = {s: NavManager.nav_field(tmap.map_name, anchors[s]) for s in SITES}
    rn = NavManager.region_matrix(tmap.map_name, [tmap.anchor_xy(n) for n in tmap.names])
    spawn_row = footprint_row(NavManager.area_table(tmap.map_name), *anchors["T"])

    def distance(site: str, xyz: np.ndarray) -> np.ndarray:
        return NavManager.continuous_distance(fields[site], xyz[:, 0], xyz[:, 1], xyz[:, 2])

    return Geometry(tmap, tmap.site_zones(), rn, {s: float(fields[s].dist[spawn_row]) for s in SITES}, distance)


def flat_geometry(tmap: TacticalMap) -> Geometry:
    """Straight-line geometry (no walls): for the simulator and for tests that must run without a nav file."""
    anchors = _anchors(tmap)
    pts = np.array([tmap.anchor_xy(n) for n in tmap.names])
    rn = np.hypot(pts[:, None, 0] - pts[None, :, 0], pts[:, None, 1] - pts[None, :, 1])

    def distance(site: str, xyz: np.ndarray) -> np.ndarray:
        return np.hypot(xyz[:, 0] - anchors[site][0], xyz[:, 1] - anchors[site][1])

    t_spawn = {s: float(np.hypot(anchors["T"][0] - anchors[s][0], anchors["T"][1] - anchors[s][1])) for s in SITES}
    return Geometry(tmap, tmap.site_zones(), rn, t_spawn, distance)
