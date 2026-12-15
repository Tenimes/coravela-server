"""A team on disk (workspace/teams/<id>/: team.json, demos/, meta/, results/): read and changed under one lock per team,
written atomically, so the job thread and the API never see half a file.

team.json (CONTRACT.md) {id, name, tag, roster: [{steamid, name, stand_in?, replaces?}], demos: [{file, map, opponent,
date, added, rounds, score?, event?, path?}], updated} plus `roster_confirmed` (the founder said yes), `job` (the
team's latest job, so the Demos page finds it again after a reload) and `own` (the coach's own team; absent = false).
meta/<stem>.json is each demo's intake metadata."""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from src import config
from src.app import workspace
from src.app.pipeline import roster as rosters

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def write_json(path: Path, value) -> None:
    """Atomic: a reader sees the old file or the new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(value, indent=1), encoding="utf-8")
    # Windows refuses to replace a file someone has open for that instant (the page's poll, a viewer): try again
    tries = config.APP_JSON_REPLACE_TRIES
    for attempt in range(tries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == tries - 1:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(config.APP_JSON_REPLACE_WAIT_SEC * (attempt + 1))


def lock(team_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(team_id, threading.Lock())


def update(team_id: str, change: Callable[[dict], None]) -> dict:
    """Load team.json, apply `change` in place, stamp and write it; the new team."""
    with lock(team_id):
        team = workspace.load_team(team_id)
        if team is None:
            raise FileNotFoundError(f"no team {team_id!r}")
        change(team)
        write_json(workspace.team_json(team_id), team)
        return team


def get(team_id: str) -> dict:
    team = workspace.load_team(team_id)
    if team is None:
        raise FileNotFoundError(f"no team {team_id!r}")
    return team


def listing() -> list[dict]:
    """GET /teams: [{id, name, tag, demos, maps, updated, job, own}]."""
    base = workspace.teams_dir()
    out = []
    for path in sorted(base.glob("*/team.json")) if base.exists() else []:
        team = workspace.load_team(path.parent.name)
        if team:
            demos = team.get("demos", [])
            out.append({"id": team.get("id", path.parent.name), "name": team.get("name", ""), "tag": team.get("tag", ""),
                        "demos": len(demos), "maps": sorted({d["map"] for d in demos if d.get("map")}),
                        "updated": team.get("updated"), "job": team.get("job"), "own": workspace.is_own(team)})
    return out


def meta_path(team_id: str, stem: str) -> Path:
    return workspace.team_dir(team_id) / "meta" / f"{workspace.safe(stem)}.json"


def metas(team_id: str, team: dict) -> list[dict]:
    out = []
    for d in team.get("demos", []):
        path = meta_path(team_id, Path(d["file"]).stem)
        if path.exists():
            out.append(json.loads(path.read_text(encoding="utf-8")))
    return out


def played(team_id: str, team: dict) -> dict:
    """{"matches": n, "maps": n, "by": {steamid: {"matches", "maps"}}}: how many of the team's matches and maps each
    player is in (a map recorded in parts counted once), for the founder to check the roster against."""
    meta = {m["file"]: m for m in metas(team_id, team)}
    every, by = set(), {}
    for d in team.get("demos", []):
        key = (d.get("match") or d["file"], d.get("map_no"))
        every.add(key)
        for side in meta.get(d["file"], {}).get("teams", []):
            for p in side.get("players", []):
                by.setdefault(p["steamid"], set()).add(key)
    count = lambda keys: {"matches": len({k[0] for k in keys}), "maps": len(keys)}
    return count(every) | {"by": {sid: count(keys) for sid, keys in by.items()}}


def new_id(name: str) -> str:
    base = rosters.slug(name)
    team_id, k = base, 2
    while workspace.team_dir(team_id).exists():
        team_id, k = f"{base}-{k}", k + 1
    return team_id


def demo_entry(meta: dict, team_roster: list[dict], path: Path | None) -> dict:
    """One team.json demo row from its metadata (`path`: a referenced file outside the team's demos folder)."""
    ids = {p["steamid"] for p in team_roster}
    teams = sorted(meta.get("teams", []), key=lambda t: -len(ids & {p["steamid"] for p in t["players"]}))
    entry = {"file": meta["file"], "map": workspace.map_key(meta["map"]) if _known_map(meta["map"]) else meta["map"],
             "opponent": rosters.opponent_of(meta, team_roster), "date": meta.get("date") or _day(meta.get("recorded")),
             "added": now(), "rounds": meta.get("rounds"), "event": meta.get("event", "")}
    if meta.get("sha256"):
        entry["sha256"] = meta["sha256"]           # an upload of the same demo again is found by its content
    if len(teams) == 2:
        entry["score"] = f"{teams[0].get('wins', 0)}-{teams[1].get('wins', 0)}"
    if path is not None:
        entry["path"] = _ref(path)
    return entry


def _day(epoch: float | None) -> str | None:
    """The day a demo was recorded (its file time in the archive), when the event's date is not known."""
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%d") if epoch else None


def _known_map(name: str) -> bool:
    try:
        workspace.map_key(name)
        return True
    except ValueError:
        return False


def _ref(path: Path) -> str:
    """A referenced demo: relative to the repository when inside it (as the fixture writes it), else absolute."""
    path = Path(os.path.abspath(path))
    try:
        return path.relative_to(config.BASE_DIR).as_posix()
    except ValueError:
        return str(path)


def merge_roster(current: list[dict], proposal: list[dict]) -> list[dict]:
    """A confirmed roster stays as the founder set it; players the proposal finds that it lacks join as stand-ins."""
    have = {p["steamid"] for p in current}
    extra = [{**p, "stand_in": True} for p in proposal if p["steamid"] not in have]
    return current + extra


def demo_paths(team_id: str, team: dict, map_key: str | None = None) -> list[Path]:
    return [workspace.demo_path(team_id, d) for d in team.get("demos", []) if map_key is None or d.get("map") == map_key]


def maps_of(team: dict) -> list[str]:
    return sorted({d["map"] for d in team.get("demos", []) if d.get("map") and _known_map(d["map"])})


def ready_maps_of(team: dict) -> list[str]:
    """The team's maps that can be read (a region file drawn); demos on the others are stored until then."""
    return [m for m in maps_of(team) if workspace.map_ready(m)]


def dir_size(path: Path) -> int:
    """Bytes of the files under `path` (links not followed)."""
    total = 0
    for base, _, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(base, name)).st_size
            except OSError:
                pass
    return total


def disk_used(team_id: str) -> int:
    """The team's folder on disk (demos, metadata, results): what its quota counts."""
    return dir_size(workspace.team_dir(team_id))


def remove_map_results(team_id: str, map_key: str) -> None:
    """A map without demos left keeps no results."""
    shutil.rmtree(workspace.team_dir(team_id) / "results" / workspace.map_key(map_key), ignore_errors=True)
