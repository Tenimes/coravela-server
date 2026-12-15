"""Fog of war: at every moment of a round, what each side knows about where each enemy is, and which enemy grenades
it knows about. Both sides, from the demo; knowledge is shared by the whole team (one player knows, all know).

Per enemy, a wave over the map's nav areas (src/data/nav_field.py), read out per region (the region editor's):
  seen      a sighting (src/data/control.py `spots`: his floor point inside a living, unflashed player's view, the line
            clear of walls and smokes) puts him exactly there; from then on the wave spreads along the nav mesh's edges
            at FOG_RUN_SPEED_U, so it grows with the time since.
  cleared   floor the side sees (control `area_seen`: a nav area part of which is in a living, unflashed player's
            view) without seeing him is cut from his wave, and the wave cannot cross it while it is watched: he only
            walks back in from where he still could be.
  near      floor within FOG_PRESENCE_U of a living player of the side counts as watched: nobody walks up to him
            unnoticed.
  quiet     within earshot of a living player of the side (FOG_SOUND_RANGE_U['step']) the wave moves at
            FOG_SILENT_SPEED_U: an enemy running there would have been heard, so he walked.
  heard     a sound is a soft cue, not a fact: footsteps (running faster than CONTROL_STEP_SPEED_U), shots and grenade
            throws heard by a living player of the side within FOG_SOUND_RANGE_U pull FOG_SOUND_W of his likelihood to
            what he could reach from there (times FOG_CHAOS_W for footsteps with a shot near every listener: a fight
            may drown them; 1, off, as measured). A sound is anonymous: it goes to the enemies who could be there, by how likely each is. A sound
            from where no enemy could be pulls the nearest one's wave to it.
  killfeed  a kill names both players: a dead enemy is gone; the killer of one of the side's players is placed with
            FOG_SOUND_W['killer'] (the victim saw him).
Likelihood: even over the floor he could be on (no cue), mixed with each cue's reach (newest last). Regions with
likelihood 0 are surely free of him. This is `RoundFog.belief`: only what the side perceived this round, no scouting.

Scouted, a second belief beside it (`belief_scouted`, from `with_scouting`; never mixed into `belief`): what a side
that studied these players would expect. His rounds in OTHER demos (a demo never scouts itself) say where he usually is
at each round time; his role this round (which of his usual rounds, the AWPer or not) is uncertain, so each past round
weighs by how well it matches what the side saw of him so far and, once it saw him with the AWP, by being an AWP round.
That only reweighs the likelihood before the cues (kept per step as `before` and `keep`), with a floor: every region
the fog allows stays possible, every region it rules out stays empty, so recall is the fog's. Who reads the fog says
which belief it reads; the tell engine, the side maps and answers() read `belief`.

Enemy grenades: known when heard thrown (FOG_SOUND_RANGE_U['throw']), when its flight passes over a region the side
holds (area control, the radar picture; no 3D), or when it lands (everyone sees or hears a grenade go off).

Layer 1 has no sound lane and no per-player knowledge, so sounds come from the raw positions, speeds and shot events,
and sight from area control (it traces every player's view); the kills, shots and grenades are the bundle's events.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.sparse.csgraph import dijkstra

from src import config
from src.data.control import SIDES, RoundControl, control_key, control_tools, demo_control, round_frames
from src.data.map_transform import pixel_to_game
from src.data.nav_manager import NavManager
from src.data.subregions import load_subregion_map
from src.data.walk import area_walk
from src.data.view_geometry import CACHE_DIR

_FOG_VERSION = 9


@dataclass(frozen=True)
class _Map:
    regions: list[str]
    area_region: np.ndarray     # (A,) column of each nav area's region, -1 outside every region
    dist: np.ndarray            # (A, A) walking distance between nav areas (float32, inf = no way)
    edges: tuple                # (from area, to area, seconds at FOG_RUN_SPEED_U) of every nav mesh edge
    size: np.ndarray            # (A,) floor of each area (its share of the likelihood)
    table: object               # AreaTable: centroids and the tree to place a position on an area


_MAPS: dict[str, _Map | None] = {}
_OUT: dict[int, tuple] = {}         # id of an edge list's sources -> (the array itself, edge order by source, offsets)


def _out_edges(src: np.ndarray, n: int, areas: np.ndarray) -> np.ndarray:
    """The indices of the edges leaving `areas`, from an index built once per edge list."""
    if id(src) not in _OUT:
        order = np.argsort(src, kind="stable")
        _OUT[id(src)] = (src, order, np.searchsorted(src[order], np.arange(n + 1)))   # the array kept: its id stays its own
    _, order, start = _OUT[id(src)]
    lo, hi = start[areas], start[areas + 1]
    k = hi - lo
    if not k.sum():
        return np.empty(0, dtype=np.int64)
    # each area's run of edges, laid end to end without a Python loop
    run = np.arange(k.sum()) - np.repeat(np.cumsum(k) - k, k)
    return order[np.repeat(lo, k) + run]


def fog_map(map_name: str) -> _Map | None:
    """The map as the fog sees it (once per map): nav areas, their regions, every walking distance."""
    if map_name not in _MAPS:
        tools, sr = control_tools(map_name), load_subregion_map(map_name)
        if tools is None or sr is None:
            _MAPS[map_name] = None
            return None
        table = NavManager.area_table(map_name)
        names = sr.find_subregions_vectorized(table.centroids[:, 0], table.centroids[:, 1], table.centroids[:, 2])
        col = {n: i for i, n in enumerate(tools.g.regions)}
        area_region = np.array([col.get(str(n), -1) for n in names], dtype=np.int32)
        walk = area_walk(map_name)        # walking distance without the centre-to-centre zigzag (src/data/walk.py)
        graph, dist = walk if walk is not None else (table.graph, dijkstra(table.graph).astype(np.float32))
        g = graph.tocoo()
        edges = (g.row, g.col, g.data / config.FOG_RUN_SPEED_U)
        _MAPS[map_name] = _Map(tools.g.regions, area_region, dist, edges, np.maximum(table.size, 1.0), table)
    return _MAPS[map_name]


def region_walk(map_name: str) -> tuple[list[str], np.ndarray] | None:
    """(regions, (R, R) shortest walking distance between any floor of two regions; 0 within one), the fog's map."""
    m = fog_map(map_name)
    if m is None:
        return None
    R = len(m.regions)
    rows = np.full((R, m.dist.shape[1]), np.inf, dtype=np.float32)
    for r in range(R):
        inside = m.area_region == r
        if inside.any():
            rows[r] = m.dist[inside].min(axis=0)
    out = np.full((R, R), np.inf, dtype=np.float32)
    for r in range(R):
        inside = m.area_region == r
        if inside.any():
            out[:, r] = rows[:, inside].min(axis=1)
    return m.regions, out


