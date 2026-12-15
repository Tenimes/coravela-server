"""Who threw each grenade, from where and when.

Thrower ladder (first rung that answers wins; the record keeps the rung number):
  1. the detonation event's own `user_steamid`;
  2. the grenade's flight track: same entity id and a tick range that covers the detonation (a
     molotov's fire is a new entity, so its track is the molotov flight that ends where the fire starts);
  3. the grenade_thrown ledger: the only player who threw that kind shortly before, holding it.
Independently of the rung, the flight track gives the exact throw tick and the throw direction.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from src import config
from src.events._common import valid_steamid

PROJECTILE_KIND = {"CSmokeGrenadeProjectile": "smoke", "CHEGrenadeProjectile": "he", "CFlashbangProjectile": "flash",
                   "CMolotovProjectile": "molotov", "CDecoyProjectile": "decoy"}   # molotov and incendiary share a class
THROWN_AS = {"smoke": ("smokegrenade",), "he": ("hegrenade",), "flash": ("flashbang",),
             "molotov": ("molotov", "incgrenade"), "decoy": ("decoy",)}           # grenade_thrown `weapon` values
MAX_THROW_TICKS = 1200          # a throw further back than this cannot be the one that detonated


@dataclass
class Track:
    """One grenade's flight: from the throw to its last recorded tick (game units)."""
    entity_id: int
    kind: str
    first_tick: int
    last_tick: int
    steamid: str | None
    start: tuple[float, float, float]
    end: tuple[float, float, float]
    heading: float | None         # direction of the first motion, degrees (same convention as yaw)
    used: bool = False            # matched to a detonation


def build_tracks(raw_grenades: pd.DataFrame) -> list[Track]:
    """Split the projectile rows into flights. Entity ids are reused within a match, so the same id
    starts a new flight after a gap longer than UTIL_TRACK_GAP_TICKS, a change of thrower, or a jump no
    grenade can fly (UTIL_TRACK_JUMP_U_PER_TICK): a reuse can fall inside the gap."""
    if raw_grenades.empty:
        return []
    g = raw_grenades.sort_values(["grenade_entity_id", "tick"])
    eid = g["grenade_entity_id"].to_numpy()
    tick = g["tick"].to_numpy(dtype=np.int64)
    xyz = g[["x", "y", "z"]].to_numpy(dtype=float)
    sids, kinds = g["steamid"].to_numpy(), g["grenade_type"].astype(str).to_numpy()
    starts = np.flatnonzero(np.r_[True, (eid[1:] != eid[:-1]) | _reused(tick, xyz, sids)])
    ends = np.r_[starts[1:], len(g)] - 1
    return [Track(int(eid[s]), PROJECTILE_KIND.get(kinds[s], "unknown"), int(tick[s]), int(tick[e]),
                  valid_steamid(sids[s]), tuple(xyz[s]), tuple(xyz[e]), _heading(xyz, s, e))
            for s, e in zip(starts, ends)]


def _reused(tick: np.ndarray, xyz: np.ndarray, sids: np.ndarray) -> np.ndarray:
    """Per pair of consecutive rows (same entity): True when the second row is a different grenade."""
    dt = np.diff(tick)
    jump = np.linalg.norm(np.diff(xyz, axis=0), axis=1) > config.UTIL_TRACK_JUMP_U_PER_TICK * np.maximum(dt, 1)
    sid = np.array([valid_steamid(s) or "" for s in sids])
    # an unresolved thrower on one row is no evidence of a different grenade
    other_thrower = (sid[1:] != sid[:-1]) & (sid[1:] != "") & (sid[:-1] != "")
    return (dt > config.UTIL_TRACK_GAP_TICKS) | jump | other_thrower


def _heading(xyz: np.ndarray, s: int, e: int) -> float | None:
    """Direction of the first visible motion (the first rows can repeat the spawn point)."""
    for j in range(s + 1, min(e, s + 4) + 1):
        dx, dy = xyz[j, 0] - xyz[s, 0], xyz[j, 1] - xyz[s, 1]
        if math.hypot(dx, dy) > 1.0:
            return math.degrees(math.atan2(dy, dx))
    return None


