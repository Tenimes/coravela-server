"""The round history as indicators (designs/indicators_design.md, section 2): what the other team saw of the scouted
team's previous rounds in the same half, at every level of levels.py. All public before the round (t = -1). The
previous rounds' types and families are the ones formation matching computed over all the rounds: the other team
watched those rounds, so knowing them is fair.

  prev_type / prev_family / prev_plant        the round before: its formation type, family, plant site (A / B / no plant)
  prev2_type / prev2_family / prev2_plant     the same two rounds before
  prev_type_result                            the round before's setup and whether they won it
  family_repeat / plant_repeat                the round before had the same family (plant) as the one before it, or not
  family_gap / type_gap                       per family (type) played earlier this half but not the round before:
                                              rounds since they last played it, binned (INDICATOR_GAP_BINS: 2-3, 4+;
                                              "1" would repeat prev_family / prev_type). No "never this half": it holds
                                              in every round before the first use, so it was never that Y by
                                              construction and mechanically "predicted" the others (removed)
  prev_family_result                          the round before's family and whether they won it
  prev_pace                                   the round before set up fast (INDICATOR_FAST_SETUP_SEC) or normal
The refinement tree (each node a subset of its parent): the family -> its setup (formation_result.base_setup: the type
without its dead mark and version) -> the exact type (with players dead before the setup moment, or another version),
and the family -> the family with the result -> the setup with the result -> the exact type with the result.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from src import config
from src.layer3_reads.indicators.model import PRE_ROUND_T
from src.layer3_reads.playmatch.formation_result import base_setup

@dataclass
class Past:
    """Per round key: the round before in the same half (`prev`), its type name, family name, plant, result and
    whether it set up fast."""
    prev: dict[str, str | None]
    fine: dict[str, str | None]
    family: dict[str, str]
    plant: dict[str, str]
    won: dict[str, bool | None]
    fast: dict[str, bool] = field(default_factory=dict)


def chain(key: str, past: Past) -> list[str]:
    """The rounds before `key` in the same half that are read, latest first."""
    out, k = [], past.prev.get(key)
    while k is not None and k in past.family and k not in out:
        out.append(k)
        k = past.prev.get(k)
    return out


def gap_bin(n: int) -> str:
    """Rounds since: "1", "2-3", "4+" by INDICATOR_GAP_BINS."""
    edges = config.INDICATOR_GAP_BINS
    for lo, hi in zip(edges, edges[1:]):
        if lo <= n < hi:
            return str(lo) if hi == lo + 1 else f"{lo}-{hi - 1}"
    return f"{edges[-1]}+"


def _ind(ind_id: str, variant: str, rnd: str | None = None, parent: str | None = None, depth: int = 0) -> dict:
    """A pre-round indicator; `parent` its node in tree.py's refinement tree and its `depth` (module doc)."""
    out = {"id": ind_id, "variant": variant, "t": PRE_ROUND_T, "perceived_by": "public",
           "evidence": {"round": rnd} if rnd else {}}
    return out | ({"parent": parent, "depth": depth} if parent else {})


def _setups(ind_id: str, name: str, rnd: str, parent: str, depth: int, tail: str = "") -> list[dict]:
    """A type as its setup, then the exact type under it when they differ (`tail`: ", won" / ", lost")."""
    base = base_setup(name)
    out = [_ind(ind_id, base + tail, rnd, parent, depth)]
    if base != name:
        out.append(_ind(ind_id, name + tail, rnd, f"{ind_id}:{base}{tail}", depth + 1))
    return out


def _gaps(ind_id: str, names: list[str], before: list[str | None]) -> list[dict]:
    """Per name played earlier this half but not in the round before, the rounds since its last time (none for a
    name not played yet; "1" is the round before, which prev_family / prev_type already say)."""
    since = {}
    for i, b in enumerate(before):
        since.setdefault(b, i + 1)
    return [_ind(ind_id, f"{n} @ {gap_bin(since[n])}") for n in names if since.get(n, 1) > 1]


def history(key: str, past: Past, types: list[str], families: list[str]) -> list[dict]:
    """The history indicators of round `key` (module doc)."""
    back = chain(key, past)
    out = []
    for tag, k in zip(("prev", "prev2"), back[:2]):
        if past.fine.get(k):
            out += _setups(f"{tag}_type", past.fine[k], k, f"{tag}_family:{past.family[k]}", 1)
        out += [_ind(f"{tag}_family", past.family[k], k), _ind(f"{tag}_plant", past.plant[k], k)]
    if len(back) >= 2:
        k1, k2 = back[:2]
        out += [_ind("family_repeat", "same" if past.family[k1] == past.family[k2] else "different", k1),
                _ind("plant_repeat", "same" if past.plant[k1] == past.plant[k2] else "different", k1)]
    if back and past.won.get(back[0]) is not None:
        fam, res = past.family[back[0]], f", {'won' if past.won[back[0]] else 'lost'}"
        out.append(_ind("prev_family_result", fam + res, back[0], f"prev_family:{fam}", 1))
        if past.fine.get(back[0]):
            out += _setups("prev_type_result", past.fine[back[0]], back[0], f"prev_family_result:{fam}{res}", 2, res)
    if back and back[0] in past.fast:
        out.append(_ind("prev_pace", "fast" if past.fast[back[0]] else "normal", back[0]))
    out += _gaps("family_gap", families, [past.family[k] for k in back])
    out += _gaps("type_gap", types, [past.fine.get(k) for k in back])
    return out
