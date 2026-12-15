"""The Formations view's server side (src/app/static/views/formations.js): what the formation page
(src/report/formation_page.py) works out in Python before its script runs, for the app's view. The result itself is
the unchanged formation JSON (GET /api/teams/<id>/results/<map>/formation?side=T); this adds, per result:

  areas      the formation areas at radar pixels (overlay.area_labels, as the page's minimap draws them)
  labels     each round key (the team's and the other teams') as "vs MOUZ m1 R7" (match_names.round_labels)
  families   per How alike setting, the setups grouped into the indicators' families (layer 3's levels.coarse:
             "B stack (Ramp/Cave)", "default spread", ...), each named in the coach's words (indicators.words.play)
  words      the pages' shared words script (glossary.words_js: the clock, the verdicts, the badges)
  constants  the page's: sync lead, page lead, team size, the setup moment in words, the reading guide
  stale_areas  the result's areas the map's regions no longer name (a result built before they were renamed)

GET /api/formations/<team>/<map>/<side>   -> the above, from the team's formation_<side>.json
GET /api/formations/radar/<map>           -> the map's radar image (PNG), for the mini-maps
"""
from __future__ import annotations

import json
from pathlib import Path

from src import config
from src.app import workspace
from src.layer3_reads.indicators import levels as lv
from src.layer3_reads.indicators.result import team as team_of
from src.layer3_reads.indicators.words import ct_raw, play
from src.layer3_reads.playmatch.formation_result import dead_before
from src.replay.builder import RADAR_PX
from src.report.formation_page import lede
from src.report.glossary import other_teams_line, verdict_rule, words_js
from src.report.overlay import MOMENT, area_labels
from src.report.playmatch_page import round_labels

def family_words(name: str, side: str, transit: list[str]) -> str:
    """A family's name as a heading: "B stack (Ramp/Cave)" -> "B stack (Ramp and Cave)", CT "B-heavy plan (...)"
    without its transit areas (indicators.words.play's noun, its article dropped)."""
    raw = ct_raw(name, transit) if side == "CT" else name
    noun = play("coarse", raw, side)["noun"]
    for article in ("the ", "an ", "a "):
        if noun.startswith(article):
            noun = noun[len(article):]
            break
    return noun[:1].upper() + noun[1:]


def families(result: dict, groups: dict[str, str]) -> list[dict]:
    """Per How alike setting (result["types"][k]): the families in levels.coarse's order, each with its name, key,
    its setups (type indices, biggest first) and its rounds in no setup at that setting (one-offs)."""
    plays, side = result["plays"], result["side"]
    names = [a["name"] for a in result["areas"]]
    own = [p["setup"] for p in plays]
    transit = list((result.get("cards") or {}).get("transit") or [])
    out = []
    for types in result["types"]:
        type_of = [-1] * len(plays)
        for t, x in enumerate(types):
            for i, _ in x["members"]:
                type_of[i] = t
        level = lv.coarse(type_of, [plays[x["medoid"]]["setup"] for x in types], own, names, groups)
        loose = [[i for i, (t, y) in enumerate(zip(type_of, level.y)) if t < 0 and y == f] for f in range(len(level.names))]
        out.append([{"key": key, "name": family_words(name, side, transit), "raw": name,
                     "types": sorted(ts, key=lambda t: -len(types[t]["members"])), "loose": lo}
                    for key, name, ts, lo in zip(level.keys, level.names, level.types, loose)])
    return out


def team_name(result: dict) -> str:
    """The scouted team's short name from the demos' names (the formation page's rule), else "this team"."""
    name = team_of([Path(d).stem for d in result.get("demos", [])])
    return "this team" if name == "they" else name


def view_meta(result: dict, team: str | None = None, names: dict[str, str] | None = None) -> dict:
    """Everything the view needs beside the result (module doc); `team`: the app's name for the team, else the
    demos' (the formation page's rule); `names`: demo stem -> opponent, the app's (workspace.opponents)."""
    side, fr = result["side"], result.get("field_rounds") or {}
    team = team or team_name(result)
    keys = [p["key"] for p in result["plays"]] + list(fr)
    matches = len({k.rsplit(":", 1)[0] for k in keys[:len(result["plays"])]})
    groups = lv.area_groups(result["map"])
    return {"side": side, "map": result["map"], "team": team, "rpx": RADAR_PX,
            "areas": area_labels(result["map"], result["areas"]), "labels": round_labels(keys, names),
            "families": families(result, groups),
            # areas the map's regions no longer name: the result is older than the regions (a family rule then
            # misses their players), the view says so and asks for a rebuild
            "stale_areas": [a["name"] for a in result["areas"] if a["name"] not in groups],
            "lead": float(config.PLAYMATCH_PAGE_LEAD_SEC),
            "sync": float(result["config"].get("PLAYMATCH_SYNC_LEAD_SEC", config.PLAYMATCH_SYNC_LEAD_SEC)),
            "size": config.TEAM_SIZE, "moment": MOMENT[side], "dead_before": dead_before(side),
            "lede": lede(result), "rule": verdict_rule(team),
            "others": other_teams_line(team, len(result["plays"]), len(result.get("field_keys") or []), matches),
            "words_js": words_js(team, side)}


def radar_png(map_name: str) -> bytes | None:
    """The map's radar image (awpy's, as the replay builder embeds it), None when the map has none."""
    from awpy.data import MAPS_DIR
    path = Path(MAPS_DIR) / f"{workspace.game_map(map_name)}.png"
    return path.read_bytes() if path.is_file() else None


def meta(req):
    """GET /api/formations/<team>/<map>/<side>: view_meta of the team's formation_<side>.json."""
    tid, side = req.params["team"], req.params["side"].upper()
    path = workspace.result_path(tid, req.params["map"], "formation", side)
    if not path.is_file():
        return 404, {"error": f"{path.name} is not computed yet", "missing": True}, None
    team = workspace.load_team(tid) or {}
    return 200, view_meta(json.loads(path.read_text(encoding="utf-8")), team.get("name"), workspace.opponents(team)), None


def radar(req):
    """GET /api/formations/radar/<map>: the radar PNG."""
    png = radar_png(req.params["map"])
    if png is None:
        raise FileNotFoundError(f"no radar image for {req.params['map']}")
    return 200, png, "image/png"


ROUTES = [("GET", "/formations/radar/<map>", radar), ("GET", "/formations/<team>/<map>/<side>", meta)]
