"""The CT side of a round as a history, as detailed as the T side's: who held what, who went forward and what happened
to him, the CTs' grenades, who rotated and right after what, the fights, the retake.

Built on ct_round.read_ct (settles, peeks, rotations, retake) and the CT tracks (TRound.ct): their grenades, the
firefights the T side's records name them in, their deaths. A rotation is tied to the last T event the CTs could
have perceived in the CT_STORY_TRIGGER_SEC before it (a T grenade landing, a fight, a T seen): what came before,
never "because". Lines, in round order:

    Setup 1:35: A dziugss Connector, cmtry Cubby | Mid xfl0ud Middle | B dem0n B Short, Krabeni Lamp Room
    Forward: xfl0ud Mid Donut 1:47-1:34, killed Woro at Mid Donut
    Utility: smoke Mid Donut 1:50 (xfl0ud), molotov Lower T 1:24 (dem0n)
    Rotations: cmtry A to B 1:03 after T smoke at B Short 1:06; dziugss A to B 1:00
    Fights: 1:11 Krabeni died (Woro at Ramp); 1:08 dem0n killed sjuush at Ramp
    Retake B 0:12 after plant (3), defused
"""
from __future__ import annotations

from collections import defaultdict

from src import config
from src.clock import clock
from src.layer2_round.ct_round import CTReading, area
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import TRound


def _t_events(r: TRound, geo: Geometry) -> list[tuple[float, str]]:
    """(t, words) of what the CTs could perceive of the T side: grenades landing, fights, Ts seen."""
    out = [(g.land_t, f"T {g.kind} at {geo.tmap.land_region(g)}") for g in r.grenades]
    out += [(c.t, f"fight at {c.region}") for c in r.contacts if c.firearm and c.kind in ("hurt_dealt", "hurt_taken")]
    out += [(t0, f"T seen at {r.regions[p][r.sample(t0)]}") for p, ivs in r.seen.items() for t0, _ in ivs]
    return sorted(out)


def _trigger(events: list[tuple[float, str]], t: float, at) -> str | None:
    before = [(te, w) for te, w in events if t - config.CT_STORY_TRIGGER_SEC <= te <= t]
    return f"{before[-1][1]} {at(before[-1][0])}" if before else None


def ct_story(r: TRound, c: CTReading, geo: Geometry, names: dict[str, str] | None = None) -> list[str]:
    """The CT side's lines for one round (empty without CT tracks)."""
    ct = r.ct
    if ct is None or not ct.players:
        return []
    who = (lambda p: names.get(p, p)) if names else (lambda p: p)
    plant_t = r.plant[0] if r.plant else None
    at = lambda t: clock(t, plant_t)   # noqa: E731  after the plant, time since it (clock.clock)
    lines = []
    t = min(max([s.t0 for s in c.settles], default=config.CT_STORY_SETUP_SEC), config.CT_STORY_SETUP_MAX_SEC)
    i = ct.sample(t)
    by_area: dict[str, list[str]] = defaultdict(list)
    for p in sorted(ct.players, key=who):
        if ct.alive[p][i]:
            reg = str(ct.regions[p][i])
            by_area[area(geo, reg)].append(f"{who(p)} {reg}")
    if by_area:
        lines.append(f"Setup {at(t)}: " + " | ".join(f"{a} {', '.join(by_area[a])}" for a in ("A", "Mid", "B")
                                                         if by_area.get(a)))
    if c.peeks:
        out = []
        for p, reg, t0, t1 in c.peeks:
            fate = [x for x in r.contacts if x.other == p and t0 <= x.t <= t1 + 1.0 and x.kind in ("kill", "death")]
            what = ", ".join(f"died at {reg}" if x.kind == "kill" else f"killed {who(x.player)} at {x.region}"
                             for x in fate)
            out.append(f"{who(p)} {reg} {at(t0)}-{at(t1)}" + (f", {what}" if what else ""))
        lines.append("Forward: " + "; ".join(out))
    if r.ct_grenades:
        lines.append("Utility: " + ", ".join(
            f"{g.kind} {geo.tmap.land_region(g)} {at(g.land_t)}" + (f" ({who(g.thrower)})" if g.thrower else "")
            for g in sorted(r.ct_grenades, key=lambda g: g.land_t)))
    if c.rotations:
        events = _t_events(r, geo)
        rot = []
        for x in c.rotations:
            after = _trigger(events, x.t, at)
            rot.append(f"{who(x.player)} {x.src} to {x.dst} {at(x.t)}" + (f" after {after}" if after else ""))
        lines.append("Rotations: " + "; ".join(rot))
    fights = []
    for x in sorted(r.contacts, key=lambda x: x.t):
        if x.kind == "kill" and x.other:
            fights.append(f"{at(x.t)} {who(x.other)} died ({who(x.player)} at {x.region})")
        elif x.kind == "death" and x.other:
            fights.append(f"{at(x.t)} {who(x.other)} killed {who(x.player)} at {x.region}")
    if fights:
        lines.append("Fights: " + "; ".join(fights[: config.CT_STORY_MAX_FIGHTS]))
    if c.retake:
        rt = c.retake
        text = (f"Retake {rt['site']} {at(rt['t'])} ({rt['n']})" if rt["t"] is not None else f"No retake of {rt['site']}")
        lines.append(text + (", defused" if rt["defused"] else "") + (f", saved {rt['saved']}" if rt["saved"] else ""))
    return lines
