"""Team playbook: learn a team's set plays from its T rounds, then read every round against them.

Entry point: analyze_team(rounds, geo, lodo). fit_team learns lineups, set plays, staples and pace from rounds;
read_with reads other rounds with a fit. In-sample, every round is read with the fit on all rounds; with
lodo, each demo is read with a fit on the team's other demos (design K). Rounds are worded in two lines by
src/layer3_reads/round_text.py. Pace compares each hit with the fit's median at the same site.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform

from src import config
from src.layer2_round.geometry import Geometry
from src.layer2_round.lineups import Throw, Token, attach_throws, learn_tokens, token_distance
from src.layer2_round.model import TRound
from src.layer3_reads.plays import Play, match_play, mine_plays, place_cost, play_targets, signature
from src.layer2_round.round_reading import RoundReading, read_round
from src.layer2_round.set_plays import Pair, SetPlay, mine_sets
from src.layer2_round.shapes import describe, moves, occupancy, profile_distance
from src.layer2_round.default_utility import decided_staples, provisional_staples
from src.layer2_round.tactical_map import TacticalMap


@dataclass
class Variant:
    set_id: str
    index: int
    rounds: list[str]
    typical: str                       # description of the most central shape


@dataclass
class Template:
    """How the team stands before the commit for one site: a cluster of pre-commit position profiles."""
    id: str                            # "A1", "B2", ...
    site: str
    rounds: list[str]
    typical: str                       # the most-used groups of the most central profile


@dataclass
class Playbook:
    tokens: dict[str, Token]
    pairs: dict[tuple[str, str], Pair]
    sets: list[SetPlay]
    variants: list[Variant]
    readings: list[RoundReading]
    position_types: list[list[str]]    # round keys per position type of rounds without a set play
    throws: dict[str, list[Throw]]     # token throws per round key
    staples: set[str] = field(default_factory=set)
    staples_decided: bool = False      # site-independence rule (enough rounds) instead of the provisional share
    lodo: bool = False                 # readings come from fits on the team's OTHER demos
    fold_sets: dict[str, SetPlay] = field(default_factory=dict)   # sets only a leave-one-out fit found (wording)
    templates: list[Template] = field(default_factory=list)
    plays: list[Play] = field(default_factory=list)               # recurring attempts, utility + positions (plays.py)


@dataclass
class Fit:
    """What one fit learns from a team's T rounds and applies to read rounds (design K, steps 1-4)."""
    tokens: dict[str, Token]
    pairs: dict[tuple[str, str], Pair]
    sets: list[SetPlay]
    staples: set[str]
    staples_decided: bool
    pace: dict[str, float]             # median hit time per site (OT left out)
    plays: list[Play] = field(default_factory=list)
    place_cost: Callable[[str, str], float] | None = None   # plays.place_cost of the map (positions in plays)


def analyze_team(rounds: list[TRound], geo: Geometry, lodo: bool = False) -> Playbook:
    """The team's playbook. The printed objects (sets, variants, position types) are fitted on every round;
    with `lodo` each demo's rounds are read with a fit on the team's OTHER demos (design K), as soon as there
    are two demos (round keys are "<demo>:<round>")."""
    fit, readings, throws = fit_team(rounds, geo)
    templates = _templates(rounds, readings, geo.tmap)      # the playbook's, from every round (labels these readings)
    fold_sets: dict[str, SetPlay] = {}
    by_demo = _by_demo(rounds)
    lodo = lodo and len(by_demo) >= 2
    if lodo:
        readings, throws, fold_sets = _lodo(by_demo, geo, fit, templates)
        order = {r.key: i for i, r in enumerate(rounds)}
        readings.sort(key=lambda rd: order[rd.key])
    else:
        _apply_pace(readings, fit.pace)
    variants = _variants(fit.sets, readings, geo.tmap)
    types = _position_types(rounds, readings, geo.tmap)
    return Playbook(fit.tokens, fit.pairs, fit.sets, variants, readings, types, throws, fit.staples,
                    fit.staples_decided, lodo, fold_sets, templates, fit.plays)


