"""What the CTs do, as it happens to the Ts: CT1 stack, CT2 rotation (ct_round's rotations: NavMesh travel distance),
CT3 forward. (CT4 T spots a CT is in senses.py, CT5 CT utility in utility.py.)"""
from __future__ import annotations

from collections import Counter

from src import config
from src.layer2_round.ct_round import read_ct, t_side
from src.layer2_round.tactical_map import SITES
from src.layer2_round.triggers.model import Trigger, spec_trigger
from src.layer2_round.triggers.view import RoundView


def stack_triggers(v: RoundView) -> list[Trigger]:
    """CT1: TRIGGER_CT_STACK_MIN or more living CTs in one site's group at TRIGGER_CT_STACK_SEC (CT spawn is A's)."""
    t = config.TRIGGER_CT_STACK_SEC
    if v.end <= t:
        return []
    count = Counter(v.group_at(p, t) for p in v.living("CT", t))
    return [spec_trigger("CT1", s, t, {"n": count[s]}) for s in SITES if count[s] >= config.TRIGGER_CT_STACK_MIN]


def rotation_triggers(v: RoundView) -> list[Trigger]:
    """CT2: every CT rotation (ct_round: travel distance to a site falls TACTICS_CT_ROTATE_U within
    TACTICS_CT_ROTATE_WINDOW_SEC while he was not in its area); variant "<area he left>><site>"."""
    if not v.ct.players:
        return []
    return [spec_trigger("CT2", f"{r.src}>{r.dst}", r.t, {"player": r.player}) for r in read_ct(v.r, v.geo, v.zones).rotations]


def forward_regions(v: RoundView) -> frozenset[str]:
    """CT3's regions by TRIGGER_CT_FORWARD_MODE (open question 4): both staging zones (ct_scout.beyond), without the
    map's CT spots (TRIGGER_CT_SPOTS), or the deep T side only (TRIGGER_CT_DEEP)."""
    z, name = v.zones, v.tmap.map_name
    staging = t_side(z) - z.entry[SITES[0]] - z.entry[SITES[1]]
    mode = config.TRIGGER_CT_FORWARD_MODE
    if mode == "deep":
        return frozenset(config.TRIGGER_CT_DEEP.get(name, ()))
    if mode == "no_ct_spots":
        return frozenset(staging - set(config.TRIGGER_CT_SPOTS.get(name, ())))
    return frozenset(staging)


def forward_triggers(v: RoundView) -> list[Trigger]:
    """CT3: each CT's first sample, alive, in a forward region before TRIGGER_CT_FORWARD_SEC; variant = its group."""
    fwd, ct, out = forward_regions(v), v.ct, []
    for p in ct.players:
        for i, t in enumerate(ct.times):
            if t >= min(config.TRIGGER_CT_FORWARD_SEC, v.end):
                break
            if ct.alive[p][i] and str(ct.regions[p][i]) in fwd:
                region = str(ct.regions[p][i])
                out.append(spec_trigger("CT3", v.group(region) or "", t, {"player": p, "region": region}))
                break
    return out


def ct_side_triggers(v: RoundView) -> list[Trigger]:
    return stack_triggers(v) + rotation_triggers(v) + forward_triggers(v)
