"""P3: when the team committed to its primary attempt, and whether it was a rush (design section 4, P3).

The commit is the earlier of
  * the end of the last hold before the attempt (the group's site distance d3 barely changing for
    COMMIT_MIN_SEC while nobody is on the site), or, when the team never held, the start of the final
    approach, read BACKWARDS from the attempt (never the first move of the round);
  * the first execute grenade of the printed set play (staples never count).
A commit inside PRE_WINDOW_START_SEC prints "committed from spawn". A one-man attempt has no team commit.

The set-up moment comes before both: the start of the unbroken stretch, ending at the hit, during which a
group stood in the site's staging, entrances or on the site. That is when the attempt could be read from
positions (the team taking Donut before the A hit), which the commit and the hit only confirm later.
"""
from __future__ import annotations

from collections import Counter

from src import config
from src.layer2_round.lineups import Throw
from src.layer2_round.model import TRound
from src.layer2_round.site_hits import Episode
from src.layer2_round.round_timeline import Timeline


def commit(tl: Timeline, ep: Episode, throws: list[Throw], staples: set[str]) -> tuple[float | None, str]:
    """(commit time, source): source is "hold", "approach", "utility", "spawn" or "solo" (not printed)."""
    if ep.solo:
        return ep.door_t, "solo"
    j0 = tl.index(ep.t_start)
    hold_end = _hold_end(tl, ep.site, j0)
    move_t = hold_end if hold_end is not None else _approach_start(tl, ep.site, j0)
    util_t = _utility_t(ep, throws, staples, move_t)
    defined = [t for t in (move_t, util_t) if t is not None]
    if not defined:
        return None, "unknown"
    commit_t = min(defined)
    if util_t is not None and (move_t is None or util_t <= move_t + tl.dt):
        source = "utility"
    else:
        source = "hold" if hold_end is not None else "approach"
    if commit_t < config.TACTICS_PRE_WINDOW_START_SEC:
        source = "spawn"
    return commit_t, source


def set_up(tl: Timeline, ep: Episode, commit_t: float | None) -> tuple[float, tuple[str, ...]] | None:
    """(time, regions held then) when a group (`need`) took up the site's staging, entrances or the site for
    good: the stretch covering the hit, pauses up to APPROACH_GAP_SEC allowed. None when it is no earlier
    than the commit, so it would add nothing."""
    zone = tl.z.stage[ep.site] | tl.z.door[ep.site] | tl.z.site[ep.site]
    h = tl.index(ep.hit_t)
    runs = tl.runs(tl.count_in(zone) >= tl.need, 0.0, config.TACTICS_APPROACH_GAP_SEC)
    a = next((a for a, b in runs if a <= h <= b), None)
    if a is None or (commit_t is not None and tl.times[a] >= commit_t):
        return None
    held = Counter(str(r) for r in tl.regions[tl.in_zone(zone)[:, a], a])
    return float(tl.times[a]), tuple(r for r, _ in held.most_common())


def _hold_end(tl: Timeline, s: str, j0: int) -> float | None:
    """Walking back from the attempt: the last window where d3 moved less than HOLD_SPEED_U per second
    while nobody was on the site and there was no fight on it (holding the entrance counts)."""
    w = tl.samples(config.TACTICS_COMMIT_MIN_SEC)
    limit = config.TACTICS_HOLD_SPEED_U * config.TACTICS_COMMIT_MIN_SEC
    for j in range(j0, w - 1, -1):
        a, b = tl.d3_pair(s, j - w, j)
        if abs(b - a) <= limit and tl.on[s][j] == 0 and not tl.contact_on[s][j]:
            return float(tl.times[j])
    return None


def _approach_start(tl: Timeline, s: str, j0: int) -> float | None:
    """No hold: the start of the final approach, d3 falling faster than UNSHIFT_SPEED_U, read backwards
    from the attempt and allowing pauses up to APPROACH_GAP_SEC."""
    u = tl.samples(config.TACTICS_UNSHIFT_MIN_SEC)
    need = config.TACTICS_UNSHIFT_SPEED_U * config.TACTICS_UNSHIFT_MIN_SEC
    start, gap, j = None, 0.0, j0
    while j - u >= 0:
        a, b = tl.d3_pair(s, j - u, j)
        if a - b >= need:
            start, gap = float(tl.times[j - u]), 0.0
        else:
            gap += tl.dt
            if gap > config.TACTICS_APPROACH_GAP_SEC:
                break
        j -= 1
    return start


def _utility_t(ep: Episode, throws: list[Throw], staples: set[str], move_t: float | None) -> float | None:
    """First throw of a present, non-staple core grenade inside the printed set's window."""
    det = ep.printed
    if det is None:
        return None
    window_end = det.t_start + config.TACTICS_PAIR_WINDOW_SEC
    times = [t.throw_t for t in throws if t.token in det.present and t.token not in staples
             and det.t_start <= t.throw_t <= window_end]
    if not times:
        return None
    util_t = min(times)
    if util_t > ep.t_start or (move_t is not None and util_t < move_t - config.TACTICS_PAIR_WINDOW_SEC):
        return None
    return util_t


def rush_or_fast(r: TRound, ep: Episode, t_spawn_to_site: float) -> tuple[bool, bool]:
    """(rush, fast): on the site before RUSH_FACTOR x the running time from T spawn; a rush has at most
    RUSH_MAX_UTIL smokes / molotovs landed before it, a fast execute has more."""
    bound = config.TACTICS_RUSH_FACTOR * t_spawn_to_site / config.GAME_RUN_SPEED_U
    if ep.hit_t > bound:
        return False, False
    util = sum(1 for g in r.grenades if g.kind in ("smoke", "molotov") and g.land_t <= ep.hit_t)
    rush = util <= config.TACTICS_RUSH_MAX_UTIL
    return rush, not rush