def fit_team(rounds: list[TRound], geo: Geometry, need_demos: int | None = None
             ) -> tuple[Fit, list[RoundReading], dict[str, list[Throw]]]:
    """Fit order of design K: tokens and provisional staples, sets, readings, decided staples, then one more
    reading pass when the decided staples differ (they change the commit); pace from the final readings."""
    tokens, throws = learn_tokens(rounds, geo.tmap)
    sets, pairs = mine_sets(throws, tokens, geo.tmap)
    staples = provisional_staples(tokens, throws, rounds)
    readings = [read_round(r, geo, throws[r.key], sets, tokens, staples) for r in rounds]
    decided = decided_staples(tokens, throws, readings, rounds)
    if decided is not None and decided != staples:
        staples = decided
        readings = [read_round(r, geo, throws[r.key], sets, tokens, staples) for r in rounds]
    targets = play_targets(geo)
    sigs = [signature(rd, throws[rd.key], staples, tokens, targets) for rd in readings]
    cost = place_cost(geo)
    plays = mine_plays([s for s in sigs if s is not None], tokens, cost, need_demos)
    fit = Fit(tokens, pairs, sets, staples, decided is not None, _pace_medians(rounds, readings), plays, cost)
    _apply_plays(readings, sigs, fit)
    return fit, readings, throws


def _apply_plays(readings: list[RoundReading], sigs: list, fit: Fit) -> None:
    for rd, sig in zip(readings, sigs):
        found = match_play(sig, fit.plays, fit.tokens, fit.place_cost)
        rd.play, rd.play_d = found if found else (None, None)
        rd.play_id = found[0].id if found else None


def read_with(rounds: list[TRound], geo: Geometry, fit: Fit) -> tuple[list[RoundReading], dict[str, list[Throw]]]:
    """Read rounds the fit was NOT learned from: their grenades join the fit's tokens (lineups.attach_throws)."""
    throws = attach_throws(rounds, fit.tokens)
    readings = [read_round(r, geo, throws[r.key], fit.sets, fit.tokens, fit.staples) for r in rounds]
    _apply_pace(readings, fit.pace)
    targets = play_targets(geo)
    _apply_plays(readings, [signature(rd, throws[rd.key], fit.staples, fit.tokens, targets) for rd in readings], fit)
    return readings, throws


def _by_demo(rounds: list[TRound]) -> dict[str, list[TRound]]:
    out: dict[str, list[TRound]] = {}
    for r in rounds:
        out.setdefault(r.key.rsplit(":", 1)[0], []).append(r)
    return out


def _lodo(by_demo: dict[str, list[TRound]], geo: Geometry, full: Fit, full_templates: list[Template]
          ) -> tuple[list[RoundReading], dict[str, list[Throw]], dict[str, SetPlay]]:
    """Every demo read with a fit on the others; its sets renamed after the full fit's (core overlap), so a set
    keeps one name in every round. A set no full-fit set matches keeps a fold-unique name. Per-round labels
    (play, staging template) are decided by the fold alone; only their printed names come from the full fit."""
    readings, throws, extra = [], {}, {}
    for demo, mine in by_demo.items():
        others = [r for d, rs in by_demo.items() if d != demo for r in rs]
        # a fold of two demos holds one: its plays and templates may come from that one opponent (printed objects
        # of the full fit still need TACTICS_MIN_DEMOS)
        fold_demos = min(config.TACTICS_MIN_DEMOS, len(by_demo) - 1)
        fold, fold_readings, _ = fit_team(others, geo, fold_demos)
        fit = align_tokens(fold, full)
        extra.update(_align_sets(fit.sets, full.sets, demo))
        rds, th = read_with(mine, geo, fit)
        names = align_plays(fit.plays, full.plays, demo)
        for rd in rds:
            rd.play_id = names.get(rd.play_id) if rd.play_id else None
        _assign_templates(mine, rds, others, fold_readings, geo.tmap, full_templates, demo)
        readings += rds
        throws.update(th)
    return readings, throws, extra


