"""Prediction score: does the playbook know something about the next match? Leave one demo out, learn from the others,
predict each held-out round's site, and compare with the dumb baseline (always the team's favourite site).

What is known when the prediction is made, in two stages:
  before the round  the buy (pistol / eco / force / full) and the previous round of the half (won or lost, which site)
  at the setup      also the CT setup (A-Mid-B), which the CTs know and choose: "if we stack B, where do they go?"
The model backs off from the most specific count to the plainest: P(site | everything known) when the other demos
have TACTICS_PREDICT_MIN_ROUNDS such rounds, else the same without the previous round, else without the buy, else the
team's site share; each count is smoothed towards the team's share with TACTICS_PREDICT_PRIOR_ROUNDS pseudo-rounds.
Scores: accuracy (the likelier site), log loss and Brier score (how good the probabilities are), each next to the
baseline's: the favourite site for accuracy, the team's site share as the probability for log loss and Brier. A
playbook that cannot beat the baseline knows nothing a coach could not guess. FUT, 10 real demos (110 hits): it does
not (accuracy 0.40 before the round, 0.56 with the CT setup, against 0.57 for "always B"; log loss 0.68 / 0.70 against
0.68): their site choice is not readable from the buy, the previous round or the CT setup. Simpler models (the buy
alone, the share alone) do no better, nor on the simulator, whose ecos always go to one site (ecos are 13 % of rounds).
So the page says so in one line; reading the site INSIDE the round from what the CTs see is livepredict.py.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

from src import config
from src.layer3_reads.strats import Attempt
from src.layer2_round.tactical_map import SITES


@dataclass(frozen=True)
class Known:
    key: str
    site: str                   # what they did (the answer)
    buy: str
    prev: str | None            # "won A" / "lost B" / None at a half's start
    stack: str | None           # "A stacked" / "B stacked" / "balanced" / None without CT data


def known(rounds: list, attempts: list[Attempt]) -> list[Known]:
    """The rounds with a site hit, with what was known before them."""
    won = {r.key: r.won for r in rounds}
    buy = {r.key: r.round_type_t for r in rounds}
    site_of = {a.key: a.site for a in attempts}
    out = []
    for a in attempts:
        if not a.site:
            continue
        demo, num = a.key.rsplit(":", 1)
        before = f"{demo}:{int(num) - 1}"
        prev = (f"{'won' if won[before] else 'lost'} {site_of[before]}"
                if site_of.get(before) and won.get(before) is not None else None)
        out.append(Known(a.key, a.site, buy.get(a.key, "full"), prev, _stack(a.ct_setup)))
    return out


def _stack(setup: str | None) -> str | None:
    if not setup:
        return None
    a_n, _, b_n = (int(x) for x in setup.split("-"))
    return "A stacked" if a_n >= 3 else "B stacked" if b_n >= 3 else "balanced"


def p_site_a(train: list[Known], k: Known, use_ct: bool) -> float:
    """P(site A) for round k from the training rounds, backing off (module doc)."""
    base = _share(train, None)
    keys = [("buy", "prev", "stack"), ("buy", "stack"), ("stack",)] if use_ct else []
    keys += [("buy", "prev"), ("buy",), ()]
    for fields in keys:
        if any(getattr(k, f) is None for f in fields):
            continue
        same = [t for t in train if all(getattr(t, f) == getattr(k, f) for f in fields)]
        if len(same) >= config.TACTICS_PREDICT_MIN_ROUNDS or not fields:
            return _share(same, base)
    return base


def _share(rows: list[Known], prior: float | None) -> float:
    """Share of A, smoothed towards `prior` (the team's share) or towards a coin flip for the team's share itself."""
    w = config.TACTICS_PREDICT_PRIOR_ROUNDS
    p0 = 0.5 if prior is None else prior
    return (sum(r.site == SITES[0] for r in rows) + w * p0) / (len(rows) + w)


def score(rows: list[Known]) -> dict:
    """Leave one demo out over the rounds: the model before the round, the model with the CT setup, the baseline."""
    demos = sorted({r.key.rsplit(":", 1)[0] for r in rows})
    preds: dict[str, list[tuple[float, bool]]] = {"baseline": [], "before the round": [], "with the CT setup": []}
    for d in demos:
        train = [r for r in rows if not r.key.startswith(f"{d}:")]
        test = [r for r in rows if r.key.startswith(f"{d}:")]
        if not train:
            continue
        fav = _share(train, None)
        for r in test:
            is_a = r.site == SITES[0]
            preds["baseline"].append((fav, is_a))     # its accuracy is the favourite site's, its probability the share
            preds["before the round"].append((p_site_a(train, r, False), is_a))
            preds["with the CT setup"].append((p_site_a(train, r, True), is_a))
    return {name: _metrics(v) for name, v in preds.items()} | {"rounds": len(rows), "demos": len(demos)}


def _metrics(v: list[tuple[float, bool]]) -> dict:
    """Accuracy, log loss (probabilities clipped to TACTICS_PREDICT_CLIP so one confident miss is not infinite)
    and Brier score; the baseline's hard 0/1 guess is scored as clipped too."""
    if not v:
        return {"n": 0}
    eps = config.TACTICS_PREDICT_CLIP
    acc = sum((p >= 0.5) == y for p, y in v) / len(v)
    clip = [(min(max(p, eps), 1 - eps), y) for p, y in v]
    logloss = -sum(math.log(p if y else 1 - p) for p, y in clip) / len(v)
    brier = sum((p - y) ** 2 for p, y in v) / len(v)
    return {"n": len(v), "accuracy": round(acc, 3), "log_loss": round(logloss, 3), "brier": round(brier, 3)}


def favourite(rows: list[Known]) -> tuple[str, int, int]:
    """The team's favourite site: (site, rounds there, rounds)."""
    c = Counter(r.site for r in rows)
    site, k = c.most_common(1)[0] if c else (SITES[0], 0)
    return site, k, len(rows)