def region_floor(map_name: str) -> np.ndarray | None:
    """(R,) floor of each region as the fog weighs it (its areas' sizes): the fog's prior is proportional to it."""
    m = fog_map(map_name)
    if m is None:
        return None
    inside = m.area_region >= 0
    return np.bincount(m.area_region[inside], weights=m.size[inside], minlength=len(m.regions))


def nav_area(m: _Map, pos: np.ndarray) -> int:
    return int(m.table.tree.query(np.nan_to_num(pos))[1])


@dataclass
class _Track:
    """One enemy as one side knows him: since when he could be on each nav area (inf: he cannot be there now), and
    the sound cues since he was last seen."""
    m: _Map
    arrive: np.ndarray
    cues: list = field(default_factory=list)        # (t, area, weight), oldest first
    dead: bool = False
    t: float = -np.inf                              # when the wave was last moved on
    pinned: float | None = None                     # when he was last seen (put exactly where he stood)

    @classmethod
    def at(cls, m: _Map, t: float, area: int) -> _Track:
        tr = cls(m, np.full(len(m.size), np.inf))
        tr.seen(t, area)
        return tr

    def seen(self, t: float, area: int) -> None:
        self.arrive[:] = np.inf
        self.arrive[area] = t
        src, dst, _ = self.m.edges
        self.arrive[dst[src == area]] = t        # he stands somewhere on his area, maybe at its edge: one step either way
        self.cues = []
        self.t = t
        self.pinned = t

    def possible(self, t: float) -> np.ndarray:
        return self.arrive <= t

    def step(self, t: float, watched: np.ndarray, quiet: np.ndarray | None = None) -> None:
        """Move the wave on to time t: from every area he could be on, along the nav mesh's edges at FOG_RUN_SPEED_U,
        never onto or through `watched` floor (the side sees it and not him). Watched floor he could have been on is
        cut. When the cut would leave him nowhere, the view missed him (he stands in the part not seen): no cut.
        `quiet` floor (within earshot of the side) is crossed at FOG_SILENT_SPEED_U: running there would be heard."""
        before, since = self.arrive.copy(), self.t
        self.t = t
        src, dst, sec = self.m.edges
        if quiet is not None:
            sec = np.where(quiet[dst], sec * config.FOG_RUN_SPEED_U / config.FOG_SILENT_SPEED_U, sec)
        self.arrive[watched] = np.inf
        if not self._spread(t, since, watched, sec).any():
            self.arrive = before
            self._spread(t, since, np.zeros_like(watched), sec)

    def _spread(self, t: float, since: float, blocked: np.ndarray, sec: np.ndarray) -> np.ndarray:
        """Floor he could not be on at the last step (`since`) is reached no earlier than then: a corridor watched
        until a moment ago is entered from that moment on, not from when he could first have stood at its door; floor
        he could already be on keeps its time."""
        src, dst, _ = self.m.edges
        open_ = (self.arrive > since)[dst] & ~blocked[dst]   # only floor he could not be on yet is reached now
        # a pass only needs the edges out of areas the last pass moved (the rest cannot improve): the same fixpoint
        # as passing every edge each time, without re-reading the whole mesh
        act = np.flatnonzero(open_ & (self.arrive[src] <= t))
        while act.size:
            reach = np.maximum(self.arrive[src[act]] + sec[act], since)
            to = dst[act]
            new = (reach < self.arrive[to]) & (reach <= t)
            if not new.any():
                break
            np.minimum.at(self.arrive, to[new], reach[new])
            act = _out_edges(src, len(self.arrive), np.unique(to[new]))
            act = act[open_[act]]
        return self.possible(t)

    def cue(self, t: float, area: int, w: float) -> None:
        self.arrive[area] = min(self.arrive[area], t)        # from where he could not be: pull the wave to it
        self.cues.append((t, area, w))

    def density(self, t: float) -> np.ndarray:
        """(A,) likelihood over nav areas: even over where he could be, each cue's reach mixed in by its weight."""
        return self._mixed(t)[0]

    def _mixed(self, t: float) -> tuple[np.ndarray, np.ndarray, float]:
        """(the likelihood, the same before the cues, the share of that kept after them): the likelihood is
        keep * before + the cues' part, which lets the scouted belief reweigh `before` alone (scouted_belief)."""
        could = self.possible(t)
        if self.dead or not could.any():
            zero = np.zeros(len(self.arrive))
            return zero, zero, 0.0
        p = self.m.size * could
        if config.FOG_AGE_TABLE:
            p = p * self._age(t, could)
        p /= p.sum()
        before, keep = p, 1.0
        live = []
        for tc, a, w in self.cues:
            reach = could & (tc + self.m.dist[a] / config.FOG_RUN_SPEED_U <= t)
            if not reach.any() or reach.sum() == could.sum():
                continue        # spread over all he could be on: it says nothing more, and is dropped
            u = self.m.size * reach
            p = (1.0 - w) * p + w * u / u.sum()
            keep *= 1.0 - w
            live.append((tc, a, w))
        self.cues = live
        return p, before, keep

    def _age(self, t: float, could: np.ndarray) -> np.ndarray:
        """(A,) weight per area from how long it has been reachable, as a share of the time since the wave last
        started (FOG_AGE_TABLE, by FOG_AGE_BANDS of that time): players are rarely on the wave's edge, where only a
        full sprint gets them."""
        start = float(self.arrive[could].min())
        span = max(t - start, 1e-6)
        band = int(np.searchsorted(config.FOG_AGE_BANDS, span, side="right"))
        row = np.asarray(config.FOG_AGE_TABLE[band], dtype=float)
        share = np.clip((t - self.arrive) / span, 0.0, 1.0)
        w = row[np.minimum((share * len(row)).astype(int), len(row) - 1)]
        return np.where(could, w, 0.0)

    def regions(self, t: float) -> np.ndarray:
        return self.region_parts(t)[0]

    def region_parts(self, t: float) -> tuple[np.ndarray, np.ndarray, float]:
        """(R,) likelihood per region, (R + 1,) the same before the cues (last: floor outside every region), the
        share of it the cues kept."""
        d, before, keep = self._mixed(t)
        R = len(self.m.regions)
        col = np.where(self.m.area_region >= 0, self.m.area_region, R)
        inside = self.m.area_region >= 0
        return (np.bincount(self.m.area_region[inside], d[inside], minlength=R),
                np.bincount(col, before, minlength=R + 1), keep)


