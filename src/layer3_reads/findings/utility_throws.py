"""Every grenade of a demo as one throw record, both teams and both sides, with whether and when the OTHER side
noticed it (the findings' utility family, utility.py). Cached per demo (output/.cache/utility_throws_<stem>_<hash>).

A record: {key, who ("team" | "field"), side, kind, thrower (steamid), name, throw_t, land_t, throw_xy, land_xy,
throw_known, throw_region, land_region, t_known, how}. `t_known` is None for a grenade the other side never noticed.

Noticed is stricter than the fog's rule (fog.py marks every grenade known when it lands, even one that lands where
no enemy is). Here, the earliest of:
  * the fog's own earlier moment: the throw heard, or its flight over the other side's ground;
  * its landing heard: a living enemy within FINDINGS_UTILITY_HEAR_U[kind] of where it went off;
  * it is seen: a living enemy with a clear line (collision mesh, no facing asked: a smoke or a fire is large and
    stays) to where it went off, checked every FINDINGS_UTILITY_SIGHT_STEP_SEC while it lasts (GAME_LIFE_SEC).
    A map without a collision mesh (awpy ships none for Cache) has no sight rule, as area control and the view go
    without it; the record says so (`sight`), and the cache is read again once the mesh is there.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np

from src import config
from src.data.view_geometry import CACHE_DIR, tri_path
from src.data.visibility import clear_lines
from src.layer2_round.demo_rounds import player_names, rosters, team_t_rounds
from src.layer2_round.fog import demo_fog
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.model import Grenade, TRound
from src.layer2_round.tactical_map import TacticalMap, load_tactical_map

_SOURCES = (Path(__file__),)
_CONFIG = ("FINDINGS_UTILITY_HEAR_U", "FINDINGS_UTILITY_SIGHT_STEP_SEC", "GAME_LIFE_SEC", "CONTROL_SIGHT_MAX_U",
           "GAME_EYE_HEIGHT_U", "TACTICS_SAMPLE_HZ", "TACTICS_ROSTER_MIN_OVERLAP")


def _eyes(r: TRound, t: float) -> np.ndarray:
    """(m, 3) the eyes of the round's living players at `t`."""
    i = int(np.clip(np.searchsorted(r.times, t, side="right") - 1, 0, len(r.times) - 1))
    pts = [r.pos[p][i] for p in r.players if p in r.pos and r.alive[p][i] and np.isfinite(r.pos[p][i]).all()]
    return np.array(pts, dtype=float).reshape(-1, 3) + (0.0, 0.0, config.GAME_EYE_HEIGHT_U)


def noticed(map_name: str, g: Grenade, z: float, enemy: TRound, fog_known: tuple[float, str] | None
            ) -> tuple[float, str] | None:
    """(when, how) the other side first notices the grenade (module doc), None when it never does."""
    if fog_known is not None and fog_known[0] < g.land_t and fog_known[1] != "landed":
        return float(fog_known[0]), str(fog_known[1])
    spot = np.array([g.land_xy[0], g.land_xy[1], z + config.CONTROL_BODY_HEIGHT_U])
    end = g.t_end if g.t_end is not None else g.land_t + config.GAME_LIFE_SEC.get(g.kind, 0.0)
    for t in np.arange(g.land_t, max(end, g.land_t) + 1e-6, config.FINDINGS_UTILITY_SIGHT_STEP_SEC):
        eyes = _eyes(enemy, float(t))
        if not len(eyes):
            continue
        d = np.linalg.norm(eyes - spot, axis=1)
        if t == g.land_t and (d <= config.FINDINGS_UTILITY_HEAR_U[g.kind]).any():
            return float(t), "landing heard"
        near = eyes[d <= config.CONTROL_SIGHT_MAX_U]
        if len(near) and tri_path(map_name).exists() and clear_lines(map_name, near, np.repeat(spot[None], len(near), axis=0)).any():
            return float(t), "seen"
    return None


