"""Area control: at every sample of a round, who holds each area of the map, and why.

Three things per floor point (src/data/visibility.py), then one label per area (config.CONTROL_LABELS):
  fire     who can shoot into it now. Per living player: the sightline from his eye (traced on the collision mesh),
           cut by every smoke that is up; his gun's range (CONTROL_WEAPON_RANGE_U; a knife or grenade in hand counts
           his last gun at CONTROL_SWITCH_W); facing (full inside CONTROL_FOV_DEG of where he looks, falling to
           CONTROL_TURN_W behind him); running (CONTROL_RUN_W); nothing while flashed (the first CONTROL_BLIND_SHARE of
           the blind). A side's threat on a point is
           the chance at least one of them covers it: 1 - prod(1 - w).
  ground   who can get there first, walking the nav mesh at running speed from where each player stands. A side
           cannot walk through floor the other side holds (a player of theirs in it, or their threat at
           CONTROL_BLOCK or more) nor through fire: an empty site whose every way in is held is the holder's ground,
           because nobody can arrive without a fight.
  known    what each side has seen: a point a living, unflashed player looked at (inside his view, sightline clear of
           smoke) within CONTROL_SEEN_SEC.
Labels: fire (a molotov over CONTROL_DENY_SHARE of the floor) > contested (both sides hold it) > T / CT (a player in
it, or the side's mean threat over it reaches CONTROL_HELD) > T ground / CT ground (CONTROL_TERRITORY_SHARE of its
floor) > none. At the round's opening an area the engine still calls none keeps its region-editor side's ground
(affinity; CONTROL_DEFAULT_SEC at most). `explain` gives the reasons behind one area at one moment: the same code as
the labels.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix, diags
from scipy.sparse.csgraph import dijkstra

from src import config
from src.data.nav_manager import NavManager
from src.data.view_geometry import CACHE_DIR, view_directions
from src.data.subregions import load_subregion_map
from src.data.visibility import VisGrid, clear_lines, vis_grid
from src.parsing.stamp import demo_stamp

SIDES = ("T", "CT")


@dataclass
class Snapshot:
    """One sample's inputs: every player of the round (dead ones too, `alive` says) and the utility that is up."""
    t: float
    slots: list[str]
    side: np.ndarray            # (P,) 0 = T, 1 = CT
    alive: np.ndarray           # (P,) bool
    pos: np.ndarray             # (P, 3) feet
    yaw: np.ndarray             # (P,) degrees
    pitch: np.ndarray           # (P,) degrees, positive = looking down (Source)
    speed: np.ndarray           # (P,) units per second
    duck: np.ndarray            # (P,) bool
    gun: list[str | None]       # (P,) weapon kind he can shoot with now or after a switch, None = nothing
    gun_w: np.ndarray           # (P,) 1 = in hand, CONTROL_SWITCH_W = after a switch, 0 = no gun
    blind: np.ndarray           # (P,) bool: flashed now
    shot: np.ndarray            # (P,) bool: fired within CONTROL_SHOT_SEC
    smokes: np.ndarray          # (s, 3) centres of the smokes that are up
    fires: np.ndarray           # (f, 3) molotovs burning


@dataclass
class State:
    """What the engine derived at one sample, per floor point (shared by the labels and `explain`)."""
    point: np.ndarray           # (P,) each player's floor point
    per_player: np.ndarray      # (P, n) each player's threat on each point
    threat: np.ndarray          # (2, n) per side
    burning: np.ndarray         # (n,) bool
    arrive: np.ndarray          # (2, n) seconds to get there (inf = no way in without a fight)
    ground: np.ndarray          # (2, n) bool
    seen: np.ndarray            # (2, n) bool: seen or heard at this sample
    sight: np.ndarray           # (2, n) bool: seen only (inside a living, unflashed player's view, line clear)


@dataclass
class RoundControl:
    round: int
    regions: list[str]
    slots: list[str]
    times: np.ndarray           # (k,)
    label: np.ndarray           # (k, R) int8 index into config.CONTROL_LABELS, after memory and smoothing (`_settle`)
    fire: np.ndarray            # (k, 2, R) mean threat per side
    ground: np.ndarray          # (k, 2, R) share of the floor that is the side's ground
    known: np.ndarray           # (k, 2, R) share of the floor the side saw within CONTROL_SEEN_SEC
    present: np.ndarray         # (k, 2, R) living players inside
    raw: np.ndarray             # (k, R) the label from each sample alone
    area_seen: np.ndarray       # (k, 2, ceil(A / 8)) packed bits: the side sees part of nav area a (sight only)
    spots: np.ndarray           # (k, 2, P) the side sees player p (his floor point is in a living player's view)


