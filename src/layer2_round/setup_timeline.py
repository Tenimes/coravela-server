"""The T side's setups in order, read without the hit detector (method 2; a cross-check of formation matching's
setup moment, which is the team's first hit less FORMATION_SETUP_LEAD_SEC and so names where the team went, not
where it set first).

A **hold**: a living T within SETUP_TL_HOLD_RADIUS_U of one point for SETUP_TL_MIN_HOLD_SEC or more (ct_holds.holds,
the CT cards' hold, read greedily from freeze end: small moves and jiggle peeks stay inside the radius, a walk
through a region does not).
A **site's approach** (`approach_regions`, from the region editor's fields, nothing per map in code): the site's
staging and door less the site proper (layer 2's SiteZones: its entrances, the regions feeding them, the staging
behind them) plus every other region of the site's editor group on the T side (fewer hops to T spawn than to CT
spawn), spawns left out. Ancient: A = A Long, A Main, A Left Hall, A Right Hall, A Short, Donut, Mid Donut,
Outside A, Split; B = Cave, Dark, Heaven, Lamp Room, Lower T, Ramp, Ruins, Tunnel, Water. Mid (Middle, Elbow,
Top Middle, ...) belongs to neither; the CT-side regions (B Short, Alley, CT Lane, ...) neither.
A **set**: SETUP_TL_MIN_PLAYERS or more living Ts holding at once, each inside the same site's approach, for
SETUP_TL_MIN_SET_SEC or more, before the plant. Sets at one site less than SETUP_TL_MERGE_SEC apart are one
**setup** (`Setup`: its site, start, end, everyone counted in it, the most at once, the regions held).
The **timeline** (`timeline_words`): "set B 1:20-1:12, set A 0:45-0:40, planted A 0:31" on the round clock.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import numpy as np

from src import config
from src.clock import clock
from src.layer2_round.ct_holds import holds
from src.layer2_round.model import TRound
from src.data.site_geometry import SiteZones
from src.layer2_round.tactical_map import SITES, TacticalMap


@dataclass(frozen=True)
class Setup:
    site: str
    t0: float
    t1: float
    players: tuple[str, ...]          # everyone counted in it at some sample, by first counted
    peak: int                         # most players set at once
    regions: tuple[str, ...]          # the regions they held, most used first


def approach_regions(tmap: TacticalMap, zones: SiteZones) -> dict[str, frozenset[str]]:
    """Site -> the regions of its approach (module doc)."""
    spawns = set(zones.spawn_t) | set(zones.spawn_ct)
    sites = set().union(*(zones.site[s] for s in SITES))
    out = {}
    for s in SITES:
        near = set(zones.stage[s]) | set(zones.door[s])
        group = {n for n in tmap.names if tmap.group_of(n) == s and t_side(tmap, zones, n)}
        # every entrance is a door for both sides now; the ones opening on the CT side are no T approach
        out[s] = frozenset((near | group) - sites - spawns - set(zones.ct_entry[s]))
    return out


def t_side(tmap: TacticalMap, zones: SiteZones, region: str) -> bool:
    to_t = min(tmap.hop(region, x) for x in zones.spawn_t)
    to_ct = min(tmap.hop(region, x) for x in zones.spawn_ct)
    return to_t < to_ct


def holding(r: TRound) -> dict[str, np.ndarray]:
    """Player -> (n,) bool: inside one of his holds (module doc), alive."""
    out = {}
    for p in r.players:
        mask = np.zeros(len(r.times), dtype=bool)
        alive = np.asarray(r.alive[p], dtype=bool) & np.asarray(r.present.get(p, r.alive[p]), dtype=bool)
        for h in holds(r.times, np.asarray(r.pos[p], dtype=float)[:, :2], alive, np.asarray(r.regions[p]),
                       config.SETUP_TL_HOLD_RADIUS_U, config.SETUP_TL_MIN_HOLD_SEC):
            mask |= (r.times >= h.t0 - 1e-9) & (r.times <= h.t1 + 1e-9)
        out[p] = mask & alive
    return out


def setups(r: TRound, approach: dict[str, frozenset[str]]) -> list[Setup]:
    """Every setup of the round (module doc), by start; read up to the plant (the round's end without one)."""
    end = float(r.plant[0]) if r.plant else float(r.end_t)
    before = r.times < end
    held = holding(r)
    out: list[Setup] = []
    for s in SITES:
        inside = {p: held[p] & np.isin(np.asarray(r.regions[p], dtype=object), list(approach[s])) & before
                  for p in r.players}
        count = np.sum([inside[p] for p in r.players], axis=0) if r.players else np.zeros(len(r.times), dtype=int)
        for a, b in _runs(r.times, count >= config.SETUP_TL_MIN_PLAYERS):
            out.append(_setup(r, s, a, b, inside, count))
    out.sort(key=lambda x: (x.t0, x.site))
    return out


def _runs(times: np.ndarray, mask: np.ndarray) -> list[tuple[int, int]]:
    """(first, last) sample of each run of the mask lasting SETUP_TL_MIN_SET_SEC, runs closer than
    SETUP_TL_MERGE_SEC merged first."""
    idx = np.flatnonzero(mask)
    if not len(idx):
        return []
    runs, a, b = [], int(idx[0]), int(idx[0])
    for i in idx[1:]:
        if times[i] - times[b] <= config.SETUP_TL_MERGE_SEC:
            b = int(i)
        else:
            runs.append((a, b))
            a = b = int(i)
    runs.append((a, b))
    return [(a, b) for a, b in runs if times[b] - times[a] >= config.SETUP_TL_MIN_SET_SEC - 1e-9]


def _setup(r: TRound, s: str, a: int, b: int, inside: dict[str, np.ndarray], count: np.ndarray) -> Setup:
    first = {p: int(np.flatnonzero(inside[p][a:b + 1])[0]) for p in r.players if inside[p][a:b + 1].any()}
    regions = Counter(str(r.regions[p][i]) for p in first for i in range(a, b + 1) if inside[p][i])
    return Setup(s, round(float(r.times[a]), 2), round(float(r.times[b]), 2),
                 tuple(sorted(first, key=lambda p: (first[p], p))), int(count[a:b + 1].max()),
                 tuple(g for g, _ in regions.most_common()))


def first_site(sets: list[Setup]) -> str | None:
    return sets[0].site if sets else None


def last_site(sets: list[Setup]) -> str | None:
    return sets[-1].site if sets else None


def changed(sets: list[Setup], plant_site: str | None) -> bool:
    """The first setup at one site, the plant at the other."""
    return bool(sets) and plant_site is not None and sets[0].site != plant_site


def timeline(r: TRound, sets: list[Setup]) -> list[dict]:
    """The round's setups and its plant in order: [{"t0", "t1", "what": "set" | "planted", "site"}]."""
    out = [{"t0": x.t0, "t1": x.t1, "what": "set", "site": x.site} for x in sets]
    if r.plant:
        out.append({"t0": float(r.plant[0]), "t1": float(r.plant[0]), "what": "planted", "site": r.plant[1]})
    return out


def timeline_words(events: list[dict]) -> str:
    """"set B 1:20-1:12, set A 0:45-0:40, planted A 0:31" (round clock, time left); "no setup, no plant" when empty."""
    words = []
    for e in events:
        if e["what"] == "set":
            words.append(f"set {e['site']} {clock(e['t0'])}-{clock(e['t1'])}")
        else:
            words.append(f"planted {e['site'] or '?'} {clock(e['t0'])}")
    return ", ".join(words) if words else "no setup, no plant"
