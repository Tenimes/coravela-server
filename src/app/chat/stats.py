"""The statistics behind the Ask chat's numbers (designs/chat_design.md section 3): the Wilson interval on every
share and rate, Fisher's exact test on a 2x2 table, the chi-square test of independence on a larger one, and
quantiles. Plain functions over counts and values; the query engine rounds what they return."""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from scipy import stats as sps

from src import config


def wilson(k: int, n: int, level: float) -> tuple[float, float]:
    """The Wilson score interval for k successes in n trials. Unlike the normal approximation it never leaves 0..1
    and stays honest on few trials and on 0 or n successes, which is most of what a coach asks about. With n = 0
    nothing is known: the whole 0..1."""
    if n <= 0:
        return 0.0, 1.0
    if not 0 <= k <= n:
        raise ValueError(f"wilson: k={k} outside 0..n={n}")
    z = float(sps.norm.ppf(0.5 + level / 2.0))
    p = k / n
    z2n = z * z / n
    centre = (p + z2n / 2.0) / (1.0 + z2n)
    half = z * np.sqrt(p * (1.0 - p) / n + z2n / (4.0 * n)) / (1.0 + z2n)
    # The bounds are exactly 0 and 1 at k = 0 and k = n; float error must not print 1e-17 there.
    lo = 0.0 if k == 0 else max(0.0, centre - half)
    hi = 1.0 if k == n else min(1.0, centre + half)
    return float(lo), float(hi)


def fisher_2x2(table: Sequence[Sequence[int]]) -> float:
    """The two-sided p of Fisher's exact test on a 2x2 table of counts (rows the groups, columns the outcome)."""
    t = np.asarray(table, dtype=np.int64)
    if t.shape != (2, 2):
        raise ValueError(f"fisher_2x2: a 2x2 table is needed, got shape {t.shape}")
    return float(sps.fisher_exact(t, alternative="two-sided").pvalue)


def chi2(table: Sequence[Sequence[int]]) -> tuple[float, str | None]:
    """The chi-square test of independence (no continuity correction) on an r x c table of counts.

    Empty rows and columns are dropped first: they carry no observation and make an expected count 0. If one side
    of the table has a single level left there is no association to measure and p is 1. The note warns when an
    expected count is under config.CHAT_CHI2_MIN_EXPECTED, where the chi-square approximation of the p is known to be
    poor; else it is None."""
    t = np.asarray(table, dtype=np.int64)
    if t.ndim != 2:
        raise ValueError(f"chi2: a 2-d table is needed, got shape {t.shape}")
    t = t[t.sum(axis=1) > 0][:, t.sum(axis=0) > 0]
    if t.shape[0] < 2 or t.shape[1] < 2:
        return 1.0, "after dropping empty rows and columns one side has a single level: nothing to compare (p = 1)"
    res = sps.chi2_contingency(t, correction=False)
    expected = np.asarray(res.expected_freq)
    floor = config.CHAT_CHI2_MIN_EXPECTED
    few = int((expected < floor).sum())
    note = None
    if few:
        note = (f"{few} of {expected.size} expected counts are under {floor:g}: the chi-square p is only approximate")
    return float(res.pvalue), note


def mann_whitney(a: Sequence[float], b: Sequence[float]) -> float:
    """The two-sided p of the Mann-Whitney U test: do values in one group tend to be larger than in the other.
    It assumes nothing about their distribution, which round times and money are far from normal in."""
    return float(sps.mannwhitneyu(np.asarray(a, float), np.asarray(b, float), alternative="two-sided").pvalue)


def quantiles(x: Sequence[float], q: Sequence[float]) -> list[float | None]:
    """The q-quantiles of x (linear interpolation between order statistics, numpy's default); NaN values are
    left out, and an empty x gives None for each q."""
    v = np.asarray(x, dtype=float)
    v = v[~np.isnan(v)]
    if v.size == 0:
        return [None for _ in q]
    return [float(r) for r in np.quantile(v, np.asarray(q, dtype=float))]
