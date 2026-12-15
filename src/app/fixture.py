"""The dev fixture: team FUT in the workspace, so every view can be built before the pipeline writes real teams.

    python -m src.app.fixture [--workspace workspace] [--from DIR] [--roster roster.txt]

It writes workspace/teams/fut/team.json (the roster: the five regulars, plus every stand-in the results name; the ten
FUT demos in data/ as references, not copies, each with its date, rounds and score from the parsed demo when it is on
disk) and copies the results the CLIs already wrote (DIR/formation_T.json, ...) to results/ancient/<kind>_<side>.json.
Then it runs the overview (`python -m src.app.compute --team ...`: roles, pace, map overview) and the saves
(`python -m src.app.compute.saves`), so every tab has its result. Without --from it keeps the builders' results already in the workspace; without --roster the regulars are
the workspace team's. Run it again any time: it rewrites those files and leaves the rest."""
from __future__ import annotations

import argparse
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from src.app import workspace
from src.app.pipeline import intake
from src.app.pipeline.teams import demo_entry

# where the integration run left FUT's results and roster in the dev container; used only when it is there
SCRATCH = Path("/tmp/claude-0/-home-claude/e69baa5b-91ac-5f3c-b184-4c5515e9c034/scratchpad")
TEAM = {"id": "fut", "name": "FUT", "tag": "FUT"}
MAP = "ancient"
# results/<map>/<kind>_<side>.json <- the CLI's file name
RESULTS = {("formation", "T"): "formation_T.json", ("formation", "CT"): "formation_CT.json",
           ("indicators", "T"): "indicators_T.json", ("indicators", "CT"): "indicators_CT.json",
           ("ct_pushes", "CT"): "ct_pushes.json",
           ("plan_changes", "T"): "plan_changes_T.json", ("plan_changes", "CT"): "plan_changes_CT.json",
           ("playmatch", "T"): "playmatch_T.json", ("playmatch", "CT"): "playmatch_CT.json"}
_MATCH = re.compile(r"^(?P<a>.+?)-vs-(?P<b>.+?)-m\d+-(?P<map>[a-z0-9]+)$")


def opponent(stem: str, team: str = TEAM["id"]) -> str:
    """'ewc-2026_fut-vs-mouz-m1-ancient' -> 'mouz' (the side of the file name that is not `team`)."""
    m = _MATCH.match(stem.rsplit("_", 1)[-1])
    if not m:
        return ""
    return m["b"] if m["a"] == team else m["a"]


def roster(steamids: list[str], formation: dict) -> list[dict]:
    """The regulars in the roster file's order, then the stand-ins the results name, each with a name."""
    names, standins = {}, []
    for p in (formation.get("players") or {}).get("players", []):
        if p.get("id") and p.get("name"):
            names.setdefault(str(p["id"]), p["name"])
            if p.get("standin") and str(p["id"]) not in standins:
                standins.append(str(p["id"]))
    out = [{"steamid": s, "name": names.get(s, s)} for s in steamids]
    out += [{"steamid": s, "name": names[s], "stand_in": True} for s in standins if s not in steamids]
    return out


def demos(formation: dict, added: str) -> list[dict]:
    out = []
    for ref in formation.get("demos", []):
        path = Path(ref)
        out.append({"file": path.name, "map": MAP, "opponent": opponent(path.stem), "added": added,
                    "path": path.as_posix() if not path.is_absolute() else str(path)})
    return out


def describe(demo: dict, team_roster: list[dict]) -> dict:
    """The demo row with its date, rounds, event and score (the team's rounds first) read from the parsed demo, as the
    pipeline's intake writes them; unchanged when the file is not on disk."""
    path = workspace.demo_path(TEAM["id"], demo)
    if not path.exists():
        return demo
    entry = demo_entry(intake.read(path), team_roster, None)
    return {**demo, **{k: entry[k] for k in ("date", "rounds", "event", "score") if k in entry}}


def build(src: Path | None, roster_file: Path | None) -> Path:
    """team.json and the copied results; `src` None keeps the results in the workspace, `roster_file` None the
    workspace team's regulars."""
    source = src / RESULTS[("formation", "T")] if src else workspace.result_path(TEAM["id"], MAP, "formation", "T")
    if not source.exists():
        raise SystemExit(f"no formation result at {source}: give --from (the folder of the CLIs' results)")
    formation = json.loads(source.read_text(encoding="utf-8"))
    now = datetime.now().isoformat(timespec="seconds")
    team_roster = roster(regulars(roster_file), formation)
    team = {**TEAM, "roster": team_roster, "demos": [describe(d, team_roster) for d in demos(formation, now)],
            "updated": now}
    missing = [d["file"] for d in team["demos"] if not workspace.demo_path(TEAM["id"], d).exists()]
    for (kind, side), name in RESULTS.items() if src else ():
        target = workspace.result_path(TEAM["id"], MAP, kind, side)
        target.parent.mkdir(parents=True, exist_ok=True)
        if (src / name).exists():
            shutil.copyfile(src / name, target)
        else:
            print(f"  not found, skipped: {src / name}")
    path = workspace.team_json(TEAM["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(team, indent=2), encoding="utf-8")
    if missing:
        print(f"  {len(missing)} demo files not on disk (the views that need rounds will say so): {', '.join(missing)}")
    return path


def regulars(roster_file: Path | None) -> list[str]:
    """The regulars' steamids: the roster file's lines, else the workspace team's players not marked a stand-in."""
    if roster_file:
        return [line.strip() for line in roster_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    team = workspace.load_team(TEAM["id"])
    if not team:
        raise SystemExit("no team FUT in the workspace yet: give --roster (one steamid per line, the regulars)")
    return [str(p["steamid"]) for p in team.get("roster", []) if not p.get("stand_in")]


def _default(path: Path) -> Path | None:
    return path if path.exists() else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.app.fixture", description=__doc__.splitlines()[0])
    ap.add_argument("--workspace", default=str(workspace.DEFAULT_ROOT))
    ap.add_argument("--from", dest="src", type=Path, default=_default(SCRATCH / "integration2"),
                    help="the folder of the CLIs' results (default: keep the workspace's)")
    ap.add_argument("--roster", type=Path, default=_default(SCRATCH / "roster.txt"),
                    help="one steamid per line, the regulars (default: the workspace team's)")
    args = ap.parse_args(argv)
    workspace.set_root(args.workspace)
    path = build(args.src, args.roster)
    team = json.loads(path.read_text(encoding="utf-8"))
    print(f"team {team['name']}: {len(team['roster'])} players, {len(team['demos'])} demos -> {path}")
    if any(workspace.demo_path(TEAM["id"], d).exists() for d in team["demos"]):
        from src.app.compute.__main__ import main as overview     # layers 2 and 3: only when it runs
        overview(["--team", str(path)])
        from src.app.compute.movement import main as movement     # the same read of the demos (data.load is memoised)
        movement(["--team", str(path)])
        from src.app.compute.economy import main as economy
        economy(["--team", str(path)])
        from src.app.compute.saves import main as saves
        saves(["--team", str(path)])
    else:
        print("  no demo on disk: the overview (roles, pace, map overview) is not computed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
