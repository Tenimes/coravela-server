"""The tell score and trust badge of a row (designs/indicators_design.md, section 4).

  score = (L - p0) / (1 - p0), clipped at 0: the share of the possible improvement over the play's normal rate p0 =
  P(Y) that the sign delivers AT LEAST, L being a careful low estimate of P(Y | X): the INDICATOR_SCORE_LOWER
  quantile of Beta(k + A p0, n_X - k + A (1 - p0)), A = INDICATOR_SCORE_PRIOR_ROUNDS. The prior is A average rounds
  (a 3 of 3 sign is not certain); the quantile charges a sign for having few rounds. One number for "how much
  better than guessing" and "how sure", in the row's own units.

  p_hat = (k + A p0) / (n_X + A), the same posterior's mean, is the rate to EXPECT in new matches: on matches left
  out (heldout.py) the rows delivered p_hat, not k / n_X.

The first score multiplied the gain by (1 - q), matches / 5 and warning / 20 s. Held out by match its top rows did
worse than this one's: the warning factor ranked a late, reliable sign under an early, unreliable one (the page's
warning filter is the place for that), the matches factor is the held-up gate below, and (1 - q) is the gate on q.

The score ranks; the badge reads it AND three gates: luck (q, search.py's within-match check with BH), being right
often enough (P(Y | X) at least INDICATOR_MIN_PYX and p_hat - p0 at least INDICATOR_MIN_POINTS), and holding up
across matches (heldout.consistency: the matches where the play then came more often than its normal rate in the
other matches, at least INDICATOR_HELD_*_MATCHES of them and INDICATOR_HELD_*_SHARE of the matches with the sign).
Strong from INDICATOR_SCORE_STRONG with q at most INDICATOR_STRONG_MAX_Q, Maybe from INDICATOR_SCORE_MAYBE with q at
most INDICATOR_MAYBE_MAX_Q, else Weak. A Strong row must also be found again when a match is left out (`stable`,
heldout.per_row's `ho_keep`): a sign that loses its badge whichever match is taken away rests on too little, and
is a Maybe."""
from __future__ import annotations

from scipy.stats import beta

from src import config

LEVELS = ("Weak", "Maybe", "Strong")          # a row's `trust` indexes this


def factors(row: dict) -> dict[str, float]:
    """The score's parts: the rate to expect (`hat`), its low estimate (`low`), the points over normal
    (p_hat - p0, for the words and the gate) and the relative gain of p_hat."""
    a, p0 = config.INDICATOR_SCORE_PRIOR_ROUNDS, row["base"]
    hat = (row["k"] + a * p0) / (row["nx"] + a)
    low = float(beta.ppf(config.INDICATOR_SCORE_LOWER, row["k"] + a * p0, row["nx"] - row["k"] + a * (1.0 - p0))) \
        if 0.0 < p0 < 1.0 else p0
    return {"hat": hat, "low": low, "points": hat - p0, "gain": (hat - p0) / (1.0 - p0) if p0 < 1 else 0.0}


def score(row: dict) -> float:
    """The tell score (module doc), 0 when even the low estimate does not beat normal."""
    p0 = row["base"]
    return max(0.0, (factors(row)["low"] - p0) / (1.0 - p0)) if p0 < 1 else 0.0


def held(up: int, matches: int, need: int, share: float) -> bool:
    """The held-up gate: the play came more often than normal in `up` of the `matches` matches with the sign."""
    return up >= need and up >= share * matches - 1e-9


def stable(keep: int, matches: int) -> bool:
    """A Strong row's last gate: of the `matches` matches with the sign, the search on the other matches still gave
    the row a badge in `keep` of them, at least INDICATOR_HELD_STRONG_SHARE."""
    return keep >= config.INDICATOR_HELD_STRONG_SHARE * matches - 1e-9


def trust(value: float, q: float, p_yx: float = 1.0, points: float = 1.0, up: int = 99, matches: int = 99) -> int:
    """2 Strong, 1 Maybe, 0 Weak from a tell score, its q (a coach's hypothesis: its own p), P(Y | X), the points
    p_hat - P(Y) and the held-up counts (module doc)."""
    if p_yx < config.INDICATOR_MIN_PYX - 1e-9 or points < config.INDICATOR_MIN_POINTS - 1e-9:
        return 0
    if value >= config.INDICATOR_SCORE_STRONG and q <= config.INDICATOR_STRONG_MAX_Q and \
            held(up, matches, config.INDICATOR_HELD_STRONG_MATCHES, config.INDICATOR_HELD_STRONG_SHARE):
        return 2
    return 1 if value >= config.INDICATOR_SCORE_MAYBE and q <= config.INDICATOR_MAYBE_MAX_Q and \
        held(up, matches, config.INDICATOR_HELD_MAYBE_MATCHES, config.INDICATOR_HELD_MAYBE_SHARE) else 0


def rule() -> dict[str, str]:
    """The score and the badges in plain words (the page's guide and tooltips, the design doc)."""
    a, low = config.INDICATOR_SCORE_PRIOR_ROUNDS, config.INDICATOR_SCORE_LOWER
    gates = (f"right at least {config.INDICATOR_MIN_PYX * 100:g}% of the time (X -> Y) and at least "
             f"+{config.INDICATOR_MIN_POINTS * 100:g} points over normal")
    up = lambda n, s: (f"the play came more often than normal in at least {n} matches and in "       # noqa: E731
                       f"{s * 100:.0f}% of the matches where the sign showed")
    return {"Score": ("Tell score = how much better than guessing, at least: the share of the possible gain over "
                      "the play's normal rate, taken from a careful low estimate of how often the sign is followed "
                      f"by the play (its rounds plus {a:g} average rounds, then the value it beats with "
                      f"{(1 - low) * 100:g}% confidence). Few rounds give a low score. The warning is not in "
                      "the score: use the Min warning filter."),
            "Strong": (f"Strong = tell score {config.INDICATOR_SCORE_STRONG * 100:g} or more, unlikely to be luck "
                       f"(q at most {config.INDICATOR_STRONG_MAX_Q:g}, the plays shuffled within each match), "
                       f"{gates}, and it held up: "
                       f"{up(config.INDICATOR_HELD_STRONG_MATCHES, config.INDICATOR_HELD_STRONG_SHARE)}, and the "
                       "search still finds the sign when any one of those matches is left out (in "
                       f"{config.INDICATOR_HELD_STRONG_SHARE * 100:.0f}% of them)."),
            "Maybe": (f"Maybe = tell score {config.INDICATOR_SCORE_MAYBE * 100:g} or more, q at most "
                      f"{config.INDICATOR_MAYBE_MAX_Q:g}, the same {config.INDICATOR_MIN_PYX * 100:g}% and "
                      f"+{config.INDICATOR_MIN_POINTS * 100:g} points, and "
                      f"{up(config.INDICATOR_HELD_MAYBE_MATCHES, config.INDICATOR_HELD_MAYBE_SHARE)}."),
            "Weak": "Weak = below Maybe: a hint at most."}
