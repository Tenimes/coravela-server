"""Team shapes: where the five players are at one moment, compared with a tolerance in moves.

The distance between two shapes is the smallest number of region-to-region moves (hops on the
connections graph) that turns one into the other, matching players to positions optimally. So
"2 Ramp 2 Mid 1 B" and "1 Ramp 3 Mid 1 B" are one move apart. A dead player stays where he died.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment

from src import config
from src.layer2_round.model import TRound
from src.layer2_round.tactical_map import TacticalMap


@dataclass(frozen=True)
class Slot:
    player: str
    region: str
    alive: bool


Shape = tuple[Slot, ...]


def shape_at(r: TRound, t: float) -> Shape:
    i = r.sample(t)
    slots = []
    for p in r.players:
        if r.alive[p][i]:
            slots.append(Slot(p, str(r.regions[p][i]), True))
            continue
        death = next((d for d in r.deaths if d.player == p), None)
        region = death.region if death else str(r.regions[p][max(0, int(np.sum(r.alive[p])) - 1)])
        slots.append(Slot(p, region, False))
    return tuple(slots)


def moves(a: Shape, b: Shape, tmap: TacticalMap) -> float:
    """Minimum total hops (each capped at TACTICS_MOVE_CAP) to turn shape a into shape b."""
    cap = config.TACTICS_MOVE_CAP
    n = max(len(a), len(b))
    cost = np.full((n, n), float(cap))
    for i, sa in enumerate(a):
        for j, sb in enumerate(b):
            cost[i, j] = min(tmap.hop(sa.region, sb.region), cap)
    rows, cols = linear_sum_assignment(cost)
    return float(cost[rows, cols].sum())


def describe(shape: Shape) -> str:
    """"2 Lower T, 1 Dark, 1 Ramp, 1 Middle (dead: 1 Ramp)"."""
    alive = Counter(s.region for s in shape if s.alive)
    dead = Counter(s.region for s in shape if not s.alive)
    text = ", ".join(f"{n} {reg}" for reg, n in alive.most_common())
    if dead:
        text += " (dead: " + ", ".join(f"{n} {reg}" for reg, n in dead.most_common()) + ")"
    return text


def occupancy(r: TRound, tmap: TacticalMap, t0: float, t1: float) -> np.ndarray:
    """Share of living player-time spent in each group (tmap.group_names order) between t0 and t1.
    Time in T spawn is left out: every round starts there, so it would make rounds look alike."""
    idx = {g: k for k, g in enumerate(tmap.group_names)}
    counts = np.zeros(len(idx))
    mask = (r.times >= t0) & (r.times < t1)
    for p in r.players:
        live = mask & r.alive[p]
        for region in r.regions[p][live]:
            group = tmap.group_of(str(region))
            if group != "T_spawn":
                counts[idx[group]] += 1
    total = counts.sum()
    return counts / total if total else counts


def profile_distance(p: np.ndarray, q: np.ndarray, tmap: TacticalMap) -> float:
    """Earth mover's distance between two occupancy profiles, ground distance = hops between groups."""
    if not p.any() or not q.any():
        return float(config.TACTICS_MOVE_CAP)
    units = config.TACTICS_PROFILE_UNITS
    a, b = _units(p, units), _units(q, units)
    cost = tmap.group_hops[np.ix_(a, b)]
    rows, cols = linear_sum_assignment(cost)
    return float(cost[rows, cols].sum()) / units


def entry_label(tl, k: int, ep, lurkers: set[str]) -> str:
    """How player row k came into the episode's site: the entrance he entered it from ("Ramp", "A Main";
    "via B Long" when he came another way, e.g. a CT-side wrap), "site" when he was on it all along, the
    entrance where he stopped, "lurk <region>", "dead <region>", or "at <region>" where he stayed."""
    z, s = tl.z, ep.site
    a = max(0, tl.index(ep.door_t - config.TACTICS_DOOR_LOOKBACK_SEC))
    b = tl.index(ep.t_end + config.TACTICS_HIT_MERGE_SEC)
    regs, live = tl.regions[k, a:b + 1], tl.counted[k, a:b + 1]
    on_site = np.array([live[i] and regs[i] in z.site[s] for i in range(len(regs))])
    if on_site.all():
        return "site"
    if on_site.any():
        first = int(np.argmax(on_site))
        before = [str(r) for r in regs[:first][live[:first]] if r not in z.site[s]]
        if before:
            return z.entry_name[before[-1]] if before[-1] in z.entry[s] else f"via {before[-1]}"
        return "site"
    entries = [str(r) for r in regs[live] if r in z.entry[s]]
    if entries:
        return z.entry_name[entries[0]]
    p = tl.players[k]
    last = str(regs[live][-1]) if live.any() else str(regs[-1])
    if p in lurkers:
        return f"lurk {last}"
    if tl.r.death_t(p) is not None and tl.r.death_t(p) <= ep.t_end:
        return f"dead {last}"
    return f"at {last}"


def entry_shape(labels: list[str]) -> str:
    """Identical labels merged, most common first: "3 Ramp 2 via B Long", "5 Ramp"."""
    counts = Counter(labels)
    return " ".join(f"{n} {label}" for label, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def _units(p: np.ndarray, units: int) -> np.ndarray:
    """Group index repeated once per 1/units of mass (largest-remainder rounding): the earth mover's
    distance then becomes an exact assignment problem, at most 1/units of a hop off."""
    raw = p / p.sum() * units
    n = np.floor(raw).astype(int)
    for i in np.argsort(-(raw - n))[: units - n.sum()]:
        n[i] += 1
    return np.repeat(np.arange(len(p)), n)
