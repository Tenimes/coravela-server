"""A round's play described in regions (designs/play_match_design.md, section 1): each player's region every
1 / PLAYMATCH_HZ s ("" once dead) and the same collapsed into steps, the side's grenades, the buy and the round's
ending (its plant site and time, and the result). No coordinates leave this module: grenades are placed by region."""
from __future__ import annotations

from typing import Protocol

import numpy as np

from src import config
from src.layer2_round.model import TRound
from src.layer3_reads.playmatch.model import Path, Play, Util
from src.layer3_reads.playmatch.segment import cut, track


class Locator(Protocol):
    def nearest(self, x: float, y: float) -> str: ...


def describe(r: TRound, side: str, team: str, tmap: Locator, names: dict[str, str] | None = None) -> Play:
    """The round's play on `side` ("T" or "CT"); `team` is "team" or "field"."""
    tr = track(r, side)
    grenades = r.grenades if side == "T" else r.ct_grenades     # the CT track keeps no grenades of its own
    buy = r.round_type_t if side == "T" else r.round_type_ct
    won = r.won if side == "T" or r.won is None else not r.won
    names = names or {}
    c = cut(r)
    grid = c.t0 + np.arange(0.0, c.t1 - c.t0 + 1e-9, 1.0 / config.PLAYMATCH_HZ)
    idx = np.clip(np.searchsorted(tr.times, grid, side="right") - 1, 0, len(tr.times) - 1)
    paths = [_path(tr, p, grid, idx, names.get(p, p)) for p in tr.players if bool(tr.alive[p][idx[0]])]
    utility = [Util(g.kind, g.thrower or "", g.land_t, tmap.land_region(g))      # land_xy: game units
               for g in grenades if c.t0 <= g.land_t < c.t1]
    plant_t, site = (float(r.plant[0]), r.plant[1]) if r.plant else (None, None)
    return Play(r.key, side, team, c.t0, c.t1, buy, paths, utility, won, site, plant_t)


def _path(tr: TRound, p: str, grid: np.ndarray, idx: np.ndarray, name: str) -> Path:
    alive = np.asarray(tr.alive[p], dtype=bool)[idx]
    dead_from = int(np.argmin(alive)) if not alive.all() else len(alive)     # once dead, dead (no respawns)
    regions = [str(x) for x in np.asarray(tr.regions[p], dtype=object)[idx[:dead_from]]] + [""] * (len(idx) - dead_from)
    return Path(p, name, regions, steps(regions, grid))


def steps(regions: list[str], grid: np.ndarray) -> list[tuple[str, float]]:
    """The path collapsed: (region, the grid time it was entered); death is the step to ""."""
    return [(reg, float(grid[i])) for i, reg in enumerate(regions) if i == 0 or reg != regions[i - 1]]
