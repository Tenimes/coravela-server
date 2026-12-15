"""Compact round data for the coach viewer: one round's players as packed typed arrays on a shared time grid, its
events (kills, damage, grenades with their flight, the bomb, shots, blinds), area control and fog runs, and its
reading (layer 2/3: play, round story, roles). A round is a few dozen KB, so a viewer can hold a team's whole map
history and load rounds on demand.

Arrays are base64 little-endian, one value per grid sample per player:
  x, y   int16, radar pixels x POS_SCALE      yaw  uint8, degrees x 256/360      hp  uint8
  wep    uint8, index into the demo's weapon list (0 = none)
  st     uint8, layer-1 macrostate (config.STATE_LIST)     ms  uint8, microstate (config.MICROSTATE_LIST)
  fl     uint8 flags: 1 alive, 2 ducking, 4 walking, 8 seen by a living enemy, 16 has the bomb
Gear (the team lists) as the replay's runs on the same grid: arm, helm, kit, cash, inv (indexes the round's
"loadouts").
On a two-floor map (src/data/floors.py: Nuke, Train) the round says `"floors": 2` and every player carries
  lv     uint8, 0 upper floor, 1 lower floor
and every grenade and bomb record an `lv` of its own (where it went off / lies); other maps' rounds carry none.
"""
from __future__ import annotations

import base64

import numpy as np
import pandas as pd

from src import config
from src.data import floors
from src.replay.builder import equipment_runs

POS_SCALE = 8                      # sub-pixel precision: 1/8 radar pixel
FLAGS = {"alive": 1, "duck": 2, "walk": 4, "seen": 8, "bomb": 16}


def _b64(a: np.ndarray, dtype: str) -> str:
    return base64.b64encode(np.ascontiguousarray(a).astype(dtype).tobytes()).decode("ascii")


def weapons(mv: pd.DataFrame) -> list[str]:
    """The demo's weapon names (index 0 = none), the order every round's `wep` array indexes."""
    return [""] + sorted({str(w) for w in mv["active_weapon_name"].dropna().unique() if str(w)})


def _carrier(c4: list[dict], rnd: int, slot: str, t: np.ndarray) -> np.ndarray:
    """True where this player carries the bomb (the bundle's 'carried' spans)."""
    out = np.zeros(len(t), dtype=bool)
    for c in c4:
        if c.get("round") == rnd and c.get("type") == "carried" and c.get("slot") == slot:
            out |= (t >= c["t0"]) & (t <= c["t1"])
    return out


def _first_int(g: pd.DataFrame, name: str) -> int | None:
    """The column's first known value (a demo can miss it on a round's first ticks), None without one."""
    if name not in g.columns:
        return None
    v = g[name].dropna()
    return int(v.iloc[0]) if len(v) else None


def _player(slot: str, g: pd.DataFrame, grid: np.ndarray, transform: tuple, wep: list[str], c4: list[dict],
            rnd: int, seen: np.ndarray, loadouts: dict[str, int], split: float | None = None) -> dict:
    """One player's arrays on the round grid (a sample missing from his lane: dead, all zeros but his last spot)."""
    g = g.sort_values("second_in_round")
    t = g["second_in_round"].to_numpy(dtype=float)
    idx = np.clip(np.searchsorted(t, grid, side="right") - 1, 0, len(t) - 1)
    have = (grid >= t[0]) & (grid - t[idx] <= 1.0 / config.SAMPLE_HZ + 1e-6)   # no row of his within a sample step: not there
    col = lambda name, default: g[name].to_numpy()[idx] if name in g.columns else np.full(len(grid), default)  # noqa: E731
    (ox, oy), sx, sy = transform
    x, y = ox + g["X"].to_numpy(dtype=float)[idx] * sx, oy + g["Y"].to_numpy(dtype=float)[idx] * sy
    alive = col("is_alive", False).astype(bool) & have
    windex = {w: i for i, w in enumerate(wep)}
    flags = alive * (FLAGS["alive"] + col("ducking", False).astype(bool) * FLAGS["duck"]
                     + col("is_walking", False).astype(bool) * FLAGS["walk"] + seen * FLAGS["seen"]
                     + _carrier(c4, rnd, slot, grid) * FLAGS["bomb"])
    states = {s: i for i, s in enumerate(config.STATE_LIST)}
    micro = {s: i for i, s in enumerate(config.MICROSTATE_LIST)}
    gear = equipment_runs(g.iloc[idx], loadouts) if "inventory" in g.columns else {}
    if split is not None:          # a two-floor map: the floor of every sample (a dead one's: where he fell)
        gear["lv"] = _b64(floors.levels(split, g["Z"].to_numpy(dtype=float)[idx]), "u1")
    return {**gear, "slot": slot, "name": str(g["name"].iloc[0]), "side": str(g["side"].iloc[0]),
            "steamid": str(g["steamid"].iloc[0]),
            "money": _first_int(g, "balance"), "equip": _first_int(g, "current_equip_value"),
            "x": _b64(np.round(x * POS_SCALE), "<i2"), "y": _b64(np.round(y * POS_SCALE), "<i2"),
            "yaw": _b64(np.round((col("yaw", 0.0).astype(float) % 360) * 256 / 360) % 256, "u1"),
            "hp": _b64(np.clip(col("health", 100).astype(float), 0, 100) * alive, "u1"),
            "wep": _b64(np.array([windex.get(str(w), 0) for w in col("active_weapon_name", "")]), "u1"),
            "st": _b64(np.array([states.get(str(s), 0) for s in col("macrostate", "NONE")]), "u1"),
            "ms": _b64(np.array([micro.get(str(s), 0) for s in col("microstate", "NONE")]), "u1"),
            "fl": _b64(flags, "u1")}


