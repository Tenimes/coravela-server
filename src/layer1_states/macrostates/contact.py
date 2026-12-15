from __future__ import annotations
import numpy as np

from src import config
from src.layer1_states import debug
from src.layer1_states.base import MacroState, PlayerRoundContext


class Contact(MacroState):
    """Active engagement. Three kinds of evidence, in two passes.

    Starters (each opens a window of CONTACT_WINDOW_BEFORE/AFTER_SECS): damage taken, a kill, a death,
    being seen by a living enemy (spotted), seeing a living enemy (spotting).
    Sustainers: weapon fire only EXTENDS contact, i.e. a shot counts when its window touches contact
    that starters already opened; shots never start it.
    Support (round pass, process_round): a player within CONTACT_SUPPORT_RADIUS (same floor) of an alive
    teammate who is in DIRECT contact is in contact too. No chaining: only direct contact propagates.
    Overwrites everything; priority 6 so it runs last.
    """
    NAME = "CONTACT"
    PRIORITY = 6

    # ── pass 1: direct contact of one player ─────────────────────────────────

    def process(self, ctx: PlayerRoundContext) -> None:
        if not ctx.alive.any() or ctx.states is None or ctx.n == 0:
            return
        plan = self._plan(ctx)
        for s, e in self._runs(plan["cover"]):
            valid = np.nonzero(plan["mask"][s:e + 1])[0] + s
            if len(valid) == 0:
                continue
            ctx.states[valid] = self.NAME
            ctx.logs.append(self._direct_log(ctx, plan, s, e, int(valid[0]), int(valid[-1])))

    @staticmethod
    def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
        """Inclusive (start, end) tick ranges of contiguous True values."""
        idx = np.nonzero(mask)[0]
        if len(idx) == 0:
            return []
        cuts = np.nonzero(np.diff(idx) > 1)[0]
        starts = np.r_[idx[0], idx[cuts + 1]]
        ends = np.r_[idx[cuts], idx[-1]]
        return list(zip(starts.tolist(), ends.tolist()))

    @staticmethod
    def _interval(ctx: PlayerRoundContext, idx: int) -> tuple[int, int]:
        """Tick range [start, end] opened by evidence at tick `idx` (window before .. after)."""
        t = float(ctx.times[idx])
        t_start = max(float(ctx.times[0]), t - config.CONTACT_WINDOW_BEFORE_SECS)
        t_end = min(float(ctx.times[-1]), t + config.CONTACT_WINDOW_AFTER_SECS)
        s_idx = int(np.searchsorted(ctx.times, t_start))
        e_idx = min(int(np.searchsorted(ctx.times, t_end)), ctx.n - 1)
        return s_idx, e_idx

    @staticmethod
    def _spotted_flags(ctx: PlayerRoundContext):
        """"A living enemy sees me"; falls back to the plain flag if the bundle has no spotted-by data."""
        return ctx.spotted_alive if ctx.spotted_alive is not None else ctx.spotted

    @staticmethod
    def _near(ctx: PlayerRoundContext, event_times, tol: float) -> np.ndarray:
        """Ticks within `tol` seconds of any event time (exact |t - event| <= tol, found by bisection)."""
        near = np.zeros(ctx.n, dtype=bool)
        for et in event_times:
            lo = int(np.searchsorted(ctx.times, et - tol - 1e-9, side="left"))
            hi = int(np.searchsorted(ctx.times, et + tol + 1e-9, side="right"))
            near[lo:hi] |= np.abs(ctx.times[lo:hi] - et) <= tol
        return near

    @staticmethod
    def _event_ticks(ctx: PlayerRoundContext, events: list[tuple[float, int]]) -> np.ndarray:
        """Ticks of enemy hits (health + armor damage) of at least CONTACT_MIN_HP_DROP (first sample at/after the hit)."""
        hit = np.zeros(ctx.n, dtype=bool)
        for t, dmg in events:
            if dmg >= config.CONTACT_MIN_HP_DROP:
                hit[min(int(np.searchsorted(ctx.times, t, side="left")), ctx.n - 1)] = True
        return hit

    @classmethod
    def _damage_kinds(cls, ctx: PlayerRoundContext, prev_alive: np.ndarray, hp_drop: np.ndarray) -> list:
        """Damage starters from the demo's damage events (enemy damage only: no fall, self or friendly).

        Bundles without damage events fall back to HP drops between samples, which cannot tell who hurt whom.
        """
        if "hurt_taken" not in ctx.events:
            return [("took damage", prev_alive & (hp_drop >= config.CONTACT_MIN_HP_DROP))]
        return [("took damage", cls._event_ticks(ctx, ctx.events["hurt_taken"])),
                ("dealt damage", cls._event_ticks(ctx, ctx.events["hurt_dealt"]))]

    @classmethod
    def _signals(cls, ctx: PlayerRoundContext) -> tuple[list[tuple[int, str]], list[int]]:
        """(starters as (tick, kind), raw shot ticks). Pure detection, no policy."""
        tol = 1.0 / config.SAMPLE_HZ / 2.0 + 1e-4
        alive = ctx.alive
        prev_alive = np.r_[False, alive[:-1]]
        hp_drop = np.r_[0.0, ctx.hp[:-1] - ctx.hp[1:]]
        kinds = cls._damage_kinds(ctx, prev_alive, hp_drop) + [
            ("got a kill", cls._near(ctx, sorted(ctx.kill_times or ()), tol)),
            ("died", prev_alive & ~alive),
        ]
        if config.CONTACT_INCLUDE_SPOTTED and (spotted := cls._spotted_flags(ctx)) is not None:
            kinds.append(("spotted", alive & np.asarray(spotted, dtype=bool)))
        if config.CONTACT_INCLUDE_SPOTTING and ctx.sees_enemy is not None:
            kinds.append(("sees enemy", alive & np.asarray(ctx.sees_enemy, dtype=bool)))
        # tick order, then the kind order above (the order the old per-tick loop produced)
        order = {kind: n for n, (kind, _) in enumerate(kinds)}
        starters = sorted(((int(i), kind) for kind, m in kinds for i in np.nonzero(m)[0]),
                          key=lambda x: (x[0], order[x[1]]))
        shots = np.nonzero(alive & cls._near(ctx, sorted(ctx.shot_times or ()), tol))[0].tolist()
        return starters, shots

    def _plan(self, ctx: PlayerRoundContext) -> dict:
        """Direct contact of one player: starters open windows, shots join only when they touch contact."""
        plan = ctx.scratch.get("contact_plan")
        if plan is not None:
            return plan
        starters, shots = self._signals(ctx)
        cover = np.zeros(ctx.n, dtype=bool)
        for idx, _ in starters:
            s, e = self._interval(ctx, idx)
            cover[s:e + 1] = True
        kept: list[int] = []
        if config.CONTACT_INCLUDE_SHOTS:
            pending = [(i, *self._interval(ctx, i)) for i in shots]
            changed = True
            while changed:                      # a shot may touch contact that another shot just extended
                changed, rest = False, []
                for i, s, e in pending:
                    if cover[max(s - 1, 0):min(e + 2, ctx.n)].any():
                        cover[s:e + 1] = True
                        kept.append(i)
                        changed = True
                    else:
                        rest.append((i, s, e))
                pending = rest
        mask = cover & (ctx.alive | np.r_[False, ctx.alive[:-1]])
        plan = {"starters": starters, "shots": shots, "kept": sorted(kept), "cover": cover, "mask": mask}
        ctx.scratch["contact_plan"] = plan
        return plan

    # ── pass 2: support from teammates in direct contact ─────────────────────

    @staticmethod
    def _aligned(ctx: PlayerRoundContext, o: PlayerRoundContext) -> tuple[np.ndarray, np.ndarray]:
        """For each tick of ctx, the matching tick index in o and whether the times really match."""
        if o.n == ctx.n and np.array_equal(o.times, ctx.times):
            return np.arange(ctx.n), np.ones(ctx.n, dtype=bool)
        idx = np.clip(np.searchsorted(o.times, ctx.times), 0, o.n - 1)
        return idx, np.abs(o.times[idx] - ctx.times) < 1e-6

    def _support(self, ctx: PlayerRoundContext) -> tuple[np.ndarray, list]:
        """Ticks where an alive teammate in direct contact is near; per tick (slot, dist, dz) of the nearest."""
        mask = np.zeros(ctx.n, dtype=bool)
        best: list = [None] * ctx.n
        best_d = np.full(ctx.n, np.inf)
        for o in ctx.round_ctxs:
            if o is ctx or o.side != ctx.side or o.n == 0:
                continue
            idx, valid = self._aligned(ctx, o)
            d = np.hypot(ctx.xs - o.xs[idx], ctx.ys - o.ys[idx])
            dz = np.abs(ctx.zs - o.zs[idx])
            ok = (valid & self._plan(o)["mask"][idx] & o.alive[idx] & ctx.alive
                  & (d <= config.CONTACT_SUPPORT_RADIUS) & (dz < config.CONTACT_SUPPORT_MAX_DZ))
            for k in np.nonzero(ok & (d < best_d))[0]:
                best_d[k], best[k] = d[k], (o.slot, float(d[k]), float(dz[k]))
            mask |= ok
        return mask, best

    def process_round(self, ctxs: list[PlayerRoundContext]) -> None:
        if not config.CONTACT_INCLUDE_SUPPORT:
            return
        for ctx in ctxs:
            if ctx.states is None or ctx.n == 0:
                continue
            support, who = self._support(ctx)
            for s, e in self._runs(support & ~self._plan(ctx)["mask"]):
                ctx.states[s:e + 1] = self.NAME
                ctx.logs.append(self._support_log(ctx, who, s, e))

    # ── logs ─────────────────────────────────────────────────────────────────

    def _direct_log(self, ctx: PlayerRoundContext, plan: dict, s: int, e: int, first: int, last: int) -> dict:
        t0, t1 = round(float(ctx.times[first]), 2), round(float(ctx.times[last]), 2)
        dur = max(0.1, t1 - t0)
        avg_spd = float(np.mean(ctx.speeds[first:last + 1]))
        inside = [(i, k) for i, k in plan["starters"] if s <= i <= e] \
            + [(i, "fired weapon") for i in plan["kept"] if s <= i <= e]
        kinds = {k for _, k in inside}
        taken, dealt = self._damage_totals(ctx, t0, t1, first, last)
        n_kills = sum(1 for kt in ctx.kill_times if t0 - 0.1 <= kt <= t1 + 0.1)
        n_shots = sum(1 for st in ctx.shot_times if t0 - 0.1 <= st <= t1 + 0.1)
        parts = []
        if n_shots:
            parts.append(f"{n_shots} shot{'s' if n_shots > 1 else ''}")
        if n_kills:
            parts.append(f"{n_kills} kill{'s' if n_kills > 1 else ''}")
        if taken:
            parts.append(f"took {taken} dmg")
        if dealt:
            parts.append(f"dealt {dealt} dmg")
        if "spotted" in kinds:
            parts.append("spotted")
        if "sees enemy" in kinds:
            parts.append("saw enemy")
        if not ctx.alive[last] and (last == 0 or ctx.alive[last - 1]):
            parts.append("died")
        stats = f", {', '.join(parts)}" if parts else ""
        return {
            "round": ctx.rnd, "t": t0, "slot": ctx.slot, "t0": t0, "t1": t1,
            "msg": f"CONTACT: [Duration: {dur:.1f}s, Avg Spd: {avg_spd:.0f}{stats}]",
            "dur": round(dur, 1), "avgSpd": round(avg_spd),
            "debug": debug.build(self.NAME, True, f"Engaged {t1 - t0:.1f}s", [
                debug.section("Evidence in this window (tick = occurred)", *self._count_rows(inside)),
                debug.section("Visibility in this window", *self._who_facts(ctx, t0, t1), compact=True),
                self._window_section()]),
        }

    @staticmethod
    def _damage_totals(ctx: PlayerRoundContext, t0: float, t1: float, first: int, last: int) -> tuple[int, int]:
        """(damage taken, damage dealt) inside [t0, t1]; one hit counts at most 100."""
        if "hurt_taken" not in ctx.events:
            lost = sum(int(ctx.hp[k - 1] - ctx.hp[k]) for k in range(first + 1, last + 1)
                       if ctx.alive[k - 1] and ctx.hp[k - 1] - ctx.hp[k] > 0)
            return lost, 0

        def total(events):
            return sum(min(d, 100) for t, d in events if t0 - 0.1 <= t <= t1 + 0.1)
        return total(ctx.events["hurt_taken"]), total(ctx.events["hurt_dealt"])

    def _support_log(self, ctx: PlayerRoundContext, who: list, s: int, e: int) -> dict:
        t0, t1 = round(float(ctx.times[s]), 2), round(float(ctx.times[e]), 2)
        names = sorted({w[0] for w in who[s:e + 1] if w})
        slot, d, dz = who[s]
        avg_spd = float(np.mean(ctx.speeds[s:e + 1]))
        return {
            "round": ctx.rnd, "t": t0, "slot": ctx.slot, "t0": t0, "t1": t1,
            "msg": f"CONTACT (support): near {', '.join(names)} in contact [Duration: {t1 - t0:.1f}s, Avg Spd: {avg_spd:.0f}]",
            "dur": round(max(0.1, t1 - t0), 1), "avgSpd": round(avg_spd),
            "debug": debug.build(self.NAME, True, f"Supporting {', '.join(names)}", [
                debug.section(f"Nearest teammate in contact at {t0:.1f}s (tick = met)", *self._support_rows(slot, d, dz)),
                debug.section("Support rule", debug.fact("Radius", config.CONTACT_SUPPORT_RADIUS, unit="u"),
                              debug.fact("Max height difference", config.CONTACT_SUPPORT_MAX_DZ, unit="u"), compact=True)]),
        }

    # ── debug rows ───────────────────────────────────────────────────────────

    @staticmethod
    def _window_section() -> dict:
        return debug.section("Window", debug.fact("Before evidence", config.CONTACT_WINDOW_BEFORE_SECS, unit="s"),
                             debug.fact("After evidence", config.CONTACT_WINDOW_AFTER_SECS, unit="s"), compact=True)

    @staticmethod
    def _kind_rows() -> list[tuple[str, str, bool, tuple[str, ...]]]:
        """(kind, label, enabled, config constants the row depends on) for every kind of evidence, starters first."""
        hit = ("CONTACT_MIN_HP_DROP", "CONTACT_WINDOW_BEFORE_SECS", "CONTACT_WINDOW_AFTER_SECS")
        window = hit[1:]
        return [
            ("took damage", f"Took enemy damage (health + armor) of at least {config.CONTACT_MIN_HP_DROP}", True, hit),
            ("dealt damage", f"Dealt damage (health + armor) of at least {config.CONTACT_MIN_HP_DROP}", True, hit),
            ("got a kill", "Kill scored", True, window),
            ("died", "Player died", True, window),
            ("spotted", "Seen by a living enemy", config.CONTACT_INCLUDE_SPOTTED,
             ("CONTACT_INCLUDE_SPOTTED",) + window),
            ("sees enemy", "Sees a living enemy", config.CONTACT_INCLUDE_SPOTTING,
             ("CONTACT_INCLUDE_SPOTTING",) + window),
            ("fired weapon", "Weapon fired (only sustains)", config.CONTACT_INCLUDE_SHOTS,
             ("CONTACT_INCLUDE_SHOTS",) + window),
        ]

    def _count_rows(self, inside: list[tuple[int, str]]) -> list[dict]:
        counts: dict[str, int] = {}
        for _, k in inside:
            counts[k] = counts.get(k, 0) + 1
        return [debug.check(label, counts.get(kind, 0), ">=", 1, unit="events", via=via) if enabled
                else debug.fact(label, "disabled") for kind, label, enabled, via in self._kind_rows()]

    @staticmethod
    def _support_rows(slot: str, d: float, dz: float) -> list[dict]:
        return [debug.yes_no(f"{slot} in direct contact and alive", True),
                debug.check(f"Distance to {slot}", d, "<=", config.CONTACT_SUPPORT_RADIUS, unit="u",
                            param="CONTACT_SUPPORT_RADIUS"),
                debug.check(f"Height difference to {slot}", dz, "<", config.CONTACT_SUPPORT_MAX_DZ, unit="u",
                            param="CONTACT_SUPPORT_MAX_DZ")]

    @staticmethod
    def _who(ctx: PlayerRoundContext, t0: float, t1: float) -> dict[str, list[str]]:
        """Who sees this player / whom this player sees during [t0, t1], from the spotted-by data."""
        def overlap(iv):
            return iv["t0"] <= t1 + 0.0006 and iv["t1"] >= t0 - 0.0006
        seen_alive: list[str] = []
        seen_stale: list[str] = []
        for iv in ctx.events.get("seen_by", []):
            if overlap(iv):
                seen_alive += [s for s in iv["alive"] if s not in seen_alive]
                seen_stale += [s for s in iv["spotters"] if s not in iv["alive"] and s not in seen_stale]
        sees = sorted({iv["slot"] for iv in ctx.events.get("spotting", []) if overlap(iv)})
        return {"seen_by": sorted(seen_alive), "stale": sorted(seen_stale), "sees": sees}

    def _who_facts(self, ctx: PlayerRoundContext, t0: float, t1: float) -> list[dict]:
        w = self._who(ctx, t0, t1)
        return [debug.fact("Seen by (alive)", ", ".join(w["seen_by"]) or "nobody"),
                debug.fact("Sees", ", ".join(w["sees"]) or "nobody"),
                debug.fact("Listed but dead", ", ".join(w["stale"]) or "none")]

    # ── explain: why tick i is (not) contact ─────────────────────────────────

    def explain(self, ctx: PlayerRoundContext, i: int) -> dict | None:
        if ctx.n == 0:
            return None
        plan = self._plan(ctx)
        t = float(ctx.times[i])
        window = f"-{config.CONTACT_WINDOW_AFTER_SECS:g}s .. +{config.CONTACT_WINDOW_BEFORE_SECS:g}s"

        by_kind: dict[str, list[int]] = {}
        for idx, kind in plan["starters"]:
            by_kind.setdefault(kind, []).append(idx)
        by_kind["fired weapon"] = plan["kept"]
        rows: list[dict] = []
        covering: list[str] = []
        for kind, label, enabled, via in self._kind_rows():
            if not enabled:
                rows.append(debug.fact(label, "disabled"))
                continue
            idxs = by_kind.get(kind, [])
            if not idxs:
                rows.append(debug.check(f"{label}: nearest", "none this round", "within", window, ok=False, via=via))
                continue
            hits = [x for x in idxs if (iv := self._interval(ctx, x))[0] <= i <= iv[1]]
            nearest = min(hits or idxs, key=lambda x: abs(float(ctx.times[x]) - t))
            rows.append(debug.check(f"{label}: nearest", f"{float(ctx.times[nearest]) - t:+.1f}s", "within", window,
                                    ok=bool(hits), via=via))
            if hits and kind != "fired weapon":
                covering.append(label.lower())
        if config.CONTACT_INCLUDE_SHOTS and plan["shots"]:
            rows.append(debug.fact("Shots not touching any contact",
                                   f"{len(plan['shots']) - len(plan['kept'])} of {len(plan['shots'])}"))

        direct = bool(plan["mask"][i])
        sections = [debug.section(f"Evidence vs window at {t:.1f}s (offset = evidence time minus now)", *rows)]
        supporters: list[str] = []
        if config.CONTACT_INCLUDE_SUPPORT:
            support_mask, who = self._support(ctx)
            if support_mask[i] and who[i]:
                supporters = [who[i][0]]
            sections.append(self._support_section(ctx, i, t))
        claimed = direct or bool(supporters)
        if direct:
            verdict = f"In contact ({', '.join(covering) or 'sustained by weapon fire'})"
        elif claimed:
            verdict = f"In contact (supporting {', '.join(supporters)})"
        else:
            verdict = "Not in contact"
        sections += [debug.section("Visibility now", *self._who_facts(ctx, t, t), compact=True), self._window_section()]
        return debug.build(self.NAME, claimed, verdict, sections)

    def _support_section(self, ctx: PlayerRoundContext, i: int, t: float) -> dict:
        """One block per teammate: only those in direct contact get distance rows."""
        rows: list[dict] = []
        for o in ctx.round_ctxs:
            if o is ctx or o.side != ctx.side or o.n == 0:
                continue
            idx, valid = self._aligned(ctx, o)
            j = int(idx[i])
            if not valid[i] or not (self._plan(o)["mask"][j] and o.alive[j]):
                rows.append(debug.fact(o.slot, "dead" if not o.alive[j] else "not in direct contact"))
                continue
            d = float(np.hypot(ctx.xs[i] - o.xs[j], ctx.ys[i] - o.ys[j]))
            dz = float(abs(ctx.zs[i] - o.zs[j]))
            rows += self._support_rows(o.slot, d, dz)
        return debug.section(f"Teammates at {t:.1f}s (support needs all three)", *rows)
