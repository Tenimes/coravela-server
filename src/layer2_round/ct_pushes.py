"""CT pushes (designs/ct_pushes_design.md): one or more CTs leaving their setup spots for T territory, before the T
hit. Forward aggression: a push out of Mid to Elbow, an A Main push into the halls, a push out of B down Ramp to Lower
T or through Heaven, a peek into T territory.

Read from layer 2's round (`TRound`, its `.ct` lane at TACTICS_SAMPLE_HZ), one round at a time, up to the round's
cut: the start of the Ts' first team hit (site_hits, a one-man hit not counted), else the plant, else the round's end.
T territory is the regions the region editor labels T (`TacticalMap.territory("T")`, the editor's affinity): a
contested region (Middle, A Main, Ramp, Lamp Room) or a CT one (Cave, Donut, the sites) is never pushed, whoever holds
it at the time (the founder's rule of 2026-11-19: area control's labels made a walk to a usual CT spot a push).

Per CT:
  take      an entry into a region of T territory.
  span      from a take while he stays in the regions taken in it (or takes new ones); a step back out up to
            CT_PUSH_GAP_SEC is bridged (jiggle peeks are one push); it ends when he leaves for good ("left": he
            retreated), dies ("died") or the round reaches its cut ("cut").
  anchor    his setup spot: the start of his last stop (CT_SETUP_HOLD_SEC within CT_SETUP_HOLD_RADIUS_U, as
            ct_round.hold reads a CT's spot) before the push; never stopped since spawn: where he stood right before.
  depth     the NavMesh distance from the anchor to the push's deepest sample in T territory (`to_region` is his
            region there).
  accepted  depth >= CT_PUSH_MIN_DEPTH_U and in T territory CT_PUSH_MIN_SEC or more (each check kept, as pushes.py
            keeps them, so a rejected candidate says why).
  outcome   the first kill or death of his from the push's start to CT_PUSH_OUTCOME_SEC after its end ("kill" /
            "death"); else "info" (he saw a living T, or traded damage with one, in that time); else "no contact".
A group push: 2+ CTs whose pushes overlap or start within CT_PUSH_GROUP_SEC of each other and whose deepest points
lie within CT_PUSH_GROUP_U (NavMesh); else solo. Its outcome is the first decisive one of its members, retreated
when every member retreated.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from src import config
from src.layer2_round.ct_round import _first_stop
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import TRound
from src.layer2_round.pushes import _check
from src.layer2_round.round_timeline import Timeline
from src.layer2_round.site_hits import hits_at
from src.layer2_round.tactical_map import SITES

PUSHED = "T"                       # the side whose territory a CT push enters
Distance = Callable[[np.ndarray, np.ndarray], np.ndarray]     # (point (3,), points (n, 3)) -> NavMesh distance (n,)


@dataclass(frozen=True)
class PlayerPush:
    player: str
    t0: float
    t1: float
    from_region: str                   # where he stood right before it
    anchor_region: str                 # where his setup spot was
    to_region: str                     # his region at the deepest sample
    depth: float                       # NavMesh units from the anchor to the deepest sample
    reason: str                        # how it ended: "left" (retreated), "died", "cut" (the T hit, plant or end)
    outcome: str                       # "kill" | "death" | "info" | "no contact"
    outcome_t: float | None
    track: tuple[tuple[float, str], ...]    # (t, region) at the start and at every region change
    deep_xyz: tuple[float, float, float]
    checks: tuple[dict, ...]
    ok: bool


@dataclass(frozen=True)
class CTPush:
    t0: float
    t1: float
    players: tuple[str, ...]           # by start
    from_region: str                   # where the first pusher stood right before it
    to_region: str                     # the deepest member's
    kind: str                          # "solo" | "group"
    outcome: str
    retreated: bool
    depth: float
    members: tuple[PlayerPush, ...]


def cut_time(r: TRound, geo: Geometry) -> float:
    """The start of the Ts' first team hit (one-man hits left out), else the plant, else the round's end."""
    starts = [h.t_start for s in SITES for h in hits_at(Timeline(r, geo), s) if not h.solo]
    hit = min(starts, default=None)
    plant = float(r.plant[0]) if r.plant else None
    return float(min(x for x in (hit, plant, float(r.end_t)) if x is not None))


def territory(geo: Geometry) -> frozenset[str]:
    """The regions a push takes: T territory (module doc)."""
    return geo.tmap.territory(PUSHED)


def _spans(ct: TRound, p: str, takes: set[int], n_cut: int) -> list[tuple[int, int, str]]:
    """(first, last sample, how it ended) of each push span of player p (module doc)."""
    regions, alive, times = ct.regions[p], ct.alive[p], ct.times
    out: list[tuple[int, int, str]] = []
    for k in sorted(takes):
        if out and k <= out[-1][1]:
            continue
        held, last, i, reason = {regions[k]}, k, k + 1, "cut"
        while i < n_cut:
            if not alive[i]:
                reason = "died"
                break
            if regions[i] != regions[i - 1] and i in takes:
                held.add(regions[i])
            if regions[i] in held:
                last = i
            elif times[i] - times[last] > config.CT_PUSH_GAP_SEC:
                reason = "left"
                break
            i += 1
        out.append((k, last, reason))
    return out


def _takes(ct: TRound, p: str, n_cut: int, taken: frozenset[str]) -> set[int]:
    """The samples where p, alive, enters a region of `taken` (a new region, or his first sample there)."""
    regions, alive = ct.regions[p], ct.alive[p]
    entry = np.flatnonzero(np.r_[True, regions[1:] != regions[:-1]][:n_cut] & alive[:n_cut])
    return {int(k) for k in entry if str(regions[k]) in taken}


def _anchor(ct: TRound, p: str, a: int) -> int:
    """The sample of his setup spot for a push starting at sample a: the start of his last stop before it, else the
    sample right before the push."""
    best, i = None, 0
    while i < a:
        stop = _first_stop(ct, p, i, a - 1, config.CT_SETUP_HOLD_RADIUS_U, config.CT_SETUP_HOLD_SEC)
        if stop is None:
            break
        best, i = stop[0], stop[1] + 1
    return best if best is not None else max(a - 1, 0)


def _outcome(r: TRound, p: str, t0: float, t1: float, sees: dict[str, list[tuple[float, float]]]
             ) -> tuple[str, float | None]:
    """The first kill (a T's death with p as the killer) or death of p in [t0, t1 + CT_PUSH_OUTCOME_SEC]; else
    "info" when he saw a living T or traded damage with one; else "no contact"."""
    end = t1 + config.CT_PUSH_OUTCOME_SEC
    events = [(c.t, "kill") for c in r.contacts if c.kind == "death" and c.other == p and t0 <= c.t <= end]
    events += [(d.t, "death") for d in (r.ct.deaths if r.ct else []) if d.player == p and t0 <= d.t <= end]
    if events:
        t, what = min(events)
        return what, float(t)
    hurt = any(c.other == p and c.kind.startswith("hurt") and c.firearm and t0 <= c.t <= end for c in r.contacts)
    saw = any(a <= end and b >= t0 for a, b in sees.get(p, []))
    return ("info" if hurt or saw else "no contact"), None


def player_pushes(r: TRound, p: str, cut: float, dist: Distance, taken: frozenset[str],
                  sees: dict[str, list[tuple[float, float]]] | None = None) -> list[PlayerPush]:
    """Every candidate push of CT p into the regions `taken` (T territory) before `cut` (accepted or not), by start."""
    ct = r.ct
    n_cut = int(np.searchsorted(ct.times, cut, side="left"))
    out = []
    for a, b, reason in _spans(ct, p, _takes(ct, p, n_cut, taken), n_cut):
        anc = _anchor(ct, p, a)
        d = np.nan_to_num(dist(ct.pos[p][anc], ct.pos[p][a:b + 1]), nan=0.0, posinf=0.0)
        d[~np.isin(ct.regions[p][a:b + 1].astype(str), list(taken))] = 0.0     # a bridged step back is not deep
        deep = a + int(np.argmax(d))
        t0, t1 = float(ct.times[a]), float(ct.times[b])
        checks = (_check("NavMesh depth from his setup spot", float(d.max()), ">=", config.CT_PUSH_MIN_DEPTH_U),
                  _check("Time in T territory", t1 - t0, ">=", config.CT_PUSH_MIN_SEC))
        outcome, ot = _outcome(r, p, t0, t1, sees or {})
        track = [(t0, str(ct.regions[p][a]))] + [(float(ct.times[i]), str(ct.regions[p][i])) for i in range(a + 1, b + 1)
                                                 if ct.regions[p][i] != ct.regions[p][i - 1]]
        out.append(PlayerPush(p, t0, t1, str(ct.regions[p][max(a - 1, 0)]), str(ct.regions[p][anc]),
                              str(ct.regions[p][deep]), round(float(d.max()), 1),
                              reason, outcome, ot, tuple(track), tuple(float(v) for v in ct.pos[p][deep]), checks,
                              all(c["ok"] for c in checks)))
    return out


def _groups(pushes: list[PlayerPush], dist: Distance) -> list[list[PlayerPush]]:
    """Pushes joined (transitively) when they overlap or start within CT_PUSH_GROUP_SEC and their deepest points lie
    within CT_PUSH_GROUP_U."""
    parent = list(range(len(pushes)))

    def root(i: int) -> int:
        while parent[i] != i:
            i = parent[i]
        return i

    for i, a in enumerate(pushes):
        for j in range(i):
            b = pushes[j]
            near = abs(a.t0 - b.t0) <= config.CT_PUSH_GROUP_SEC or (a.t0 <= b.t1 and b.t0 <= a.t1)
            if near and float(dist(np.array(a.deep_xyz), np.array([b.deep_xyz]))[0]) <= config.CT_PUSH_GROUP_U:
                parent[root(i)] = root(j)
    out: dict[int, list[PlayerPush]] = {}
    for i, p in enumerate(pushes):
        out.setdefault(root(i), []).append(p)
    return sorted(out.values(), key=lambda g: min(p.t0 for p in g))


def _merged(group: list[PlayerPush]) -> CTPush:
    group = sorted(group, key=lambda p: p.t0)
    players = tuple(dict.fromkeys(p.player for p in group))
    deepest = max(group, key=lambda p: p.depth)
    decisive = sorted((p.outcome_t, p.outcome) for p in group if p.outcome_t is not None)
    outcome = decisive[0][1] if decisive else "info" if any(p.outcome == "info" for p in group) else "no contact"
    return CTPush(group[0].t0, max(p.t1 for p in group), players, group[0].from_region, deepest.to_region,
                  "group" if len(players) > 1 else "solo", outcome, all(p.reason == "left" for p in group),
                  deepest.depth, tuple(group))


def round_ct_pushes(r: TRound, geo: Geometry, dist: Distance,
                    sees: dict[str, list[tuple[float, float]]] | None = None) -> tuple[float, list[CTPush]]:
    """(the round's cut, its CT pushes by start); none without CT players."""
    cut = cut_time(r, geo)
    if r.ct is None or not r.ct.players:
        return cut, []
    taken = territory(geo)
    found = [x for p in r.ct.players for x in player_pushes(r, p, cut, dist, taken, sees) if x.ok]
    return cut, [_merged(g) for g in _groups(sorted(found, key=lambda x: (x.t0, x.player)), dist)]
