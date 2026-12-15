"""Bomb state machine."""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd

from src import config
from src.events._common import as_int, finite_xyz, nearest_row, player_rows, pose_lookup, steamid_canon

_EVENT_TYPES = ("bomb_pickup", "bomb_dropped", "bomb_beginplant", "bomb_abortplant", "bomb_planted",
                "bomb_defused", "bomb_exploded")
C4_EVENT_NAMES = list(_EVENT_TYPES)


class _MvLookup:
    """Slot and radar-pixel position of a player at a tick, from the movement table."""

    def __init__(self, mv: pd.DataFrame, origin: tuple[float, float], sx: float, sy: float,
                 pose: pd.DataFrame | None = None):
        self.origin, self.sx, self.sy = origin, sx, sy
        self._by_player = player_rows(mv)
        self._pose = pose_lookup(pose)

    def bomb_zone(self, steamid: str, tick: int) -> int | None:
        """The game's own bomb-zone id under the player at that tick (`which_bomb_zone`), None if not decoded."""
        pose = self._pose.get((tick, steamid))
        return None if pose is None else as_int(pose["which_bomb_zone"])

    def slot(self, rnd: int, steamid: str):
        grp = self._by_player.get((rnd, steamid), pd.DataFrame())
        return None if grp.empty else grp.iloc[0]["slot"]

    def pos(self, rnd: int, steamid: str, tick: int) -> tuple[float, float]:
        row = self._row(rnd, steamid, tick)
        xy = None if row is None else finite_xyz((row["X"], row["Y"]))    # the radar needs no Z
        if xy is None:
            return 0.0, 0.0                     # (0, 0) is what readers treat as "position unknown"
        return float(self.origin[0] + xy[0] * self.sx), float(self.origin[1] + xy[1] * self.sy)

    def world(self, rnd: int, steamid: str, tick: int) -> tuple[float, float, float] | None:
        """Game-world (x, y, z) of a player at a tick, or None when they are unknown or not positioned."""
        row = self._row(rnd, steamid, tick)
        xyz = None if row is None else finite_xyz((row["X"], row["Y"], row["Z"]))
        return None if xyz is None else tuple(xyz)

    def _row(self, rnd: int, steamid: str, tick: int) -> pd.Series | None:
        grp = self._by_player.get((rnd, steamid), pd.DataFrame())
        return None if grp.empty else nearest_row(grp, tick)


class _BombTracker:
    """The bomb's life in one round: carried -> dropped -> carried ... -> planted -> resolved."""

    def __init__(self, rnd: int, r_starts: int, r_ends: int, c4_start_sec: float, mv: _MvLookup):
        self.rnd, self.r_starts, self.r_ends, self.start_sec, self.mv = rnd, r_starts, r_ends, c4_start_sec, mv
        self.out: list[dict] = []
        self.state = "unknown"
        self.carrier = None
        self.carry_start = 0.0
        self.drop = (0, 0)
        self.drop_start = 0.0
        self.planted = (0, 0)
        self.planted_world = None
        self.planted_start = 0.0
        self.begin_plant: tuple[str, float] | None = None    # (planter, seconds) of a plant still in progress
        self.plant_start_t = None
        self.plant_zone = None

    def run(self, events: list[dict]) -> list[dict]:
        handlers = {"bomb_pickup": self._pickup, "bomb_dropped": self._dropped, "bomb_planted": self._plant,
                    "bomb_beginplant": self._begin_plant, "bomb_abortplant": self._abort_plant,
                    "bomb_defused": self._resolve, "bomb_exploded": self._resolve}
        for ev in events:
            handlers[ev["type"]](ev, (ev["tick"] - self.r_starts) / config.TICKS_PER_SEC)
        self._finish((self.r_ends - self.r_starts) / config.TICKS_PER_SEC)
        return self.out

    # -- records --------------------------------------------------------------

    def _carried(self, t0: float, t1: float, steamid) -> None:
        slot = self.mv.slot(self.rnd, steamid)
        if slot:
            self.out.append({"round": self.rnd, "type": "carried", "t0": t0, "t1": t1, "slot": slot})

    def _dropped_rec(self, t0: float, t1: float) -> None:
        self.out.append({"round": self.rnd, "type": "dropped", "t0": t0, "t1": t1, "x": self.drop[0], "y": self.drop[1]})

    def _planted_rec(self, t1: float) -> None:
        planter = self.mv.slot(self.rnd, self.carrier) if self.carrier else None
        self.out.append({"round": self.rnd, "type": "planted", "t0": self.planted_start, "t1": t1,
                         "slot": planter, "x": self.planted[0], "y": self.planted[1],
                         # x/y are radar pixels (for drawing); the algorithms measure in game units
                         "world": list(self.planted_world) if self.planted_world else None,
                         # when the planter started planting (None: the demo has no bomb_beginplant event)
                         "plant_start_t": self.plant_start_t,
                         "zone_id": self.plant_zone})          # the game's bomb-zone id under the planter

    # -- events ---------------------------------------------------------------

    def _pickup(self, ev: dict, sec: float) -> None:
        if self.state == "dropped":
            self._dropped_rec(self.drop_start, sec)
        self.carrier, self.carry_start, self.state = ev["steamid"], sec, "carried"

    def _dropped(self, ev: dict, sec: float) -> None:
        if self.state == "unknown":
            self.carrier = ev["steamid"]
            self._carried(self.start_sec, sec, self.carrier)
        elif self.state == "carried" and self.carrier == ev["steamid"]:
            self._carried(self.carry_start, sec, self.carrier)
        self.carrier = ev["steamid"]
        self.drop = self.mv.pos(self.rnd, self.carrier, ev["tick"])
        self.drop_start, self.state = sec, "dropped"

    def _plant(self, ev: dict, sec: float) -> None:
        if self.state == "unknown":
            self.carrier = ev["steamid"]
            self._carried(self.start_sec, sec, self.carrier)
        elif self.state == "carried":
            self._carried(self.carry_start, sec, self.carrier)
        elif self.state == "dropped":
            self._plant_after_drop(ev["steamid"], sec)
        if self.mv.slot(self.rnd, ev["steamid"]):
            # the plant event names who planted; the carrier we tracked can be stale (a pickup after his death goes
            # missing), which credited 5 of 138 plants to a dead player
            self.carrier = ev["steamid"]
        self.state, self.planted_start = "planted", sec
        self.planted = self.mv.pos(self.rnd, ev["steamid"], ev["tick"])
        self.planted_world = self.mv.world(self.rnd, ev["steamid"], ev["tick"])
        if self.begin_plant is not None and self.begin_plant[0] == ev["steamid"]:
            self.plant_start_t = self.begin_plant[1]
        self.plant_zone = self.mv.bomb_zone(ev["steamid"], ev["tick"])

    def _begin_plant(self, ev: dict, sec: float) -> None:
        self.begin_plant = (ev["steamid"], sec)

    def _abort_plant(self, ev: dict, sec: float) -> None:
        self.begin_plant = None

    def _plant_after_drop(self, planter: str, sec: float) -> None:
        """Planted with no pickup event in between: attribute the carry to the planter."""
        if not self.mv.slot(self.rnd, planter):
            return
        if self.drop_start < 0.0:
            # Freeze-time drop/pickup shuffle with a missing pickup event: attribute the whole carry to
            # the planter so the bomb icon doesn't sit at T-base and then teleport at plant time.
            self.carry_start = self.drop_start
        else:
            # Mid-round drop; assume the planter grabbed it a few seconds before.
            self.carry_start = max(self.drop_start, sec - 3.0)
            if self.carry_start > self.drop_start:
                self._dropped_rec(self.drop_start, self.carry_start)
        self._carried(self.carry_start, sec, planter)

    def _resolve(self, ev: dict, sec: float) -> None:
        if self.state == "planted":
            self._planted_rec(sec)
        self.state = "resolved"

    def _finish(self, end_sec: float) -> None:
        if self.state == "carried":
            self._carried(self.carry_start, end_sec, self.carrier)
        elif self.state == "dropped":
            self._dropped_rec(self.drop_start, end_sec)
        elif self.state == "planted":
            self._planted_rec(end_sec)


