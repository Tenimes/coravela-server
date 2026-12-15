"""Tactical view of a map: regions, their neighbours, their editor metadata and hop distances.

Everything comes from the region editor's file (database/sub_regions/<map>_subregions.json, read
through src/data/subregions.py): polygons, connections, the `affinity` (whose territory: ct / t / contested;
`side` here, unset = contested), the `flag` (A / B / Mid side of the map),
the `entrance` (the entrance region a region feeds into; an entrance points to itself) and the
`parent_region` (Valve place name: BombsiteA / BombsiteB mark the sites, TSpawn / CTSpawn the spawns).
Every other direction comes from the connections graph.

Distances here are hop counts on that graph ("how many areas away"), not travel distances. They
measure tactical position (2 Ramp 2 Mid 1 B vs 1 Ramp 3 Mid 1 B = one move), which is what
shape tolerance needs; travel distance stays NavMesh (AGENTS.md 1.7) wherever it is needed.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np

from src.data.site_geometry import SiteZones, build_site_zones, representative_point
from src.data.subregions import SubRegionMap, load_subregion_map

SITES = ("A", "B")
UNKNOWN = "Unknown"
FAR = 99          # hop count between regions that are not connected


SITE_PLACES = {"BombsiteA": "A", "BombsiteB": "B"}     # parent_region (Valve place name) -> site
SPAWN_PLACES = {"TSpawn": "T", "CTSpawn": "CT"}
EDITOR_GROUPS = ("A", "B", "Mid")                        # values of the editor's `flag`
SIDES = {"ct": "CT", "t": "T"}                           # the editor's `affinity` -> side; anything else is contested
CONTESTED = "contested"


@dataclass(frozen=True)
class RegionFlags:
    entry: str | None = None      # an entrance into this site (both sides use it)
    site: str | None = None       # part of this bombsite
    mid: bool = False
    spawn: str | None = None      # "T" or "CT"
    group: str | None = None      # the editor's flag: A / B / Mid (None when unset)
    feeds: str | None = None      # the entrance region this region leads into
    side: str = CONTESTED         # whose territory: "CT", "T" or "contested" (the editor's affinity)


class TacticalMap:
    """Regions of one map with neighbours, flags, groups and hop distances (all precomputed)."""

    def __init__(self, sr_map: SubRegionMap):
        self.map_name = sr_map.map_name
        self.sr_map = sr_map
        self.names: list[str] = [r.name for r in sr_map.all_regions]
        self.index = {n: i for i, n in enumerate(self.names)}
        self.neighbors = _neighbors_by_name(sr_map)
        self.hops = _all_pairs_hops(self.names, self.neighbors)
        self.flags = region_flags(sr_map)
        self.site_regions = {s: [n for n in self.names if self.flags[n].site == s] for s in SITES}
        self.entries = {s: [n for n in self.names if self.flags[n].entry == s] for s in SITES}
        self.to_site = {s: self._hops_to(self.site_regions[s]) for s in SITES}
        self.groups: list[str] = [self._group(n) for n in self.names]
        self.group_names: list[str] = sorted(set(self.groups))
        self.group_hops = self._group_hop_matrix()
        self._edges = [_edges(np.asarray(r.polygon, dtype=float)) for r in sr_map.all_regions]

    # ── lookups ──────────────────────────────────────────────────────────────

    def hop(self, a: str, b: str) -> int:
        if a not in self.index or b not in self.index:
            return FAR
        return int(self.hops[self.index[a], self.index[b]])

    def site_hops(self, region: str, site: str) -> int:
        i = self.index.get(region)
        return FAR if i is None else int(self.to_site[site][i])

    def group_of(self, region: str) -> str:
        i = self.index.get(region)
        return "Mid" if i is None else self.groups[i]

    def territory(self, side: str) -> frozenset[str]:
        """The regions the region editor gives `side` ("CT" / "T"): its territory."""
        return frozenset(n for n in self.names if self.flags[n].side == side)

    def site_of_region(self, region: str) -> str | None:
        """Site letter if the region is part of a site, else None."""
        f = self.flags.get(region)
        return f.site if f else None

    def site_zones(self) -> SiteZones:
        """Doors, staging zones, CT-side entrances and the T side (src/data/site_geometry.py).

        A T entrance's group = the entrance plus the regions the editor marks as feeding it that also touch
        the site (Ancient: A Long feeds A Main, A Short feeds Donut). They are the last stretch into the
        site, so they belong to the door and are named after their entrance. Regions feeding an entrance
        from further back (A Left Hall, A Right Hall) stay staging."""
        def regions(pred) -> set[str]:
            return {n for n in self.names if pred(self.flags[n])}

        entry_name = {}
        for s in SITES:
            for n in self.names:
                f = self.flags[n]
                if n in self.entries[s] or (f.feeds in self.entries[s] and self.neighbors[n] & set(self.site_regions[s])):
                    entry_name[n] = n if n in self.entries[s] else f.feeds
        return build_site_zones(self.hop, self.neighbors,
                                site={s: set(self.site_regions[s]) for s in SITES},
                                entry={s: {n for n, e in entry_name.items() if e in self.entries[s]} for s in SITES},
                                mid=regions(lambda f: f.mid), spawn_t=regions(lambda f: f.spawn == "T"),
                                spawn_ct=regions(lambda f: f.spawn == "CT"), entry_name=entry_name)

    def anchor_xy(self, region: str) -> tuple[float, float]:
        """A point inside the region's polygon (sites: their anchor region, SubRegionMap.anchor_name)."""
        return representative_point(self.sr_map.all_regions[self.index[region]].polygon)

    def locate(self, xs: np.ndarray, ys: np.ndarray, zs: np.ndarray | None = None) -> np.ndarray:
        """Region name per position (with `zs`, regions with a floor range take only their height). Gaps between
        polygons keep the previous region (as last_place_name does); a track that starts outside every polygon
        takes the nearest region centre."""
        names = self.sr_map.find_subregions_vectorized(xs, ys, zs)
        known = names != UNKNOWN
        if not known.any():
            return np.array([self.nearest(x, y) for x, y in zip(xs, ys)], dtype=object)
        idx = np.where(known, np.arange(len(names)), -1)
        idx = np.maximum.accumulate(idx)
        out = names.copy()
        out[idx >= 0] = names[idx[idx >= 0]]
        first = int(np.argmax(known))
        if first > 0:
            out[:first] = self.nearest(float(xs[0]), float(ys[0]))
        return out

    def nearest(self, x: float, y: float, z: float | None = None) -> str:
        """Region whose polygon contains (x, y), else the one whose edge is closest. (Nearest centre
        would be wrong for a point just outside a long region's edge.) With `z`, where floors stack (Nuke's A over
        its B) only the regions at that height: without it the lower polygon can win."""
        r = self.sr_map.find_subregion(x, y, z)
        if r is not None:
            return r.name
        d = np.array([_point_edge_distance(e, x, y) for e in self._edges])
        if z is not None:
            level = np.array([bool(self.sr_map.all_regions[self.index[n]].at_height(np.array([z]))[0]) for n in self.names])
            if level.any():
                d = np.where(level, d, np.inf)
        return self.names[int(np.argmin(d))]

    def land_region(self, g) -> str:
        """Where a grenade (Grenade, LoggedThrow) landed, at its height when known."""
        return self.nearest(*g.land_xy, getattr(g, "land_z", None))

    def throw_region(self, g) -> str:
        """Where a grenade was thrown from, at its height when known."""
        return self.nearest(*g.throw_xy, getattr(g, "throw_z", None))

    # ── construction helpers ─────────────────────────────────────────────────

    def _hops_to(self, targets: list[str]) -> np.ndarray:
        if not targets:
            return np.full(len(self.names), FAR, dtype=int)
        cols = [self.index[t] for t in targets]
        return self.hops[:, cols].min(axis=1)

    def _group(self, name: str) -> str:
        """The editor's flag (A / B / Mid); else T_spawn / CT_spawn; else the nearer site by hops."""
        f = self.flags[name]
        if f.group:
            return f.group
        if f.spawn:
            return f"{f.spawn}_spawn"
        i = self.index[name]
        d_a, d_b = self.to_site["A"][i], self.to_site["B"][i]
        return "A" if d_a < d_b else "B" if d_b < d_a else "Mid"

    def _group_hop_matrix(self) -> np.ndarray:
        """Hops between the central region (medoid) of each group. The closest pair of members would
        make A and B one hop apart through any connector, which says nothing about the map."""
        centre = {}
        for name in self.group_names:
            members = [i for i, gr in enumerate(self.groups) if gr == name]
            sub = self.hops[np.ix_(members, members)]
            centre[name] = members[int(np.argmin(sub.sum(axis=1)))]
        g = self.group_names
        return np.array([[float(self.hops[centre[a], centre[b]]) for b in g] for a in g])


