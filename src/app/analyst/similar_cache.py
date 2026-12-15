"""Situation search's per-team index (designs/analyst_design.md section 4): every round of a workspace team's demos
on one map as formations, both sides, at every sample of play matching's grid, built once and cached.

A formation is formation matching's (src/layer3_reads/playmatch/formation.py): how many LIVING players of a side
stand in each area, identity ignored, as one integer code (`fm.code` of the sorted area tokens, the dead as
`areas.dead`). The tokens come from play matching's plays (`load`, its per-demo cache: no demo is parsed here when the
pipeline has run), one sample every 1 / PLAYMATCH_HZ s from freeze end.

    index(team_id, map_key)   the team's Index on that map: built from the plays on first use, then read from
                              output/.cache/similar_<team>_<map>_<hash>.pkl, kept in memory per team.json version

The hash covers each demo as play matching's cache key does (`load._key`: the demo, the region files, the code
that builds the plays), the roster, this file and formation.py, so a stale index is never read. The search's own
weights and window are not in it: tuning them never rebuilds the index."""
from __future__ import annotations

import hashlib
import json
import pickle
import threading
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from src import config
from src.app import workspace
from src.app.analyst.rounds import path_lock, write_pickle
from src.layer3_reads.playmatch import formation as fm
from src.layer3_reads.playmatch import load as pm_load
from src.layer3_reads.playmatch.model import Play

SIDES = ("T", "CT")
OTHER = {"T": "CT", "CT": "T"}
_CONFIG = ("PLAYMATCH_HZ", "TEAM_SIZE", "FORMATION_SCALE_U")
_LOCK = threading.Lock()
_MEMO: dict[tuple[str, str], tuple[tuple, "Index"]] = {}


class SimilarError(ValueError):
    """The search cannot run as asked (no such team, map, round or play; a team without demos on the map)."""


@dataclass
class RoundForms:
    """One round on both sides: per side the index of each sample's formation into Index.codes[side] and its living
    players; each side's grenades as (kind, landed t, area index); who of the indexed team played which side."""
    key: str
    team_side: str                                   # the indexed team's side in the round
    forms: dict[str, np.ndarray]                     # side -> (samples,) int32 into Index.codes[side]
    alive: dict[str, np.ndarray]                     # side -> (samples,) int8
    util: dict[str, list[tuple[str, float, int]]]
    plant_t: float | None = None
    end_t: float = 0.0


@dataclass
class Index:
    """A team's rounds on one map as formations (module doc)."""
    team_id: str
    map_key: str
    areas: list[str]
    ground: np.ndarray                               # formation.Areas.ground: NavMesh travel between anchors, capped
    region_area: dict[str, int]                      # region -> area index
    codes: dict[str, np.ndarray]                     # side -> distinct formation codes (int64)
    rounds: list[RoundForms] = field(default_factory=list)
    by_key: dict[str, int] = field(default_factory=dict)
    memo: dict = field(default_factory=dict, repr=False)     # a query formation's distances (similar._to_codes)

    @property
    def dead(self) -> int:
        return len(self.areas)

    def fm_areas(self) -> fm.Areas:
        """The formation code's Areas, enough for its distances (no anchors needed)."""
        return fm.Areas(self.areas, self.region_area, [], [], [], self.ground)

    def round(self, key: str) -> RoundForms:
        if key not in self.by_key:
            raise SimilarError(f"round {key!r} is not in {self.team_id}'s demos on {self.map_key}")
        return self.rounds[self.by_key[key]]


def team_info(team_id: str) -> tuple[dict, list[Path], set[str]]:
    """(team.json, its demos on disk, its regular roster's steamids); SimilarError for an unknown team."""
    tj = workspace.load_team(workspace.safe(team_id))
    if tj is None:
        raise SimilarError(f"no team {team_id!r} in the workspace")
    roster = {str(p["steamid"]) for p in tj.get("roster", []) if not p.get("stand_in")}
    return tj, [workspace.demo_path(team_id, d) for d in tj.get("demos", [])], roster


def team_maps(tj: dict) -> list[str]:
    return sorted({workspace.map_key(d["map"]) for d in tj.get("demos", []) if d.get("map")})


