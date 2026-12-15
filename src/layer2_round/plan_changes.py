"""Plan changes during a round (designs/plan_changes_design.md), T and CT: did the side change its plan, from which
site to which, when, and how. The founder (2026-11-19): not a tactical rotation but a change of plan; a failed attempt
on B that ends on A is one, a fake is one; a setup made for one site is the site they went for.

**T side.** The plan is the first site the team committed to, the earliest of:
  setup     the round's setup formation (formation matching's setup moment, passed in by layer 3: the first team hit
            less FORMATION_SETUP_LEAD_SEC, else the team's slowest moment; the dead counted at their role's spot) is a
            stack: PLAN_T_STACK_MIN or more of the side in one site's approach (staging, entrances and site, as
            t_rotations reads it) and at most PLAN_T_STACK_OTHER_MAX in the other's;
  set up    TROT_MIN_PLAYERS living Ts held one site's approach together for TROT_SETUP_SEC from TROT_SETUP_FROM_SEC
            (t_rotations' setups), with at most PLAN_T_STACK_OTHER_MAX in the other's (a split commits to nothing);
  hit       the team's first hit there (site_hits, a one-man hit not counted).
A possible fake (t_rotations: real work at one site from PLAY_FAKE_MIN_START_SEC, the other hit within
PLAY_FAKE_MAX_GAP_SEC of its last) always makes the worked site the plan: fakes count. A default with none of these
has no plan and no change. The round **ends** at the plant's site, else the site of the team's last hit, else the
destination of the team's last rotation off the plan (they left it and never hit). **A plan change**: the end at the
other site. Its time is the first sustained move toward the new site after the plan's moment: the first departure of
TROT_MIN_PLAYERS movers within TROT_SYNC_SEC (each mover's NavMesh distance to the new site falling TROT_PROGRESS_U or
more within TROT_MOVE_MAX_SEC, his departure read back to his hold as t_rotations reads it), else the bomb carrier's
departure, whichever is first; neither: the start of the hit at the new site (`by` says which). Class: "failed
attempt" (a team hit at the plan's site, or a T killed in its approach, before the change), else "possible fake" (the
fake's rule), else "late change".

**CT side.** The plan is the setup: each CT's spot (ct_round.hold, his first hold after leaving spawn) and its area
(A / Mid / B). **A plan change**: PLAN_CT_MIN_PLAYERS or more CTs who held one site leave it for the other site (its
site regions or CT entrances: a Cave CT walking into Donut is a mid fight, not a rotation), each his NavMesh distance
to it falling PLAN_CT_PROGRESS_U within PLAN_CT_MOVE_MAX_SEC (departure read back to his hold),
departing within PLAN_CT_SYNC_SEC of each other, before the plant (after it, a retake). Its time is the first
departure; `when` says before or after the Ts' first team hit (a read, or a response to the hit).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field

import numpy as np

from src import config
from src.layer2_round.ct_round import area, hold
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import TRound
from src.layer2_round.round_timeline import Timeline
from src.layer2_round.site_hits import Hit, hits_at
from src.layer2_round.t_rotations import RoundRotations, approach, departure, r_regions, together
from src.layer2_round.tactical_map import SITES

CLASSES = ("failed attempt", "possible fake", "late change")
CT_WHEN = ("before the T hit", "after the T hit")


def other(site: str) -> str:
    return "B" if site == "A" else "A"


@dataclass
class TChange:
    src: str
    dst: str
    t: float                    # the change (module doc)
    by: str                     # "team" (3+ movers), "bomb carrier", "hit" (no move found: the hit's start)
    cls: str                    # a CLASSES value
    movers: list[str]
    departs: list[float]
    hit_t: float | None         # the start of the first team hit at the new site after the plan
    outcome: str                # "plant", "hit, no plant", "no hit"
    attempt: bool               # a team hit at the plan's site before the change
    losses: int                 # Ts killed in the plan's approach before the change
    deaths_before: int          # Ts dead by the change


@dataclass
class TPlan:
    key: str
    plan: str | None            # A / B, None: no commitment (a default or split)
    plan_t: float | None
    how: str | None             # "setup", "set up", "hit", "worked"
    setup: dict[str, int]       # per site the side's players in its approach at the setup moment (the dead included)
    setup_t: float | None
    end: str | None             # where the round ended (module doc)
    change: TChange | None

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class CTChange:
    src: str
    dst: str
    t: float                    # the first departure
    t1: float                   # the PLAN_CT_MIN_PLAYERS-th arrival
    players: list[str]
    departs: list[float]
    arrives: list[float]
    when: str                   # a CT_WHEN value
    hit_t: float | None         # the Ts' first team hit (either site)
    hit_site: str | None
    deaths_before: int          # CTs dead by the change


@dataclass
class CTPlan:
    key: str
    posts: dict[str, str | None]            # player -> area of his spot (None: no spot)
    setup: dict[str, int] = field(default_factory=dict)     # A / Mid / B -> CTs
    setup_t: float | None = None            # the last CT's hold
    change: CTChange | None = None

    def as_dict(self) -> dict:
        return asdict(self)


# ── T ────────────────────────────────────────────────────────────────────────

def stack(counts: dict[str, int]) -> str | None:
    """The site a formation is stacked on (module doc), None for a split or a default."""
    for s in SITES:
        if counts.get(s, 0) >= config.PLAN_T_STACK_MIN and counts.get(other(s), 0) <= config.PLAN_T_STACK_OTHER_MAX:
            return s
    return None


def setup_counts(r: TRound, geo: Geometry, t: float, held: dict[str, str]) -> dict[str, int]:
    """Per site the side's players in its approach at `t`: the living where they stand, the dead (`held`: player ->
    the region of his role's spot) there."""
    zone, i = approach(geo), r.sample(t)
    out = Counter()
    for p in r.players:
        reg = held.get(p) if p in held else (str(r.regions[p][i]) if r.alive[p][i] else None)
        out.update(s for s in SITES if reg in zone[s])
    return {s: out[s] for s in SITES}