@dataclass
class RoundFog:
    round: int
    regions: list[str]
    slots: list[str]
    times: np.ndarray           # (k,) every FOG_STEP_SEC
    belief: np.ndarray          # (k, P, R) the likelihood the OTHER side gives player p being in region r (0 when dead)
    truth: np.ndarray           # (k, P) the region column player p is really in (-1: none, or dead)
    utility: list[dict]         # enemy grenades: type, slot, side, t_throw, t_land, known_t, how
    weapons: list = field(default_factory=list)   # (t, slot, weapon, how): the other side learned his weapon then
                                                  # ("seen": he was in sight holding it; "killfeed": he killed with it)
    econ: dict = field(default_factory=dict)      # side -> its loss level and bonus_if_lost: public (the round results)
    before: np.ndarray | None = None    # (k, P, R + 1) belief before the sound and killfeed cues (last: outside every region)
    keep: np.ndarray | None = None      # (k, P) share of `before` the cues kept: belief = keep * before[..., :R] + cues
    seen: np.ndarray | None = None      # (k, P) the other side saw him at that step (truth is then what it saw)
    belief_scouted: np.ndarray | None = None   # (k, P, R) the fog plus what scouting him says (with_scouting), or None


def round_sounds(bundle, rnd: int, times: np.ndarray, slots: list[str], c: dict) -> list[tuple[float, int, str]]:
    """(t, player, kind) of every sound a player made: shots (the events), footsteps (one every FOG_CUE_EVERY_SEC:
    the demo's own player_sound steps when it has them, else guessed from running speed), grenade throws."""
    idx = {s: i for i, s in enumerate(slots)}
    out = [(float(x["t"]), idx[x["slot"]], "shot") for x in bundle.events.get("shots", [])
           if x.get("round") == rnd and x.get("slot") in idx]
    out += [(float(u["throw"]["t"]), idx[u["slot"]], "throw") for u in bundle.utils
            if u.get("round") == rnd and u.get("slot") in idx and u.get("throw")]
    real = [s for s in bundle.events.get("sounds", []) if s.get("round") == rnd and s.get("step") and s.get("slot") in idx]
    if real:                     # the demo's own footsteps (player_sound), not guessed from speed
        last: dict[int, float] = {}
        for s in sorted(real, key=lambda s: s["t"]):
            p = idx[s["slot"]]
            if s["t"] - last.get(p, -np.inf) >= config.FOG_CUE_EVERY_SEC:
                out.append((float(s["t"]), p, "step"))
                last[p] = s["t"]
        return sorted(out)
    alive = np.nan_to_num(c["is_alive"].astype(float)) > 0
    running = alive & (np.nan_to_num(c["speed"].astype(float)) > config.CONTROL_STEP_SPEED_U)
    for p in range(len(slots)):
        last = -np.inf
        for i in np.flatnonzero(running[:, p]):
            if times[i] - last >= config.FOG_CUE_EVERY_SEC:
                out.append((float(times[i]), p, "step"))
                last = times[i]
    return sorted(out)


