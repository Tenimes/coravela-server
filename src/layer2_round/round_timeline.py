"""P1: the team timeline of one round, everything the site-state rules read (design section 3).

Per sample (config.TACTICS_SAMPLE_HZ), from a TRound and the map geometry:
  counted   present and alive, or dead at most TACTICS_DEAD_PRESENCE_SEC ago (then at the death spot)
  need      how many bodies make a group: ceil(NEED_SHARE x alive), clipped to [NEED_MIN, NEED_MAX]
  pres/on/stg  counted players in door(S) / site(S) / stage(S)+door(S)
  navd      each counted player's travel distance to each site (nan when not counted)
  contact   a firearm duel (or a T seeing a living CT) inside site(S) / door(S) in the last CONTACT_PAD_SEC
  bomb_near the bomb (carried, dropped, planted) is in door(S) or stage(S)
Read-only after construction.
"""
from __future__ import annotations

import math

import numpy as np

from src import config
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import TRound
from src.layer2_round.tactical_map import SITES


class Timeline:
    def __init__(self, r: TRound, geo: Geometry):
        self.r, self.geo, self.z = r, geo, geo.zones
        self.times, self.players = r.times, list(r.players)
        self.dt = 1.0 / config.TACTICS_SAMPLE_HZ
        self._build_counted()
        alive_n = np.sum([r.alive[p] & r.present.get(p, r.alive[p]) for p in self.players], axis=0)
        self.alive_n = np.asarray(alive_n, dtype=int).reshape(len(self.times))
        need = np.ceil(config.TACTICS_NEED_SHARE * self.alive_n).astype(int)
        self.need = np.clip(need, config.TACTICS_NEED_MIN, config.TACTICS_NEED_MAX)
        self.need_site = np.maximum(1, self.need - config.TACTICS_NEED_SITE_DELTA)
        self.pres = {s: self.count_in(self.z.door[s]) for s in SITES}
        self.on = {s: self.count_in(self.z.site[s]) for s in SITES}
        self.stg = {s: self.count_in(self.z.stage[s] | self.z.door[s]) for s in SITES}
        self.contact_on = {s: self._contact_flags(self.z.site[s]) for s in SITES}
        self.contact_door = {s: self._contact_flags(self.z.door[s]) for s in SITES}
        self.bomb_near = {s: self._bomb_near(s) for s in SITES}

    # ── who counts, where ────────────────────────────────────────────────────

    def _build_counted(self) -> None:
        """counted (k, n), regions (k, n) and navd {site: (k, n)} with dead players kept at their death spot."""
        r, n = self.r, len(self.times)
        self.counted = np.zeros((len(self.players), n), dtype=bool)
        self.regions = np.empty((len(self.players), n), dtype=object)
        self.navd = {s: np.full((len(self.players), n), np.nan) for s in SITES}
        for k, p in enumerate(self.players):
            live = r.alive[p] & r.present.get(p, np.ones(n, dtype=bool))
            self.regions[k] = r.regions[p]
            self.counted[k] = live
            for s in SITES:
                self.navd[s][k, live] = r.navd[p][s][live]
            death = next((d for d in r.deaths if d.player == p), None)
            if death is None:
                continue
            recent = ~r.alive[p] & (self.times >= death.t) & (self.times - death.t <= config.TACTICS_DEAD_PRESENCE_SEC)
            last = max(0, r.sample(death.t) - 1)
            self.counted[k, recent] = True
            self.regions[k, recent] = death.region
            for s in SITES:
                self.navd[s][k, recent] = r.navd[p][s][last]

    def in_zone(self, zone: frozenset[str]) -> np.ndarray:
        """(k, n) counted players inside the zone."""
        return self.counted & np.isin(self.regions, list(zone))

    def count_in(self, zone: frozenset[str]) -> np.ndarray:
        return self.in_zone(zone).sum(axis=0)

    def index(self, t: float) -> int:
        return self.r.sample(t)

    def samples(self, sec: float) -> int:
        return max(1, int(round(sec * config.TACTICS_SAMPLE_HZ)))

    # ── order statistics on site distance ─────────────────────────────────────

    def dm(self, site: str, i: int, players: np.ndarray, m: int) -> float:
        """The m-th smallest site distance among the given player rows at sample i (smallest when fewer)."""
        d = np.sort(self.navd[site][players, i])
        d = d[np.isfinite(d)]
        return float(d[min(m, len(d)) - 1]) if len(d) else math.nan

    def d3_pair(self, site: str, j0: int, j1: int) -> tuple[float, float]:
        """d3 at two samples, both over the players counted at BOTH (so a death does not look like a move)."""
        both = np.flatnonzero(self.counted[:, j0] & self.counted[:, j1])
        m = config.TACTICS_NEED_MAX
        return self.dm(site, j0, both, m), self.dm(site, j1, both, m)

    def push(self, site: str, i: int, m: int) -> bool:
        """Inward movement inside the entrance: the m-th nearest of the players who were in door(S) at BOTH
        ends of the window got RISE_U nearer. Players arriving during the window are not in that set, so
        walking from staging into the entrance never counts."""
        j = i - self.samples(config.TACTICS_RISE_WINDOW_SEC)
        if j < 0:
            return False
        door = list(self.z.door[site])
        inside = self.counted[:, j] & self.counted[:, i] & np.isin(self.regions[:, j], door) & np.isin(self.regions[:, i], door)
        rows = np.flatnonzero(inside)
        if len(rows) < m:
            return False
        return self.dm(site, j, rows, m) - self.dm(site, i, rows, m) >= config.TACTICS_RISE_U

    # ── contact and bomb ─────────────────────────────────────────────────────

    def _contact_flags(self, zone: frozenset[str]) -> np.ndarray:
        """Samples with a firearm duel (or a T seeing a living CT) with the T inside the zone in the last pad."""
        flags = np.zeros(len(self.times), dtype=bool)
        pad = config.TACTICS_CONTACT_PAD_SEC
        for c in self.r.contacts:
            if c.firearm and c.region in zone:
                flags |= (self.times >= c.t) & (self.times <= c.t + pad)
        for p, intervals in self.r.sees.items():
            k = self.players.index(p) if p in self.players else None
            for t0, t1 in intervals:
                span = (self.times >= t0) & (self.times <= t1 + pad)
                if k is not None:
                    span &= np.isin(self.regions[k], list(zone))
                flags |= span
        return flags

    def _bomb_near(self, site: str) -> np.ndarray:
        """The bomb is in door(S) or stage(S): the carrier's region; a dropped bomb counts in its region and
        regions within BOMB_DROP_HOPS (a thrown bomb travels); after the plant, at the planted site."""
        zone = self.z.door[site] | self.z.stage[site]
        out = np.zeros(len(self.times), dtype=bool)
        if self.r.carrier is not None:
            for k, p in enumerate(self.players):
                carrying = self.r.carrier == p
                out |= carrying & np.isin(self.regions[k], list(zone))
        tmap = self.geo.tmap
        for t0, t1, region in self.r.drops:
            if any(tmap.hop(region, z) <= config.TACTICS_BOMB_DROP_HOPS for z in zone):
                out |= (self.times >= t0) & (self.times <= t1)
        if self.r.plant is not None and self.r.plant[1] == site:
            out |= self.times >= self.r.plant[0]
        return out

    # ── small helpers ────────────────────────────────────────────────────────

    def runs(self, mask: np.ndarray, min_sec: float, merge_sec: float = 0.0) -> list[tuple[int, int]]:
        """Maximal runs of True (sample index ranges, inclusive), merged across gaps <= merge_sec, kept when
        they last >= min_sec."""
        idx = np.flatnonzero(mask)
        if not len(idx):
            return []
        step = self.samples(merge_sec) + 1 if merge_sec > 0 else 1     # index difference of a mergeable gap
        breaks = np.flatnonzero(np.diff(idx) > step)
        starts = np.r_[idx[0], idx[breaks + 1]]
        ends = np.r_[idx[breaks], idx[-1]]
        return [(int(a), int(b)) for a, b in zip(starts, ends)
                if self.times[b] - self.times[a] + self.dt >= min_sec]

    def player_region(self, p: str, i: int) -> str:
        return str(self.regions[self.players.index(p), i])
