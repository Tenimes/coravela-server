"""The open tell search: which cues the CTs could perceive say what the Ts do next, beyond what the CTs already knew.
It feeds the reads (src/layer3_reads/tells/reads.py, the coach's fixed questions) with leads to check; it does not talk to the
coach directly.

Unit: the round. For a cue (group level only: a T seen on the B side, a smoke going off in mid, steps heard at A,
the AWP seen, the first kill...), each round it happens in gives one row, at the cue's first time in the round. The
row's outcome, per class (push, fight, rotate, lurk, plant: TELLS_CLASSES), is the direction of the next event of that
class from TELLS_LEAD_SEC to TELLS_HORIZON_SEC after the cue (a push counts when it reaches the group it ends in).

Beyond what the CTs knew: a baseline model (softmax regression, per class) predicts that outcome from the CTs' own
knowledge at the same moment: where the fog puts the Ts (share of their likelihood per group), the groups they saw a T
in within TELLS_FRESH_SEC, the site the last site grenade named, how busy the round is (T grenades in the last
TELLS_FRESH_SEC, time since the last one), the round clock, men alive, the T buy. It learns from moments every
TELLS_MOMENT_SEC of the team's rounds and is cross-fitted: a row is predicted by a model fitted on the other matches.
The cue's rounds are tested against that expectation: observed hits O against the sum E of the baseline's
probabilities, one-sided exact (Poisson-binomial) p, either way ("goes there" more often, "does not go there" less
often, judged on the rounds where the event came at all). A cue needs TELLS_JUDGE_MIN_ROUNDS rounds.

An exception is one condition (early / late, full buy, men up / down, after a won / lost round, another cue within TELLS_FRESH_SEC before or
TELLS_NEAR_SEC after) whose rounds go the tell's way much more or much less often than the rest (Fisher, Bonferroni
over the conditions tried); it may reverse the tell.

Against chance: the whole search (baselines refitted) is rerun TELLS_NULL_RUNS times with each round's events handed
to another round of the same match. Per tell: `chance` (the share of runs where the same cue and class reached as low
a p: pays for the direction), `family` (the share of runs where ANY pair did: pays for the whole search) and `q` (the
false-discovery rate at that p: null pairs per run reaching it over real pairs reaching it). Held out: on each match,
whether the other matches alone find the tell, and how it does on that match's rounds. The field (the other teams of
the same matches): how often their rounds with the same cue went the same way.
"""
from __future__ import annotations

import multiprocessing
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import minimize
from scipy.stats import fisher_exact

from src import config
from src.layer3_reads.tells.inputs import RoundInputs

BUYS = ("pistol", "eco", "force")          # full buy is the reference
_COARSE = ("seen", "util", "flying", "heard")   # cue kinds whose last part is a place: kept at group level only


@dataclass
class Table:
    rounds: list[RoundInputs]
    groups: list[str]                  # fog groups (features)
    dirs: list[str]                    # event directions; outcome index len(dirs) = no such event in the window
    match: np.ndarray                  # (R,) match index per round
    grid_rnd: np.ndarray               # (G,) round of each baseline moment
    grid_t: np.ndarray
    grid_x: np.ndarray                 # (G, F)
    cues: list[str]
    row_cue: np.ndarray                # (N,) cue index of each cue row
    row_rnd: np.ndarray
    row_t: np.ndarray
    row_x: np.ndarray                  # (N, F)
    with_cues: list[str]               # cues an exception may name (TELLS_SPLIT_MIN_ROWS rounds or more)
    row_with: np.ndarray               # (N, W) those within TELLS_FRESH_SEC before or TELLS_NEAR_SEC after the row
    ctx: dict                          # name -> (N,) clock, buy, men
    y: dict = field(default_factory=dict)       # class -> ((G,) grid outcome, (N,) row outcome, (N,) delay)
    expect: dict = field(default_factory=dict)  # class -> (N, K) baseline probabilities, cross-fitted
    expect_grid: dict = field(default_factory=dict)  # class -> (G, K) the same for the baseline moments
    fold: dict = field(default_factory=dict)    # (match, class) -> (N, K) cross-fitted without that match too
    start: dict = field(default_factory=dict)   # (class, match, without) -> the real data's weights: the nulls' refits
                                                # start there (same optimum, a fraction of the steps)


