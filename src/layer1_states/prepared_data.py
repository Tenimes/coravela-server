from __future__ import annotations
import math
import threading

import numpy as np
import pandas as pd
from src import config
from src.data.subregions import load_subregion_map
from src.data.view_geometry import open_view_distance_cached
from src.layer1_states.base import PlayerRoundContext
from src.parsing.tick_processor import is_spectator_slot

A_SITE_POS: tuple[float, float, float] | None = None
B_SITE_POS: tuple[float, float, float] | None = None

def _build_c4_by_round(c4_data: list[dict] | None) -> dict[int, list[dict]]:
    if not c4_data:
        return {}
    by_round: dict[int, list[dict]] = {}
    for c in c4_data:
        rnd_key = c.get("round")
        if rnd_key is not None:
            by_round.setdefault(int(rnd_key), []).append(c)
    return by_round

def _build_kill_lookup(kills_data: list[dict] | None) -> dict[tuple[int, str], set[float]]:
    if not kills_data:
        return {}
    lookup: dict[tuple[int, str], set[float]] = {}
    for k in kills_data:
        rnd = k.get("round")
        attacker = k.get("attacker")
        t = k.get("t")
        if rnd is not None and attacker and attacker != "?" and t is not None:
            lookup.setdefault((int(rnd), str(attacker)), set()).add(round(float(t), 2))
    return lookup

def _build_shots_lookup(shots_data: list[dict] | None) -> dict[tuple[int, str], set[float]]:
    if not shots_data:
        return {}
    lookup: dict[tuple[int, str], set[float]] = {}
    for s in shots_data:
        rnd = s.get("round")
        slot = s.get("slot")
        t = s.get("t")
        if rnd is not None and slot and t is not None:
            lookup.setdefault((int(rnd), str(slot)), set()).add(round(float(t), 2))
    return lookup

def _build_spotted_lookups(spotted_data: list[dict] | None):
    """Index spotted-by intervals twice: by the spotted player, and by each LIVING spotter."""
    seen_by: dict[tuple[int, str], list[dict]] = {}      # (round, victim)  -> intervals
    spotting: dict[tuple[int, str], list[dict]] = {}     # (round, spotter) -> intervals (victim in 'slot')
    for iv in spotted_data or []:
        seen_by.setdefault((int(iv["round"]), str(iv["slot"])), []).append(iv)
        for who in iv.get("alive", []):
            spotting.setdefault((int(iv["round"]), str(who)), []).append(iv)
    return seen_by, spotting


def _build_hurt_lookups(hurt_data: list[dict] | None):
    """Enemy damage per player: taken[(round, victim)] and dealt[(round, attacker)] as (t, health + armor damage)."""
    taken: dict[tuple[int, str], list[tuple[float, int]]] = {}
    dealt: dict[tuple[int, str], list[tuple[float, int]]] = {}
    for h in hurt_data or []:
        if h["enemy"]:
            hit = (float(h["t"]), int(h["dmg"]) + int(h["armor"]))
            taken.setdefault((int(h["round"]), str(h["victim"])), []).append(hit)
            dealt.setdefault((int(h["round"]), str(h["attacker"])), []).append(hit)
    return taken, dealt


def _interval_mask(times: np.ndarray, intervals: list[dict]) -> np.ndarray:
    """True where `times` falls inside any interval (times are rounded to 3 decimals upstream)."""
    m = np.zeros(len(times), dtype=bool)
    for iv in intervals:
        m |= (times >= iv["t0"] - 0.0006) & (times <= iv["t1"] + 0.0006)
    return m


_SNAPSHOT_COLUMNS = ("slot", "X", "Y", "Z", "subregion")     # what _team_positions reads


