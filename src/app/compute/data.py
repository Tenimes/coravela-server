"""One team's rounds over its demos, read once for every overview analysis (roles.py, pace.py, map_overview.py).

Per map: the team's T rounds (`t`) and CT rounds (`ct`, where the round's T side is the other team and `.ct` is the
team), the T rounds read by layer 2 (`reads`: the team's own playbook fit; the other teams' T rounds read with one fit
pooled over them), and every round's plan on each side (`plan`), the indicators' family rule (layer 3's
indicators/levels.py `shape`) applied to the round's OWN setup formation (formation matching's setup moment), so the
team and the other teams are read by the same rule. "Other teams" are the opponents in the same demos, on the same
side. The team's players are the roster plus its stand-ins: a player outside the roster who played
VIEWER_STANDIN_ROUNDS or more of the team's rounds."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import numpy as np

from src import config
from src.app import workspace
from src.layer2_round.demo_rounds import player_names, team_ct_rounds, team_t_rounds
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.model import TRound
from src.layer2_round.round_reading import RoundReading
from src.layer2_round.tactical_map import load_tactical_map
from src.layer3_reads.indicators.levels import STACKS, area_groups, shape
from src.layer3_reads.indicators.words import _kind
from src.layer3_reads.playbook import analyze_team
from src.layer3_reads.playmatch import formation as fm
from src.layer3_reads.playmatch.formation_result import read_play
from src.layer3_reads.playmatch.formation_setup import moments
from src.layer3_reads.playmatch.load import SIDES, load as load_plays
from src.layer3_reads.playmatch.result import read_roster
from src.pipeline import load_demo_bundle
from src.report import match_names


@dataclass
class MapRounds:
    """One map's rounds of the team (module doc). Round keys are "<demo stem>:<round>"."""
    map_name: str
    demos: list[str]
    t: list[TRound]
    ct: list[TRound]
    reads: dict[str, RoundReading] = field(default_factory=dict)        # every T round: the team's and the others'
    plan: dict[tuple[str, str], str] = field(default_factory=dict)      # (round key, side) -> plan family key
    setup: dict[tuple[str, str], tuple[float, str]] = field(default_factory=dict)   # ... -> (setup moment, its rule)
    opponents: dict[str, str | None] = field(default_factory=dict)      # demo stem -> the other team's name
    paths: list[Path] = field(default_factory=list)                     # the demo files


@dataclass
class TeamRounds:
    name: str
    roster: frozenset[str]
    standins: frozenset[str]
    names: dict[str, str]
    maps: dict[str, MapRounds]

    @property
    def players(self) -> frozenset[str]:
        return self.roster | self.standins

    def who(self, p: str) -> str:
        return self.names.get(p, p)


def demo_of(key: str) -> str:
    return key.rsplit(":", 1)[0]


def load(demos: list[Path], roster: set[str], name: str | None = None,
         opponents: dict[str, str] | None = None, light: bool = False) -> TeamRounds:
    """Memoised per (demos, roster): the CLIs of one process share one read. `light`: the rounds only, without layer
    2's reads and the plans (`reads`, `plan`, `setup` stay empty), for an analysis that needs neither."""
    return _load(tuple(sorted(Path(d) for d in demos)), frozenset(roster), name,
                 tuple(sorted((opponents or {}).items())), light)


@lru_cache(maxsize=4)
def _load(demos: tuple[Path, ...], roster: frozenset[str], name: str | None, opponents: tuple,
          light: bool = False) -> TeamRounds:
    by_map: dict[str, list[Path]] = {}
    rounds: dict[str, tuple[list, list]] = {}
    names: dict[str, str] = {}
    for d in demos:
        b = load_demo_bundle(d)
        geo = nav_geometry(load_tactical_map(b.map_name))
        by_map.setdefault(b.map_name, []).append(d)
        t, ct = rounds.setdefault(b.map_name, ([], []))
        t += team_t_rounds(b, set(roster), geo, tag=d.stem)
        ct += team_ct_rounds(b, set(roster), geo, tag=d.stem)
        names |= player_names([b])
    count = Counter(p for t, ct in rounds.values() for r in t for p in r.players)
    count.update(p for t, ct in rounds.values() for r in ct for p in r.ct.players)
    standins = frozenset(p for p, k in count.items() if p not in roster and k >= config.VIEWER_STANDIN_ROUNDS)
    team = name or _team_name([d.stem for d in demos])
    given = match_names.opponents([d.stem for d in demos], team, dict(opponents))     # all the team's names tell it
    maps = {m: _map(m, by_map[m], *rounds[m], roster, team, given, light) for m in by_map}
    return TeamRounds(team or "the team", roster, standins, names, maps)


def _map(map_name: str, demos: list[Path], t: list[TRound], ct: list[TRound], roster: frozenset[str],
         team: str | None, given: dict[str, str | None], light: bool = False) -> MapRounds:
    geo = nav_geometry(load_tactical_map(map_name))
    mr = MapRounds(map_name, [d.stem for d in demos], t, ct, paths=list(demos))
    for rounds in () if light else (t, ct):     # the team's own fit; the other teams' T rounds pooled into one fit
        if rounds:
            mr.reads |= {rd.key: rd for rd in analyze_team(rounds, geo).readings}
    if not light:
        mr.plan, mr.setup = plans(demos, set(roster), map_name)
    mr.opponents = {d.stem: given.get(d.stem) for d in demos}
    return mr


