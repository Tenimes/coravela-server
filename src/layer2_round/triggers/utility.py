"""Utility triggers: U1 site call, U2 execute burst, U3 CT blinded, U4 utility lull, U5 other-site call, U6 Mid
smoke (an anchor), CT5 CT utility. A grenade's time is when the other side first knows of it (Nade.t_known, rule R5),
its place the group where it went off."""
from __future__ import annotations

from src import config
from src.layer2_round.tactical_map import SITES
from src.layer2_round.triggers.model import Nade, Trigger, spec_trigger
from src.layer2_round.triggers.view import RoundView, windows


def _detail(n: Nade) -> dict:
    return {"kind": n.kind, "region": n.region, "thrower": n.thrower, "t_land": round(n.t_land, 3), "how": n.how}


def _nades(v: RoundView, side: str, kinds: tuple | None = None) -> list[Nade]:
    return sorted((n for n in v.x.nades if n.side == side and (kinds is None or n.kind in kinds)),
                  key=lambda n: n.t_known)


def site_calls(v: RoundView, staples: frozenset = frozenset()) -> list[tuple[str, Nade]]:
    """(site, grenade) for every T smoke or molotov going off on a site or one of its CT entrances, staples left out
    (`staples`: (thrower, throw t rounded to 0.01 s) of the staple throws)."""
    z = v.zones
    out = []
    for n in _nades(v, "T", config.TRIGGER_SITE_CALL_KINDS):
        if (n.thrower, round(n.t_throw, 2)) in staples:
            continue
        site = next((s for s in SITES if n.region in z.site[s] | z.ct_entry[s]), None)
        if site is not None:
            out.append((site, n))
    return out


def site_call_triggers(v: RoundView, staples: frozenset = frozenset()) -> list[Trigger]:
    """U1: the first call per site. U5: the first call at the other site after the round's first call."""
    calls = site_calls(v, staples)
    out = []
    for s in SITES:
        first = next((n for site, n in calls if site == s), None)
        if first is not None:
            out.append(spec_trigger("U1", s, first.t_known, _detail(first)))
    if calls:
        other = next(((site, n) for site, n in calls if site != calls[0][0]), None)
        if other is not None:
            out.append(spec_trigger("U5", other[0], other[1].t_known, {**_detail(other[1]), "after": calls[0][0]}))
    return out


def burst_triggers(v: RoundView) -> list[Trigger]:
    """U2: TRIGGER_BURST_MIN T grenades going off in one group within TRIGGER_BURST_SEC; t = the last of them."""
    by_group: dict[str, list[tuple[float, str]]] = {}
    for i, n in enumerate(_nades(v, "T", config.TRIGGER_BURST_KINDS)):
        g = v.group(n.region)
        if g is not None:
            by_group.setdefault(g, []).append((n.t_known, str(i)))
    out = []
    for g, events in by_group.items():
        for t, members in windows(events, config.TRIGGER_BURST_MIN, config.TRIGGER_BURST_SEC):
            out.append(spec_trigger("U2", g, t, {"n": len(members), "t_first": members[0][0]}))
    return out


def blind_triggers(v: RoundView) -> list[Trigger]:
    """U3: a T flash blinds a CT for TRIGGER_BLIND_MIN_SEC or more, by the CT's group (every one)."""
    out = []
    for b in v.r.blinds:
        g = v.group_at(b.victim, b.t)
        if b.dur >= config.TRIGGER_BLIND_MIN_SEC and v.sides.get(b.victim) == "CT" and g is not None:
            out.append(spec_trigger("U3", g, b.t, {"victim": b.victim, "thrower": b.thrower, "dur": b.dur}))
    return out


def lull_triggers(v: RoundView) -> list[Trigger]:
    """U4: TRIGGER_LULL_SEC without a T grenade after one, while the round goes on; t = that grenade + the lull."""
    times = [n.t_known for n in _nades(v, "T")]
    out = []
    for a, b in zip(times, times[1:] + [v.end]):
        quiet = a + config.TRIGGER_LULL_SEC
        if b > quiet and quiet < v.end:
            out.append(spec_trigger("U4", "", quiet, {"last": round(a, 3)}))
    return out


def mid_smoke_triggers(v: RoundView) -> list[Trigger]:
    """U6: the first T smoke going off in Mid (an anchor: 86 % of FUT's rounds)."""
    n = next((n for n in _nades(v, "T", (config.TRIGGER_MID_SMOKE_KIND,)) if v.group(n.region) == "Mid"), None)
    return [] if n is None else [spec_trigger("U6", "Mid", n.t_known, _detail(n))]


def ct_utility_triggers(v: RoundView) -> list[Trigger]:
    """CT5: every CT grenade (TRIGGER_BURST_KINDS) going off, by group, when the Ts first know of it."""
    out = []
    for n in _nades(v, "CT", config.TRIGGER_BURST_KINDS):
        g = v.group(n.region)
        if g is not None:
            out.append(spec_trigger("CT5", g, n.t_known, _detail(n)))
    return out


def utility_triggers(v: RoundView, staples: frozenset = frozenset()) -> list[Trigger]:
    return (site_call_triggers(v, staples) + burst_triggers(v) + blind_triggers(v) + lull_triggers(v)
            + mid_smoke_triggers(v) + ct_utility_triggers(v))
