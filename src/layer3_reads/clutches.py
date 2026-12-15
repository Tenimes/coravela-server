r"""Clutches: one player left alive against one or more enemies, on both sides, and what he did with it.

    python -m src.layer3_reads.clutches data/*fut*.dem --roster roster.txt [--no-fog] [--layer1]

A clutch starts at the death that leaves a player the last of his side alive while one or more enemies live (the 1vN
is the enemies alive then) and runs to his death or the round's end. Per clutch:
  start   the clock (round time left, or bomb time left once planted), the bomb (planted where; T: his or dropped where),
          his region, HP, armour, best gun, grenades and kit (the movement table's inventory, which can miss an item),
          and each living enemy: where he really was and where the clutcher's side thought he was (the fog of war,
          src/layer2_round/fog.py `belief`: its most likely region and the share it put on the real one)
  plan    one label, by priority (thresholds: config CLUTCH_*):
            T, bomb not down: planted / went for a site (came CLUTCH_SITE_CLOSE_U closer to a site, or, with the bomb,
              within CLUTCH_SITE_REACH_U of one) / saved (alive at the end of a lost round, or, not hunting, ended
              CLUTCH_SAVE_AWAY_U farther from the sites) / then the moves: hunted / fell back / waited / unclear
            T, bomb down: guarded the bomb (median travel distance to it under CLUTCH_GUARD_U) / played away from it
            CT, bomb down (at the start or later): defused / stuck the defuse (still on the bomb until his death or the
              explosion) / tapped the defuse (still on the bomb, then left it alive: a fake or a test; inferred, the
              demo tables have no defuse-start event) / saved (never on the bomb, and alive after it exploded or, not
              hunting, CLUTCH_SAVE_AWAY_U farther from it) / went for the bomb (CLUTCH_SITE_CLOSE_U closer) / the moves
            CT, bomb never down: the moves
            the moves: hunted (flag below) / fell back (his own steps took him CLUTCH_HUNT_U away from the nearest enemy)
              / waited (flag below) / unclear
            shorter than CLUTCH_MIN_SEC: over at once
  flags   waited (still, under CLUTCH_STILL_SPEED_U, for CLUTCH_WAIT_SHARE of the clutch), hunted (his own steps took him
          CLUTCH_HUNT_U closer to the nearest living enemy, travel distance, the enemy held where he was), rotated
          (stood in both the A and the B group), utility (his grenades: kind, where they landed), caught (he died in a
          fight he dealt no damage in, or in which two or more enemies hit him), one at a time (not caught, and every
          fight against one enemy; damage and kills within CLUTCH_FIGHT_GAP_SEC are one fight)
  end     won or lost; alive or dead (killer, region, second); his kills
Tendencies per player, per situation (side, bomb down or not; all odds, 1v1, 1v2, 1v3+): how often each plan and flag,
against the field (the other teams' players in the same demos). Fisher's exact test, Benjamini-Hochberg over the
player's own comparisons: "stated" below TACTICS_DEDUCE_Q; else a frequent behaviour is shown as "seen" with its counts
(clutches are rare: a handful per player and situation, no habit is claimed from counts alone).
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.stats import fisher_exact

from src import config
from src.clock import mmss
from src.data.control import round_frames
from src.data.nav_field import continuous, locate_rows
from src.layer2_round.demo_rounds import player_names, team_t_rounds, with_layer1
from src.layer2_round.fog import demo_fog, fog_map
from src.layer2_round.geometry import Geometry, nav_geometry
from src.layer2_round.model import TRound
from src.layer2_round.stats import benjamini_hochberg
from src.layer2_round.tactical_map import SITES, load_tactical_map
from src.layer3_reads.economy import GUN_RANK

FLAGS = ("waited", "hunted", "rotated", "utility", "one_at_a_time", "caught", "won", "survived")
UNSEEN_STATES = ("NONE", "REPOSITION")      # layer 1 lanes not reported (REPOSITION is an intermediate state)


@dataclass
class Track:
    """One clutch from the clutcher's side, at the movement table's rate: all the labels read (tests build it by hand)."""
    side: str                       # "T" / "CT"
    times: np.ndarray               # (n,) seconds since freeze end, from the clutch's start to its end
    speed: np.ndarray               # (n,) his speed, u/s
    group: np.ndarray               # (n,) the region group he stood in (A, B, Mid, ...)
    enemy_d: np.ndarray             # (n,) travel distance to the nearest living enemy (inf: none)
    closing: np.ndarray             # (n,) how much closer his own step since the last sample took him to that enemy (u)
    site_d: np.ndarray              # (n,) travel distance to the nearer bomb site
    bomb_d: np.ndarray              # (n,) travel distance to the planted bomb (nan before the plant)
    plant_t: float | None = None    # the plant (None: not planted by the clutch's end)
    planted_before: bool = False    # the bomb was down when the clutch started
    has_bomb: bool = False          # T: he carried the bomb during the clutch
    duels: list[tuple[float, str, str | None, float]] = field(default_factory=list)   # (t, dealt/taken/kill/death, enemy, dmg)
    died: bool = False
    won: bool = False
    defused: bool = False
    throws: list[dict] = field(default_factory=list)   # his grenades: t, kind, region


# ── labels (pure: a Track in, facts out) ─────────────────────────────────────

def label(tr: Track) -> dict:
    """The clutch's plan and flags, with the numbers each was decided on."""
    dur = float(tr.times[-1] - tr.times[0]) if len(tr.times) else 0.0
    still = float((tr.speed < config.CLUTCH_STILL_SPEED_U).mean()) if len(tr.speed) else 0.0
    approach = float(np.nansum(np.where(np.isfinite(tr.closing), tr.closing, 0.0)))
    fights, runs = _fights(tr), (_bomb_runs(tr) if tr.side == "CT" else [])
    last = fights[-1] if fights else None
    out = {"dur": round(dur, 1), "still_share": round(still, 2), "approach": round(approach),
           "waited": still >= config.CLUTCH_WAIT_SHARE, "hunted": approach >= config.CLUTCH_HUNT_U,
           "rotated": {"A", "B"} <= {str(g) for g in tr.group}, "utility": bool(tr.throws),
           "bomb_stops": [{"t": round(t, 1), "sec": round(d, 1), "then": how} for t, d, how in runs],
           "tapped": any(how == "left" for _, _, how in runs), "fights": fights,
           "kills": sum(k == "kill" for _, k, _, _ in tr.duels),
           "caught": bool(tr.died and last is not None and last["died"] and (last["dealt"] == 0 or len(last["hitters"]) >= 2)),
           "won": tr.won, "survived": not tr.died}
    out["one_at_a_time"] = bool(fights) and not out["caught"] and all(len(f["enemies"]) == 1 for f in fights)
    out["plan"] = "over at once" if dur < config.CLUTCH_MIN_SEC else (_t_plan if tr.side == "T" else _ct_plan)(tr, out)
    return out


