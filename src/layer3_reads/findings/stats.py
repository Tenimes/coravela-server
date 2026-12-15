"""The statistics core of the findings (designs/indicators_v2_design.md, sections 4.5 and 5): the same tools as the
indicator search (its exact luck check within matches, BH, trust.py's score), on a 2 x 2 row of any X and Y.

Usage (WP2-4), X and Y boolean columns (or arrays) over one frame's rows, `match` the strata:

    from src.layer3_reads.findings import stats
    r = stats.row(team, "ctx_won2", "fast")            # k n k0 n0 rate rate0 gain p matches up held
    f = stats.row(field, "ctx_won2", "fast")           # the field's same cell
    v = stats.versus(r, f)                             # field {k n k0 n0}, p_cell, diff, origin, p_pool, expect
    stats.qvalues(cells)                               # q and family_n in place, BH over ONE family
    stats.score(r["k"], r["n"], v["p_pool"])           # trust.py's lower-bound score, p0 = the shrunk prior

  row        k = rounds with X and Y of n with X; k0 of n0 without X ("otherwise"). p: the luck check exact within
             matches (search.match_p: each match deals its Ys at random among its own rounds), "two-sided" (twice
             the smaller tail; the grid has no direction), "greater" or "less". `matches`: the matches with X (and
             rounds without X elsewhere), `up`: those whose rate with X is on the side of the row's direction
             (rate against rate0) of the OTHER matches' otherwise rate. `held`: the pooled left-out count, the k of n
             against `expect` = the sum over matches of its n with X times the other matches' otherwise rate.
  shrink     (k + m p_pool) / (n + m), m = FINDINGS_PRIOR_ROUNDS (`prior_rounds` fits it across teams once a map has
             FINDINGS_PRIOR_FIT_TEAMS of them); `pool_rate` is the field's rate in the cell from
             FINDINGS_PRIOR_FIELD_MIN rounds, else the team's otherwise rate.
  versus     the field's cell, Fisher on the X rows (team k of n against field k of n), and the origin: "theirs" (the
             field shows no effect: p above FINDINGS_FIELD_P or a gain under FINDINGS_MIN_GAIN), "map_follow" (the
             field shows it, the team the same way and not apart from the field in the cell), "map_break" (else).
  qvalues    BH within one family (the A grid of a side, the laws, the departures); never across families.
  story_p    a declared story's p (FINDINGS_STORIES): the smallest member's p times the members.
  rounds     the round keys of a card: both, x_only (the exceptions), y_only.

`python -m src.layer3_reads.findings.stats <facts.json>` prints WP1's acceptance: the frame's rounds and hit sites per
side, and finding 2 (on a streak of 2+ won rounds, a hit by 0:25) with the field and the shrunk rate."""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd
from scipy.stats import fisher_exact

from src import config
from src.layer3_reads.indicators import trust
from src.layer3_reads.indicators.search import bh, match_p

ALTERNATIVES = ("two-sided", "greater", "less")


def _bool(df: pd.DataFrame | None, v: str | Sequence | np.ndarray) -> np.ndarray:
    """A column or an array as booleans, a missing value False."""
    a = pd.Series(np.asarray(df[v] if isinstance(v, str) else v, dtype=object))
    return a.where(a.notna(), False).astype(bool).to_numpy()


def strata(x: np.ndarray, y: np.ndarray, match: np.ndarray) -> list[tuple[int, int, int]]:
    """Per match: its rounds, its rounds of Y, its rounds with X (search.match_p's strata)."""
    return [(int(g.sum()), int(y[g].sum()), int(x[g].sum())) for g in (match == m for m in pd.unique(match))]


def p_within(k: int, st: list[tuple[int, int, int]], alternative: str = "two-sided") -> float:
    """The luck check within matches of k rounds with X and Y: P(K >= k) ("greater"), P(K <= k) ("less", the upper
    tail of the rounds with X and not Y), or twice the smaller ("two-sided")."""
    hi = match_p(k, st)
    if alternative == "greater":
        return hi
    lo = match_p(sum(nx for _, _, nx in st) - k, [(n, n - ny, nx) for n, ny, nx in st])
    return lo if alternative == "less" else min(1.0, 2.0 * min(hi, lo))


