"""Who is spotting whom, from the demo's own spotted-by data (m_bSpottedByMask).

Measured on the sample demo (rounds 3 and 7), before relying on it:
  * the spotter list is non-empty exactly when the existing `spotted` flag is true;
  * every spotter is an enemy of the spotted player;
  * the data goes stale in BOTH directions, because dead pawns stop updating:
      - a spotter that died stays in the list (median 16 s, up to 45 s after dying);
      - a spotted player that died stays "spotted" for the rest of the round (about 90% of all
        spotted rows belong to dead players).
So intervals are only built for ticks where the spotted player is ALIVE, and `alive` lists only the
spotters that are alive at that moment. Use `alive`, not `spotters`, for "an enemy can see this
player right now"; a player "sees" an enemy only while both are alive.

CLI:  python -m src.tools.spotted_check data/<demo>.dem --rounds 3,7
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src import config


def process_spotted(raw: pd.DataFrame, mv: pd.DataFrame) -> list[dict]:
    """Merge consecutive samples with the same spotters into intervals.

    Each record: {round, slot (the spotted player), t0, t1, spotters: [slots], alive: [slots]}.
    A new interval starts whenever the set of spotters, or which of them are alive, changes.
    """
    cols = ["tick", "round", "second_in_round", "steamid", "slot", "is_alive"]
    d = mv[cols].copy()
    d["steamid"] = d["steamid"].astype("uint64")
    raw = raw.assign(steamid=raw["steamid"].astype("uint64"))
    d = d.merge(raw, on=["tick", "steamid"], how="left")
    d["spotters"] = d["spotters"].apply(lambda v: [int(x) for x in v] if isinstance(v, (list, tuple, np.ndarray)) else [])

    slot_of = {(int(r), int(s)): str(sl) for r, s, sl in
               d.drop_duplicates(["round", "steamid"])[["round", "steamid", "slot"]].itertuples(index=False)}
    alive_at = {(int(t), int(s)): bool(a) for t, s, a in zip(d["tick"], d["steamid"], d["is_alive"])}

    step = 1.5 / config.SAMPLE_HZ            # samples further apart than this are not contiguous
    out: list[dict] = []
    open_iv: dict[tuple[int, str], dict] = {}

    for row in d.sort_values(["round", "slot", "second_in_round"]).itertuples(index=False):
        key = (int(row.round), str(row.slot))
        raw_spotters = row.spotters if row.is_alive else []     # a dead player's list is never cleared
        spotters = [slot_of.get((int(row.round), s), f"id:{s}") for s in raw_spotters]
        alive = [slot_of.get((int(row.round), s), f"id:{s}") for s in raw_spotters
                 if alive_at.get((int(row.tick), s), False)]
        iv = open_iv.get(key)
        t = float(row.second_in_round)
        if spotters and iv and iv["spotters"] == spotters and iv["alive"] == alive and t - iv["t1"] <= step:
            iv["t1"] = round(t, 3)
            continue
        if iv:
            out.append(open_iv.pop(key))
        if spotters:
            open_iv[key] = {"round": key[0], "slot": key[1], "t0": round(t, 3), "t1": round(t, 3),
                            "spotters": spotters, "alive": alive}
    out.extend(open_iv.values())
    return sorted(out, key=lambda r: (r["round"], r["t0"], r["slot"]))
