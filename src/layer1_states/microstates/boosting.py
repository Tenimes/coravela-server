"""Boosting: one player stands on a teammate's head (BOOSTING = the upper, BOOSTING_TEAMMATE = the lower).

Both classes live in this file on purpose: they are the two ends of ONE physical relation evaluated by a single
read-only pair helper (`_stacks`). Splitting them would force a second copy of the rule or a cross-import between
algorithm files. The helper is cached once per round and per slider setting in the round's first context, so the two
classes (and `explain`) share one computation per recompute.

Rule per aligned sample: both alive, same side, horizontal gap < BOOST_MAX_XY, upper Z above the lower by
BOOST_MIN_DZ..BOOST_MAX_DZ, lower speed <= BOOST_MAX_BASE_SPEED, holding for at least BOOST_MIN_SECS.

Tie-break: a tick carries one micro label. A player who is upper in one pair and lower in another (middle of a
three-player stack) gets BOOSTING: standing on someone is the deliberate act, being stood on is passive.

Alignment: players of one round share the same `times` grid, which is checked by length and exact equality
(identity index). If the grids differ, samples are matched to the nearest time within half a sample step.
"""
from __future__ import annotations

import numpy as np

from src.layer1_states import debug
from src.layer1_states.base import MicroState, PlayerRoundContext

_CACHE = "boost_stacks"


def _aligned(a: PlayerRoundContext, b: PlayerRoundContext) -> tuple[np.ndarray, np.ndarray]:
    """For each sample of `a`, the index of the matching sample of `b` and whether it is really a match."""
    from src import config
    if a.n == b.n and np.array_equal(a.times, b.times):
        return np.arange(a.n), np.ones(a.n, dtype=bool)
    if a.n == 0 or b.n == 0:
        return np.zeros(a.n, dtype=int), np.zeros(a.n, dtype=bool)
    # Both neighbours clipped into range, so a one-sample track (late join, disconnect) compares against itself.
    hi = np.clip(np.searchsorted(b.times, a.times), 0, b.n - 1)
    lo = np.maximum(hi - 1, 0)
    idx = np.where(np.abs(b.times[hi] - a.times) <= np.abs(b.times[lo] - a.times), hi, lo)
    return idx, np.abs(b.times[idx] - a.times) <= 0.5 / config.SAMPLE_HZ


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Inclusive (start, end) index pairs of every run of True."""
    if not mask.any():
        return []
    edges = np.diff(np.concatenate(([0], mask.astype(np.int8), [0])))
    return list(zip(np.nonzero(edges == 1)[0], np.nonzero(edges == -1)[0] - 1))


def _pair(u: PlayerRoundContext, lo: PlayerRoundContext, config) -> dict:
    """Vectorised stack test for the ordered pair (u on top of lo), in u's time grid."""
    idx, valid = _aligned(u, lo)
    gap = np.hypot(u.xs - lo.xs[idx], u.ys - lo.ys[idx])
    dz = u.zs - lo.zs[idx]
    spd = lo.speeds[idx]
    both = valid & u.alive & lo.alive[idx]
    tick = (both & (gap < config.BOOST_MAX_XY) & (dz >= config.BOOST_MIN_DZ) & (dz <= config.BOOST_MAX_DZ)
            & (spd <= config.BOOST_MAX_BASE_SPEED))
    dur = np.zeros(u.n)
    for s, e in _runs(tick):
        dur[s:e + 1] = float(u.times[e] - u.times[s])
    lidx, lvalid = _aligned(lo, u)
    return {"upper": u, "lower": lo, "gap": gap, "dz": dz, "spd": spd, "both": both, "dur": dur,
            "qual": tick & (dur >= config.BOOST_MIN_SECS), "lidx": lidx, "lvalid": lvalid}