# ── inputs ───────────────────────────────────────────────────────────────────

def round_frames(mv: pd.DataFrame) -> tuple[np.ndarray, list[str], dict[str, np.ndarray]]:
    """(times, slots, column -> (k, P) array) from one round's movement rows, aligned on second_in_round."""
    mv = mv.dropna(subset=["slot"]).drop_duplicates(["second_in_round", "slot"])
    times = np.sort(mv["second_in_round"].unique())
    slots = sorted(mv["slot"].unique())
    cols = {}
    for c in ("X", "Y", "Z", "yaw", "pitch", "speed", "is_alive", "ducking", "active_weapon_name"):
        wide = mv.pivot(index="second_in_round", columns="slot", values=c)
        cols[c] = wide.reindex(index=times, columns=slots).ffill().to_numpy()
    return times, slots, cols


def _guns(weapons: np.ndarray, times: np.ndarray) -> tuple[list[list[str | None]], np.ndarray]:
    """Per sample and player: the gun kind he can shoot and its weight. With a knife, grenade or the bomb in hand it
    is his last gun at CONTROL_SWITCH_W; before he first draws one it is the first gun he draws this round (he
    bought it in the freeze time: the demo has no inventory, so the round shows it later), if he draws it within
    CONTROL_FIRST_GUN_SEC."""
    k, p = weapons.shape
    kind = np.array([[config.WEAPON_KIND.get(config.WEAPON_SHORT.get(str(x), str(x))) for x in row] for row in weapons],
                    dtype=object).reshape(k, p)
    fire = np.isin(kind, config.FIREARM_KINDS)
    first_gun_samples = int(np.searchsorted(times, config.CONTROL_FIRST_GUN_SEC, side="right"))
    kinds, w = [[None] * p for _ in range(k)], np.zeros((k, p))
    for j in range(p):
        drawn = np.nonzero(fire[:, j])[0]
        # a gun first drawn late was picked up, not bought: no gun before it
        last = kind[drawn[0], j] if len(drawn) and drawn[0] < first_gun_samples else None
        for i in range(k):
            if fire[i, j]:
                last, kinds[i][j], w[i, j] = kind[i, j], kind[i, j], 1.0
            elif last is not None:
                kinds[i][j], w[i, j] = last, config.CONTROL_SWITCH_W
    return kinds, w


def _utility(bundle, rnd: int) -> tuple[list[tuple[np.ndarray, float, float]], list[tuple[np.ndarray, float, float]]]:
    """(smokes, fires) of the round as (world centre, start, end); a smoke's centre sits CONTROL_SMOKE_LIFT_U up."""
    smokes, fires = [], []
    for u in bundle.utils:
        if u.get("round") != rnd or u.get("world") is None or u["type"] not in ("smoke", "molotov"):
            continue
        end = u.get("t_end") if u.get("t_end") is not None else u["t"] + config.GAME_LIFE_SEC[u["type"]]
        w = np.asarray(u["world"], dtype=float)
        if u["type"] == "smoke":
            smokes.append((w + [0.0, 0.0, config.CONTROL_SMOKE_LIFT_U], u["t"] + config.CONTROL_SMOKE_BLOOM_SEC, end))
        else:
            fires.append((w, u["t"], end))
    return smokes, fires


def snapshots(bundle, rnd: int) -> list[Snapshot]:
    """Every sample of round `rnd` as engine inputs."""
    mv = bundle.mv[bundle.mv["round"] == rnd]
    times, slots, c = round_frames(mv)
    kinds, gw = _guns(c["active_weapon_name"], times)
    smokes, fires = _utility(bundle, rnd)
    shots = [(x["slot"], x["t"]) for x in bundle.events.get("shots", []) if x.get("round") == rnd]
    blinds = [(b["victim"], b["t"], b["t"] + config.CONTROL_BLIND_SHARE * b["dur"])
              for b in bundle.events.get("blind", []) if b.get("round") == rnd]
    side = np.array([0 if s.startswith("T") else 1 for s in slots])
    out = []
    for i, t in enumerate(times):
        out.append(Snapshot(
            t=float(t), slots=slots, side=side, alive=np.nan_to_num(c["is_alive"][i].astype(float)) > 0,
            pos=np.column_stack([c["X"][i], c["Y"][i], c["Z"][i]]).astype(float),
            yaw=np.nan_to_num(c["yaw"][i].astype(float)), pitch=np.nan_to_num(c["pitch"][i].astype(float)),
            speed=np.nan_to_num(c["speed"][i].astype(float)), duck=np.nan_to_num(c["ducking"][i].astype(float)) > 0,
            gun=kinds[i], gun_w=gw[i],
            blind=np.array([any(v == s and a <= t < b for v, a, b in blinds) for s in slots]),
            shot=np.array([any(x == s and t - config.CONTROL_SHOT_SEC < a <= t for x, a in shots) for s in slots]),
            smokes=np.array([w for w, a, b in smokes if a <= t < b]).reshape(-1, 3),
            fires=np.array([w for w, a, b in fires if a <= t < b]).reshape(-1, 3)))
    return out


