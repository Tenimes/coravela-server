"""Set plays: groups of utility lineups a team throws together on purpose. No anchor is used.

1. Pair table. For every two tokens: in how many rounds were both thrown within
   config.TACTICS_PAIR_WINDOW_SEC of each other. A pair is strong when it happens often, the rarer
   token comes with the other most of the time, and more often than chance (or both come with each
   other in nearly every round: TACTICS_PAIR_ALWAYS_SHARE, where a chance test cannot pass). Conditional
   rates (not lift) are used so a team's MOST used set still counts: lift falls to 1 as a set nears every round.
2. Bursts. In each round, tokens with a strong pair are cut into fixed windows starting at a throw
   (the same window detection uses). A burst with >= TACTICS_SET_MIN_TOKENS tokens is a candidate.
3. Sets. Bursts are grouped by similarity (average linkage on weighted Jaccard distance); a group
   seen in >= TACTICS_SET_MIN_ROUNDS rounds is a set play, its core = tokens in most of its bursts.
4. Detection. A round runs a set when it threw enough of the core inside one window; a grenade whose
   usual thrower died before the window closed does not count against it.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from itertools import combinations

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform
from scipy.stats import hypergeom

from src import config
from src.data.site_geometry import SiteZones
from src.layer2_round.lineups import Throw, Token
from src.layer2_round.model import TRound
from src.layer2_round.tactical_map import TacticalMap


@dataclass(frozen=True)
class Pair:
    a: str
    b: str
    together: int        # rounds with both thrown within the window
    with_a: float        # share of a's rounds where b came with it
    with_b: float        # share of b's rounds where a came with it
    p_value: float

    @property
    def strong(self) -> bool:
        # Judged from the rarer token's side: a lineup shared by several set plays comes with each
        # partner only part of the time, but its partner nearly always comes with it. The chance test
        # cannot pass a pair the team throws together (nearly) every round: with both tokens in every
        # round there is no "apart" to compare with and p = 1, so such a pair is strong on its rates alone.
        recurs = (self.together >= config.TACTICS_PAIR_MIN_ROUNDS
                  and max(self.with_a, self.with_b) >= config.TACTICS_PAIR_MIN_CONDITIONAL)
        always = min(self.with_a, self.with_b) >= config.TACTICS_PAIR_ALWAYS_SHARE
        return recurs and (self.p_value <= config.TACTICS_PAIR_MAX_PVALUE or always)


@dataclass
class SetPlay:
    id: str
    core: tuple[str, ...]                  # token ids
    site: str                              # where most of the core lands: "A", "B", or "Mid" (a control set)
    rounds: list[str] = field(default_factory=list)          # rounds whose burst built it
    usual_thrower: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Detection:
    set_id: str
    present: tuple[str, ...]     # core tokens thrown in the window
    excused: tuple[str, ...]     # core tokens whose usual thrower was already dead
    score: float                 # present / (core - excused), at most 1
    t_start: float               # first throw of the window
    t_land: float                # median landing time: the moment the set hits
    full: bool                   # score >= TACTICS_SET_MATCH_SHARE
    t_last_land: float = 0.0     # last landing in the window (the attempt follows it)


# ── 1. pair table ────────────────────────────────────────────────────────────

def pair_table(throws: dict[str, list[Throw]]) -> dict[tuple[str, str], Pair]:
    n_rounds = len(throws)
    seen: Counter = Counter()
    together: Counter = Counter()
    window = config.TACTICS_PAIR_WINDOW_SEC
    for round_throws in throws.values():
        seen.update({t.token for t in round_throws})
        together.update({tuple(sorted((x.token, y.token))) for x, y in combinations(round_throws, 2)
                         if x.token != y.token and abs(x.throw_t - y.throw_t) <= window})
    pairs = {}
    for (a, b), k in together.items():
        p = float(hypergeom.sf(k - 1, n_rounds, seen[a], seen[b]))
        pairs[(a, b)] = Pair(a, b, k, k / seen[a], k / seen[b], p)
    return pairs


def set_worthy(pairs: dict[tuple[str, str], Pair]) -> set[str]:
    """Tokens with at least one strong partner; only these can be part of a set play."""
    return {t for p in pairs.values() if p.strong for t in (p.a, p.b)}


# ── 2. bursts ────────────────────────────────────────────────────────────────

def bursts(round_throws: list[Throw], allowed: set[str]) -> list[list[Throw]]:
    """Fixed windows (TACTICS_PAIR_WINDOW_SEC from their first throw) over the allowed throws."""
    seq = [t for t in round_throws if t.token in allowed]
    out, i = [], 0
    while i < len(seq):
        end = seq[i].throw_t + config.TACTICS_PAIR_WINDOW_SEC
        j = i
        while j < len(seq) and seq[j].throw_t <= end:
            j += 1
        out.append(seq[i:j])
        i = j
    return [b for b in out if len({t.token for t in b}) >= config.TACTICS_SET_MIN_TOKENS]


MID = "Mid"                                 # site of a control set (mid utility package)


# ── 3. sets ──────────────────────────────────────────────────────────────────

def mine_sets(throws: dict[str, list[Throw]], tokens: dict[str, Token], tmap: TacticalMap
              ) -> tuple[list[SetPlay], dict[tuple[str, str], Pair]]:
    pairs = pair_table(throws)
    allowed = set_worthy(pairs)
    found = [(key, b) for key, rt in throws.items() for b in bursts(rt, allowed)]
    if len(found) < config.TACTICS_SET_MIN_ROUNDS:
        return [], pairs
    groups = _group_bursts([frozenset(t.token for t in b) for _, b in found], tokens)
    zones = tmap.site_zones()
    sets = []
    for label in sorted(set(groups.tolist())):
        sp = _make_set([found[i] for i in np.flatnonzero(groups == label)], tokens, zones)
        if sp is not None:
            sets.append(sp)
    merged = sorted(_merge_similar(sets), key=lambda s: -len(s.rounds))
    site_sets = [sp for sp in merged if sp.site != MID]
    control = [sp for sp in merged if sp.site == MID]
    for i, sp in enumerate(site_sets):
        sp.id = f"S{i + 1}"
    for i, sp in enumerate(control):
        sp.id = f"C{i + 1}"
    return site_sets + control, pairs


def _weighted_jaccard(a: frozenset, b: frozenset, w: dict[str, float]) -> float:
    union = sum(w[t] for t in a | b)
    return sum(w[t] for t in a & b) / union if union else 0.0


def _group_bursts(sets: list[frozenset], tokens: dict[str, Token]) -> np.ndarray:
    if len(sets) == 1:
        return np.array([1])
    weights = config.TACTICS_KIND_WEIGHT
    w = {t: weights.get(tok.kind, min(weights.values())) for t, tok in tokens.items()}
    n = len(sets)
    dist = np.zeros((n, n))
    for i in range(n):
        for j in range(i + 1, n):
            dist[i, j] = dist[j, i] = 1.0 - _weighted_jaccard(sets[i], sets[j], w)
    z = linkage(squareform(dist, checks=False), method="average")
    return fcluster(z, t=1.0 - config.TACTICS_SET_LINK_JACCARD, criterion="distance")


def _make_set(members: list[tuple[str, list[Throw]]], tokens: dict[str, Token], zones: SiteZones
              ) -> SetPlay | None:
    rounds = sorted({key for key, _ in members})
    if len(rounds) < config.TACTICS_SET_MIN_ROUNDS:
        return None
    count: Counter = Counter()
    for _, b in members:
        count.update({t.token for t in b})
    core = tuple(sorted(t for t, c in count.items() if c >= config.TACTICS_SET_CORE_SHARE * len(members)))
    if len(core) < config.TACTICS_SET_MIN_TOKENS:
        return None
    site = _set_site(core, tokens, zones)
    throwers: dict[str, Counter] = {t: Counter() for t in core}
    for _, b in members:
        for t in b:
            if t.token in throwers and t.thrower:
                throwers[t.token][t.thrower] += 1
    usual = {t: c.most_common(1)[0][0] for t, c in throwers.items() if c}
    return SetPlay("", core, site, rounds, usual)


def _set_site(core: tuple[str, ...], tokens: dict[str, Token], zones: SiteZones) -> str:
    """The site where MOST of the core lands (the site, its T entrances or its CT-side entrances); otherwise the
    set is a control set (MID): spawn and mid utility with one grenade on an entrance (a default Ramp molotov
    with mid smokes) is thrown before hits at either site, so it is no site's execute and never a fake."""
    votes = Counter(s for t in core for s in ("A", "B")
                    if tokens[t].land_region in zones.door[s] | zones.ct_entry[s])
    site, n = max(votes.items(), key=lambda kv: kv[1], default=(MID, 0))
    return site if 2 * n > len(core) else MID