def heard_by(kind: str, src: np.ndarray, ears: np.ndarray, shots_near: np.ndarray) -> float:
    """The cue's weight for a side whose living players stand at `ears` (0: nobody heard it)."""
    if not len(ears):
        return 0.0
    d = np.linalg.norm(ears - src, axis=1)
    heard = d <= config.FOG_SOUND_RANGE_U[kind]
    if not heard.any():
        return 0.0
    w = config.FOG_SOUND_W[kind]
    if kind == "step" and shots_near[heard].all():
        w *= config.FOG_CHAOS_W                     # every ear that heard him had a gun going off near it
    return w


def _grenades(bundle, rc: RoundControl, rnd: int, times: np.ndarray, slots: list[str], pos: np.ndarray,
              alive: np.ndarray) -> list[dict]:
    """Every grenade of the round with, for the side it is thrown at, when and how that side first knows of it: the
    throw heard, its flight over that side's ground, or its landing."""
    out = []
    sr = load_subregion_map(bundle.map_name)
    names = config.CONTROL_LABELS
    for u in bundle.utils:
        if u.get("round") != rnd or u.get("side") not in SIDES or not u.get("throw"):
            continue
        enemy = SIDES[1 - SIDES.index(u["side"])]
        mine = (enemy, f"{enemy} ground")
        cands = [(float(u["t"]), "landed")]
        t0 = float(u["throw"]["t"])
        i = int(np.clip(np.searchsorted(times, t0, side="right") - 1, 0, len(times) - 1))
        ears = pos[i][alive[i] & np.array([s.startswith(enemy) for s in slots]) & np.isfinite(pos[i]).all(axis=1)]
        if u["throw"].get("world") and heard_by("throw", np.asarray(u["throw"]["world"], dtype=float), ears,
                                                 np.zeros(len(ears), dtype=bool)) > 0:
            cands.append((t0, "throw heard"))
        track = u.get("bounces") or []
        if sr is not None and track and rc.regions:
            pts = np.array([pixel_to_game(bundle.map_name, b["x"], b["y"]) for b in track])
            over = sr.find_subregions_vectorized(pts[:, 0], pts[:, 1])
            for b, region in zip(track, over):
                if region not in rc.regions:
                    continue
                j = int(np.clip(np.searchsorted(rc.times, b["t"], side="right") - 1, 0, len(rc.times) - 1))
                if names[rc.label[j, rc.regions.index(region)]] in mine:
                    cands.append((float(b["t"]), f"flew over {region}"))
                    break
        out.append({"type": u["type"], "slot": u["slot"], "side": u["side"], "t_throw": float(u["throw"]["t"]),
                    "t_land": float(u["t"]), "known": min(cands), "throw_world": u["throw"].get("world"),
                    "over": next(((t, how[len("flew over "):]) for t, how in cands if how.startswith("flew over ")), None)})
    return out


