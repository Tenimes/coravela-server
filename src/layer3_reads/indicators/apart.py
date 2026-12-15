"""What tells them apart (designs/indicators_design.md, section 4): a sign X followed by the play Y in most of its
rounds but not nearly all (P(Y | X) within INDICATOR_APART_PYX, k >= INDICATOR_APART_MIN_K, a row the page lists at
first) leaves a coach asking which of the X rounds were Y. A second sign Z, from the same perceivable set (any sign
known before the setup moment, X's own tree and its times and absences left out, never one circular for Y), splits
the X rounds: "X and Z -> Y in k1 of n1; X without Z -> Y in k2 of n2".

**The pick**: per Z with INDICATOR_APART_MIN_SIDE rounds on each side, the luck check within matches (search.match_p,
exact) in both directions: Z rounds more often Y, or less (then the rounds without Z are); the smallest p wins (first
screened by the pooled Fisher's test, the best INDICATOR_APART_SCREEN kept). Among hundreds of candidates the best p
is no evidence on its own, so:

**Held out by match**: the pick made again on the other matches, for each match with X, and checked on that match's X
rounds in the direction the pick said (the side meant to be Y against the other). A split is kept only when, pooled
over the left-out matches, the side meant to be Y was Y at least INDICATOR_APART_HELD_POINTS more often than the other
side (each side with INDICATOR_APART_MIN_SIDE rounds checked), and the folds picked the same second sign (its times
aside) in at least INDICATOR_APART_SAME_SHARE of them: the split shown is then the one that was checked.

**Chance over the search**: a coincidence spread over every match survives leaving a match out (14 of 14 rounds
with a noise sign, among hundreds of signs, is no rare event). So the whole pick is run again with the plays dealt at
random among each match's X rounds (INDICATOR_APART_NULL_RUNS times, seeded): the family p is the share of shuffles
whose best second sign is at least as strong; kept at INDICATOR_APART_FAMILY_P or less."""
from __future__ import annotations

import re

import numpy as np
from scipy.stats import hypergeom

from src import config
from src.layer3_reads.indicators.search import Rounds, match_p, matrix

_TIMED = re.compile(r" @ (by [\d.]+ s|before set)$")


def base(key: str) -> str:
    """A sign without its time or its absence: the thing it is about ("absent:steps:Ramp @ by 30 s" -> "steps:Ramp")."""
    return re.sub(r" @ by [\d.]+ s", "", _TIMED.sub("", key.removeprefix("absent:")))


def _line(key: str, parents: dict[str, str | None]) -> set[str]:
    """The bases of a sign and of every sign above it in the tree."""
    out = set()
    while key:
        out.add(base(key))
        key = parents.get(key)
    return out


def related(x: str, z: str, parents: dict[str, str | None]) -> bool:
    """Z is X's own sign, a time or absence of it, or above or below it in the tree."""
    return base(z) in _line(x, parents) or base(x) in _line(z, parents)


def _pick(rounds: np.ndarray, xmat: np.ndarray, isy: np.ndarray, match: np.ndarray, ok: np.ndarray
          ) -> tuple[int, bool, float] | None:
    """The best second sign over `rounds` (indices with X): (column, raises Y, p), None when no sign splits them
    with INDICATOR_APART_MIN_SIDE rounds a side. `ok`: the columns allowed."""
    need = config.INDICATOR_APART_MIN_SIDE
    z, y = xmat[rounds], isy[rounds]
    n, k = len(rounds), int(y.sum())
    n1, k1 = z.sum(axis=0), (z & y[:, None]).sum(axis=0)
    good = ok & (n1 >= need) & (n - n1 >= need)
    cols = np.flatnonzero(good)
    if not len(cols):
        return None
    up = hypergeom.sf(k1[cols] - 1, n, k, n1[cols])
    down = hypergeom.cdf(k1[cols], n, k, n1[cols])
    screen = cols[np.argsort(np.minimum(up, down), kind="stable")[:config.INDICATOR_APART_SCREEN]]
    groups = [match[rounds] == m for m in sorted(set(match[rounds]))]
    best = None
    for c in screen:
        zs = z[:, c]
        strata = [(int(g.sum()), int(y[g].sum()), int(zs[g].sum())) for g in groups]
        p_up = match_p(int(k1[c]), strata)
        p_down = match_p(int(k - k1[c]), [(a, b, a - d) for a, b, d in strata])
        cand = (min(p_up, p_down), -abs(k1[c] / n1[c] - (k - k1[c]) / (n - n1[c])), int(c), p_up <= p_down)
        if best is None or cand[:3] < best[:3]:
            best = cand
    return best[2], best[3], best[0]