def _by_second(rows: pd.DataFrame) -> dict[float, dict[str, np.ndarray]]:
    """second -> {column: values} of the rows at that second, in table order (as a groupby would give). Plain
    arrays: grouping the whole table sliced every arrow string column once per group (~10 s of a demo's first
    recompute)."""
    if rows.empty:
        return {}
    ts = rows["second_in_round"].to_numpy(dtype=float)
    order = np.argsort(ts, kind="stable")
    ts = ts[order]
    cols = {c: rows[c].to_numpy()[order] for c in _SNAPSHOT_COLUMNS if c in rows.columns}
    starts = np.r_[0, np.nonzero(np.diff(ts))[0] + 1]
    ends = np.r_[starts[1:], len(ts)]
    return {float(ts[s]): {c: v[s:e] for c, v in cols.items()} for s, e in zip(starts, ends)}


def _build_lurk_context(rmv: pd.DataFrame, c4_round: list[dict]) -> dict:
    alive_rmv = rmv[rmv["is_alive"]] if (not rmv.empty and "is_alive" in rmv.columns) else rmv

    ct_alive_by_sec: dict[float, int] = {}
    rmv_grouped_t: dict[float, dict[str, np.ndarray]] = {}
    rmv_grouped_ct: dict[float, dict[str, np.ndarray]] = {}

    if not alive_rmv.empty and "side" in alive_rmv.columns and "second_in_round" in alive_rmv.columns:
        side = alive_rmv["side"].to_numpy()
        rmv_grouped_t = _by_second(alive_rmv[side == "T"])
        rmv_grouped_ct = _by_second(alive_rmv[side == "CT"])
        ct_alive_by_sec = {t: len(g["slot"]) for t, g in rmv_grouped_ct.items()}

    def is_pre_plant(t: float) -> bool:
        active = next(
            (c for c in c4_round if c.get("t0", 0.0) <= t < c.get("t1", float("inf"))),
            None,
        )
        return active is None or active.get("type") not in ("planted", "resolved")

    return {
        "ct_alive_by_sec": ct_alive_by_sec,
        "rmv_grouped_t": rmv_grouped_t,
        "rmv_grouped_ct": rmv_grouped_ct,
        "is_pre_plant": is_pre_plant,
    }

def _site_of(x: float, y: float) -> str:
    """Nearest bombsite (Euclidean) for a world position."""
    d_a = math.hypot(x - A_SITE_POS[0], y - A_SITE_POS[1])
    d_b = math.hypot(x - B_SITE_POS[0], y - B_SITE_POS[1])
    return "A" if d_a <= d_b else "B"


def _bomb_position(c4_round: list[dict], t: float) -> tuple[float, float, float] | None:
    """Game-world (x, y, z) of the planted bomb at time t, or None if unplanted or unknown.

    The event's x/y are radar pixels (for drawing), so the world position it carries is used here:
    comparing pixels with game units once made every plant look like a B plant.
    """
    planted = next(
        (c for c in c4_round if c.get("type") == "planted" and c.get("t0", 0.0) <= t < c.get("t1", float("inf"))),
        None,
    )
    world = planted.get("world") if planted else None
    return tuple(world) if world else None


def _team_positions(team: dict[str, np.ndarray]) -> tuple[dict[str, tuple], dict[str, str]]:
    """slot -> (x, y, z) and slot -> subregion name for the players of one team at one time (_by_second rows)."""
    slots = team["slot"].astype(str)
    xs, ys, zs = (team[c].astype(float) for c in ("X", "Y", "Z"))
    pos = {s: (x, y, z) for s, x, y, z in zip(slots, xs, ys, zs)}       # last row wins
    sub_of: dict[str, str] = {}
    if "subregion" in team:
        for s, name in zip(slots, team["subregion"].astype(str)):
            sub_of.setdefault(s, name)                                    # first row wins
    return pos, sub_of


def _closest_teammates(pos: dict[str, tuple]) -> dict[str, float]:
    """Euclidean (XY) distance from each player to the nearest teammate."""
    closest = {s: float("inf") for s in pos}
    names = list(pos)
    for i, s1 in enumerate(names):
        for s2 in names[i + 1:]:
            d = math.hypot(pos[s1][0] - pos[s2][0], pos[s1][1] - pos[s2][1])
            closest[s1] = min(closest[s1], d)
            closest[s2] = min(closest[s2], d)
    return closest


