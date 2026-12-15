from __future__ import annotations
import math

from src import config
from src.layer1_states import debug
from src.layer1_states.base import MacroState, PlayerRoundContext
from src.layer1_states.prepared_data import build_lurk_snapshot

_OVERRIDDEN = ("RUSHING", "REPOSITION", "ROTATING")   # states whose logs LURKING replaces
_SKIP_STATES = ("NONE", "INITIAL_SETUP")               # ticks LURKING never claims


class Lurking(MacroState):
    """Isolated player positioned away from the objective, judged once per second.

    Rules by (side, phase): T pre-plant = lone T near one site; T post-plant = farthest T from
    the planted bomb; CT post-plant = isolated CT standing in a T-affined region.
    Overwrites any state except NONE / INITIAL_SETUP, and drops the overlapped RUSHING /
    REPOSITION / ROTATING logs; priority 5 so it runs after those states exist.
    Team geometry comes from prepared_data.build_lurk_snapshot (slider-independent, cached).
    """
    NAME = "LURKING"
    PRIORITY = 5

    def process(self, ctx: PlayerRoundContext) -> None:
        if ctx.side not in ("T", "CT") or not ctx.map_name or ctx.lurk_context is None:
            return
        info_at = self._info_resolver(ctx)
        i = 0
        while i < ctx.n:
            if ctx.states[i] in _SKIP_STATES:
                i += 1
                continue
            start = i
            while i < ctx.n and ctx.states[i] not in _SKIP_STATES:
                i += 1
            self._scan_run(ctx, info_at, start, i)

    # ── segmentation ─────────────────────────────────────────────────────────

    def _scan_run(self, ctx: PlayerRoundContext, info_at, start: int, end: int) -> None:
        """Split a contiguous claimable run into passing (LURKING) and failing segments.

        A segment also ends when the bomb is planted: the rules differ before and after, so one log
        (and its Debug card) must describe one rule set.
        """
        def verdict(k: int) -> tuple[bool, bool]:
            info = info_at(k)
            return bool(info and info["is_lurker"]), bool(info and info["pre_plant"])

        k = start
        while k < end:
            seg_start, key = k, verdict(k)
            while k < end and verdict(k) == key:
                k += 1
            info = info_at(seg_start)
            if not info:
                continue
            if key[0]:
                ctx.states[seg_start:k] = self.NAME
                self._log(ctx, info_at, info, seg_start, k - 1, failed=False)
                self._drop_overridden_logs(ctx, float(ctx.times[seg_start]), float(ctx.times[k - 1]))
            elif not (ctx.side == "CT" and info["pre_plant"]):   # CT pre-plant is never a lurk attempt
                self._log(ctx, info_at, info, seg_start, k - 1, failed=True)

    # ── per-second evaluation ────────────────────────────────────────────────

    def _info_resolver(self, ctx: PlayerRoundContext):
        """Return info_at(k): this player's verdict at tick k, sampled at 1 Hz."""
        memo: dict[float, dict | None] = {}

        def info_at(k: int) -> dict | None:
            t = float(ctx.times[k])
            sec = float(math.floor(t))
            if sec not in memo:
                memo[sec] = self._evaluate(ctx, self._snapshot(ctx, t))
            return memo[sec]

        return info_at

    @staticmethod
    def _snapshot(ctx: PlayerRoundContext, t: float) -> dict | None:
        """Team geometry at time t (cached across recomputes in ctx.lurk_cache)."""
        cache = ctx.lurk_cache.setdefault(ctx.side, {}) if ctx.lurk_cache is not None else {}
        if t not in cache:
            cache[t] = build_lurk_snapshot(ctx.lurk_context, ctx.side, t, ctx.map_name, ctx.sr_map, ctx.c4_round)
        return cache[t]

    def _evaluate(self, ctx: PlayerRoundContext, snap: dict | None) -> dict | None:
        me = snap["players"].get(ctx.slot) if snap else None
        if me is None:
            return None
        pre, planted = snap["pre"], snap["planted_site"]
        close_count, far_count, max_d = self._postplant_stats(snap)
        stats = {"close_count": close_count, "far_count": far_count, "max_d": max_d}

        if ctx.side == "CT":
            rule = self._rule_ct(me, snap)
        elif pre:
            rule = self._rule_t_pre(me, snap)
        elif planted is not None:
            rule = self._rule_t_post(me, snap, stats)
        else:
            return None

        return {
            "side": ctx.side, "pre_plant": pre, "planted_site": planted, "bomb": snap["bomb"],
            "region": me["region"], "affinity": me["affinity"],
            "dist_to_a": round(float(me["d_a"]), 1), "dist_to_b": round(float(me["d_b"]), 1),
            "dist_to_closest": round(float(me["closest_teammate"]), 1),
            **rule,
            "is_lurker": all(r["ok"] for r in rule["rows"]),
        }

    @staticmethod
    def _postplant_stats(snap: dict) -> tuple[int, int, float]:
        """(# players within close_k of the planted bomb, # beyond it, max distance)."""
        if snap["pre"] or snap["planted_site"] is None:
            return 0, 0, 0.0
        dists = [v["d_bomb"] for v in snap["players"].values()]
        close_k = config.LURKING_T_POSTPLANT_CLOSE_K
        return sum(d <= close_k for d in dists), sum(d > close_k for d in dists), max(dists)

    # ── rules: each returns the message fields plus the check rows that decide the verdict ──

    @staticmethod
    def _rule_t_pre(me: dict, snap: dict) -> dict:
        """Lone T closest to one site while the other site still has a T."""
        site = me["min_site"]
        mine, other = (snap["count_a"], snap["count_b"]) if site == "A" else (snap["count_b"], snap["count_a"])
        d_off, d_main = (me["d_a"], me["d_b"]) if site == "A" else (me["d_b"], me["d_a"])
        return {
            "off_site": site, "threshold": round(float(config.LURKING_T_PREPLANT_THRESHOLD), 1),
            "rows": [
                debug.check(f"Ts closest to site {site}", mine, "==", 1),
                debug.check("Ts closest to the other site", other, ">=", 1),
                debug.check(f"Distance to site {site}", d_off, "<=", config.LURKING_MAX_OFF_SITE_NAV_DIST,
                            unit="u", param="LURKING_MAX_OFF_SITE_NAV_DIST"),
                debug.check("Distance to the other site", d_main, ">=", config.LURKING_MIN_MAIN_SITE_NAV_DIST,
                            unit="u", param="LURKING_MIN_MAIN_SITE_NAV_DIST"),
                debug.check("Closest teammate", me["closest_teammate"], ">=",
                            config.LURKING_T_PREPLANT_THRESHOLD, unit="u", param="LURKING_T_PREPLANT_THRESHOLD"),
            ],
        }

    @staticmethod
    def _rule_t_post(me: dict, snap: dict, stats: dict) -> dict:
        """Farthest T from the planted bomb, with a T close and no more far Ts than CTs alive."""
        site = snap["planted_site"]
        d_planted = me["d_bomb"]
        close_k = f"{config.LURKING_T_POSTPLANT_CLOSE_K:g}"
        return {
            "off_site": site, "threshold": round(float(config.LURKING_T_POSTPLANT_MIN_DIST), 1),
            "rows": [
                debug.check(f"Ts within {close_k} u of the bomb", stats["close_count"], ">=", 1,
                            via=("LURKING_T_POSTPLANT_CLOSE_K",)),
                debug.check(f"Ts beyond {close_k} u of the bomb (vs CTs alive)", stats["far_count"], "<=",
                            snap["ct_alive"], via=("LURKING_T_POSTPLANT_CLOSE_K",)),
                debug.check("Farthest T from the bomb (distance vs team max)", d_planted, "==", stats["max_d"],
                            unit="u"),
                debug.check("Distance to the bomb", d_planted, ">=", config.LURKING_T_POSTPLANT_MIN_DIST, unit="u",
                            param="LURKING_T_POSTPLANT_MIN_DIST"),
            ],
        }

    @staticmethod
    def _rule_ct(me: dict, snap: dict) -> dict:
        """Isolated CT standing in a T-affined region, near enough to the planted bomb."""
        site = snap["planted_site"]
        d_planted = me["d_bomb"]
        threshold = config.LURKING_CT_THRESHOLD
        return {
            "off_site": me["region"], "threshold": round(float(threshold), 1),
            "dist_to_planted": round(float(d_planted), 1),
            "max_planted_dist": round(float(config.LURKING_CT_MAX_PLANTED_DIST), 1),
            "rows": [
                debug.yes_no("Bomb planted", (not snap["pre"]) and site is not None),
                debug.check("Closest teammate", me["closest_teammate"], ">=", threshold, unit="u",
                            param="LURKING_CT_THRESHOLD"),
                debug.check("Region affinity", me["affinity"], "==", "t", ok=me["affinity"].lower() == "t"),
                debug.check("Distance to the bomb", d_planted, "<=", config.LURKING_CT_MAX_PLANTED_DIST,
                            unit="u", param="LURKING_CT_MAX_PLANTED_DIST"),
            ],
        }

    # ── logging ──────────────────────────────────────────────────────────────

    def _log(self, ctx: PlayerRoundContext, info_at, info: dict, a: int, b: int, failed: bool) -> None:
        t0, t1 = float(ctx.times[a]), float(ctx.times[b])
        context = self._context_section(ctx, info)
        ctx.logs.append({
            "round": ctx.rnd, "slot": ctx.slot, "t": t0, "t0": t0, "t1": t1,
            "msg": self._message(info, failed),
            "debug": debug.build(self.NAME, not failed, "Not a lurker" if failed else "Lurker",
                                 [context], self._live(ctx, info_at, a, b)),
        })

    @staticmethod
    def _context_section(ctx: PlayerRoundContext, info: dict) -> dict:
        return debug.section(
            "Context", debug.fact("Side", ctx.side),
            debug.fact("Phase", "Pre-plant" if info["pre_plant"] else "Post-plant"),
            debug.fact("Planted site", info["planted_site"] or "none"),
            debug.fact("Bomb position (game units)", "none" if not info["bomb"] else f"{info['bomb'][0]:.0f}, {info['bomb'][1]:.0f}"),
            debug.fact("Region", f"{info['region']} ({info['affinity']})"), compact=True)

    def explain(self, ctx: PlayerRoundContext, i: int) -> dict | None:
        """Why tick `i` is (or is not) a lurk, using the same 1 Hz sampling process() uses."""
        base = ctx.before.get(self.NAME)
        if base is None or ctx.n == 0:
            return None
        if ctx.side not in ("T", "CT") or not ctx.map_name or ctx.lurk_context is None:
            return debug.build(self.NAME, False, "Not evaluated: no map or round context")
        t = float(ctx.times[i])
        if base[i] in _SKIP_STATES:
            return debug.build(self.NAME, False, f"Not evaluated: tick is {base[i]} at this stage", [debug.section(
                f"Gate at {t:.1f}s",
                debug.check("State before Lurking", str(base[i]), "not in", "NONE, INITIAL_SETUP", ok=False))])

        # process() judges a whole second from its first claimable tick; do the same here.
        sec = math.floor(t)
        k0 = next(k for k in range(ctx.n) if math.floor(float(ctx.times[k])) == sec and base[k] not in _SKIP_STATES)
        t0 = float(ctx.times[k0])
        info = self._evaluate(ctx, self._snapshot(ctx, t0))
        if info is None:
            return debug.build(self.NAME, False,
                               "Not evaluated: too few teammates alive or no site positions",
                               [debug.section(f"Snapshot at {t0:.1f}s", debug.fact("Team snapshot", "unavailable"))])
        ok = info["is_lurker"]
        return debug.build(
            self.NAME, ok, "Lurker" if ok else "Not a lurker",
            [self._context_section(ctx, info),
             debug.section(f"Rules at {t:.1f}s (judged once per second, sampled at {t0:.1f}s)", *info["rows"])])

    @staticmethod
    def _message(info: dict, failed: bool) -> str:
        team = f"teamDist={info['dist_to_closest']}u"
        if info["side"] == "CT":
            dist = f"distPlanted={info['dist_to_planted']}u <= {info['max_planted_dist']}u"
            if failed:
                return (f"LURKING-FAIL (failed): not CT lurker in {info['region']} "
                        f"(aff={info['affinity']}, {team}, {dist})")
            return (f"LURKING: CT in T-affined region ({info['region']}) "
                    f"({team}, threshold={info['threshold']}u, bomb={info['planted_site']}, {dist})")
        dists = f"distA={info['dist_to_a']}u, distB={info['dist_to_b']}u, {team}, threshold={info['threshold']}u"
        if failed:
            return f"LURKING-FAIL (failed): not lone off-site ({info['off_site']}) ({dists})"
        return f"LURKING: lone T closer to {info['off_site']} ({dists})"

    @staticmethod
    def _live(ctx: PlayerRoundContext, info_at, a: int, b: int) -> list[dict]:
        """One row set per whole second inside ticks [a, b]."""
        out: list[dict] = []
        last_sec: float | None = None
        for idx in range(a, b + 1):
            t = float(ctx.times[idx])
            sec = math.floor(t)
            if sec == last_sec:
                continue
            last_sec = sec
            info = info_at(idx)
            if info:
                out.append(debug.live(t, *info["rows"]))
        return out

    @staticmethod
    def _drop_overridden_logs(ctx: PlayerRoundContext, t0: float, t1: float) -> None:
        """Remove this player's overlapping RUSHING/REPOSITION/ROTATING logs (LURKING replaces them)."""
        ctx.logs[:] = [
            lg for lg in ctx.logs
            if not (str(lg.get("slot")) == str(ctx.slot) and lg.get("round") == ctx.rnd
                    and isinstance(lg.get("msg"), str) and lg["msg"].startswith(_OVERRIDDEN)
                    and lg.get("t0", 0.0) < t1 and lg.get("t1", 0.0) > t0)
        ]