def by_match(x: np.ndarray, y: np.ndarray, match: np.ndarray, direction: int) -> dict:
    """The matches in the direction and the pooled left-out count (module doc)."""
    k0, n0 = int((~x & y).sum()), int((~x).sum())
    m = up = 0
    held = {"k": 0, "n": 0, "expect": 0.0}
    for g in (match == v for v in pd.unique(match)):
        n_m = int(x[g].sum())
        n0_o = n0 - int((~x[g]).sum())
        if not n_m or not n0_o:
            continue
        r0_o = (k0 - int((~x[g] & y[g]).sum())) / n0_o
        k_m = int((x[g] & y[g]).sum())
        m += 1
        up += int(direction * (k_m / n_m - r0_o) > 0)
        held["k"] += k_m
        held["n"] += n_m
        held["expect"] += n_m * r0_o
    held["expect"] = round(held["expect"], 2)
    return {"matches": m, "up": up, "held": held}


def row(df: pd.DataFrame | None, x: str | Sequence, y: str | Sequence, match: str | Sequence = "match",
        alternative: str = "two-sided") -> dict:
    """The 2 x 2 row of X -> Y over the frame's rows (module doc). `df` may be None when x, y, match are arrays."""
    xb, yb = _bool(df, x), _bool(df, y)
    mt = np.asarray(df[match] if isinstance(match, str) else match, dtype=object)
    k, n = int((xb & yb).sum()), int(xb.sum())
    k0, n0 = int((~xb & yb).sum()), int((~xb).sum())
    rate, rate0 = k / n if n else 0.0, k0 / n0 if n0 else 0.0
    out = {"k": k, "n": n, "k0": k0, "n0": n0, "rate": rate, "rate0": rate0, "gain": rate - rate0,
           "p": p_within(k, strata(xb, yb, mt), alternative) if n and n0 else 1.0, "alternative": alternative}
    return out | by_match(xb, yb, mt, 1 if rate >= rate0 else -1)


def pool_rate(team: dict, field: dict | None) -> float:
    """The prior's rate: the field's in the cell from FINDINGS_PRIOR_FIELD_MIN rounds, else the team's otherwise."""
    if field is not None and field["n"] >= config.FINDINGS_PRIOR_FIELD_MIN:
        return field["k"] / field["n"]
    return team["k0"] / team["n0"] if team["n0"] else 0.0


def shrink(k: int, n: int, p_pool: float, m: float | None = None) -> float:
    """"Expect about": the team's k of n shrunk toward p_pool with m rounds' weight (FINDINGS_PRIOR_ROUNDS)."""
    m = config.FINDINGS_PRIOR_ROUNDS if m is None else m
    return (k + m * p_pool) / (n + m)


def prior_rounds(ks: Sequence[int], ns: Sequence[int]) -> float:
    """The prior's weight m from the teams' k of n in one cell (beta-binomial, method of moments: m = 1 / rho - 1,
    rho the between-team share of the spread). FINDINGS_PRIOR_ROUNDS under FINDINGS_PRIOR_FIT_TEAMS teams; when the
    teams differ no more than chance (rho <= 0) the prior weighs all their rounds."""
    k, n = np.asarray(ks, float), np.asarray(ns, float)
    keep = n > 0
    k, n = k[keep], n[keep]
    if len(n) < config.FINDINGS_PRIOR_FIT_TEAMS:
        return config.FINDINGS_PRIOR_ROUNDS
    total, p = n.sum(), k.sum() / n.sum()
    if p in (0.0, 1.0):
        return float(total)
    s = float((n * (k / n - p) ** 2).sum())
    rho = (s / (p * (1 - p)) - (len(n) - 1)) / (total - (n ** 2).sum() / total)
    return float(total) if rho <= 0 else max(0.0, 1.0 / min(rho, 1.0) - 1.0)


