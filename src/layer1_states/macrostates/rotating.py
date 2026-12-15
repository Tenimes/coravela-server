from __future__ import annotations

import numpy as np

from src import config
from src.layer1_states import debug
from src.layer1_states.base import MacroState, PlayerRoundContext
from src.layer1_states import prepared_data as _pd   # site positions are read at call time, never copied at import


class Rotating(MacroState):
    """Movement from one bombsite toward the other, found from nav-distance peaks and valleys.

    Works on contiguous "NONE" runs. For each site the run is scanned for a distance peak followed
    by a valley; the pair counts as a rotation when proximity, target radius, shift and speed all
    pass. Everything else in the run becomes REPOSITION (consumed later by Rushing). Runs shorter
    than 1s become WAITING. Priority 2: after Waiting has claimed stationary holds.
    """
    NAME = "ROTATING"
    PRIORITY = 2

    def process(self, ctx: PlayerRoundContext) -> None:
        i = 0
        while i < ctx.n:
            if not ctx.alive[i]:
                i += 1
                continue
            if ctx.states[i] != "NONE":
                i += 1
                continue
            end = self._run_end(ctx, ctx.states, i)
            self._apply(ctx, self._analyze(ctx, i, end))
            i = end

    @staticmethod
    def _run_end(ctx: PlayerRoundContext, states, start: int) -> int:
        """Exclusive end of the NONE-and-alive run that begins at `start`."""
        end = start
        while end < ctx.n and states[end] == "NONE" and ctx.alive[end]:
            end += 1
        return end

    # ── analysis: read-only, shared by process() and explain() ───────────────

    def _analyze(self, ctx: PlayerRoundContext, start_idx: int, end_idx: int) -> dict:
        """Evaluate one NONE run [start_idx, end_idx). Never mutates ctx."""
        last_idx = end_idx - 1
        res = {
            "start": start_idx, "end": end_idx, "last": last_idx,
            "dur": float(ctx.times[last_idx] - ctx.times[start_idx]),
            "path_regions": [], "direction": None, "rot_start": start_idx, "rot_end": last_idx,
            "vel": 0, "rot_a": None, "rot_b": None, "chosen": None, "nav_dists": [],
        }
        if res["dur"] < 1.0:
            return res
        res["path_regions"] = self._path_regions(ctx, start_idx, end_idx)
        if not (ctx.map_name and _pd.A_SITE_POS and _pd.B_SITE_POS):
            return res

        dist_a, dist_b, res["nav_dists"] = self._nav_series(ctx, start_idx, end_idx)
        limits = self._limits(ctx)
        res["rot_a"] = self._evaluate(ctx, start_idx, dist_a, "A", dist_b, limits)
        res["rot_b"] = self._evaluate(ctx, start_idx, dist_b, "B", dist_a, limits)
        chosen = next((r for r in (res["rot_a"], res["rot_b"]) if r and r["pass"]), None)
        if chosen:
            res.update(chosen=chosen, direction=chosen["site"], rot_start=chosen["first"],
                       rot_end=chosen["last"], vel=chosen["vel"])
        return res

    @staticmethod
    def _limits(ctx: PlayerRoundContext) -> dict:
        """Thresholds for this player's side, read from config at call time."""
        side = "CT" if ctx.side == "CT" else "T"
        return {"side": side, "speed": config.ROT_MIN_AVG_SPEED,
                "shift": getattr(config, f"ROT_{side}_SHIFT"), "target": getattr(config, f"ROT_{side}_TARGET"),
                "prox": getattr(config, f"ROT_{side}_PROXIMITY")}

    @staticmethod
    def _path_regions(ctx: PlayerRoundContext, start_idx: int, end_idx: int) -> list[str]:
        """Named regions the player walked through, consecutive repeats collapsed, unknowns skipped."""
        if ctx.subregions is not None:
            names = (str(ctx.subregions[k]) for k in range(start_idx, end_idx))
        elif ctx.sr_map:
            def named(k):
                sr = ctx.sr_map.find_subregion(float(ctx.xs[k]), float(ctx.ys[k]))
                return sr.name if sr else "Unknown"
            names = (named(k) for k in range(start_idx, end_idx))
        else:
            return []
        path: list[str] = []
        for name in names:
            if name != "Unknown" and (not path or path[-1] != name):
                path.append(name)
        return path

    @staticmethod
    def _nav_series(ctx: PlayerRoundContext, start_idx: int, end_idx: int):
        """Nav distance to site A and B for every tick of the run (queried about once a second).

        Returns (dist_a, dist_b, [[t, a, b], ...] at the queried ticks, for the debug panel).
        """
        from src.data.nav_manager import NavManager
        n = end_idx - start_idx
        dist_a, dist_b = np.zeros(n), np.zeros(n)
        last_calc_time, last_dist_a, last_dist_b = -100.0, 0.0, 0.0
        nav_dists: list[list] = []
        for idx, k in enumerate(range(start_idx, end_idx)):
            t_k = float(ctx.times[k])
            if t_k - last_calc_time >= 1.0 or idx == n - 1:
                p_k = (float(ctx.xs[k]), float(ctx.ys[k]), float(ctx.zs[k]))
                last_dist_a = NavManager.get_nav_distance(ctx.map_name, p_k, _pd.A_SITE_POS)
                last_dist_b = NavManager.get_nav_distance(ctx.map_name, p_k, _pd.B_SITE_POS)
                nav_dists.append([round(t_k, 2), int(last_dist_a), int(last_dist_b)])
                last_calc_time = t_k
            dist_a[idx] = last_dist_a
            dist_b[idx] = last_dist_b
        return dist_a, dist_b, nav_dists

    @staticmethod
    def _evaluate(ctx: PlayerRoundContext, start_idx: int, d_array, target_name: str, other_d_array, limits: dict):
        """Rotation toward one site: the distance peak, then the valley after it, judged on four criteria."""
        if len(d_array) == 0 or d_array[0] <= 0:
            return None
        rel_first = int(np.argmax(d_array))
        if rel_first == len(d_array) - 1:
            return None
        rel_last = rel_first + int(np.argmin(d_array[rel_first:]))
        if rel_first == rel_last:
            return None
        first_k, last_k = start_idx + rel_first, start_idx + rel_last

        p_val = float(other_d_array[rel_first])
        r_val = float(d_array[rel_last])
        s_val = float(d_array[rel_first] - d_array[rel_last])
        v_val = float(np.mean(ctx.speeds[first_k:last_k + 1]))
        side = limits["side"]
        rows = [
            debug.check("Distance to other site at peak", p_val, "<", limits["prox"], unit="u",
                        param=f"ROT_{side}_PROXIMITY"),
            debug.check(f"Distance to site {target_name} at valley", r_val, "<", limits["target"],
                        unit="u", param=f"ROT_{side}_TARGET"),
            debug.check(f"Distance closed to site {target_name} (peak to valley)", s_val, ">",
                        limits["shift"], unit="u", param=f"ROT_{side}_SHIFT"),
            debug.check("Average speed", v_val, ">=", limits["speed"], unit="u/s", param="ROT_MIN_AVG_SPEED"),
        ]
        title = (f"Rotation to {target_name}: peak {float(ctx.times[first_k]):.1f}s, "
                 f"valley {float(ctx.times[last_k]):.1f}s")
        return {"first": first_k, "last": last_k, "vel": v_val, "site": target_name,
                "pass": all(r["ok"] for r in rows), "title": title, "rows": rows}

    def _verdict(self, ctx: PlayerRoundContext, a: dict) -> str:
        candidates = [r for r in (a["rot_a"], a["rot_b"]) if r]
        if a["direction"]:
            return f"Rotation to {a['direction']}"
        if not (ctx.map_name and _pd.A_SITE_POS and _pd.B_SITE_POS):
            return "Not evaluated (no map or site positions)"
        if candidates:
            return "No rotation: a criterion failed"
        return "No rotation: no distance peak followed by a valley"

    # ── apply: the only place ROTATING / REPOSITION / WAITING are written ────

    def _apply(self, ctx: PlayerRoundContext, a: dict) -> None:
        start_idx, end_idx, last_idx = a["start"], a["end"], a["last"]
        if a["dur"] < 1.0:
            ctx.states[start_idx:end_idx] = "WAITING"
            return

        path_str = " → ".join(a["path_regions"])
        live_rows = [debug.live(t, debug.fact("Nav distance to site A", da, unit="u"),
                                debug.fact("Nav distance to site B", db, unit="u"))
                     for t, da, db in a["nav_dists"]]

        if a["direction"]:
            rot_start_k, rot_end_k = a["rot_start"], a["rot_end"]
            ctx.states[start_idx:rot_start_k] = "REPOSITION"
            if rot_start_k > start_idx:
                self._reposition_log(ctx, start_idx, rot_start_k - 1, rot_start_k, f"{path_str} (Pre-Rotation)")

            ctx.states[rot_start_k:rot_end_k + 1] = self.NAME
            ctx.logs.append({
                "round": ctx.rnd, "t": round(float(ctx.times[rot_start_k]), 2), "slot": ctx.slot,
                "t0": round(float(ctx.times[rot_start_k]), 2), "t1": round(float(ctx.times[rot_end_k]), 2),
                "msg": f"{self.NAME} → {a['direction']}",
                "dur": round(float(ctx.times[rot_end_k] - ctx.times[rot_start_k]), 1),
                "avgSpd": round(a["vel"]),
                "debug": debug.build(self.NAME, True, self._verdict(ctx, a),
                                     [debug.section(a["chosen"]["title"], *a["chosen"]["rows"])], live_rows),
            })

            post_start = rot_end_k + 1
            ctx.states[post_start:end_idx] = "REPOSITION"
            if end_idx > post_start:
                self._reposition_log(ctx, post_start, last_idx, end_idx, f"{path_str} (Post-Rotation)")
            return

        ctx.states[start_idx:end_idx] = "REPOSITION"
        candidates = [r for r in (a["rot_a"], a["rot_b"]) if r]
        ctx.logs.append({
            "round": ctx.rnd, "t": round(float(ctx.times[start_idx]), 2), "slot": ctx.slot,
            "t0": round(float(ctx.times[start_idx]), 2), "t1": round(float(ctx.times[last_idx]), 2),
            "msg": f"REPOSITION: {path_str}",
            "dur": round(a["dur"], 1),
            "avgSpd": round(float(np.mean(ctx.speeds[start_idx:end_idx]))),
            "debug": debug.build(self.NAME, False, self._verdict(ctx, a),
                                 [debug.section(r["title"], *r["rows"]) for r in candidates], live_rows),
        })

    @staticmethod
    def _reposition_log(ctx: PlayerRoundContext, first: int, last: int, stop: int, label: str) -> None:
        """REPOSITION log for ticks [first, last]; `stop` is the exclusive end for the speed mean."""
        ctx.logs.append({
            "round": ctx.rnd, "t": round(float(ctx.times[first]), 2), "slot": ctx.slot,
            "t0": round(float(ctx.times[first]), 2), "t1": round(float(ctx.times[last]), 2),
            "msg": f"REPOSITION: {label}",
            "dur": round(float(ctx.times[last] - ctx.times[first]), 1),
            "avgSpd": round(float(np.mean(ctx.speeds[first:stop]))),
        })

    # ── explain: why tick i is (not) part of a rotation ──────────────────────

    def explain(self, ctx: PlayerRoundContext, i: int) -> dict | None:
        from src.data.nav_manager import NavManager

        base = ctx.before.get(self.NAME)
        if base is None or ctx.n == 0:
            return None
        t = float(ctx.times[i])
        if base[i] != "NONE" or not ctx.alive[i]:
            return debug.build(self.NAME, False, "Not evaluated: tick is not an unclaimed, alive tick", [
                debug.section(f"Gate at {t:.1f}s (tick = met)",
                              debug.check("State before Rotating", str(base[i]), "==", "NONE", ok=base[i] == "NONE"),
                              debug.yes_no("Alive", bool(ctx.alive[i])))])

        start = i
        while start > 0 and base[start - 1] == "NONE" and ctx.alive[start - 1]:
            start -= 1
        end = self._run_end(ctx, base, i)
        a = self._analyze(ctx, start, end)
        run_txt = f"{float(ctx.times[start]):.1f}s to {float(ctx.times[end - 1]):.1f}s"

        if a["dur"] < 1.0:
            return debug.build(self.NAME, False, "Idle run shorter than 1s (counted as WAITING)", [debug.section(
                f"Unclaimed run {run_txt}",
                debug.check("Run length", a["dur"], ">=", 1.0, unit="s"))])

        sections = [debug.section(f"Unclaimed run {run_txt}", debug.fact("Path", " → ".join(a["path_regions"]) or "unknown"),
                                  compact=True)]
        sections += [debug.section(r["title"], *r["rows"]) for r in (a["rot_a"], a["rot_b"]) if r]
        if ctx.map_name and _pd.A_SITE_POS and _pd.B_SITE_POS:
            p = (float(ctx.xs[i]), float(ctx.ys[i]), float(ctx.zs[i]))
            sections.append(debug.section(
                f"Now at {t:.1f}s",
                debug.fact("Nav distance to site A", NavManager.get_nav_distance(ctx.map_name, p, _pd.A_SITE_POS), unit="u"),
                debug.fact("Nav distance to site B", NavManager.get_nav_distance(ctx.map_name, p, _pd.B_SITE_POS), unit="u")))

        inside = bool(a["direction"]) and a["rot_start"] <= i <= a["rot_end"]
        if a["direction"] and not inside:
            verdict = f"Reposition {'before' if i < a['rot_start'] else 'after'} the rotation to {a['direction']}"
        else:
            verdict = self._verdict(ctx, a)
        return debug.build(self.NAME, inside, verdict, sections)
