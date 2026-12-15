"""The steps that turn one map's demos into the team's results (CONTRACT.md, "Result kinds"): each existing builder
CLI is run unchanged in its own process (python -m src.report.<builder> ...), so every result is exactly the JSON that
CLI writes today; the JSON is moved into results/<map>/<kind>_<side>.json and the HTML page it also writes is dropped.
Their caches (output/.cache, the play matching and nav caches) make a recompute after one more demo incremental where
the code allows: only the new demo is parsed.

The overview kinds (roles and pace for the whole team, map_overview per map and side) come from the overview's own
CLI, `python -m src.app.compute`, run once over all the team's demos when that package is there; it writes them into
results/ itself. Last, the replay's rounds of every demo are packed (`python -m src.app.pipeline.warm`), so the first
open of a round in the app is fast.

First of all, each demo's own reads are made once, demos in parallel (`python -m src.app.pipeline.prepare`, into the
same caches). Then the steps run up to parallel.workers() at once: a step waits only for the steps it is `after`
(indicators read the plan changes' result, formations the indicators' search; every step reads the prepared demos),
so maps, sides and builders run side by side. Each step is still its own process writing the same JSON as when they ran one by one."""
from __future__ import annotations

import importlib.util
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from src import config
from src.app import workspace



@dataclass
class Step:
    """One unit of a job: a command (python -m ...) whose outputs (file in its work folder -> destination) are moved
    into the results once it succeeds."""
    name: str
    argv: list[str]
    outputs: dict[str, Path] = field(default_factory=dict)
    weight: float = 1.0
    work: Path | None = None
    after: tuple[str, ...] = ()        # names of the steps that must end first (a name not in the job is ignored)


def _py(module: str, *args) -> list[str]:
    return [sys.executable, "-m", module, *map(str, args)]


def _weight(key: str, n_demos: int) -> float:
    """The step's expected seconds for n demos: its time at 10, grown as measured (APP_JOB_STEP_EXP)."""
    return config.APP_JOB_STEP_SEC[key] * (max(n_demos, 1) / 10) ** config.APP_JOB_STEP_EXP.get(key, 1.0)


def rel(path: Path) -> Path:
    """A demo as the builders name it in their results: relative to the repository (their working folder) when it is
    inside it ("data/a.dem", as the hand-run CLIs wrote it), else absolute."""
    path = Path(os.path.abspath(path))
    try:
        return path.relative_to(config.BASE_DIR)
    except ValueError:
        return path


def overview_available() -> bool:
    try:
        return importlib.util.find_spec("src.app.compute.__main__") is not None
    except ModuleNotFoundError:
        return False


PREPARE = "Prepare the demos"


def prepare_steps(demos: list[Path], roster_file: Path) -> list[Step]:
    """Each demo's own reads, in parallel (prepare.py), before every other step."""
    if not demos:
        return []
    return [Step(PREPARE, _py("src.app.pipeline.prepare", *map(rel, demos), "--roster", roster_file), {},
                 _weight("prepare", len(demos)))]


def map_name(map_key: str) -> str:
    return next((n for k, n, _ in workspace.MAPS if k == map_key), map_key)


def formation_step(map_key: str, side: str) -> str:
    """The name of a map's formations step (the economy waits for it: it reads formation_<side>.json)."""
    return f"{map_name(map_key)}: formations and player cards ({side})"


def map_steps(team_id: str, map_key: str, demos: list[Path], roster_file: Path, work: Path) -> list[Step]:
    """Every result of one map, both sides, in dependency order (indicators read plan changes)."""
    name = map_name(map_key)
    res = lambda kind, side: workspace.result_path(team_id, map_key, kind, side)       # noqa: E731
    team = (workspace.load_team(team_id) or {}).get("name")    # the demos' names cannot tell it against one opponent
    common = [*map(rel, demos), "--roster", roster_file, "--out", work, *(["--name", team] if team else [])]
    n = len(demos)
    plans = f"{name}: plan changes (T and CT)"
    steps = [Step(plans, _py("src.report.plan_changes", *common, "--side", "both"),
                  {f"plan_changes_{s}.json": res("plan_changes", s) for s in workspace.SIDES}, _weight("plan_changes", n), work)]
    for side in workspace.SIDES:      # the indicator search is kept for the formations' signs: it runs once
        steps.append(Step(f"{name}: indicators ({side})",
                          _py("src.report.indicators", *common, "--side", side, "--plan-changes", res("plan_changes", side),
                              "--keep-result", work / f"indicators_search_{side}.pkl"),
                          {f"indicators_{side}.json": res("indicators", side)}, _weight(f"indicators_{side}", n), work,
                          (PREPARE, plans)))
    facts = workspace.result_path(team_id, workspace.GENERAL, "facts")
    for side in workspace.SIDES:      # indicators v2's findings: read from the facts store, beside the search
        steps.append(Step(f"{name}: findings ({side})",
                          _py("src.layer3_reads.findings", *common, "--side", side, "--facts", facts),
                          {f"findings_{side}.json": res("findings", side)}, _weight(f"findings_{side}", n), work,
                          (PREPARE, f"{name}: indicators ({side})", FACTS)))
    for side in workspace.SIDES:
        steps.append(Step(formation_step(map_key, side),
                          _py("src.report.formation", *common, "--side", side,
                              "--indicators", work / f"indicators_search_{side}.pkl"),
                          {f"formation_{side}.json": res("formation", side)}, _weight(f"formation_{side}", n), work,
                          (PREPARE, f"{name}: indicators ({side})")))
        steps.append(Step(f"{name}: play matching ({side})", _py("src.report.playmatch", *common, "--side", side),
                          {f"playmatch_{side}.json": res("playmatch", side)}, _weight(f"playmatch_{side}", n), work))
    pushes = f"{name}: CT pushes"
    steps.append(Step(pushes, _py("src.report.ct_pushes", *common),
                      {"ct_pushes.json": res("ct_pushes", "CT")}, _weight("ct_pushes", n), work))
    for side in workspace.SIDES:      # the coach's questions: the facts, and the tabs' own pushes and plan changes
        steps.append(Step(f"{name}: the coach's questions ({side})",
                          _py("src.layer3_reads.findings.questions", *map(rel, demos), "--out", work, "--side", side,
                              "--facts", facts, "--pushes", res("ct_pushes", "CT"),
                              "--plan-changes", res("plan_changes", "T"), *(["--name", team] if team else [])),
                          {f"questions_{side}.json": res("questions", side)}, _weight("questions", n), work,
                          (PREPARE, FACTS, pushes, plans)))
    for s in steps:
        s.after = s.after or (PREPARE,)
    return steps