def versus(team: dict, field: dict | None) -> dict:
    """The field's cell against the team's (module doc), the prior's rate and the shrunk rate."""
    p_pool = pool_rate(team, field)
    out = {"p_pool": p_pool, "expect": shrink(team["k"], team["n"], p_pool)}
    if field is None or not field["n"]:
        return out | {"field": None, "p_cell": 1.0, "diff": None, "origin": "theirs"}
    p_cell = float(fisher_exact([[team["k"], team["n"] - team["k"]], [field["k"], field["n"] - field["k"]]])[1])
    shows = field["p"] <= config.FINDINGS_FIELD_P and abs(field["gain"]) >= config.FINDINGS_MIN_GAIN - 1e-9
    same = np.sign(team["gain"]) == np.sign(field["gain"])
    origin = "theirs" if not shows else "map_follow" if same and p_cell > config.FINDINGS_FIELD_P else "map_break"
    return out | {"field": {c: field[c] for c in ("k", "n", "k0", "n0")}, "p_cell": p_cell,
                  "diff": team["gain"] - field["gain"], "origin": origin}


def qvalues(cells: list[dict], key: str = "p") -> None:
    """BH over ONE family, in place: each cell's `q` and `family_n`."""
    q = bh(np.array([c[key] for c in cells], dtype=float))
    for c, v in zip(cells, q):
        c["q"], c["family_n"] = float(v), len(cells)


def score(k: int, n: int, p0: float) -> float:
    """trust.py's tell score (its careful low estimate of the rate as a share of the possible gain) against p0, the
    shrunk prior of section 4.5. For a "they do not" card pass the counts of not-Y (n - k) and 1 - p0."""
    return trust.score({"k": k, "nx": n, "base": p0})


def story_p(ps: Sequence[float]) -> float:
    """A declared story's p (section 5): its smallest member's p times its members (Bonferroni inside the story);
    its q then comes from BH over the stories and the single cells together."""
    return min(1.0, min(ps) * len(ps)) if len(ps) else 1.0


def rounds(df: pd.DataFrame, x: str | Sequence, y: str | Sequence, key: str = "key") -> dict[str, list[str]]:
    """The card's rounds for the reviewer: with X and Y, X without Y (the exceptions), Y without X."""
    xb, yb, keys = _bool(df, x), _bool(df, y), df[key].to_numpy(object)
    return {"both": list(keys[xb & yb]), "x_only": list(keys[xb & ~yb]), "y_only": list(keys[~xb & yb])}


def _acceptance(path: str) -> None:
    from src.layer3_reads.findings.frame import from_facts
    frame = from_facts(path)
    for side in ("T", "CT"):
        team, fld = frame(side)
        sites = [d["hit_site"].fillna("none").value_counts().reindex(["A", "B", "none"], fill_value=0).tolist()
                 for d in (team, fld)]
        print(f"{side}: team {len(team)} rounds, hit A/B/none {sites[0]}; field {len(fld)} rounds, {sites[1]}")
    team, fld = frame("T")
    r, f = row(team, "ctx_won2", "fast"), row(fld, "ctx_won2", "fast")
    v = versus(r, f)
    print(f"won 2+ in a row -> hit by {config.FINDINGS_FAST_HIT_SEC:g} s: {r['k']} of {r['n']} against {r['k0']} of "
          f"{r['n0']}, p {r['p']:.4f}, {r['up']} of {r['matches']} matches, left out {r['held']}")
    print(f"  field {f['k']} of {f['n']} against {f['k0']} of {f['n0']} (p {f['p']:.3f}); origin {v['origin']}; "
          f"expect about {v['expect']:.0%} (m {config.FINDINGS_PRIOR_ROUNDS:g}, toward {v['p_pool']:.0%})")


if __name__ == "__main__":
    import sys
    _acceptance(sys.argv[1])
