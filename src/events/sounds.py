"""Sounds players made (player_sound): footsteps and gear noises, with where they were made and how far they carry.

CS2 GOTV demos record every sound a player makes as a player_sound event: `step` marks a footstep, `radius` is
how far the game lets it be heard (1100 units for a footstep), `duration` how long it plays. Walking and crouching
make no footsteps (on 10 FUT Ancient demos, 0.1 % of steps came from a walking player), so the fog no longer has
to guess footsteps from speed. Non-step sounds carry their own radius (reloads about 1070, scoping 597, a grenade
pulled 800, landing from a jump 1400).
"""
from __future__ import annotations

import pandas as pd

from src.events._common import slot_lookup, tick_to_round_sec

SOUND_EVENT = "player_sound"
SOUND_PLAYER_PROPS = ["X", "Y", "Z"]


def process_sounds(df: pd.DataFrame, meta: pd.DataFrame, mv: pd.DataFrame) -> list[dict]:
    """One record per sound inside a round: {round, t, slot, step, radius, world}; `world` is [x, y, z] in game units."""
    need = {"tick", "user_steamid", "radius", "step", "user_X", "user_Y", "user_Z"}
    if df is None or df.empty or not need <= set(df.columns):
        return []
    when = tick_to_round_sec(meta)
    slot_of = slot_lookup(mv)
    out: list[dict] = []
    cols = zip(df["tick"], df["user_steamid"], df["step"], df["radius"], df["user_X"], df["user_Y"], df["user_Z"])
    for tick, sid, step, radius, x, y, z in cols:
        rs = when(int(tick))
        if rs is None or pd.isna(x) or pd.isna(y) or pd.isna(z):
            continue
        rnd, sec = rs
        slot = slot_of(rnd, sid)
        if slot is None:
            continue
        out.append({"round": rnd, "t": round(float(sec), 3), "slot": slot, "step": bool(step),
                    "radius": float(radius), "world": [round(float(x), 1), round(float(y), 1), round(float(z), 1)]})
    return out
