"""One round as the trigger families read it: TRound (both sides' tracks) plus RoundExtras, with the lookups they
share (a player's region, group and position at a time, who is alive, sightings, who heard a sound)."""
from __future__ import annotations

import numpy as np

from src import config
from src.layer2_round.fog import heard_by
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import TRound
from src.layer2_round.triggers.model import RoundExtras, Sound


class RoundView:
    def __init__(self, track: TRound, extras: RoundExtras, geo: Geometry):
        self.r, self.x, self.geo = track, extras, geo
        self.tmap, self.zones = geo.tmap, geo.zones
        self.ct = track.ct if track.ct is not None else TRound(track.key, [], track.times, {}, {})
        self.sides = {**{p: "CT" for p in self.ct.players}, **{p: "T" for p in track.players}}
        self.end = float(track.end_t)

    # ── a player at a time ───────────────────────────────────────────────────

    def lane(self, p: str) -> TRound | None:
        if p in self.r.regions:
            return self.r
        return self.ct if p in self.ct.regions else None

    def region(self, p: str | None, t: float) -> str | None:
        lane = self.lane(p) if p else None
        return None if lane is None else str(lane.regions[p][lane.sample(t)])

    def group(self, region: str | None) -> str | None:
        """The region's tactical group when it is one of TRIGGER_GROUPS (T_spawn and unknown places: None)."""
        if region is None or region not in self.tmap.index:
            return None
        g = self.tmap.group_of(region)
        return g if g in config.TRIGGER_GROUPS else None

    def group_at(self, p: str | None, t: float) -> str | None:
        return self.group(self.region(p, t))

    def alive(self, p: str, t: float) -> bool:
        lane = self.lane(p)
        return bool(lane is not None and lane.alive[p][lane.sample(t)])

    def living(self, side: str, t: float) -> list[str]:
        lane = self.r if side == "T" else self.ct
        return [p for p in lane.players if lane.alive[p][lane.sample(t)]]

    def pos(self, p: str, t: float) -> np.ndarray | None:
        lane = self.lane(p)
        if lane is None or p not in lane.pos:
            return None
        xyz = np.asarray(lane.pos[p][lane.sample(t)], dtype=float)
        return xyz if np.isfinite(xyz).all() else None

    def weapon(self, p: str, t: float) -> str | None:
        lane = self.lane(p)
        if lane is None or p not in lane.weapon:
            return None
        return lane.weapon[p][lane.sample(t)]

    # ── perception ───────────────────────────────────────────────────────────

    def sightings(self, side: str) -> list[tuple[float, float, str]]:
        """(t0, t1, player) each time a player of `side` came into sight of a living enemy; sightings of one player
        TRIGGER_SIGHT_GAP_SEC apart or closer are one. Sorted by start."""
        out = []
        for p, spans in self.x.seen.items():
            if self.sides.get(p) != side:
                continue
            merged: list[list[float]] = []
            for t0, t1 in sorted(spans):
                if merged and t0 - merged[-1][1] <= config.TRIGGER_SIGHT_GAP_SEC:
                    merged[-1][1] = max(merged[-1][1], t1)
                else:
                    merged.append([t0, t1])
            out += [(a, b, p) for a, b in merged]
        return sorted(out)

    def heard(self, s: Sound) -> bool:
        """A living enemy of the sound's maker heard it (TRIGGER_SOUND_MODEL)."""
        side = self.sides.get(s.player)
        if side is None:
            return False
        ears = [self.pos(p, s.t) for p in self.living("CT" if side == "T" else "T", s.t)]
        ears = np.array([e for e in ears if e is not None]).reshape(-1, 3)
        src = np.asarray(s.xyz, dtype=float)
        if config.TRIGGER_SOUND_MODEL == "fog":
            return heard_by(s.kind, src, ears, np.zeros(len(ears), dtype=bool)) > 0
        radius = s.radius if s.radius is not None else config.CONTROL_SHOT_HEAR_U
        return bool(len(ears) and (np.linalg.norm(ears - src, axis=1) <= radius).any())


def windows(events: list[tuple[float, str]], n: int, sec: float) -> list[tuple[float, list[tuple[float, str]]]]:
    """Non-overlapping bursts: (time of the n-th, its members) whenever `n` events from `n` different sources fall within
    `sec` s; the next burst starts after the last one's members. `events`: (t, source), sorted."""
    out, i = [], 0
    while i < len(events):
        j = _burst_end(events, i, n, sec)
        if j is None:
            i += 1
            continue
        out.append((events[j][0], events[i:j + 1]))
        i = j + 1
    return out


def _burst_end(events: list[tuple[float, str]], i: int, n: int, sec: float) -> int | None:
    who = set()
    for j in range(i, len(events)):
        if events[j][0] - events[i][0] > sec:
            return None
        who.add(events[j][1])
        if len(who) >= n:
            return j
    return None