def split(r: Rounds, keys: list[str], xmat: np.ndarray, w: dict, parents: dict[str, str | None],
          blocked: dict[str, set[int]]) -> dict | None:
    """The second sign that tells row `w`'s X rounds apart (module doc), with its held-out check; None when no
    split holds up."""
    j = keys.index(w["x"])
    rounds = np.flatnonzero(xmat[:, j])
    isy, match = np.asarray(r.y) == w["y"], np.asarray(r.match)
    ok = np.array([k != w["x"] and not related(w["x"], k, parents) and w["y"] not in blocked.get(k, ())
                   for k in keys])
    got = _pick(rounds, xmat, isy, match, ok)
    if got is None:
        return None
    c, raises, p = got
    z = xmat[rounds, c]
    out = {"z": keys[c], "up": int(raises), "p": float(f"{p:.3g}"),
           "p_family": float(f"{_family(rounds, xmat, isy, match, ok, p):.3g}"), "n1": int(z.sum()),
           "k1": int((z & isy[rounds]).sum()), "n2": int((~z).sum()), "k2": int((~z & isy[rounds]).sum())}
    return out | _held(rounds, xmat, isy, match, ok, keys, base(keys[c]), raises)


def _family(rounds: np.ndarray, xmat: np.ndarray, isy: np.ndarray, match: np.ndarray, ok: np.ndarray,
            p: float) -> float:
    """The share of shuffles (the plays dealt at random within each match's X rounds) whose best pick has a p at
    most `p`, one added above and below (module doc)."""
    rng = np.random.default_rng(config.INDICATOR_NULL_SEED)
    groups = [rounds[match[rounds] == m] for m in sorted(set(match[rounds]))]
    runs, hits = max(1, int(config.INDICATOR_APART_NULL_RUNS)), 0
    for _ in range(runs):
        y = isy.copy()
        for g in groups:
            y[g] = rng.permutation(isy[g])
        got = _pick(rounds, xmat, y, match, ok)
        hits += got is not None and got[2] <= p + 1e-12
    return (1 + hits) / (1 + runs)


def _held(rounds: np.ndarray, xmat: np.ndarray, isy: np.ndarray, match: np.ndarray, ok: np.ndarray,
          keys: list[str], z_base: str, raises: bool) -> dict:
    """The pick made without each match with X and checked on it: the rounds of the side meant to be Y (`hk_hi` of
    `hn_hi`) and of the other side, the folds and how many picked the same second sign the same way."""
    hk = np.zeros(2, dtype=int)
    hn = np.zeros(2, dtype=int)
    folds = same = 0
    for m in sorted(set(match[rounds])):
        train, test = rounds[match[rounds] != m], rounds[match[rounds] == m]
        got = _pick(train, xmat, isy, match, ok) if len(train) else None
        if got is None:
            continue
        c, up, _ = got
        folds += 1
        same += int(base(keys[c]) == z_base and up == raises)
        hi = xmat[test, c] if up else ~xmat[test, c]
        for side, sel in ((0, hi), (1, ~hi)):
            hn[side] += int(sel.sum())
            hk[side] += int((sel & isy[test]).sum())
    return {"hk_hi": int(hk[0]), "hn_hi": int(hn[0]), "hk_lo": int(hk[1]), "hn_lo": int(hn[1]), "folds": folds,
            "same": same}


def holds(s: dict) -> bool:
    """The gates (module doc): chance over the search, then the matches left out."""
    need = config.INDICATOR_APART_MIN_SIDE
    if s["hn_hi"] < need or s["hn_lo"] < need or not s["folds"] or s["p_family"] > config.INDICATOR_APART_FAMILY_P:
        return False
    gap = s["hk_hi"] / s["hn_hi"] - s["hk_lo"] / s["hn_lo"]
    return gap >= config.INDICATOR_APART_HELD_POINTS - 1e-9 and s["same"] >= config.INDICATOR_APART_SAME_SHARE * \
        s["folds"] - 1e-9


def asks(w: dict, shown: bool) -> bool:
    """A row worth splitting: listed at first, right most of the time but not nearly always, enough rounds."""
    lo, hi = config.INDICATOR_APART_PYX
    return shown and lo - 1e-9 <= w["p_yx"] <= hi + 1e-9 and w["k"] >= config.INDICATOR_APART_MIN_K


def splits(rows: list[dict], r: Rounds, n_ys: int, parents: dict[str, str | None], blocked: dict[str, set[int]],
           shown) -> list[dict]:
    """Per row that `asks` (`shown(w)`: the page lists it at first) and whose split `holds`: {"x", "y"} and the
    split (`split`)."""
    todo = [w for w in rows if asks(w, shown(w))]
    if not todo:
        return []
    keys, xmat, _ = matrix(r, n_ys)
    out = []
    for w in todo:
        s = split(r, keys, xmat, w, parents, blocked)
        if s is not None and holds(s):
            out.append({"x": w["x"], "y": w["y"]} | s)
    return out