def _stacks(ctxs: list[PlayerRoundContext]) -> dict:
    """All same-side ordered pairs of the round, cached in the first context for the current slider values."""
    from src import config
    key = (config.BOOST_MAX_XY, config.BOOST_MIN_DZ, config.BOOST_MAX_DZ, config.BOOST_MIN_SECS,
           config.BOOST_MAX_BASE_SPEED, len(ctxs))
    home = ctxs[0].scratch
    cached = home.get(_CACHE)
    if cached is not None and cached["key"] == key:
        return cached
    pairs = [_pair(u, lo, config) for u in ctxs for lo in ctxs
             if u is not lo and u.side == lo.side and u.n and lo.n]
    out = {"key": key, "pairs": pairs, "roles": {}}
    for ctx in ctxs:
        out["roles"][ctx.slot] = _roles(ctx, pairs)
    home[_CACHE] = out
    return out


def _roles(ctx: PlayerRoundContext, pairs: list[dict]) -> dict:
    """Per sample of ctx: the nearest qualifying teammate below (`upper`) and above (`lower`), or None."""
    upper = np.full(ctx.n, None, dtype=object)
    lower = np.full(ctx.n, None, dtype=object)
    best_u, best_l = np.full(ctx.n, np.inf), np.full(ctx.n, np.inf)
    for p in pairs:
        if p["upper"] is ctx:
            m = p["qual"] & (p["gap"] < best_u)
            upper[m], best_u[m] = p["lower"].slot, p["gap"][m]
        elif p["lower"] is ctx:
            g = p["gap"][p["lidx"]]
            m = p["lvalid"] & p["qual"][p["lidx"]] & (g < best_l)
            lower[m], best_l[m] = p["upper"].slot, g[m]
    return {"upper": upper, "lower": lower}


def _rows(p: dict, i: int, aligned: bool, config) -> list[dict]:
    """ONE evaluation of the pair at sample i of the upper's grid: these rows ARE the decision (see _pair)."""
    who = p["lower"].slot
    return [debug.yes_no(f"Both alive and sampled together ({p['upper'].slot} over {who})", bool(p["both"][i]) and aligned),
            debug.check(f"Horizontal gap to {who}", float(p["gap"][i]), "<", config.BOOST_MAX_XY, unit="u",
                        param="BOOST_MAX_XY"),
            debug.check(f"Height above {who}", float(p["dz"][i]), ">=", config.BOOST_MIN_DZ, unit="u",
                        param="BOOST_MIN_DZ"),
            debug.check(f"Height above {who}", float(p["dz"][i]), "<=", config.BOOST_MAX_DZ, unit="u",
                        param="BOOST_MAX_DZ"),
            debug.check(f"Speed of {who} (lower player)", float(p["spd"][i]), "<=", config.BOOST_MAX_BASE_SPEED,
                        unit="u/s", param="BOOST_MAX_BASE_SPEED"),
            debug.check("Stack lasts", float(p["dur"][i]), ">=", config.BOOST_MIN_SECS, unit="s",
                        param="BOOST_MIN_SECS")]