def coarse_track(rmv: pd.DataFrame, transform: tuple, end: float, hz: int) -> dict:
    """Every player every 1/hz s: position (radar pixels x POS_SCALE) and alive. The viewer's overlays (all rounds at
    once, config.VIEWER_COARSE_HZ) and play matching's playback (config.BRIEF_TRACK_HZ)."""
    grid = np.arange(0.0, end + 1e-6, 1.0 / hz)
    (ox, oy), sx, sy = transform
    out = []
    for slot, g in rmv.groupby("slot", sort=True):
        g = g.sort_values("second_in_round")
        t = g["second_in_round"].to_numpy(dtype=float)
        idx = np.clip(np.searchsorted(t, grid, side="right") - 1, 0, len(t) - 1)
        alive = g["is_alive"].to_numpy()[idx].astype(bool) & (grid >= t[0]) & (grid <= t[-1] + 0.5)
        x = ox + g["X"].to_numpy(dtype=float)[idx] * sx
        y = oy + g["Y"].to_numpy(dtype=float)[idx] * sy
        out.append({"slot": str(slot), "steamid": str(g["steamid"].iloc[0]), "name": str(g["name"].iloc[0]),
                    "side": str(g["side"].iloc[0]), "x": _b64(np.round(x * POS_SCALE), "<i2"),
                    "y": _b64(np.round(y * POS_SCALE), "<i2"), "a": _b64(alive, "u1")})
    return {"hz": hz, "n": len(grid), "players": out}


def _seen(spotted: list[dict], rnd: int, slot: str, grid: np.ndarray) -> np.ndarray:
    """Seen by a living enemy (the spotted spans with a living spotter: AGENTS invariant 9)."""
    out = np.zeros(len(grid), dtype=bool)
    for s in spotted:
        if s.get("round") == rnd and s.get("slot") == slot and s.get("alive"):
            out |= (grid >= s["t0"]) & (grid <= s["t1"])
    return out


def _z(world) -> float | None:
    """The height of an event's game position [x, y, z] (None without one)."""
    return float(world[2]) if isinstance(world, (list, tuple)) and len(world) >= 3 and world[2] is not None else None


def _level_near(rmv: pd.DataFrame, transform: tuple, split: float, at: list, t: float) -> int:
    """The floor of a spot known only in radar pixels (a dropped bomb): the floor of the player sample nearest to it
    within a second before `t` (the one who dropped it was there); the upper floor without one."""
    near = rmv[(rmv["second_in_round"] >= t - 1.0) & (rmv["second_in_round"] <= t + 1e-6)]
    if near.empty or at[0] is None:
        return 0
    (ox, oy), sx, sy = transform
    d = np.hypot(ox + near["X"].to_numpy(dtype=float) * sx - at[0], oy + near["Y"].to_numpy(dtype=float) * sy - at[1])
    return int(floors.levels(split, [near["Z"].to_numpy(dtype=float)[int(np.argmin(d))]])[0])


