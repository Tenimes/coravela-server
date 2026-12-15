"""What the sides see and hear: I1 T seen, I2 two Ts seen together, I3 AWP shown, I4 quiet start, CT4 T spots a CT,
S1 three runners heard, S2 footsteps before seen, S3 shots heard. Sightings come from RoundExtras.seen (living enemies
only, TRIGGER_SIGHT_SOURCE), sounds count when a living enemy heard them (TRIGGER_SOUND_MODEL)."""
from __future__ import annotations

from src import config
from src.layer2_round.triggers.contact import AWP, duels
from src.layer2_round.triggers.model import Trigger, spec_trigger
from src.layer2_round.triggers.view import RoundView, windows


def seen_starts(v: RoundView, side: str) -> list[tuple[float, str, str | None]]:
    """(t, player, group where he stood) at the start of every sighting of a `side` player."""
    return [(t0, p, v.group_at(p, t0)) for t0, _, p in v.sightings(side)]


def sight_triggers(v: RoundView) -> list[Trigger]:
    """I1 (every T sighting, by group), I2, CT4 (every CT sighting by a living T, by the CT's group)."""
    out = [spec_trigger("I1", g, t, {"player": p}) for t, p, g in seen_starts(v, "T") if g is not None]
    out += [spec_trigger("CT4", g, t, {"player": p}) for t, p, g in seen_starts(v, "CT") if g is not None]
    by_group: dict[str, list[tuple[float, str]]] = {}
    for t, p, g in seen_starts(v, "T"):
        if g is not None:
            by_group.setdefault(g, []).append((t, p))
    for g, ev in by_group.items():
        for t, members in windows(ev, 2, config.TRIGGER_PAIR_SEEN_SEC):
            out.append(spec_trigger("I2", g, t, {"players": sorted({p for _, p in members})}))
    return out


def awp_shown(v: RoundView) -> list[Trigger]:
    """I3: the first time the CTs could learn of a T AWP, per way: seen in hand, its shot heard, a kill with it."""
    ways: dict[str, tuple[float, str]] = {}
    for t0, t1, p in v.sightings("T"):
        lane = v.r
        held = [i for i in range(lane.sample(t0), lane.sample(t1) + 1) if lane.weapon.get(p) is not None
                and lane.weapon[p][i] == AWP]
        if held:
            t = max(t0, float(lane.times[held[0]]))
            if t < ways.get("seen", (float("inf"),))[0]:
                ways["seen"] = (t, p)
    shot = next((s for s in sorted(v.x.sounds, key=lambda s: s.t) if s.kind == "shot" and s.weapon == AWP
                 and v.sides.get(s.player) == "T" and v.heard(s)), None)
    if shot is not None:
        ways["heard"] = (shot.t, shot.player)
    kill = next((k for k in sorted(v.x.kills, key=lambda k: k.t) if k.killer_side == "T" and k.weapon == AWP), None)
    if kill is not None:
        ways["killfeed"] = (kill.t, kill.killer)
    if not ways:
        return []
    how, (t, p) = min(ways.items(), key=lambda w: w[1][0])
    return [spec_trigger("I3", "", t, {"how": how, "player": p, "ways": {k: round(w[0], 3) for k, w in ways.items()}})]


def quiet_start(v: RoundView) -> list[Trigger]:
    """I4: no T seen and no duel by TRIGGER_QUIET_SEC, with the round still on then; t = TRIGGER_QUIET_SEC."""
    t = config.TRIGGER_QUIET_SEC
    seen = any(t0 < t for t0, _, _ in v.sightings("T"))
    duel = any(d[0] < t for d in duels(v))
    return [] if seen or duel or v.end <= t else [spec_trigger("I4", "", t)]


def heard_triggers(v: RoundView) -> list[Trigger]:
    """S1 (every TRIGGER_RUNNERS_MIN different Ts' footsteps heard in one group within TRIGGER_RUNNERS_SEC), S2 (the
    first footstep heard in a group before any T is seen there), S3 (the first T shot heard per group)."""
    first_seen: dict[str, float] = {}
    for t, _, g in seen_starts(v, "T"):
        if g is not None:
            first_seen.setdefault(g, t)
    steps: dict[str, list[tuple[float, str]]] = {}
    out, shots = [], set()
    for s in sorted(v.x.sounds, key=lambda s: s.t):
        g = v.group(s.region)
        if v.sides.get(s.player) != "T" or g is None or (s.kind == "shot" and g in shots) or not v.heard(s):
            continue
        if s.kind == "shot":
            shots.add(g)
            out.append(spec_trigger("S3", g, s.t, {"player": s.player, "weapon": s.weapon}))
            continue
        if not steps.get(g) and s.t < first_seen.get(g, float("inf")):
            out.append(spec_trigger("S2", g, s.t, {"player": s.player, "seen_t": first_seen.get(g)}))
        steps.setdefault(g, []).append((s.t, s.player))
    for g, ev in steps.items():
        for t, members in windows(ev, config.TRIGGER_RUNNERS_MIN, config.TRIGGER_RUNNERS_SEC):
            out.append(spec_trigger("S1", g, t, {"players": sorted({p for _, p in members})}))
    return out


def senses_triggers(v: RoundView) -> list[Trigger]:
    return sight_triggers(v) + awp_shown(v) + quiet_start(v) + heard_triggers(v)