def _edges(poly: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(start points, end points) of a closed polygon's edges."""
    return poly, np.roll(poly, -1, axis=0)


def _point_edge_distance(edges: tuple[np.ndarray, np.ndarray], x: float, y: float) -> float:
    a, b = edges
    ab = b - a
    t = np.clip(((x - a[:, 0]) * ab[:, 0] + (y - a[:, 1]) * ab[:, 1]) / np.maximum((ab ** 2).sum(axis=1), 1e-9), 0, 1)
    px, py = a[:, 0] + t * ab[:, 0], a[:, 1] + t * ab[:, 1]
    return float(np.min(np.hypot(px - x, py - y)))


def _neighbors_by_name(sr_map: SubRegionMap) -> dict[str, set[str]]:
    """Connections from the region editor (stored as ids), made symmetric and keyed by name."""
    by_id = {r.id: r.name for r in sr_map.all_regions}
    nb: dict[str, set[str]] = {r.name: set() for r in sr_map.all_regions}
    for r in sr_map.all_regions:
        for cid in r.connections:
            other = by_id.get(cid)
            if other and other != r.name:
                nb[r.name].add(other)
                nb[other].add(r.name)
    return nb


def _all_pairs_hops(names: list[str], nb: dict[str, set[str]]) -> np.ndarray:
    """Breadth-first search from every region (maps have ~50 regions, so this is instant)."""
    index = {n: i for i, n in enumerate(names)}
    hops = np.full((len(names), len(names)), FAR, dtype=int)
    for src in names:
        row = hops[index[src]]
        row[index[src]] = 0
        queue = deque([src])
        while queue:
            cur = queue.popleft()
            for nxt in nb[cur]:
                if row[index[nxt]] == FAR:
                    row[index[nxt]] = row[index[cur]] + 1
                    queue.append(nxt)
    return hops


def region_flags(sr_map: SubRegionMap) -> dict[str, RegionFlags]:
    """Flags from the editor's own fields. An entrance (a region whose `entrance` is itself) is a door into its
    group's site for both sides: the Ts hit through it, the CTs retake through it (site_geometry's ct_entry)."""
    by_id = {r.id: r.name for r in sr_map.all_regions}
    sites = {r.name: SITE_PLACES.get(r.parent_region) for r in sr_map.all_regions}
    spawns = {r.name: SPAWN_PLACES.get(r.parent_region) for r in sr_map.all_regions}
    feeds = {r.name: by_id.get(r.entrance) if r.entrance else None for r in sr_map.all_regions}
    groups = {r.name: r.flag if r.flag in EDITOR_GROUPS else None for r in sr_map.all_regions}
    sides = {r.name: SIDES.get((r.affinity or "").lower(), CONTESTED) for r in sr_map.all_regions}
    flags = {}
    for name in by_id.values():
        entry = groups[name] if feeds[name] == name and groups[name] in SITES else None
        flags[name] = RegionFlags(entry=entry, site=sites[name], mid=groups[name] == "Mid", spawn=spawns[name],
                                  group=groups[name], feeds=feeds[name], side=sides[name])
    return flags


def load_tactical_map(map_name: str) -> TacticalMap:
    """The map's tactical view. Fails loudly if the editor file lacks what the engine needs."""
    sr_map = load_subregion_map(map_name)
    if sr_map is None:
        raise FileNotFoundError(f"no subregion polygons for {map_name}")
    tmap = TacticalMap(sr_map)
    for site in SITES:
        if not tmap.site_regions[site]:
            raise ValueError(f"{map_name}: no region has parent_region Bombsite{site} (site {site} unknown)")
        if not tmap.entries[site]:
            raise ValueError(f"{map_name}: no T-side entrance to site {site} (set `entrance` in the region editor)")
    return tmap
