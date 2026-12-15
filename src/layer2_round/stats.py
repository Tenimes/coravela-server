"""Small-sample statistics for layer 2: Wilson intervals, the Newcombe difference interval, design effects and
effective demos, the tests of team habits (exact binomial on effective counts, two-sample score test), the
Mantel-Haenszel tests (stratified, and with players relabelled inside matches) and the Benjamini-Hochberg false
discovery rate.

Team habits rest on 10-60 rounds, so every share is printed with an interval instead of a bare percentage.
"""
from __future__ import annotations

import math

import numpy as np
from scipy.special import betainc, betaincinv, ndtr, ndtri
from scipy.stats import chi2


def wilson(k: int, n: int, z: float) -> tuple[float, float]:
    """Wilson score interval of k successes in n trials (nan, nan for n = 0)."""
    if n <= 0:
        return float("nan"), float("nan")
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def newcombe(k1: int, n1: int, k2: int, n2: int, z: float) -> tuple[float, float]:
    """Newcombe's hybrid score interval of p1 - p2 (two independent proportions, his method 10)."""
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = wilson(k1, n1, z)
    l2, u2 = wilson(k2, n2, z)
    d = p1 - p2
    return d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2), d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)


def icc(groups: list[list[float]]) -> float | None:
    """One-way ANOVA intra-class correlation of a 0/1 outcome grouped by demo; None when it cannot be measured
    (fewer than two groups, or no variation). Negative estimates count as 0 (no clustering)."""
    groups = [g for g in groups if g]
    n = sum(len(g) for g in groups)
    if len(groups) < 2 or n <= len(groups):
        return None
    mean = sum(sum(g) for g in groups) / n
    ssb = sum(len(g) * (sum(g) / len(g) - mean) ** 2 for g in groups)
    ssw = sum(sum((x - sum(g) / len(g)) ** 2 for x in g) for g in groups)
    msb, msw = ssb / (len(groups) - 1), ssw / (n - len(groups))
    k0 = (n - sum(len(g) ** 2 for g in groups) / n) / (len(groups) - 1)
    if msb + (k0 - 1) * msw <= 0:
        return None
    return max(0.0, (msb - msw) / (msb + (k0 - 1) * msw))


def shrunk_icc(groups: list[list[float]], prior: float, prior_demos: float) -> float:
    """The ICC pulled towards a prior worth prior_demos demos: (w0 rho0 + (G - 1) rho_hat) / (w0 + G - 1). A measured
    ICC from 3-10 demos swings between 0 and 0.5 on its own, and switching from a default to the measured value at a
    fixed demo count made n_eff jump; this blend moves smoothly. Unmeasurable (no variation) counts as 0."""
    groups = [g for g in groups if g]
    extra = max(len(groups) - 1, 0)
    measured = icc(groups) or 0.0
    return (prior_demos * prior + extra * measured) / (prior_demos + extra)


def design_effect(groups: list[list[float]], rho: float) -> float:
    """Kish design effect 1 + (m* - 1) rho with m* = sum m_d^2 / n, the size-weighted rounds per demo (unequal demos
    count as bigger clusters than their plain mean)."""
    sizes = [len(g) for g in groups if g]
    n = sum(sizes)
    if not n:
        return 1.0
    return 1.0 + max(0.0, sum(m * m for m in sizes) / n - 1.0) * rho


def exact_interval(k: int, n: int, deff: float, alpha: float) -> tuple[float, float]:
    """Clopper-Pearson interval on the effective counts k / deff of n / deff, alpha in each tail. Its lower end is
    the bound binomial_p tests against: a one-sample habit that passes at level alpha has its baseline below it."""
    if n <= 0:
        return float("nan"), float("nan")
    k_eff, n_eff = k / deff, n / deff
    lo = float(betaincinv(k_eff, n_eff - k_eff + 1.0, alpha)) if k_eff > 0 else 0.0
    hi = float(betaincinv(k_eff + 1.0, n_eff - k_eff, 1.0 - alpha)) if k_eff < n_eff else 1.0
    return lo, hi


def kish_clusters(groups: list[list[float]]) -> float:
    """Effective number of demos n^2 / sum m_d^2: equal demos count fully, a demo with one round barely counts
    (30 + 1 + 1 rounds are 1.1 demos, not 3)."""
    sizes = [len(g) for g in groups if g]
    return sum(sizes) ** 2 / sum(m * m for m in sizes) if sizes else 0.0


def binomial_p(k: int, n: int, p0: float, deff: float, selection: int) -> float:
    """One-sided exact binomial test of share > p0 on the effective counts k / deff of n / deff (the regularized
    incomplete beta takes non-integer counts). selection = how many candidates the claimed outcome was picked from
    (the majority site of two: 2), a Bonferroni factor. The normal score z it replaces was anti-conservative in the
    small-p tail (exact size 0.023 at nominal 0.01 for n = 60, p0 = 0.07)."""
    if n <= 0 or not 0.0 < p0 < 1.0 or k <= 0:
        return 1.0
    k_eff, n_eff = k / deff, n / deff
    return min(1.0, selection * float(betainc(k_eff, n_eff - k_eff + 1.0, p0)))


