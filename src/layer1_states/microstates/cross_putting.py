from __future__ import annotations

import numpy as np

from src.layer1_states import debug
from src.layer1_states.base import MicroState, PlayerRoundContext


class CrossPutting(MicroState):
    """Standing still with the crosshair held towards the way in from a neighbouring subregion.

    A tick qualifies when the player is alive, unassigned, nearly still (speed <= CROSS_MAX_SPEED), in
    a known subregion, and the view yaw is within CROSS_MAX_AIM_OFFSET of the line to the centroid of
    the closest-in-angle CONNECTED subregion (the `connections` list of the polygon data). Consecutive
    qualifying ticks whose yaw stays within CROSS_MAX_YAW_DRIFT of the first tick's yaw form a hold; a
    hold is claimed when it lasts at least CROSS_MIN_SECS. Priority 3: after the jiggle, before
    boosting. Only claims "NONE" micro ticks.
    Honest limit: there is no pitch or line-of-sight data, so "aiming at the entry" is a 2D approximation.
    """
    NAME = "CROSS_PUTTING"
    PRIORITY = 3

    def process(self, ctx: PlayerRoundContext) -> None:
        from src import config
        base = ctx.micro.copy()          # the lane as this algorithm saw it, for the logged rows
        for run in self._runs(ctx, base):
            if run["ok"]:
                ctx.micro[run["s"]:run["e"] + 1] = self.NAME
                self._log(ctx, run, self._tick_rows(ctx, self._aim(ctx), base, run["s"], run["yaw"], config))

    # ── the hold state machine, read-only: used by process() AND explain() ───

    def _runs(self, ctx: PlayerRoundContext, base: np.ndarray) -> list[dict]:
        """Every hold (qualifying or not) found on `base`; a hold breaks on any failed tick criterion.

        The anchor-independent criteria are one vectorised mask (`_still`); the drift walk, the only
        part that depends on the hold's first tick, runs over the candidate ticks alone.
        """
        from src import config
        aim = self._aim(ctx)
        if aim is None:
            return []
        still = self._still(ctx, aim, base, config)
        runs: list[dict] = []
        run: dict | None = None
        for i in range(ctx.n):
            if still[i] and run is not None and self._drift(ctx, i, run["yaw"]) <= config.CROSS_MAX_YAW_DRIFT:
                run["e"] = i
                continue
            if run is not None:
                runs.append(self._close(ctx, run, config))
                run = None
            # a still tick that broke a hold (by drift) opens a new one with its own anchor yaw
            if still[i]:
                run = {"s": i, "e": i, "yaw": float(ctx.yaws[i]), "target": aim["target"][i]}
        if run is not None:
            runs.append(self._close(ctx, run, config))
        return runs

    @staticmethod
    def _still(ctx: PlayerRoundContext, aim: dict, base: np.ndarray, config) -> np.ndarray:
        """Per tick: every criterion except the drift, as one mask (same predicates as _tick_rows)."""
        return (np.asarray(ctx.alive, dtype=bool) & (np.asarray(base) == "NONE")
                & (ctx.speeds <= config.CROSS_MAX_SPEED) & (aim["target"] != "NONE")
                & (aim["offset"] <= config.CROSS_MAX_AIM_OFFSET))

    @staticmethod
    def _drift(ctx: PlayerRoundContext, i: int, anchor: float) -> float:
        return abs(float(CrossPutting._wrap(ctx.yaws[i] - anchor)))

    @staticmethod
    def _close(ctx: PlayerRoundContext, run: dict, config) -> dict:
        held = float(ctx.times[run["e"]] - ctx.times[run["s"]])
        run["hold_row"] = debug.check("Aim held for", held, ">=", config.CROSS_MIN_SECS, unit="s",
                                      param="CROSS_MIN_SECS")
        run["ok"] = bool(run["hold_row"]["ok"])
        return run

    @staticmethod
    def _tick_rows(ctx: PlayerRoundContext, aim: dict, base: np.ndarray, i: int, anchor: float,
                   config) -> list[dict]:
        """Debug rows of tick i against the hold's anchor yaw: the same predicates `_still`/`_drift` use."""
        drift = CrossPutting._drift(ctx, i, anchor)
        offset = float(aim["offset"][i])
        return [
            debug.yes_no("Alive", bool(ctx.alive[i])),
            debug.check("Micro state before", str(base[i]), "==", "NONE", ok=base[i] == "NONE"),
            debug.check("Speed", float(ctx.speeds[i]), "<=", config.CROSS_MAX_SPEED, unit="u/s",
                        param="CROSS_MAX_SPEED"),
            debug.yes_no("In a region with neighbours", aim["target"][i] != "NONE"),
            debug.check("Aim off the neighbour's centre", offset if np.isfinite(offset) else "no neighbour",
                        "<=", config.CROSS_MAX_AIM_OFFSET, unit="deg" if np.isfinite(offset) else "",
                        param="CROSS_MAX_AIM_OFFSET", ok=bool(offset <= config.CROSS_MAX_AIM_OFFSET)),
            debug.check("View drift from hold start", drift, "<=", config.CROSS_MAX_YAW_DRIFT, unit="deg",
                        param="CROSS_MAX_YAW_DRIFT"),
        ]

    @staticmethod
    def _wrap(deg):
        """Angle difference folded into [-180, 180)."""
        return (deg + 180.0) % 360.0 - 180.0

    # ── slider-independent geometry, cached in ctx.scratch ───────────────────

    def _aim(self, ctx: PlayerRoundContext) -> dict | None:
        """Per tick: the connected subregion closest to the view direction and the angle off it."""
        if ctx.yaws is None or ctx.subregions is None or ctx.sr_map is None or ctx.n == 0:
            return None
        if "cross_aim" not in ctx.scratch:
            ctx.scratch["cross_aim"] = self._build_aim(ctx)
        return ctx.scratch["cross_aim"]

    def _build_aim(self, ctx: PlayerRoundContext) -> dict:
        offset = np.full(ctx.n, np.inf)
        target = np.full(ctx.n, "NONE", dtype=object)
        regions = np.asarray(ctx.subregions, dtype=object)
        for name, neighbours in self._neighbours(ctx).items():
            idx = np.flatnonzero(regions == name)
            if idx.size == 0:
                continue
            for nb_name, cx, cy in neighbours:
                bearing = np.degrees(np.arctan2(cy - ctx.ys[idx], cx - ctx.xs[idx]))
                off = np.abs(self._wrap(ctx.yaws[idx] - bearing))
                better = off < offset[idx]
                offset[idx[better]] = off[better]
                target[idx[better]] = nb_name
        return {"offset": offset, "target": target}

    @staticmethod
    def _neighbours(ctx: PlayerRoundContext) -> dict[str, list[tuple[str, float, float]]]:
        """Region name -> [(neighbour name, centroid x, centroid y)] from the polygon `connections`."""
        key = ("cross_neighbours", ctx.map_name)
        if key not in ctx.scratch:
            by_id = {r.id: r for r in ctx.sr_map.all_regions}
            ctx.scratch[key] = {
                r.name: [(by_id[c].name, by_id[c].centroid[0], by_id[c].centroid[1])
                         for c in r.connections if c in by_id]
                for r in ctx.sr_map.all_regions}
        return ctx.scratch[key]

    # ── logging ──────────────────────────────────────────────────────────────

    def _sections(self, ctx: PlayerRoundContext, run: dict, rows: list[dict], t: float) -> list[dict]:
        t0 = float(ctx.times[run["s"]])
        return [debug.section(f"Hold from {t0:.1f}s", run["hold_row"],
                              debug.fact("Aimed at", run["target"]),
                              debug.fact("Anchor yaw", run["yaw"], unit="deg")),
                debug.section(f"Criteria at {t:.1f}s", *rows)]

    def _log(self, ctx: PlayerRoundContext, run: dict, rows: list[dict]) -> None:
        t0, t1 = float(ctx.times[run["s"]]), float(ctx.times[run["e"]])
        avg = float(np.mean(ctx.speeds[run["s"]:run["e"] + 1]))
        ctx.logs.append({
            "round": ctx.rnd, "t": round(t0, 2), "slot": ctx.slot,
            "t0": round(t0, 2), "t1": round(t1, 2),
            "msg": f"{self.NAME}: [Duration: {t1 - t0:.1f}s, Avg Spd: {avg:.0f}, Aimed at: {run['target']}]",
            "dur": round(t1 - t0, 1), "avgSpd": round(avg),
            "debug": debug.build(self.NAME, True, f"Aiming at {run['target']} for {t1 - t0:.1f}s",
                                 self._sections(ctx, run, rows, t0)),
        })

    # ── explain: why is tick i (not) part of a hold ──────────────────────────

    def explain(self, ctx: PlayerRoundContext, i: int) -> dict | None:
        from src import config
        base = ctx.before.get(self.NAME)
        if base is None or ctx.n == 0:
            return None
        t = float(ctx.times[i])
        missing = [n for n, v in (("View yaw data", ctx.yaws), ("Subregion data", ctx.subregions),
                                  ("Subregion map", ctx.sr_map)) if v is None]
        if missing:
            return debug.build(self.NAME, False, f"Not detected: {missing[0].lower()} missing",
                               [debug.section(f"At {t:.1f}s", *[debug.fact(m, "missing") for m in missing])])
        aim = self._aim(ctx)
        for run in self._runs(ctx, base):
            if run["s"] <= i <= run["e"]:
                rows = self._tick_rows(ctx, aim, base, i, run["yaw"], config)
                verdict = (f"Aiming at {run['target']}" if run["ok"]
                           else f"Not detected: {run['hold_row']['label']}")
                return debug.build(self.NAME, run["ok"], verdict, self._sections(ctx, run, rows, t))
        rows = self._tick_rows(ctx, aim, base, i, float(ctx.yaws[i]), config)
        failed = next((r["label"] for r in rows if not r["ok"]), "no hold")
        return debug.build(self.NAME, False, f"Not detected: {failed}",
                           [debug.section(f"Criteria at {t:.1f}s", *rows)])
