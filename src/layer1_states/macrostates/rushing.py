from src.layer1_states import debug
from src.layer1_states.base import MacroState, PlayerRoundContext
import numpy as np
from src import config

class Rushing(MacroState):
    """Fast site executes / retakes, evaluated over REPOSITION clusters left by Rotating.

    Each cluster is split at subregion changes; a segment rushes when its average speed reaches the
    side's minimum. Adjacent speed-passing segments are merged, then the merged block must also
    start/end on the configured region sides and last long enough, else it reverts to REPOSITION.
    Priority 3: after Rotating produced the REPOSITION it consumes. What it rejects stays REPOSITION.
    """
    NAME = "RUSHING"
    PRIORITY = 3

    def process(self, ctx: PlayerRoundContext) -> None:
        merged = self._blocks(ctx, ctx.states)
        for log in merged:
            log["debug"] = self._debug(log.pop("rush_debug"), ctx.side)
            log.pop("start_idx", None)
            log.pop("end_idx", None)
        ctx.logs.extend(merged)

    def explain(self, ctx: PlayerRoundContext, i: int) -> dict | None:
        """Why tick `i` is (or is not) part of a rush, replayed on the states Rushing saw."""
        base = ctx.before.get(self.NAME)
        if base is None or ctx.n == 0:
            return None
        t = float(ctx.times[i])
        if base[i] != "REPOSITION":
            return debug.build(self.NAME, False, "Not evaluated: tick is not REPOSITION at this stage", [
                debug.section(f"Gate at {t:.1f}s",
                              debug.check("State before Rushing", str(base[i]), "==", "REPOSITION", ok=False))])
        for log in self._blocks(ctx, base.copy()):
            if log["start_idx"] <= i < log["end_idx"]:
                return self._debug(log["rush_debug"], ctx.side)
        return debug.build(self.NAME, False, "Not a rush: segment too short to evaluate", [
            debug.section(f"Segment at {t:.1f}s", debug.fact("Reposition cluster", "1 sample or fewer"))])

    # Start/end region rules by config value: (region side, player side, enemy side) -> passes?
    _ANY = staticmethod(lambda side, me, enemy: side not in ("unknown", ""))
    _START_RULES = {
        "same": lambda side, me, enemy: side == me,
        "neutral": lambda side, me, enemy: side == "neutral",
        "same_or_neutral": lambda side, me, enemy: side in (me, "neutral"),
        "not_enemy": lambda side, me, enemy: side != enemy and side not in ("unknown", ""),
    }
    _END_RULES = {
        "enemy": lambda side, me, enemy: side == enemy,
        "ct": lambda side, me, enemy: side == "ct",
        "t": lambda side, me, enemy: side == "t",
        "neutral": lambda side, me, enemy: side == "neutral",
        "not_same": lambda side, me, enemy: side != me and side not in ("unknown", ""),
    }

    def _blocks(self, ctx: PlayerRoundContext, states) -> list[dict]:
        """Rush candidates over the REPOSITION clusters of `states`, merged and judged.

        Writes RUSHING / REPOSITION into `states` (pass states to apply, a copy to explain).
        Each returned log still carries its raw `rush_debug`, `start_idx` and `end_idx`.
        """
        rules = self._rules(ctx)
        logs: list[dict] = []
        for start, end in self._clusters(ctx, states):
            bounds = self._bounds(ctx, start, end)
            logs += [self._segment(ctx, states, bounds, s, rules) for s in range(len(bounds) - 1)]
        return self._finalize(states, self._merge(logs)) if logs else []

    def _rules(self, ctx: PlayerRoundContext) -> dict:
        """Everything a segment is judged against, read from config at call time."""
        me = ctx.side.lower()
        region_side: dict[str, str] = {}
        if ctx.sr_map is not None and ctx.subregions is not None:
            region_side = {r.name: r.affinity.lower() for r in ctx.sr_map.all_regions}
        return {
            "me": me, "enemy": "ct" if me == "t" else "t", "region_side": region_side,
            "min_speed": config.RUSHING_MIN_AVG_SPEED_T if ctx.side == "T" else config.RUSHING_MIN_AVG_SPEED_CT,
            "start_rule": self._START_RULES.get(config.RUSHING_START_TARGET, self._ANY),
            "end_rule": self._END_RULES.get(config.RUSHING_END_TARGET, self._ANY),
        }

    @staticmethod
    def _clusters(ctx: PlayerRoundContext, states) -> list[tuple[int, int]]:
        """(start, exclusive end) of every REPOSITION cluster longer than one sample."""
        out: list[tuple[int, int]] = []
        i = 0
        while i < ctx.n:
            if states[i] != "REPOSITION":
                i += 1
                continue
            start = i
            while i < ctx.n and states[i] == "REPOSITION":
                i += 1
            if i - start > 1:
                out.append((start, i))
        return out

    @staticmethod
    def _bounds(ctx: PlayerRoundContext, start: int, end: int) -> list[int]:
        """Split a cluster at every subregion change into subregion-to-subregion segments."""
        bounds = [start]
        if ctx.subregions is not None:
            bounds += [j for j in range(start + 1, end) if str(ctx.subregions[j]) != str(ctx.subregions[j - 1])]
        return bounds + [end]

    @staticmethod
    def _segment(ctx: PlayerRoundContext, states, bounds: list[int], s: int, rules: dict) -> dict:
        """Judge one segment on speed and region sides; mark it RUSHING when its speed passes."""
        seg_start, seg_end = bounds[s], bounds[s + 1]
        regions = ctx.subregions
        start_region = (str(regions[seg_start if s == 0 else seg_start - 1]) if regions is not None else "Unknown")
        end_region = str(regions[seg_end - 1]) if regions is not None else "Unknown"
        start_side = rules["region_side"].get(start_region, "unknown")
        end_side = rules["region_side"].get(end_region, "unknown")
        t_start, t_end = float(ctx.times[seg_start]), float(ctx.times[seg_end - 1])
        seg_avg = float(np.mean(ctx.speeds[seg_start:seg_end]))
        pass_speed = seg_avg >= rules["min_speed"]
        if pass_speed:
            states[seg_start:seg_end] = "RUSHING"
        return {
            "round": ctx.rnd, "t": round(t_start, 2), "slot": ctx.slot,
            "t0": round(t_start, 2), "t1": round(t_end, 2),
            "msg": f"RUSHING{'' if pass_speed else ' (failed)'}: {start_region} → {end_region} (avg {seg_avg:.0f}u/s)",
            "dur": round(t_end - t_start, 1), "avgSpd": round(seg_avg),
            "start_idx": seg_start, "end_idx": seg_end,
            "rush_debug": {
                "burstSpd": round(seg_avg, 1),
                "minSpeed": round(rules["min_speed"], 1), "passSpeed": bool(pass_speed),
                "startRegion": start_region, "startSide": start_side, "startTarget": config.RUSHING_START_TARGET,
                "passStart": bool(rules["start_rule"](start_side, rules["me"], rules["enemy"])),
                "endRegion": end_region, "endSide": end_side, "endTarget": config.RUSHING_END_TARGET,
                "passEnd": bool(rules["end_rule"](end_side, rules["me"], rules["enemy"])),
                "minDuration": round(config.RUSHING_MIN_DURATION_SECS, 2),
                "duration": round(t_end - t_start, 1), "passed": bool(pass_speed),
            },
        }

    @staticmethod
    def _merge(logs: list[dict]) -> list[dict]:
        """Merge adjacent speed-passing segments so a multi-region rush appears as one block."""
        merged = [logs[0]]
        for cur in logs[1:]:
            prev = merged[-1]
            if not (prev["msg"].startswith("RUSHING:") and cur["msg"].startswith("RUSHING:")
                    and abs(cur["t0"] - prev["t1"]) <= config.RUSHING_MERGE_GAP_SECS):
                merged.append(cur)
                continue
            prev_d, cur_d = prev["rush_debug"], cur["rush_debug"]
            dur1, dur2 = prev["dur"], cur["dur"]
            total_dur = dur1 + dur2
            prev["t1"] = cur["t1"]
            if total_dur > 0:   # speeds are averaged weighted by duration (rounded values, as always)
                prev["avgSpd"] = round((dur1 * prev["avgSpd"] + dur2 * cur["avgSpd"]) / total_dur)
                prev_d["burstSpd"] = round((dur1 * prev_d["burstSpd"] + dur2 * cur_d["burstSpd"]) / total_dur, 1)
            prev["dur"] = round(total_dur, 1)
            prev["end_idx"] = cur["end_idx"]
            prev_d["endRegion"], prev_d["endSide"], prev_d["passEnd"] = cur_d["endRegion"], cur_d["endSide"], cur_d["passEnd"]
            prev["msg"] = f"RUSHING: {prev_d['startRegion']} → {cur_d['endRegion']} (avg {prev['avgSpd']}u/s)"
        return merged

    @staticmethod
    def _finalize(states, merged: list[dict]) -> list[dict]:
        """Apply the side and duration rules to the merged blocks; failures revert to REPOSITION."""
        for log in merged:
            if not log["msg"].startswith("RUSHING:"):
                continue
            d = log["rush_debug"]
            dur = log["t1"] - log["t0"]
            d["duration"] = round(dur, 1)
            d["minDuration"] = round(config.RUSHING_MIN_DURATION_SECS, 2)
            d["passDuration"] = dur >= config.RUSHING_MIN_DURATION_SECS
            d["passed"] = d["passSpeed"] and d["passStart"] and d["passEnd"] and d["passDuration"]
            if not d["passed"]:
                if log["end_idx"] > log["start_idx"]:
                    states[log["start_idx"]:log["end_idx"]] = "REPOSITION"
                log["msg"] = f"RUSHING (failed): {d['startRegion']} → {d['endRegion']} (avg {log['avgSpd']}u/s)"
        return merged

    @staticmethod
    def _debug(d: dict, side: str) -> dict:
        """Check rows for a finished block; `ok` values are the ones the decision used."""
        min_dur = d["minDuration"]
        pass_dur = d.get("passDuration", d["duration"] >= min_dur)
        speed_param = "RUSHING_MIN_AVG_SPEED_T" if side == "T" else "RUSHING_MIN_AVG_SPEED_CT"
        rows = [
            debug.check("Average speed", d["burstSpd"], ">=", d["minSpeed"], unit="u/s",
                        param=speed_param, ok=d["passSpeed"]),
            debug.check("Start region", f"{d['startRegion']} ({d['startSide']})", "target",
                        d["startTarget"], param="RUSHING_START_TARGET", ok=d["passStart"]),
            debug.check("End region", f"{d['endRegion']} ({d['endSide']})", "target",
                        d["endTarget"], param="RUSHING_END_TARGET", ok=d["passEnd"]),
            debug.check("Duration", d["duration"], ">=", min_dur, unit="s",
                        param="RUSHING_MIN_DURATION_SECS", ok=pass_dur),
        ]
        return debug.build(
            Rushing.NAME, d["passed"], "Rush" if d["passed"] else "Not a rush",
            [debug.section(f"{d['startRegion']} to {d['endRegion']}", *rows)])
