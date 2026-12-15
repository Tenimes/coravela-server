"""How a team plays for map control, across its demos (area control of every round, src/data/control.py).

  taken     on their T rounds, per key area (control.key_areas): in how many rounds they held it (a T label lasting
            CONTROL_CHANGE_MIN_SEC or more) and when they first did (median, seconds after freeze end); held at
            CONTROL_SCOUT_AT_SEC, as a share of rounds
  kept      on their CT rounds, per key area: held by them at CONTROL_SCOUT_AT_SEC, and when the T side first took it
  versus    per area and side, held at CONTROL_SCOUT_AT_SEC by them against by the other teams in the same matches
            (stratified per match, BH over areas and sides): a map makes some areas everybody's (on Ancient nearly every
            CT gives up A Main and Ramp early), only a difference is theirs
  tells     on their bought T rounds not yet hit by CONTROL_SCOUT_AT_SEC: does holding an area then change where they
            hit (A / B) and whether they win? Every area and outcome is tried, the stratified test per match (deductions.compare),
            Benjamini-Hochberg over all of them; only those that pass get a level.
Only rounds whose control is computed count (a demo without the map's mesh adds none).
"""
from __future__ import annotations

import statistics

import numpy as np

from src import config
from src.data.control import RoundControl, demo_control
from src.layer2_round.control_story import key_areas
from src.layer3_reads.deductions import compare
from src.layer2_round.model import BOUGHT, TRound
from src.layer2_round.stats import benjamini_hochberg
from src.layer3_reads.strats import Attempt
from src.layer2_round.tactical_map import load_tactical_map

_SIDE = {"T": ("T", "T ground"), "CT": ("CT", "CT ground")}


def control_by_key(bundles: list) -> dict[str, RoundControl]:
    """'demo stem:round' (the TRound keys, which number rounds from 1 like the game) -> that round's control."""
    return {f"{b.demo_path.stem}:{r + 1}": rc for b in bundles for r, rc in demo_control(b).items()}


def _held(rc: RoundControl, area: str, side: str) -> np.ndarray:
    col = rc.regions.index(area)
    codes = [config.CONTROL_LABELS.index(n) for n in _SIDE[side]]
    return np.isin(rc.label[:, col], codes)


def _first_take(rc: RoundControl, area: str, side: str) -> float | None:
    """Round second the side first holds the area (its label, not ground) for CONTROL_CHANGE_MIN_SEC."""
    col = rc.regions.index(area)
    mine = rc.label[:, col] == config.CONTROL_LABELS.index(side)
    start = None
    for i, on in enumerate(mine):
        if on and start is None:
            start = i
        elif not on:
            start = None
        if start is not None and rc.times[i] - rc.times[start] >= config.CONTROL_CHANGE_MIN_SEC:
            return float(rc.times[start])
    return None


def _at(rc: RoundControl, area: str, side: str) -> bool | None:
    """Held (label or ground) by `side` at CONTROL_SCOUT_AT_SEC; None when the round is over by then."""
    if not len(rc.times) or rc.times[-1] < config.CONTROL_SCOUT_AT_SEC:
        return None
    i = int(np.searchsorted(rc.times, config.CONTROL_SCOUT_AT_SEC, side="right") - 1)
    return bool(_held(rc, area, side)[max(i, 0)])


def _per_area(rounds: list[TRound], ctl: dict[str, RoundControl], areas: list[str], side: str, taker: str) -> list[dict]:
    """Per area: rounds with control, rounds `taker` took it, the median time it did, rounds `side` held it at the
    reference time."""
    out = []
    for a in areas:
        rcs = [ctl[r.key] for r in rounds if r.key in ctl]
        takes = [t for t in (_first_take(rc, a, taker) for rc in rcs) if t is not None]
        at = [x for x in (_at(rc, a, side) for rc in rcs) if x is not None]
        out.append({"area": a, "rounds": len(rcs), "taken": len(takes),
                    "taken_t": round(statistics.median(takes), 1) if takes else None,
                    "held_at": sum(at), "of": len(at)})
    return out


