"""Site zones of a map, from the region graph and the regions' roles.

The caller (tactics) says which regions are sites, entrances (doors for both sides), mid and spawns (it reads them
from the region editor); this module only does the graph work, so the data layer never reads tactics
flags. Zones per site S (O = the other site):
  door(S)      site(S) + entry(S)
  stage(S)     regions up to TACTICS_STAGE_HOPS steps from entry(S), outside both doors, mid and spawns,
               at least as close (in steps) to T spawn as to CT spawn (ties kept: sites are where both
               spawns' paths meet), and at least TACTICS_STAGE_CT_CLEAR_HOPS steps from CT spawn
  ct_entry(S)  neighbours of site(S) nearer to CT spawn than to T spawn on a walk that crosses no site, entrances
               included (an entrance is a door for both sides; this says which doors open on the CT side)
  t_side       both stage zones + both entrances + mid (where a CT "peek" goes)
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from matplotlib.path import Path as MplPath

from src import config

SITES = ("A", "B")


@dataclass(frozen=True)
class SiteZones:
    site: dict[str, frozenset[str]]
    entry: dict[str, frozenset[str]]
    door: dict[str, frozenset[str]]
    stage: dict[str, frozenset[str]]
    ct_entry: dict[str, frozenset[str]]
    mid: frozenset[str]
    spawn_t: frozenset[str]
    spawn_ct: frozenset[str]
    t_side: frozenset[str]
    entry_name: dict[str, str]                 # entrance region -> the entrance it is printed as


def build_site_zones(hop, neighbors: dict[str, set[str]], site: dict[str, set[str]], entry: dict[str, set[str]],
                     mid: set[str], spawn_t: set[str], spawn_ct: set[str],
                     entry_name: dict[str, str] | None = None) -> SiteZones:
    """`hop(a, b)` = steps between two regions on the connections graph. `entry` may hold several regions
    per entrance; `entry_name` maps each to the entrance it is printed as (default: itself)."""
    def hops_to(region: str, zone: set[str]) -> int:
        return min((hop(region, z) for z in zone), default=10 ** 6)

    door = {s: frozenset(site[s] | entry[s]) for s in SITES}
    excluded = door["A"] | door["B"] | mid | spawn_t | spawn_ct
    stage = {s: frozenset(r for r in neighbors if r not in excluded
                          and hops_to(r, entry[s]) <= config.TACTICS_STAGE_HOPS
                          and hops_to(r, spawn_t) <= hops_to(r, spawn_ct)
                          and hops_to(r, spawn_ct) >= config.TACTICS_STAGE_CT_CLEAR_HOPS)
             for s in SITES}
    sites = site["A"] | site["B"]
    ct_entry = {s: frozenset(n for r in site[s] for n in neighbors[r]
                             if n not in sites and _nearer_ct(n, neighbors, sites, spawn_t, spawn_ct))
                for s in SITES}
    t_side = stage["A"] | stage["B"] | entry["A"] | entry["B"] | mid
    return SiteZones(site={s: frozenset(site[s]) for s in SITES}, entry={s: frozenset(entry[s]) for s in SITES},
                     door=door, stage=stage, ct_entry=ct_entry, mid=frozenset(mid), spawn_t=frozenset(spawn_t),
                     spawn_ct=frozenset(spawn_ct), t_side=frozenset(t_side),
                     entry_name={**{r: r for s in SITES for r in entry[s]}, **(entry_name or {})})


def _nearer_ct(start: str, neighbors: dict[str, set[str]], blocked: set[str], spawn_t: set[str],
               spawn_ct: set[str]) -> bool:
    """Whether `start` reaches CT spawn in fewer steps than T spawn without crossing a site (through a site,
    every door looks near CT spawn)."""
    dist, todo = {start: 0}, [start]
    for cur in todo:
        for nxt in neighbors[cur]:
            if nxt not in dist and nxt not in blocked:
                dist[nxt] = dist[cur] + 1
                todo.append(nxt)
    far = 10 ** 6
    return min((d for n, d in dist.items() if n in spawn_ct), default=far) < min((d for n, d in dist.items() if n in spawn_t), default=far)


def representative_point(polygon: list[list[float]]) -> tuple[float, float]:
    """A point guaranteed inside the polygon: its vertex mean when that is inside, otherwise the middle
    of the widest inside stretch of the horizontal line through the vertex mean (an L-shaped region's
    mean can fall outside it)."""
    pts = np.asarray(polygon, dtype=float)
    cx, cy = float(pts[:, 0].mean()), float(pts[:, 1].mean())
    if MplPath(pts).contains_point((cx, cy)):
        return cx, cy
    a, b = pts, np.roll(pts, -1, axis=0)
    crossing = (a[:, 1] > cy) != (b[:, 1] > cy)
    xs = np.sort(a[crossing, 0] + (cy - a[crossing, 1]) * (b[crossing, 0] - a[crossing, 0])
                 / (b[crossing, 1] - a[crossing, 1]))
    if len(xs) < 2:
        return cx, cy
    widths = xs[1::2] - xs[0::2][:len(xs[1::2])]
    i = int(np.argmax(widths))
    return float((xs[2 * i] + xs[2 * i + 1]) / 2), cy
