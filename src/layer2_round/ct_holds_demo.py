"""A demo's holds (src/layer2_round/ct_holds.py) for both teams' rounds on one side: the roster's ("team") and its
opponents' ("field"), cached per demo (output/.cache/ct_holds_<stem>_<hash>.json, T: t_holds_; the hash covers the
demo, the roster, the layer-2 code the reading uses, the region polygons and the config it reads). The opponents are
the demo's other team (demo_rounds.rosters: the team that shares no player with the roster)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from src import config
from src.data.subregions import SUB_REGIONS_DIR
from src.data.view_geometry import CACHE_DIR
from src.layer2_round import ct_holds, ct_pushes, demo_rounds, model, round_roles, round_timeline, site_hits
from src.layer2_round.demo_rounds import player_names, rosters, team_ct_rounds, team_t_rounds
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.tactical_map import load_tactical_map
from src.parsing.stamp import demo_stamp

_SOURCES = [Path(m.__file__) for m in (ct_holds, ct_pushes, demo_rounds, model, round_roles, round_timeline,
                                        site_hits)] + [Path(__file__)]
_PREFIXES = ("PLAYER_HOLD_", "PLAYER_DUEL_", "CT_SETUP_HOLD_", "TACTICS_", "SAMPLE_HZ", "STEP_", "TEAM_SIZE")


def opponents(bundle, roster: set[str]) -> frozenset[str]:
    """The demo's other team: of its two rosters, the one sharing the fewest players with `roster`."""
    teams = rosters(bundle).values()
    return min(teams, key=lambda t: (len(t & roster), sorted(t)))


def _compute(path: Path, roster: set[str], side: str) -> dict:
    from src.pipeline import load_demo_bundle
    bundle = load_demo_bundle(path)
    geo = nav_geometry(load_tactical_map(bundle.map_name))
    opp = opponents(bundle, roster)
    rounds = team_ct_rounds if side == "CT" else team_t_rounds

    def read(team: set[str]) -> list[dict]:
        return [ct_holds.round_holds(r) if side == "CT" else ct_holds.t_round_holds(r, geo)
                for r in rounds(bundle, team, geo, tag=path.stem)]
    return {"demo": path.stem, "map": bundle.map_name, "side": side, "names": player_names([bundle]),
            "field_roster": sorted(opp), "team": read(roster), "field": read(set(opp))}


def cache_key(path: Path, roster: set[str]) -> str:
    h = hashlib.sha1(f"{demo_stamp(path)}|{sorted(roster)}".encode())
    for src in _SOURCES + sorted(SUB_REGIONS_DIR.glob("*_subregions.json")):
        h.update(src.read_bytes())
    for name in sorted(vars(config)):
        if name.startswith(_PREFIXES):
            h.update(f"{name}={getattr(config, name)!r}".encode())
    return h.hexdigest()[:12]


def demo_ct_holds(path: Path, roster: set[str], side: str = "CT") -> dict:
    """{"demo", "map", "side", "names" (player id -> name), "field_roster", "team": [round], "field": [round]} with
    each round as ct_holds.round_holds (T: t_round_holds) gives it. Read from output/.cache when the demo, roster,
    code and config match."""
    path = Path(path)
    prefix = "ct_holds" if side == "CT" else "t_holds"
    cache = CACHE_DIR / f"{prefix}_{path.stem}_{cache_key(path, roster)}.json"
    if cache.exists():
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    out = _compute(path, roster, side)
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_name(f"{cache.stem}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(out), encoding="utf-8")
    os.replace(tmp, cache)
    return out