def _round_events(raw_events: dict[str, pd.DataFrame], c4_start: int, r_ends: int,
                 canon: Callable[[object], str | None]) -> list[dict]:
    """Bomb events of one round's window, in tick order (equal ticks keep the event-type order). `canon` maps a
    raw steamid (possibly a float that lost digits) to the movement table's (events/_common.steamid_canon)."""
    events: list[dict] = []
    for e_type in _EVENT_TYPES:
        df = raw_events.get(e_type, pd.DataFrame())
        if df.empty:
            continue
        df_r = df[(df["tick"] >= c4_start) & (df["tick"] <= r_ends)]
        events += [{"tick": int(row["tick"]), "type": e_type, "steamid": canon(row.get("user_steamid")) or ""}
                   for _, row in df_r.iterrows()]
    events.sort(key=lambda x: x["tick"])
    return events


def process_c4(raw_events: dict[str, pd.DataFrame], meta: pd.DataFrame,
               origin: tuple[float, float], sx: float, sy: float,
               mv: pd.DataFrame, pose: pd.DataFrame | None = None) -> list[dict]:
    """Parse bomb events to track the C4 state machine over time. `pose` = extract_pose at the plant ticks."""
    restarts = meta["restart_tick"] if "restart_tick" in meta.columns else pd.Series(0, index=meta.index)
    round_ticks = {int(row["round"]): (int(row["start_tick"]), int(row["end_tick"]), int(restart))
                   for (_, row), restart in zip(meta.iterrows(), restarts)}
    lookup = _MvLookup(mv, origin, sx, sy, pose)
    canon = steamid_canon(mv)
    c4_data: list[dict] = []
    for rnd in set(meta["round"].tolist()):
        r_starts, r_ends, restart = round_ticks.get(rnd, (0, 0, 0))
        # Reach back into the buy/freeze time (the initial carrier), but never to the previous round's own
        # end tick (its explosion/defuse lands there) nor before this round's restart (a dropped round's plant).
        prev_end = round_ticks[rnd - 1][1] + 1 if (rnd - 1) in round_ticks else 0
        c4_start = max(prev_end, restart)
        c4_start_sec = (c4_start - r_starts) / config.TICKS_PER_SEC
        tracker = _BombTracker(rnd, r_starts, r_ends, c4_start_sec, lookup)
        c4_data += tracker.run(_round_events(raw_events, c4_start, r_ends, canon))
    return c4_data