class TrackIndex:
    """Finds the flight that ended in a given detonation."""

    def __init__(self, tracks: list[Track]):
        self.tracks = tracks
        self._by_entity: dict[int, list[Track]] = {}
        for t in tracks:
            self._by_entity.setdefault(t.entity_id, []).append(t)
        self._molotovs = [t for t in tracks if t.kind == "molotov"]

    def for_detonation(self, entity_id: int, kind: str, tick: int, world: tuple[float, float, float]) -> Track | None:
        track = self._molotov(tick, world) if kind == "molotov" else self._containing(entity_id, tick)
        if track is not None:
            track.used = True
        return track

    def _containing(self, entity_id: int, tick: int) -> Track | None:
        # HE / flash / decoy projectiles are deleted on the detonation tick, so the last row can be just before it
        for t in self._by_entity.get(entity_id, []):
            if t.first_tick <= tick <= t.last_tick + config.UTIL_PROJECTILE_MATCH_TICKS:
                return t
        return None

    def _molotov(self, tick: int, world: tuple[float, float, float]) -> Track | None:
        best, best_d = None, config.UTIL_PROJECTILE_MATCH_U
        for t in self._molotovs:
            if t.used or not (tick - config.UTIL_PROJECTILE_MATCH_TICKS <= t.last_tick <= tick):
                continue
            d = math.dist(t.end, world)
            if d <= best_d:
                best, best_d = t, d
        return best

    def unused(self) -> list[Track]:
        """Flights no detonation claimed: grenades that never went off (put out, or still flying at round end)."""
        return [t for t in self.tracks if not t.used and t.kind != "unknown"]


class ThrowLedger:
    """The grenade_thrown events: who released which grenade kind at which tick."""

    def __init__(self, throws: pd.DataFrame):
        if throws.empty:
            throws = pd.DataFrame(columns=["tick", "user_steamid", "weapon"])
        throws = throws.sort_values("tick")
        self.ticks = pd.to_numeric(throws["tick"], errors="coerce").fillna(-1).to_numpy(dtype=np.int64)
        self.sids = throws["user_steamid"].astype(str).to_numpy()
        self.weapons = throws["weapon"].astype(str).to_numpy()

    def _rows(self, kind: str, lo: int, hi: int, steamid: str | None = None) -> np.ndarray:
        mask = np.isin(self.weapons, THROWN_AS.get(kind, ())) & (self.ticks >= lo) & (self.ticks <= hi)
        if steamid is not None:
            mask &= self.sids == steamid
        return np.flatnonzero(mask)

    def release_near(self, steamid: str | None, kind: str, tick: int) -> int | None:
        """The release tick of this player's throw closest to `tick` (a flight's first row)."""
        pad = config.UTIL_PROJECTILE_MATCH_TICKS
        rows = self._rows(kind, tick - pad, tick + pad, steamid)
        if not len(rows):
            return None
        return int(self.ticks[rows[np.argmin(np.abs(self.ticks[rows] - tick))]])

    def sole_thrower_near(self, kind: str, tick: int) -> str | None:
        pad = config.UTIL_PROJECTILE_MATCH_TICKS
        sids = set(self.sids[self._rows(kind, tick - pad, tick + pad)])
        return valid_steamid(sids.pop()) if len(sids) == 1 else None

    def last_before(self, steamid: str, kind: str, tick: int, lookback: int = MAX_THROW_TICKS) -> int | None:
        rows = self._rows(kind, tick - lookback, tick, steamid)
        return int(self.ticks[rows[-1]]) if len(rows) else None

    def sole_unclaimed(self, kind: str, tick: int, claimed: set[tuple[str, int]],
                       held: Callable[[str, str, int], bool]) -> tuple[str, int] | None:
        """Rung 3: the only throw of this kind before `tick` that no other detonation claimed and whose
        thrower was holding that grenade just before."""
        found = {(self.sids[i], int(self.ticks[i])) for i in self._rows(kind, tick - MAX_THROW_TICKS, tick)}
        found = {(s, t) for s, t in found if (s, t) not in claimed and held(s, kind, t)}
        return found.pop() if len(found) == 1 else None
