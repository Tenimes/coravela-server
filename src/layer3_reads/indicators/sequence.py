"""The luck check of the round-history signs (designs/indicators_design.md, section 4): a sign read from the ORDER of
the rounds (the round before, two rounds before, same as the one before, rounds since a family or type) is checked
against the same rounds in a random order. Each shuffle permutes the team's rounds within each half (a run of
consecutive rounds, `history.chain`'s links), every round keeping its own Y, facts and result; the sequence signs are
then read again from the new order (history.py and public.previous, through tree.expand like the real ones). So a
sequence sign must beat random ordering, not only a random Y: Fisher's test assumes the rounds independent, and a
sign such as "they have not played B yet this half" is not."""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from src import config
from src.layer3_reads.indicators.history import Past, history
from src.layer3_reads.indicators.public import previous
from src.layer3_reads.indicators.tree import expand

SEQUENCE_IDS = frozenset({
    "prev_type", "prev2_type", "prev_family", "prev2_family", "prev_plant", "prev2_plant", "family_repeat",
    "plant_repeat", "family_gap", "type_gap", "prev_family_result", "prev_type_result", "prev_pace",
    "prev_result", "prev_outcome", "prev_site", "prev_fight", "prev_eco", "prev_saved", "prev_first_death"})


def is_sequence(key: str) -> bool:
    """An indicator key ("id:variant") read from the order of the rounds."""
    return key.split(":", 1)[0] in SEQUENCE_IDS


def halves(keys: list[str], prev: dict[str, str | None]) -> list[list[int]]:
    """The rounds (indices into `keys`) as runs of consecutive rounds in order, each run one half (or the part of it
    the demo kept)."""
    at = {k: i for i, k in enumerate(keys)}
    nxt = {prev[k]: k for k in keys if prev.get(k) in at}
    out = []
    for k in keys:
        if prev.get(k) in at:
            continue
        run = [at[k]]
        while keys[run[-1]] in nxt:
            run.append(at[nxt[keys[run[-1]]]])
        out.append(run)
    return out


def read(keys: list[str], past: Past, facts: list[dict], types: list[str], families: list[str]) -> list[set[str]]:
    """Each round's sequence keys under `past.prev` (the real order or a shuffled one)."""
    at = {k: i for i, k in enumerate(keys)}
    out = []
    for k in keys:
        p = past.prev.get(k)
        made = history(k, past, types, families) + [x.as_dict() for x in previous(facts[at[p]] if p in at else None)]
        out.append({f"{x['id']}:{x['variant']}" for x in expand(made) if x["id"] in SEQUENCE_IDS})
    return out


def shuffles(keys: list[str], past: Past, facts: list[dict], types: list[str], families: list[str]
             ) -> list[list[set[str]]]:
    """INDICATOR_ORDER_RUNS shuffles (seeded): each round's sequence keys with the rounds of each half in a random
    order."""
    rng = np.random.default_rng(config.INDICATOR_NULL_SEED)
    runs = halves(keys, past.prev)
    out = []
    for _ in range(max(1, int(config.INDICATOR_ORDER_RUNS))):
        prev = dict(past.prev)
        for run in runs:
            order = [keys[i] for i in rng.permutation(run)]
            prev |= {k: (order[j - 1] if j else None) for j, k in enumerate(order)}
        out.append(read(keys, replace(past, prev=prev), facts, types, families))
    return out
