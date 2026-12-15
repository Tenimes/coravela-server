"""Where each player went and what he was doing there: his route through the round.

A route is the player's samples merged into legs: one leg per stay in one region, labelled with layer 1's
macrostate he spent most of it in (when layer 1 ran: demo_rounds.with_layer1) and the microstates seen in it
(jiggle peeks, a flash held out, an aim held). Legs shorter than POS_MIN_LEG_SEC are passing through: they are
folded into the next leg, so "T Spawn, Mid, B Ramp" is not broken by a second on a region border.

    Krabeni  T Spawn 1:55-1:47 setup, Mid 1:47-1:34 rushing, B Ramp 1:34-1:07 waiting (jiggle x3, flash held)
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from src import config
from src.clock import clock
from src.layer2_round.model import TRound

_NONE = "NONE"
_STATE_WORDS = {"INITIAL_SETUP": "setup", "WAITING": "waiting", "REPOSITION": "moving", "ROTATING": "rotating",
                "RUSHING": "rushing", "LURKING": "lurking", "CONTACT": "fighting"}
_MICRO_WORDS = {"JIGGLE_PEEK": "jiggle", "HOLDING_FLASH": "flash held", "CROSS_PUTTING": "aim held",
                "ANTIFLASH_WAIT": "turned from a flash", "BOOSTING": "boosted", "BOOSTING_TEAMMATE": "boosting"}


@dataclass
class Leg:
    region: str
    t0: float
    t1: float
    state: str = _NONE                                   # layer 1 macrostate most of the leg ("NONE": none / not run)
    micro: Counter = field(default_factory=Counter)      # microstate -> how many separate times it started here
    died: bool = False                                   # the leg ends with his death


def route(r: TRound, player: str) -> list[Leg]:
    """The player's legs from the start of the round to his death or the end of the round."""
    alive = r.alive[player]
    if not alive.any():
        return []
    last = int(np.flatnonzero(alive)[-1])
    regions = r.regions[player][: last + 1]
    times = r.times[: last + 1]
    macro = r.macro.get(player)
    micro = r.micro.get(player)
    legs: list[Leg] = []
    start = 0
    for i in range(1, last + 2):
        if i <= last and regions[i] == regions[start]:
            continue
        legs.append(_leg(str(regions[start]), times, start, i - 1, macro, micro))
        start = i
    legs = _fold(legs)
    legs[-1].died = r.death_t(player) is not None
    return legs


def _leg(region: str, times: np.ndarray, s: int, e: int, macro, micro) -> Leg:
    t1 = float(times[min(e + 1, len(times) - 1)]) if e + 1 < len(times) else float(times[e])
    leg = Leg(region, float(times[s]), t1)
    if macro is not None:
        top = Counter(str(x) for x in macro[s:e + 1] if str(x) != _NONE).most_common(1)
        leg.state = top[0][0] if top else _NONE
    if micro is not None:
        lane = [str(x) for x in micro[s:e + 1]]
        starts = [m for k, m in enumerate(lane) if m != _NONE and (k == 0 or lane[k - 1] != m)]
        leg.micro = Counter(starts)
    return leg


def _fold(legs: list[Leg]) -> list[Leg]:
    """Legs shorter than POS_MIN_LEG_SEC join the next one (or the previous one at the end); neighbours in the
    same region then merge."""
    out: list[Leg] = []
    carry: Leg | None = None
    for leg in legs:
        if carry is not None:
            leg = Leg(leg.region, carry.t0, leg.t1, leg.state, carry.micro + leg.micro, leg.died)
            carry = None
        if leg.t1 - leg.t0 < config.POS_MIN_LEG_SEC and leg is not legs[-1]:
            carry = leg
            continue
        if out and out[-1].region == leg.region:
            prev = out[-1]
            longer = prev if prev.t1 - prev.t0 >= leg.t1 - leg.t0 else leg
            out[-1] = Leg(prev.region, prev.t0, leg.t1, longer.state, prev.micro + leg.micro, leg.died)
            continue
        out.append(leg)
    if carry is not None:
        if out:
            prev = out[-1]
            out[-1] = Leg(prev.region, prev.t0, carry.t1, prev.state, prev.micro + carry.micro, carry.died)
        else:
            out.append(carry)
    return out


def leg_text(leg: Leg, plant_t: float | None = None) -> str:
    """"B Ramp 1:34-1:07 waiting (jiggle x3, flash held)": the round clock, as everywhere (clock.clock)."""
    text = f"{leg.region} {clock(leg.t0, plant_t)}-{clock(leg.t1, plant_t)}"
    if leg.state != _NONE:
        text += f" {_STATE_WORDS.get(leg.state, leg.state.lower())}"
    bits = [f"{_MICRO_WORDS.get(m, m.lower())}" + (f" x{n}" if n > 1 else "")
            for m, n in sorted(leg.micro.items(), key=lambda kv: -kv[1])]
    if bits:
        text += f" ({', '.join(bits)})"
    if leg.died:
        text += ", died"
    return text


def route_text(legs: list[Leg], plant_t: float | None = None) -> str:
    return ", ".join(leg_text(leg, plant_t) for leg in legs)