def round_fog(bundle, rnd: int, rc: RoundControl) -> RoundFog | None:
    """Both sides' knowledge over round `rnd` (`rc`: its area control, for sight and who holds what)."""
    m = fog_map(bundle.map_name)
    if m is None or not len(rc.times):
        return None
    times, slots, c = round_frames(bundle.mv[bundle.mv["round"] == rnd])
    pos = np.stack([c["X"], c["Y"], c["Z"]], axis=-1).astype(float)          # (k, P, 3)
    alive = np.nan_to_num(c["is_alive"].astype(float)) > 0
    side = np.array([SIDES.index("T") if s.startswith("T") else SIDES.index("CT") for s in slots])
    seen_col = {sl: i for i, sl in enumerate(rc.slots)}      # control's player order
    grenades = _grenades(bundle, rc, rnd, times, slots, pos, alive)
    kills = [k for k in bundle.kills if k.get("round") == rnd]
    sounds = round_sounds(bundle, rnd, times, slots, c)
    shot_t = np.array([(t, p) for t, p, kind in sounds if kind == "shot"]).reshape(-1, 2)
    steps = np.arange(times[0], times[-1] + 1e-9, config.FOG_STEP_SEC)
    P, R = len(slots), len(m.regions)
    tracks = [_Track.at(m, float(times[0]), nav_area(m, pos[0, p])) for p in range(P)]
    belief = np.zeros((len(steps), P, R), dtype=np.float32)
    before = np.zeros((len(steps), P, R + 1), dtype=np.float32)
    keep = np.zeros((len(steps), P), dtype=np.float32)
    seen = np.zeros((len(steps), P), dtype=bool)
    truth = np.full((len(steps), P), -1, dtype=np.int32)
    weapons = [(float(k["t"]), k["attacker"], weapon_name(str(k.get("weapon", ""))), "killfeed") for k in kills
               if k.get("attacker") in slots and k.get("weapon")]
    last_weapon: dict[int, str] = {}
    si = ki = 0
    for n, t in enumerate(steps):
        i = int(np.clip(np.searchsorted(times, t, side="right") - 1, 0, len(times) - 1))
        j = int(np.clip(np.searchsorted(rc.times, t, side="right") - 1, 0, len(rc.times) - 1))
        while ki < len(kills) and kills[ki]["t"] <= t:
            _kill(m, kills[ki], slots, tracks, pos[i], t)
            ki += 1
        while si < len(sounds) and sounds[si][0] <= t:
            _sound(m, sounds[si], pos[i], alive[i], side, tracks, shot_t)
            si += 1
        watched = [np.unpackbits(rc.area_seen[j, s], count=len(m.size)).astype(bool)
                   | _near(m, pos[i], alive[i], side == s, config.FOG_PRESENCE_U) for s in (0, 1)]
        quiet = [_near(m, pos[i], alive[i], side == s, config.FOG_SOUND_RANGE_U["step"]) for s in (0, 1)]
        for p in range(P):
            tr, s = tracks[p], 1 - side[p]
            if tr.dead:
                continue
            q = seen_col.get(slots[p], -1)
            if q >= 0 and rc.spots[j, s, q] and alive[i, p]:
                tr.seen(float(t), nav_area(m, pos[i, p]))
                held = c["active_weapon_name"][i, p]
                if isinstance(held, str) and held and last_weapon.get(p) != held:
                    weapons.append((float(t), slots[p], held, "seen"))
                    last_weapon[p] = held
            else:
                tr.step(float(t), watched[s], quiet[s])
            belief[n, p], before[n, p], keep[n, p] = tr.region_parts(float(t))
            seen[n, p] = tr.pinned == t
            if alive[i, p]:
                truth[n, p] = m.area_region[nav_area(m, pos[i, p])]
    return RoundFog(rnd, m.regions, slots, steps, belief, truth, grenades, sorted(weapons), _econ(bundle, rnd),
                    before, keep, seen)


def _norm(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())


_DISPLAY = {_norm(n): n for n in config.WEAPON_SHORT if any(ch.isupper() for ch in n)}


def weapon_name(event_weapon: str) -> str:
    """The display name ("AK-47") of a kill-feed weapon id ("ak47", "m4a1_silencer"); the id itself when unknown."""
    w = event_weapon.replace("weapon_", "")
    key = config.WEAPON_EVENT_ALIASES.get(w, _norm(w))
    return _DISPLAY.get(key, w)


def _econ(bundle, rnd: int) -> dict:
    """Each side's loss level and its players' bonus if it loses this round: what anyone can work out from the round
    results (money itself is not public)."""
    meta = getattr(bundle, "meta", None)
    if meta is None or "loss_level_T" not in meta.columns:
        return {}
    row = meta[meta["round"] == rnd]
    if row.empty:
        return {}
    r = row.iloc[0]
    return {sd: {"loss_level": int(r[f"loss_level_{sd}"]), "bonus_if_lost": int(r[f"bonus_if_lost_{sd}"])}
            for sd in SIDES}


def _near(m: _Map, pos: np.ndarray, alive: np.ndarray, mine: np.ndarray, radius: float) -> np.ndarray:
    """(A,) floor within `radius` of a living player of the side."""
    ok = alive & mine & np.isfinite(pos).all(axis=1)
    out = np.zeros(len(m.size), dtype=bool)
    for q in np.flatnonzero(ok):
        out[m.table.tree.query_ball_point(pos[q], radius)] = True
    return out


def _kill(m: _Map, k: dict, slots: list[str], tracks: list[_Track], pos: np.ndarray, t: float) -> None:
    """The killfeed: the victim is gone for good; his killer is placed (the victim saw him) for the victim's side."""
    if k.get("victim") in slots:
        tracks[slots.index(k["victim"])].dead = True
    a = k.get("attacker")
    if a in slots and k.get("attacker_side") != k.get("victim_side") and not tracks[slots.index(a)].dead:
        tracks[slots.index(a)].cue(t, nav_area(m, pos[slots.index(a)]), config.FOG_SOUND_W["killer"])


