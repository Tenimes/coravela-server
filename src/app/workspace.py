"""Where the app keeps its teams on disk (CONTRACT.md, "Workspace on disk"): one folder per team with team.json, its
demos and its results, plus the background jobs. The server sets the root once at start (`--workspace`); every
module asks here for a path instead of building one, so a name from a URL can never leave the workspace."""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from src import config
from src.report import match_names

DEFAULT_ROOT = config.BASE_DIR.parent / "workspace"      # beside the repository: teams and demos are data, not code
_ROOT: Path = DEFAULT_ROOT

SIDES = ("T", "CT")
# the map pool the app shows, in order: (key in URLs and folders, name, the game's name). Only maps with a region
# file can be read; the others are shown as "coming"
MAPS = (("ancient", "Ancient", "de_ancient"), ("anubis", "Anubis", "de_anubis"), ("cache", "Cache", "de_cache"),
        ("dust2", "Dust2", "de_dust2"),
        ("inferno", "Inferno", "de_inferno"), ("mirage", "Mirage", "de_mirage"), ("nuke", "Nuke", "de_nuke"),
        ("train", "Train", "de_train"))
GENERAL = "general"          # results/general/<kind>.json: the map-independent kinds
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
# a published bundle (src/app/publish.py) is a workspace with this file at its root: {format, version, teams (the
# ids this deployment shows; any other team is not there)}. Its teams carry their rounds packed and the Ask chat's
# data (rounds_file, analyst_file) instead of demos
CLIENT_FILE = "client.json"
_CLIENT: dict | None = None


def set_root(path: Path | str) -> Path:
    global _ROOT, _CLIENT
    _ROOT = Path(path).resolve()
    client = _ROOT / CLIENT_FILE
    _CLIENT = json.loads(client.read_text(encoding="utf-8")) if client.is_file() else None
    return _ROOT


def served() -> bool:
    """The root is a published bundle (CLIENT_FILE): its rounds and the chat's data are read as published, no demo."""
    return _CLIENT is not None


_VIEWER = threading.local()


def set_viewer(teams: list[str] | None, name: str | None = None) -> None:
    """The logged-in user of this request (this thread, src/app/users.py): the teams he may see (None: no limit) and
    his name (the chat's own day of questions). The server sets it before each request and clears it after."""
    _VIEWER.teams, _VIEWER.name = teams, name


def viewer_name() -> str | None:
    return getattr(_VIEWER, "name", None)


def visible(team_id: str) -> bool:
    """A bundle shows only its client's teams; a workspace every team; a logged-in user only his own of those."""
    mine = getattr(_VIEWER, "teams", None)
    return (_CLIENT is None or team_id in (_CLIENT.get("teams") or [])) and (mine is None or team_id in mine)


def version() -> str:
    """The bundle's last publish (CLIENT_FILE's version), "" for a workspace."""
    return str((_CLIENT or {}).get("version") or "")


def root() -> Path:
    return _ROOT


def safe(name: str) -> str:
    """`name` if it is one plain path segment (letters, digits, _ . -, no leading dot), else ValueError."""
    if not isinstance(name, str) or not _NAME.match(name) or ".." in name:
        raise ValueError(f"not a valid name: {name!r}")
    return name


def game_map(key: str) -> str:
    """'ancient' or 'de_ancient' -> 'de_ancient' (ValueError for a map outside the pool)."""
    for k, _, game in MAPS:
        if key in (k, game):
            return game
    raise ValueError(f"unknown map: {key!r}")


def map_key(name: str) -> str:
    """'de_ancient' or 'ancient' -> 'ancient'."""
    for k, _, game in MAPS:
        if name in (k, game):
            return k
    raise ValueError(f"unknown map: {name!r}")


def map_ready(key: str) -> bool:
    """A map can be read once the region editor has drawn it."""
    return (config.DATABASE_DIR / "sub_regions" / f"{game_map(key)}_subregions.json").exists()


