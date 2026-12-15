"""Held out by match (designs/indicators_design.md, section 4): the matches are the sample, so every claim is checked
on a match that had no say in it.

  `consistency`  per row, straight from the counts: the matches where X occurred (`ho_m`) and, of those, the matches
                 where the play then came more often than its normal rate in the OTHER matches (`ho_up`): "held up in
                 3 of the 4 matches where it was heard". A badge input (trust.py).
  `folds`        leave one match out: the whole search (counts, luck check, BH, score, badge) again on the other
                 matches, nothing refitted (the plays and the signs stay as formation matching and the extraction
                 made them), then each of its rows counted on the match left out.
  `per_row`      per row of the full search: in how many of the matches with X the row kept a badge without that
                 match (`ho_keep`) and what those matches then showed (`ho_k` of `ho_n`): a row that needs one match
                 to exist loses that match's rounds here.
  `by_match`     per row, per match with X: that match's rounds with X and Y / with X, the rate the other matches
                 predicted for it (their p_hat), the badge the fold without it gave the row, and what it showed (a hit,
                 mixed or a miss: `outcome`); the page's stability dots. The matches whose fold lost the badge are what
                 the row leans on (`leans_on`). Packed as 6 characters a match (`pack`, `unpack`): with the players'
                 levels there are tens of thousands of rows, as lists they would grow the result by half.
  `calibration`  per badge, over every fold: what the rows claimed on nine matches (P(Y | X), and the shrunk p_hat)
                 against what the tenth showed, and the play's normal rate.

A row's own held-out count is not a new estimate of P(Y | X): summed over the matches it is k of n_X again. What it
adds is the selection: only the folds that would have shown the row count."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from src import config
from src.layer3_reads.indicators.search import OrderNull, Rounds, search
from src.workers import run_map, shared, step_workers


@dataclass
class Fold:
    """One match left out: `rows` (x key, y) -> the row of the search on the other matches, with `t_n` / `t_k` (the
    left-out match's rounds with X / with X and Y)."""
    match: str
    rows: dict[tuple[str, int], dict]


def consistency(rows: list[dict], r: Rounds) -> None:
    """Each row's `ho_m` and `ho_up` (module doc), in place."""
    match = np.array(r.match)
    groups = [np.flatnonzero(match == m) for m in sorted(set(r.match))]
    ys, n = np.asarray(r.y), len(r.keys)
    has: dict[str, np.ndarray] = {}
    for w in rows:
        if w["x"] not in has:
            has[w["x"]] = np.array([w["x"] in f for f in r.first])
        x, y = has[w["x"]], ys == w["y"]
        m = up = 0
        for g in groups:
            n_m = int(x[g].sum())
            if not n_m or len(g) == n:
                continue
            m += 1
            up += int((x[g] & y[g]).sum()) / n_m > (w["ny"] - int(y[g].sum())) / (n - len(g))
        w |= {"ho_m": m, "ho_up": up}


HIT, MIXED, MISS = 2, 1, 0     # a match's `outcome`
_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def pack(by: list[list]) -> str:
    """Per-match outcomes [match, k, n, predicted, badge, outcome] as the result and the page carry them: 6 characters
    a match, the match, k and n in base 36 (a side plays under 36 rounds of a match), the predicted rate in percent as
    two digits (99 at most) and (badge + 1) * 3 + outcome in base 36 (indicators_page.js decodes it alike)."""
    return "".join(f"{_B36[m]}{_B36[k]}{_B36[n]}{min(round(p * 100), 99):02d}{_B36[(t + 1) * 3 + o]}"
                   for m, k, n, p, t, o in by)


def unpack(s: str) -> list[list]:
    """`pack`'s lists back (the predicted rate to 2 decimals)."""
    return [[int(s[i], 36), int(s[i + 1], 36), int(s[i + 2], 36), int(s[i + 3:i + 5]) / 100, int(s[i + 5], 36) // 3 - 1,
             int(s[i + 5], 36) % 3] for i in range(0, len(s), 6)]


def match_ids(matches: list[str]) -> dict[str, int]:
    """Each match (`Rounds.match`: a round's demo) -> its index in the result's `matches`, sorted: `ho_by` names a
    match by it."""
    return {m: i for i, m in enumerate(sorted(set(matches)))}


def outcome(k: int, n: int, normal: float) -> int:
    """What a match left out showed, from its k of n rounds with the sign that were the play and the play's `normal`
    rate in the other matches: a miss when no more often than normal, a hit when also in most of those rounds, else
    mixed. Hits and mixed together are the matches `consistency` counts as held up."""
    return MISS if k / n <= normal else HIT if 2 * k > n else MIXED


def by_match(rows: list[dict], r: Rounds, fold_list: list[Fold], ids: dict[str, int]) -> None:
    """Each row's `ho_by` (module doc), in place, packed: per match with X, in match order, [its index in `ids`, k, n,
    the rate the other matches predicted (p_hat), the fold's badge for the row (-1: the fold did not list it),
    outcome]. Summed over the matches k and n are the row's k and n_X. Empty with a single match (nothing to hold
    it out against), as `consistency`."""
    match = np.array(r.match)
    groups = {m: np.flatnonzero(match == m) for m in sorted(set(r.match))}
    fold_of = {f.match: f.rows for f in fold_list}
    ys, n, a = np.asarray(r.y), len(r.keys), config.INDICATOR_SCORE_PRIOR_ROUNDS
    if len(groups) < 2:
        groups = {}
    has: dict[str, np.ndarray] = {}
    for w in rows:
        if w["x"] not in has:
            has[w["x"]] = np.array([w["x"] in f for f in r.first])
        x, y, out = has[w["x"]], ys == w["y"], []
        for m, g in groups.items():
            n_m = int(x[g].sum())
            if not n_m:
                continue
            k_m = int((x[g] & y[g]).sum())
            normal = (w["ny"] - int(y[g].sum())) / (n - len(g))
            fold = fold_of.get(m, {}).get((w["x"], w["y"]))
            out.append([ids[m], k_m, n_m, (w["k"] - k_m + a * normal) / (w["nx"] - n_m + a),
                        fold["trust"] if fold else -1, outcome(k_m, n_m, normal)])
        w["ho_by"] = pack(out)


def leans_on(w: dict) -> list[int]:
    """The matches (`ho_by`'s indices) a row with a badge leans on: without any one of them the search would not have
    given it a badge (`ho_m - ho_keep` of them; trust.stable's gate). One match: the row "leans on one match"."""
    return [e[0] for e in unpack(w.get("ho_by") or "") if e[4] < 1] if w["trust"] >= 1 else []


def _without(r: Rounds, order: OrderNull | None, keep: list[int]) -> tuple[Rounds, OrderNull | None]:
    sub = Rounds([r.keys[i] for i in keep], [r.first[i] for i in keep], [r.y[i] for i in keep],
                 [r.setup[i] for i in keep], [r.match[i] for i in keep])
    runs = max(1, int(config.INDICATOR_HELDOUT_ORDER_RUNS))
    return sub, order and OrderNull(order.is_seq, [[run[i] for i in keep] for run in order.runs[:runs]])


def folds(r: Rounds, n_ys: int, blocked: dict[str, set[int]] | None, parents: dict[str, str | None] | None,
          order: OrderNull | None, scored: Callable[[list[dict], Rounds], None]) -> list[Fold]:
    """One fold per match (module doc); `scored(rows, rounds)` adds each row's score and badge as the full search's
    does. A halves' order shuffle stays valid without a match: a half lies within one match."""
    ms = [m for m in sorted(set(r.match)) if any(v != m for v in r.match)]
    ctx = {"r": r, "n_ys": n_ys, "blocked": blocked, "parents": parents, "order": order, "scored": scored}
    return run_map(_fold, ms, step_workers(len(ms)), ctx)            # the matches apart: in parallel


def _fold(m: str) -> Fold:
    """The fold without match m (folds' context from workers.shared())."""
    c = shared()
    r = c["r"]
    keep = [i for i, v in enumerate(r.match) if v != m]
    test = [i for i, v in enumerate(r.match) if v == m]
    sub, sub_order = _without(r, c["order"], keep)
    rows = search(sub, c["n_ys"], c["blocked"], c["parents"], sub_order, chance_runs=False)["rows"]
    c["scored"](rows, sub)
    seen: dict[str, list[int]] = {}
    for w in rows:
        if w["x"] not in seen:
            seen[w["x"]] = [i for i in test if w["x"] in r.first[i]]
        hit = seen[w["x"]]
        w |= {"t_n": len(hit), "t_k": sum(r.y[i] == w["y"] for i in hit)}
    return Fold(m, {(w["x"], w["y"]): w for w in rows})


def per_row(rows: list[dict], fold_list: list[Fold]) -> None:
    """Each row's `ho_keep`, `ho_k`, `ho_n` (module doc), in place: over the matches with X, the folds where the row
    still had a badge, and their left-out rounds."""
    for w in rows:
        keep = k = n = 0
        for f in fold_list:
            t = f.rows.get((w["x"], w["y"]))
            if t and t["t_n"] and t["trust"] >= 1:
                keep, k, n = keep + 1, k + t["t_k"], n + t["t_n"]
        w |= {"ho_keep": keep, "ho_k": k, "ho_n": n}


def _pooled(picked: list[dict]) -> dict:
    """Rows of the folds as one line: weighted by each row's left-out rounds, the claim (P(Y | X) and the shrunk
    p_hat on the other matches), the play's normal rate there, and what the left-out match showed."""
    n = sum(w["t_n"] for w in picked)
    if not n:
        return {"rows": len(picked), "rounds": 0}
    a = config.INDICATOR_SCORE_PRIOR_ROUNDS
    mean = lambda v: round(sum(v(w) * w["t_n"] for w in picked) / n, 4)                          # noqa: E731
    held, base = sum(w["t_k"] for w in picked) / n, mean(lambda w: w["base"])
    tested = [w for w in picked if w["t_n"]]
    return {"rows": len(picked), "tested": len(tested), "rounds": n, "claimed": mean(lambda w: w["k"] / w["nx"]),
            "shrunk": mean(lambda w: (w["k"] + a * w["base"]) / (w["nx"] + a)), "held": round(held, 4),
            "base": base, "gain": round((held - base) / (1 - base), 4) if base < 1 else 0.0,
            "up": round(sum(w["t_k"] / w["t_n"] > w["base"] for w in tested) / len(tested), 4)}


def calibration(fold_list: list[Fold], names: tuple[str, ...],
                only: Callable[[dict], bool] = lambda w: True) -> dict[str, dict]:
    """Badge name -> the pooled line of the rows with that badge on the other matches (`_pooled`), of those `only`
    keeps."""
    return {name: _pooled([w for f in fold_list for w in f.rows.values() if w["trust"] == i and only(w)])
            for i, name in enumerate(names)}
