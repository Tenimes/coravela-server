"""The label set (designs/play_match_design.md, section 4b): matched openings the founder labels by eye on the review
page (Same play / Partly / Different), so the score, the rule and the thresholds are checked on his eye (fit.py).

v7: drawn from one side's team matches (anchored openings) at or above PLAYMATCH_PAIR_LIST_MIN_S, each either counted
(passing the rule, rules.py, at or above the page's cut) or not (under the cut, or ruled out), stratified around
the run's two thresholds: the PLAYMATCH_LABEL_TOP best counted (does the top hold?), PLAYMATCH_LABEL_NEAR around them
(half around c(n): a centre with one of its members, from the groups at the page's cut whose statistic lies closest to
their c(n), above it (plays) and under it (could be chance); half within PLAYMATCH_LABEL_NEAR_S of the page cut; in
each, above and below in equal numbers, the extra one above), PLAYMATCH_LABEL_BELOW the other not counted (what the cut
and the rule throw away) and PLAYMATCH_LABEL_LATE whose rounds part PLAYMATCH_LABEL_LATE_SEC or more apart on their
clocks (what the growing band lets through). A stratum short of matches is topped up at the end
from any match not drawn, so the set keeps its size. A pair of rounds is drawn once, a round in at most
PLAYMATCH_LABEL_ROUND_MAX pairs (one memorable round must not decide the fit). A fresh set (`exclude`): no pair of
rounds of earlier label files, and pairs whose rounds were not labelled before go first in every stratum.
Deterministic: the draw and the order shown (shuffled, so S cannot be read off the order) come from
PLAYMATCH_LABEL_SEED. Each entry carries its own occurrences (both from freeze end), so a capped page still plays it,
whether it is `counted` and the rule it `failed`."""
from __future__ import annotations

import hashlib
import json
import random
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from src import config
from src.layer3_reads.playmatch.rules import page_cut

Excluded = tuple[set[tuple[str, str]], set[str]]          # the pairs of rounds labelled before, and their rounds


def pair_key(a_key: str, b_key: str) -> str:
    """A matched opening's name across files: both rounds (v7: one match a pair, the opening)."""
    return f"{a_key}|{b_key}|open"


def excluded(paths: list[Path]) -> Excluded:
    """Every pair of rounds in the label files (the Label view's export: a list of entries with `a` / `b` keys,
    answered or not) and every round in them."""
    pairs: set[tuple[str, str]] = set()
    for path in paths:
        for e in json.loads(Path(path).read_text(encoding="utf-8")):
            a, b = e["a"]["key"], e["b"]["key"]
            pairs.add((min(a, b), max(a, b)))
    return pairs, {k for ab in pairs for k in ab}


Bar = list[tuple[bool, float, list[tuple[int, int]]]]   # per group: above c(n), |statistic - c(n)|, its centre pairs


