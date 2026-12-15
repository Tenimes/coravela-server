"""The JSON the replay page receives after a recompute: per-round state arrays plus logs."""
from __future__ import annotations

import pandas as pd

from src import config


def tracks_by_round(mv: pd.DataFrame) -> dict[int, list[dict]]:
    """round -> [{"slot", "st": [macrostate index per sample], "ms": [microstate index per sample]}], in time order.

    "ms" indexes config.MICROSTATE_LIST (its own space, 0 = NONE) and is sent only when the table has the column.
    """
    index = {name: i for i, name in enumerate(config.STATE_LIST)}
    micro_index = {name: i for i, name in enumerate(config.MICROSTATE_LIST)}
    out: dict[int, list[dict]] = {}
    for (rnd, slot), pmv in mv.groupby(["round", "slot"], sort=False):
        ordered = pmv.sort_values("second_in_round")
        track = {"slot": str(slot), "st": [index.get(s, 0) for s in ordered["macrostate"]]}
        if "microstate" in ordered.columns:
            track["ms"] = [micro_index.get(s, 0) for s in ordered["microstate"]]
        out.setdefault(int(rnd), []).append(track)
    return out


def recompute_payload(mv: pd.DataFrame, logs: list[dict], elapsed: float, cache: dict) -> dict:
    """Everything the page needs to redraw after a recompute (logs are sent without their round key)."""
    logs_by_round: dict[int, list[dict]] = {}
    for log in logs:
        logs_by_round.setdefault(int(log["round"]), []).append({k: v for k, v in log.items() if k != "round"})
    tracks = tracks_by_round(mv)
    return {
        "rounds": [{"round": rnd, "tracks": tracks[rnd], "logs": logs_by_round.get(rnd, [])} for rnd in sorted(tracks)],
        "elapsed": round(elapsed, 2),
        "cache": cache,
    }