def _records(r: TRound, grenades: list[Grenade], who: str, side: str, enemy: TRound | None, tmap: TacticalMap,
             map_name: str, land_z: dict, fog_known: dict, names: dict[str, str]) -> list[dict]:
    out = []
    for g in grenades:
        if g.kind not in config.FINDINGS_UTILITY_HEAR_U:
            continue
        z = land_z.get((g.kind, round(g.land_t, 3)))
        n = None if enemy is None or z is None else noticed(map_name, g, z, enemy, fog_known.get(
            (g.kind, round(g.throw_t, 3))))
        out.append({"key": r.key, "who": who, "side": side, "kind": g.kind, "thrower": g.thrower,
                    "name": names.get(g.thrower or "", ""), "throw_t": round(g.throw_t, 3),
                    "land_t": round(g.land_t, 3), "throw_xy": [round(v, 1) for v in g.throw_xy],
                    "land_xy": [round(v, 1) for v in g.land_xy], "throw_known": g.throw_known,
                    "throw_z": None if g.throw_z is None else round(g.throw_z, 1),
                    "land_z": None if g.land_z is None else round(g.land_z, 1),
                    "throw_region": tmap.throw_region(g) if g.throw_known else "",
                    "land_region": tmap.land_region(g), "t_known": None if n is None else round(n[0], 3),
                    "how": None if n is None else n[1]})
    return out


def _compute(path: Path, roster: set[str]) -> dict:
    from src.pipeline import load_demo_bundle
    bundle = load_demo_bundle(path)
    tmap = load_tactical_map(bundle.map_name)
    geo = nav_geometry(tmap)
    fogs = demo_fog(bundle)
    names = player_names([bundle])
    teams = rosters(bundle)
    ours = max(teams, key=lambda k: len(teams[k] & roster))
    out = {"demo": path.stem, "map": bundle.map_name, "sight": tri_path(bundle.map_name).exists(), "throws": [],
           "rounds": {"team": {"T": [], "CT": []}, "field": {"T": [], "CT": []}}}
    for label, ids in teams.items():
        who, other = ("team", "field") if label == ours else ("field", "team")
        for r in team_t_rounds(bundle, set(ids), geo, tag=path.stem):
            rnd = int(r.key.rsplit(":", 1)[1]) - 1
            land_z = {(u["type"], round(float(u["t"]), 3)): float(u["world"][2]) for u in bundle.utils
                      if u.get("round") == rnd and u.get("world") is not None}
            rf = fogs.get(rnd)
            known = {(u["type"], round(float(u["t_throw"]), 3)): u["known"] for u in (rf.utility if rf else [])}
            out["rounds"][who]["T"].append(r.key)
            out["rounds"][other]["CT"].append(r.key)
            out["throws"] += _records(r, r.grenades, who, "T", r.ct, tmap, bundle.map_name, land_z, known, names)
            out["throws"] += _records(r, r.ct_grenades, other, "CT", r, tmap, bundle.map_name, land_z, known, names)
    return out


def cache_key(path: Path, roster: set[str]) -> str:
    st = path.stat()
    h = hashlib.sha1(f"{path.resolve()}|{st.st_size}|{int(st.st_mtime)}|{sorted(roster)}".encode())
    for src in _SOURCES:
        h.update(src.read_bytes())
    for name in _CONFIG:
        h.update(f"{name}={getattr(config, name)!r}".encode())
    return h.hexdigest()[:12]


def demo_throws(path: Path, roster: set[str]) -> dict:
    """{"demo", "map", "throws": [records], "rounds": {who: {side: [round keys]}}} of one demo, from the cache when
    the demo, the roster, this file and the config it reads match."""
    path = Path(path)
    cache = CACHE_DIR / f"utility_throws_{path.stem}_{cache_key(path, roster)}.json"
    if cache.exists():
        try:
            got = json.loads(cache.read_text(encoding="utf-8"))
            if got.get("sight", True) or not tri_path(got["map"]).exists():      # no mesh then, none now
                return got
        except (OSError, ValueError):
            pass
    out = _compute(path, roster)
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_name(f"{cache.stem}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(out), encoding="utf-8")
    os.replace(tmp, cache)
    return out
