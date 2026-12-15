"""A demo's CT pushes (src/layer2_round/ct_pushes.py) for the roster's CT rounds, cached per demo
(output/.cache/ct_pushes_<stem>_<hash>.json; the hash covers the demo, the roster, the layer-2 code the reading
uses, the region file (polygons and sides: T territory) and the config it reads).

NavMesh distances come from the map's all-pairs table between nav areas (NavManager.all_pairs: one Dijkstra per
area, cached in output/nav_cache), so a push's depth costs a lookup per sample. What a CT saw comes from the demo's
spotted-by list, living spotters only (AGENTS 1.9)."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
from pathlib import Path

import numpy as np

from src import config
from src.data.nav_field import locate_rows
from src.data.nav_manager import NavManager
from src.data.subregions import SUB_REGIONS_DIR
from src.data.view_geometry import CACHE_DIR
from src.layer2_round import ct_pushes, ct_round, demo_rounds, model, pushes, round_timeline, site_hits, tactical_map
from src.layer2_round.ct_pushes import Distance, round_ct_pushes
from src.layer2_round.demo_rounds import _slot_map, player_names, team_ct_rounds
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.tactical_map import load_tactical_map
from src.parsing.stamp import demo_stamp

_SOURCES = [Path(m.__file__) for m in (ct_pushes, ct_round, demo_rounds, model, pushes, round_timeline, site_hits,
                                       tactical_map)] + [Path(__file__)]
_PREFIXES = ("CT_PUSH_", "CT_SETUP_", "TACTICS_", "SAMPLE_HZ", "STEP_")


def nav_distance(map_name: str) -> Distance:
    """NavMesh travel distance from one point to many (inf: no path; nan: off the mesh)."""
    table, pairs = NavManager.area_table(map_name), NavManager.all_pairs(map_name)

    def dist(a: np.ndarray, xyz: np.ndarray) -> np.ndarray:
        xyz = np.asarray(xyz, dtype=float).reshape(-1, 3)
        rows = locate_rows(table, xyz[:, 0], xyz[:, 1], xyz[:, 2], config.AREA_Z_TOL_U)
        ra = int(locate_rows(table, [float(a[0])], [float(a[1])], [float(a[2])], config.AREA_Z_TOL_U)[0])
        out = np.full(len(xyz), np.nan)
        ok = rows >= 0
        if ra >= 0:
            out[ok] = pairs[ra, rows[ok]]
        return out

    return dist


def _sees(bundle, rnd: int, slot_of: dict[str, str], cts: set[str]) -> dict[str, list[tuple[float, float]]]:
    """CT -> the intervals he saw a living T (the spotted-by list: the T's living spotters)."""
    out: dict[str, list[tuple[float, float]]] = {}
    for s in bundle.events.get("spotted", []):
        target = slot_of.get(s.get("slot", ""))
        if s.get("round") != rnd or target is None or target in cts:
            continue
        for spotter in s.get("alive") or []:
            p = slot_of.get(spotter)
            if p in cts:
                out.setdefault(p, []).append((float(s["t0"]), float(s["t1"])))
    return out


def _compute(path: Path, roster: set[str]) -> dict:
    from src.pipeline import load_demo_bundle
    bundle = load_demo_bundle(path)
    geo = nav_geometry(load_tactical_map(bundle.map_name))
    dist = nav_distance(bundle.map_name)
    out = {"demo": path.stem, "map": bundle.map_name, "names": player_names([bundle]), "rounds": []}
    for r in team_ct_rounds(bundle, roster, geo, tag=path.stem):
        rnd = int(r.key.rsplit(":", 1)[1]) - 1
        slot_of = _slot_map(bundle.mv[bundle.mv["round"] == rnd])
        cut, found = round_ct_pushes(r, geo, dist, _sees(bundle, rnd, slot_of, set(r.ct.players)))
        out["rounds"].append({"key": r.key, "cut": round(cut, 2), "pushes": [dataclasses.asdict(x) for x in found]})
    return out


def cache_key(path: Path, roster: set[str]) -> str:
    h = hashlib.sha1(f"{demo_stamp(path)}|{sorted(roster)}".encode())
    for src in _SOURCES + sorted(SUB_REGIONS_DIR.glob("*_subregions.json")):
        h.update(src.read_bytes())
    for name in sorted(vars(config)):
        if name.startswith(_PREFIXES):
            h.update(f"{name}={getattr(config, name)!r}".encode())
    return h.hexdigest()[:12]


def demo_ct_pushes(path: Path, roster: set[str]) -> dict:
    """{"demo", "map", "names" (player id -> name), "rounds": [{"key", "cut", "pushes": [CTPush as a dict]}]}:
    the roster's CT rounds. Read from output/.cache when the demo, roster, code and config match."""
    path = Path(path)
    cache = CACHE_DIR / f"ct_pushes_{path.stem}_{cache_key(path, roster)}.json"
    if cache.exists():
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    out = _compute(path, roster)
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_name(f"{cache.stem}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(out), encoding="utf-8")
    os.replace(tmp, cache)
    return out
