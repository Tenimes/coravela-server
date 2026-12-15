"""Processing Layer: Player microstates (frame-by-frame data).

Calculates instantaneous player properties like speed, heading, jumping,
and assigns regional zones based on X/Y coordinates.
"""

from __future__ import annotations

from typing import Protocol

import numpy as np
import pandas as pd
from src import config

T_TEAM = 2
CT_TEAM = 3

def build_player_slots(df: pd.DataFrame) -> dict[int, int]:
    """Map each steamid -> stable player number 1..5 within its first-half team."""
    first_half = df[df["round"] < config.HALFTIME_ROUND]
    if first_half.empty:
        first_half = df
    slots: dict[int, int] = {}
    for team in (T_TEAM, CT_TEAM):
        ids = sorted(
            first_half.loc[first_half["team_num"] == team, "steamid"].unique().tolist()
        )
        for i, sid in enumerate(ids, start=1):
            slots[sid] = i
    extra = config.SPECTATOR_SLOT_MIN
    for sid in df["steamid"].unique():
        if sid not in slots:
            slots[sid] = extra
            extra += 1
    return slots

def inventory_text(items) -> str:
    """A player's items as short names joined by "|", one entry per grenade (two flashes = two). The knife is
    dropped: everyone carries one, and skins give it many names."""
    if items is None or isinstance(items, float):
        return ""
    short = (config.WEAPON_SHORT.get(str(x), str(x)) for x in items)
    return "|".join(s for s in short if s != "Knife")

def is_spectator_slot(slot: str) -> bool:
    """A slot label ("T_6") numbered past the team's players: a spectator or an extra pawn, not one of the ten."""
    return int(str(slot).split("_")[-1]) >= config.SPECTATOR_SLOT_MIN

def slot_label(team_num: int, number: int) -> str:
    side = "CT" if team_num == CT_TEAM else "T"
    return f"{side}_{number}"

def process_raw_ticks(raw: pd.DataFrame, meta: pd.DataFrame) -> pd.DataFrame:
    """Process raw tick data: assign rounds, compute second_in_round, fix dtypes."""
    if raw.empty:
        return raw

    raw["tick"] = raw["tick"].astype(np.int64)

    meta_sorted = meta.sort_values("start_tick")
    start_arr = meta_sorted["start_tick"].values.astype(np.int64)
    round_arr = meta_sorted["round"].values.astype(np.int32)

    end_arr = meta_sorted["end_tick"].values.astype(np.int64)

    pos = np.searchsorted(start_arr, raw["tick"].values, side="right") - 1
    valid = pos >= 0
    # Filter out ticks that occur after the round ends
    valid[valid] = raw["tick"].values[valid] <= end_arr[pos[valid]]
    raw = raw[valid].copy()
    pos = pos[valid]
    
    raw["round"] = round_arr[pos]
    starts = start_arr[pos]
    raw["second_in_round"] = ((raw["tick"].values - starts) / config.TICKS_PER_SEC)

    # dtypes
    for c in ("X", "Y", "Z", "yaw", "pitch"):
        raw[c] = pd.to_numeric(raw[c], errors="coerce").astype(np.float32)
    raw["team_num"] = pd.to_numeric(raw["team_num"], errors="coerce").fillna(0).astype(np.int8)
    if raw["is_alive"].dtype != bool:
        raw["is_alive"] = raw["is_alive"].fillna(False).astype(bool)
    for c in ("is_walking", "ducking", "spotted"):
        if c in raw.columns and raw[c].dtype != bool:
            raw[c] = raw[c].fillna(False).astype(bool)
    return raw

class PlaceNames(Protocol):
    """The game's place name -> region / coarse zone / display name. `data.zones.ZoneMap` is one; it is passed in
    by the pipeline because parsing sits below `data` and must not import it."""

    def region(self, place: str | None) -> str: ...
    def coarse_zone(self, place: str | None) -> str: ...
    def display(self, place: str | None) -> str: ...


def compute_movement(raw: pd.DataFrame, zonemap: PlaceNames) -> pd.DataFrame:
    """Add slot/side/zone/speed/heading/jump columns to the sample table."""
    df = raw.sort_values(["round", "steamid", "tick"]).reset_index(drop=True)

    slots = build_player_slots(df)
    df["pnum"] = df["steamid"].map(slots).fillna(0).astype(np.int16)
    df["side"] = np.where(df["team_num"] == CT_TEAM, "CT", "T")
    df["slot"] = [slot_label(t, n) for t, n in zip(df["team_num"], df["pnum"])]

    # fill unknown/empty last_place_name
    lpn = df["last_place_name"].astype("string")
    lpn = lpn.where(lpn.notna() & (lpn.str.strip() != "")
                    & (lpn.str.lower() != "unknown"))
    df["last_place_name"] = lpn
    df["last_place_name"] = (
        df.groupby(["round", "steamid"], sort=False)["last_place_name"].ffill()
    )
    spawn_default = np.where(df["team_num"] == CT_TEAM, "CTSpawn", "TSpawn")
    df["last_place_name"] = df["last_place_name"].fillna(
        pd.Series(spawn_default, index=df.index)
    )

    # zone resolution
    lpn = df["last_place_name"]
    df["region"] = lpn.map(zonemap.region)
    df["zone"] = lpn.map(zonemap.coarse_zone)
    df["display"] = lpn.map(zonemap.display)

    # speed from XY deltas within (round, steamid)
    grp = df.groupby(["round", "steamid"], sort=False)
    dx = grp["X"].diff()
    dy = grp["Y"].diff()
    dz = grp["Z"].diff()
    dt = grp["tick"].diff() / config.TICKS_PER_SEC
    dist = np.sqrt(dx * dx + dy * dy)
    df["speed"] = (dist / dt).replace([np.inf, -np.inf], np.nan).fillna(0.0).astype(np.float32)
    df["heading"] = np.degrees(np.arctan2(dy.fillna(0.0), dx.fillna(0.0))).astype(np.float32)

    # jump detection from Z delta
    df["is_jumping"] = (dz.fillna(0.0) > config.JUMP_Z_THRESHOLD)

    return df