def _t_plan(tr: Track, f: dict) -> str:
    if tr.planted_before:
        d = tr.bomb_d[np.isfinite(tr.bomb_d)]
        return "guarded the bomb" if len(d) and float(np.median(d)) <= config.CLUTCH_GUARD_U else "played away from the bomb"
    if tr.plant_t is not None:
        return "planted"
    d = tr.site_d[np.isfinite(tr.site_d)]
    if len(d) and (d[0] - d.min() >= config.CLUTCH_SITE_CLOSE_U or (tr.has_bomb and d.min() <= config.CLUTCH_SITE_REACH_U)):
        return "went for a site"
    if (len(d) and d[-1] - d[0] >= config.CLUTCH_SAVE_AWAY_U and not f["hunted"]) or (not tr.died and not tr.won):
        return "saved"
    return _move_plan(f)


def _ct_plan(tr: Track, f: dict) -> str:
    down = np.isfinite(tr.bomb_d)
    if not down.any():
        return _move_plan(f)
    if tr.defused:
        return "defused"
    if any(s["then"] in ("died", "end") for s in f["bomb_stops"]):
        return "stuck the defuse"
    if f["tapped"]:
        return "tapped the defuse"
    d = tr.bomb_d[down]
    away = d[-1] - d[0] >= config.CLUTCH_SAVE_AWAY_U and not f["hunted"]
    if d.min() > config.CLUTCH_BOMB_REACH_U and (away or (not tr.died and not tr.won)):
        return "saved"
    if d[0] - d.min() >= config.CLUTCH_SITE_CLOSE_U:
        return "went for the bomb"
    return _move_plan(f)