def overview_steps(team_id: str, demos: list[Path]) -> list[Step]:
    """roles, pace and every map's map_overview in one run; beside it the movement and the saves (src/app/compute/
    saves.py: saves_<side> per map); none when the overview package is not in the app."""
    if not overview_available() or not demos:
        return []
    results = workspace.team_dir(team_id) / "results"
    return [Step("Team: roles, pace and map overview",
                 _py("src.app.compute", *map(rel, demos), "--team", workspace.team_json(team_id), "--out", results),
                 {}, _weight("overview", len(demos)), None, (PREPARE,)), *movement_steps(team_id, demos),
            *saves_steps(team_id, demos)]


def movement_steps(team_id: str, demos: list[Path]) -> list[Step]:
    """How the team moves on each map, both sides (src/app/compute/movement.py): it reads the prepared demos only, so
    it runs beside the overview."""
    results = workspace.team_dir(team_id) / "results"
    return [Step("Team: movement", _py("src.app.compute.movement", *map(rel, demos), "--team", workspace.team_json(team_id),
                                       "--out", results), {}, _weight("movement", len(demos)), None, (PREPARE,))]


def saves_steps(team_id: str, demos: list[Path]) -> list[Step]:
    """Saves, retakes and post-plant holds on each map, both sides (src/app/compute/saves.py): the prepared demos only,
    so it runs beside the overview."""
    results = workspace.team_dir(team_id) / "results"
    return [Step("Team: saves, retakes and post-plants",
                 _py("src.app.compute.saves", *map(rel, demos), "--team", workspace.team_json(team_id), "--out", results),
                 {}, _weight("saves", len(demos)), None, (PREPARE,))]


def economy_steps(team_id: str, demos: list[Path], maps: list[str]) -> list[Step]:
    """The economy (src/app/compute/economy.py: buys, the buy from what the other side knows, plays by buy), after the
    formations of `maps` it reads (a map not rebuilt in this job keeps its formation result); none without demos."""
    if not demos:
        return []
    results = workspace.team_dir(team_id) / "results"
    after = (PREPARE, *(formation_step(m, side) for m in maps for side in workspace.SIDES))
    return [Step("Team: economy", _py("src.app.compute.economy", *map(rel, demos), "--team", workspace.team_json(team_id),
                                      "--out", results), {}, _weight("economy", len(demos)), None, after)]


FACTS = "Team: facts for the Ask chat"
REPLAY = "Replay: rounds ready to open"


def facts_steps(team_id: str, demos: list[Path], maps: list[str]) -> list[Step]:
    """The Ask chat's facts store (src/app/compute/facts.py: every round, player and event of the team's demos), after
    the formations of `maps` (it reads their formation, family and player cards), as the economy; then the chat's
    analyst data made ready from those facts and the replay's packed rounds (`python -m src.app.pipeline.warm
    --analyst`: the lookup API's rounds and the situation search's index, so a coach's first lookup or search does
    not wait for them); none without demos."""
    if not demos:
        return []
    results = workspace.team_dir(team_id) / "results"
    after = (PREPARE, *(formation_step(m, side) for m in maps for side in workspace.SIDES))
    return [Step(FACTS, _py("src.app.compute.facts", *map(rel, demos), "--team", workspace.team_json(team_id), "--out",
                            results), {}, _weight("facts", len(demos)), None, after),
            Step("Ask chat: the analyst's rounds ready", _py("src.app.pipeline.warm", "--analyst",
                                                             workspace.team_json(team_id)), {},
                 _weight("analyst", len(demos)), None, (FACTS, REPLAY))]


def replay_steps(demos: list[Path]) -> list[Step]:
    """The replay's packed rounds of every demo, made now rather than on the first open (cached: a known demo is quick)."""
    if not demos:
        return []
    return [Step(REPLAY, _py("src.app.pipeline.warm", *map(rel, demos)), {},
                 _weight("replay_rounds", len(demos)), None, (PREPARE,))]
