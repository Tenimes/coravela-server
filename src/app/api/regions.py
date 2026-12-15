"""The region editor's polygons of a map, for the radar's Regions toggle (src/report/regions_layer.js draws them):

    GET /api/regions/<map>      {map, regions: [{n: name, s: CT | T | contested, p: polygon, c: label point}]}

in radar pixels; <map> is the app's key ("ancient") or the game's name ("de_ancient")."""
from __future__ import annotations

from functools import lru_cache

from src.app import workspace
from src.report.regions_layer import regions


@lru_cache(maxsize=None)
def _regions(game: str) -> dict:
    return {"map": game, "regions": regions(game)}


def get(req):
    key = workspace.map_key(req.params["map"])
    if not workspace.map_ready(key):
        raise FileNotFoundError(f"no regions drawn for {key} yet")
    return 200, _regions(workspace.game_map(key)), None


ROUTES = [("GET", "/regions/<map>", get)]