def _assign_templates(mine: list[TRound], rds: list[RoundReading], others: list[TRound],
                      fold_readings: list[RoundReading], tmap: TacticalMap, full: list[Template], demo: str) -> None:
    """Each held-out attempt's staging template, from templates the fold learned on the OTHER demos: the one
    with the smallest mean profile distance to its rounds, within PROFILE_CUT. Printed under the full
    template holding most of the fold template's rounds (TACTICS_FOLD_NAME_SHARE), else a fold-unique name."""
    fold_demos = min(config.TACTICS_MIN_DEMOS, len({r.key.rsplit(":", 1)[0] for r in others}))
    fold = _templates(others, fold_readings, tmap, fold_demos)
    other_by, mine_by = {r.key: r for r in others}, {r.key: r for r in mine}
    fold_by = {rd.key: rd for rd in fold_readings}
    start = config.TACTICS_PRE_WINDOW_START_SEC

    def profile(r: TRound, rd: RoundReading) -> np.ndarray:
        return occupancy(r, tmap, start, rd.commit_t)

    for rd in rds:
        rd.template = None
        if rd.final_site is None or rd.commit_t is None or rd.commit_t <= start:
            continue
        mine_p = profile(mine_by[rd.key], rd)
        best = None
        for t in (t for t in fold if t.site == rd.final_site):
            d = float(np.mean([profile_distance(mine_p, profile(other_by[k], fold_by[k]), tmap) for k in t.rounds]))
            if d <= config.TACTICS_PROFILE_CUT and (best is None or d < best[1]):
                best = (t, d)
        if best is not None:
            rd.template = _fold_name(best[0].id, best[0].rounds, best[0].site,
                                     [(f.id, f.rounds, f.site) for f in full], demo)


def _fold_name(fid: str, rounds: list[str], site: str, full: list[tuple[str, list[str], str]], demo: str) -> str:
    """A fold object's printed name: the full fit's object of that site holding most of its rounds (at least
    TACTICS_FOLD_NAME_SHARE), else a fold-unique name."""
    best = max((f for f in full if f[2] == site), key=lambda f: _share_in(rounds, f[1]), default=None)
    if best is not None and _share_in(rounds, best[1]) >= config.TACTICS_FOLD_NAME_SHARE:
        return best[0]
    return f"{fid} ({demo} only)"


def align_plays(fold: list[Play], full: list[Play], demo: str) -> dict[str, str]:
    """Fold play id -> printed id: the full fit's play holding most of the fold play's rounds (at least
    TACTICS_FOLD_NAME_SHARE of them; the fold never has the held-out demo's rounds, so a Jaccard of the two
    round sets would stay low by construction), else a fold-unique name. Only the NAME comes from the full fit: the
    held-out round was matched against the fold's plays, and rd.play stays the fold's own play, so nothing the
    full fit learned from the held-out demo reaches its reading."""
    return {p.id: _fold_name(f"Q{p.id.lstrip('P')} on {p.site}", p.rounds, p.site,
                             [(q.id, q.rounds, q.site) for q in full], demo) for p in fold}


def _share_in(a: list[str], b: list[str]) -> float:
    """Share of a's rounds that are also b's."""
    return len(set(a) & set(b)) / len(a) if a else 0.0


def align_tokens(fold: Fit, full: Fit) -> Fit:
    """The fold's tokens renamed after the full fit's token at the same spot (same kind, centres within the
    kind's cut): token names are numbered in the order they are found ("#2"), so the same lineup can carry
    different names in two fits. Sets, staples, pairs and plays follow the new names."""
    rename = {}
    for tid, tok in fold.tokens.items():
        same = [f for f in full.tokens.values() if f.kind == tok.kind]
        best = min(same, key=lambda f: token_distance(tok, f), default=None)
        if best is not None and token_distance(tok, best) <= config.TACTICS_LINEUP_LAND_EPS[tok.kind]:
            rename[tid] = best.id
        else:
            rename[tid] = tid if tid not in full.tokens else f"{tid} (other spot)"
    tokens = {rename[t]: replace(tok, id=rename[t]) for t, tok in fold.tokens.items()}
    sets = [replace(sp, core=tuple(sorted({rename[t] for t in sp.core})),
                    usual_thrower={rename[t]: p for t, p in sp.usual_thrower.items()}) for sp in fold.sets]
    pairs = {(rename[a], rename[b]): v for (a, b), v in fold.pairs.items()}
    plays = [replace(p, core=tuple(sorted({rename[t] for t in p.core})),
                     members=[replace(m, tokens=frozenset(rename[t] for t in m.tokens)) for m in p.members])
             for p in fold.plays]
    return replace(fold, tokens=tokens, sets=sets, pairs=pairs, staples={rename[t] for t in fold.staples}, plays=plays)