def plans(demos: list[Path], roster: set[str], map_name: str
          ) -> tuple[dict[tuple[str, str], str], dict[tuple[str, str], tuple[float, str]]]:
    """(round key, side) -> the plan family key of the round's own setup formation, and -> its setup moment with the
    rule that set it (formation_setup.py: T "hit", CT "hold", else "slow" / "fixed"), both teams, both sides."""
    tmap = load_tactical_map(map_name)
    areas = fm.build_areas(tmap, nav_geometry(tmap).rn)
    groups = area_groups(map_name)
    mom = moments(demos)
    out, when = {}, {}
    for side in SIDES:
        team, other, _, _ = load_plays(demos, roster, side)
        for p in team + other:
            m = mom.get((p.key, side))
            rd = read_play(p, m, areas)
            out[(p.key, side)] = shape(fm.counts(fm.decode(rd.setup, areas), areas), areas.names, groups)
            if m is not None:
                when[(p.key, side)] = (m.setup_t, m.rule)
    return out, when


def plan_label(key: str, side: str) -> str:
    """A plan family key ("B", "default spread", ...) as the pages name it: "B stack" on T, "B-heavy" on CT."""
    word = _kind(STACKS.get(key, key), side) or key
    return word[:1].upper() + word[1:]


def _team_name(stems: list[str]) -> str | None:
    """The team named in every demo file name ("<event>_<team>-vs-<team>-m<N>-<map>"), upper case."""
    sets = []
    for s in stems:
        parts = s.lower().rsplit("_", 1)[-1].split("-vs-")
        if len(parts) != 2:
            return None
        tail = [x for x in parts[1].split("-") if not (x[:1] == "m" and x[1:].isdigit())][:-1]
        sets.append({parts[0], "-".join(tail)})
    common = set.intersection(*sets) if sets else set()
    return common.pop().replace("-", " ").upper() if len(common) == 1 else None


# ── small statistics shared by the analyses ─────────────────────────────────

def spread(values: list[float]) -> dict:
    """n, median and the middle half (quartiles), in seconds rounded to 0.1; nothing but n when empty."""
    v = [float(x) for x in values if x is not None and np.isfinite(x)]
    if not v:
        return {"n": 0}
    q1, med, q3 = np.percentile(v, [25, 50, 75])
    return {"n": len(v), "median": round(float(med), 1), "q1": round(float(q1), 1), "q3": round(float(q3), 1)}


def rate(k: int, n: int) -> dict:
    return {"k": int(k), "n": int(n), "share": round(k / n, 3) if n else None}


# ── command line, shared by the three CLIs ─────────────────────────────────

def parser(prog: str, doc: str) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog=prog, description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("demos", nargs="*", type=Path, help="default with --team: the demos team.json lists")
    ap.add_argument("--roster", type=Path, help="the team's steamids, comma or newline separated")
    ap.add_argument("--team", type=Path, help="the workspace's team.json (roster, name, opponents, demos) instead of --roster")
    ap.add_argument("--name", help="the team's name on the page (default: from team.json or the demo file names)")
    ap.add_argument("--out", type=Path, help="the team's results folder (default with --team: results/ beside team.json)")
    return ap


def team_from_args(args: argparse.Namespace, light: bool = False) -> TeamRounds:
    """The team the arguments name; with --team, the demos and --out default to the workspace team's (so the
    command needs no path but team.json's, on any machine). `light`: see load()."""
    if args.team:
        tj = json.loads(args.team.read_text(encoding="utf-8"))
        roster = {str(p["steamid"]) for p in tj.get("roster", []) if not p.get("stand_in")}
        opp = {Path(d["file"]).stem: d.get("opponent") for d in tj.get("demos", []) if d.get("opponent")}
        args.demos = args.demos or team_demos(args.team, tj)
        args.out = args.out or args.team.parent / "results"
        if not args.demos:
            raise SystemExit(f"none of the demos {args.team} lists is on disk")
        return load(args.demos, roster, args.name or tj.get("name"), opp, light)
    if not args.roster or not args.demos or not args.out:
        raise SystemExit("give the demos, --roster and --out, or --team")
    return load(args.demos, read_roster(args.roster), args.name, light=light)


def team_demos(team_file: Path, tj: dict) -> list[Path]:
    """The demos a workspace team.json lists that are on disk (its own copy in demos/, else the file it references),
    found through the workspace whose teams/<id>/team.json this is."""
    workspace.set_root(team_file.resolve().parents[2])
    found = [workspace.demo_path(tj["id"], d) for d in tj.get("demos", [])]
    return [p for p in found if p.exists()]


def stamp(team: TeamRounds, kind: str) -> dict:
    return {"kind": kind, "team": team.name, "built": datetime.now().isoformat(timespec="seconds"),
            "roster": sorted(team.roster), "standins": sorted(team.standins)}


def write(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    print(f"[{data.get('kind', 'result')}] -> {path} ({path.stat().st_size / 1e3:.0f} kB)")
    return path


def map_key(map_name: str) -> str:
    """'de_ancient' -> 'ancient' (the workspace's folder and URL name)."""
    return map_name.removeprefix("de_")
