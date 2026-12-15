from __future__ import annotations

import math

import numpy as np

from src.layer1_states import debug
from src.layer1_states.base import MicroState, PlayerRoundContext

# criterion key -> (label, op, unit, config constant that is its limit)
_CRITERIA = (
    ("span", "Step span", "<=", "s", "JIGGLE_WINDOW_SECS"),
    ("amp", "Step amplitude", ">=", "u", "JIGGLE_MIN_AMPLITUDE"),
    ("dist", "Return distance", "<=", "u", "JIGGLE_MAX_RETURN"),
    ("turn", "View turn", "<=", "deg", "JIGGLE_MAX_YAW_CHANGE"),
)


class JigglePeek(MicroState):
    """A quick step out and back at one spot with the view held on the same angle.

    Segment = samples s..e (e - s >= 2, times[e] - times[s] <= JIGGLE_WINDOW_SECS), every sample alive
    and unassigned. Amplitude = largest XY distance of the samples strictly between s and e from sample
    s (>= JIGGLE_MIN_AMPLITUDE); return = XY distance of e from s (<= JIGGLE_MAX_RETURN); view turn =
    largest absolute wrapped yaw difference of s..e against s (<= JIGGLE_MAX_YAW_CHANGE). Segments are
    picked greedily and never overlap: earliest end e, then the shortest valid span (latest start), so
    still samples before the step are not padded in. Peeks then join into one jiggle period when the next
    starts within JIGGLE_MERGE_SECS of the previous one's end and within JIGGLE_MERGE_RADIUS of where the
    period started, with the player alive and unassigned in between; the gap is claimed too. Claims only
    "NONE" micro ticks; priority 2 (after the flash reaction, before the aim-holding states).
    """
    NAME = "JIGGLE_PEEK"
    PRIORITY = 2

    def process(self, ctx: PlayerRoundContext) -> None:
        tables = self._tables(ctx, ctx.micro)
        for period in self._periods(ctx, tables, ctx.micro):
            s, e = period[0][0], period[-1][1]
            ctx.micro[s:e + 1] = self.NAME
            self._log(ctx, s, e, self._sections(ctx, tables, period))

    # ── the segment search, read-only: used by process() AND explain() ───────

    @staticmethod
    def _runs(ctx: PlayerRoundContext, tables: dict | None) -> list[tuple[int, int]]:
        """Every accepted (start, end): earliest end, shortest valid span, never overlapping."""
        if tables is None:
            return []
        runs: list[tuple[int, int]] = []
        lo = 0                       # first sample a new segment may use (after the previous one)
        for e in np.flatnonzero(tables["first_d"] >= 0):
            s = int(e) - int(tables["first_d"][e])
            if s >= lo:              # a longer span would start even earlier, so only the shortest matters
                runs.append((s, int(e)))
                lo = int(e) + 1
        return runs

    @classmethod
    def _periods(cls, ctx: PlayerRoundContext, tables: dict | None, base: np.ndarray) -> list[list[tuple]]:
        """The accepted peeks grouped into jiggle periods: [(start, end, merge rows or None), ...] per period."""
        periods: list[list[tuple]] = []
        for s, e in cls._runs(ctx, tables):
            if periods:
                rows = cls._merge_rows(ctx, base, periods[-1], s)
                if all(r["ok"] for r in rows):
                    periods[-1].append((s, e, rows))
                    continue
            periods.append([(s, e, None)])
        return periods

    @staticmethod
    def _merge_rows(ctx: PlayerRoundContext, base: np.ndarray, period: list[tuple], s: int) -> list[dict]:
        """Debug rows deciding whether the peek starting at s joins the period; their ok IS the decision."""
        from src import config
        p0, prev_e = period[0][0], period[-1][1]
        gap = float(ctx.times[s] - ctx.times[prev_e])
        spot = float(np.hypot(ctx.xs[s] - ctx.xs[p0], ctx.ys[s] - ctx.ys[p0]))
        between = slice(prev_e + 1, s)
        clear = bool(np.all(ctx.alive[between]) and np.all(np.asarray(base[between]) == "NONE"))
        return [debug.check("Gap after the previous peek", gap, "<=", config.JIGGLE_MERGE_SECS, unit="s",
                            param="JIGGLE_MERGE_SECS"),
                debug.check("Start from the period's spot", spot, "<=", config.JIGGLE_MERGE_RADIUS, unit="u",
                            param="JIGGLE_MERGE_RADIUS"),
                debug.yes_no("Alive and unassigned in between", clear)]

    def _sections(self, ctx: PlayerRoundContext, tables: dict, period: list[tuple]) -> list[dict]:
        """One Debug section per peek of the period, each with its step rows and, after the first, why it joined."""
        out = []
        for k, (s, e, merge) in enumerate(period):
            t0, t1 = float(ctx.times[s]), float(ctx.times[e])
            rows = self._rows(ctx, tables, s, e - s) + (merge or [])
            out.append(debug.section(f"Peek {k + 1} of {len(period)}: {t0:.1f}s to {t1:.1f}s", *rows))
        return out

    def _tables(self, ctx: PlayerRoundContext, base: np.ndarray) -> dict | None:
        """Per (start s, span d) value and pass/fail tables, column d = segment s..s+d (NaN past the data).

        The geometry is memoised in ctx.scratch per window; the slider comparisons and the "unassigned"
        count are redone per call (explain() replays on ctx.before while process() reads ctx.micro).
        """
        from src import config
        if ctx.yaws is None or ctx.n == 0:
            return None
        # +2 spare samples: the grid is not uniform (extra ticks around a death), the span check is the limit
        w = math.ceil(config.JIGGLE_WINDOW_SECS * config.SAMPLE_HZ) + 2
        key = ("jiggle_geometry", w)
        if key not in ctx.scratch:
            ctx.scratch[key] = self._geometry(ctx, w)
        t = dict(ctx.scratch[key])
        bad_none = np.concatenate([[0], np.cumsum(np.asarray(base) != "NONE")])
        t["ok_none"] = (bad_none[t["end1"]] - bad_none[t["start"]]) == 0
        t["ok_span"] = t["span"] <= config.JIGGLE_WINDOW_SECS
        t["ok_amp"] = t["amp"] >= config.JIGGLE_MIN_AMPLITUDE
        t["ok_dist"] = t["dist"] <= config.JIGGLE_MAX_RETURN
        t["ok_turn"] = t["turn"] <= config.JIGGLE_MAX_YAW_CHANGE
        ok = t["ok_span"] & t["ok_alive"] & t["ok_none"] & t["ok_amp"] & t["ok_dist"] & t["ok_turn"]
        ok[:, :2] = False                       # a step needs an interior sample: d >= 2
        # ok_end[e, d] = segment (e-d)..e qualifies; first_d[e] = its shortest span (-1: none)
        ok_end = np.zeros_like(ok)
        for d in range(2, w + 1):
            ok_end[d:, d] = ok[:ctx.n - d, d]
        t["first_d"] = np.where(ok_end.any(axis=1), ok_end.argmax(axis=1), -1)
        t["n_ok"] = sum(t[k].astype(int) for k in ("ok_span", "ok_alive", "ok_none", "ok_amp", "ok_dist", "ok_turn"))
        return t

    def _geometry(self, ctx: PlayerRoundContext, w: int) -> dict:
        """Slider-independent (given the window) span / distance / amplitude / view-turn / alive tables."""
        n = ctx.n
        start = np.arange(n)[:, None]
        end = np.minimum(start + np.arange(w + 1)[None, :], n - 1)
        valid = start + np.arange(w + 1)[None, :] < n
        dist = np.where(valid, np.hypot(ctx.xs[end] - ctx.xs[start], ctx.ys[end] - ctx.ys[start]), np.nan)
        turn = np.where(valid, np.abs(self._wrap(ctx.yaws[end] - ctx.yaws[start])), np.nan)
        # amplitude of s..s+d = max distance over the interior samples 1..d-1
        amp = np.hstack([np.full((n, 1), np.nan), np.fmax.accumulate(dist, axis=1)[:, :w]])
        bad_alive = np.concatenate([[0], np.cumsum(~np.asarray(ctx.alive, dtype=bool))])
        return {"w": w, "start": start, "end1": end + 1, "dist": dist, "amp": amp,
                "turn": np.fmax.accumulate(turn, axis=1),
                "span": np.where(valid, ctx.times[end] - ctx.times[start], np.nan),
                "ok_alive": valid & ((bad_alive[end + 1] - bad_alive[start]) == 0)}

    @staticmethod
    def _wrap(deg: np.ndarray) -> np.ndarray:
        """Angle difference folded into [-180, 180)."""
        return (deg + 180.0) % 360.0 - 180.0

    @staticmethod
    def _rows(ctx: PlayerRoundContext, tables: dict, s: int, d: int) -> list[dict]:
        """Debug rows of the segment s..s+d; each row's ok IS the table cell the decision used."""
        from src import config
        rows = []
        for key, label, op, unit, const in _CRITERIA:
            value = float(tables[key][s, d])
            rows.append(debug.check(label, value if math.isfinite(value) else "n/a", op, getattr(config, const),
                                    unit=unit, param=const, ok=bool(tables["ok_" + key][s, d])))
        rows[1:1] = [debug.yes_no("Alive throughout", bool(tables["ok_alive"][s, d])),
                     debug.yes_no("Unassigned throughout", bool(tables["ok_none"][s, d]))]
        return rows

    # ── logging ──────────────────────────────────────────────────────────────

    def _log(self, ctx: PlayerRoundContext, s: int, e: int, sections: list[dict]) -> None:
        t0, t1 = float(ctx.times[s]), float(ctx.times[e])
        avg = float(np.mean(ctx.speeds[s:e + 1]))
        ctx.logs.append({
            "round": ctx.rnd, "t": round(t0, 2), "slot": ctx.slot,
            "t0": round(t0, 2), "t1": round(t1, 2),
            "msg": f"{self.NAME}: [Duration: {t1 - t0:.1f}s, Avg Spd: {avg:.0f}]",
            "dur": round(t1 - t0, 1), "avgSpd": round(avg),
            "debug": debug.build(self.NAME, True, f"Jiggle {t0:.1f}s to {t1:.1f}s ({len(sections)} peeks)",
                                 sections),
        })

    # ── explain: why is tick i (not) part of a jiggle ────────────────────────

    def explain(self, ctx: PlayerRoundContext, i: int) -> dict | None:
        base = ctx.before.get(self.NAME)
        if base is None or ctx.n == 0:
            return None
        t = float(ctx.times[i])
        if ctx.yaws is None:
            return debug.build(self.NAME, False, "Not detected: no view data",
                               [debug.section(f"At {t:.1f}s", debug.fact("View yaw data", "missing"))])
        tables = self._tables(ctx, base)
        for period in self._periods(ctx, tables, base):
            s, e = period[0][0], period[-1][1]
            if s <= i <= e:
                t0, t1 = float(ctx.times[s]), float(ctx.times[e])
                return debug.build(self.NAME, True, f"Jiggle {t0:.1f}s to {t1:.1f}s ({len(period)} peeks)",
                                   self._sections(ctx, tables, period))
        lo = 0
        for s, e in self._runs(ctx, tables):
            if e < i:
                lo = e + 1
        # Not claimed: no step ending here (after the previous jiggle) qualified. Show the closest one.
        spans = range(2, min(tables["w"], i - lo) + 1)
        if not spans:
            return debug.build(self.NAME, False, "Not detected: too few samples before this tick",
                               [debug.section(f"At {t:.1f}s", debug.fact("Samples available", i - lo))])
        d = max(spans, key=lambda d: int(tables["n_ok"][i - d, d]))
        rows = self._rows(ctx, tables, i - d, d)
        failed = next((r["label"] for r in rows if not r["ok"]), None)
        return debug.build(self.NAME, False, f"Not detected: {failed}",
                           [debug.section(f"Best step from {float(ctx.times[i - d]):.1f}s to {t:.1f}s", *rows)])
