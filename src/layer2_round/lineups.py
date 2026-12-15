"""Utility lineups: grenades of one team that land (and are thrown) in the same spot become a token.

Pros throw lineups, so a prepared smoke lands in nearly the same place every time while player
positions drift. Clustering is average-linkage with a distance cut, so a token stays compact
(single-linkage methods such as DBSCAN chain neighbouring lineups through one in-between throw).
A lineup thrown in fewer than config.TACTICS_LINEUP_MIN_ROUNDS rounds is not a token: one-off and
random grenades never enter the set-play mining. Grenades whose throw event was not found join
the nearest lineup by landing spot only.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage

from src import config
from src.layer2_round.model import Grenade, TRound
from src.layer2_round.tactical_map import TacticalMap


@dataclass(frozen=True)
class Token:
    id: str                         # readable: "smoke Lower T > B Long"
    kind: str
    throw_region: str
    land_region: str
    land_xy: tuple[float, float]    # centre of the landings
    throw_xy: tuple[float, float]   # centre of the known throw spots
    rounds: int                     # rounds it was thrown in
    land_z: float | None = None     # mean landing height: Nuke's A and B smokes share an x, y


@dataclass(frozen=True)
class Throw:
    """One grenade that belongs to a token."""
    token: str
    thrower: str | None
    throw_t: float
    land_t: float


def learn_tokens(rounds: list[TRound], tmap: TacticalMap) -> tuple[dict[str, Token], dict[str, list[Throw]]]:
    """(tokens by id, throws per round key). Grenades that are not a recurring lineup are left out."""
    tokens: dict[str, Token] = {}
    throws: dict[str, list[Throw]] = {r.key: [] for r in rounds}
    by_kind: dict[str, list[tuple[str, Grenade]]] = {}
    for r in rounds:
        for g in r.grenades:
            if g.kind in config.TACTICS_LINEUP_LAND_EPS:
                by_kind.setdefault(g.kind, []).append((r.key, g))
    for kind, items in by_kind.items():
        for members in _lineups(kind, items):
            n_rounds = len({key for key, _ in members})
            if n_rounds < config.TACTICS_LINEUP_MIN_ROUNDS:
                continue
            token = _make_token(kind, members, n_rounds, tmap, tokens)
            tokens[token.id] = token
            for key, g in members:
                throws[key].append(Throw(token.id, g.thrower, g.throw_t, g.land_t))
    for key in throws:
        throws[key].sort(key=lambda t: t.throw_t)
    return tokens, throws


@dataclass(frozen=True)
class LoggedThrow:
    """Every grenade of the team, kept whether or not it recurs (the throw log)."""
    round: str
    thrower: str | None
    kind: str
    throw_t: float
    land_t: float
    throw_xy: tuple[float, float]
    land_xy: tuple[float, float]
    throw_region: str
    land_region: str
    throw_known: bool
    throw_z: float | None = None
    land_z: float | None = None


def throw_log(rounds: list[TRound], tmap: TacticalMap) -> list[LoggedThrow]:
    """Every grenade the side threw in these rounds, in time order per round. Nothing is dropped for being rare:
    grouping with a tolerance is a later, separate step (group_throws)."""
    out = []
    for r in rounds:
        for g in sorted(r.grenades, key=lambda g: g.throw_t):
            out.append(LoggedThrow(r.key, g.thrower, g.kind, g.throw_t, g.land_t, tuple(g.throw_xy), tuple(g.land_xy),
                                   tmap.throw_region(g) if g.throw_known else "", tmap.land_region(g),
                                   g.throw_known, g.throw_z, g.land_z))
    return out


def group_throws(log: list[LoggedThrow], kind: str, eps: float | None = None,
                 min_rounds: int = 1) -> list[list[LoggedThrow]]:
    """The log's grenades of one kind grouped at a chosen tolerance: the lineup clustering (landing spot plus the
    down-weighted throw spot, average linkage) cut at `eps` units (default: the kind's TACTICS_LINEUP_LAND_EPS),
    groups thrown in at least `min_rounds` rounds, most rounds first."""
    items = [(t.round, _as_grenade(t)) for t in log if t.kind == kind]
    by_id = {id(g): t for (_, g), t in zip(items, [t for t in log if t.kind == kind])}
    groups = [[by_id[id(g)] for _, g in grp] for grp in _lineups(kind, items, eps)]
    groups = [g for g in groups if len({t.round for t in g}) >= min_rounds]
    return sorted(groups, key=lambda g: -len({t.round for t in g}))


def _as_grenade(t: LoggedThrow) -> Grenade:
    return Grenade(t.kind, t.thrower, t.throw_t, t.throw_xy, t.land_t, t.land_xy, throw_known=t.throw_known,
                   throw_z=t.throw_z, land_z=t.land_z)


def _lineups(kind: str, items: list[tuple[str, Grenade]], eps: float | None = None
             ) -> list[list[tuple[str, Grenade]]]:
    """Clusters of grenades with a known throw spot, then each grenade without one joins the cluster
    whose landing centre is nearest, if within half the spread (`eps`, default the kind's)."""
    eps = config.TACTICS_LINEUP_LAND_EPS[kind] if eps is None else eps
    known = [(k, g) for k, g in items if g.throw_known]
    if not known:
        return []
    labels = _cluster(kind, [g for _, g in known], eps)
    groups = [[known[i] for i in np.flatnonzero(labels == lab)] for lab in sorted(set(labels.tolist()))]
    centres = np.array([np.mean([g.land_xy for _, g in grp], axis=0) for grp in groups])
    reach = eps / 2.0
    for key, g in ((k, g) for k, g in items if not g.throw_known):
        d = np.hypot(centres[:, 0] - g.land_xy[0], centres[:, 1] - g.land_xy[1])
        i = int(np.argmin(d))
        if d[i] <= reach:
            groups[i].append((key, g))
    return groups


def _cluster(kind: str, grenades: list[Grenade], eps: float) -> np.ndarray:
    """Average-linkage clusters of (landing spot, down-weighted throw spot), cut at the kind's spread.
    Average linkage keeps a cluster compact (no chaining through one in-between throw) without
    splitting a wide lineup the way complete linkage does."""
    if len(grenades) == 1:
        return np.array([1])
    w = config.TACTICS_LINEUP_THROW_WEIGHT
    # the landing's height counts as fully as its x, y (stacked floors: the same spot on another level is elsewhere)
    feats = np.array([[g.land_xy[0], g.land_xy[1], g.land_z or 0.0, w * g.throw_xy[0], w * g.throw_xy[1]] for g in grenades])
    z = linkage(feats, method="average")
    return fcluster(z, t=eps, criterion="distance")


def _make_token(kind: str, members: list[tuple[str, Grenade]], n_rounds: int, tmap: TacticalMap,
                existing: dict[str, Token]) -> Token:
    land = np.array([g.land_xy for _, g in members]).mean(axis=0)
    throw = np.array([g.throw_xy for _, g in members if g.throw_known]).mean(axis=0)
    lz = [g.land_z for _, g in members if g.land_z is not None]
    tz = [g.throw_z for _, g in members if g.throw_known and g.throw_z is not None]
    land_z = float(np.mean(lz)) if lz else None
    land_region = tmap.nearest(float(land[0]), float(land[1]), land_z)
    throw_region = tmap.nearest(float(throw[0]), float(throw[1]), float(np.mean(tz)) if tz else None)
    base = f"{kind} {throw_region} > {land_region}"
    name, n = base, 2
    while name in existing:
        name, n = f"{base} #{n}", n + 1
    return Token(name, kind, throw_region, land_region, (float(land[0]), float(land[1])),
                 (float(throw[0]), float(throw[1])), n_rounds, land_z)


def token_distance(a: Token, b: Token) -> float:
    """Two tokens' centres in the clustering's distance (same kind assumed)."""
    w = config.TACTICS_LINEUP_THROW_WEIGHT
    land = np.hypot(np.hypot(a.land_xy[0] - b.land_xy[0], a.land_xy[1] - b.land_xy[1]), (a.land_z or 0.0) - (b.land_z or 0.0))
    return float(np.hypot(land, w * np.hypot(a.throw_xy[0] - b.throw_xy[0], a.throw_xy[1] - b.throw_xy[1])))


def _feature_distance(g: Grenade, land: tuple[float, float], throw: tuple[float, float],
                      land_z: float | None = None) -> float:
    """Landing distance (with its height, as the clustering) plus the down-weighted throw-spot distance (landing only
    when the throw is unknown)."""
    d = float(np.hypot(np.hypot(g.land_xy[0] - land[0], g.land_xy[1] - land[1]), (g.land_z or 0.0) - (land_z or 0.0)))
    if not g.throw_known:
        return d
    w = config.TACTICS_LINEUP_THROW_WEIGHT
    return float(np.hypot(d, w * np.hypot(g.throw_xy[0] - throw[0], g.throw_xy[1] - throw[1])))


def attach_throws(rounds: list[TRound], tokens: dict[str, Token]) -> dict[str, list[Throw]]:
    """Throws per round key for rounds the tokens were NOT learned from (leave-one-demo-out reading): a grenade
    joins the token whose centre is nearest in the clustering's own distance, when within the kind's cut, i.e.
    where it would have joined that cluster had it been in the fit. Measured on simulated teams: real members
    lie within 0.75 of the cut, other grenades beyond 3 cuts; a token's own farthest member (3-10 throws)
    underestimates its spread and dropped held-out members. Anything farther is not a known lineup."""
    by_kind: dict[str, list[Token]] = {}
    for tok in tokens.values():
        by_kind.setdefault(tok.kind, []).append(tok)
    throws: dict[str, list[Throw]] = {r.key: [] for r in rounds}
    for r in rounds:
        for g in r.grenades:
            cands = by_kind.get(g.kind)
            if not cands:
                continue
            dist = [_feature_distance(g, t.land_xy, t.throw_xy, t.land_z) for t in cands]
            i = int(np.argmin(dist))
            if dist[i] <= config.TACTICS_LINEUP_LAND_EPS[g.kind]:
                throws[r.key].append(Throw(cands[i].id, g.thrower, g.throw_t, g.land_t))
        throws[r.key].sort(key=lambda t: t.throw_t)
    return throws
