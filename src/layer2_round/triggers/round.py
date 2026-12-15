"""Every trigger and condition of one round (designs/triggers_design.md)."""
from __future__ import annotations

from src.layer2_round.geometry import Geometry
from src.layer2_round.model import TRound
from src.layer2_round.triggers.bomb import bomb_triggers
from src.layer2_round.triggers.conditions import checkpoint_trigger, conditions
from src.layer2_round.triggers.contact import contact_triggers
from src.layer2_round.triggers.ct_side import ct_side_triggers
from src.layer2_round.triggers.model import SPECS, RoundExtras, Trigger
from src.layer2_round.triggers.movement import movement_triggers
from src.layer2_round.triggers.senses import senses_triggers
from src.layer2_round.triggers.utility import utility_triggers
from src.layer2_round.triggers.view import RoundView


def round_triggers(track: TRound, extras: RoundExtras, geo: Geometry,
                   staples: frozenset = frozenset()) -> tuple[list[Trigger], dict]:
    """(every trigger occurrence by time, the round's conditions). Covers the whole round (after the plant too: the
    reader cuts at the plant when it wants pre-plant only). `staples`: (thrower, throw t to 0.01 s) of the staple
    throws, which call no site (U1, U5)."""
    v = RoundView(track, extras, geo)
    util = utility_triggers(v, staples)
    out = (util + contact_triggers(v) + senses_triggers(v) + movement_triggers(v) + ct_side_triggers(v)
           + bomb_triggers(v) + checkpoint_trigger(v, util))
    out.sort(key=lambda x: (x.t, x.id, x.variant))
    return out, conditions(v)


def first_times(triggers: list[Trigger], before: float = float("inf")) -> dict[str, float]:
    """"<id>" and "<id>:<variant>" -> the first time it fired before `before` (the plant, for pre-plant counts)."""
    out: dict[str, float] = {}
    for x in triggers:
        if x.t >= before or x.id not in SPECS:
            continue
        for k in (x.id, f"{x.id}:{x.variant}" if x.variant else None):
            if k is not None and x.t < out.get(k, float("inf")):
                out[k] = x.t
    return out
