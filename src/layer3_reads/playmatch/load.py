"""Demos -> plays, the team's and the field's on one side (designs/play_match_design.md, section 1).

Each demo is read once into every round's plays on both sides, for both of its teams, and cached under
output/.cache (playmatch_<demo stem>_<hash>.pkl); the hash covers the demo (path and mtime), the code that builds
the plays, the region polygons and the config they read (not the distance's), so a warm run never rebuilds a round.
The roster then only picks which plays are the team's: its rounds on the side; the field is the opponents' rounds on
that side."""
from __future__ import annotations

import hashlib
import pickle
import time
from dataclasses import dataclass, replace
from pathlib import Path

from src import config
from src.data.subregions import SUB_REGIONS_DIR
from src.layer2_round import demo_rounds, model as round_model
from src.layer2_round.demo_rounds import player_names, rosters, team_ct_rounds, team_t_rounds
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.tactical_map import load_tactical_map
from src.layer3_reads.playmatch import describe as describe_mod, model, segment
from src.layer3_reads.playmatch.describe import describe
from src.layer3_reads.playmatch.model import Play
from src.pipeline import load_demo_bundle
from src.parsing.stamp import demo_stamp

SIDES = ("T", "CT")
# what the cached plays are built from: a change to any of these files rebuilds them
_SOURCES = [Path(m.__file__) for m in (model, segment, describe_mod, demo_rounds, round_model)] + [Path(__file__)]
# the config they read (the distance's PLAYMATCH_* values are not here: tuning them must not rebuild plays)
_CONFIG = ("PLAYMATCH_HZ", "TACTICS_SAMPLE_HZ", "TACTICS_ROSTER_MIN_OVERLAP", "TACTICS_PRESENT_GAP_SEC", "TEAM_SIZE",
           "HALFTIME_ROUND")


@dataclass
class DemoPlays:
    """One demo's plays: per first-half team ("starts_T" / "starts_CT") and side, that team's plays (one a round)."""
    map_name: str
    teams: dict[str, frozenset[str]]
    plays: dict[tuple[str, str], list[Play]]
    names: dict[str, str]


def load(demos: list[Path], roster: set[str], side: str) -> tuple[list[Play], list[Play], dict[str, str], str]:
    """(team plays, field plays, steamid -> name, map name) over the demos, on `side`."""
    start = time.perf_counter()
    team, field, names, maps, built = [], [], {}, set(), 0
    for path in demos:
        dp, fresh = _demo_plays(Path(path))
        built += fresh
        ours = max(dp.teams, key=lambda k: len(dp.teams[k] & roster))
        theirs = next(k for k in dp.teams if k != ours)
        team += [replace(p, team="team") for p in dp.plays[(ours, side)]]
        field += [replace(p, team="field") for p in dp.plays[(theirs, side)]]
        names.update(dp.names)
        maps.add(dp.map_name)
    if len(maps) > 1:
        raise ValueError(f"the demos are on several maps: {sorted(maps)}")
    print(f"[playmatch] {len(demos)} demos ({built} built, {len(demos) - built} from cache): {len(team)} team and "
          f"{len(field)} field {side} plays in {time.perf_counter() - start:.1f} s", flush=True)
    return team, field, names, maps.pop() if maps else ""


def opponents(demos: list[Path], roster: set[str]) -> dict[str, frozenset[str]]:
    """Demo stem -> the other team's steamids (the field's roster in that demo), as `load` tells the teams apart."""
    out = {}
    for path in demos:
        dp, _ = _demo_plays(Path(path))
        ours = max(dp.teams, key=lambda k: len(dp.teams[k] & roster))
        out[Path(path).stem] = next(v for k, v in dp.teams.items() if k != ours)
    return out


def _demo_plays(path: Path) -> tuple[DemoPlays, bool]:
    cache = config.OUTPUT_DIR / ".cache" / f"playmatch_{path.stem}_{_key(path)}.pkl"
    if cache.exists():
        with open(cache, "rb") as f:
            return pickle.load(f), False
    dp = build(path)
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        pickle.dump(dp, f, protocol=pickle.HIGHEST_PROTOCOL)
    tmp.replace(cache)
    return dp, True


def build(path: Path) -> DemoPlays:
    """Every round of the demo described on both sides. A round the first team plays T is that team's T plays and
    the second team's CT plays (its `.ct` track), and the other way round."""
    bundle = load_demo_bundle(path)
    tmap = load_tactical_map(bundle.map_name)
    geo = nav_geometry(tmap)
    teams = rosters(bundle)
    names = player_names([bundle])
    first, second = teams                     # "starts_T", "starts_CT"
    tag = path.stem
    plays: dict[tuple[str, str], list[Play]] = {(k, s): [] for k in teams for s in SIDES}
    for t_team, ct_team, rounds in ((first, second, team_t_rounds(bundle, set(teams[first]), geo, tag=tag)),
                                    (second, first, team_ct_rounds(bundle, set(teams[first]), geo, tag=tag))):
        for r in rounds:
            plays[(t_team, "T")].append(describe(r, "T", "team", tmap, names))
            plays[(ct_team, "CT")].append(describe(r, "CT", "team", tmap, names))
    return DemoPlays(bundle.map_name, dict(teams), plays, names)


def _key(path: Path) -> str:
    h = hashlib.sha1()
    h.update(demo_stamp(path).encode())
    for src in _SOURCES + sorted(SUB_REGIONS_DIR.glob("*_subregions.json")):
        h.update(src.read_bytes())
    for name in _CONFIG:
        h.update(f"{name}={getattr(config, name)!r}".encode())
    return h.hexdigest()[:12]
