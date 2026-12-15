"""Tactical timeouts, from the game rules' timeout flags.

The demo has no timeout game event, but the game rules carry m_bTerroristTimeOutActive / m_bCTTimeOutActive
(demoparser2: is_terrorist_timeout / is_ct_timeout), set while a team's timeout runs in the freeze time before a
round. They are read every TIMEOUT_STEP_TICKS ticks from each round's restart (or the previous round's end) to its
freeze end. A technical pause is a different flag and is not read.

Record: {round, side ("T" / "CT": the side that called it, as the teams stand in that round), tick (the first tick
the flag was seen set)}.
"""
from __future__ import annotations

import pandas as pd

from src import config

FLAGS = {"T": "is_terrorist_timeout", "CT": "is_ct_timeout"}


def timeout_windows(meta: pd.DataFrame) -> list[tuple[int, int, int]]:
    """(round, first tick, freeze end tick) of each round's freeze time."""
    out, prev_end = [], 0
    for rnd, start, restart, end in zip(meta["round"], meta["start_tick"], meta.get("restart_tick", meta["start_tick"]),
                                        meta["end_tick"]):
        lo = int(restart) if pd.notna(restart) and int(restart) > 0 else prev_end
        out.append((int(rnd), max(lo, prev_end), int(start)))
        prev_end = int(end)
    return out


def timeout_ticks(meta: pd.DataFrame) -> list[int]:
    step = int(config.TIMEOUT_STEP_TICKS)
    return sorted({t for _, lo, hi in timeout_windows(meta) for t in range(lo, hi + 1, step)})


def process_timeouts(raw: pd.DataFrame, meta: pd.DataFrame) -> list[dict]:
    """One record per round and side whose timeout flag was set during that round's freeze time."""
    if raw is None or raw.empty or "tick" not in raw.columns:
        return []
    out = []
    for side, flag in FLAGS.items():
        if flag not in raw.columns:
            continue
        on = sorted({int(t) for t in raw.loc[raw[flag].fillna(False).astype(bool), "tick"]})
        for rnd, lo, hi in timeout_windows(meta):
            ticks = [t for t in on if lo <= t <= hi]
            if ticks:
                out.append({"round": rnd, "side": side, "tick": ticks[0]})
    return sorted(out, key=lambda r: (r["round"], r["side"]))