def _nav_or_euclid(map_name: str, p: tuple, target: tuple) -> float:
    """NavMesh distance, or the straight line when the mesh has no path."""
    from src.data.nav_manager import NavManager
    d = NavManager.get_nav_distance(map_name, p, target)
    return d if d >= 0 else math.hypot(p[0] - target[0], p[1] - target[1])


def _region_of(p: tuple, name: str | None, sr_map) -> str:
    """The subregion recorded for the player, looked up from the position when it is unknown."""
    region = "Unknown" if name is None else name
    if region == "Unknown" and sr_map:
        sr = sr_map.find_subregion(p[0], p[1])
        if sr:
            region = sr.name
    return region


def build_lurk_snapshot(context: dict, side: str, t: float, map_name: str,
                        sr_map, c4_round: list[dict]) -> dict | None:
    """Slider-independent team geometry at time t, shared by every player on `side`.

    Holds nav distances to both sites, closest-teammate distance, subregion/affinity,
    A/B split, planted site and alive-CT count. Anything that depends on a tunable
    threshold must NOT be computed here (the snapshot is cached across recomputes).
    """
    if side == "CT":
        team, min_team = context["rmv_grouped_ct"].get(t), 2
    else:
        team, min_team = context["rmv_grouped_t"].get(t), 3
    if team is None or len(team["slot"]) < min_team or A_SITE_POS is None or B_SITE_POS is None:
        return None

    pos, sub_of = _team_positions(team)
    closest = _closest_teammates(pos)
    affinity_of = {}
    if sr_map:
        affinity_of = {r.name: (r.affinity.lower() if r.affinity else "unknown") for r in sr_map.all_regions}

    pre = context["is_pre_plant"](t)
    bomb = None if pre else _bomb_position(c4_round, t)
    players: dict[str, dict] = {}
    for s, p in pos.items():
        d_a, d_b = _nav_or_euclid(map_name, p, A_SITE_POS), _nav_or_euclid(map_name, p, B_SITE_POS)
        region = _region_of(p, sub_of.get(s), sr_map)
        players[s] = {
            "d_a": d_a, "d_b": d_b, "min_site": "A" if d_a <= d_b else "B",
            # distance to the planted bomb itself; before the plant (or with no bomb) the nearest site
            "d_bomb": _nav_or_euclid(map_name, p, bomb) if bomb else min(d_a, d_b),
            "closest_teammate": closest[s],
            "region": region, "affinity": affinity_of.get(region, "unknown"),
        }

    return {
        "pre": pre,
        "players": players,
        "count_a": sum(1 for v in players.values() if v["min_site"] == "A"),
        "count_b": sum(1 for v in players.values() if v["min_site"] == "B"),
        "planted_site": _site_of(bomb[0], bomb[1]) if bomb else None,
        "bomb": [round(v, 1) for v in bomb] if bomb else None,
        "ct_alive": 0 if pre else _nearest_second(context["ct_alive_by_sec"], t),
    }


def _nearest_second(by_sec: dict[float, int], t: float) -> int:
    """Alive count at time t, taken from the nearest recorded second (0 when nothing is recorded)."""
    if not by_sec:
        return 0
    return by_sec[t] if t in by_sec else by_sec[min(by_sec, key=lambda k: abs(k - t))]


