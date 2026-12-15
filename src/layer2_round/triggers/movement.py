"""The Ts' pace (not their routes): V1 team slows, V2 the go. Speeds are TRound's XY speeds at TACTICS_SAMPLE_HZ;
both count from TRIGGER_FROM_SEC (the walk out of spawn is not a pace)."""
from __future__ import annotations

import numpy as np

from src import config
from src.layer2_round.triggers.model import Trigger, spec_trigger
from src.layer2_round.triggers.view import RoundView


def _lanes(v: RoundView) -> tuple[np.ndarray, np.ndarray]:
    """(alive, speed), each (players, samples)."""
    r = v.r
    if not r.players:
        return np.zeros((0, len(r.times)), dtype=bool), np.zeros((0, len(r.times)))
    alive = np.array([r.alive[p] for p in r.players], dtype=bool)
    speed = np.array([np.nan_to_num(r.speed.get(p, np.zeros(len(r.times)))) for p in r.players], dtype=float)
    return alive, speed


def slow_triggers(v: RoundView) -> list[Trigger]:
    """V1: every living T slower than TRIGGER_SLOW_SPEED_U for TRIGGER_SLOW_SEC; t = the end of that stretch. One per
    stretch: the next needs a T moving again first."""
    alive, speed = _lanes(v)
    times = v.r.times
    slow = (~alive | (speed < config.TRIGGER_SLOW_SPEED_U)).all(axis=0) & alive.any(axis=0) \
        & (times >= config.TRIGGER_FROM_SEC)
    out, start = [], None
    for i, s in enumerate(slow):
        if not s:
            start = None
            continue
        if start is None:
            start = i
        elif start >= 0 and times[i] - times[start] >= config.TRIGGER_SLOW_SEC:
            out.append(spec_trigger("V1", "", times[i], {"from": float(times[start]), "alive": int(alive[:, i].sum())}))
            start = -1                                   # fired: wait for the stretch to end
    return out


def go_triggers(v: RoundView) -> list[Trigger]:
    """V2: TRIGGER_GO_MIN or more Ts running (faster than TRIGGER_RUN_SPEED_U) after TRIGGER_GO_QUIET_SEC with at most
    TRIGGER_GO_QUIET_MAX running; t = the first sample with them running."""
    alive, speed = _lanes(v)
    times = v.r.times
    running = (alive & (speed > config.TRIGGER_RUN_SPEED_U)).sum(axis=0)
    out = []
    for i in range(len(times)):
        if times[i] < config.TRIGGER_FROM_SEC or running[i] < config.TRIGGER_GO_MIN:
            continue
        j = int(np.searchsorted(times, times[i] - config.TRIGGER_GO_QUIET_SEC))
        if times[i] - times[j] >= config.TRIGGER_GO_QUIET_SEC - 1e-9 and running[j:i].max(initial=0) \
                <= config.TRIGGER_GO_QUIET_MAX:
            out.append(spec_trigger("V2", "", times[i], {"running": int(running[i])}))
    return out


def movement_triggers(v: RoundView) -> list[Trigger]:
    return slow_triggers(v) + go_triggers(v)
