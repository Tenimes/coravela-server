"""Extraction Layer: Raw data access via demoparser2.

This module is the ONLY place that interacts directly with the demo file.
It returns raw Pandas DataFrames and dictionaries without performing any
game-state logic, math, or tactical inference.
"""

from __future__ import annotations

import pandas as pd
from demoparser2 import DemoParser

from src import config

class DemoReadForbidden(RuntimeError):
    """A demo was about to be read in a process that must never read one (the app's serve mode)."""


_FORBIDDEN = ""     # why this process may read no demo (src/app/server.py --serve); empty: it may


def forbid_demo_reads(reason: str) -> None:
    """From now on every demo read in this process raises DemoReadForbidden(reason); "" lifts it (tests)."""
    global _FORBIDDEN
    _FORBIDDEN = reason


def check_demo_read(demo_path) -> None:
    """Raise DemoReadForbidden when this process may read no demo (forbid_demo_reads)."""
    if _FORBIDDEN:
        raise DemoReadForbidden(f"{_FORBIDDEN}: refused to read {demo_path}")


def get_parser(demo_path: str) -> DemoParser:
    """Initialize and return a DemoParser instance."""
    check_demo_read(demo_path)
    return DemoParser(demo_path)

def extract_header(parser: DemoParser) -> dict:
    """Extract demo header (map name, tickrate, etc)."""
    return parser.parse_header()

def extract_events(parser: DemoParser, event_names: list[str]) -> dict[str, pd.DataFrame]:
    """Extract raw events by name."""
    return dict(parser.parse_events(event_names))

def extract_grenades(parser: DemoParser) -> pd.DataFrame:
    """Flight tracks of thrown grenades: one row per projectile per tick.

    Columns (demoparser2's real lowercase names): tick, x, y, z, steamid, name, grenade_type,
    grenade_entity_id. The raw frame also holds grenades still in players' hands (class names without
    "Projectile"); those are removed. `steamid` is the string "nan" when the thrower is unresolved."""
    try:
        df = parser.parse_grenades()
    except Exception as e:
        print(f"[grenades] Warning: parse_grenades failed ({e}); grenades will have no flight tracks")
        return pd.DataFrame()
    if df.empty:
        return df
    df = df[df["grenade_type"].astype(str).str.contains("Projectile")].dropna(subset=["x", "y"]).copy()
    df["tick"] = pd.to_numeric(df["tick"], errors="coerce")
    df["steamid"] = df["steamid"].astype(str)
    return df


FREEZE_EQUIP_FIELD = "CCSPlayerPawn.m_unFreezetimeEndEquipmentValue"   # only decoded under its full path
RULES_FIELDS = {"is_warmup_period": "warmup", "is_match_started": "match_started",
                "total_rounds_played": "rounds_played",
                "t_losing_streak": "loss_streak_T", "ct_losing_streak": "loss_streak_CT"}


POSE_FIELDS = ["X", "Y", "Z", "yaw", "pitch", "is_walking", "ducking", "is_airborne", "which_bomb_zone"]


def extract_pose(parser: DemoParser, ticks: list[int]) -> pd.DataFrame:
    """Exact player pose at a few ticks (grenade releases, plants): one decode for all of them.
    Columns tick, steamid (str) and POSE_FIELDS."""
    if not ticks:
        return pd.DataFrame(columns=["tick", "steamid", *POSE_FIELDS])
    raw = parser.parse_ticks(POSE_FIELDS, ticks=sorted(set(ticks)))
    raw["steamid"] = raw["steamid"].astype(str)
    return raw[["tick", "steamid", *POSE_FIELDS]]


def extract_round_rules(parser: DemoParser, ticks: list[int]) -> pd.DataFrame:
    """Game-rules props at the given ticks: columns tick, warmup, match_started, rounds_played, loss_streak_T/CT (the
    game's own loss-bonus counter per side)."""
    if not ticks:
        return pd.DataFrame(columns=["tick", *RULES_FIELDS.values()])
    raw = parser.parse_ticks(list(RULES_FIELDS), ticks=ticks)
    return raw.rename(columns=RULES_FIELDS)[["tick", *RULES_FIELDS.values()]]

