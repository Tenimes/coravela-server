"""Plays: a team's recurring attempts, matched on utility AND positions (the round story, story.py).

A set play (setplays.py) is a group of lineups thrown together; it says nothing about where the five stood,
and an execute with little repeated utility is never one (most rounds of a real team read "no known set").
A play compares whole attempts at one site, on three things:
  utility    the team's recurring lineups thrown onto the attacked site up to the end of the attempt (landing in
             story.site_target_regions; staples and the clutter elsewhere left out: personal grenades thrown in
             a quarter of the rounds otherwise made two runs of one play 0.95 apart on utility alone)
  positions  where each player stood at the commit, matched one to one (Hungarian assignment) on a lane-aware
             travel distance: the same region costs 0, two regions of one lane (Lower T and Ramp both feed Ramp)
             TACTICS_PLAY_LANE_COST at most, two different lanes (Cave vs Ramp) at least
             TACTICS_PLAY_OTHER_LANE_COST, others their travel distance over TACTICS_PLAY_POS_SCALE_U (at most 1);
             a lurker keeps his real region, so a lurker in A Main is not one in Connector
  phases     the order of the areas they took before it (Mid, then Cave), compared by containment: a default
             spread adds holds, so Mid > Ramp is the same order as Mid > A Main > Cave > Ramp
distance = weighted sum of the three (TACTICS_PLAY_W_*), each in [0, 1]. Attempts at one site are grouped by
average linkage cut at TACTICS_PLAY_CUT; a group seen in TACTICS_PLAY_MIN_ROUNDS rounds from
TACTICS_MIN_DEMOS demos is a play. Another round runs a play when its mean distance to the play's rounds is
within the cut. With leave-one-demo-out the plays come from the other demos only (engine.py).
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import squareform

from src import config
from src.layer2_round.geometry import Geometry
from src.layer2_round.lineups import Throw, Token
from src.layer2_round.round_reading import RoundReading
from src.layer2_round.round_story import site_target_regions
from src.layer2_round.tactical_map import SITES

PlaceCost = Callable[[str, str], float]     # (region, region) -> 0 (same spot) .. 1 (unrelated)


@dataclass(frozen=True)
class Signature:
    key: str
    site: str
    tokens: frozenset[str]
    places: tuple[tuple[str, int], ...]     # (place, players) at the commit; every lurker counts as "lurk"
    areas: tuple[str, ...]                  # control areas before the commit, in order, repeats folded
    slots: tuple[str, ...] = ()             # each living player's region at the commit
    firsts: frozenset[str] = frozenset()    # the other site worked first ("A first" steps): decisive in the order


@dataclass
class Play:
    id: str
    site: str
    rounds: list[str]
    demos: int
    core: tuple[str, ...]                   # lineups in >= TACTICS_SET_CORE_SHARE of its rounds
    phases: tuple[str, ...]                 # the most common order of areas taken before the commit
    positions: str                          # the most common commit positions: "3 Ramp, 1 Cave, 1 lurk"
    members: list[Signature] = field(default_factory=list, repr=False)


def signature(rd: RoundReading, throws: list[Throw], staples: set[str], tokens_by_id: dict[str, Token] | None = None,
              targets: dict[str, set[str]] | None = None) -> Signature | None:
    """An attempt's signature (None for a round with no site attempt or a one-man attempt). With `targets`
    (site -> story.site_target_regions), only lineups landing on the attacked site count as its utility."""
    st, ep = rd.story, rd.primary
    if st is None or ep is None or ep.solo or st.commit_t is None:
        return None
    end = min(ep.t_end, rd.plant_t) if rd.plant_t is not None else ep.t_end
    onto = targets.get(ep.site) if targets is not None else None
    tokens = frozenset(t.token for t in throws if t.throw_t <= end and t.token not in staples
                       and (onto is None or (t.token in (tokens_by_id or {}) and tokens_by_id[t.token].land_region in onto)))
    places: Counter = Counter()
    for spot in st.spots:
        places["lurk" if spot.how == "lurk" else spot.place] += len(spot.players)
    areas: list[str] = []
    for ph in st.phases:
        if not areas or areas[-1] != ph.area:
            areas.append(ph.area)
    # the other site WORKED first (utility, pressure, noise, a hit there); one opening death in its staging is
    # graded "contact" and does not make a different play
    worked = rd.prior is not None and rd.prior.grade not in config.TACTICS_PLAY_FIRST_IGNORE
    firsts = frozenset(ph.area for ph in st.phases if ph.kind == "first") if worked else frozenset()
    return Signature(rd.key, ep.site, tokens, tuple(sorted(places.items())), tuple(areas), st.slots, firsts)


# ── distance ─────────────────────────────────────────────────────────────────

def play_targets(geo: Geometry) -> dict[str, set[str]]:
    """site -> the regions a play's utility must land in to count (story.site_target_regions)."""
    z = geo.tmap.site_zones()
    return {s: site_target_regions(z, geo.tmap, s) for s in SITES}