def _commits(r: TRound, tl: Timeline, geo: Geometry, hits: dict[str, list[Hit]], setup: tuple | None
             ) -> list[tuple[float, str, str]]:
    """(t, site, how) of every commitment to a site (module doc), by time."""
    zone = approach(geo)
    live = np.array([r.alive[p] & r.present.get(p, r.alive[p]) for p in tl.players]).reshape(len(tl.players), -1)
    regions = r_regions(r, tl.players)
    inside = {s: (live & np.isin(regions, list(zone[s]))).sum(axis=0) for s in SITES}
    out = []
    for s in SITES:
        held = (inside[s] >= config.TROT_MIN_PLAYERS) & (inside[other(s)] <= config.PLAN_T_STACK_OTHER_MAX)
        held &= tl.times >= config.TROT_SETUP_FROM_SEC
        out += [(float(tl.times[a]), s, "set up") for a, _ in tl.runs(held, config.TROT_SETUP_SEC)]
        out += [(h.t_start, s, "hit") for h in hits[s]]
    if setup is not None:
        site = stack(setup_counts(r, geo, setup[0], setup[1]))
        if site is not None:
            out.append((float(setup[0]), site, "setup"))
    return sorted(out)


def _end(r: TRound, hits: dict[str, list[Hit]], rr: RoundRotations, plan: str) -> str | None:
    if r.plant is not None and r.plant[1] in SITES:
        return r.plant[1]
    last = max((h for s in SITES for h in hits[s]), key=lambda h: h.t_start, default=None)
    if last is not None:
        return last.site
    left = [x for x in rr.rotations if x.src == plan]
    return left[-1].dst if left else None


