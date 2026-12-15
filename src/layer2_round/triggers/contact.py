"""Contact and death triggers: C1 first duel, C2 opening kill, C3 T death untraded, C4 site fight, C5 flash kill,
C6 CT AWP pick, M1 two up / two down, M2 AWPer dead. A death's time is its killfeed time (R5), its place the victim's
group (his last sample before the kill)."""
from __future__ import annotations

from src import config
from src.layer2_round.triggers.model import Kill, Trigger, spec_trigger
from src.layer2_round.triggers.view import RoundView, windows

AWP = "AWP"


def duels(v: RoundView) -> list[tuple[float, str, str, str | None]]:
    """(t, attacker, victim, victim's group) of every firearm damage between a T and a CT, by time."""
    out = []
    for c in v.r.contacts:
        if not c.firearm or c.kind not in ("hurt_dealt", "hurt_taken") or c.other is None:
            continue
        attacker, victim = (c.player, c.other) if c.kind == "hurt_dealt" else (c.other, c.player)
        out.append((c.t, attacker, victim, v.group_at(victim, c.t)))
    return sorted(out, key=lambda d: d[0])


def first_duel_triggers(v: RoundView) -> list[Trigger]:
    """C1: the first firearm damage between a T and a CT in each group (the victim's)."""
    out, done = [], set()
    for t, attacker, victim, g in duels(v):
        if g is not None and g not in done:
            done.add(g)
            out.append(spec_trigger("C1", g, t, {"attacker": attacker, "victim": victim},
                                    side=v.sides.get(attacker, "T")))
    return out


def _victim_group(v: RoundView, k: Kill) -> str | None:
    return v.group_at(k.victim, k.t - 1.0 / config.SAMPLE_HZ)


def kill_triggers(v: RoundView) -> list[Trigger]:
    """C2 (the round's first kill, by the victim's side), C3, C4, C5, C6, M2."""
    kills = sorted(v.x.kills, key=lambda k: k.t)
    out = []
    if kills:
        k = kills[0]
        out.append(spec_trigger("C2", k.victim_side, k.t, {"group": _victim_group(v, k), "victim": k.victim,
                                                           "killer": k.killer},
                                side=k.killer_side or ("CT" if k.victim_side == "T" else "T")))
    out += _untraded(v, kills) + _site_fights(v, kills) + _flash_kills(v, kills)
    for k in kills:
        if k.killer_side == "CT" and k.victim_side == "T" and k.weapon == AWP:
            out.append(spec_trigger("C6", "", k.t, {"group": _victim_group(v, k), "victim": k.victim}))
        if k.victim_side == "T" and _had_awp(v, k):
            out.append(spec_trigger("M2", "", k.t, {"group": _victim_group(v, k), "victim": k.victim}))
    return out


def _untraded(v: RoundView, kills: list[Kill]) -> list[Trigger]:
    """C3: a T killed by a CT whose killer is not killed within TACTICS_TRADE_SEC; t = the death + the window."""
    win = config.TACTICS_TRADE_SEC
    out = []
    for n, k in enumerate(kills):
        if k.victim_side != "T" or k.killer_side != "CT" or k.t + win > v.end:
            continue
        if not any(x.victim == k.killer and k.t < x.t <= k.t + win for x in kills):
            out.append(spec_trigger("C3", "", k.t + win, {"death_t": round(k.t, 3), "victim": k.victim,
                                                           "group": _victim_group(v, k),
                                                           "nth_t_death": sum(1 for x in kills[:n + 1] if x.victim_side == "T")}))
    return out


def _site_fights(v: RoundView, kills: list[Kill]) -> list[Trigger]:
    """C4: TRIGGER_FIGHT_MIN_DEATHS deaths (either side) in one group within TRIGGER_FIGHT_SEC; t = the last."""
    by_group: dict[str, list[tuple[float, str]]] = {}
    for k in kills:
        g = _victim_group(v, k)
        if g is not None:
            by_group.setdefault(g, []).append((k.t, k.victim))
    return [spec_trigger("C4", g, t, {"deaths": len(m)}) for g, ev in by_group.items()
            for t, m in windows(ev, config.TRIGGER_FIGHT_MIN_DEATHS, config.TRIGGER_FIGHT_SEC)]


def _flash_kills(v: RoundView, kills: list[Kill]) -> list[Trigger]:
    """C5: a T kills a CT within TRIGGER_FLASH_KILL_SEC of a T flash blinding him (TRIGGER_BLIND_MIN_SEC or more)."""
    blinds = [b for b in v.r.blinds if b.dur >= config.TRIGGER_BLIND_MIN_SEC]
    out = []
    for k in kills:
        if k.killer_side != "T" or k.victim_side != "CT":
            continue
        b = next((b for b in blinds if b.victim == k.victim and 0 <= k.t - b.t <= config.TRIGGER_FLASH_KILL_SEC), None)
        if b is not None:
            out.append(spec_trigger("C5", "", k.t, {"group": _victim_group(v, k), "victim": k.victim,
                                                    "flash_t": b.t, "thrower": b.thrower}))
    return out


def _had_awp(v: RoundView, k: Kill) -> bool:
    lane = v.x.awp.get(k.victim)
    return lane is not None and bool(lane[v.r.sample(k.t - 1.0 / config.SAMPLE_HZ)])


def men_triggers(v: RoundView) -> list[Trigger]:
    """M1: the Ts' man difference (alive Ts - alive CTs, from the killfeed) first reaching +TRIGGER_MEN_DIFF ("up")
    or -TRIGGER_MEN_DIFF ("down")."""
    t_alive, ct_alive = len(v.r.players), len(v.ct.players)
    out, done = [], set()
    for k in sorted(v.x.kills, key=lambda k: k.t):
        if k.victim_side == "T":
            t_alive -= 1
        else:
            ct_alive -= 1
        diff = t_alive - ct_alive
        for name, hit in (("up", diff >= config.TRIGGER_MEN_DIFF), ("down", diff <= -config.TRIGGER_MEN_DIFF)):
            if hit and name not in done:
                done.add(name)
                out.append(spec_trigger("M1", name, k.t, {"t_alive": t_alive, "ct_alive": ct_alive}))
    return out


def contact_triggers(v: RoundView) -> list[Trigger]:
    return first_duel_triggers(v) + kill_triggers(v) + men_triggers(v)