def coarse(cue: str, groups: set[str]) -> bool:
    """A cue the open search asks about: place cues at group level only (region cues are the reads' business)."""
    kind = cue.split(":", 1)[0]
    return kind not in _COARSE or cue.rsplit(":", 1)[1] in groups


def _at(series: list[tuple], t: float, default):
    val = default
    for row in series:
        if row[0] > t:
            break
        val = row[1:] if len(row) > 2 else row[1]
    return val


def _fresh(times: list[float], t: float) -> bool:
    return any(t - config.TELLS_FRESH_SEC < x <= t for x in times)


def _near(times: list[float], t: float) -> bool:
    return any(t - config.TELLS_FRESH_SEC < x <= t + config.TELLS_NEAR_SEC for x in times)


def _mass_at(r: RoundInputs, t: float) -> dict:
    """The fog's group shares at the first step at or after t: a step folds in what happened since the one before, so
    the first one after a cue is the CTs' picture with the cue's sighting or sound in it."""
    for tm, m in r.mass:
        if tm >= t:
            return m
    return r.mass[-1][1] if r.mass else {}


def _features(r: RoundInputs, t: float, groups: list[str]) -> np.ndarray:
    """What the CTs know at t: fog share per group, groups a T was seen in lately, the site the last site grenade
    named, how busy the round is, clock, men, buy."""
    mass = _mass_at(r, t)
    seen = [_fresh(r.cues.get(f"seen:{g}", []), t) for g in groups]
    done = [g for g in r.grenades if g["t"] <= t]
    named = next((g["names"] for g in reversed(done) if g["names"]), None)
    recent = sum(t - g["t"] < config.TELLS_FRESH_SEC for g in done)
    since = t - done[-1]["t"] if done else t
    ts, cts = _at(r.alive, t, (5, 5))
    return np.array([mass.get(g, 0.0) for g in groups] + seen + [named == "A", named == "B", recent / 5,
                     since / config.GAME_ROUND_TIME_SEC, t / config.GAME_ROUND_TIME_SEC, ts / 5, cts / 5]
                    + [r.buy == b for b in BUYS], dtype=float)


def _outcome(events: list[tuple], t: float, cls: str, dirs: list[str]) -> tuple[int, float]:
    lo, hi = t + config.TELLS_LEAD_SEC[cls], t + config.TELLS_HORIZON_SEC[cls]
    for te, c, g in events:
        if c == cls and lo <= te <= hi and g in dirs:
            return dirs.index(g), te - t
    return len(dirs), np.inf


def table(rounds: list[RoundInputs]) -> Table:
    """Baseline moments and cue rows of the rounds, with outcomes and cross-fitted baselines. Needs two matches or
    more: a row's baseline is fitted on the other matches only."""
    if len({r.match for r in rounds}) < 2:
        raise ValueError("the tell engine needs rounds from at least two matches (the baseline is fitted across them)")
    groups = sorted({g for r in rounds for _, m in r.mass for g in m})
    dirs = sorted({d for r in rounds for _, _, d in r.events})
    matches = sorted({r.match for r in rounds})
    every = {c for r in rounds for c in r.cues if coarse(c, set(groups))}
    count = {c: sum(c in r.cues for r in rounds) for c in every}
    cues = sorted(c for c in every if count[c] >= config.TELLS_JUDGE_MIN_ROUNDS)
    with_cues = sorted(c for c in every if count[c] >= config.TELLS_SPLIT_MIN_ROWS)
    grid = [(i, float(t)) for i, r in enumerate(rounds)
            for t in np.arange(config.TELLS_MOMENT_SEC, r.end, config.TELLS_MOMENT_SEC)]
    rows = [(c, i, min(r.cues[cue])) for c, cue in enumerate(cues) for i, r in enumerate(rounds) if cue in r.cues]
    near = np.array([[_near(rounds[i].cues.get(o, []), t) for o in with_cues] for _, i, t in rows],
                    dtype=bool).reshape(len(rows), len(with_cues))
    feats = lambda pairs: np.array([_features(rounds[i], t, groups) for i, t in pairs]).reshape(len(pairs), -1)  # noqa: E731
    tb = Table(rounds, groups, dirs, np.array([matches.index(r.match) for r in rounds]),
               np.array([g[0] for g in grid], dtype=int), np.array([g[1] for g in grid]), feats(grid), cues,
               np.array([x[0] for x in rows], dtype=int), np.array([x[1] for x in rows], dtype=int),
               np.array([x[2] for x in rows]), feats([(i, t) for _, i, t in rows]), with_cues, near,
               {"clock": np.array([x[2] for x in rows]), "buy": np.array([rounds[i].buy for _, i, _ in rows]),
                "men": np.array([(lambda a: a[0] - a[1])(_at(rounds[i].alive, t, (5, 5))) for _, i, t in rows]),
                "after": np.array([str(rounds[i].after) for _, i, _ in rows]),
                "tags": [rounds[i].tags for _, i, _ in rows]})
    outcomes(tb, lambda i: rounds[i].events)
    return tb


