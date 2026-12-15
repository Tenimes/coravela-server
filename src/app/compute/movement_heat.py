"""Where a side spends its time, as a grid on the radar (movement.py's `heat`): the Map overview's movement maps.

Per phase of the round (the first APP_MOVE_PHASES_SEC[0] s, up to [1], after it; always up to the plant) and per cell
of APP_MOVE_HEAT_CELL_PX radar pixels: the seconds a living player of the side stood in it, per round (summed over
the players, so the whole map holds about five times the phase's length), for the team and for the other teams; and
the way they moved through it (mean velocity, radar pixels a second). Cells are in radar pixels, the 1024 px radar
of src/data/map_transform.py, so the page draws them over the replay's own map. Per phase also the regions with
the largest gaps in time spent (region_gaps), each with the team's rounds, which the page opens in the replay."""
from __future__ import annotations

import numpy as np

from src import config
from src.data.map_transform import coord_transform

RPX = 1024


def phases() -> list[dict]:
    a, b = config.APP_MOVE_PHASES_SEC
    return [{"id": "early", "t0": 0.0, "t1": float(a)}, {"id": "middle", "t0": float(a), "t1": float(b)},
            {"id": "late", "t0": float(b), "t1": None}]


def _grid(rounds: list, map_name: str) -> tuple[np.ndarray, np.ndarray]:
    """(time, flow): time (phases, g, g) seconds; flow (phases, g, g, 2) summed velocity, radar pixels a second."""
    cell, g = config.APP_MOVE_HEAT_CELL_PX, RPX // config.APP_MOVE_HEAT_CELL_PX
    (ox, oy), sx, sy = coord_transform(map_name)
    edges = [p["t0"] for p in phases()][1:]
    time = np.zeros((3, g, g))
    flow = np.zeros((3, g, g, 2))
    for s in rounds:
        tr = s.tr
        dt = np.diff(tr.times, append=tr.times[-1] + 1.0 / config.TACTICS_SAMPLE_HZ)
        ph = np.searchsorted(edges, tr.times, side="right")
        for p in tr.players:
            pos = np.asarray(tr.pos[p], dtype=float)
            ok = s.live(p) & np.isfinite(pos[:, :2]).all(axis=1)
            px, py = ox + pos[:, 0] * sx, oy + pos[:, 1] * sy
            ix, iy = np.floor(px / cell).astype(int), np.floor(py / cell).astype(int)
            ok &= (ix >= 0) & (ix < g) & (iy >= 0) & (iy < g)
            np.add.at(time, (ph[ok], iy[ok], ix[ok]), dt[ok])
            nxt = np.roll(ok, -1)
            nxt[-1] = False
            mv = ok & nxt
            vx = (np.roll(px, -1) - px) / np.where(dt > 0, dt, 1.0)
            vy = (np.roll(py, -1) - py) / np.where(dt > 0, dt, 1.0)
            np.add.at(flow, (ph[mv], iy[mv], ix[mv], 0), vx[mv] * dt[mv])
            np.add.at(flow, (ph[mv], iy[mv], ix[mv], 1), vy[mv] * dt[mv])
    return time, flow


def _region_time(s, edges: list[float]) -> dict[tuple[int, str], tuple[float, float]]:
    """(phase, region) -> (player-seconds there, the first moment one of them was there) in one round."""
    tr = s.tr
    dt = np.diff(tr.times, append=tr.times[-1] + 1.0 / config.TACTICS_SAMPLE_HZ)
    ph = np.searchsorted(edges, tr.times, side="right")
    out: dict[tuple[int, str], tuple[float, float]] = {}
    for p in tr.players:
        live = s.live(p)
        for k, reg, d, t in zip(ph[live], np.asarray(tr.regions[p], dtype=object)[live], dt[live], tr.times[live]):
            key = (int(k), str(reg))
            secs, first = out.get(key, (0.0, float(t)))
            out[key] = (secs + float(d), min(first, float(t)))
    return out


def region_gaps(rounds: dict[str, list], spawn: frozenset[str]) -> list[list[dict]]:
    """Per phase, the regions outside spawn where the team spent the most more (and less) time a round than the other
    teams, APP_MOVE_HEAT_REGIONS of each, with the team's rounds that spent APP_MOVE_HEAT_ROUND_SEC there then."""
    edges = [p["t0"] for p in phases()][1:]
    per = {w: [_region_time(s, edges) for s in rs] for w, rs in rounds.items()}
    out = []
    for k in range(len(phases())):
        regs = {reg for w in per for rt in per[w] for (kk, reg) in rt if kk == k and reg not in spawn}
        rows = []
        for reg in regs:
            secs = {w: sum(rt.get((k, reg), (0.0, 0.0))[0] for rt in per[w]) / max(len(per[w]), 1) for w in per}
            keys = [[s.key, round(rt[(k, reg)][1], 1)] for s, rt in zip(rounds["team"], per["team"])
                    if rt.get((k, reg), (0.0,))[0] >= config.APP_MOVE_HEAT_ROUND_SEC]
            rows.append({"region": reg, "team": round(secs["team"], 2), "others": round(secs["others"], 2),
                         "gap": round(secs["team"] - secs["others"], 2), "rounds": keys})
        rows.sort(key=lambda r: -r["gap"])
        n = config.APP_MOVE_HEAT_REGIONS
        out.append([r for r in rows[:n] if r["gap"] > 0] + [r for r in rows[::-1][:n] if r["gap"] < 0])
    return out


def heat(rounds: dict[str, list], map_name: str, spawn: frozenset[str] = frozenset()) -> dict:
    """{"cell", "rpx", "phases": [{id, t0, t1, cells: [[ix, iy, team s, others s, team vx, vy, others vx, vy]]}]}:
    the seconds per round; a cell is listed when either side spent APP_MOVE_HEAT_MIN_SEC a round there."""
    grids = {w: _grid(rs, map_name) for w, rs in rounds.items()}
    gaps = region_gaps(rounds, spawn)
    n = {w: max(len(rs), 1) for w, rs in rounds.items()}
    out = []
    for k, ph in enumerate(phases()):
        tt, ot = grids["team"][0][k] / n["team"], grids["others"][0][k] / n["others"]
        keep = np.argwhere((tt >= config.APP_MOVE_HEAT_MIN_SEC) | (ot >= config.APP_MOVE_HEAT_MIN_SEC))
        cells = []
        for iy, ix in keep:
            row = [int(ix), int(iy), round(float(tt[iy, ix]), 2), round(float(ot[iy, ix]), 2)]
            for w in ("team", "others"):
                secs = grids[w][0][k][iy, ix]
                v = grids[w][1][k][iy, ix] / secs if secs > 0 else np.zeros(2)
                row += [round(float(v[0]), 1), round(float(v[1]), 1)]
            cells.append(row)
        out.append({**ph, "cells": cells, "total": {"team": round(float(tt.sum()), 1), "others": round(float(ot.sum()), 1)},
                    "regions": gaps[k]})
    return {"cell": config.APP_MOVE_HEAT_CELL_PX, "rpx": RPX, "phases": out}
