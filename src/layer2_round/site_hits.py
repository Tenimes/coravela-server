"""P2: what the team did at each site, in order of depth (design section 4, P2).

  control   enough players (need) in the site's entrances, without a hit
  pressure  2+ players on the site, or 2+ at its door in a fight (no bomb needed)
  hit       bodies on the site proper (need_site on it and need in the door); or a site fight with the
            bomb near; or a push met at the door with the bomb (players already inside the entrance get
            RISE_U nearer, so a walk into the entrance is never a hit); or the plant
Same-site hits within HIT_REFORM_SEC form one episode ("hit 1:30, stopped at Ramp, re-hit 1:05"). The
primary episode is the one with the most evidence (bodies, full set, bomb, deaths at the site, plant).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from src import config
from src.layer2_round.set_plays import Detection
from src.layer2_round.round_timeline import Timeline


@dataclass
class Hit:
    site: str
    i0: int
    i1: int
    t_start: float
    t_end: float
    site_t: float | None          # first moment bodies were on the site proper
    hit_t: float                  # the printed hit time: site_t, else the start
    door_t: float                 # when the group arrived at the door
    peak_pres: int
    max_on: int                   # players who reached the site proper
    deaths_in: int                # our players who died in the door during the hit
    bomb_in: bool
    plant: bool
    stopped_at: str | None        # entrance where a hit that never reached the site stopped
    solo: bool                    # one man (a ninja plant or a lone push)


@dataclass
class Episode:
    site: str
    hits: list[Hit]
    printed: Detection | None = None      # the set play printed for this attempt
    shared: bool = False                  # another set fits as well ("S1 or S2 (shared tokens)")
    alternative: str | None = None

    @property
    def first(self) -> Hit:
        return self.hits[0]

    t_start = property(lambda self: self.hits[0].t_start)
    t_end = property(lambda self: self.hits[-1].t_end)
    door_t = property(lambda self: self.hits[0].door_t)
    hit_t = property(lambda self: self.hits[0].hit_t)
    rehits = property(lambda self: [h.hit_t for h in self.hits[1:]])
    peak_pres = property(lambda self: max(h.peak_pres for h in self.hits))
    max_on = property(lambda self: max(h.max_on for h in self.hits))
    deaths_in = property(lambda self: sum(h.deaths_in for h in self.hits))
    bomb_in = property(lambda self: any(h.bomb_in for h in self.hits))
    plant = property(lambda self: any(h.plant for h in self.hits))
    solo = property(lambda self: all(h.solo for h in self.hits))

    @property
    def score(self) -> float:
        full = self.printed is not None and self.printed.full
        return (self.peak_pres + config.TACTICS_W_SET * full + config.TACTICS_W_BOMB * self.bomb_in
                + self.deaths_in + config.TACTICS_W_PLANT * self.plant)


@dataclass
class Run:
    """A control or pressure stretch at one site."""
    site: str
    kind: str                     # "control" / "pressure" / "staged"
    i0: int
    i1: int
    t0: float
    t1: float
    peak: int                     # most players at once
    regions: list[str] = field(default_factory=list)   # regions the players held, most used first
    contact: bool = False


# ── hits ─────────────────────────────────────────────────────────────────────

def hit_mask(tl: Timeline, s: str) -> np.ndarray:
    pres, on, need = tl.pres[s], tl.on[s], tl.need
    bodies = (on >= tl.need_site) & (pres >= need)
    site_fight = (pres >= config.TACTICS_CONTACT_MIN_PRES) & tl.contact_on[s] & tl.bomb_near[s]
    door_push = np.array([pres[i] >= need[i] and tl.contact_door[s][i] and tl.bomb_near[s][i]
                          and tl.push(s, i, int(need[i])) for i in range(len(tl.times))], dtype=bool)
    planted = np.zeros(len(tl.times), dtype=bool)
    if tl.r.plant is not None and tl.r.plant[1] == s:
        planted = tl.times >= tl.r.plant[0]
    return bodies | site_fight | door_push | planted


def hits_at(tl: Timeline, s: str) -> list[Hit]:
    return [_hit(tl, s, a, b) for a, b in tl.runs(hit_mask(tl, s), config.TACTICS_HIT_MIN_SEC,
                                                   config.TACTICS_HIT_MERGE_SEC)]


def _hit(tl: Timeline, s: str, a: int, b: int) -> Hit:
    z, t = tl.z, tl.times
    on_site = np.flatnonzero(tl.on[s][a:b + 1] >= tl.need_site[a:b + 1])
    site_t = float(t[a + on_site[0]]) if len(on_site) else None
    door_i = door_arrival(tl, s, a)
    span = slice(door_i, b + 1)
    reached = tl.in_zone(z.site[s])[:, span].any(axis=1)
    deaths = [d for d in tl.r.deaths if d.region in z.door[s] and t[door_i] <= d.t <= t[b]]
    # the plant clause starts a run at the first sample after the plant, so allow one sample before t[a]
    plant = tl.r.plant is not None and tl.r.plant[1] == s and t[a] - tl.dt <= tl.r.plant[0] <= t[b] + tl.dt
    peak = int(tl.pres[s][span].max())
    hit_t = site_t if site_t is not None else float(t[a])
    if plant and hit_t > tl.r.plant[0]:
        hit_t = float(t[a])           # the planter was on the site before the group was: the plant starts the hit
    return Hit(s, a, b, float(t[a]), float(t[b]), site_t, hit_t,
               float(t[door_i]), peak, int(reached.sum()), len(deaths), bool(tl.bomb_near[s][a:b + 1].any()),
               plant, None if reached.any() else _stopped_at(tl, s, door_i, b), peak <= 1)


def door_arrival(tl: Timeline, s: str, i0: int) -> int:
    """Start of the group's presence at the door that leads into this hit; for a hit with fewer bodies,
    the first time a counted player entered the door within DOOR_LOOKBACK_SEC."""
    m = np.minimum(config.TACTICS_CONTACT_MIN_PRES, tl.need)
    pres = tl.pres[s]
    if pres[i0] >= m[i0]:
        i = i0
        while i > 0 and pres[i - 1] >= m[i - 1]:
            i -= 1
        return i
    inside = tl.in_zone(tl.z.door[s]).any(axis=0)
    lo = max(1, i0 - tl.samples(config.TACTICS_DOOR_LOOKBACK_SEC))
    entered = [i for i in range(lo, i0 + 1) if inside[i] and not inside[i - 1]]
    return entered[0] if entered else i0


def _stopped_at(tl: Timeline, s: str, a: int, b: int) -> str | None:
    """The entrance region most used by the players in the door (they never reached the site)."""
    entry = tl.z.entry[s]
    seen = Counter(tl.z.entry_name[str(r)] for r in tl.regions[:, a:b + 1][tl.counted[:, a:b + 1]] if r in entry)
    return seen.most_common(1)[0][0] if seen else None


# ── pressure and control ─────────────────────────────────────────────────────

def _outside(tl: Timeline, hits: list[Hit]) -> np.ndarray:
    free = np.ones(len(tl.times), dtype=bool)
    for h in hits:
        free[h.i0:h.i1 + 1] = False
    return free


def pressures_at(tl: Timeline, s: str, hits: list[Hit]) -> list[Run]:
    cmp = config.TACTICS_CONTACT_MIN_PRES
    mask = ((tl.on[s] >= cmp) | ((tl.pres[s] >= cmp) & tl.contact_door[s])) & _outside(tl, hits)
    return [make_run(tl, s, "pressure", a, b, tl.z.door[s]) for a, b in tl.runs(mask, config.TACTICS_HIT_MIN_SEC)]


def controls_at(tl: Timeline, s: str, hits: list[Hit]) -> list[Run]:
    mask = (tl.pres[s] >= tl.need) & _outside(tl, hits)
    return [make_run(tl, s, "control", a, b, tl.z.door[s]) for a, b in tl.runs(mask, config.TACTICS_CONTROL_MIN_SEC)]


def make_run(tl: Timeline, s: str, kind: str, a: int, b: int, zone: frozenset[str]) -> Run:
    inside = tl.in_zone(zone)[:, a:b + 1]
    regions = Counter(str(r) for r in tl.regions[:, a:b + 1][inside])
    return Run(s, kind, a, b, float(tl.times[a]), float(tl.times[b]), int(inside.sum(axis=0).max()),
               [r for r, _ in regions.most_common()], bool(tl.contact_door[s][a:b + 1].any()))


# ── episodes and the primary attempt ─────────────────────────────────────────

def episodes(hits: list[Hit]) -> list[Episode]:
    out: list[Episode] = []
    for h in hits:
        if out and h.t_start - out[-1].t_end <= config.TACTICS_HIT_REFORM_SEC:
            out[-1].hits.append(h)
        else:
            out.append(Episode(h.site, [h]))
    return out


def primary(eps: list[Episode]) -> Episode | None:
    """The attempt with the most evidence; ties -> the earliest."""
    if not eps:
        return None
    return max(eps, key=lambda e: (e.score, -e.t_start))