def maps() -> list[dict]:
    return [{"key": k, "name": n, "game": g, "ready": map_ready(k)} for k, n, g in MAPS]


def teams_dir() -> Path:
    return _ROOT / "teams"


def jobs_dir() -> Path:
    return _ROOT / "jobs"


def team_dir(team_id: str) -> Path:
    return teams_dir() / safe(team_id)


def team_json(team_id: str) -> Path:
    return team_dir(team_id) / "team.json"


def load_team(team_id: str) -> dict | None:
    if not visible(team_id):
        return None
    path = team_json(team_id)
    try:
        team = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except (OSError, json.JSONDecodeError):
        return None
    return _named(team) if isinstance(team, dict) else team


def _named(team: dict) -> dict:
    """Each demo's opponent as the overview names it when the demo's own team names were empty (match_names: the file
    name's other side, "MAGIC"), and its match_label without the "?" an older intake wrote for such a team."""
    demos = [d for d in team.get("demos", []) if d.get("file")]
    stems = [Path(d["file"]).stem for d in demos]
    names = match_names.opponents(stems, team.get("name"), {s: d.get("opponent") for s, d in zip(stems, demos)})
    for s, d in zip(stems, demos):
        d["opponent"] = names[s] or d.get("opponent") or ""
        label = d.get("match_label") or ""
        if "?" in label:
            sides, comma, day = label.partition(",")
            ours, _, theirs = sides.partition(" vs ")
            d["match_label"] = (f"{team.get('name') if ours == '?' else ours} vs "
                                f"{(d['opponent'] or 'unknown') if theirs == '?' else theirs}{comma}{day}")
    return team


def opponents(team: dict | None) -> dict[str, str]:
    """demo stem -> its opponent as load_team names it: what round_labels names the rounds by."""
    return {Path(d["file"]).stem: d["opponent"] for d in (team or {}).get("demos", []) if d.get("file") and d.get("opponent")}


def is_own(team: dict | None) -> bool:
    """team.json "own": true marks the coach's own team (designs/analyst_design.md 5); absent = false."""
    return bool(team and team.get("own") is True)


def own_teams() -> list[str]:
    """The ids of the workspace teams marked as our team, sorted."""
    base = teams_dir()
    if not base.exists():
        return []
    return sorted(p.parent.name for p in base.glob("*/team.json") if is_own(load_team(p.parent.name)))


def result_path(team_id: str, map_name: str, kind: str, side: str | None = None) -> Path:
    """results/<map>/<kind>_<side>.json, or results/general/<kind>.json for map == 'general'."""
    base = team_dir(team_id) / "results"
    if map_name == GENERAL:
        return base / GENERAL / f"{safe(kind)}.json"
    if side not in SIDES:
        raise ValueError("side must be T or CT")
    return base / map_key(map_name) / f"{safe(kind)}_{side}.json"


def rounds_dir(team_id: str) -> Path:
    return team_dir(team_id) / "rounds"


def rounds_file(team_id: str, stem: str, name: str) -> Path:
    """A published team's packed rounds: rounds/<demo stem>/<round>.json (the rounds API's answer), match.json."""
    return rounds_dir(team_id) / safe(stem) / safe(name)


def analyst_file(team_id: str, name: str) -> Path:
    """A published team's Ask chat data: analyst/rounds.pkl (the lookup API's), analyst/similar_<map>.pkl."""
    return team_dir(team_id) / "analyst" / safe(name)


def demo_path(team_id: str, demo: dict) -> Path:
    """A team's demo on disk: its copy in demos/, else the file it references (`path`, relative to the repository)."""
    own = team_dir(team_id) / "demos" / safe(demo["file"])
    if own.exists() or not demo.get("path"):
        return own
    ref = Path(demo["path"])
    return ref if ref.is_absolute() else config.BASE_DIR / ref