def _sound(m: _Map, snd: tuple, pos: np.ndarray, alive: np.ndarray, side: np.ndarray, tracks: list[_Track],
           shot_t: np.ndarray) -> None:
    """One sound, for the side that did not make it: weighted by who heard it, shared among the enemies who could
    have made it by how likely each is there."""
    t, src, kind = snd
    s = 1 - side[src]
    ears_at = np.flatnonzero(alive & (side == s) & np.isfinite(pos).all(axis=1))
    recent = shot_t[(np.abs(shot_t[:, 0] - t) <= config.FOG_CHAOS_SEC) & (shot_t[:, 1] != src), 1].astype(int)
    guns = pos[recent][np.isfinite(pos[recent]).all(axis=1)]
    near = np.array([len(guns) > 0 and np.linalg.norm(guns - pos[e], axis=1).min() <= config.FOG_CHAOS_RADIUS_U
                     for e in ears_at], dtype=bool)
    w = heard_by(kind, pos[src], pos[ears_at], near)
    if w <= 0 or not np.isfinite(pos[src]).all():
        return
    area = nav_area(m, pos[src])
    cands = [q for q in np.flatnonzero(side == side[src]) if not tracks[q].dead]
    if not cands:
        return
    like = np.array([tracks[q].density(t)[area] for q in cands])
    if like.sum() <= 0:          # nobody could be there: the wave of the one who could get there soonest is pulled
        soonest = [np.min(tracks[q].arrive + m.dist[:, area] / config.FOG_RUN_SPEED_U, initial=np.inf) for q in cands]
        q = cands[int(np.argmin(soonest))]
        tracks[q].cue(t, area, w)
        return
    for q, share in zip(cands, like / like.sum()):
        if share > 0:
            tracks[q].cue(t, area, w * float(share))


# ── the scouted fog: a second belief beside the fog, never in it ─────────────

@dataclass(frozen=True)
class Scouted:
    """One player on one side as scouting knows him, from his rounds in OTHER demos: where he was in each round, per
    FOG_SCOUT_BIN_SEC of round time, and in which rounds he played the AWP (FOG_SCOUT_ROLE_WEAPONS)."""
    occ: np.ndarray     # (K, bins, R) his living samples per time bin and region, per past round
    awp: np.ndarray     # (K,) he held the AWP for at least FOG_SCOUT_ROLE_SEC that round