def _tells(rounds: list[TRound], ctl: dict[str, RoundControl], areas: list[str], attempts: list[Attempt]) -> list[dict]:
    """Holding each area at the reference time against not: site B, site A, won; tested and corrected together."""
    att = {a.key: a for a in attempts}
    # only rounds still undecided at the moment: a commit (or a hit) already under way is no tell of itself
    def open_(a: Attempt | None) -> bool:
        t = None if a is None else (a.commit_t if a.commit_t is not None else a.hit_t)
        return t is None or t > config.CONTROL_SCOUT_AT_SEC
    mine = [r for r in rounds if r.round_type_t in BOUGHT and r.key in ctl and r.won is not None and open_(att.get(r.key))]
    outcomes = {"B": lambda r, a: a is not None and a.site == "B", "A": lambda r, a: a is not None and a.site == "A",
                "won": lambda r, a: bool(r.won)}
    tried = []
    for area in areas:
        held = {r.key: _at(ctl[r.key], area, "T") for r in mine}
        rows_of = [r for r in mine if held[r.key] is not None]
        for name, out in outcomes.items():
            d = compare("control", "T", area, f"{area} held at the reference time",
                         [(r.key, held[r.key], out(r, att.get(r.key))) for r in rows_of], name)
            if d is not None:
                tried.append({"area": area, "outcome": name, "k1": d.k1, "n1": d.n1, "k0": d.k0, "n0": d.n0,
                              "p": d.p, "keys": d.keys[:config.TACTICS_BRIEF_RULES["keys_max"]], "level": ""})
    ps = [t["p"] for t in tried]
    read, lean = benjamini_hochberg(ps, config.TACTICS_DEDUCE_Q), benjamini_hochberg(ps, config.TACTICS_DEDUCE_LEAN_Q)
    for i, t in enumerate(tried):
        t["level"] = "read" if i in read else "lean" if i in lean else ""
        t["p"] = round(t["p"], 3)       # rounded for the page only after the correction
    return tried


def _versus(rounds: list[TRound], ct_rounds: list[TRound], ctl: dict[str, RoundControl], areas: list[str]) -> list[dict]:
    """Per area and side: held at the scouting moment by them against by the other teams of the same matches (their
    T rounds are the others' CT rounds and back). The stratified test per match, Benjamini-Hochberg over every area
    and side: a map makes some areas everybody's, only a difference from the other teams is theirs."""
    tried = []
    for side, mine, theirs in (("T", rounds, ct_rounds), ("CT", ct_rounds, rounds)):
        for area in areas:
            rows = [(r.key, is_mine, held) for group, is_mine in ((mine, True), (theirs, False)) for r in group
                    if r.key in ctl for held in [_at(ctl[r.key], area, side)] if held is not None]
            d = compare("control", side, area, "them, not the other team", rows, f"{area} held")
            if d is not None:
                tried.append({"area": area, "side": side, "k1": d.k1, "n1": d.n1, "k0": d.k0, "n0": d.n0, "p": d.p, "level": ""})
    ps = [t["p"] for t in tried]
    read, lean = benjamini_hochberg(ps, config.TACTICS_DEDUCE_Q), benjamini_hochberg(ps, config.TACTICS_DEDUCE_LEAN_Q)
    for i, t in enumerate(tried):
        t["level"] = "read" if i in read else "lean" if i in lean else ""
        t["p"] = round(t["p"], 3)
    return tried


def control_scout(bundles: list, rounds: list[TRound], ct_rounds: list[TRound], attempts: list[Attempt],
                  map_name: str) -> dict:
    """The page's Map control section: their T side (what they take, when), their CT side (what they keep), tells."""
    ctl = control_by_key(bundles)
    areas = key_areas(map_name)
    if not ctl or not areas:
        return {}
    tmap = load_tactical_map(map_name)
    entries = [n for regs in tmap.entries.values() for n in regs]
    # contested ground: mid and the entrances, not the T side's own back yard
    contested = [a for a in areas if a in entries or tmap.flags[a].mid]
    return {"at": config.CONTROL_SCOUT_AT_SEC, "min_sec": config.CONTROL_CHANGE_MIN_SEC, "entries": entries,
            "contested": contested, "versus": _versus(rounds, ct_rounds, ctl, areas), "T": _per_area(rounds, ctl, areas, "T", "T"),
            "CT": _per_area(ct_rounds, ctl, areas, "CT", "T"), "tells": _tells(rounds, ctl, areas, attempts)}
