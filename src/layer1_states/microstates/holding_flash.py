from __future__ import annotations

import numpy as np

from src.layer1_states import debug
from src.layer1_states.base import MicroState, PlayerRoundContext


class HoldingFlash(MicroState):
    """Waiting with a flashbang out, ready to pop it for a teammate's peek or an entry.

    A tick qualifies when the player is alive, holds a flash (ctx.weapons in HOLD_FLASH_WEAPONS) and moves slower
    than HOLD_FLASH_MAX_SPEED. A run of qualifying ticks lasting at least HOLD_FLASH_MIN_SECS of elapsed time is
    claimed. Whether the flash is then thrown is not part of the rule: the state must be readable while it
    happens. On 10 FUT Ancient demos, holds of 4 to 8 s were 77 % standing still and 75 % ended in a throw; holds
    under 0.5 s are weapon cycling (1 % thrown).

    Priority 4, after CROSS_PUTTING, and it overrides CROSS_PUTTING on purpose: a player holding an angle with a
    flash out is waiting to throw it, which says more than the aim. Otherwise it claims only "NONE" micro ticks.
    Never triggers without weapon data.
    """
    NAME = "HOLDING_FLASH"
    PRIORITY = 4
    _OVERRIDES = ("NONE", "CROSS_PUTTING")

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

    def _eligible(self, ctx: PlayerRoundContext, base: np.ndarray, config) -> np.ndarray | None:
        if ctx.weapons is None:
            return None
        flash = np.isin(np.asarray(ctx.weapons, dtype=object), list(config.HOLD_FLASH_WEAPONS))
        return (np.asarray(ctx.alive, dtype=bool) & flash & (ctx.speeds < config.HOLD_FLASH_MAX_SPEED)
                & np.isin(np.asarray(base, dtype=object), list(self._OVERRIDES)))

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
        return debug.check("Flash out for", float(ctx.times[e] - ctx.times[s]), ">=", config.HOLD_FLASH_MIN_SECS,
                           unit="s", param="HOLD_FLASH_MIN_SECS")

    def _tick_rows(self, ctx: PlayerRoundContext, base: np.ndarray, i: int, config) -> list[dict]:
        weapon = str(ctx.weapons[i]) or "unknown"
        return [
            debug.check("Micro state before", str(base[i]), "in", " or ".join(self._OVERRIDES),
                        ok=base[i] in self._OVERRIDES),
            debug.yes_no("Alive", bool(ctx.alive[i])),
            debug.check("Weapon in hand", weapon, "in", ", ".join(config.HOLD_FLASH_WEAPONS),
                        ok=weapon in config.HOLD_FLASH_WEAPONS),
            debug.check("Speed", float(ctx.speeds[i]), "<", config.HOLD_FLASH_MAX_SPEED, unit="u/s",
                        param="HOLD_FLASH_MAX_SPEED"),
        ]

    # ── log / explain ───────────────────────────────────────────────────────

    def _log(self, ctx: PlayerRoundContext, s: int, e: int, config) -> None:
        t0, t1 = float(ctx.times[s]), float(ctx.times[e])
        avg = float(np.mean(ctx.speeds[s:e + 1]))
        ctx.logs.append({
            "round": ctx.rnd, "t": round(t0, 2), "slot": ctx.slot,
            "t0": round(t0, 2), "t1": round(t1, 2),
            "msg": f"{self.NAME}: [Duration: {t1 - t0:.1f}s, Avg Spd: {avg:.0f}]",
            "dur": round(t1 - t0, 1), "avgSpd": round(avg),
            "debug": debug.build(self.NAME, True, f"Flash out for {t1 - t0:.1f}s", [
                debug.section("Run", self._length_row(ctx, s, e, config)),
                debug.section(f"Criteria at entry ({t0:.1f}s)", *self._tick_rows(ctx, ctx.micro, s, config)),
            ]),
        })

    def explain(self, ctx: PlayerRoundContext, i: int) -> dict | None:
        from src import config
        base = ctx.before.get(self.NAME)
        if base is None or ctx.n == 0:
            return None
        t = float(ctx.times[i])
        if ctx.weapons is None:
            return debug.build(self.NAME, False, "No weapon data",
                               [debug.section("Signal", debug.fact("Weapon in hand", "missing"))])
        rows = self._tick_rows(ctx, base, i, config)
        run = next(((s, e) for s, e in self._runs(ctx, base, config) if s <= i <= e), None)
        if run is not None:
            rows.append(self._length_row(ctx, run[0], run[1], config))
        ok = all(r["ok"] for r in rows)
        failed = next((r["label"] for r in rows if not r["ok"]), None)
        return debug.build(self.NAME, ok, "Detected" if ok else f"Not detected: {failed}",
                           [debug.section(f"Criteria at {t:.1f}s", *rows)])
