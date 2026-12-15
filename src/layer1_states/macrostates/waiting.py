from __future__ import annotations
import math

import numpy as np

from src.layer1_states import debug
from src.layer1_states.base import MacroState, PlayerRoundContext


class Waiting(MacroState):
    """Stationary holding around an anchor point.

    Entry: the player stayed within WAITING_ENTRY_DISP_THRESHOLD of their current position for the
    whole entry window. Exit (first that fires): death, HP loss, kill, or moving farther than
    WAITING_MAX_RADIUS from the anchor. Only claims "NONE" ticks; priority 1 so it runs right after
    INITIAL_SETUP and before the movement states.
    """
    NAME = "WAITING"
    PRIORITY = 1

    def process(self, ctx: PlayerRoundContext) -> None:
        for run in self._runs(ctx, ctx.states):
            end = run["exit"] if run["exit"] is not None else ctx.n
            ctx.states[run["start"]:end] = self.NAME
            if run["exit"] is not None:
                ctx.states[run["exit"]] = "NONE"
                self._log(ctx, run)

    # ── the hold/exit state machine, read-only: used by process() AND explain() ──

    def _runs(self, ctx: PlayerRoundContext, states) -> list[dict]:
        """Every hold in the player-round, found on `states` (the states Waiting sees)."""
        from src import config
        window = self._window()
        runs: list[dict] = []
        run: dict | None = None
        disp_all = self._entry_disp_all(ctx, window)

        for i in range(ctx.n):
            t = float(ctx.times[i])
            if run is not None:
                sig = self._exit_signals(ctx, i, run["anchor"][0], run["anchor"][1])
                reason = self._exit_reason(sig)
                if reason:
                    run["live"].append((t, sig["dist"], float(ctx.speeds[i])))
                    run.update(exit=i, reason=reason, sig=sig)
                    runs.append(run)
                    run = None
                elif math.floor(t) != math.floor(run["live"][-1][0]):
                    run["live"].append((t, sig["dist"], float(ctx.speeds[i])))

            elif states[i] == "NONE" and ctx.alive[i] and i >= window:
                disp = float(disp_all[i])
                if disp < config.WAITING_ENTRY_DISP_THRESHOLD:
                    run = {"start": i, "exit": None, "reason": None, "sig": None,
                           "anchor": (float(ctx.xs[i]), float(ctx.ys[i])), "entry_disp": disp,
                           "live": [(t, 0.0, float(ctx.speeds[i]))]}
        if run is not None:          # still holding when the data ends: no exit, no log
            runs.append(run)
        return runs

    def _window(self) -> int:
        from src import config
        return max(1, round(config.WAITING_ENTRY_WINDOW_SECS * config.SAMPLE_HZ))

    @staticmethod
    def _exit_signals(ctx: PlayerRoundContext, i: int, anchor_x: float, anchor_y: float) -> dict:
        hp_drop = None
        if i > 0 and ctx.alive[i] and ctx.alive[i - 1]:
            hp_drop = float(ctx.hp[i - 1] - ctx.hp[i])
        return {
            "died": not ctx.alive[i],
            "hp_drop": hp_drop,
            "killed": round(float(ctx.times[i]), 2) in ctx.kill_times,
            "dist": float(np.hypot(ctx.xs[i] - anchor_x, ctx.ys[i] - anchor_y)),
        }

    @staticmethod
    def _exit_reason(sig: dict) -> str | None:
        from src import config
        if sig["died"]:
            return "death"
        if sig["hp_drop"] is not None and sig["hp_drop"] > 0:
            return f"contact (took {int(sig['hp_drop'])} damage)"
        if sig["killed"]:
            return "contact (got a kill)"
        if sig["dist"] > config.WAITING_MAX_RADIUS:
            return f"reposition (moved {sig['dist']:.0f}u)"
        return None

    @staticmethod
    def _entry_disp_all(ctx: PlayerRoundContext, window_samples: int) -> np.ndarray:
        """For every tick i >= window: largest distance from position i back over the entry window.

        Ticks before the window is full are NaN. Same arithmetic as the old per-tick slice
        xs[i-w : i+1], done for all ticks at once.
        """
        out = np.full(ctx.n, np.nan)
        if ctx.n > window_samples:
            wx = np.lib.stride_tricks.sliding_window_view(ctx.xs, window_samples + 1)
            wy = np.lib.stride_tricks.sliding_window_view(ctx.ys, window_samples + 1)
            out[window_samples:] = np.max(np.hypot(wx - ctx.xs[window_samples:, None],
                                                   wy - ctx.ys[window_samples:, None]), axis=1)
        return out

    def _entry_disp(self, ctx: PlayerRoundContext, i: int, window_samples: int) -> float:
        return float(self._entry_disp_all(ctx, window_samples)[i])

    # ── debug rows ───────────────────────────────────────────────────────────

    @staticmethod
    def _exit_rows(sig: dict) -> list[dict]:
        from src import config
        hp = sig["hp_drop"]
        return [
            debug.yes_no("Player died", sig["died"]),
            debug.check("HP lost in one sample", hp if hp is not None else 0.0, ">", 0, unit="hp",
                        ok=hp is not None and hp > 0),
            debug.yes_no("Kill scored", sig["killed"]),
            debug.check("Distance from anchor", sig["dist"], ">", config.WAITING_MAX_RADIUS, unit="u",
                        param="WAITING_MAX_RADIUS"),
        ]

    @staticmethod
    def _entry_section(entry_disp: float) -> dict:
        from src import config
        return debug.section(
            "Entry (tick = met)",
            debug.check("Max displacement in entry window", entry_disp, "<",
                        config.WAITING_ENTRY_DISP_THRESHOLD, unit="u", param="WAITING_ENTRY_DISP_THRESHOLD"),
            debug.fact("Entry window", config.WAITING_ENTRY_WINDOW_SECS, unit="s"))

    def _log(self, ctx: PlayerRoundContext, run: dict) -> None:
        from src import config
        start_idx, i, sig = run["start"], run["exit"], run["sig"]
        t0, t1 = float(ctx.times[start_idx]), float(ctx.times[i])
        duration = t1 - t0
        avg_spd = float(np.mean(ctx.speeds[start_idx:i])) if i > start_idx else 0.0
        sections = [self._entry_section(run["entry_disp"]),
                    debug.section(f"Exit at {t1:.1f}s (tick = fired)", *self._exit_rows(sig))]
        live_rows = [
            debug.live(t, debug.check("Distance from anchor", d, "<=", config.WAITING_MAX_RADIUS,
                                      unit="u", param="WAITING_MAX_RADIUS"),
                       debug.fact("Speed", s, unit="u/s"))
            for t, d, s in run["live"]
        ]
        ctx.logs.append({
            "round": ctx.rnd, "t": round(t0, 2), "slot": ctx.slot,
            "t0": round(t0, 2), "t1": round(t1, 2),
            "msg": f"WAITING: [Duration: {duration:.1f}s, Avg Spd: {avg_spd:.0f}, Exit: {run['reason']}]",
            "dur": round(duration, 1),
            "avgSpd": round(avg_spd),
            "debug": debug.build(self.NAME, True, f"Held {duration:.1f}s, exit: {run['reason']}",
                                 sections, live_rows),
        })

    # ── explain: why is tick i (not) a hold ─────────────────────────────────

    def explain(self, ctx: PlayerRoundContext, i: int) -> dict | None:
        from src import config
        base = ctx.before.get(self.NAME)
        if base is None or ctx.n == 0:
            return None
        t = float(ctx.times[i])

        for run in self._runs(ctx, base):
            end = run["exit"] if run["exit"] is not None else ctx.n
            if not run["start"] <= i <= end:
                continue
            ax, ay = run["anchor"]
            sig = self._exit_signals(ctx, i, ax, ay)
            since = float(ctx.times[run["start"]])
            sections = [self._entry_section(run["entry_disp"])]
            if i == run["exit"]:
                sections.append(debug.section(f"Exit at {t:.1f}s (tick = fired)", *self._exit_rows(sig)))
                return debug.build(self.NAME, False, f"Hold ended: {run['reason']}", sections)
            sections.insert(0, debug.section(
                f"Holding since {since:.1f}s",
                debug.check("Distance from anchor", sig["dist"], "<=", config.WAITING_MAX_RADIUS, unit="u",
                            param="WAITING_MAX_RADIUS"),
                debug.fact("Speed", float(ctx.speeds[i]), unit="u/s")))
            sections.append(debug.section("Exit triggers at this tick (tick = fired)", *self._exit_rows(sig)))
            return debug.build(self.NAME, True, f"Holding since {since:.1f}s", sections)

        # Not inside any hold: show the entry gate at this tick.
        window = self._window()
        full = i >= window
        disp = self._entry_disp(ctx, i, window) if full else None
        rows = [
            debug.check("State before Waiting", str(base[i]), "==", "NONE", ok=base[i] == "NONE"),
            debug.yes_no("Alive", bool(ctx.alive[i])),
            debug.check("Samples before this tick", i, ">=", window, unit="samples",
                        via=("WAITING_ENTRY_WINDOW_SECS",), ok=full),
            debug.check("Max displacement in entry window", disp if disp is not None else "window not full",
                        "<", config.WAITING_ENTRY_DISP_THRESHOLD, unit="u" if disp is not None else "",
                        param="WAITING_ENTRY_DISP_THRESHOLD",
                        ok=disp is not None and disp < config.WAITING_ENTRY_DISP_THRESHOLD),
        ]
        failed = next((r["label"] for r in rows if not r["ok"]), None)
        return debug.build(self.NAME, False, f"Not waiting: {failed}" if failed else "Not waiting",
                           [debug.section(f"Entry gate at {t:.1f}s (tick = met)", *rows)])