def _align_sets(fold: list[SetPlay], full: list[SetPlay], demo: str) -> dict[str, SetPlay]:
    unmatched = {}
    for sp in fold:
        same = [f for f in full if f.site == sp.site and same_set(sp.core, f.core)]
        if same:
            sp.id = max(same, key=lambda f: _jaccard(sp.core, f.core)).id
        else:
            # its own prefix: "S2 (... fit)" read as the full fit's S2, often a different site's execute
            sp.id = f"X{sp.id.lstrip('SC')} on {sp.site} ({demo} only)"
            unmatched[sp.id] = sp
    return unmatched


def same_set(a, b) -> bool:
    """Two fits found the same execute: cores alike (SET_MERGE_JACCARD), or one core inside the other with at
    least a set's worth of grenades in common (a fold that saw fewer rounds keeps a smaller core)."""
    a, b = set(a), set(b)
    nested = (a <= b or b <= a) and len(a & b) >= config.TACTICS_SET_MIN_TOKENS
    return nested or _jaccard(a, b) >= config.TACTICS_SET_MERGE_JACCARD


def _jaccard(a, b) -> float:
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 0.0


def _pace_medians(rounds: list[TRound], readings: list[RoundReading]) -> dict[str, float]:
    """The team's median hit time per site, overtime rounds left out; a site with too few hits has none."""
    ot = {r.key for r in rounds if r.is_ot}
    out = {}
    for site in ("A", "B"):
        # a plant with no hit read before it (no primary attempt) has no hit time to count
        base = [rd.primary.hit_t for rd in readings if rd.final_site == site and rd.primary and rd.key not in ot]
        if len(base) >= config.TACTICS_LINEUP_MIN_ROUNDS:
            out[site] = float(np.median(base))
    return out


def _apply_pace(readings: list[RoundReading], medians: dict[str, float]) -> None:
    """Hit time minus the fit's median hit time at the same site."""
    for rd in readings:
        if rd.final_site in medians and rd.primary:
            rd.pace = rd.primary.hit_t - medians[rd.final_site]


# ── variants (shapes within a set play) ──────────────────────────────────────

def _variants(sets: list[SetPlay], readings: list[RoundReading], tmap: TacticalMap) -> list[Variant]:
    out = []
    for sp in sets:
        group = [rd for rd in readings if rd.set_id == sp.id]
        if not group:
            continue
        dist = _pairwise([rd.shape_slots for rd in group], lambda a, b: moves(a, b, tmap))
        labels = _cluster(dist, config.TACTICS_VARIANT_CUT_MOVES)
        for k, label in enumerate(_by_size(labels)):
            idx = np.flatnonzero(labels == label)
            centre = idx[int(np.argmin(dist[np.ix_(idx, idx)].sum(axis=1)))]
            for i in idx:
                group[i].variant = k + 1
            out.append(Variant(sp.id, k + 1, [group[i].key for i in idx], describe(group[centre].shape_slots)))
    return out


def _pairwise(items: list, metric: Callable[[object, object], float]) -> np.ndarray:
    n = len(items)
    dist = np.zeros((n, n))
    for i in range(n):
        for j in range(i + 1, n):
            dist[i, j] = dist[j, i] = metric(items[i], items[j])
    return dist


def _cluster(dist: np.ndarray, cut: float) -> np.ndarray:
    if len(dist) < 2:
        return np.ones(len(dist), dtype=int)
    labels = fcluster(linkage(squareform(dist), "average"), t=cut, criterion="distance")
    return _fold_small(labels, dist, config.TACTICS_VARIANT_MIN_ROUNDS)


