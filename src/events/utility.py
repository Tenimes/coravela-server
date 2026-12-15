"""Utility tracking: one record per grenade detonation, plus the grenades that never went off.

Record fields for drawing (radar pixels): x, y, x0, y0, t0, bounces, side, phase.
Record fields for algorithms (game units, AGENTS 1.11):
    thrower, slot      who threw it (steamid str / slot), None when unknown
    rung               which rung of the ladder named the thrower (1 event, 2 flight track, 3 ledger)
    track_matched      the flight track was found (gives the exact throw tick and direction)
    entity_id, world   the detonating entity and where it went off [x, y, z]
    round_phase        "pre" / "post" (the plant) / "after_end" (after the round was decided)
    t_end              when the smoke or fire ended (expiry event), None if the demo has none
    throw              None, or {t, world, yaw, pitch, heading, airborne, ducking, walking} at the release
"""

from __future__ import annotations

from typing import Callable

import numpy as np
import pandas as pd

from src import config
from src.events._common import (as_bool, as_float, finite_xyz, nearest_row, player_rows, pose_lookup,
                                steamid_canon, steamid_to_slot, tick_to_round_sec)
from src.events.grenade_tracks import MAX_THROW_TICKS, THROWN_AS, ThrowLedger, Track, TrackIndex, build_tracks
from src.parsing.tick_processor import CT_TEAM, T_TEAM

_DETONATIONS = {
    "smokegrenade_detonate": "smoke",
    "hegrenade_detonate": "he",
    "flashbang_detonate": "flash",
    "inferno_startburn": "molotov",
    "decoy_started": "decoy",
}
_EXPIRY_EVENTS = {"smoke": ("smokegrenade_expired",), "molotov": ("inferno_expire", "inferno_extinguish")}
UTILITY_EVENT_NAMES = [*_DETONATIONS, *(n for names in _EXPIRY_EVENTS.values() for n in names),
                       "grenade_thrown", "grenade_bounce", "bomb_planted"]


def _prepare_throws(raw_events: dict[str, pd.DataFrame], canon: Callable[[object], str | None]) -> pd.DataFrame:
    throws = raw_events.get("grenade_thrown", pd.DataFrame())
    if not throws.empty:
        throws["tick"] = pd.to_numeric(throws["tick"], errors="coerce")
        throws = throws.sort_values("tick")
        throws["user_steamid"] = throws["user_steamid"].map(lambda v: canon(v) or "")
    return throws