def scout_book(bundles: list, map_name: str) -> dict[tuple[str, str], Scouted]:
    """(player name, side) -> Scouted over these demos. Pass the OTHER demos of the one being read: a demo never
    scouts itself."""
    m, sr = fog_map(map_name), load_subregion_map(map_name)
    if m is None or sr is None:
        return {}
    col = {n: i for i, n in enumerate(m.regions)}
    bins = int(np.ceil(config.GAME_ROUND_TIME_SEC / config.FOG_SCOUT_BIN_SEC)) + 1
    rounds: dict[tuple[str, str], list] = {}
    for b in bundles:
        mv = b.mv[b.mv["is_alive"].astype(bool) & (b.mv["second_in_round"] >= 0)]
        names = sr.find_subregions_vectorized(mv["X"].to_numpy(float), mv["Y"].to_numpy(float), mv["Z"].to_numpy(float))
        r = np.array([col.get(str(n), -1) for n in names], dtype=int)
        sec = mv["second_in_round"].to_numpy(float)
        k = np.minimum((sec // config.FOG_SCOUT_BIN_SEC).astype(int), bins - 1)
        role = mv["active_weapon_name"].isin(config.FOG_SCOUT_ROLE_WEAPONS).to_numpy()
        for (name, side, _), idx in mv.groupby(["name", "side", "round"]).indices.items():
            occ = np.zeros((bins, len(m.regions)), dtype=np.float32)
            ok = idx[r[idx] >= 0]
            np.add.at(occ, (k[ok], r[ok]), 1.0)
            held = len(np.unique(np.floor(sec[idx][role[idx]])))           # whole seconds with the AWP in hand
            rounds.setdefault((str(name), str(side)), []).append((occ, held >= config.FOG_SCOUT_ROLE_SEC))
    return {key: Scouted(np.stack([o for o, _ in v]), np.array([a for _, a in v])) for key, v in rounds.items()}


def with_scouting(bundle, fogs: dict[int, RoundFog], others: list) -> dict[int, RoundFog]:
    """Fill each round's `belief_scouted` from the `others` demos (the bundle itself is left out); `belief` stays the
    fog, what the side perceived."""
    book = scout_book([o for o in others if o is not bundle], bundle.map_name)
    for rnd, rf in fogs.items():
        rows = bundle.mv[bundle.mv["round"] == rnd].drop_duplicates("slot").set_index("slot")
        who = [book.get((str(rows.at[sl, "name"]), str(rows.at[sl, "side"]))) if sl in rows.index else None
               for sl in rf.slots]
        rf.belief_scouted = scouted_belief(rf, who)
    return fogs


def scouted_belief(rf: RoundFog, scouted: list[Scouted | None]) -> np.ndarray:
    """(k, P, R) the fog plus scouting. Per player with a scouted past (`scouted[p]`; None keeps the fog): where he
    usually is at this round time reweighs the likelihood before the cues by 1 - w + w * R * share (FOG_SCOUT_W,
    floored at FOG_SCOUT_FLOOR). His role this round is not known, so the share is a mix of his past rounds, each by how
    well it matches what the side saw of him so far (_route) and whether it saw him with the AWP (_role). It only
    reweighs: a region the fog allows keeps a likelihood > 0, one it rules out stays at 0, the total is the fog's."""
    out = rf.belief.astype(np.float32, copy=True)
    if rf.before is None or config.FOG_SCOUT_W <= 0:
        return out
    R = len(rf.regions)
    for p, sc in enumerate(scouted):
        if sc is None or not len(sc.occ):
            continue
        h = 1.0 - config.FOG_SCOUT_W + config.FOG_SCOUT_W * R * _share(rf, p, sc)
        out[:, p] = _reweigh(rf.belief[:, p], rf.before[:, p], rf.keep[:, p], np.maximum(h, config.FOG_SCOUT_FLOOR))
    return out


def _share(rf: RoundFog, p: int, sc: Scouted) -> np.ndarray:
    """(k, R) where scouting expects him at each step: his past rounds' regions at this round time (each round
    smoothed toward all of them by FOG_SCOUT_ROUND_SMOOTH samples, those by FOG_SCOUT_SMOOTH toward even), mixed by
    how well each past round matches this one so far."""
    R = len(rf.regions)
    bins = np.minimum((rf.times // config.FOG_SCOUT_BIN_SEC).astype(int), sc.occ.shape[1] - 1)
    pooled = sc.occ.sum(axis=0) + config.FOG_SCOUT_SMOOTH / R
    pooled /= pooled.sum(axis=1, keepdims=True)
    a = config.FOG_SCOUT_ROUND_SMOOTH
    each = (sc.occ + a * pooled) / (sc.occ.sum(axis=2, keepdims=True) + a)          # (K, bins, R)
    logit = _route(rf, p, each, bins) + _role(rf, p, sc.awp)
    mix = np.exp(logit - logit.max(axis=1, keepdims=True))
    mix /= mix.sum(axis=1, keepdims=True)
    return np.einsum("nk,knr->nr", mix, each[:, bins, :])


def _route(rf: RoundFog, p: int, each: np.ndarray, bins: np.ndarray) -> np.ndarray:
    """(k, K) log-likelihood, tempered by FOG_SCOUT_ROUTE_TAU, of where the side saw him this round (at most once per
    FOG_SCOUT_ROUTE_EVERY_SEC) under each past round: which of his usual rounds, which role, this one looks like."""
    upd = np.zeros((len(rf.times), len(each)))
    if config.FOG_SCOUT_ROUTE_TAU <= 0 or rf.seen is None:
        return upd
    last = -np.inf
    for n in np.flatnonzero(rf.seen[:, p] & (rf.truth[:, p] >= 0)):     # seen: truth is what the side saw
        if rf.times[n] - last >= config.FOG_SCOUT_ROUTE_EVERY_SEC:
            upd[n] = np.log(each[:, bins[n], rf.truth[n, p]])
            last = rf.times[n]
    return config.FOG_SCOUT_ROUTE_TAU * np.cumsum(upd, axis=0)


def _role(rf: RoundFog, p: int, awp: np.ndarray) -> np.ndarray:
    """(k, K) log weight of each past round from his weapon as the side last learned it (seen or kill feed): while
    that is the AWP, his AWP rounds weigh FOG_SCOUT_ROLE_W times more. Before that his role is open."""
    known = np.zeros(len(rf.times))
    for t, slot, weapon, _ in rf.weapons:                # oldest first: the latest wins
        if slot == rf.slots[p]:
            known[rf.times >= t] = float(weapon in config.FOG_SCOUT_ROLE_WEAPONS)
    return np.outer(known, np.where(awp, np.log(config.FOG_SCOUT_ROLE_W), 0.0))


def _reweigh(belief: np.ndarray, before: np.ndarray, keep: np.ndarray, h: np.ndarray) -> np.ndarray:
    """(k, R) the fog's likelihood with its pre-cue part reweighed by h (k, R) per region; the cues' part, the floor
    outside every region, which regions are possible and the total are the fog's."""
    b = before.astype(np.float64)
    cues = belief - keep[:, None] * b[:, :-1]
    hb = b[:, :-1] * h
    total = hb.sum(axis=1, keepdims=True) + b[:, -1:]
    s = keep[:, None] * hb / np.where(total > 0, total, 1.0) + np.maximum(cues, 0.0)
    s = np.where(belief > 0, np.maximum(s, 1e-12), 0.0)
    norm = s.sum(axis=1, keepdims=True)
    return s * belief.sum(axis=1, keepdims=True) / np.where(norm > 0, norm, 1.0)


# ── a whole demo, cached ─────────────────────────────────────────────────────

def _fog_key(bundle) -> str:
    tools = control_tools(bundle.map_name)
    knobs = sorted((k, repr(v)) for k, v in vars(config).items()
                   if k.startswith(("FOG_", "WALK_")) and not k.startswith("FOG_SCOUT_"))   # scouting comes after
    raw = repr((_FOG_VERSION, control_key(bundle, tools), knobs, config.CONTROL_STEP_SPEED_U))
    return hashlib.md5(raw.encode()).hexdigest()[:12]


_ARRAYS = ("times", "belief", "truth", "before", "keep", "seen")


def demo_fog(bundle, rounds: list[int] | None = None) -> dict[int, RoundFog]:
    """RoundFog per round of the bundle, computed once per demo and settings (after its area control), then read
    from output/.cache like area control."""
    if fog_map(bundle.map_name) is None:
        return {}
    ctl = demo_control(bundle, rounds)
    path = CACHE_DIR / f"fog_{_fog_key(bundle)}.npz"
    out = _read(path, ctl)
    missing = [r for r in ctl if r not in out]
    for r in missing:
        print(f"[fog] round {r}, once per demo")
        rf = round_fog(bundle, r, ctl[r])
        if rf is not None:
            out[r] = rf
    if missing:
        out = {**_read(path, ctl), **out}           # another process may have added rounds meanwhile
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.stem}.{os.getpid()}.tmp.npz")
        np.savez_compressed(tmp, **{f"{a}_{r}": getattr(rf, a) for r, rf in out.items() for a in _ARRAYS},
                            **{f"slots_{r}": np.array(rf.slots) for r, rf in out.items()},
                            **{f"utility_{r}": np.array(repr(rf.utility)) for r, rf in out.items()},
                            **{f"weapons_{r}": np.array(repr(rf.weapons)) for r, rf in out.items()},
                            **{f"econ_{r}": np.array(repr(rf.econ)) for r, rf in out.items()})
        os.replace(tmp, path)
    return {r: out[r] for r in ctl if r in out}


def _read(path: Path, ctl: dict[int, RoundControl]) -> dict[int, RoundFog]:
    if not path.exists() or not ctl:
        return {}
    import ast
    regions = next(iter(ctl.values())).regions
    try:
        with np.load(path, allow_pickle=False) as z:
            rounds = {int(k.split("_")[1]) for k in z.files if k.startswith("slots_")}
            return {r: RoundFog(r, regions, list(z[f"slots_{r}"]), z[f"times_{r}"], z[f"belief_{r}"], z[f"truth_{r}"],
                                ast.literal_eval(str(z[f"utility_{r}"])), ast.literal_eval(str(z[f"weapons_{r}"])),
                                ast.literal_eval(str(z[f"econ_{r}"])), z[f"before_{r}"], z[f"keep_{r}"], z[f"seen_{r}"])
                    for r in rounds}
    except (OSError, ValueError, KeyError, SyntaxError):
        return {}


# ── what a side knows at one moment (the validation's three questions) ───────

def answers(rf: RoundFog, t: float, side: str) -> dict:
    """What `side` knows at round second `t`: per living enemy the regions he could be in (likelihood > 0, most
    likely first), the regions surely free of every enemy, the enemy grenades it knows are in the air, each enemy's
    last known weapon (seen or from the kill feed, with when) and the enemy side's public economy."""
    n = int(np.clip(np.searchsorted(rf.times, t, side="right") - 1, 0, len(rf.times) - 1))
    s = SIDES.index(side)
    enemies = [p for p, sl in enumerate(rf.slots) if (sl.startswith("T") != (side == "T")) and rf.belief[n, p].sum() > 0]
    could = {rf.slots[p]: sorted(((rf.regions[r], round(float(rf.belief[n, p, r]), 3))
                                  for r in np.flatnonzero(rf.belief[n, p] > 0)), key=lambda x: -x[1]) for p in enemies}
    occupied = rf.belief[n, enemies].sum(axis=0) > 0 if enemies else np.zeros(len(rf.regions), dtype=bool)
    flying = [g for g in rf.utility if g["side"] != SIDES[s] and g["known"][0] <= t < g["t_land"]]
    return {"t": float(rf.times[n]), "side": side, "could_be": could,
            "empty": [rf.regions[r] for r in np.flatnonzero(~occupied)],
            "utility": [{"type": g["type"], "slot": g["slot"], "how": g["known"][1]} for g in flying],
            "truth": {rf.slots[p]: (rf.regions[rf.truth[n, p]] if rf.truth[n, p] >= 0 else None) for p in enemies},
            "weapons": _known_weapons(rf, t, side), "econ": rf.econ.get("CT" if side == "T" else "T", {})}


def _known_weapons(rf: RoundFog, t: float, side: str) -> dict[str, dict]:
    """Enemy slot -> {weapon, t, how}: the latest thing `side` learned about his weapon by round second t."""
    out = {}
    for te, slot, weapon, how in rf.weapons:
        if te <= t and slot.startswith("T") != (side == "T"):
            out[slot] = {"weapon": weapon, "t": te, "how": how}
    return out