def _fold_small(labels: np.ndarray, dist: np.ndarray, min_size: int) -> np.ndarray:
    """Groups smaller than min_size join the big group they are closest to on average. Targets are
    chosen before anything moves; with no big group, nothing is merged."""
    sizes = Counter(labels.tolist())
    big = [g for g, c in sizes.items() if c >= min_size]
    if not big:
        return labels
    target = {}
    for g in (g for g in sizes if g not in big):
        idx = np.flatnonzero(labels == g)
        target[g] = min(big, key=lambda b: dist[np.ix_(idx, np.flatnonzero(labels == b))].mean())
    return np.array([target.get(g, g) for g in labels.tolist()])


def _by_size(labels: np.ndarray) -> list[int]:
    return [g for g, _ in Counter(labels.tolist()).most_common()]


# ── staging templates per primary site ───────────────────────────────────────

def _templates(rounds: list[TRound], readings: list[RoundReading], tmap: TacticalMap,
               need_demos: int | None = None) -> list[Template]:
    """Per site, the rounds' position profiles from spawn exit to the commit, clustered like the position types
    (earth mover's hops, PROFILE_CUT); a template needs LINEUP_MIN_ROUNDS rounds from MIN_DEMOS demos."""
    by_key = {r.key: r for r in rounds}
    need_demos = config.TACTICS_MIN_DEMOS if need_demos is None else need_demos   # one-demo folds pass 1
    out = []
    for site in ("A", "B"):
        group = [rd for rd in readings if rd.final_site == site and rd.commit_t is not None
                 and rd.commit_t > config.TACTICS_PRE_WINDOW_START_SEC]
        if len(group) < config.TACTICS_LINEUP_MIN_ROUNDS:
            continue
        profiles = [occupancy(by_key[rd.key], tmap, config.TACTICS_PRE_WINDOW_START_SEC, rd.commit_t) for rd in group]
        dist = _pairwise(profiles, lambda a, b: profile_distance(a, b, tmap))
        labels = _cluster(dist, config.TACTICS_PROFILE_CUT)
        for label in _by_size(labels):
            idx = np.flatnonzero(labels == label)
            keys = [group[i].key for i in idx]
            if len(idx) < config.TACTICS_LINEUP_MIN_ROUNDS or len({k.rsplit(":", 1)[0] for k in keys}) < need_demos:
                continue
            centre = idx[int(np.argmin(dist[np.ix_(idx, idx)].sum(axis=1)))]
            tid = f"{site}{sum(t.site == site for t in out) + 1}"
            for i in idx:
                group[i].template = tid
            top = np.argsort(profiles[centre])[::-1][:3]
            typical = ", ".join(f"{tmap.group_names[g]} {profiles[centre][g]:.0%}" for g in top if profiles[centre][g] > 0)
            out.append(Template(tid, site, keys, typical))
    return out


# ── position types of rounds without a set play ──────────────────────────────

def _position_types(rounds: list[TRound], readings: list[RoundReading], tmap: TacticalMap) -> list[list[str]]:
    """Group the slower rounds without a set play by where the team spent the opening of the round
    (fixed window, T spawn left out). Rushes are excluded: their opening is all spawn."""
    by_key = {r.key: r for r in rounds}
    group = [rd for rd in readings if rd.primary is not None and rd.set_id is None and not rd.rush]
    if not group:
        return []
    window = config.TACTICS_PROFILE_WINDOW_SEC
    profiles = [occupancy(by_key[rd.key], tmap, 0.0, window) for rd in group]
    dist = _pairwise(profiles, lambda a, b: profile_distance(a, b, tmap))
    labels = _cluster(dist, config.TACTICS_PROFILE_CUT)
    types = []
    for k, label in enumerate(_by_size(labels)):
        idx = np.flatnonzero(labels == label)
        for i in idx:
            group[i].position_type = k + 1
        types.append([group[i].key for i in idx])
    return types