class _UtilityBuilder:
    """Builds one detonation record: where/when it was thrown, its flight path, who threw it."""

    def __init__(self, raw_events, raw_grenades, meta, origin, sx, sy, mv, pose):
        self.when = tick_to_round_sec(meta)
        self.clock = _extended_clock(meta)
        self.round_start = {int(r): int(s) for r, s in zip(meta["round"], meta["start_tick"])}
        self.canon = steamid_canon(mv)
        self.throws = _prepare_throws(raw_events, self.canon)
        self.players = player_rows(mv)
        self.slots = steamid_to_slot(mv)
        self.origin, self.sx, self.sy = origin, sx, sy
        if not raw_grenades.empty:
            raw_grenades = raw_grenades.assign(steamid=raw_grenades["steamid"].map(self.canon))
        self.grenades_by_sid: dict[str, pd.DataFrame] = {}
        self.grenades_by_entity: dict[int, pd.DataFrame] = {}
        if not raw_grenades.empty:
            self.grenades_by_sid = {str(sid): grp for sid, grp in raw_grenades.groupby("steamid", sort=False)}
            self.grenades_by_entity = {int(e): grp for e, grp in raw_grenades.groupby("grenade_entity_id", sort=False)}
        self.tracks = TrackIndex(build_tracks(raw_grenades))
        self.ledger = ThrowLedger(self.throws)
        self.expiry = _expiry_ticks(raw_events)
        self.plants = _plant_ticks(raw_events, self.clock)
        self.pose = pose_lookup(pose)
        self._unknown: list[tuple[dict, tuple]] = []    # (record, _place arguments) still without a thrower

    def _pixel(self, x: float, y: float) -> tuple[float, float]:
        return self.origin[0] + x * self.sx, self.origin[1] + y * self.sy

    def record(self, row: pd.Series, util_type: str) -> dict | None:
        tick = int(row.get("tick", 0))
        rs = self.clock(tick)
        if rs is None or finite_xyz(_world(row)) is None:       # no position: nothing to place or draw
            return None
        rnd, sec, after_end = rs
        px, py = self._pixel(float(row.get("x", row.get("X", 0))), float(row.get("y", row.get("Y", 0))))
        record = {
            "round": rnd,
            "t": round(float(sec), 3),
            "x": round(float(px), 1),
            "y": round(float(py), 1),
            "type": util_type,
            "phase": "det",
        }
        track = self.tracks.for_detonation(int(row.get("entityid", -1)), util_type, tick, _world(row))
        record.update(self._attribution(row, util_type, rnd, tick, after_end, track))
        place = (track, tick, px, py, sec)
        self._place(record, *place)
        if record["thrower"] is None:
            self._unknown.append((record, place))
        return record

    def _place(self, record: dict, track: Track | None, tick: int, px: float, py: float, sec: float) -> None:
        """Side and flight from the thrower. A fire's event names no player, so they must follow the
        thrower the ladder found (rung 2 or 3), not the event's own steamid."""
        steamid = record["thrower"] or ""
        record["side"] = self._side(self.players.get((record["round"], steamid), pd.DataFrame()))
        record.update(self._flight(record, track, steamid, tick, px, py, sec))

    # -- layer-2 fields: thrower ladder, throw pose, lifetime -----------------

    def _attribution(self, row: pd.Series, kind: str, rnd: int, tick: int, after_end: bool,
                     track: Track | None) -> dict:
        world = _world(row)
        entity_id = int(row.get("entityid", -1))
        thrower, rung = self.canon(row.get("user_steamid")), 1
        if thrower is None and track is not None:
            thrower, rung = track.steamid or self.ledger.sole_thrower_near(kind, track.first_tick), 2
        return {
            "thrower": thrower,
            "slot": self.slots.get((rnd, thrower)) if thrower else None,
            "rung": rung if thrower else None,
            "track_matched": track is not None,
            "entity_id": entity_id,
            "world": [round(v, 1) for v in world],
            "round_phase": "after_end" if after_end else self._plant_phase(rnd, tick),
            "t_end": self._t_end(kind, entity_id, rnd, tick),
            "throw": self._throw(rnd, thrower, self._throw_tick(thrower, kind, tick, track), track),
        }

    def _throw_tick(self, thrower: str | None, kind: str, tick: int, track: Track | None) -> int | None:
        """The release tick: the ledger's release next to the flight's first row, else the flight's first row;
        without a flight, the thrower's last release of that kind."""
        if track is not None:
            release = self.ledger.release_near(thrower, kind, track.first_tick)
            return track.first_tick if release is None else release
        return self.ledger.last_before(thrower, kind, tick) if thrower else None

    def _throw(self, rnd: int, thrower: str | None, throw_tick: int | None, track: Track | None) -> dict | None:
        """Where and how the grenade was released. Pose fields are None when the release tick was not
        decoded (the flight was found but no grenade_thrown event matched it)."""
        if throw_tick is None:
            return None
        pose = (self.pose.get((throw_tick, thrower)) if thrower else None) or {}
        world = finite_xyz(pose.get(c) for c in ("X", "Y", "Z"))
        yaw, pitch = as_float(pose.get("yaw")), as_float(pose.get("pitch"))
        return {
            "t": round((throw_tick - self.round_start[rnd]) / config.TICKS_PER_SEC, 3),
            "tick": throw_tick,
            "world": None if world is None else [round(v, 1) for v in world],
            "yaw": None if yaw is None else round(yaw, 2),
            "pitch": None if pitch is None else round(pitch, 2),
            "heading": None if track is None or track.heading is None else round(track.heading, 2),
            "airborne": as_bool(pose.get("is_airborne")),
            "ducking": as_bool(pose.get("ducking")),
            "walking": as_bool(pose.get("is_walking")),
        }

    def _plant_phase(self, rnd: int, tick: int) -> str:
        plant = self.plants.get(rnd)
        return "post" if plant is not None and tick >= plant else "pre"

    def _t_end(self, kind: str, entity_id: int, rnd: int, tick: int) -> float | None:
        """Seconds (round clock) when this smoke or fire ended: the first expiry of the same entity after it
        started, in the same round. Entity ids are reused, so a smoke cut short by the next round (no expiry
        event of its own) must not take a later grenade's expiry."""
        ticks = self.expiry.get(kind, {}).get(entity_id)
        if ticks is None:
            return None
        later = ticks[ticks > tick]
        if not len(later) or (self.clock(int(later[0])) or (None,))[0] != rnd:
            return None
        return round((int(later[0]) - self.round_start[rnd]) / config.TICKS_PER_SEC, 3)

    def resolve_unknown_throwers(self, records: list[dict]) -> None:
        """Rung 3, after every other detonation has claimed its throw: the only unclaimed release of that
        kind before the detonation, by a player who was holding that grenade."""
        claimed = {self._claimed_release(r) for r in records if r["thrower"] and r["throw"]}
        for record, place in self._unknown:
            found = self.ledger.sole_unclaimed(record["type"], place[1], claimed, self._held)
            if found is None:
                continue
            claimed.add(found)
            thrower, throw_tick = found
            record.update(thrower=thrower, rung=3, slot=self.slots.get((record["round"], thrower)),
                          throw=self._throw(record["round"], thrower, throw_tick, None))
            self._place(record, *place)

    def _claimed_release(self, record: dict) -> tuple[str, int]:
        """(thrower, ledger tick) of the release this record used up. When the flight's first row is more than
        UTIL_PROJECTILE_MATCH_TICKS after the release, the throw tick is that first row, not a ledger tick, so
        the release before it is claimed instead: otherwise rung 3 could hand this throw to another detonation."""
        thrower, tick = record["thrower"], record["throw"]["tick"]
        # Only a release just before the flight: further back it is another grenade, which rung 3 may need.
        release = self.ledger.last_before(thrower, record["type"], tick, config.UTIL_RELEASE_CLAIM_TICKS)
        return thrower, tick if release is None else release

    def _held(self, steamid: str, kind: str, tick: int) -> bool:
        rs = self.clock(tick)
        rows = self.players.get((rs[0], steamid), pd.DataFrame()) if rs else pd.DataFrame()
        if rows.empty:
            return False
        lo = tick - config.WEAPON_HELD_LOOKBACK_SEC * config.TICKS_PER_SEC
        names = rows.loc[(rows["tick"] >= lo) & (rows["tick"] <= tick), "active_weapon_name"]
        return any(config.GRENADE_HELD_KIND.get(config.WEAPON_SHORT.get(n)) == kind for n in names)

    def fizzled(self) -> list[dict]:
        """Grenades that flew but never went off inside a round (a molotov put out mid-air, an HE still
        flying at round end). Same thrower and throw fields as a detonation record."""
        out = []
        for track in self.tracks.unused():
            rs = self.clock(track.first_tick)
            if rs is None:
                continue
            rnd = rs[0]
            release = self.ledger.release_near(track.steamid, track.kind, track.first_tick)
            out.append({"round": rnd, "type": track.kind, "thrower": track.steamid,
                        "slot": self.slots.get((rnd, track.steamid)) if track.steamid else None,
                        "throw": self._throw(rnd, track.steamid, track.first_tick if release is None else release, track),
                        "world_last": [round(v, 1) for v in track.end],
                        "t_last": round((track.last_tick - self.round_start[rnd]) / config.TICKS_PER_SEC, 3)})
        return out

    # -- drawing fields (radar pixels) ---------------------------------------

    def _flight(self, record: dict, track: Track | None, steamid: str, tick: int, px: float, py: float,
                sec: float) -> dict:
        """t0, x0, y0, bounces. From the grenade's own tracked flight when there is one: the thrower's last
        release of that kind is wrong when two grenades of a kind are in the air at once (the first one got
        the second throw and a near-zero flight)."""
        throw = record["throw"]
        if track is not None and throw is not None:
            start = throw["world"] or track.start
            x0, y0 = self._pixel(float(start[0]), float(start[1]))
            return {"t0": throw["t"], "x0": round(float(x0), 1), "y0": round(float(y0), 1),
                    "bounces": self._path(track, tick)}
        t_tick, throw_x, throw_y, throw_sec = self._throw_start(record["round"], steamid, record["type"], tick,
                                                                px, py, sec)
        return {"t0": round(float(throw_sec), 3), "x0": round(float(throw_x), 1), "y0": round(float(throw_y), 1),
                "bounces": self._trajectory(steamid, t_tick, tick)}

    def _throw_start(self, rnd: int, steamid: str, util_type: str, tick: int, px: float, py: float, sec: float):
        """(throw tick, x, y, seconds) of the matching throw; a guess just before the detonation if none."""
        t_tick, throw_x, throw_y, throw_sec = tick - 150, px, py, sec - 1.5
        if self.throws.empty:
            return t_tick, throw_x, throw_y, throw_sec
        mask = (self.throws["user_steamid"] == steamid) & (self.throws["tick"] <= tick)
        if util_type in THROWN_AS:
            mask = mask & self.throws["weapon"].isin(THROWN_AS[util_type])
        match = self.throws[mask].tail(1)
        if match.empty or tick - int(match.iloc[0]["tick"]) >= MAX_THROW_TICKS:
            return t_tick, throw_x, throw_y, throw_sec
        t_tick = int(match.iloc[0]["tick"])
        t_rs = self.when(t_tick)
        if t_rs is not None:
            throw_sec = t_rs[1]
            rows = self.players.get((rnd, steamid), pd.DataFrame())
            if not rows.empty:
                row = nearest_row(rows, t_tick)
                throw_x, throw_y = (float(v) for v in self._pixel(row["X"], row["Y"]))
        return t_tick, throw_x, throw_y, throw_sec

    def _trajectory(self, steamid: str, t_tick: int, tick: int) -> list[dict]:
        """The grenade's flight between the throw and the detonation, sampled about every 8 ticks."""
        grenades = self.grenades_by_sid.get(steamid, pd.DataFrame())
        if grenades.empty:
            return []
        g_match = grenades[(grenades["tick"] >= t_tick) & (grenades["tick"] <= tick)]
        if g_match.empty:
            return []
        top_entity = g_match["grenade_entity_id"].mode().iloc[0]
        return self._points(g_match[g_match["grenade_entity_id"] == top_entity])

    def _path(self, track: Track, tick: int) -> list[dict]:
        """This flight's own rows (entity ids are reused, so bounded by the flight's ticks)."""
        g = self.grenades_by_entity.get(track.entity_id, pd.DataFrame())
        if g.empty:
            return []
        return self._points(g[(g["tick"] >= track.first_tick) & (g["tick"] <= min(track.last_tick, tick))])

    def _points(self, path: pd.DataFrame) -> list[dict]:
        """A flight's rows sampled about every 8 ticks, always ending on its last row."""
        if path.empty:
            return []
        path = path.sort_values("tick")
        sampled = path.iloc[::8]
        if sampled.index[-1] != path.index[-1]:
            sampled = pd.concat([sampled, path.iloc[[-1]]])
        points = []
        for _, g in sampled.iterrows():
            g_rs = self.when(int(g["tick"]))
            if g_rs is not None:
                gx, gy = self._pixel(float(g.get("x", 0)), float(g.get("y", 0)))
                points.append({"t": round(float(g_rs[1]), 3), "x": round(float(gx), 1), "y": round(float(gy), 1)})
        return points

    @staticmethod
    def _side(rows: pd.DataFrame) -> str:
        if rows.empty:
            return "Unknown"
        team = rows.iloc[0].get("team_num", 0)
        return "CT" if team == CT_TEAM else "T" if team == T_TEAM else "Unknown"