def outcomes(tb: Table, events_of) -> None:
    """Every class's outcome for the grid and the cue rows (events_of(i): round i's events), and the baselines."""
    for cls in config.TELLS_CLASSES:
        g = [_outcome(events_of(int(i)), t, cls, tb.dirs) for i, t in zip(tb.grid_rnd, tb.grid_t)]
        r = [_outcome(events_of(int(i)), t, cls, tb.dirs) for i, t in zip(tb.row_rnd, tb.row_t)]
        tb.y[cls] = (np.array([x[0] for x in g], dtype=int), np.array([x[0] for x in r], dtype=int),
                     np.array([x[1] for x in r], dtype=float))
        tb.expect[cls], tb.expect_grid[cls] = _crossfit(tb, cls)
    tb.fold = {}


# ── the baseline: what the CTs' own knowledge predicts ───────────────────────

def _softmax_fit(x: np.ndarray, y: np.ndarray, k: int, start: np.ndarray | None = None) -> np.ndarray:
    """Multinomial logistic regression with an L2 penalty (TELLS_BASELINE_L2); returns (F + 1, k) weights. The loss
    is convex, so `start` changes how many steps it takes, not where it ends."""
    xb = np.c_[np.ones(len(x)), x]
    onehot = np.eye(k)[y]
    lam = config.TELLS_BASELINE_L2

    def loss(w: np.ndarray) -> tuple[float, np.ndarray]:
        w = w.reshape(xb.shape[1], k)
        p = _probs(xb @ w)
        grad = xb.T @ (p - onehot) / len(x)
        grad[1:] += 2 * lam * w[1:]
        return float(-(onehot * np.log(p + 1e-12)).sum() / len(x) + lam * (w[1:] ** 2).sum()), grad.ravel()

    w0 = np.zeros(xb.shape[1] * k) if start is None else start.ravel()
    return minimize(loss, w0, jac=True, method="L-BFGS-B").x.reshape(xb.shape[1], k)


def _probs(z: np.ndarray) -> np.ndarray:
    z = z - z.max(axis=1, keepdims=True)
    p = np.exp(z)
    return p / p.sum(axis=1, keepdims=True)