def index(team_id: str, map_key: str) -> Index:
    """The team's Index on `map_key` (module doc); a published bundle's as src/app/publish.py wrote it."""
    if workspace.served():
        return _published(team_id, map_key)
    tj, demos, roster = team_info(team_id)
    on_map = [p for d, p in zip(tj.get("demos", []), demos)
              if d.get("map") and workspace.map_key(d["map"]) == map_key and p.exists()]
    if not on_map:
        raise SimilarError(f"{tj.get('name', team_id)} has no demo on {map_key} on disk")
    stamp = (workspace.team_json(team_id).stat().st_mtime_ns, tuple(str(p) for p in on_map))
    with _LOCK:
        hit = _MEMO.get((team_id, map_key))
        if hit and hit[0] == stamp:
            return hit[1]
    cache = config.OUTPUT_DIR / ".cache" / f"similar_{team_id}_{map_key}_{_key(on_map, roster)}.pkl"
    with path_lock(cache):      # one build per index: a second request waits for it, then reads the memo
        with _LOCK:
            hit = _MEMO.get((team_id, map_key))
            if hit and hit[0] == stamp:
                return hit[1]
        if cache.exists():
            with open(cache, "rb") as f:
                idx = pickle.load(f)
        else:
            idx = build(team_id, map_key, on_map, roster)
            write_pickle(cache, idx)
        with _LOCK:
            _MEMO[(team_id, map_key)] = (stamp, idx)
    return idx


def _published(team_id: str, map_key: str) -> Index:
    """A bundle's index (no demo, no plays): read once, kept while its file stays the same."""
    tj, _, _ = team_info(team_id)
    path = workspace.analyst_file(team_id, f"similar_{workspace.safe(map_key)}.pkl")
    if not path.is_file():
        raise SimilarError(f"{tj.get('name', team_id)} has no published rounds on {map_key} to search")
    stamp = (path.stat().st_mtime_ns,)
    with path_lock(path):
        with _LOCK:
            hit = _MEMO.get((team_id, map_key))
        if not hit or hit[0] != stamp:
            with open(path, "rb") as f:
                hit = (stamp, pickle.load(f))
            with _LOCK:
                _MEMO[(team_id, map_key)] = hit
    return hit[1]


def build(team_id: str, map_key: str, demos: list[Path], roster: set[str]) -> Index:
    """Every round of the demos on both sides as formations (the team's plays and the field's, on T and on CT)."""
    from src.layer2_round.geometry import nav_geometry
    from src.layer2_round.tactical_map import load_tactical_map
    plays: dict[str, dict[str, Play]] = {}
    team_side: dict[str, str] = {}
    map_name = ""
    for side in SIDES:
        team, other, _, map_name = pm_load.load(demos, roster, side)
        for p in team + other:
            plays.setdefault(p.key, {})[side] = p
        team_side.update({p.key: side for p in team})
    tmap = load_tactical_map(map_name)
    areas = fm.build_areas(tmap, nav_geometry(tmap).rn)
    codes: dict[str, dict[int, int]] = {s: {} for s in SIDES}
    rounds = []
    for key in sorted(plays, key=_natural):
        if key in team_side and all(s in plays[key] for s in SIDES):
            rounds.append(_round(key, team_side[key], plays[key], areas, codes))
    return Index(team_id, map_key, list(areas.names), areas.ground, dict(areas.of),
                 {s: np.array(sorted(codes[s], key=codes[s].get), dtype=np.int64) for s in SIDES},
                 rounds, {r.key: i for i, r in enumerate(rounds)})


def _round(key: str, team_side: str, by_side: dict[str, Play], areas: fm.Areas,
           codes: dict[str, dict[int, int]]) -> RoundForms:
    n = max(len(fm.player_tokens(by_side[s], areas)) for s in SIDES)
    forms, alive, util = {}, {}, {}
    for s in SIDES:
        tok = fm.player_tokens(by_side[s], areas)
        if len(tok) < n:                              # the shorter side is dead (or gone) from its end
            tok = np.vstack([tok, np.full((n - len(tok), tok.shape[1]), areas.dead, dtype=tok.dtype)])
        c = fm.code(np.sort(tok, axis=1), areas)
        forms[s] = np.array([codes[s].setdefault(int(x), len(codes[s])) for x in c], dtype=np.int32)
        alive[s] = (tok != areas.dead).sum(axis=1).astype(np.int8)
        util[s] = [(u.kind, float(u.t), areas.of[u.land_region]) for u in by_side[s].utility
                   if u.land_region in areas.of]
    first = by_side[team_side]
    return RoundForms(key, team_side, forms, alive, util, first.plant_t, float(first.t1))


def _natural(key: str) -> tuple:
    stem, _, rnd = key.rpartition(":")
    return stem, int(rnd) if rnd.isdigit() else 0


def _key(demos: list[Path], roster: set[str]) -> str:
    h = hashlib.sha1()
    # play matching's own per-demo key: the demo, the region files and the code that builds the plays
    for p in demos:
        h.update(pm_load._key(p).encode())
    h.update(json.dumps(sorted(roster)).encode())
    for src in (Path(__file__), Path(fm.__file__)):
        h.update(src.read_bytes())
    for name in _CONFIG:
        h.update(f"{name}={getattr(config, name)!r}".encode())
    return h.hexdigest()[:12]