def _merge_similar(sets: list[SetPlay]) -> list[SetPlay]:
    out: list[SetPlay] = []
    for sp in sorted(sets, key=lambda s: -len(s.rounds)):
        twin = next((o for o in out if _jaccard(set(o.core), set(sp.core)) >= config.TACTICS_SET_MERGE_JACCARD), None)
        if twin is None:
            out.append(sp)
            continue
        twin.rounds = sorted(set(twin.rounds) | set(sp.rounds))
        twin.usual_thrower = {**sp.usual_thrower, **twin.usual_thrower}
    return out


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


# ── 4. detection ─────────────────────────────────────────────────────────────

def detect(r: TRound, round_throws: list[Throw], sets: list[SetPlay]) -> list[Detection]:
    """Every set this round threw at least TACTICS_SET_MIN_TOKENS of, sorted by time."""
    out = []
    for sp in sets:
        best = _best_window(round_throws, sp.core)
        if best is None or len(best[0]) < config.TACTICS_SET_MIN_TOKENS:
            continue
        present, t_start, t_land, t_last = best
        deadline = t_start + config.TACTICS_PAIR_WINDOW_SEC     # died before the window could close
        excused = tuple(t for t in sp.core if t not in present and _dead_before(r, sp.usual_thrower.get(t), deadline))
        score = min(1.0, len(present) / max(len(sp.core) - len(excused), 1))
        out.append(Detection(sp.id, present, excused, round(score, 3), t_start, t_land,
                             score >= config.TACTICS_SET_MATCH_SHARE, t_last))
    return sorted(out, key=lambda d: d.t_start)


def _best_window(round_throws: list[Throw], core: tuple[str, ...]
                 ) -> tuple[tuple[str, ...], float, float, float] | None:
    """(present tokens, first throw, median landing, last landing) of the window (TACTICS_PAIR_WINDOW_SEC
    from a throw) holding the most distinct core tokens."""
    hits = [t for t in round_throws if t.token in core]
    best, window = None, config.TACTICS_PAIR_WINDOW_SEC
    for start in hits:
        inside = [t for t in hits if start.throw_t <= t.throw_t <= start.throw_t + window]
        present = tuple(sorted({t.token for t in inside}))
        if best is None or len(present) > len(best[0]):
            lands = [t.land_t for t in inside]
            best = (present, start.throw_t, float(np.median(lands)), float(max(lands)))
    return best


def _dead_before(r: TRound, player: str | None, t: float) -> bool:
    if player is None:
        return False
    dt = r.death_t(player)
    return dt is not None and dt <= t
