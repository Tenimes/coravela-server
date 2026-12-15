"""The bomb: B1 carrier seen, B2 bomb dropped alive (a pass), B3 carrier killed. Carriers from RoundExtras.carried
(the c4 events' carried intervals, every carrier's turn merged)."""
from __future__ import annotations

from src import config
from src.layer2_round.triggers.model import Trigger, spec_trigger
from src.layer2_round.triggers.view import RoundView


def carried(v: RoundView) -> list[tuple[float, float, str]]:
    """(t0, t1, carrier) with one carrier's back-to-back intervals merged, by start."""
    out: list[list] = []
    for t0, t1, p in sorted(v.x.carried):
        if out and out[-1][2] == p and t0 - out[-1][1] <= config.TRIGGER_DROP_DEATH_SEC:
            out[-1][1] = max(out[-1][1], t1)
        else:
            out.append([t0, t1, p])
    return [tuple(x) for x in out]


def carrier_seen(v: RoundView) -> list[Trigger]:
    """B1: every time the carrier is in sight of a living CT (the first moment of a sighting while he has it)."""
    spans = carried(v)
    out = []
    for t0, t1, p in v.sightings("T"):
        hit = [max(t0, a) for a, b, c in spans if c == p and a <= t1 and b >= t0]
        if hit:
            t = min(hit)
            out.append(spec_trigger("B1", v.group_at(p, t) or "", t, {"player": p}))
    return out


def bomb_drops(v: RoundView) -> list[Trigger]:
    """B2: the bomb dropped from TRIGGER_BOMB_DROP_FROM_SEC on by a carrier who lives on (not his death, not the
    plant, not the round's end). B3: the carrier killed (dropped at his death)."""
    plant_t = v.r.plant[0] if v.r.plant else None
    deaths = {k.victim: k.t for k in v.x.kills}
    near = config.TRIGGER_DROP_DEATH_SEC
    out = []
    for t0, t1, p in carried(v):
        if (plant_t is not None and abs(t1 - plant_t) <= near) or t1 >= v.end - near:
            continue
        died = deaths.get(p)
        if died is not None and abs(died - t1) <= near:
            out.append(spec_trigger("B3", v.group_at(p, died - 1.0 / config.SAMPLE_HZ) or "", died, {"player": p}))
        elif t1 >= config.TRIGGER_BOMB_DROP_FROM_SEC:
            out.append(spec_trigger("B2", v.group_at(p, t1) or "", t1, {"player": p}))
    return out


def bomb_triggers(v: RoundView) -> list[Trigger]:
    return carrier_seen(v) + bomb_drops(v)