def extract_ticks(parser: DemoParser, wanted_fields: list[str], wanted_ticks: list[int] | None = None) -> pd.DataFrame:
    """Extract raw tick data for players."""
    if wanted_ticks is not None:
        return parser.parse_ticks(wanted_fields, ticks=wanted_ticks)
    return parser.parse_ticks(wanted_fields)

def extract_flash_state(parser: DemoParser, ticks: list[int]) -> pd.DataFrame:
    """Each player's flash state at the given ticks: columns tick, steamid (str), flash_duration, is_alive, X, Y, Z.
    `flash_duration` is the length of the player's latest blind; it holds that value for a while afterwards.
    The position decides which of two flashes popping together blinded him."""
    cols = ["tick", "steamid", "flash_duration", "is_alive", "X", "Y", "Z"]
    if not ticks:
        return pd.DataFrame(columns=cols)
    raw = parser.parse_ticks(["flash_duration", "is_alive", "X", "Y", "Z"], ticks=sorted(set(ticks)))
    raw["steamid"] = raw["steamid"].astype(str)
    return raw[cols]

def extract_sounds(parser: DemoParser) -> pd.DataFrame:
    """Raw player_sound events with the player's position at that tick (user_X, user_Y, user_Z)."""
    try:
        df = parser.parse_event("player_sound", player=["X", "Y", "Z"])
    except Exception:            # an older demo without the event
        return pd.DataFrame()
    # demoparser2 gives an empty list, not a table, for a demo that recorded no player_sound
    if isinstance(df, pd.DataFrame) and not df.empty:
        return df
    return _footsteps(parser)


def _footsteps(parser: DemoParser) -> pd.DataFrame:
    """A demo without player_sound (some tournaments' GOTV) still records player_footstep: each one a step heard
    as far as a player_sound footstep carries; its other sounds (reloads, scoping) are lost."""
    try:
        df = parser.parse_event("player_footstep", player=["X", "Y", "Z"])
    except Exception:
        return pd.DataFrame()
    if not isinstance(df, pd.DataFrame) or df.empty:
        return pd.DataFrame()
    return df.assign(step=True, radius=config.FOG_SOUND_RANGE_U["step"])


def extract_inventory_state(parser: DemoParser, ticks: list[int]) -> pd.DataFrame:
    """Each player's inventory (list of item names), alive flag and position at the given ticks."""
    cols = ["tick", "steamid", "inventory", "is_alive", "X", "Y"]
    if not ticks:
        return pd.DataFrame(columns=cols)
    raw = parser.parse_ticks(["inventory", "is_alive", "X", "Y"], ticks=sorted(set(ticks)))
    raw["steamid"] = raw["steamid"].astype(str)
    return raw[cols]


def extract_spotted_by(parser: DemoParser, wanted_ticks: list[int]) -> pd.DataFrame:
    """Raw per-player "who is spotting me" at the given ticks.

    Returns columns [tick, steamid, spotters]; `spotters` is a list of the steamids of the players
    that currently see this player (empty when nobody does). demoparser2 only decodes the field
    under its full property path; the short name `m_bSpottedByMask` returns zeros.
    """
    field = "CCSPlayerPawn.m_bSpottedByMask"
    raw = parser.parse_ticks([field], ticks=wanted_ticks)
    return raw.rename(columns={field: "spotters"})[["tick", "steamid", "spotters"]]



def extract_loadout(parser: DemoParser, ticks: list[int]) -> pd.DataFrame:
    """Each player's kit at the given ticks: columns tick, steamid (str), inventory (item names), armor_value,
    has_helmet, has_defuser, balance."""
    cols = ["tick", "steamid", "inventory", "armor_value", "has_helmet", "has_defuser", "balance"]
    if not ticks:
        return pd.DataFrame(columns=cols)
    raw = parser.parse_ticks(cols[2:], ticks=sorted(set(ticks)))
    raw["steamid"] = raw["steamid"].astype(str)
    return raw[cols]
