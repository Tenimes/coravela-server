"""What the Ts knew in a round, for their plan changes (designs/plan_changes_design.md): the cues a T team could act
on, each the first time it became true, from the T side's own perception (the kill feed, living Ts' sightings and
hearing, CT grenades as the fog first knew of them, the T side's fog of war, their own smokes and the clock). Never a
true CT position nobody of theirs saw or heard, with one exception the founder asked for: area control's flips
(`control_flips`) read the engine's labels, which rest on every player's true position (who can shoot where).

"The first site" is the site the caller names: the plan's (plan_changes.t_plan, designs/plan_changes_design.md), so a
round that changed its plan and one that did not are read alike. Places are tactical groups.

  first_death   a T died there: 1+, 2+ (the kill feed)
  first_util    a CT grenade went off there as the Ts first knew of it: any, then its kind
  first_seen    different CTs seen there by living Ts: 1+, 2+, 3+ ("a stack seen")
  first_heard   different CTs heard there (footsteps or shots) by living Ts: 1+, 2+, 3+ (a sound names nobody: a count)
  first_faded   every T smoke that went off on it or a CT entrance to it has faded (t: the last one's end)
  fog_first     the Ts' fog expects 2+ / 3+ living CTs there (the sum over CTs of the share of his likelihood)
  fog_other     the Ts' fog expects 1 or fewer / none (under 0.5) at the other site, from the first setup on
  men           the Ts' men alive minus the CTs': up 1+, up 2+, down 1+, down 2+ (the kill feed)
  time_left     the clock reaches 1:15, 1:00, 0:45, 0:30 with the round still on (TROT_CUE_CLOCK_SEC)
  ctl_lost / ctl_took   a key area changing hands in area control (`control_flips`, for either side: the plan
                change's triggers), "any" then the area
Each cue is {id, variant, t, perceived_by: "T", evidence, parent, depth}: a narrower variant names its parent (the
indicators' refinement tree reads them as they are)."""
from __future__ import annotations

import numpy as np

from src import config
from src.data.control import SIDES
from src.layer2_round.control_story import _holders
from src.layer2_round.tactical_map import SITES
from src.layer2_round.triggers.view import RoundView

ANY = "any"


def cue(cid: str, variant: str, t: float, evidence: dict | None = None, parent: str | None = None,
        depth: int = 0) -> dict:
    return {"id": cid, "variant": variant, "t": round(float(t), 3), "perceived_by": "T", "evidence": evidence or {},
            "parent": parent, "depth": depth}


def ladder(cid: str, steps: list[tuple[str, float, dict]]) -> list[dict]:
    """A chain of nested variants ("1+" -> "2+" -> "3+"), each the parent of the next."""
    out, parent = [], None
    for depth, (variant, t, ev) in enumerate(steps):
        out.append(cue(cid, variant, t, ev, parent, depth))
        parent = f"{cid}:{variant}"
    return out


def counted(cid: str, events: list[tuple[float, str]], levels: tuple[int, ...] = (1, 2, 3)) -> list[dict]:
    """`events` (t, who) sorted: the first time 1, 2, 3 different ones were there, as a ladder "1+", "2+", "3+"."""
    seen: list[str] = []
    steps = []
    for t, who in events:
        if who not in seen:
            seen.append(who)
            if len(seen) in levels:
                steps.append((f"{len(seen)}+", t, {"n": len(seen)}))
    return ladder(cid, steps)


def round_cues(v: RoundView, first: str | None, first_t: float | None, fog=None) -> list[dict]:
    """Every cue of one T round (module doc); `first` the first site (None: the site cues are left out), `fog` the
    round's RoundFog (None: no fog cues)."""
    return men(v) + time_left(v) + site_cues(v, first, first_t, fog)


def site_cues(v: RoundView, first: str | None, first_t: float | None, fog=None) -> list[dict]:
    """The cues about the first site and the fog (module doc); [] without a first site."""
    if first is None:
        return []
    out = [*site_deaths(v, first), *site_util(v, first), *site_seen(v, first), *site_heard(v, first),
           *faded(v, first)]
    if fog is not None:
        out += fog_cues(v, fog, first, first_t or 0.0)
    return out


def site_deaths(v: RoundView, first: str) -> list[dict]:
    ts = sorted(k.t for k in v.x.kills if k.victim_side == "T" and v.group_at(k.victim, k.t - 0.5) == first)
    return ladder("first_death", [(f"{n}+", t, {"n": n}) for n, t in zip((1, 2), ts)])


def site_util(v: RoundView, first: str) -> list[dict]:
    nades = sorted((n for n in v.x.nades if n.side == "CT" and v.group(n.region) == first), key=lambda n: n.t_known)
    if not nades:
        return []
    out = [cue("first_util", ANY, nades[0].t_known, {"how": nades[0].how})]
    kinds: dict[str, float] = {}
    for n in nades:
        kinds.setdefault(n.kind, n.t_known)
    return out + [cue("first_util", k, t, {}, f"first_util:{ANY}", 1) for k, t in kinds.items()]


