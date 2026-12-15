"""The T plan changes against layer 1's Rotating macrostate (designs/plan_changes_design.md, validation): per round, a
"layer-1 team rotation" is TROT_MIN_PLAYERS players starting a ROTATING segment of 1 s or more within TROT_SYNC_SEC
of each other before the plant. Layer 1 labels each player alone (a nav-distance peak then valley toward the other
site), so it also counts moves that never reach the other site, post-plant repositioning and the spawn spread: the
table says how the two disagree. Runs layer 1 on each demo (src/layer2_round/demo_rounds.with_layer1, ~30 s a demo
the first time)."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from src import config
from src.layer2_round.demo_rounds import team_t_rounds, with_layer1
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.tactical_map import load_tactical_map

MIN_SEG_SEC = 1.0         # a ROTATING segment this long counts (shorter ones are the state machine's flicker)


def _starts(times: np.ndarray, lane: np.ndarray) -> list[float]:
    on = np.asarray(lane) == "ROTATING"
    edges = np.flatnonzero(np.diff(np.r_[False, on, False].astype(int)))
    return [float(times[a]) for a, b in zip(edges[::2], edges[1::2] - 1) if times[b] - times[a] >= MIN_SEG_SEC]


def team_start(times: np.ndarray, lanes: dict[str, np.ndarray], plant: float | None) -> float | None:
    """The first time TROT_MIN_PLAYERS players start ROTATING within TROT_SYNC_SEC (before the plant), else None."""
    starts = sorted((t, p) for p, lane in lanes.items() for t in _starts(times, lane)
                    if plant is None or t < plant)
    for t0, _ in starts:
        if len({p for t, p in starts if t0 <= t <= t0 + config.TROT_SYNC_SEC}) >= config.TROT_MIN_PLAYERS:
            return t0
    return None


def layer1(demos: list[Path], roster: set[str]) -> dict[str, float | None]:
    """Round key -> the layer-1 team rotation's start (None: none) for the roster's T rounds."""
    from src.pipeline import load_demo_bundle
    out = {}
    for d in demos:
        bundle = with_layer1(load_demo_bundle(Path(d)))
        geo = nav_geometry(load_tactical_map(bundle.map_name))
        for r in team_t_rounds(bundle, roster, geo, tag=Path(d).stem):
            out[r.key] = team_start(r.times, r.macro, r.plant[0] if r.plant else None)
    return out


def agreement(rounds: list[dict], l1: dict[str, float | None]) -> dict:
    """{"both", "ours_only", "layer1_only", "neither"}: round keys by who saw a change (ours: a plan change; layer 1: a
    team rotation)."""
    out = {"both": [], "ours_only": [], "layer1_only": [], "neither": []}
    for r in rounds:
        ours, theirs = r["change"] is not None, l1.get(r["key"]) is not None
        out["both" if ours and theirs else "ours_only" if ours else "layer1_only" if theirs else "neither"].append(
            r["key"])
    return out