class _Stacked(MicroState):
    """Shared machinery: per-player process() does nothing, the round pass claims the stacked ticks."""
    ROLE = "upper"      # which role of _roles this class labels
    PRIORITY = 6

    def process(self, ctx: PlayerRoundContext) -> None:
        """Nothing per player: the rule needs teammates, so everything happens in process_round."""

    def _mask(self, ctx: PlayerRoundContext, stacks: dict) -> tuple[np.ndarray, np.ndarray]:
        roles = stacks["roles"][ctx.slot]
        who = roles[self.ROLE]
        mask = who != None   # noqa: E711  (object array of slots / None)
        if self.ROLE == "lower":
            mask &= roles["upper"] == None   # noqa: E711  tie-break: BOOSTING wins (module docstring)
        return mask, who

    def process_round(self, ctxs: list[PlayerRoundContext]) -> None:
        from src import config
        stacks = _stacks(ctxs)
        for ctx in ctxs:
            if ctx.micro is None or ctx.n == 0:
                continue
            mask, who = self._mask(ctx, stacks)
            for s, e in _runs(mask):
                # Overrides earlier micro labels: a stack is physically unambiguous, the others are by-products.
                ctx.micro[s:e + 1] = self.NAME
                ctx.logs.append(self._log(ctx, stacks, who, s, e, config))

    def _candidate(self, ctx: PlayerRoundContext, stacks: dict, i: int, who) -> tuple[dict | None, int, bool]:
        """The pair explain() shows at sample i: the claimed one, else the nearest teammate (pair, index, aligned)."""
        mine = [p for p in stacks["pairs"] if p[self.ROLE] is ctx]
        if who is not None:
            mine = [p for p in mine if p["lower" if self.ROLE == "upper" else "upper"].slot == who]
        best, best_i, best_ok, best_g = None, i, False, np.inf
        for p in mine:
            j, ok = (i, True) if self.ROLE == "upper" else (int(p["lidx"][i]), bool(p["lvalid"][i]))
            g = float(p["gap"][j]) if ok else np.inf
            if best is None or g < best_g:
                best, best_i, best_ok, best_g = p, j, ok, g
        return best, best_i, best_ok

    def _log(self, ctx: PlayerRoundContext, stacks: dict, who: np.ndarray, s: int, e: int, config) -> dict:
        t0, t1 = float(ctx.times[s]), float(ctx.times[e])
        avg = float(np.mean(ctx.speeds[s:e + 1]))
        p, j, aligned = self._candidate(ctx, stacks, s, who[s])
        return {
            "round": ctx.rnd, "t": round(t0, 2), "slot": ctx.slot, "t0": round(t0, 2), "t1": round(t1, 2),
            "msg": f"{self.NAME}: [Duration: {t1 - t0:.1f}s, Avg Spd: {avg:.0f}] with {who[s]}",
            "dur": round(t1 - t0, 1), "avgSpd": round(avg),
            "debug": debug.build(self.NAME, True, self._verdict(who[s]),
                                 [debug.section("Criteria at entry", *self._rows(ctx, stacks, p, j, aligned, s, config))]),
        }

    def _verdict(self, who) -> str:
        return f"On {who}" if self.ROLE == "upper" else f"Under {who}"

    def _rows(self, ctx: PlayerRoundContext, stacks: dict, p: dict | None, j: int, aligned: bool, i: int,
              config) -> list[dict]:
        if p is None:
            return [debug.yes_no("A living teammate is close enough to stack", False)]
        rows = _rows(p, j, aligned, config)
        if self.ROLE == "lower":
            rows.append(debug.yes_no("Not standing on someone else (BOOSTING wins)",
                                     stacks["roles"][ctx.slot]["upper"][i] is None))
        return rows

    def explain(self, ctx: PlayerRoundContext, i: int) -> dict | None:
        """Same helper as process_round: the verdict equals whether the round pass claimed sample i."""
        from src import config
        if ctx.n == 0 or not ctx.round_ctxs:
            return None
        stacks = _stacks(ctx.round_ctxs)
        _, who = self._mask(ctx, stacks)
        p, j, aligned = self._candidate(ctx, stacks, i, who[i])
        rows = self._rows(ctx, stacks, p, j, aligned, i, config)
        ok = all(r["ok"] for r in rows)
        return debug.build(self.NAME, ok, self._verdict(who[i]) if ok else "Not stacked",
                           [debug.section(f"Criteria at {float(ctx.times[i]):.1f}s", *rows)])


class Boosting(_Stacked):
    """The upper player of a stack | overrides: every earlier micro label | priority 6: physical, unambiguous."""
    NAME = "BOOSTING"
    ROLE = "upper"


class BoostingTeammate(_Stacked):
    """The lower player of a stack | overrides: every earlier micro label | priority 6: same relation as BOOSTING."""
    NAME = "BOOSTING_TEAMMATE"
    ROLE = "lower"