def site_seen(v: RoundView, first: str) -> list[dict]:
    return counted("first_seen", [(t0, p) for t0, _, p in v.sightings("CT") if v.group_at(p, t0) == first])


def site_heard(v: RoundView, first: str) -> list[dict]:
    return counted("first_heard", [(s.t, s.player) for s in sorted(v.x.sounds, key=lambda s: s.t)
                                   if v.sides.get(s.player) == "CT" and v.group(s.region) == first and v.heard(s)])


def faded(v: RoundView, first: str) -> list[dict]:
    z = v.zones
    ends = [g.t_end if g.t_end is not None else g.land_t + config.GAME_LIFE_SEC["smoke"] for g in v.r.grenades
            if g.kind == "smoke" and v.tmap.land_region(g) in z.door[first] | z.ct_entry[first]]
    t = max(ends, default=None)
    return [cue("first_faded", "smokes", t, {"smokes": len(ends)})] if t is not None and t < v.end else []


def men(v: RoundView) -> list[dict]:
    """The first time the Ts are 1+ / 2+ men up or down after a kill (the kill feed)."""
    alive = {"T": len(v.r.players), "CT": len(v.ct.players)}
    first: dict[str, float] = {}
    for k in sorted(v.x.kills, key=lambda k: k.t):
        if k.victim_side in alive:
            alive[k.victim_side] -= 1
        d = alive["T"] - alive["CT"]
        for name, ok in (("up", d >= 1), ("up 2+", d >= 2), ("down", d <= -1), ("down 2+", d <= -2)):
            if ok:
                first.setdefault(name, k.t)
    out = []
    for base in ("up", "down"):
        if base in first:
            out.append(cue("men", base, first[base], {}))
            if f"{base} 2+" in first:
                out.append(cue("men", f"{base} 2+", first[f"{base} 2+"], {}, f"men:{base}", 1))
    return out


def time_left(v: RoundView) -> list[dict]:
    left = [s for s in config.TROT_CUE_CLOCK_SEC if config.GAME_ROUND_TIME_SEC - s < v.end]
    return ladder("time_left", [(f"{s:g}", config.GAME_ROUND_TIME_SEC - s, {}) for s in sorted(left, reverse=True)])


def expected(fog, side_ct: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """(k,) the living CTs the Ts' fog puts in the regions `cols`: each CT's likelihood share there, summed."""
    b = fog.belief[:, side_ct, :]
    tot = b.sum(axis=2)
    share = np.divide(b[:, :, cols].sum(axis=2), tot, out=np.zeros_like(tot), where=tot > 0)
    return share.sum(axis=1)


def fog_cues(v: RoundView, fog, first: str, from_t: float) -> list[dict]:
    ct = np.array([s.startswith("CT") for s in fog.slots])
    groups = np.array([v.group(r) for r in fog.regions], dtype=object)
    on = fog.times >= from_t
    out = []
    here = expected(fog, ct, np.flatnonzero(groups == first))
    steps = [(f"{n}+", float(fog.times[on & (here >= n)][0]), {"expected": round(float(here[on & (here >= n)][0]), 2)})
             for n in (2, 3) if (on & (here >= n)).any()]
    out += ladder("fog_first", steps)
    other = [s for s in SITES if s != first][0]
    there = expected(fog, ct, np.flatnonzero(groups == other))
    steps = [(name, float(fog.times[on & (there <= lim)][0]), {"expected": round(float(there[on & (there <= lim)][0]), 2)})
             for name, lim in (("1 or fewer", 1.0), ("none", 0.5)) if (on & (there <= lim)).any()]
    return out + ladder("fog_other", steps)


def control_flips(rc, side: str, areas: list[str]) -> list[dict]:
    """The key `areas` changing hands between the sides in area control (src/data/control.py's labels, read as
    control_story's holders: T and T ground one holder, a contested or empty stretch none), from `side`'s view, the
    first time each: `ctl_lost` (from the side to the other) and `ctl_took` (from the other to the side), "any" then
    the area. `rc`: the round's RoundControl, None for none."""
    if rc is None:
        return []
    first: dict[tuple[str, str], float] = {}
    for a in areas:
        if a not in rc.regions:
            continue
        runs = [h for h in _holders(rc.label[:, rc.regions.index(a)], rc.times) if h["owner"] in SIDES]
        for prev, h in zip(runs, runs[1:]):
            if prev["owner"] != h["owner"]:
                first.setdefault(("ctl_lost" if prev["owner"] == side else "ctl_took", a), float(rc.times[h["a"]]))
    out = []
    for kind in ("ctl_lost", "ctl_took"):
        ts = {a: t for (k, a), t in first.items() if k == kind}
        if not ts:
            continue
        lead = min(ts, key=ts.get)
        out.append({**cue(kind, ANY, ts[lead], {"area": lead}), "perceived_by": side})
        out += [{**cue(kind, a, t, {}, f"{kind}:{ANY}", 1), "perceived_by": side} for a, t in sorted(ts.items())]
    return out
