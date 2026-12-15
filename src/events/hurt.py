"""Damage events (player_hurt): who hurt whom, with how much health damage and which weapon.

Replaces inferring damage from HP drops between samples, which also counts fall damage and cannot
say who did it. Health damage can exceed the victim's HP (overkill); armor can absorb a hit entirely
(health 0, armor > 0), which is still an enemy hit, so both are kept.
"""
from __future__ import annotations

import pandas as pd

from src.events._common import slot_lookup, tick_to_round_sec


def _side(slot: str | None) -> str | None:
    return slot.split("_")[0] if slot else None


def process_hurt(raw_events: dict[str, pd.DataFrame], meta: pd.DataFrame, mv: pd.DataFrame) -> list[dict]:
    """One record per damage event with round-relative time and slots.

    {round, t, victim, attacker (None for world/fall damage), dmg (health), armor, weapon, hitgroup, enemy}
    `enemy` is true when an attacker on the other side caused it (not self, world or friendly damage).
    """
    df = raw_events.get("player_hurt", pd.DataFrame())
    if df.empty:
        return []
    when = tick_to_round_sec(meta)
    slot_of = slot_lookup(mv)

    out: list[dict] = []
    for tick, victim_id, attacker_id, dmg, armor, weapon, hitgroup in zip(
            df["tick"], df["user_steamid"], df["attacker_steamid"], df["dmg_health"], df["dmg_armor"],
            df["weapon"], df["hitgroup"]):
        rs = when(int(tick))
        if rs is None:
            continue
        rnd, sec = rs
        victim = slot_of(rnd, victim_id)
        if victim is None:
            continue
        attacker = slot_of(rnd, attacker_id)
        out.append({
            "round": rnd, "t": round(float(sec), 3), "victim": victim, "attacker": attacker,
            "dmg": int(dmg), "armor": int(armor), "weapon": str(weapon), "hitgroup": str(hitgroup),
            "enemy": attacker is not None and attacker != victim and _side(attacker) != _side(victim),
        })
    return out