def _grenade(u: dict) -> dict:
    """A grenade: who, kind, thrown / landed / gone, where from and to (radar pixels), its flight as [x, y, t]
    points (every point with its time: the viewer moves the grenade along them at its real pace, as the replay)."""
    path = u.get("bounces") or []
    return {"kind": u["type"], "slot": u.get("slot"), "side": u.get("side"),
            "t0": u.get("t0"), "t": u.get("t"), "t1": u.get("t_end"),
            "from": [u.get("x0"), u.get("y0")], "to": [u.get("x"), u.get("y")],
            "path": [[round(p["x"], 1), round(p["y"], 1), round(p["t"], 3)] for p in path if p.get("t") is not None]}


def _floor_levels(rmv: pd.DataFrame, transform: tuple, split: float, grenades: list[dict], c4: list[dict],
                  utils: list[dict], records: list[dict]) -> None:
    """A two-floor map: each grenade's floor where it went off (its game height; the upper floor without one) and
    each bomb record's where it lies (planted: its game height; dropped: the nearest player's)."""
    for g, u in zip(grenades, utils):
        z = _z(u.get("world"))
        g["lv"] = 0 if z is None else int(floors.levels(split, [z])[0])
    for c, rec in zip(c4, records):
        z = _z(rec.get("world"))
        c["lv"] = (int(floors.levels(split, [z])[0]) if z is not None
                   else _level_near(rmv, transform, split, c["at"], c["t0"]) if c["at"] and c["t0"] is not None else 0)


def round_events(bundle, rnd: int, floor: tuple | None = None) -> dict:
    """The round's events; positions are the bundle's radar pixels (grenades, bomb). A kill carries its assister's
    slot (None without one). `floor` (a two-floor map: the round's rows, the transform and the floors' split height):
    grenades and bomb records carry their floor (`lv`)."""
    ev = bundle.events
    pick = lambda xs: [x for x in xs if x.get("round") == rnd]      # noqa: E731
    records = [c for c in pick(bundle.c4) if c["type"] != "carried"]
    c4 = [{"type": c["type"], "t0": c.get("t0"), "t1": c.get("t1"), "slot": c.get("slot"),
           "at": [c["x"], c["y"]] if "x" in c else None} for c in records]
    utils = pick(bundle.utils)
    grenades = [_grenade(u) for u in utils]
    if floor is not None:
        _floor_levels(*floor, grenades, c4, utils, records)
    assisted = {(a["t"], a["victim"]): a["assister"] for a in pick(ev.get("assists", []))}
    return {"kills": [{**{k2: k.get(k2) for k2 in ("t", "attacker", "victim", "weapon", "headshot", "thrusmoke",
                                                    "penetrated", "attackerblind", "noscope")},
                       "assister": assisted.get((k.get("t"), k.get("victim")))} for k in pick(bundle.kills)],
            # enemy damage only: a team-mate's or his own damage gives nobody away (the fog reads this)
            "hurt": [[h["t"], h["victim"], h.get("attacker"), h["dmg"]] for h in pick(ev.get("hurt", [])) if h.get("enemy")],
            "shots": [[s["t"], s["slot"]] for s in pick(ev.get("shots", []))],
            "blind": [[b["t"], b["victim"], b.get("attacker"), b["dur"]] for b in pick(ev.get("blind", []))],
            "grenades": grenades,
            "bomb": c4}


def pack_round(bundle, mv: pd.DataFrame, rnd: int, transform: tuple, wep: list[str]) -> dict:
    """One round for the viewer: the grid, every player's arrays, the events."""
    rmv = mv[mv["round"] == rnd]
    grid = np.unique(rmv["second_in_round"].to_numpy(dtype=float))     # exact: rounding would miss the kill ticks' rows
    spotted = bundle.events.get("spotted", [])
    loadouts: dict[str, int] = {}
    split = floors.floor_split(getattr(bundle, "map_name", "")) if "Z" in rmv.columns else None
    players = [_player(str(slot), g, grid, transform, wep, bundle.c4, rnd, _seen(spotted, rnd, str(slot), grid),
                       loadouts, split)
               for slot, g in rmv.groupby("slot", sort=True)]
    meta = bundle.meta.set_index("round").loc[rnd]
    return {"round": rnd, "n": len(grid), "t": _b64(np.round(grid * 1000), "<i4"), "players": players,
            "loadouts": [k.split("|") if k else [] for k in loadouts],
            "teams": {s: str(meta.get(f"team_{s}", "") or "") for s in ("T", "CT")},
            "score": {s: int(meta.get(f"score_{s}", 0) or 0) for s in ("T", "CT")},   # before the round
            "winner": str(meta.get("winner_side", "") or ""),
            **({"floors": 2} if split is not None else {}),
            **round_events(bundle, rnd, (rmv, transform, split) if split is not None else None)}