def label_set(plays: list[dict], matches: list[dict], side: str, ruled: list[dict] = (),
              exclude: Excluded | None = None, bars: Bar = (), cut: float | None = None) -> dict:
    """{"id": a hash of the pairs (the page keeps answers under it), "seed", "cut", "excluded", "pairs": [{"pair",
    "stratum", "phase", "S", "shift", "counted", "failed", "a" / "b": {"key", "start", "end"}, "text"}]} in the order
    shown. `matches`: the listed matches (passing the rule); `ruled`: the matches the rule ruled out, each with its
    `failed`; `bars`: the groups at the page's cut, each as (above its c(n), how far its statistic is from it, its
    (centre, member) pairs of rounds); `cut`: the page's cut (the result's, result.best_cut), None: the side's
    PLAYMATCH_PAGE_MIN_S_<side>."""
    rng = random.Random(config.PLAYMATCH_LABEL_SEED)
    cut, near = page_cut(side) if cut is None else cut, config.PLAYMATCH_LABEL_NEAR_S
    old_pairs, old_rounds = exclude or (set(), set())
    names = lambda q: (plays[q["a"]]["key"], plays[q["b"]]["key"])
    cands = [q | {"counted": q["S"] >= cut - 1e-9, "failed": []} for q in matches] + \
            [q | {"counted": False} for q in ruled]
    cands = [q for q in cands if tuple(sorted(names(q))) not in old_pairs]
    order = sorted(cands, key=lambda q: (-q["S"], q["a"], q["b"]))
    rounds: Counter = Counter()
    pairs: set[tuple[int, int]] = set()
    picked: list[tuple[str, dict]] = []
    half = config.PLAYMATCH_LABEL_NEAR // 2
    by_pair = {(min(q["a"], q["b"]), max(q["a"], q["b"])): q for q in cands}
    for above, n in ((True, half - half // 2), (False, half // 2)):        # around c(n): closest to the bar first
        pool = [by_pair[(min(a, b), max(a, b))] for up, _, ab in sorted(bars, key=lambda g: g[1]) if up == above
                for a, b in ab if (min(a, b), max(a, b)) in by_pair]
        pool.sort(key=lambda q: any(k in old_rounds for k in names(q)))
        picked += [("near c(n)", q) for q in _take(pool, n, rounds, pairs)]
    for name, n, ok, draw in _strata(cut, near):
        pool = [q for q in order if ok(q)]
        if draw:
            rng.shuffle(pool)
        pool.sort(key=lambda q: any(k in old_rounds for k in names(q)))       # stable: fresh rounds first
        picked += [(name, q) for q in _take(pool, n, rounds, pairs)]
    want = config.PLAYMATCH_LABEL_TOP + config.PLAYMATCH_LABEL_NEAR + config.PLAYMATCH_LABEL_BELOW + config.PLAYMATCH_LABEL_LATE
    rest = order[:]
    rng.shuffle(rest)
    picked += [("other", q) for q in _take(rest, want - len(picked), rounds, pairs)]
    rng.shuffle(picked)
    entries = [_entry(name, q, plays) for name, q in picked]
    ident = hashlib.sha1(json.dumps([[e["pair"], e["a"], e["b"]] for e in entries]).encode()).hexdigest()[:10]
    return {"id": ident, "seed": config.PLAYMATCH_LABEL_SEED, "cut": cut, "excluded": len(old_pairs), "pairs": entries}


def _strata(cut: float, near: float) -> list[tuple[str, int, Callable[[dict], bool], bool]]:
    """(name, how many, which matches, drawn at random (else best first)) per stratum after the c(n) one, in drawing
    order."""
    half = config.PLAYMATCH_LABEL_NEAR // 2
    rest = config.PLAYMATCH_LABEL_NEAR - half
    return [("top", config.PLAYMATCH_LABEL_TOP, lambda q: q["counted"], False),
            ("near cut", rest - rest // 2, lambda q: q["counted"] and q["S"] <= cut + near, True),
            ("near cut", rest // 2, lambda q: not q["counted"] and abs(q["S"] - cut) <= near, True),
            ("below", config.PLAYMATCH_LABEL_BELOW, lambda q: not q["counted"] and abs(q["S"] - cut) > near, True),
            ("late", config.PLAYMATCH_LABEL_LATE,
             lambda q: abs(q["seg"][3] - q["seg"][1]) >= config.PLAYMATCH_LABEL_LATE_SEC, True)]


def _take(pool: list[dict], n: int, rounds: Counter, pairs: set) -> list[dict]:
    """Up to n of `pool` in its order, skipping a pair of rounds already drawn and a round already in
    PLAYMATCH_LABEL_ROUND_MAX pairs; `rounds` and `pairs` are updated."""
    out = []
    for q in pool:
        if len(out) >= n:
            break
        ab = (min(q["a"], q["b"]), max(q["a"], q["b"]))
        if ab in pairs or max(rounds[q["a"]], rounds[q["b"]]) >= config.PLAYMATCH_LABEL_ROUND_MAX:
            continue
        pairs.add(ab)
        rounds.update((q["a"], q["b"]))
        out.append(q)
    return out


def _entry(stratum: str, q: dict, plays: list[dict]) -> dict:
    a, b = plays[q["a"]]["key"], plays[q["b"]]["key"]
    seg = q["seg"]
    return {"pair": pair_key(a, b), "stratum": stratum, "phase": q["phase"], "S": q["S"], "shift": q["shift"],
            "counted": q["counted"], "failed": q["failed"],
            "a": {"key": a, "start": seg[0], "end": seg[1]},
            "b": {"key": b, "start": seg[2], "end": seg[3]}, "text": q.get("text") or ""}