def t_plan(r: TRound, geo: Geometry, rr: RoundRotations, setup: tuple[float, dict[str, str]] | None = None
           ) -> TPlan:
    """The T round's plan and its change (module doc). `rr`: the round's t_rotations reading (its fake, rotations);
    `setup`: (formation matching's setup moment, player -> region of each T dead by then), None: not read."""
    tl = Timeline(r, geo)
    hits = {s: [h for h in hits_at(tl, s) if not h.solo] for s in SITES}
    counts = setup_counts(r, geo, setup[0], setup[1]) if setup is not None else {}
    commits = _commits(r, tl, geo, hits, setup)
    if rr.fake is not None:
        commits = [(rr.fake.t, rr.fake.worked, "worked")]
    base = TPlan(r.key, None, None, None, counts, setup[0] if setup else None, None, None)
    if not commits:
        return base
    t0, plan, how = commits[0]
    base.plan, base.plan_t, base.how = plan, t0, how
    base.end = _end(r, hits, rr, plan)
    if base.end is not None and base.end != plan:
        base.change = _t_change(r, tl, geo, hits, rr, plan, t0)
    return base


def _t_change(r: TRound, tl: Timeline, geo: Geometry, hits: dict[str, list[Hit]], rr: RoundRotations, src: str,
              t_plan: float) -> TChange:
    dst = other(src)
    i0 = tl.index(t_plan)
    moves = _movers(r, tl, approach(geo)[dst], dst, i0)
    t = tl.times
    group = together(moves, t)
    hit = next((h for h in hits[dst] if h.t_start >= t_plan), None)
    plant_t = r.plant[0] if r.plant is not None and r.plant[1] == dst else None
    carrier = _carrier(r, hit.t_start if hit is not None else plant_t)
    options = [(float(t[group[0][1]]), "team")] if group else []
    options += [(float(t[m[1]]), "bomb carrier") for m in moves if m[0] == carrier]
    go = hit.t_start if hit is not None else plant_t
    if not options and go is not None:
        options = [(float(go), "hit")]
    when, by = min(options) if options else (float(t_plan), "hit")
    if plant_t is not None:
        when = min(when, plant_t)
    zone = approach(geo)[src]
    attempt = any(h.t_start < when for h in hits[src])
    losses = sum(d.region in zone and t_plan <= d.t < when for d in r.deaths)
    if attempt or losses:
        cls = CLASSES[0]
    elif rr.fake is not None and rr.fake.worked == src and rr.fake.hit == dst:
        cls = CLASSES[1]
    else:
        cls = CLASSES[2]
    who = group if by == "team" else [m for m in moves if m[0] == carrier] if by == "bomb carrier" else []
    outcome = "plant" if plant_t is not None else "hit, no plant" if hit is not None else "no hit"
    return TChange(src, dst, round(when, 2), by, cls, [m[0] for m in who], [float(t[m[1]]) for m in who],
                   hit.t_start if hit is not None else None, outcome, attempt, losses,
                   sum(d.t < when for d in r.deaths))


def _movers(r: TRound, tl: Timeline, dst_zone: frozenset[str], dst: str, i0: int) -> list[tuple[str, int, int]]:
    """(player, departure, arrival) of each T who, from sample i0 on, walked into `dst_zone` from outside it by
    NavMesh progress (module doc)."""
    out = []
    for p in tl.players:
        inside = np.isin(r.regions[p], list(dst_zone)) & r.alive[p]
        out_at = np.flatnonzero(~inside[i0:])
        if not len(out_at):
            continue
        start = i0 + int(out_at[0])
        later = np.flatnonzero(inside[start:])
        if not len(later):
            continue
        arr = start + int(later[0])
        dep, gain = progress(r.navd[p][dst], tl.times, i0, arr)
        if (gain >= config.TROT_PROGRESS_U and tl.times[arr] - tl.times[dep] <= config.TROT_MOVE_MAX_SEC
                and r.alive[p][dep:arr + 1].all()):
            out.append((p, dep, arr))
    return out