def place_cost(geo: Geometry) -> PlaceCost:
    """The lane-aware cost of standing in region a instead of b (module doc), cached per pair and settings."""
    tmap = geo.tmap

    def lane(region: str) -> str | None:
        f = tmap.flags.get(region)
        return f.feeds if f is not None and f.feeds else None

    @lru_cache(maxsize=None)
    def cached(a: str, b: str, lane_cost: float, scale: float, other_lane: float) -> float:
        if a == b:
            return 0.0
        travel = min(1.0, geo.between(a, b) / scale)
        la, lb = lane(a), lane(b)
        if la is not None and la == lb:
            return min(lane_cost, travel)       # one lane caps the cost; it never makes two near regions dearer
        if la is not None and lb is not None:
            return max(other_lane, travel)      # Cave vs Ramp: another entrance is another plan, however near
        return travel

    return lambda a, b: cached(*sorted((a, b)), config.TACTICS_PLAY_LANE_COST, config.TACTICS_PLAY_POS_SCALE_U,
                               config.TACTICS_PLAY_OTHER_LANE_COST)


def play_distance(a: Signature, b: Signature, kind_of: dict[str, str], cost: PlaceCost | None = None) -> float:
    """0 = the same attempt, 1 = nothing in common; attempts at different sites are 1. Without a place cost
    (no geometry), positions are compared as counts per place."""
    if a.site != b.site:
        return 1.0
    w_u, w_p, w_s = config.TACTICS_PLAY_W_UTILITY, config.TACTICS_PLAY_W_POSITIONS, config.TACTICS_PLAY_W_PHASES
    pos = _slots_d(a.slots, b.slots, cost) if cost is not None and (a.slots or b.slots) else \
        _places_d(dict(a.places), dict(b.places))
    order = 1.0 if a.firsts != b.firsts else _sequence_d(a.areas, b.areas)
    if not a.tokens and not b.tokens:       # no site utility on either side: utility says nothing, it is left out
        w_u = 0.0
    return (w_u * _utility_d(a.tokens, b.tokens, kind_of) + w_p * pos + w_s * order) / (w_u + w_p + w_s)


def _slots_d(a: tuple[str, ...], b: tuple[str, ...], cost: PlaceCost) -> float:
    """Mean cost of the cheapest one-to-one matching of the two teams' commit regions; a player with no
    counterpart (a death) costs 1."""
    n = max(len(a), len(b))
    if not n:
        return 0.0
    m = np.ones((n, n))
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            m[i, j] = cost(x, y)
    rows, cols = linear_sum_assignment(m)
    return float(m[rows, cols].sum() / n)


def _utility_d(a: frozenset[str], b: frozenset[str], kind_of: dict[str, str]) -> float:
    """1 - weighted Jaccard (TACTICS_KIND_WEIGHT: a shared smoke counts more than a shared flash); two attempts
    with no recurring lineup are alike on utility."""
    if not a and not b:
        return 0.0
    w = config.TACTICS_KIND_WEIGHT
    weight = lambda t: w.get(kind_of.get(t, ""), min(w.values()))          # noqa: E731
    return 1.0 - sum(weight(t) for t in a & b) / sum(weight(t) for t in a | b)


def _places_d(a: dict[str, int], b: dict[str, int]) -> float:
    """Share of players who would have to stand elsewhere to turn one commit into the other."""
    total = max(sum(a.values()), sum(b.values()))
    if not total:
        return 0.0
    return 1.0 - sum(min(a.get(k, 0), b.get(k, 0)) for k in set(a) | set(b)) / total


