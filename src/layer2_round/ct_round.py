"""The CT side of a round (design C): where each CT settled, the setup, rotations, anti-eco pushes and retakes.

Read from TRound.ct (the CT players' tracks). Primitives:
  * settle: per CT, the first stretch of CT_SETTLE_SEC within CT_SETTLE_RADIUS_U of one point after leaving
    CT spawn and before his first contact; an earlier trip onto the T side and back is a peek. "T side" here
    is the staging zones and T entrances, without mid: the design's t_side includes mid, but on Ancient the
    CTs' normal mid spot (Connector) made every walk to position a "peek";
  * hold: per CT, the spot he took (first stop after leaving spawn, contact or not; layer 3's CT setups read it);
  * setup: the CTs per area (A - Mid - B, the region editor's flags) when the last CT settled, "2-1-2";
    unknown unless every CT is alive then (every region falls in one of the three areas, CT spawn in A);
  * rotation: a CT whose travel distance to a site falls CT_ROTATE_U within CT_ROTATE_WINDOW_SEC while he
    was not in that site's area;
  * anti-eco push: CT_PUSH_MIN CTs settle or peek on the T side while the Ts are on an eco or force buy;
  * retake: after the plant, the CTs who were neither on the site nor in its doors at the plant ("outside"), when
    the first of them stepped on the site, how many came, the region each came from, and how it ended.
All CT constants are fixed a priori: the design budgets no CT labels.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from src import config
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import TRound
from src.layer2_round.tactical_map import SITES


@dataclass
class Settle:
    player: str
    t0: float
    region: str
    area: str                              # "A", "B" or "Mid"


@dataclass
class Rotation:
    player: str
    t: float
    src: str                               # area he left
    dst: str                               # site he went to


@dataclass
class CTReading:
    settles: list[Settle] = field(default_factory=list)
    peeks: list[tuple[str, str, float, float]] = field(default_factory=list)   # (player, region, t0, t1)
    setup: str | None = None               # "A-Mid-B" counts
    rotations: list[Rotation] = field(default_factory=list)
    push: bool = False                     # anti-eco push
    retake: dict | None = None             # {site, t, n, saved, defused}


def read_ct(r: TRound, geo: Geometry, z) -> CTReading:
    """`z`: the map's site zones (the round's timeline holds them)."""
    ct = r.ct
    out = CTReading()
    if ct is None or not ct.players:
        return out
    for p in ct.players:
        settle, peeks = _settle(ct, p, geo, z)
        out.peeks += peeks
        if settle is not None:
            out.settles.append(settle)
    out.setup = _setup(ct, out.settles, geo)
    out.rotations = _rotations(ct, out.settles, geo)
    on_t_side = {s.player for s in out.settles if s.region in t_side(z)} | {p for p, *_ in out.peeks}
    out.push = r.round_type_t in ("eco", "force") and len(on_t_side) >= config.TACTICS_CT_PUSH_MIN
    out.retake = _retake(r, z)
    return out


def t_side(z) -> frozenset[str]:
    """The T side proper: both staging zones and both T entrances (mid excluded, module doc)."""
    return z.t_side - z.mid


def area(geo: Geometry, region: str) -> str:
    group = geo.tmap.group_of(region)
    return group if group in SITES else "Mid"


def ct_routes(tmap, z) -> list[str]:
    """The CT side's own "entrances", from the connections graph: every region on a shortest way (in hops) from CT
    spawn to either site, between the two sites (the rotations) and from CT spawn to each T entrance (the ways a
    forward CT goes), plus the sites, the T entrances and the staging ground beyond them (where a forward CT stands).
    Only T spawn's own ground stays out. In the map's region order."""
    def dist(a: set[str], b: set[str]) -> dict[str, int]:
        return {r: min((tmap.hop(r, x) for x in a), default=10 ** 6) + min((tmap.hop(r, y) for y in b), default=10 ** 6)
                for r in tmap.names}
    sites = {s: set(z.site[s]) for s in SITES}
    ends = [(set(z.spawn_ct), sites[s]) for s in SITES] + [(sites["A"], sites["B"])]
    ends += [(set(z.spawn_ct), {e}) for s in SITES for e in sorted(z.entry[s])]
    keep = set().union(*sites.values(), *z.entry.values(), *z.stage.values())
    for a, b in ends:
        through = dist(a, b)
        keep |= {r for r, d in through.items() if d == min(through.values())}
    return [r for r in tmap.names if r in keep and r not in z.spawn_t]


def _settle(ct: TRound, p: str, geo: Geometry, z) -> tuple[Settle | None, list[tuple[str, str, float, float]]]:
    regions = ct.regions[p]
    left = np.flatnonzero(ct.alive[p] & ~np.isin(regions, list(z.spawn_ct)))
    if not len(left):
        return None, []
    end = ct.sample(ct.first_contact.get(p, ct.end_t))
    stop = _first_stop(ct, p, int(left[0]), end, config.TACTICS_CT_SETTLE_RADIUS_U, config.TACTICS_CT_SETTLE_SEC)
    if stop is not None:
        i = stop[0]
        return Settle(p, float(ct.times[i]), str(regions[i]), area(geo, str(regions[i]))), _peeks(ct, p, z, int(left[0]), i)
    return None, _peeks(ct, p, z, int(left[0]), end)


def _first_stop(ct: TRound, p: str, a: int, end: int, radius: float, need: float) -> tuple[int, int] | None:
    """(first, last sample) of his first stretch in [a, end] alive within `radius` of its first point for `need` s."""
    alive, xy = ct.alive[p], ct.pos[p][:, :2]
    for i in range(a, end + 1):
        if not alive[i] or not np.isfinite(xy[i]).all():
            continue
        j = i
        while j + 1 <= end and alive[j + 1] and np.hypot(*(xy[j + 1] - xy[i])) <= radius:
            j += 1
        if ct.times[j] - ct.times[i] >= need:
            return i, j
    return None


def hold(ct: TRound, p: str, z) -> tuple[float, str] | None:
    """(when, region) of the spot a CT took: his first stop of CT_SETUP_HOLD_SEC within CT_SETUP_HOLD_RADIUS_U after
    leaving CT spawn, before CT_SETUP_HOLD_MAX_SEC. Unlike the settle above, contact does not end the search (an
    early grenade's damage left a third of the settles empty; a CT hurt by a molotov still holds his spot), and the
    radius is wider (a CT holding an angle swings across it). A CT who died before stopping held where he died, unless
    that was CT spawn; None when he never left spawn or kept walking."""
    left = np.flatnonzero(ct.alive[p] & ~np.isin(ct.regions[p], list(z.spawn_ct)))
    if len(left):
        end = min(ct.sample(config.CT_SETUP_HOLD_MAX_SEC), len(ct.times) - 1)
        stop = _first_stop(ct, p, int(left[0]), end, config.CT_SETUP_HOLD_RADIUS_U, config.CT_SETUP_HOLD_SEC)
        if stop is not None:       # the region he spent the stop in: its first sample can be the last step of the walk
            i, j = stop
            return float(ct.times[i]), Counter(str(x) for x in ct.regions[p][i:j + 1]).most_common(1)[0][0]
    death = next((d for d in ct.deaths if d.player == p), None)
    if death is not None and death.t <= config.CT_SETUP_HOLD_MAX_SEC and death.region not in z.spawn_ct:
        return float(death.t), death.region
    return None


def _peeks(ct: TRound, p: str, z, a: int, b: int) -> list[tuple[str, str, float, float]]:
    """Trips onto the T side between leaving spawn (a) and settling (b) that came back."""
    on = np.isin(ct.regions[p][a:b + 1], list(t_side(z))) & ct.alive[p][a:b + 1]
    out, i = [], 0
    while i < len(on):
        if on[i]:
            j = i
            while j + 1 < len(on) and on[j + 1]:
                j += 1
            if a + j < b:                          # came back before settling
                out.append((p, str(ct.regions[p][a + i]), float(ct.times[a + i]), float(ct.times[a + j])))
            i = j + 1
        else:
            i += 1
    return out


def _setup(ct: TRound, settles: list[Settle], geo: Geometry) -> str | None:
    if not settles:
        return None
    i = ct.sample(max(s.t0 for s in settles))
    count = Counter(area(geo, str(ct.regions[p][i])) for p in ct.players if ct.alive[p][i])
    placed = count["A"] + count["Mid"] + count["B"]
    if placed < len(ct.players):        # a CT dead before the last settled: "3-0-0" would read as a setup choice
        return None
    return f"{count['A']}-{count['Mid']}-{count['B']}"


def _rotations(ct: TRound, settles: list[Settle], geo: Geometry) -> list[Rotation]:
    w = ct.sample(config.TACTICS_CT_ROTATE_WINDOW_SEC) - ct.sample(0.0)
    out = []
    for s in settles:
        k = ct.sample(s.t0)
        for site in SITES:
            d = ct.navd[s.player][site]
            for i in range(k + w, len(ct.times)):
                was = area(geo, str(ct.regions[s.player][i - w]))
                if (ct.alive[s.player][i] and was != site and np.isfinite(d[i]) and np.isfinite(d[i - w])
                        and d[i - w] - d[i] >= config.TACTICS_CT_ROTATE_U):
                    out.append(Rotation(s.player, float(ct.times[i]), was, site))
                    break
    return sorted(out, key=lambda x: x.t)


def rotation_route(ct: TRound, rot: Rotation, geo: Geometry) -> tuple[list[str], float | None]:
    """The regions a rotating CT passed, from where he stood at the start of the rotation window to his first
    sample in the site's area (CT spawn counts as A, like everywhere in the CT reading), with loops erased (Cave >
    B Backside > Cave is Cave: a peek before leaving is not the way he went), and the seconds from leaving the
    first region for good to arriving; (the regions so far, None) when he died or the round ended first."""
    i0 = ct.sample(rot.t - config.TACTICS_CT_ROTATE_WINDOW_SEC)
    path: list[tuple[str, float]] = []                     # (region, when he entered it)
    for i in range(i0, len(ct.times)):
        if not ct.alive[rot.player][i]:
            return [r for r, _ in path], None
        reg, t = str(ct.regions[rot.player][i]), float(ct.times[i])
        if reg in ("", "None", "nan") or (path and reg == path[-1][0]):
            continue
        seen = [r for r, _ in path]
        path = path[:seen.index(reg) + 1] if reg in seen else path + [(reg, t)]
        if area(geo, reg) == rot.dst:
            return [r for r, _ in path], t - path[1][1] if len(path) > 1 else 0.0
    return [r for r, _ in path], None


def _retake(r: TRound, z) -> dict | None:
    if r.plant is None or r.plant[1] not in SITES:
        return None
    ct, site = r.ct, r.plant[1]
    plant_t = r.plant[0]
    look = ct.sample(plant_t)
    near = z.site[site] | z.door[site]
    # a CT already on the site or in its doors at the plant is holding it, not retaking it
    outside = [p for p in ct.players if ct.alive[p][look] and str(ct.regions[p][look]) not in near]
    entered, doors = {}, {}
    for p in outside:
        on = np.flatnonzero(np.isin(ct.regions[p], list(z.site[site])) & ct.alive[p])
        on = on[ct.times[on] > plant_t]
        if len(on):
            i = int(on[0])
            entered[p], doors[p] = float(ct.times[i]), str(ct.regions[p][max(i - 1, 0)])
    saved = sum(1 for p in outside if p not in entered and ct.alive[p][-1])
    return {"site": site, "t": min(entered.values()) if entered else None, "n": len(entered), "saved": saved,
            "defused": r.end_reason == "bomb_defused", "doors": doors, "outside": outside, "entered": entered}


def ct_line(c: CTReading, who, clock) -> str:
    """One plain line for the CT side; `who` names a player, `clock` prints a time."""
    if not c.settles and c.retake is None:
        return ""
    parts = []
    if c.setup:
        parts.append(f"CT setup {c.setup} (A-Mid-B)" + (", anti-eco push" if c.push else ""))
    if c.peeks:
        parts.append("peeks: " + ", ".join(f"{who(p)} {reg} {clock(t0)}" for p, reg, t0, _ in c.peeks[:3]))
    if c.rotations:
        parts.append("rotations: " + ", ".join(f"{who(x.player)} {x.src} to {x.dst} {clock(x.t)}" for x in c.rotations[:4]))
    if c.retake:
        rt = c.retake
        came = f"retake {rt['site']} {clock(rt['t'])} ({rt['n']})" if rt["t"] is not None else f"no retake of {rt['site']}"
        parts.append(came + (", defused" if rt["defused"] else "") + (f", saved {rt['saved']}" if rt["saved"] else ""))
    return "; ".join(parts) + "."