def _world(row: pd.Series) -> tuple[float, float, float]:
    """A detonation event's position (event x/y/z: game units)."""
    return float(row.get("x", 0)), float(row.get("y", 0)), float(row.get("z", 0))


def _extended_clock(meta: pd.DataFrame):
    """f(tick) -> (round, seconds since its freeze end, after_end) or None outside every round.
    Unlike the shared tick_to_round_sec, a tick after a round's end still belongs to that round (for up to
    UTIL_AFTER_END_MAX_SEC), flagged after_end, so a grenade that pops after the round is decided is kept."""
    m = meta.sort_values("start_tick")
    starts = m["start_tick"].to_numpy(dtype=np.int64)
    ends = m["end_tick"].to_numpy(dtype=np.int64)
    rounds = m["round"].to_numpy(dtype=np.int64)

    def clock(tick: int) -> tuple[int, float, bool] | None:
        pos = int(np.searchsorted(starts, tick, side="right")) - 1
        if pos < 0 or tick - ends[pos] > config.UTIL_AFTER_END_MAX_SEC * config.TICKS_PER_SEC:
            return None
        return int(rounds[pos]), (tick - starts[pos]) / config.TICKS_PER_SEC, bool(tick > ends[pos])

    return clock


def _expiry_ticks(raw_events: dict[str, pd.DataFrame]) -> dict[str, dict[int, np.ndarray]]:
    """kind -> entity id -> sorted expiry ticks (smokes by projectile id, fires by inferno id)."""
    out: dict[str, dict[int, np.ndarray]] = {}
    for kind, names in _EXPIRY_EVENTS.items():
        frames = [raw_events[n][["entityid", "tick"]] for n in names
                  if n in raw_events and not raw_events[n].empty]
        df = pd.concat(frames).sort_values("tick") if frames else pd.DataFrame(columns=["entityid", "tick"])
        out[kind] = {int(e): g["tick"].to_numpy(dtype=np.int64) for e, g in df.groupby("entityid")}
    return out


