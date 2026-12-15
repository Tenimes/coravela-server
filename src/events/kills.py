"""Kill feed processors."""

from __future__ import annotations

from typing import Callable

import pandas as pd

from src import config
from src.events._common import as_bool, as_int, steamid_canon, tick_to_round_sec

_UNKNOWN = ("?", "?", "?")


def _player_lookup(mv: pd.DataFrame) -> dict[tuple, tuple[str, str, str]]:
    """(round, steamid as str) -> (slot, name, side), from each player's first row that round."""
    lookup: dict[tuple, tuple[str, str, str]] = {}
    for (rnd, sid), grp in mv.groupby(["round", mv["steamid"].astype(str)], sort=False):
        row0 = grp.iloc[0]
        slot = str(row0["slot"])
        lookup[(rnd, str(sid))] = (slot, str(row0.get("name", slot)), str(row0.get("side", "")))
    return lookup


def _kill_record(row: pd.Series, rnd: int, sec: float, players: dict,
                 canon: Callable[[object], str | None]) -> dict:
    a_slot, a_name, a_side = players.get((rnd, canon(row.get("attacker_steamid"))), _UNKNOWN)
    v_slot, v_name, v_side = players.get((rnd, canon(row.get("user_steamid"))), _UNKNOWN)
    weapon = str(row.get("weapon", row.get("active_weapon_name", "?")))
    return {
        "round": rnd,
        "t": round(float(sec), 3),
        "attacker": a_slot,
        "attacker_name": a_name,
        "attacker_side": a_side,
        "victim": v_slot,
        "victim_name": v_name,
        "victim_side": v_side,
        "weapon": config.WEAPON_SHORT.get(weapon, weapon),
        # a flag the demo did not decode reads False (bool(nan) would read True)
        "headshot": as_bool(row.get("headshot")) is True,
        "noscope": as_bool(row.get("noscope")) is True,
        "thrusmoke": as_bool(row.get("thrusmoke")) is True,
        "penetrated": (as_int(row.get("penetrated")) or 0) > 0,
        "attackerblind": as_bool(row.get("attackerblind")) is True,
    }


def process_kill_feed(raw_events: dict[str, pd.DataFrame],
                      meta: pd.DataFrame,
                      mv: pd.DataFrame) -> list[dict]:
    """Extract kill feed entries with attacker/victim names, weapon, headshot, sides.

    Returns a list of dicts, one per kill, with round-relative timing and
    slot/name info suitable for a CS2-style kill feed overlay.
    """
    kills_df = raw_events.get("player_death", pd.DataFrame())
    if kills_df.empty:
        return []
    when = tick_to_round_sec(meta)
    players = _player_lookup(mv)
    canon = steamid_canon(mv)

    feed: list[dict] = []
    for _, row in kills_df.iterrows():
        rs = when(int(row.get("tick", 0)))
        if rs is not None:
            feed.append(_kill_record(row, rs[0], rs[1], players, canon))
    return feed


def process_assists(raw_events: dict[str, pd.DataFrame], meta: pd.DataFrame, mv: pd.DataFrame) -> list[dict]:
    """Each kill's assist, as the kill feed credits it: round, t (the kill's, as in process_kill_feed), the victim's
    and the assister's slots, and whether it was a flash assist. A kill without an assister has no entry."""
    kills_df = raw_events.get("player_death", pd.DataFrame())
    if kills_df.empty or "assister_steamid" not in kills_df.columns:
        return []
    when = tick_to_round_sec(meta)
    players = _player_lookup(mv)
    canon = steamid_canon(mv)
    out: list[dict] = []
    for _, row in kills_df.iterrows():
        rs, sid = when(int(row.get("tick", 0))), canon(row.get("assister_steamid"))
        if rs is None or sid is None or (rs[0], sid) not in players:
            continue
        out.append({"round": rs[0], "t": round(float(rs[1]), 3), "assister": players[(rs[0], sid)][0],
                    "victim": players.get((rs[0], canon(row.get("user_steamid"))), _UNKNOWN)[0],
                    "flash": as_bool(row.get("assistedflash")) is True})
    return out