# ── the engine ───────────────────────────────────────────────────────────────

def _falloff(kind: str | None, dist: np.ndarray) -> np.ndarray:
    if kind is None:
        return np.zeros_like(dist)
    full, zero = config.CONTROL_WEAPON_RANGE_U[kind]
    return np.clip((zero - dist) / max(zero - full, 1e-6), 0.0, 1.0) if zero > full else (dist <= full).astype(float)


def _smoked(eye: np.ndarray, ends: np.ndarray, smokes: np.ndarray) -> np.ndarray:
    """(m,) bool: the segment from eye to each end passes within CONTROL_SMOKE_RADIUS_U of a smoke's centre."""
    out = np.zeros(len(ends), dtype=bool)
    d = ends - eye
    dd = np.maximum((d ** 2).sum(axis=1), 1e-9)
    for c in smokes:
        u = np.clip(((c - eye) * d).sum(axis=1) / dd, 0.0, 1.0)
        out |= np.linalg.norm(eye + u[:, None] * d - c, axis=1) < config.CONTROL_SMOKE_RADIUS_U
    return out


def _sight(g: VisGrid, snap: Snapshot, p: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(points he has a clear line to, smoke included; their distance; the angle off his view, degrees)."""
    eye = snap.pos[p] + [0.0, 0.0, config.GAME_EYE_HEIGHT_DUCK_U if snap.duck[p] else config.GAME_EYE_HEIGHT_U]
    idx = g.candidates(*snap.pos[p])
    open_ = np.zeros(len(idx), dtype=bool)
    for h in (config.GAME_EYE_HEIGHT_U, config.CONTROL_BODY_HEIGHT_U):
        todo = np.nonzero(~open_)[0]
        ends = g.pts[idx[todo]] + [0.0, 0.0, h]
        ok = clear_lines(g.map_name, np.repeat(eye[None], len(todo), axis=0), ends)
        if len(snap.smokes):        # the smoke is tested on the same line that is clear of walls
            ok &= ~_smoked(eye, ends, snap.smokes)
        open_[todo] = ok
    idx = idx[open_]
    body = g.pts[idx] + [0.0, 0.0, config.CONTROL_BODY_HEIGHT_U]
    d = body - eye
    dist = np.linalg.norm(d, axis=1)
    cos = (d @ view_directions(snap.yaw[p:p + 1], snap.pitch[p:p + 1])[0]) / np.maximum(dist, 1e-6)
    return idx, dist, np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))


def _threat_of(snap: Snapshot, p: int, dist: np.ndarray, angle: np.ndarray) -> np.ndarray:
    fov = config.CONTROL_FOV_DEG
    facing = np.where(angle <= fov, 1.0, 1.0 - (1.0 - config.CONTROL_TURN_W) * (angle - fov) / max(180.0 - fov, 1e-6))
    run = config.CONTROL_RUN_W if snap.speed[p] > config.CONTROL_RUN_SPEED_U else 1.0
    return _falloff(snap.gun[p], dist) * facing * run * snap.gun_w[p]


def _fire_and_sight(g: VisGrid, snap: Snapshot) -> tuple[np.ndarray, np.ndarray]:
    """(per-player threat (P, n), per-side seen-now (2, n))."""
    n, P = len(g.pts), len(snap.slots)
    per = np.zeros((P, n))
    seen = np.zeros((2, n), dtype=bool)
    for p in range(P):
        if not snap.alive[p] or snap.blind[p] or not np.isfinite(snap.pos[p]).all():
            continue
        idx, dist, angle = _sight(g, snap, p)
        per[p, idx] = _threat_of(snap, p, dist, angle)
        seen[snap.side[p], idx[angle <= config.CONTROL_FOV_DEG]] = True
    return per, seen


@dataclass(frozen=True)
class _Tools:
    """Per map, built once: the floor, the nav graph, and the area / region weighted means over points."""
    g: VisGrid
    graph: csr_matrix           # nav areas, edge weight = walking distance
    area_mean: csr_matrix       # (areas, n) weighted mean over an area's points
    region_mean: np.ndarray     # (R, n) weighted mean over a region's points


_TOOLS: dict[str, _Tools] = {}


def control_tools(map_name: str) -> _Tools | None:
    if map_name not in _TOOLS:
        g = vis_grid(map_name)
        if g is None:
            return None
        table = NavManager.area_table(map_name)
        n, a = len(g.pts), len(table.ids)
        am = csr_matrix((g.weight, (g.area_row, np.arange(n))), shape=(a, n))
        am = diags(1.0 / np.maximum(np.asarray(am.sum(axis=1)).ravel(), 1e-9)) @ am
        rm = np.zeros((len(g.regions), n))
        inside = g.region >= 0
        rm[g.region[inside], np.nonzero(inside)[0]] = g.weight[inside]
        rm /= np.maximum(rm.sum(axis=1, keepdims=True), 1e-9)
        _TOOLS[map_name] = _Tools(g, table.graph.tocsr(), am.tocsr(), rm)
    return _TOOLS[map_name]


def _burning(g: VisGrid, fires: np.ndarray) -> np.ndarray:
    out = np.zeros(len(g.pts), dtype=bool)
    for f in fires:
        out |= (np.hypot(*(g.pts[:, :2] - f[:2]).T) <= config.CONTROL_FIRE_RADIUS_U) & \
               (np.abs(g.pts[:, 2] - f[2]) <= config.CONTROL_FIRE_HEIGHT_U)
    return out


def _arrive(tools: _Tools, snap: Snapshot, point: np.ndarray, threat: np.ndarray, burning: np.ndarray) -> np.ndarray:
    """(2, n) seconds for each side to reach each point. Never through an area with an enemy in it, on fire, or
    under CONTROL_BLOCK enemy threat; an area under less threat is crossed (1 + CONTROL_CROSS_SLOW x threat) times
    slower (one rifle line slows a crossing, it does not wall it off)."""
    g = tools.g
    out = np.full((2, len(g.pts)), np.inf)
    area_burn = (tools.area_mean @ burning.astype(float)) >= config.CONTROL_DENY_SHARE
    for s in (0, 1):
        mine = snap.alive & (snap.side == s) & np.isfinite(snap.pos).all(axis=1)
        if not mine.any():
            continue
        theirs = snap.alive & (snap.side != s) & np.isfinite(snap.pos).all(axis=1)
        area_threat = tools.area_mean @ threat[1 - s]
        blocked = (area_threat >= config.CONTROL_BLOCK) | area_burn
        blocked[g.area_row[point[theirs]]] = True
        sources = np.unique(g.area_row[point[mine]])
        blocked[sources] = False
        graph = tools.graph.copy()
        graph.data = graph.data * (1.0 + config.CONTROL_CROSS_SLOW * area_threat[graph.indices])   # into each area
        graph = (graph @ diags((~blocked).astype(float))).tocsr()
        graph.eliminate_zeros()
        dist = dijkstra(graph, indices=sources, min_only=True)
        out[s] = dist[g.area_row] / config.GAME_RUN_SPEED_U
    return out


def _heard(g: VisGrid, snap: Snapshot) -> np.ndarray:
    """(2, n) bool: the floor around an enemy a side can hear now: his footsteps (running faster than
    CONTROL_STEP_SPEED_U) within CONTROL_STEP_HEAR_U of a living player of the side, his shots within
    CONTROL_SHOT_HEAR_U. A sound tells where, not what he holds."""
    out = np.zeros((2, len(g.pts)), dtype=bool)
    ok = snap.alive & np.isfinite(snap.pos).all(axis=1)
    for p in np.nonzero(ok & ((snap.speed > config.CONTROL_STEP_SPEED_U) | snap.shot))[0]:
        s = 1 - snap.side[p]
        ears = snap.pos[ok & (snap.side == s)]
        if not len(ears):
            continue
        reach = config.CONTROL_SHOT_HEAR_U if snap.shot[p] else config.CONTROL_STEP_HEAR_U
        if np.linalg.norm(ears - snap.pos[p], axis=1).min() <= reach:
            out[s] |= np.linalg.norm(g.pts - snap.pos[p], axis=1) <= config.CONTROL_HEARD_RADIUS_U
    return out


def state(tools: _Tools, snap: Snapshot) -> State:
    """The engine at one sample."""
    g = tools.g
    point = g.nearest(*np.nan_to_num(snap.pos).T)
    per, sight = _fire_and_sight(g, snap)
    seen = sight | _heard(g, snap)
    threat = np.stack([1.0 - np.prod(1.0 - per[snap.side == s], axis=0) for s in (0, 1)])
    burning = _burning(g, snap.fires)
    arrive = _arrive(tools, snap, point, threat, burning)
    m, soon = config.CONTROL_REACH_MARGIN_SEC, arrive <= config.CONTROL_GROUND_HORIZON_SEC
    ground = np.stack([soon[0] & (arrive[0] + m < arrive[1]), soon[1] & (arrive[1] + m < arrive[0])])
    return State(point, per, threat, burning, arrive, ground, seen, sight)


def _labels(fire: np.ndarray, present: np.ndarray, ground: np.ndarray, deny: np.ndarray) -> np.ndarray:
    """(R,) codes into config.CONTROL_LABELS from per-region (2, R) fire, presence and ground shares, (R,) fire."""
    code = {name: i for i, name in enumerate(config.CONTROL_LABELS)}
    held = (present > 0) | (fire >= config.CONTROL_HELD)
    out = np.full(fire.shape[1], code["none"], dtype=np.int8)
    share = config.CONTROL_TERRITORY_SHARE
    out[ground[1] >= share] = code["CT ground"]
    out[ground[0] >= share] = code["T ground"]
    out[held[1]] = code["CT"]
    out[held[0]] = code["T"]
    out[held[0] & held[1]] = code["contested"]
    out[deny >= config.CONTROL_DENY_SHARE] = code["fire"]
    return out


def _present(g: VisGrid, snap: Snapshot, point: np.ndarray) -> np.ndarray:
    out = np.zeros((2, len(g.regions)), dtype=np.int8)
    for p in np.nonzero(snap.alive & np.isfinite(snap.pos).all(axis=1))[0]:
        r = g.region[point[p]]
        if r >= 0:
            out[snap.side[p], r] += 1
    return out


def _smooth(lab: np.ndarray, times: np.ndarray) -> np.ndarray:
    """One region's labels with every run shorter than CONTROL_MIN_RUN_SEC given the label before it."""
    out = lab.copy()
    starts = np.r_[0, np.nonzero(np.diff(out))[0] + 1, len(times)]
    for a, b in zip(starts[1:-2], starts[2:-1]):
        if times[b] - times[a] < config.CONTROL_MIN_RUN_SEC:
            out[a:b] = out[a - 1]
    return out


def _settle(raw: np.ndarray, times: np.ndarray) -> np.ndarray:
    """(k, R) labels without flicker and with memory. Flicker first: a label lasting less than CONTROL_MIN_RUN_SEC
    keeps the one before it. Memory: an area a side held for CONTROL_MEMORY_SEED_SEC stays that side's ground for up
    to CONTROL_MEMORY_SEC (the T side's cleared areas behind them stay theirs), until it is contested, on fire, held by
    the other side, or the other side's ground (they get there first: a lurk or a flank)."""
    code = {n: i for i, n in enumerate(config.CONTROL_LABELS)}
    held = {code["T"]: code["T ground"], code["CT"]: code["CT ground"]}
    enemy_ground = {code["T ground"]: code["CT ground"], code["CT ground"]: code["T ground"]}
    reset = (code["contested"], code["fire"])
    out = np.empty_like(raw)
    for r in range(raw.shape[1]):
        lab = _smooth(raw[:, r], times)
        keep, since, run_start = None, -np.inf, None
        for i, c in enumerate(lab):
            run_start = i if i == 0 or c != lab[i - 1] else run_start
            if c in held:
                if keep is not None and held[c] != keep:
                    keep = None             # the other side holds it now, however briefly
                if times[i] - times[run_start] >= config.CONTROL_MEMORY_SEED_SEC:
                    keep, since = held[c], times[i]
            elif c in reset or (keep is not None and c == enemy_ground[keep]):
                keep = None
            elif keep is not None and times[i] - since <= config.CONTROL_MEMORY_SEC:
                lab[i] = keep
        out[:, r] = lab
    return out


def _defaults(map_name: str, regions: list[str]) -> np.ndarray:
    """Per region, the label it opens the round with: its side's ground from the region editor's affinity ('ct', 't'),
    -1 for the others (contested, unknown)."""
    sr = load_subregion_map(map_name)
    aff = {r.name: r.affinity.lower() for r in sr.all_regions} if sr else {}
    code = {"ct": config.CONTROL_LABELS.index("CT ground"), "t": config.CONTROL_LABELS.index("T ground")}
    return np.array([code.get(aff.get(n, ""), -1) for n in regions], dtype=np.int8)


def _opening(lab: np.ndarray, times: np.ndarray, defaults: np.ndarray) -> np.ndarray:
    """(k, R) labels with the round's opening filled in: in the first seconds nobody can reach the far side's areas
    within the ground horizon, so the engine alone calls both sites nobody's while every CT is on his way to them. For
    up to CONTROL_DEFAULT_SEC, an area the engine calls none keeps its default side's ground (`defaults`), until the
    other side first holds it, contests it or makes it its ground; from then on only the engine speaks."""
    out = lab.copy()
    names = config.CONTROL_LABELS
    none = names.index("none")
    for r in np.flatnonzero(defaults >= 0):
        side = "CT" if names[defaults[r]].startswith("CT") else "T"
        other = "T" if side == "CT" else "CT"
        lost = {names.index(other), names.index(f"{other} ground"), names.index("contested")}
        for i in range(len(times)):
            if times[i] > config.CONTROL_DEFAULT_SEC or lab[i, r] in lost:
                break
            if lab[i, r] == none:
                out[i, r] = defaults[r]
    return out


def _neighbours(map_name: str, regions: list[str]) -> list[list[int]]:
    """Per region, the indices of the regions it connects to (the region editor's connections, both directions)."""
    sr = load_subregion_map(map_name)
    if sr is None:
        return [[] for _ in regions]
    name_of = {r.id: r.name for r in sr.all_regions}
    col = {n: i for i, n in enumerate(regions)}
    out: list[set[int]] = [set() for _ in regions]
    for r in sr.all_regions:
        for c in r.connections:
            a, b = col.get(r.name), col.get(name_of.get(c, ""))
            if a is not None and b is not None and a != b:
                out[a].add(b)
                out[b].add(a)
    return [sorted(x) for x in out]


def _zones(map_name: str, regions: list[str]) -> list[list[int]]:
    """Groups of regions sharing the region editor's parent region (a site with its corners, a hall), two or more."""
    sr = load_subregion_map(map_name)
    if sr is None:
        return []
    col = {n: i for i, n in enumerate(regions)}
    groups: dict[str, list[int]] = {}
    for r in sr.all_regions:
        if r.parent_region and r.name in col:
            groups.setdefault(r.parent_region, []).append(col[r.name])
    return [sorted(g) for g in groups.values() if len(g) >= 2]


def _sealed(lab: np.ndarray, neighbours: list[list[int]], zones: list[list[int]] | None = None) -> np.ndarray:
    """(k, R) labels where an area nobody holds (none) whose every way in is one side's becomes that side's ground:
    its ways in carry only that side's labels (held or ground, at least CONTROL_SEAL_MIN_HELD held) or none, and not
    one is the other side's, contested or on fire. Aurelio's rule: with CTs on Outside A and Donut the empty A site is
    theirs, the Ts cannot teleport onto it. Read per region (its neighbours) and per zone (a parent region such as
    the A site with its corners: its regions' neighbours outside it), since on Ancient Bombsite A only touches
    Triple and Side A, parts of the site, so an empty site's own neighbours are empty too. One pass on the final
    labels (a sealed area does not seal the next one)."""
    if not config.CONTROL_SEALED:
        return lab
    names = config.CONTROL_LABELS
    none = names.index("none")
    out = lab.copy()
    groups = [([r], nb) for r, nb in enumerate(neighbours) if nb]
    for z in zones or []:
        inside = set(z)
        groups.append((z, sorted({n for r in z for n in neighbours[r] if n not in inside})))
    for side, other in (("CT", "T"), ("T", "CT")):
        held, ground = names.index(side), names.index(f"{side} ground")
        bad = [names.index(other), names.index(f"{other} ground"), names.index("contested"), names.index("fire")]
        for members, ways in groups:
            if not ways:
                continue
            around, own = lab[:, ways], lab[:, members]
            ok = (~np.isin(own, bad).any(axis=1) & (own == none).any(axis=1) & ~np.isin(around, bad).any(axis=1)
                  & ((around == held).sum(axis=1) >= config.CONTROL_SEAL_MIN_HELD))
            for r in members:
                out[ok & (out[:, r] == none), r] = ground
    return out


def round_control(bundle, rnd: int) -> RoundControl | None:
    """Labels and per-area values for every sample of round `rnd` (None when the map has no mesh)."""
    tools = control_tools(bundle.map_name)
    if tools is None:
        return None
    g, snaps = tools.g, snapshots(bundle, rnd)
    k, R = len(snaps), len(g.regions)
    label = np.zeros((k, R), dtype=np.int8)
    fire, ground, known = (np.zeros((k, 2, R), dtype=np.float32) for _ in range(3))
    present = np.zeros((k, 2, R), dtype=np.int8)
    area_seen = np.zeros((k, 2, (tools.area_mean.shape[0] + 7) // 8), dtype=np.uint8)
    spots = np.zeros((k, 2, len(snaps[0].slots) if snaps else 0), dtype=bool)
    last_seen = np.full((2, len(g.pts)), -np.inf)
    for i, snap in enumerate(snaps):
        st = state(tools, snap)
        last_seen[st.seen] = snap.t
        fire[i] = st.threat @ tools.region_mean.T
        ground[i] = st.ground.astype(float) @ tools.region_mean.T
        known[i] = ((snap.t - last_seen) <= config.CONTROL_SEEN_SEC).astype(float) @ tools.region_mean.T
        present[i] = _present(g, snap, st.point)
        area_seen[i] = np.packbits((tools.area_mean @ st.sight.T.astype(float)).T > 0, axis=-1)
        spots[i] = st.sight[:, st.point] & snap.alive & np.isfinite(snap.pos).all(axis=1)
        label[i] = _labels(fire[i], present[i], ground[i], tools.region_mean @ st.burning.astype(float))
    times = np.array([s.t for s in snaps])
    settled = _opening(_settle(label, times), times, _defaults(bundle.map_name, g.regions))
    settled = _sealed(settled, _neighbours(bundle.map_name, g.regions), _zones(bundle.map_name, g.regions))
    return RoundControl(rnd, g.regions, snaps[0].slots if snaps else [], times, settled, fire, ground, known, present,
                        label, area_seen, spots)



_ARRAYS = ("times", "label", "fire", "ground", "known", "present", "raw", "area_seen", "spots")


_ENGINE_VERSION = 8       # bump when the engine's rules change without a setting changing
# the replay and scouting settings (when a change is listed, the scouting moment, colours) do not touch the arrays
_DISPLAY_ONLY = {"CONTROL_LABELS", "CONTROL_COLORS", "CONTROL_KNOWN_SHARE", "CONTROL_CHANGE_MIN_SEC", "CONTROL_SCOUT_AT_SEC",
                 "CONTROL_CHECK_FROM_SEC", "CONTROL_CHECK_PER_ROUND", "CONTROL_CHECK_LAST_SEC", "CONTROL_CHECK_MIN_ROUND_SEC",
                 "CONTROL_CAUSE_AFTER_SEC"}


def control_key(bundle, tools: _Tools) -> str:
    """Demo file (name and content), the engine's version and CONTROL_* settings, the eye heights and run speed, and the map as the engine
    sees it (floor points, their regions and affinities, the sightlines, the nav graph): editing a region, the nav or
    the mesh recomputes; a display setting does not."""
    knobs = sorted((k, repr(v)) for k, v in vars(config).items() if k.startswith("CONTROL_") and k not in _DISPLAY_ONLY)
    g = tools.g
    geo = hashlib.md5(g.pts.tobytes() + g.region.tobytes() + repr(g.regions).encode() + np.packbits(g.sees).tobytes()
                      + tools.graph.indices.tobytes() + tools.graph.data.tobytes()).hexdigest()
    raw = repr((_ENGINE_VERSION, demo_stamp(bundle.demo_path), knobs, config.GAME_EYE_HEIGHT_U,
                config.GAME_EYE_HEIGHT_DUCK_U, config.GAME_RUN_SPEED_U, config.GAME_LIFE_SEC, geo,
                _defaults(bundle.map_name, g.regions).tobytes()))
    return hashlib.md5(raw.encode()).hexdigest()[:12]


def _read_cache(path: Path, regions: list[str]) -> dict[int, RoundControl]:
    if not path.exists():
        return {}
    try:
        with np.load(path, allow_pickle=False) as z:
            slots = {int(k.split("_")[1]): list(z[k]) for k in z.files if k.startswith("slots_")}
            return {r: RoundControl(r, regions, slots[r], *(z[f"{a}_{r}"] for a in _ARRAYS)) for r in slots}
    except (OSError, ValueError, KeyError):      # cut short by another process: computed again
        return {}


def demo_control(bundle, rounds: list[int] | None = None) -> dict[int, RoundControl]:
    """RoundControl per round of the bundle, computed once per demo and settings, then read from output/.cache. A
    bundle holding only some rounds adds them to the cache (merged with what is on disk when written, through a
    temporary file, so two processes on one demo never lose rounds); `rounds` filters the result."""
    tools = control_tools(bundle.map_name)
    if tools is None:
        return {}
    path = CACHE_DIR / f"control_{control_key(bundle, tools)}.npz"
    out = _read_cache(path, tools.g.regions)
    wanted = sorted(int(x) for x in bundle.mv["round"].unique() if rounds is None or int(x) in rounds)
    missing = [r for r in wanted if r not in out]
    for n, r in enumerate(missing, 1):
        print(f"[control] round {r} ({n} of {len(missing)}), once per demo", flush=True)
        rc = round_control(bundle, r)
        if rc is not None and len(rc.times):
            out[r] = rc
    if missing:
        out = {**_read_cache(path, tools.g.regions), **out}
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.stem}.{os.getpid()}.tmp.npz")
        np.savez_compressed(tmp, **{f"{a}_{r}": getattr(rc, a) for r, rc in out.items() for a in _ARRAYS},
                            **{f"slots_{r}": np.array(rc.slots) for r, rc in out.items()})
        os.replace(tmp, path)
    return {r: out[r] for r in wanted if r in out}


# ── why one area has its label at one moment ─────────────────────────────────

def _side_reasons(tools: _Tools, snap: Snapshot, st: State, r: int, s: int, names: dict[str, str]) -> dict:
    g, m = tools.g, tools.region_mean[r]
    inside = m > 0
    shooters = []
    for p in np.nonzero(snap.side == s)[0]:
        cover = st.per_player[p] * inside
        if cover.max(initial=0.0) <= 0:
            continue
        pts = np.nonzero(cover > 0)[0]
        shooters.append({"player": names.get(snap.slots[p], snap.slots[p]), "gun": snap.gun[p],
                         "covers": round(float(m[pts].sum()), 2), "threat": round(float(m @ st.per_player[p]), 2),
                         "dist": int(np.median(np.linalg.norm(g.pts[pts] - snap.pos[p], axis=1)))})
    here = [names.get(snap.slots[p], snap.slots[p]) for p in np.nonzero(snap.alive & (snap.side == s))[0]
            if g.region[st.point[p]] == r]
    arrive = st.arrive[s][inside]
    return {"present": here, "fire": round(float(m @ st.threat[s]), 2), "ground": round(float(m @ st.ground[s]), 2),
            "arrive": None if not np.isfinite(arrive).any() else round(float(np.min(arrive)), 1),
            "shooters": sorted(shooters, key=lambda x: -x["threat"])[:3]}


def explain(bundle, rnd: int, t: float, region: str) -> dict | None:
    """The label of `region` at round second `t` (the round's own arrays, so it is the label on screen) and why: the
    label of that sample alone (`now`: without memory or smoothing), and per side the players in it, mean threat, the
    players covering it (gun, share of its floor, mean threat, median distance), its ground share, the soonest
    arrival within reach, and the share of it the side saw or heard within CONTROL_SEEN_SEC."""
    tools = control_tools(bundle.map_name)
    if tools is None or region not in tools.g.regions:
        return None
    rc = demo_control(bundle, [rnd]).get(rnd)
    snaps = snapshots(bundle, rnd)
    if rc is None or not snaps:
        return None
    r = tools.g.regions.index(region)
    # the sample on screen: the last one at or before t (the page's findIdx)
    i = int(np.clip(np.searchsorted(rc.times, t, side="right") - 1, 0, len(rc.times) - 1))
    snap = snaps[i]
    st = state(tools, snap)
    mv = bundle.mv[bundle.mv["round"] == rnd]
    names = dict(zip(mv["slot"], mv["name"]))
    sides = {SIDES[s]: {**_side_reasons(tools, snap, st, r, s, names), "known": round(float(rc.known[i, s, r]), 2)}
             for s in (0, 1)}
    ways_in = {tools.g.regions[n]: config.CONTROL_LABELS[rc.label[i, n]]
               for n in _neighbours(bundle.map_name, tools.g.regions)[r]}
    return {"area": region, "t": snap.t, "label": config.CONTROL_LABELS[rc.label[i, r]], "ways_in": ways_in,
            "now": config.CONTROL_LABELS[rc.raw[i, r]], "burning": round(float(tools.region_mean[r] @ st.burning), 2),
            "smokes_up": len(snap.smokes), **sides}