class PreparedData:
    """Caches all static per-player arrays so recomputes skip DataFrame work.
    
    Usage:
        prep = PreparedData(mv, map_name)   # expensive — done ONCE
        mv, logs = prep.recompute(params)   # fast — only state assignment
    """

    def __init__(self, data: pd.DataFrame | object, map_name: str | None = None,
                 c4_data: list[dict] | None = None,
                 kills_data: list[dict] | None = None,
                 shots_data: list[dict] | None = None,
                 events: dict[str, list[dict]] | None = None,
                 status_cb=None):
        """status_cb(step, cur, tot), optional: reports the slow load steps (the server's loading page shows them)."""
        mv, map_name, events, c4_data, kills_data, shots_data = self._unpack(
            data, map_name, events, c4_data, kills_data, shots_data)
        self.map_name = map_name
        self.events = events or {}
        # Row labels must equal row positions: each player-round keeps integer positions into this table.
        self._mv_template = mv.reset_index(drop=True)  # all columns except macrostate
        self._index_events(events, c4_data, kills_data, shots_data)
        self._load_map_data(map_name)
        self._map_subregions()

        # Pre-extract per-player numpy arrays (ONCE — this is what makes recompute fast)
        self._players: list[dict] = self._extract_players()
        self._attach_view_distances(getattr(data, "demo_path", None), status_cb)
        self._lurk_contexts: dict[int, dict] = {}     # per-round, filled lazily, kept across recomputes
        self._lurk_caches: dict[int, dict] = {}
        self._round_rmv: dict[int, pd.DataFrame] = {}
        # Kept from the last recompute so explain() can replay one algorithm at one tick.
        self._ctxs: dict[tuple[int, str], PlayerRoundContext] = {}
        self._last_params: dict | None = None
        self._lock = threading.RLock()   # recompute() and explain() both swap config globals
        print(f"[macrostate] Prepared {len(self._players)} player-rounds for fast recompute")

    @staticmethod
    def _unpack(data, map_name, events, c4_data, kills_data, shots_data):
        """Accept a DemoBundle or a movement DataFrame (plus optional event lists)."""
        if hasattr(data, "mv"):
            mv = data.mv
            map_name = getattr(data, "map_name", map_name)
            events = getattr(data, "events", events)
        else:
            mv = data
        if events:
            c4_data = c4_data or events.get("c4")
            kills_data = kills_data or events.get("kills")
            shots_data = shots_data or events.get("shots")
        return mv, map_name, events, c4_data, kills_data, shots_data

    def _index_events(self, events, c4_data, kills_data, shots_data) -> None:
        """Index every event kind for per-player lookups."""
        ev = events or {}
        self.c4_by_round = _build_c4_by_round(c4_data)
        self.kill_lookup = _build_kill_lookup(kills_data)
        self.shots_lookup = _build_shots_lookup(shots_data)
        self.spot_seen_by, self.spot_spotting = _build_spotted_lookups(ev.get("spotted"))
        self.hurt_taken, self.hurt_dealt = _build_hurt_lookups(ev.get("hurt"))
        self._has_spot_data = ev.get("spotted") is not None
        self._has_hurt = ev.get("hurt") is not None

    def _load_map_data(self, map_name: str | None) -> None:
        """Sub-regions and the A/B bombsite positions (module globals read by the algorithms)."""
        global A_SITE_POS, B_SITE_POS
        self.sr_map = None
        if not map_name:
            return
        self.sr_map = load_subregion_map(map_name)
        if self.sr_map:
            print(f"[macrostate] Loaded {len(self.sr_map.all_regions)} subregions for {map_name}")
            ct_terms = self.sr_map.terminal_regions("CT")
            t_terms = self.sr_map.terminal_regions("T")
            print(f"[macrostate] Terminal polygons: CT={[r.name for r in ct_terms]}, T={[r.name for r in t_terms]}")
            A_SITE_POS = self.sr_map.get_centroid(self.sr_map.anchor_name("A"))
            B_SITE_POS = self.sr_map.get_centroid(self.sr_map.anchor_name("B"))
            print(f"[macrostate] Nav Dist Target A: {A_SITE_POS}")
            print(f"[macrostate] Nav Dist Target B: {B_SITE_POS}")

    def _map_subregions(self) -> None:
        """Vectorized subregion of every sample (ONCE); also puts the site targets at the floor height."""
        global A_SITE_POS, B_SITE_POS
        tpl = self._mv_template
        print(f"[macrostate] Vectorized mapping subregions for {len(tpl)} ticks...")
        if not self.sr_map:
            tpl["subregion"] = "Unknown"
            return
        tpl["subregion"] = self.sr_map.find_subregions_vectorized(
            tpl["X"].to_numpy(dtype=float), tpl["Y"].to_numpy(dtype=float),
            tpl["Z"].to_numpy(dtype=float) if "Z" in tpl.columns else None)
        if "Z" not in tpl.columns:
            return
        a_pts = tpl[tpl["subregion"] == self.sr_map.anchor_name("A")]["Z"]
        if not a_pts.empty and A_SITE_POS is not None:
            A_SITE_POS = (A_SITE_POS[0], A_SITE_POS[1], float(a_pts.median()))
            print(f"[macrostate] Fixed A Site Z to {A_SITE_POS[2]:.1f}")
        b_pts = tpl[tpl["subregion"] == self.sr_map.anchor_name("B")]["Z"]
        if not b_pts.empty and B_SITE_POS is not None:
            B_SITE_POS = (B_SITE_POS[0], B_SITE_POS[1], float(b_pts.median()))
            print(f"[macrostate] Fixed B Site Z to {B_SITE_POS[2]:.1f}")

    def _extract_players(self) -> list[dict]:
        """One record of numpy arrays per player-round (spectator slots are skipped)."""
        players = []
        for (rnd, slot), grp in self._mv_template.groupby(["round", "slot"], sort=False):
            if grp.empty or is_spectator_slot(slot):
                continue
            players.append(self._player_record(int(rnd), str(slot), grp.sort_values("second_in_round")))
        return players

    def _player_record(self, rnd: int, slot: str, pmv: pd.DataFrame) -> dict:
        times = pmv["second_in_round"].to_numpy(dtype=float)
        kill_ts = self.kill_lookup.get((rnd, slot), set())
        shot_ts = self.shots_lookup.get((rnd, slot), set())
        seen_ivs = self.spot_seen_by.get((rnd, slot), [])
        spot_ivs = self.spot_spotting.get((rnd, slot), [])
        n = len(pmv)
        # spotted_alive: a LIVING enemy sees me; sees_enemy: I see a living enemy (the demo's spotted-by data)
        spotted_alive = _interval_mask(times, [iv for iv in seen_ivs if iv["alive"]]) if self._has_spot_data else None
        sees_enemy = _interval_mask(times, spot_ivs) if self._has_spot_data else None
        return {
            "rnd": rnd,
            "slot": slot,
            "side": str(pmv["side"].iloc[0]),
            "pos": pmv.index.to_numpy(),        # row positions, in the same (time) order as the arrays below
            "times": times,
            "xs": pmv["X"].to_numpy(dtype=float),
            "ys": pmv["Y"].to_numpy(dtype=float),
            "zs": pmv["Z"].to_numpy(dtype=float) if "Z" in pmv.columns else np.zeros(n),
            "speeds": pmv["speed"].to_numpy(dtype=float),
            "alive": pmv["is_alive"].to_numpy(dtype=bool),
            "hp": pmv["health"].to_numpy(dtype=float),
            "spotted": pmv["spotted"].to_numpy(dtype=bool) if "spotted" in pmv.columns else np.zeros(n, dtype=bool),
            "kill_times": kill_ts,
            "shot_times": shot_ts,
            "events": self._player_events(rnd, slot, kill_ts, shot_ts, seen_ivs, spot_ivs),
            "spotted_alive": spotted_alive,
            "sees_enemy": sees_enemy,
            "subregions": pmv["subregion"].to_numpy() if "subregion" in pmv.columns else None,
            "yaws": np.nan_to_num(pmv["yaw"].to_numpy(dtype=float)) if "yaw" in pmv.columns else None,
            "weapons": (pmv["active_weapon_name"].fillna("").astype(str).to_numpy(dtype=object)
                        if "active_weapon_name" in pmv.columns else None),
        }

    def _attach_view_distances(self, demo_path, status_cb) -> None:
        """How far every living sample can see across the middle of its view (slider-independent: once per load,
        and cached per demo on disk, so a reload only traces samples it has not seen)."""
        mv = self._mv_template
        if not {"yaw", "pitch"} <= set(mv.columns):
            return
        alive = mv["is_alive"].to_numpy(dtype=bool)
        duck = mv["ducking"].to_numpy(dtype=bool) if "ducking" in mv.columns else np.zeros(len(mv), dtype=bool)
        eye_z = mv["Z"].to_numpy(dtype=float) + np.where(duck, config.GAME_EYE_HEIGHT_DUCK_U, config.GAME_EYE_HEIGHT_U)
        eyes = np.column_stack([mv["X"].to_numpy(dtype=float), mv["Y"].to_numpy(dtype=float), eye_z])[alive]
        ident = mv.loc[alive, ["tick", "steamid"]] if {"tick", "steamid"} <= set(mv.columns) else None
        if status_cb:
            status_cb("tracing_views", None, None)
        hit = open_view_distance_cached(
            self.map_name, demo_path, ident, eyes, np.nan_to_num(mv["yaw"].to_numpy(dtype=float))[alive],
            np.nan_to_num(mv["pitch"].to_numpy(dtype=float))[alive],
            (lambda cur, tot: status_cb("tracing_views", cur, tot)) if status_cb else None)
        if hit is None:
            return
        dist = np.full(len(mv), np.inf)
        dist[alive] = hit
        for p in self._players:
            p["view_dist"] = dist[p["pos"]]

    def _player_events(self, rnd, slot, kill_ts, shot_ts, seen_ivs, spot_ivs) -> dict:
        """The per-player event lookups macrostates read through ctx.events."""
        ev = {"kills": kill_ts, "shots": shot_ts, "seen_by": seen_ivs, "spotting": spot_ivs}
        if self._has_hurt:      # absent when the bundle has no damage events: Contact then falls back to HP drops
            ev["hurt_taken"] = self.hurt_taken.get((int(rnd), str(slot)), [])
            ev["hurt_dealt"] = self.hurt_dealt.get((int(rnd), str(slot)), [])
        return ev

    def recompute(self, params: dict | None = None, progress_cb=None) -> tuple[pd.DataFrame, list[dict]]:
        """Fast recompute — only runs state assignment on pre-extracted arrays."""
        with self._lock:
            return self._recompute_locked(params, progress_cb)

    def _recompute_locked(self, params: dict | None, progress_cb) -> tuple[pd.DataFrame, list[dict]]:
        from src.layer1_states.macrostates import ALL_MACROSTATES

        originals = config.apply_param_overrides(params)
        self._last_params = params
        self._ctxs = {}
        try:
            algos = [cls() for cls in sorted(ALL_MACROSTATES, key=lambda c: c.PRIORITY)]
            total_rounds = len({p["rnd"] for p in self._players})
            by_round: dict[int, list[PlayerRoundContext]] = {}
            started_rounds: set[int] = set()
            for p in self._players:
                started_rounds.add(p["rnd"])
                if progress_cb:
                    progress_cb(len(started_rounds), total_rounds)
                ctx = self._new_context(p)
                ctx.round_ctxs = by_round.setdefault(ctx.rnd, [])
                ctx.round_ctxs.append(ctx)
                for algo in algos:
                    ctx.before[algo.NAME] = None if ctx.states is None else ctx.states.copy()
                    algo.process(ctx)
                self._ctxs[(ctx.rnd, ctx.slot)] = ctx
            # Round-level pass: algorithms that need teammates run once every player is done.
            for round_ctxs in by_round.values():
                for algo in algos:
                    algo.process_round(round_ctxs)
            self._run_microstates(by_round)
            return self._assemble()
        finally:
            config.restore_param_overrides(originals)

    def _run_microstates(self, by_round: dict[int, list[PlayerRoundContext]]) -> None:
        """Second lane, after every macrostate is final: per-player pass, then the round pass for teammates."""
        from src.layer1_states.microstates import ALL_MICROSTATES

        algos = [cls() for cls in sorted(ALL_MICROSTATES, key=lambda c: c.PRIORITY)]
        for ctx in self._ctxs.values():
            for algo in algos:
                ctx.before[algo.NAME] = ctx.micro.copy()
                algo.process(ctx)
        for round_ctxs in by_round.values():
            for algo in algos:
                algo.process_round(round_ctxs)

    def _new_context(self, p: dict) -> PlayerRoundContext:
        """Fresh per-player context over the cached arrays; round geometry is built once and reused."""
        rnd = p["rnd"]
        if rnd not in self._lurk_contexts:      # slider-independent, so it survives recomputes
            self._round_rmv[rnd] = self._mv_template[self._mv_template["round"] == rnd]
            self._lurk_contexts[rnd] = _build_lurk_context(self._round_rmv[rnd], self.c4_by_round.get(rnd, []))
            self._lurk_caches[rnd] = {}
        return PlayerRoundContext(
            rnd=rnd, slot=p["slot"], side=p["side"],
            times=p["times"], xs=p["xs"], ys=p["ys"], zs=p["zs"],
            speeds=p["speeds"], alive=p["alive"], hp=p["hp"],
            spotted=p.get("spotted"),
            spotted_alive=p.get("spotted_alive"), sees_enemy=p.get("sees_enemy"),
            kill_times=p["kill_times"], shot_times=p.get("shot_times", set()),
            events=p.get("events", {}),
            map_name=self.map_name,
            sr_map=self.sr_map,
            subregions=p.get("subregions"), c4_round=self.c4_by_round.get(rnd, []),
            lurk_context=self._lurk_contexts.get(rnd),
            lurk_cache=self._lurk_caches.get(rnd),
            yaws=p.get("yaws"), view_dist=p.get("view_dist"), weapons=p.get("weapons"),
            micro=np.full(len(p["times"]), "NONE", dtype=object),
        )

    def _assemble(self) -> tuple[pd.DataFrame, list[dict]]:
        """Write every player's states into the table with ONE column assignment and collect the logs."""
        mv = self._mv_template.copy()
        macrostate = np.full(len(mv), "NONE", dtype=object)
        microstate = np.full(len(mv), "NONE", dtype=object)
        logs: list[dict] = []
        for p in self._players:
            ctx = self._ctxs[(p["rnd"], p["slot"])]
            macrostate[p["pos"]] = ctx.states
            microstate[p["pos"]] = ctx.micro
            logs.extend(ctx.logs)
        mv["macrostate"] = macrostate
        mv["microstate"] = microstate
        logs.sort(key=lambda l: (l["round"], l["t"]))
        return mv, logs

    def explain(self, rnd: int, slot: str, t: float) -> dict | None:
        """Evaluate every explainable algorithm at the tick nearest `t` for one player-round.

        Replays the algorithms on the arrays kept from the last recompute, with that recompute's
        parameters, so it answers "why / why not" even where no segment was logged.
        """
        from src.layer1_states.macrostates import ALL_MACROSTATES
        from src.layer1_states.microstates import ALL_MICROSTATES
        from src.layer1_states.base import MacroState

        with self._lock:
            ctx = self._ctxs.get((int(rnd), str(slot)))
            if ctx is None or ctx.n == 0:
                return None
            i = int(np.searchsorted(ctx.times, t))
            if i > 0 and (i >= ctx.n or abs(ctx.times[i - 1] - t) <= abs(ctx.times[i] - t)):
                i -= 1
            i = min(max(i, 0), ctx.n - 1)

            originals = config.apply_param_overrides(self._last_params)
            try:
                out: dict[str, dict] = {}
                for cls in (sorted(ALL_MACROSTATES, key=lambda c: c.PRIORITY)
                            + sorted(ALL_MICROSTATES, key=lambda c: c.PRIORITY)):
                    if cls.explain is MacroState.explain:
                        continue
                    result = cls().explain(ctx, i)
                    if result is not None:
                        out[cls.NAME] = result
            finally:
                config.restore_param_overrides(originals)
            return {"t": round(float(ctx.times[i]), 2), "i": i, "state": str(ctx.states[i]),
                    "micro": str(ctx.micro[i]), "debug": out}
