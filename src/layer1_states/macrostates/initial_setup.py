from __future__ import annotations
import numpy as np

from src.clock import clock

from src.layer1_states import debug
from src.layer1_states.base import MacroState, PlayerRoundContext


class InitialSetup(MacroState):
    """Early-round holding. Every tick is INITIAL_SETUP until the first exit trigger fires.

    Exit triggers, checked in this order: died, round-time timeout, HP loss, kill, reached a
    terminal polygon, idle (low displacement over a window). Overwrites nothing; priority 0 so it
    owns the start of the round before any other state looks at it.
    """
    NAME = "INITIAL_SETUP"
    PRIORITY = 0

    def process(self, ctx: PlayerRoundContext) -> None:
        # Ensure states is initialized if it's the first state to run
        if ctx.states is None:
            ctx.states = np.full(ctx.n, self.NAME, dtype=object)

        found = self._first_exit(ctx)
        if found is None:
            return
        i, reason, sig = found
        ctx.states[i:] = "NONE"
        self._log_exit(ctx, i, reason, sig)

    def _window(self) -> int:
        from src import config
        return max(1, int(config.SETUP_IDLE_WINDOW_SECS * config.SAMPLE_HZ))

    def _first_exit(self, ctx: PlayerRoundContext) -> tuple[int, str, dict] | None:
        """(tick, reason, signals) of the first exit trigger, or None if setup never ends."""
        window = self._window()
        for i in range(ctx.n):
            sig = self._signals(ctx, i, window)
            reason = self._exit_reason(sig)
            if reason:
                return i, reason, sig
        return None

    def explain(self, ctx: PlayerRoundContext, i: int) -> dict | None:
        """Setup lasts from the round start to the first exit trigger; show that trigger vs this tick."""
        if ctx.n == 0:
            return None
        found = self._first_exit(ctx)
        exit_i = found[0] if found else None
        sig = self._signals(ctx, i, self._window())
        t = float(ctx.times[i])
        rows = self._exit_rows(sig)
        if exit_i is None or i < exit_i:
            return debug.build(self.NAME, True, "In setup: no exit trigger yet",
                               [debug.section(f"Exit triggers at {t:.1f}s (tick = fired)", *rows)])
        t_exit, reason = float(ctx.times[exit_i]), found[1]
        if i == exit_i:
            return debug.build(self.NAME, False, f"Setup ended: {reason}",
                               [debug.section(f"Exit triggers at {t:.1f}s (tick = fired)", *rows)])
        return debug.build(self.NAME, False, f"Setup ended at {t_exit:.1f}s: {reason}",
                           [debug.section(f"State of the triggers at {t:.1f}s (tick = fired)", *rows)])

    # ── one evaluation feeds both the decision and the debug rows ────────────

    def _signals(self, ctx: PlayerRoundContext, i: int, window: int) -> dict:
        t = float(ctx.times[i])
        drop = None
        if i > 0 and ctx.alive[i] and ctx.alive[i - 1]:
            drop = float(ctx.hp[i - 1] - ctx.hp[i])
        term_name = None
        if ctx.sr_map is not None:
            is_term, name = ctx.sr_map.is_terminal(float(ctx.xs[i]), float(ctx.ys[i]), ctx.side)
            term_name = name if is_term else None
        disp = None
        if i >= window:
            disp = float(np.hypot(ctx.xs[i] - ctx.xs[i - window], ctx.ys[i] - ctx.ys[i - window]))
        return {
            "t": t, "died": not ctx.alive[i], "drop": drop,
            "killed": round(t, 2) in ctx.kill_times, "terminal": term_name, "disp": disp,
        }

    @staticmethod
    def _exit_reason(sig: dict) -> str | None:
        from src import config
        if sig["died"]:
            return "died"
        if sig["t"] > config.SETUP_MAX_TIME_SECS:
            return f"timeout ({config.SETUP_MAX_TIME_SECS:.0f}s)"
        if sig["drop"] is not None and sig["drop"] >= config.SETUP_HP_DROP_THRESHOLD:
            return f"took {int(sig['drop'])} damage"
        if sig["killed"]:
            return "got a kill"
        if sig["terminal"] is not None:
            return f"reached terminal '{sig['terminal']}'"
        if sig["disp"] is not None and sig["disp"] < config.SETUP_IDLE_DISPLACEMENT_THRESHOLD:
            return f"idle (disp {sig['disp']:.0f}u < {config.SETUP_IDLE_DISPLACEMENT_THRESHOLD:.0f})"
        return None

    @staticmethod
    def _exit_rows(sig: dict) -> list[dict]:
        from src import config
        drop = sig["drop"]
        disp = sig["disp"]
        return [
            debug.yes_no("Player died", sig["died"]),
            debug.check("Round time", sig["t"], ">", config.SETUP_MAX_TIME_SECS, unit="s",
                        param="SETUP_MAX_TIME_SECS"),
            debug.check("HP lost in one sample", drop if drop is not None else 0.0, ">=",
                        config.SETUP_HP_DROP_THRESHOLD, unit="hp", param="SETUP_HP_DROP_THRESHOLD",
                        ok=drop is not None and drop >= config.SETUP_HP_DROP_THRESHOLD),
            debug.yes_no("Kill scored", sig["killed"]),
            debug.check("Terminal polygon", sig["terminal"] or "none", "==", "terminal",
                        ok=sig["terminal"] is not None),
            debug.check("Displacement over idle window", disp if disp is not None else "window not full",
                        "<", config.SETUP_IDLE_DISPLACEMENT_THRESHOLD, unit="u" if disp is not None else "",
                        param="SETUP_IDLE_DISPLACEMENT_THRESHOLD",
                        ok=disp is not None and disp < config.SETUP_IDLE_DISPLACEMENT_THRESHOLD),
        ]

    def _log_exit(self, ctx: PlayerRoundContext, i: int, reason: str, sig: dict) -> None:
        t_exit = float(ctx.times[i])
        ctx.logs.append({
            "round": ctx.rnd, "t": round(t_exit, 2), "slot": ctx.slot,
            "t0": round(float(ctx.times[0]), 2), "t1": round(t_exit, 2),
            "msg": f"EXIT INITIAL_SETUP → {reason} [{clock(ctx.times[i])}]",
            "debug": debug.build(
                self.NAME, True, f"Exited: {reason}",
                [debug.section(f"Exit triggers at {t_exit:.1f}s (tick = fired)", *self._exit_rows(sig))]),
        })