def _crossfit(tb: Table, cls: str, without: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """((N, K), (G, K)) baseline probabilities of each cue row and baseline moment, each from a model fitted on the
    other matches' moments (and never on match `without`, whose own rows are left at 0)."""
    k = len(tb.dirs) + 1
    y = tb.y[cls][0]
    rows, grid = np.zeros((len(tb.row_rnd), k)), np.zeros((len(tb.grid_rnd), k))
    gm, rm = tb.match[tb.grid_rnd], tb.match[tb.row_rnd]
    for m in np.unique(tb.match):
        if m == without:
            continue
        key = (cls, int(m), without)
        w = _softmax_fit(tb.grid_x[(gm != m) & (gm != without)], y[(gm != m) & (gm != without)], k, tb.start.get(key))
        tb.start.setdefault(key, w)          # the first fit is on the real outcomes
        rows[rm == m] = _probs(np.c_[np.ones((rm == m).sum()), tb.row_x[rm == m]] @ w)
        grid[gm == m] = _probs(np.c_[np.ones((gm == m).sum()), tb.grid_x[gm == m]] @ w)
    return rows, grid


# ── one tell ─────────────────────────────────────────────────────────────────

def tail(probs: np.ndarray, k: int, upper: bool = True) -> float:
    """P(at least k successes) (upper) or P(at most k) for independent trials with these probabilities
    (Poisson-binomial, exact)."""
    dist = np.zeros(len(probs) + 1)
    dist[0] = 1.0
    for p in probs:
        dist[1:] = dist[1:] * (1 - p) + dist[:-1] * p
        dist[0] *= 1 - p
    return float(min(1.0, dist[k:].sum() if upper else dist[:k + 1].sum()))


def came(tb: Table, rows: np.ndarray, cls: str) -> np.ndarray:
    """The rows whose window held an event of the class (a "does not go there" tell is judged on these only)."""
    return rows[tb.y[cls][1][rows] < len(tb.dirs)]


def judge(tb: Table, rows: np.ndarray, cls: str, d: int, sign: int = 1, expect: np.ndarray | None = None) -> dict:
    """The rows' next `cls` toward `d` against the CTs' own expectation (`expect`: (N, K), default the table's): more
    often than expected (sign 1, "goes there") or less often (sign -1, "does not go there")."""
    probs = tb.expect[cls] if expect is None else expect
    if sign < 0:
        # judged on the rounds where the event came at all (a round without one says nothing about where it would
        # have gone), against the baseline's odds given that it comes
        rows = came(tb, rows, cls)
        e = probs[rows, d] / np.maximum(1.0 - probs[rows, len(tb.dirs)], 1e-9)
    else:
        e = probs[rows, d]
    hit = tb.y[cls][1][rows] == d
    k = int(hit.sum())
    if sign > 0:
        p = tail(e, k, upper=True) if k >= config.TELLS_MIN_HITS else 1.0
    else:
        p = tail(e, k, upper=False) if len(rows) else 1.0
    return {"k1": k, "n1": int(len(rows)), "expected": float(e.sum()), "p": p, "sign": sign,
            "rows": rows, "hits": rows[hit], "delays": tb.y[cls][2][rows][hit]}


def conditions(tb: Table, rows: np.ndarray) -> list[tuple[str, np.ndarray]]:
    """The exception menu over these rows (masks over all rows): early / late, full buy, men up / down, after a won /
    lost round (Aurelio's triggers: what the last round did to them), each other cue
    seen with the cue in TELLS_SPLIT_MIN_ROWS of its rounds."""
    clock, buy, men, after = tb.ctx["clock"], tb.ctx["buy"], tb.ctx["men"], tb.ctx["after"]
    out = [("early", clock <= config.TELLS_READ_EARLY_SEC), ("late", clock >= config.TELLS_READ_LATE_SEC),
           ("full", buy == "full"), ("men>0", men > 0), ("men<0", men < 0),
           ("after_win", after == "win"), ("after_loss", after == "loss")]
    tags = tb.ctx["tags"]
    for tag in sorted({t for ts in tags for t in ts}):          # the match tags (opponent tier, match type)
        out.append((f"tag:{tag}", np.array([tag in ts for ts in tags], dtype=bool)))
    own = tb.cues[tb.row_cue[rows[0]]] if len(rows) else None
    for o in np.flatnonzero(tb.row_with[rows].sum(axis=0) >= config.TELLS_SPLIT_MIN_ROWS):
        if tb.with_cues[o] != own:
            out.append((f"with:{tb.with_cues[o]}", tb.row_with[:, o]))
    return out


def exception(tb: Table, rows: np.ndarray, cls: str, d: int, sign: int) -> dict | None:
    """The menu condition whose rounds differ most from the rest in how often the tell's event goes its way (Fisher's
    exact test), when the difference is at least TELLS_SPLIT_GAP and its p clears TELLS_SPLIT_ALPHA over the
    conditions tried. It may reverse the tell."""
    if sign < 0:
        rows = came(tb, rows, cls)
    hit = tb.y[cls][1][rows] == d
    menu = conditions(tb, rows)
    best = None
    for name, mask in menu:
        m = mask[rows]
        a, b = hit[m], hit[~m]
        if min(len(a), len(b)) < config.TELLS_SPLIT_MIN_ROWS:
            continue
        gap = float(a.mean() - b.mean())
        p = float(fisher_exact([[a.sum(), len(a) - a.sum()], [b.sum(), len(b) - b.sum()]])[1])
        if abs(gap) >= config.TELLS_SPLIT_GAP and p <= config.TELLS_SPLIT_ALPHA / len(menu) \
                and (best is None or p < best["p"]):
            best = {"when": name, "n": int(len(a)), "k": int(a.sum()), "rest_n": int(len(b)), "rest_k": int(b.sum()),
                    "p": p, "rows": rows[m]}
    return best


# ── the whole search, against chance and held out ────────────────────────────

def found(tb: Table) -> list[dict]:
    """Every tell (a cue, a class, a direction, either way) with p below TELLS_ROOT_MAX_P."""
    out = []
    for c, cue in enumerate(tb.cues):
        rows = np.flatnonzero(tb.row_cue == c)
        for cls in config.TELLS_CLASSES:
            for d in range(len(tb.dirs)):
                for sign in (1, -1):
                    j = judge(tb, rows, cls, d, sign)
                    if j["p"] < config.TELLS_ROOT_MAX_P:
                        out.append({"cue": cue, "c": c, "cls": cls, "d": d, **j})
    return out


def _swap(tb: Table, rng: np.random.Generator) -> dict[int, int]:
    """Each round's events handed to another round of the same match."""
    swap = {}
    for m in np.unique(tb.match):
        idx = np.flatnonzero(tb.match == m)
        swap.update(zip(idx.tolist(), rng.permutation(idx).tolist()))
    return swap


def _lowest(tb: Table) -> dict:
    low: dict = {}
    for t in found(tb):
        k = (t["cue"], t["cls"])
        low[k] = min(low.get(k, 1.0), t["p"])
    return low


_JOB: dict = {}          # the table and tells the null workers read


def _init(tb: Table, tells: list[dict]) -> None:
    _JOB.update(tb=tb, tells=tells)


def _null_runs(job: tuple[int, int]) -> tuple[list[dict], np.ndarray]:
    """`runs` shuffled searches, seeded: each run's lowest p per cue and class, and how many of each tell's rounds went
    its way."""
    runs, seed = job
    tb, tells = _JOB["tb"], _JOB["tells"]
    rng = np.random.default_rng(seed)
    real = (dict(tb.y), dict(tb.expect), dict(tb.expect_grid))
    lows, went = [], np.zeros(len(tells))
    for _ in range(runs):
        swap = _swap(tb, rng)
        outcomes(tb, lambda i: tb.rounds[swap[i]].events)
        went += [(tb.y[t["cls"]][1][t["rows"]] == t["d"]).sum() for t in tells]
        lows.append(_lowest(tb))
    tb.y, tb.expect, tb.expect_grid = real
    tb.fold = {}
    return lows, went


def _pool(workers: int, tb: Table, tells: list[dict]):
    """A pool whose workers hold the table: forked where the platform can (they share the parent's memory), else
    spawned with the table handed to each once (Windows)."""
    method = "fork" if "fork" in multiprocessing.get_all_start_methods() else "spawn"
    return multiprocessing.get_context(method).Pool(workers, initializer=_init, initargs=(tb, tells))


def chance(tb: Table, tells: list[dict], runs: int, seed: int) -> None:
    """Each tell's `chance` (same cue and class as low in the shuffles), `family` (any pair as low), `q` (the
    false-discovery rate at its p) and `shuffled` (how many of its rounds went its way, on average, in the shuffles:
    what follows that moment of a round anyway). The table is left as it was."""
    workers = max(1, min(config.TELLS_WORKERS, runs))
    share = [runs // workers + (1 if w < runs % workers else 0) for w in range(workers)]
    jobs = [(n, seed * 1000 + w) for w, n in enumerate(share) if n]
    if workers > 1:
        with _pool(workers, tb, tells) as pool:
            done = pool.map(_null_runs, jobs)
    else:
        _init(tb, tells)
        try:
            done = [_null_runs(j) for j in jobs]
        finally:
            _JOB.clear()
    lows = [low for d in done for low in d[0]]
    went = sum(d[1] for d in done) if done else np.zeros(len(tells))
    real = {}
    for t in tells:
        k = (t["cue"], t["cls"])
        real[k] = min(real.get(k, 1.0), t["p"])
    least = [min(low.values(), default=1.0) for low in lows]
    for t, w in zip(tells, went):
        k = (t["cue"], t["cls"])
        t["chance"] = float((1 + sum(low.get(k, 1.0) <= t["p"] for low in lows)) / (1 + len(lows)))
        t["family"] = float((1 + sum(x <= t["p"] for x in least)) / (1 + len(lows)))
        null = float(np.mean([sum(v <= t["p"] for v in low.values()) for low in lows])) if lows else 0.0
        t["q"] = float(min(1.0, null / max(1, sum(v <= t["p"] for v in real.values()))))
        t["shuffled"] = float(w / runs) if runs else float("nan")
    _monotone(tells)


def _monotone(tells: list[dict]) -> None:
    """q never smaller for a larger p (the step-up rule)."""
    order = sorted(tells, key=lambda t: -t["p"])
    low = 1.0
    for t in order:
        low = min(low, t["q"])
        t["q"] = low


def _fold(tb: Table, m: int, cls: str) -> np.ndarray:
    """(N, K) baselines for the rows of every match but m, fitted without m's moments (cached)."""
    if (m, cls) not in tb.fold:
        tb.fold[(m, cls)] = _crossfit(tb, cls, without=m)[0]
    return tb.fold[(m, cls)]


def held_out(tb: Table, tell: dict) -> tuple[int, int, float]:
    """(hits, rounds, expected) on each match where the other matches alone found this tell (its p below
    TELLS_ROOT_MAX_P there, with baselines that never saw that match), counted on that match's rounds (for "does not
    go there", the rounds where the event came)."""
    if len(np.unique(tb.match)) < 3:      # two matches: the other one alone leaves the training baseline no moments
        return 0, 0, 0.0
    rows = np.flatnonzero(tb.row_cue == tell["c"])
    if tell["sign"] < 0:
        rows = came(tb, rows, tell["cls"])
    rm = tb.match[tb.row_rnd[rows]]
    cls, d, sign = tell["cls"], tell["d"], tell["sign"]
    k = n = 0
    e = 0.0
    for m in np.unique(rm):
        train, test = rows[rm != m], rows[rm == m]
        fold = _fold(tb, m, cls)
        if judge(tb, train, cls, d, sign, fold)["p"] >= config.TELLS_ROOT_MAX_P:
            continue
        probs = tb.expect[cls][test]
        ex = probs[:, d] / np.maximum(1.0 - probs[:, len(tb.dirs)], 1e-9) if sign < 0 else probs[:, d]
        k, n, e = k + int((tb.y[cls][1][test] == d).sum()), n + len(test), e + float(ex.sum())
    return k, n, e


def field_rate(rounds: list[RoundInputs], tell: dict, dirs: list[str]) -> tuple[int, int]:
    """(went there, rounds) over the field's rounds with the same cue: the same outcome window; for "does not go
    there", over the rounds where the event came."""
    k = n = 0
    for r in rounds:
        if tell["cue"] not in r.cues:
            continue
        d, _ = _outcome(r.events, min(r.cues[tell["cue"]]), tell["cls"], dirs)
        if tell["sign"] < 0 and d == len(dirs):
            continue
        n += 1
        k += int(d == tell["d"])
    return k, n


def search(rounds: list[RoundInputs], runs: int | None = None, seed: int = 0, held: bool = True,
           field_rounds: list[RoundInputs] | None = None) -> tuple[list[dict], Table]:
    """Every tell, against chance, with its exception, held out (unless `held` is False: the validation leaves
    matches out itself) and the field's rate, ranked by q then p."""
    tb = table(rounds)
    tells = found(tb)
    chance(tb, tells, config.TELLS_NULL_RUNS if runs is None else runs, seed)
    where = {c: g for r in rounds for c, g in r.where.items()}
    for t in tells:
        t["held_k"], t["held_n"], t["held_e"] = held_out(tb, t) if held else (0, 0, 0.0)
        t["dir"] = tb.dirs[t["d"]]
        g = where.get(t["cue"])
        t["obvious"] = g is not None and (g == t["dir"]) == (t["sign"] > 0)
        t["exception"] = exception(tb, np.flatnonzero(tb.row_cue == t["c"]), t["cls"], t["d"], t["sign"])
        t["field_k"], t["field_n"] = field_rate(field_rounds or [], t, tb.dirs)
    tells.sort(key=lambda t: (t["q"], t["p"], -t["n1"]))
    return tells, tb