def progress(d: np.ndarray, times: np.ndarray, i0: int, arr: int) -> tuple[int, float]:
    """(departure, NavMesh progress) of a move from sample i0 on that arrived at `arr`: read back (t_rotations'
    departure) from the nearest point to the site before the arrival, since a way in through a nearer corridor (CT
    spawn before Temple CT) arrives a little farther than it passed; (arr, 0) without distances."""
    seg = d[i0:arr + 1]
    if not np.isfinite(seg).any():
        return arr, 0.0
    near = i0 + int(np.nanargmin(seg))
    dep = departure(d, times, i0, near)
    return dep, float(d[dep] - d[near]) if np.isfinite(d[dep]) else 0.0


def _carrier(r: TRound, t: float | None) -> str | None:
    """Who carried the bomb last before `t` (the round's end when None)."""
    if r.carrier is None:
        return None
    upto = r.sample(t if t is not None else r.end_t)
    held = [str(x) for x in r.carrier[:upto + 1] if str(x)]
    return held[-1] if held else None


# ── CT ───────────────────────────────────────────────────────────────────────

def ct_plan(r: TRound, geo: Geometry) -> CTPlan | None:
    """The CT side's plan and its change (module doc); `r` the T round with the CTs' tracks in `r.ct`."""
    ct = r.ct
    if ct is None or not ct.players:
        return None
    z = geo.tmap.site_zones()
    holds = {p: hold(ct, p, z) for p in ct.players}
    posts = {p: (area(geo, h[1]) if h is not None else None) for p, h in holds.items()}
    out = CTPlan(r.key, posts, dict(Counter(a for a in posts.values() if a is not None)),
                 max((h[0] for h in holds.values() if h is not None), default=None))
    tl = Timeline(r, geo)
    first = min((h.t_start for s in SITES for h in hits_at(tl, s) if not h.solo), default=None)
    hit_site = next((s for s in SITES for h in hits_at(tl, s) if not h.solo and h.t_start == first), None)
    plant_t = r.plant[0] if r.plant is not None else None
    found = []
    for src in SITES:
        moves = [m for p, h in holds.items() if posts[p] == src
                 for m in [_ct_move(ct, geo, p, h[0], other(src), plant_t)] if m is not None]
        group = together(moves, ct.times, config.PLAN_CT_MIN_PLAYERS, config.PLAN_CT_SYNC_SEC)
        if len(group) >= config.PLAN_CT_MIN_PLAYERS:
            found.append((src, group))
    if not found:
        return out
    src, group = min(found, key=lambda f: f[1][0][1])
    t0 = float(ct.times[group[0][1]])
    arr = sorted(float(ct.times[m[2]]) for m in group)
    out.change = CTChange(src, other(src), t0, arr[config.PLAN_CT_MIN_PLAYERS - 1], [m[0] for m in group],
                          [float(ct.times[m[1]]) for m in group], [float(ct.times[m[2]]) for m in group],
                          CT_WHEN[0] if first is None or t0 < first else CT_WHEN[1], first, hit_site,
                          sum(d.t < t0 for d in ct.deaths))
    return out


def _ct_move(ct: TRound, geo: Geometry, p: str, t_hold: float, dst: str, plant_t: float | None
             ) -> tuple[str, int, int] | None:
    """(player, departure, arrival) of a CT's move from his spot into `dst`'s area (module doc), None if none."""
    i0 = ct.sample(t_hold)
    z = geo.zones
    there = np.isin(ct.regions[p], list(z.site[dst] | z.ct_entry[dst])) & ct.alive[p]
    later = np.flatnonzero(there[i0:])
    if not len(later):
        return None
    arr = i0 + int(later[0])
    dep, gain = progress(ct.navd[p][dst], ct.times, i0, arr)
    ok = (gain >= config.PLAN_CT_PROGRESS_U and ct.times[arr] - ct.times[dep] <= config.PLAN_CT_MOVE_MAX_SEC
          and ct.alive[p][dep:arr + 1].all()
          and (plant_t is None or ct.times[dep] < plant_t))
    return (p, dep, arr) if ok else None

