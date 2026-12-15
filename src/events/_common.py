"""Lookups shared by the event processors (so each one does not re-implement them)."""
from __future__ import annotations

from typing import Callable

import numpy as np
import pandas as pd

from src import config


def tick_to_round_sec(meta: pd.DataFrame) -> Callable[[int], tuple[int, float] | None]:
    """Return f(tick) -> (round, seconds since that round's start), or None outside every round."""
    meta_sorted = meta.sort_values("start_tick")
    start_arr = meta_sorted["start_tick"].values.astype(np.int64)
    end_arr = meta_sorted["end_tick"].values.astype(np.int64)
    round_arr = meta_sorted["round"].values.astype(np.int32)
    valid_rounds = set(meta["round"].tolist())

    def lookup(tick: int) -> tuple[int, float] | None:
        pos = int(np.searchsorted(start_arr, tick, side="right")) - 1
        if pos < 0 or pos >= len(start_arr) or tick > end_arr[pos]:
            return None
        rnd = int(round_arr[pos])
        if rnd not in valid_rounds:
            return None
        return rnd, (tick - start_arr[pos]) / config.TICKS_PER_SEC

    return lookup


def steamid_to_slot(mv: pd.DataFrame) -> dict[tuple[int, str], str]:
    """(round, steamid as str) -> slot such as "T_3", from the movement table."""
    first = mv.drop_duplicates(["round", "steamid"])
    return {(int(r), str(s)): str(sl) for r, s, sl in first[["round", "steamid", "slot"]].itertuples(index=False)}


def as_float(value: object) -> float | None:
    """A demo prop as float; None when it is missing (a NaN would also turn into invalid JSON)."""
    return None if value is None or pd.isna(value) else float(value)


def as_int(value: object) -> int | None:
    """A demo prop as int; None when it is missing (int(nan) raises)."""
    return None if value is None or pd.isna(value) else int(value)


def as_bool(value: object) -> bool | None:
    """A demo prop as bool; None when it is missing (bool(nan) is True)."""
    return None if value is None or pd.isna(value) else bool(value)


def finite_xyz(values: object) -> list[float] | None:
    """[x, y, z] as floats, or None when any coordinate is missing or not finite."""
    xyz = [as_float(v) for v in values]
    return xyz if all(v is not None and np.isfinite(v) for v in xyz) else None


_NO_PLAYER = {"", "None", "none", "nan", "0"}


def valid_steamid(value: object) -> str | None:
    """The steamid as a string, or None when the demo could not resolve the player."""
    sid = str(value)
    return None if sid in _NO_PLAYER else sid


def steamid_canon(mv: pd.DataFrame) -> Callable[[object], str | None]:
    """f(raw steamid) -> the movement table's steamid string, None for no player. A steamid column with a
    missing value comes back as float64, which cannot hold 17 digits (76561199100725838 -> 7.656119910072584e16),
    and its str() is that float's text, so floats (and float text) are matched as floats: the movement
    table's steamid converted to float rounds the same way."""
    known = {str(s) for s in mv["steamid"].unique()}
    by_float = {float(s): s for s in known if s.isdigit()}

    def canon(value) -> str | None:
        if isinstance(value, float):
            return None if pd.isna(value) else by_float.get(value)
        sid = valid_steamid(value)
        if sid is None or sid.isdigit():
            return sid
        try:
            return by_float.get(float(sid))
        except ValueError:
            return sid

    return canon


def slot_lookup(mv: pd.DataFrame) -> Callable[[int, object], str | None]:
    """f(round, raw steamid in any form steamid_canon accepts) -> slot, None when unknown."""
    slots = steamid_to_slot(mv)
    canon = steamid_canon(mv)

    def lookup(rnd: int, value) -> str | None:
        sid = canon(value)
        return None if sid is None else slots.get((rnd, sid))

    return lookup


def player_rows(mv: pd.DataFrame) -> dict[tuple[int, str], pd.DataFrame]:
    """(round, steamid as str) -> that player's movement rows for the round."""
    return {key: grp for key, grp in mv.groupby(["round", mv["steamid"].astype(str)], sort=False)}


def pose_lookup(pose: pd.DataFrame | None) -> dict[tuple[int, str], dict]:
    """(tick, steamid as str) -> that player's exact pose row (from extract_pose)."""
    if pose is None or pose.empty:
        return {}
    return {(int(r["tick"]), str(r["steamid"])): r for r in pose.to_dict("records")}


def nearest_row(rows: pd.DataFrame, tick: int) -> pd.Series:
    """The row whose tick is closest to `tick`."""
    return rows.loc[(rows["tick"] - tick).abs().idxmin()]