def lift_p(k1: int, n1: int, deff1: float, k0: int, n0: int, deff0: float, selection: int) -> float:
    """One-sided two-sample Rao-Scott test of P(yes | condition) > P(yes | other rounds), pooled share in the
    variance, normal reference."""
    if n1 <= 0 or n0 <= 0:
        return 1.0
    pooled = (k1 + k0) / (n1 + n0)
    if not 0.0 < pooled < 1.0:
        return 1.0
    se = math.sqrt(pooled * (1.0 - pooled) * (deff1 / n1 + deff0 / n0))
    return min(1.0, selection * float(ndtr(-(k1 / n1 - k0 / n0) / se)))


def stratified_p(strata: list[list[tuple[bool, bool]]]) -> float:
    """Two-sided Cochran-Mantel-Haenszel test of (condition, outcome) pairs, one stratum per match: the condition is
    compared with the outcome inside each match, so the opponent's strength cancels instead of inflating the noise.
    Strata where either margin is constant say nothing and are skipped."""
    num, var = mh_terms(strata)
    return 1.0 if var <= 0 else float(chi2.sf(num * num / var, 1))


def mh_terms(strata: list[list[tuple[bool, bool]]]) -> tuple[float, float]:
    """Observed minus expected (condition and outcome) and its hypergeometric variance, summed over the strata."""
    num = var = 0.0
    for pairs in strata:
        n = len(pairs)
        n1, m1 = sum(c for c, _ in pairs), sum(y for _, y in pairs)
        if n < 2 or n1 in (0, n) or m1 in (0, n):
            continue
        num += sum(1 for c, y in pairs if c and y) - n1 * m1 / n
        var += n1 * (n - n1) * m1 * (n - m1) / (n * n * (n - 1))
    return num, var


def relabel_p(matches: list[tuple[np.ndarray, np.ndarray, int]], runs: int, rng: np.random.Generator) -> float:
    """Two-sided permutation test of one player against his teammates with the players' identities shuffled inside
    each match. Per match: every player's Mantel-Haenszel terms (him against the rest, mh_terms) as arrays num, var,
    and the index of the tested player. The statistic is sum num / sqrt(sum var); a relabelling hands the tested slot
    of each match to a random player of that match (uniform, him included). Roles that persist inside a match, a role
    one player holds per round and a spot he took in 3 of 10 matches by chance are all in the null (a chi-square or an
    F reference with the matches as clusters stated chance spots on 1 page in 6 of a simulated team). The smallest
    p is 1 / (runs + 1)."""
    if not matches:
        return 1.0
    obs_n = sum(float(n[i]) for n, _, i in matches)
    obs_v = sum(float(v[i]) for _, v, i in matches)
    if obs_v <= 0:
        return 1.0
    sum_n, sum_v = np.zeros(runs), np.zeros(runs)
    for num, var, _ in matches:
        pick = rng.integers(0, len(num), size=runs)
        sum_n += num[pick]
        sum_v += var[pick]
    z = np.divide(sum_n, np.sqrt(sum_v), out=np.zeros(runs), where=sum_v > 0)
    return float((1 + np.sum(np.abs(z) >= abs(obs_n) / math.sqrt(obs_v) - 1e-9)) / (runs + 1))


def detectable_gap(n1: float, n0: float, p: float, deff: float, alpha: float, power: float) -> float:
    """The smallest difference in share between two groups of rounds that the two-sided lift_p test finds at level
    alpha with the given power (normal approximation, the same design-effect variance)."""
    if n1 <= 0 or n0 <= 0:
        return 1.0
    return float((ndtri(1 - alpha / 2) + ndtri(power)) * math.sqrt(p * (1 - p) * deff * (1 / n1 + 1 / n0)))


def benjamini_hochberg(pvals: list[float], q: float) -> set[int]:
    """Indices rejected by the Benjamini-Hochberg step-up at false discovery rate q. A NaN p counts as 1 (sorting
    NaN is undefined, and it once came out rejected)."""
    pvals = [1.0 if math.isnan(p) else p for p in pvals]
    order = sorted(range(len(pvals)), key=lambda i: pvals[i])
    last = 0
    for rank, i in enumerate(order, 1):
        if pvals[i] <= q * rank / len(pvals):
            last = rank
    return set(order[:last])


def bh_qvalues(pvals: list[float]) -> list[float]:
    """Benjamini-Hochberg adjusted p-values: q_i <= q exactly when benjamini_hochberg(pvals, q) rejects i."""
    pvals = [1.0 if math.isnan(p) else p for p in pvals]
    order = sorted(range(len(pvals)), key=lambda i: pvals[i])
    out, running = [1.0] * len(pvals), 1.0
    for rank in range(len(order), 0, -1):
        i = order[rank - 1]
        running = min(running, pvals[i] * len(pvals) / rank)
        out[i] = min(1.0, running)
    return out