def _move_plan(f: dict) -> str:
    if f["hunted"]:
        return "hunted"
    if f["approach"] <= -config.CLUTCH_HUNT_U:
        return "fell back"
    return "waited" if f["waited"] else "unclear"


def _bomb_runs(tr: Track) -> list[tuple[float, float, str]]:
    """His stops on the planted bomb: (start, seconds, then: left / died / defused / end)."""
    on = (np.nan_to_num(tr.bomb_d, nan=np.inf) <= config.CLUTCH_BOMB_REACH_U) & (tr.speed < config.CLUTCH_STILL_SPEED_U)
    out, n = [], len(on)
    i = 0
    while i < n:
        if not on[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and on[j + 1]:
            j += 1
        sec = float(tr.times[j] - tr.times[i])
        if sec >= config.CLUTCH_TAP_MIN_SEC:
            how = "left" if j + 1 < n else "died" if tr.died else "defused" if tr.defused else "end"
            out.append((float(tr.times[i]), sec, how))
        i = j + 1
    return out


def _fights(tr: Track) -> list[dict]:
    """His duels grouped into fights (gaps over CLUTCH_FIGHT_GAP_SEC split them)."""
    out: list[dict] = []
    for t, kind, enemy, dmg in sorted(tr.duels, key=lambda d: d[0]):
        if not out or t - out[-1]["t1"] > config.CLUTCH_FIGHT_GAP_SEC:
            out.append({"t0": round(t, 1), "t1": t, "enemies": [], "hitters": [], "dealt": 0.0, "kills": 0, "died": False})
        f = out[-1]
        f["t1"] = t
        if enemy and enemy not in f["enemies"]:
            f["enemies"].append(enemy)
        if kind == "taken" and enemy and enemy not in f["hitters"]:
            f["hitters"].append(enemy)
        f["dealt"] += dmg if kind == "dealt" else 0.0
        f["kills"] += kind == "kill"
        f["died"] = f["died"] or kind == "death"
    for f in out:
        f["t1"] = round(f["t1"], 1)
    return out


# ── from a demo ──────────────────────────────────────────────────────────────

def starts(r: TRound) -> list[tuple[str, str, float, int]]:
    """(player, side, start second, enemies alive) of each side's clutch in the round, the first time it is down to one."""
    sides = {"T": r, "CT": r.ct}
    if r.ct is None:
        return []
    dead_t = {s: {p: tr.death_t(p) for p in tr.players} for s, tr in sides.items()}
    out, done = [], set()
    for t in sorted({d.t for tr in sides.values() for d in tr.deaths}):
        if t >= r.end_t:
            break
        alive = {s: [p for p, d in dead_t[s].items() if d is None or d > t] for s in sides}
        for s, other in (("T", "CT"), ("CT", "T")):
            if s not in done and len(alive[s]) == 1 and alive[other]:
                out.append((alive[s][0], s, t, len(alive[other])))
                done.add(s)
    return out


def demo_clutches(bundle, geo: Geometry, fog: bool = True) -> list[dict]:
    """Every clutch of the demo, both sides, every player (bundle through with_layer1 adds layer 1's lanes)."""
    stem = bundle.demo_path.stem
    rounds = team_t_rounds(bundle, set(bundle.mv["steamid"].astype(str)), geo, tag=stem)
    found = [(r, s) for r in rounds for s in starts(r)]
    nums = sorted({int(r.key.rsplit(":", 1)[1]) - 1 for r, _ in found})
    fogs = demo_fog(bundle, nums) if fog and nums else {}
    names = player_names([bundle])
    m = fog_map(bundle.map_name)
    out, frames = [], {}
    for r, (p, side, t0, n) in found:
        rnd = int(r.key.rsplit(":", 1)[1]) - 1
        if rnd not in frames:
            rmv = bundle.mv[bundle.mv["round"] == rnd]
            frames[rnd] = (rmv, *round_frames(rmv))
        out.append(_clutch(bundle, r, frames[rnd], (p, side, t0, n), geo, m, fogs.get(rnd), names))
    return out


def _clutch(bundle, r: TRound, frame, start, geo: Geometry, m, rf, names: dict) -> dict:
    p, side, t0, n = start
    rmv, times, slots, cols = frame
    mine, theirs = (r, r.ct) if side == "T" else (r.ct, r)
    t1 = mine.death_t(p) or r.end_t
    slot_of = dict(zip(rmv["steamid"].astype(str), rmv["slot"].astype(str)))
    tr = _track(bundle, r, (times, slots, cols), slot_of, start, t1, geo, m)
    facts = label(tr)
    name = lambda q: names.get(q, q)                  # noqa: E731
    facts["fights"] = [{**f, "enemies": [name(e) for e in f["enemies"]], "hitters": [name(e) for e in f["hitters"]],
                        "dealt": round(f["dealt"])} for f in facts["fights"]]
    down = r.plant is not None and (r.plant[0] <= t0 or (side == "CT" and r.plant[0] <= t1))
    return {"key": r.key, "round": int(r.key.rsplit(":", 1)[1]), "player": p, "name": name(p), "side": side, "vs": n,
            "odds": f"1v{n}" if n < config.CLUTCH_LONG_ODDS else f"1v{config.CLUTCH_LONG_ODDS}+", "t0": round(t0, 1),
            "t1": round(t1, 1), "bomb_down": bool(down),
            "start": _start_facts(r, rmv, (times, slots, cols), slot_of, start, theirs, m, rf, name, geo),
            **facts, "throws": tr.throws, "end": _end_facts(r, mine, p, side, t1, tr, name),
            "layer1": _lanes(mine, p, t0, t1)}


def _track(bundle, r: TRound, frame, slot_of: dict, start, t1: float, geo: Geometry, m) -> Track:
    p, side, t0, _ = start
    times, slots, cols = frame
    mine, theirs = (r, r.ct) if side == "T" else (r.ct, r)
    w = np.flatnonzero((times >= t0) & (times <= t1))
    if not len(w):
        w = np.array([min(int(np.searchsorted(times, t0)), len(times) - 1)])
    col = {s: i for i, s in enumerate(slots)}
    me = col[slot_of[p]]
    foes = [col[slot_of[q]] for q in theirs.players if slot_of.get(q) in col]
    xyz = np.stack([cols["X"], cols["Y"], cols["Z"]], axis=-1)[w].astype(float)        # (n, P, 3)
    areas = locate_rows(m.table, *xyz.reshape(-1, 3).T, config.AREA_Z_TOL_U).reshape(len(w), -1)
    alive = np.nan_to_num(cols["is_alive"][w].astype(float)) > 0
    enemy_d, closing = _enemy_distance(m.dist, areas, alive, me, foes)
    regions = geo.tmap.locate(xyz[:, me, 0], xyz[:, me, 1], xyz[:, me, 2])
    site_d = np.min([geo.navd(s, xyz[:, me], regions) for s in SITES], axis=0)
    plant_t = r.plant[0] if r.plant is not None and r.plant[0] <= t1 else None
    bomb_d = _bomb_distance(bundle, r, m, xyz[:, me], times[w], plant_t)
    duels = _duels(r, p, side, t0, t1)
    lo, hi = r.sample(t0), r.sample(t1)
    has_bomb = side == "T" and (r.carrier is not None and bool((r.carrier[lo:hi + 1] == p).any()) or plant_t is not None and plant_t > t0)
    won = bool(r.won) if side == "T" else r.won is False
    return Track(side, times[w], np.nan_to_num(cols["speed"][w, me].astype(float)), np.array([geo.tmap.group_of(str(x)) for x in regions]),
                 enemy_d, closing, site_d, bomb_d, plant_t, plant_t is not None and plant_t <= t0, has_bomb, duels,
                 mine.death_t(p) is not None, won, side == "CT" and r.end_reason == "bomb_defused" and mine.death_t(p) is None,
                 _throws(r, p, side, t0, t1, geo))


def _enemy_distance(dist: np.ndarray, areas: np.ndarray, alive: np.ndarray, me: int, foes: list[int]) -> tuple[np.ndarray, np.ndarray]:
    """Travel distance to the nearest living enemy, and how much closer each of his own steps took him to the enemy who
    was nearest before it (the enemy held where he was, so the enemies' moves do not count)."""
    n = len(areas)
    d = np.full((n, len(foes)), np.inf)
    for j, f in enumerate(foes):
        ok = alive[:, f] & (areas[:, f] >= 0) & (areas[:, me] >= 0)
        d[ok, j] = dist[areas[ok, me], areas[ok, f]]
    nearest = d.min(axis=1) if foes else np.full(n, np.inf)
    closing = np.zeros(n)
    for i in range(1, n):
        if not foes or not np.isfinite(d[i - 1]).any() or areas[i, me] < 0:
            continue
        f = foes[int(np.argmin(d[i - 1]))]
        step = d[i - 1].min() - float(dist[areas[i, me], areas[i - 1, f]])
        closing[i] = step if np.isfinite(step) else 0.0
    return nearest, closing


def _bomb_distance(bundle, r: TRound, m, xyz: np.ndarray, times: np.ndarray, plant_t: float | None) -> np.ndarray:
    """His travel distance to the planted bomb: through the nav areas to the bomb's area, and straight from an area whose
    walk to the bomb's is under CLUTCH_BOMB_STRAIGHT_U (right around the bomb the straight line is the way, while the
    walk between area centres overstates it by up to an area's size)."""
    out = np.full(len(times), np.nan)
    rnd = int(r.key.rsplit(":", 1)[1]) - 1
    rec = next((c for c in bundle.c4 if c.get("round") == rnd and c.get("type") == "planted" and c.get("world")), None)
    if plant_t is None or rec is None:
        return out
    bomb = np.asarray(rec["world"][:3], dtype=float)
    row = int(locate_rows(m.table, [bomb[0]], [bomb[1]], [bomb[2]], config.AREA_Z_TOL_U)[0])
    after = times >= plant_t
    if row < 0 or not after.any():
        return out
    pts = xyz[after]
    d = continuous(m.table, m.dist[:, row] + np.linalg.norm(m.table.centroids[row] - bomb), *pts.T, config.AREA_Z_TOL_U)
    rows = locate_rows(m.table, *pts.T, config.AREA_Z_TOL_U)
    inside = (rows >= 0) & (m.dist[np.maximum(rows, 0), row] <= config.CLUTCH_BOMB_STRAIGHT_U)
    d[inside] = np.minimum(d[inside], np.linalg.norm(pts[inside] - bomb, axis=1))
    out[after] = d
    return out


def _duels(r: TRound, p: str, side: str, t0: float, t1: float) -> list[tuple[float, str, str | None, float]]:
    """His fights from the T side's records (every kill and damage has a T in it): damage by a gun, kills and his death
    by anything."""
    swap = {"hurt_dealt": "taken", "hurt_taken": "dealt", "kill": "death", "death": "kill"}
    plain = {"hurt_dealt": "dealt", "hurt_taken": "taken", "kill": "kill", "death": "death"}
    out = []
    for c in r.contacts:
        if not t0 <= c.t <= t1 + 1.0 / config.SAMPLE_HZ:
            continue
        if side == "T" and c.player == p:
            kind, enemy = plain[c.kind], c.other
        elif side == "CT" and c.other == p:
            kind, enemy = swap[c.kind], c.player
        else:
            continue
        if kind in ("kill", "death") or c.firearm:
            out.append((c.t, kind, enemy, c.damage))
    return out


def _throws(r: TRound, p: str, side: str, t0: float, t1: float, geo: Geometry) -> list[dict]:
    pool = r.grenades if side == "T" else r.ct_grenades
    return [{"t": round(g.throw_t, 1), "kind": g.kind, "region": geo.tmap.land_region(g)}
            for g in pool if g.thrower == p and t0 <= g.throw_t <= t1]


def _start_facts(r: TRound, rmv, frame, slot_of: dict, start, theirs: TRound, m, rf, name, geo: Geometry) -> dict:
    p, side, t0, _ = start
    row = _row(rmv, p, t0)
    inv = [x for x in str(row.get("inventory", "") or "").split("|") if x]
    guns = [w for w in inv if config.WEAPON_KIND.get(w) in GUN_RANK]
    planted = r.plant is not None and r.plant[0] <= t0
    out = {"clock": "bomb" if planted else "round",
           "left": round(config.GAME_BOMB_SEC - (t0 - r.plant[0]) if planted else config.GAME_ROUND_TIME_SEC - t0, 1),
           "planted": r.plant[1] if planted else None, "region": _region(r, p, side, t0),
           "hp": int(row.get("health", 0) or 0), "armor": int(row.get("armor_value", 0) or 0) > 0,
           "gun": max(guns, key=lambda g: GUN_RANK[config.WEAPON_KIND[g]]) if guns else None,
           "nades": [config.GRENADE_HELD_KIND[w] for w in inv if w in config.GRENADE_HELD_KIND],
           "kit": bool(row.get("has_defuser", False)), "bomb": _bomb_at(r, p, side, t0)}
    alive = [q for q in theirs.players if (theirs.death_t(q) or np.inf) > t0]
    out["enemies"] = [_enemy(rmv, q, t0, rf, slot_of, name, theirs) for q in alive]
    out["known"] = sum(e["fog_share"] is not None and e["fog_share"] >= config.CLUTCH_FOG_KNOWN_SHARE for e in out["enemies"])
    return out


def _row(rmv, p: str, t: float) -> dict:
    rows = rmv[(rmv["steamid"].astype(str) == p) & (rmv["second_in_round"] <= t)]
    return rows.iloc[-1].to_dict() if len(rows) else {}


def _region(r: TRound, p: str, side: str, t: float) -> str:
    tr = r if side == "T" else r.ct
    return str(tr.regions[p][tr.sample(t)]) if p in tr.regions else "Unknown"


def _bomb_at(r: TRound, p: str, side: str, t0: float) -> str:
    if r.plant is not None and r.plant[0] <= t0:
        return f"planted {r.plant[1] or '?'}"
    if side == "CT":
        return "not planted"
    if r.carrier is not None and r.carrier[r.sample(t0)] == p:
        return "his"
    drop = next((reg for a, b, reg in r.drops if a <= t0 <= b), None)
    return f"dropped at {drop}" if drop else "unknown"


def _enemy(rmv, q: str, t0: float, rf, slot_of: dict, name, theirs: TRound) -> dict:
    """An enemy at the start: his real region, HP, and where the clutcher's side thought he was (the fog)."""
    out = {"name": name(q), "region": str(theirs.regions[q][theirs.sample(t0)]) if q in theirs.regions else "Unknown",
           "hp": int(_row(rmv, q, t0).get("health", 0) or 0), "fog_top": None, "fog_share": None}
    if rf is None or slot_of.get(q) not in rf.slots:
        return out
    k = int(np.clip(np.searchsorted(rf.times, t0, side="right") - 1, 0, len(rf.times) - 1))
    j = rf.slots.index(slot_of[q])
    b, truth = rf.belief[k, j], int(rf.truth[k, j])
    if b.sum() > 0:
        out["fog_top"] = rf.regions[int(np.argmax(b))]
        out["fog_share"] = round(float(b[truth] / b.sum()), 2) if truth >= 0 else None
    return out


def _end_facts(r: TRound, mine: TRound, p: str, side: str, t1: float, tr: Track, name) -> dict:
    dead = next((d for d in mine.deaths if d.player == p), None)
    killer = next((e for t, k, e, _ in reversed(tr.duels) if k == "death"), None)
    by = name(killer) if killer else ("the bomb" if dead and r.end_reason == "bomb_exploded" and dead.t >= r.end_t - 1 else None)
    return {"won": tr.won, "alive": dead is None, "t": round(t1, 1), "region": dead.region if dead else None,
            "killer": by if dead else None, "reason": r.end_reason}


def _lanes(mine: TRound, p: str, t0: float, t1: float) -> dict:
    """Layer 1 over the clutch (when the bundle went through with_layer1): macrostate shares, microstates seen."""
    lo, hi = mine.sample(t0), mine.sample(t1) + 1
    macro = Counter(str(x) for x in mine.macro.get(p, [])[lo:hi] if str(x) not in UNSEEN_STATES)
    total = sum(macro.values())
    micro = sorted({str(x) for x in mine.micro.get(p, [])[lo:hi]} - {"NONE"})
    return {"macro": {k: round(v / total, 2) for k, v in macro.most_common()} if total else {}, "micro": micro}


# ── per player: his clutches and tendencies against the field ────────────────

def player_clutches(clutches: list[dict], roster: set[str]) -> dict[str, dict]:
    """Roster player -> {name, clutches, tendencies}. The field is every clutch by a player not on the roster."""
    field_ = [c for c in clutches if c["player"] not in roster]
    out = {}
    for p in sorted(roster):
        mine = sorted((c for c in clutches if c["player"] == p), key=lambda c: (c["key"].rsplit(":", 1)[0], c["round"]))
        if mine:
            out[p] = {"name": mine[0]["name"], "n": len(mine), "won": sum(c["won"] for c in mine),
                      "by_odds": dict(Counter(c["odds"] for c in mine)), "clutches": mine, "tendencies": tendencies(mine, field_)}
    return out


def _situations(c: dict) -> list[str]:
    base = f"{c['side']}, bomb {'down' if c['bomb_down'] else 'not down'}"
    return [base, f"{base}, {c['odds']}"]


def _behaviours(c: dict) -> set[str]:
    """His plan (an unclear one is no behaviour) and flags."""
    return ({c["plan"]} - {"unclear"}) | {f for f in FLAGS if c[f]}


def tendencies(mine: list[dict], field_: list[dict]) -> list[dict]:
    """Per situation and behaviour: his count against the field's, tested (Fisher's exact), BH over his comparisons."""
    def table(cs: list[dict]) -> dict[str, list[set[str]]]:
        per: dict[str, list[set[str]]] = {}
        for c in cs:
            if c["plan"] != "over at once":
                for s in _situations(c):
                    per.setdefault(s, []).append(_behaviours(c))
        return per
    me, them = table(mine), table(field_)
    rows = []
    for sit, bs in me.items():
        fb = them.get(sit, [])
        for b in sorted(set().union(*bs)):
            k, n, fk, fn = sum(b in x for x in bs), len(bs), sum(b in x for x in fb), len(fb)
            tested = n >= config.CLUTCH_SHOW_MIN_N and fn >= config.CLUTCH_SHOW_MIN_N
            p = float(fisher_exact([[k, n - k], [fk, fn - fk]])[1]) if tested else None
            rows.append({"situation": sit, "behaviour": b, "k": k, "n": n, "field_k": fk, "field_n": fn, "p": p})
    tested = [i for i, x in enumerate(rows) if x["p"] is not None]
    stated = {tested[i] for i in benjamini_hochberg([rows[i]["p"] for i in tested], config.TACTICS_DEDUCE_Q)}
    out = []
    for i, x in enumerate(rows):
        seen = x["n"] >= config.CLUTCH_SHOW_MIN_N and x["k"] >= 2 and x["k"] / x["n"] >= config.CLUTCH_SEEN_SHARE
        if i in stated or seen:
            out.append({**x, "p": None if x["p"] is None else round(x["p"], 3), "tier": "stated" if i in stated else "seen"})
    return sorted(out, key=lambda x: (x["tier"] != "stated", x["situation"].count(","), -x["k"] / x["n"], x["situation"]))


# ── text ─────────────────────────────────────────────────────────────────────

def clutch_line(c: dict) -> str:
    s = c["start"]
    left = f"{mmss(s['left'])} {'on the bomb' if s['clock'] == 'bomb' else 'left'}"
    kit = ", kit" if c["side"] == "CT" and s["kit"] else ""
    gear = f"{s['hp']} HP {s['gun'] or 'pistol only'}{kit}" + (f" +{'/'.join(s['nades'])}" if s["nades"] else "")
    known = f"knew {s['known']} of {len(s['enemies'])}" if any(e["fog_share"] is not None for e in s["enemies"]) else "no fog"
    did = [c["plan"]] + [f for f in ("waited", "hunted", "rotated", "tapped") if c[f] and f != c["plan"]]
    did += [f"{t['kind']} {t['region']}" for t in c["throws"]]
    e = c["end"]
    end = ("won" if c["won"] else "lost") + (", alive" if e["alive"] else f", died at {e['region']} to {e['killer'] or '?'}")
    end += f", {c['kills']} kill{'s' * (c['kills'] != 1)}" if c["kills"] else ""
    end += " (one at a time)" if c["kills"] and c["one_at_a_time"] else " (caught)" if c["caught"] else ""
    return (f"{c['key']} {c['side']} {c['odds'] if c['vs'] < config.CLUTCH_LONG_ODDS else '1v' + str(c['vs'])} at {c['t0']:.0f}s, "
            f"{left}, bomb {s['bomb']}, {s['region']}, {gear}, {known} -> {'; '.join(did)} -> {end}")


def tendency_line(x: dict) -> str:
    tail = f", p {x['p']}" if x["p"] is not None else ""
    return (f"[{x['tier']}] {x['situation']}: {x['behaviour']} in {x['k']} of {x['n']} "
            f"(field {x['field_k']} of {x['field_n']}{tail})")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Clutches per player: what they do when they are the last one alive.")
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True, help="the team's steamids, first token of each line (or comma separated)")
    ap.add_argument("--no-fog", action="store_true", help="skip the fog of war (minutes per demo the first time)")
    ap.add_argument("--layer1", action="store_true", help="add layer 1's lanes over each clutch (about 30 s per demo)")
    args = ap.parse_args(argv)
    roster = {line.replace(",", " ").split()[0] for line in args.roster.read_text().splitlines() if line.strip()}
    from src.pipeline import load_demo_bundle
    clutches, geos = [], {}
    for path in args.demos:
        bundle = load_demo_bundle(path)
        if args.layer1:
            bundle = with_layer1(bundle)
        if bundle.map_name not in geos:
            geos[bundle.map_name] = nav_geometry(load_tactical_map(bundle.map_name))
        clutches += demo_clutches(bundle, geos[bundle.map_name], fog=not args.no_fog)
    for p, x in player_clutches(clutches, roster).items():
        print(f"\n{x['name']}: {x['n']} clutches, won {x['won']} ({', '.join(f'{k} {v}' for k, v in sorted(x['by_odds'].items()))})")
        for c in x["clutches"]:
            print("  " + clutch_line(c))
        for t in x["tendencies"]:
            print("    " + tendency_line(t))
    print(f"\n{len(clutches)} clutches in {len(args.demos)} demos; the field is every non-roster player's.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
