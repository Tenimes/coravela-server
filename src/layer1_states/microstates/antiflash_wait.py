from __future__ import annotations
import math

import numpy as np

from src.layer1_states import debug
from src.layer1_states.base import MicroState, PlayerRoundContext


class AntiflashWait(MicroState):
    """Hiding the eyes: nearly still with the view on a wall or the floor right in front, for long enough.

    A tick qualifies when the player is alive, unassigned, slower than ANTIFLASH_MAX_SPEED and every surface
    across the middle of the view (ctx.view_dist: crosshair, left, right, up, down; traced once per load from the
    map's collision mesh, src/data/view_geometry.py) is at most ANTIFLASH_MAX_VIEW_DIST away: there is nothing
    to watch there. A crosshair held on a corner with open space beside it does not qualify. A run of qualifying ticks lasting
    at least ANTIFLASH_MIN_SECS of elapsed time is claimed. No enemy flash is needed: players turn away when
    they expect one (a sound, a teammate's call). Honest limits: planting, defusing or reloading against a wall
    looks the same, and the collision mesh holds player clips that block movement but not sight. Priority 1:
    first micro state, claims only "NONE" micro ticks. Never triggers without view-distance data.
    """
    NAME = "ANTIFLASH_WAIT"
    PRIORITY = 1

    def process(self, ctx: PlayerRoundContext) -> None:
        from src import config
        if ctx.micro is None or ctx.n == 0:
            return
        runs = [(s, e) for s, e in self._runs(ctx, ctx.micro, config) if self._length_row(ctx, s, e, config)["ok"]]
        for s, e in runs:              # log first: the entry rows read the lane as it was
            self._log(ctx, s, e, config)
        for s, e in runs:
            ctx.micro[s:e + 1] = self.NAME

    # ── the one predicate shared by process() and explain() ───────────────

    @staticmethod
    def _eligible(ctx: PlayerRoundContext, base: np.ndarray, config) -> np.ndarray | None:
        if ctx.view_dist is None:
            return None
        return (np.asarray(ctx.alive, dtype=bool) & (ctx.speeds < config.ANTIFLASH_MAX_SPEED)
                & (ctx.view_dist <= config.ANTIFLASH_MAX_VIEW_DIST) & (np.asarray(base) == "NONE"))

    def _runs(self, ctx: PlayerRoundContext, base: np.ndarray, config) -> list[tuple[int, int]]:
        """Contiguous eligible stretches [s, e] (inclusive), long or short; length is judged by _length_row."""
        eligible = self._eligible(ctx, base, config)
        if eligible is None or not eligible.any():
            return []
        edges = np.diff(np.concatenate(([0], eligible.astype(np.int8), [0])))
        return list(zip(np.flatnonzero(edges == 1).tolist(), (np.flatnonzero(edges == -1) - 1).tolist()))

    @staticmethod
    def _length_row(ctx: PlayerRoundContext, s: int, e: int, config) -> dict:
        # elapsed time, not a sample count: the grid gets extra ticks around deaths
        return debug.check("Held for", float(ctx.times[e] - ctx.times[s]), ">=", config.ANTIFLASH_MIN_SECS,
                           unit="s", param="ANTIFLASH_MIN_SECS")

    @staticmethod
    def _view_row(dist: float, config) -> dict:
        near = math.isfinite(dist)
        return debug.check("Farthest surface in view", dist if near else f"open beyond {config.VIEW_RAY_RANGE_U:.0f} u",
                           "<=", config.ANTIFLASH_MAX_VIEW_DIST, unit="u" if near else "",
                           param="ANTIFLASH_MAX_VIEW_DIST", ok=bool(dist <= config.ANTIFLASH_MAX_VIEW_DIST))

    def _tick_rows(self, ctx: PlayerRoundContext, base: np.ndarray, i: int, config) -> list[dict]:
        return [
            debug.check("Micro state before", str(base[i]), "==", "NONE", ok=base[i] == "NONE"),
            debug.yes_no("Alive", bool(ctx.alive[i])),
            debug.check("Speed", float(ctx.speeds[i]), "<", config.ANTIFLASH_MAX_SPEED, unit="u/s",
                        param="ANTIFLASH_MAX_SPEED"),
            self._view_row(float(ctx.view_dist[i]), config),
        ]

    # ── log / explain ───────────────────────────────────────────────────────

    def _log(self, ctx: PlayerRoundContext, s: int, e: int, config) -> None:
        t0, t1 = float(ctx.times[s]), float(ctx.times[e])
        avg = float(np.mean(ctx.speeds[s:e + 1]))
        live_rows = [debug.live(float(ctx.times[i]), self._view_row(float(ctx.view_dist[i]), config))
                     for i in range(s, e + 1) if i == s or math.floor(ctx.times[i]) != math.floor(ctx.times[i - 1])]
        ctx.logs.append({
            "round": ctx.rnd, "t": round(t0, 2), "slot": ctx.slot,
            "t0": round(t0, 2), "t1": round(t1, 2),
            "msg": f"{self.NAME}: [Duration: {t1 - t0:.1f}s, Avg Spd: {avg:.0f}]",
            "dur": round(t1 - t0, 1), "avgSpd": round(avg),
            "debug": debug.build(self.NAME, True, f"View on a near surface for {t1 - t0:.1f}s", [
                debug.section("Run", self._length_row(ctx, s, e, config)),
                debug.section(f"Criteria at entry ({t0:.1f}s)", *self._tick_rows(ctx, ctx.micro, s, config)),
            ], live_rows),
        })

    def explain(self, ctx: PlayerRoundContext, i: int) -> dict | None:
        from src import config
        base = ctx.before.get(self.NAME)
        if base is None or ctx.n == 0:
            return None
        t = float(ctx.times[i])
        if ctx.view_dist is None:
            return debug.build(self.NAME, False, "No view-distance data",
                               [debug.section("Signal", debug.fact("View distance", "missing (no pitch or no map mesh)"))])
        rows = self._tick_rows(ctx, base, i, config)
        run = next(((s, e) for s, e in self._runs(ctx, base, config) if s <= i <= e), None)
        if run is not None:
            rows.append(self._length_row(ctx, run[0], run[1], config))
        ok = all(r["ok"] for r in rows)
        failed = next((r["label"] for r in rows if not r["ok"]), None)
        return debug.build(self.NAME, ok, "Detected" if ok else f"Not detected: {failed}",
                           [debug.section(f"Criteria at {t:.1f}s", *rows)])
