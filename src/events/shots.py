"""Weapon fire / shots event extraction."""

from __future__ import annotations

import pandas as pd

from src.events._common import steamid_to_slot, tick_to_round_sec

NON_FIREARM_SUBSTRINGS = (
    "knife", "bayonet", "karambit", "dagger", "grenade", "smoke",
    "flash", "decoy", "molotov", "inc", "c4"
)


def process_shots(raw_events: dict[str, pd.DataFrame],
                  meta: pd.DataFrame,
                  mv: pd.DataFrame) -> list[dict]:
    """Extract firearm shot events with round-relative timing and slot info."""
    shots_df = raw_events.get("weapon_fire", pd.DataFrame())
    if shots_df.empty:
        return []
    when = tick_to_round_sec(meta)
    slots = steamid_to_slot(mv)

    shots: list[dict] = []
    for _, row in shots_df.iterrows():
        wep = str(row.get("weapon", "")).lower()
        if any(nf in wep for nf in NON_FIREARM_SUBSTRINGS):
            continue
        rs = when(int(row.get("tick", 0)))
        if rs is None:
            continue
        rnd, sec = rs
        slot = slots.get((rnd, str(row.get("user_steamid", ""))))
        if not slot:
            continue
        shots.append({
            "round": rnd,
            "t": round(float(sec), 3),
            "slot": slot,
            "weapon": wep.replace("weapon_", ""),
        })
    return shots