def _sequence_d(a: tuple[str, ...], b: tuple[str, ...]) -> float:
    """Half containment, half equality: 1 - (LCS / shorter + LCS / longer) / 2. Containment alone made a lone
    "Mid" (almost every Ancient round holds Mid) match every longer order; equality alone split a play whenever a
    default spread added a hold. Mid > Ramp vs Mid > A Main > Cave > Ramp: 0.25; Mid vs Mid > Top Middle: 0.25;
    Mid > Cave vs Cave > Mid: 0.5. One empty and one not: 0.5. A different "first" step is decided outside, as 1."""
    if not a and not b:
        return 0.0
    if not a or not b:
        return 0.5
    m = np.zeros((len(a) + 1, len(b) + 1), dtype=int)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            m[i + 1, j + 1] = m[i, j] + 1 if x == y else max(m[i, j + 1], m[i + 1, j])
    lcs = m[-1, -1]
    return 1.0 - (lcs / min(len(a), len(b)) + lcs / max(len(a), len(b))) / 2


# ── mining and matching ──────────────────────────────────────────────────────

def mine_plays(sigs: list[Signature], tokens: dict[str, Token], cost: PlaceCost | None = None,
               need_demos: int | None = None) -> list[Play]:
    """Plays per site, most rounds first, named P1, P2, ... (input sorted by key, so names never depend on
    the order the rounds came in)."""
    kind_of = {t.id: t.kind for t in tokens.values()}
    plays: list[Play] = []
    # the printed playbook needs TACTICS_MIN_DEMOS; a leave-one-out fold of two demos passes 1 (engine._lodo), so a
    # held-out round can still be matched to a play of the one other opponent
    need_demos = config.TACTICS_MIN_DEMOS if need_demos is None else need_demos
    for site in sorted({s.site for s in sigs}):
        group = sorted((s for s in sigs if s.site == site), key=lambda s: s.key)
        if len(group) < config.TACTICS_PLAY_MIN_ROUNDS:
            continue
        labels = _cluster(group, kind_of, cost)
        for label in sorted(set(labels.tolist())):
            members = [group[i] for i in np.flatnonzero(labels == label)]
            play = _make_play(site, members, need_demos)
            if play is not None:
                plays.append(play)
    plays.sort(key=lambda p: (-len(p.rounds), p.site, p.rounds[0]))
    for i, p in enumerate(plays):
        p.id = f"P{i + 1}"
    return plays


def _cluster(group: list[Signature], kind_of: dict[str, str], cost: PlaceCost | None) -> np.ndarray:
    n = len(group)
    dist = np.zeros((n, n))
    for i in range(n):
        for j in range(i + 1, n):
            dist[i, j] = dist[j, i] = play_distance(group[i], group[j], kind_of, cost)
    return fcluster(linkage(squareform(dist, checks=False), "average"), t=config.TACTICS_PLAY_CUT, criterion="distance")


def _make_play(site: str, members: list[Signature], need_demos: int) -> Play | None:
    demos = {s.key.rsplit(":", 1)[0] for s in members}
    if len(members) < config.TACTICS_PLAY_MIN_ROUNDS or len(demos) < need_demos:
        return None
    count = Counter(t for s in members for t in s.tokens)
    core = tuple(sorted(t for t, c in count.items() if c >= config.TACTICS_SET_CORE_SHARE * len(members)))
    phases = Counter(s.areas for s in members).most_common(1)[0][0]
    places = Counter(s.places for s in members).most_common(1)[0][0]
    positions = ", ".join(f"{n} {place}" for place, n in sorted(places, key=lambda x: (-x[1], x[0])))
    return Play("", site, [s.key for s in members], len(demos), core, phases, positions, members)


def match_play(sig: Signature | None, plays: list[Play], tokens: dict[str, Token],
               cost: PlaceCost | None = None) -> tuple[Play, float] | None:
    """The play this attempt runs: the one with the smallest mean distance to its rounds, within the cut."""
    if sig is None:
        return None
    kind_of = {t.id: t.kind for t in tokens.values()}
    best = None
    for p in plays:
        if p.site != sig.site:
            continue
        others = [m for m in p.members if m.key != sig.key]
        if not others:
            continue
        d = float(np.mean([play_distance(sig, m, kind_of, cost) for m in others]))
        if d <= config.TACTICS_PLAY_CUT and (best is None or d < best[1]):
            best = (p, d)
    return best