def _plant_ticks(raw_events: dict[str, pd.DataFrame], clock) -> dict[int, int]:
    """round -> tick of its plant."""
    plants: dict[int, int] = {}
    df = raw_events.get("bomb_planted", pd.DataFrame())
    for tick in (df["tick"].astype(int).sort_values() if not df.empty else []):
        rs = clock(int(tick))
        if rs is not None and not rs[2]:
            plants.setdefault(rs[0], int(tick))
    return plants


def process_utility(raw_events: dict[str, pd.DataFrame], raw_grenades: pd.DataFrame,
                    meta: pd.DataFrame, origin: tuple[float, float], sx: float, sy: float,
                    mv: pd.DataFrame, pose: pd.DataFrame | None = None) -> tuple[list[dict], list[dict]]:
    """(detonation records, fizzled grenades). `pose` = extract_pose at the grenade release ticks."""
    builder = _UtilityBuilder(raw_events, raw_grenades, meta, origin, sx, sy, mv, pose)
    utils: list[dict] = []
    for event_name, util_type in _DETONATIONS.items():
        for _, row in raw_events.get(event_name, pd.DataFrame()).iterrows():
            record = builder.record(row, util_type)
            if record is not None:
                utils.append(record)
    builder.resolve_unknown_throwers(utils)
    return utils, builder.fizzled()
