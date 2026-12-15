"""Reads: fixed questions a coach asks about a T side, answered for the team and for the other teams of the same
matches (the field).

A read is a cue the CTs can perceive (a grenade going off somewhere, the first duel, a T first seen on a side, a
player or the AWP seen, steps heard, the buy, a side worked with no plant at 0:50, the lurker) and what followed:
where the bomb went down, how soon, and in how many of their matches it holds. One row per round: the cue's first
time in the round. The questions are fixed before the data is looked at and every variant with enough rounds is
answered, so a count is printed as it is (nothing was picked for being strong); the ranking uses rates shrunk toward
the team's own base rate (empirical Bayes), so a 4-of-5 does not outrank a 27-of-43.

Beyond the count, a read says three things only when the rounds support it:
- the field: how often the other teams' rounds with the same cue give the same answer, and "unlike other teams"
  when the difference clears a false-discovery rate (TELLS_READ_FIELD_Q) over every read compared and is at least
  TELLS_READ_FIELD_GAP;
- an exception: one condition from a fixed menu (early, late, buy, men up or down, after a won or lost round, a mid smoke or a grenade at the
  other site within TELLS_NEAR_SEC) whose rounds give the answer much more or much less often than the rest
  (Fisher's exact test, Bonferroni over the menu); an exception can reverse the read;
- holds across maps: in how many of the matches with TELLS_READ_MAP_MIN of its rounds the answer is the usual one.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np
from scipy.special import betaln
from scipy.stats import fisher_exact

from src import config
from src.layer3_reads.tells.inputs import RoundInputs

SIDES = ("A", "B")
ANSWERS = ("A", "B", "none")       # where the bomb went down; "none": no plant
SAME = ("same", "other")           # relative reads: the plant at the site the cue named, or at the other one
RELATIVE = ("site_grenade", "swing")   # families answered relative to the site each round's cue named


@dataclass
class Row:
    key: str                # round key
    match: str
    t: float                # the cue's time in the round
    answer: str             # A / B / none
    delay: float            # seconds from the cue to the plant (inf without one)
    won: bool
    flags: dict = field(default_factory=dict)       # exception menu: name -> bool


# ── cues: (family, variant, time, the site the cue names or None) per round ──

def _first(rows: list[tuple[str, str, float, str | None]]) -> list[tuple[str, str, float, str | None]]:
    seen, out = set(), []
    for fam, var, t, named in sorted(rows, key=lambda x: x[2]):
        if (fam, var) not in seen:
            seen.add((fam, var))
            out.append((fam, var, t, named))
    return out


def cues(r: RoundInputs) -> list[tuple[str, str, float, str | None]]:
    """Every read's cue in one round, at its first time."""
    kinds = config.TELLS_READ_KINDS
    out = [("buy", r.buy, 0.0, None)]
    nade = [g for g in r.grenades if g["kind"] in kinds]
    calls = [g for g in nade if g["names"] and g["kind"] != "flash"]
    for g in calls[:1]:
        out.append(("site_grenade", "any", g["t"], g["names"]))
        out.append(("site_grenade", "early" if g["t"] <= config.TELLS_READ_EARLY_SEC else "late", g["t"], g["names"]))
    for kind in ("smoke", "molotov"):
        g = next((g for g in calls if g["kind"] == kind), None)
        if g:
            out.append(("site_grenade", f"{kind}:{'early' if g['t'] <= config.TELLS_READ_EARLY_SEC else 'late'}",
                        g["t"], g["names"]))
    out += [("grenade", f"{g['kind']}:{g['region']}", g["t"], g["names"]) for g in nade]
    if r.kills:
        k = r.kills[0]
        out.append(("first_kill", k["side"], k["t"], None))
        out.append(("first_kill", f"{k['side']}:{k['group']}", k["t"], k["group"] if k["group"] in SIDES else None))
    for s in r.sightings:
        out.append(("seen", s["group"], s["t"], s["group"] if s["group"] in SIDES else None))
        out.append(("seen_player", f"{s['who']}:{s['group']}", s["t"], s["group"] if s["group"] in SIDES else None))
        if s["item"] in ("awp", "bomb"):
            out.append(("seen_item", s["item"], s["t"], None))
            out.append(("seen_item", f"{s['item']}:{s['group']}", s["t"], s["group"] if s["group"] in SIDES else None))
    seen_at = {}
    for s in r.sightings:
        seen_at.setdefault(s["group"], s["t"])
    for cue, times in r.cues.items():
        if cue.startswith("heard:step:"):
            g = cue.split(":")[2]
            quiet = [t for t in times if t < seen_at.get(g, np.inf)]
            if quiet and g in SIDES:
                out.append(("heard", g, min(quiet), g))
    worked = _worked(r)
    if worked and r.end > config.TELLS_READ_LATE_SEC and (r.site is None or _plant_t(r) > config.TELLS_READ_LATE_SEC):
        out.append(("swing", "any", config.TELLS_READ_LATE_SEC, worked))
        out.append(("swing", worked, config.TELLS_READ_LATE_SEC, worked))
    for m in r.moves:
        if m["cls"] == "lurk":
            out.append(("lurk", f"{m['who']}:{m['group']}", m["t"], None))
    return _first(out)


def _worked(r: RoundInputs) -> str | None:
    """The side worked first: the first site grenade, else the first fight on a site's side."""
    g = next((g["names"] for g in r.grenades if g["names"] and g["kind"] != "flash"), None)
    if g:
        return g
    return next((m["group"] for m in r.moves if m["cls"] == "fight" and m["group"] in SIDES), None)


def _plant_t(r: RoundInputs) -> float:
    return float(r.proof["plant"]) if r.proof.get("plant") is not None else np.inf


def _flags(r: RoundInputs, t: float, named: str | None) -> dict:
    """The exception menu at the cue."""
    near = config.TELLS_NEAR_SEC
    men = 0
    for row in r.alive:
        if row[0] <= t:
            men = row[1] - row[2]
    close = [g for g in r.grenades if abs(g["t"] - t) <= near]
    other = [s for s in SIDES if s != named] if named else []
    return {"early": t <= config.TELLS_READ_EARLY_SEC, "late": t >= config.TELLS_READ_LATE_SEC,
            "full": r.buy == "full", "up": men > 0, "down": men < 0,
            "after_win": r.after == "win", "after_loss": r.after == "loss",
            **{f"tag:{t}": True for t in r.tags},
            "mid_smoke": any(g["kind"] == "smoke" and g["group"] == "Mid" for g in close),
            "other_site": bool(other) and any(g["names"] in other and g["kind"] != "flash" for g in close)}


def rows_of(rounds: list[RoundInputs]) -> dict[tuple[str, str], list[Row]]:
    """(family, variant) -> one row per round the cue happens in."""
    out: dict[tuple[str, str], list[Row]] = {}
    for r in rounds:
        plant = _plant_t(r)
        for fam, var, t, named in cues(r):
            answer = r.site if r.site in SIDES else "none"
            if fam in RELATIVE and answer != "none":
                answer = "same" if answer == named else "other"
            flags = _flags(r, t, named)
            if fam == "first_kill":         # the duel itself sets who is a man up: no exception in that
                flags.pop("up"), flags.pop("down")
            out.setdefault((fam, var), []).append(
                Row(r.key, r.match, t, answer, plant - t if np.isfinite(plant) else np.inf, bool(r.won), flags))
    return out


# ── one read ─────────────────────────────────────────────────────────────────

def _named(fam: str, var: str) -> str | None:
    """The site a read's cue names (None for relative reads: each round names its own)."""
    if fam in ("heard", "seen"):
        return var if var in SIDES else None
    if fam in ("first_kill", "seen_player", "seen_item") and ":" in var:
        g = var.rsplit(":", 1)[1]
        return g if g in SIDES else None
    return None


def answer_of(rows: list[Row], named: str | None, fam: str = "") -> str:
    """The read's answer: the site most of its rounds planted (the named site on a tie; for a relative read, "split"
    on a tie)."""
    options = SAME if fam in RELATIVE else SIDES
    c = Counter(r.answer for r in rows if r.answer in options)
    if not c:
        return "none"
    best = max(c.values())
    tops = [s for s in options if c[s] == best]
    if fam in RELATIVE and len(tops) > 1:
        return "split"          # as often at the named site as at the other: no direction to report
    return named if named in tops else tops[0]


def _exceptions(rows: list[Row], answer: str) -> list[dict]:
    """Menu conditions whose planted rounds land at the answer much more or much less often than the rest: an
    exception is about where the bomb goes, not whether it goes down (a man down plants less whatever the cue)."""
    rows = [r for r in rows if r.answer not in ("none",)]
    hit = np.array([r.answer == answer for r in rows])
    menu = list(dict.fromkeys(n for r in rows for n in r.flags))     # match tags are named only where they hold
    out = []
    for name in menu:
        m = np.array([r.flags.get(name, False) for r in rows])
        a, b = hit[m], hit[~m]
        if min(len(a), len(b)) < config.TELLS_SPLIT_MIN_ROWS:
            continue
        gap = a.mean() - b.mean()
        p = fisher_exact([[a.sum(), len(a) - a.sum()], [b.sum(), len(b) - b.sum()]])[1]
        if abs(gap) >= config.TELLS_SPLIT_GAP and p <= config.TELLS_SPLIT_ALPHA / len(menu):
            sub = [r for r, x in zip(rows, m) if x]
            out.append({"when": name, "n": int(len(a)), "k": int(a.sum()), "rest_n": int(len(b)), "rest_k": int(b.sum()),
                        "p": float(p), "answers": dict(Counter(r.answer for r in sub)),
                        "rounds": [r.key for r in sub]})
    return out


def _maps(rows: list[Row], answer: str) -> tuple[int, int]:
    by: dict[str, list[bool]] = {}
    for r in rows:
        by.setdefault(r.match, []).append(r.answer == answer)
    used = [v for v in by.values() if len(v) >= config.TELLS_READ_MAP_MIN]
    return sum(np.mean(v) >= 0.5 for v in used), len(used)


def read(fam: str, var: str, rows: list[Row], field_rows: list[Row] | None) -> dict:
    """One read: the answer, its counts, timing, maps, exceptions, the field's answer to the same cue."""
    named = _named(fam, var)
    answer = answer_of(rows, named, fam)
    options = SAME if fam in RELATIVE else SIDES
    counts = Counter(r.answer for r in rows)
    hits = [r for r in rows if r.answer == answer]
    delays = [r.delay for r in hits if np.isfinite(r.delay)]
    k_maps, m_maps = _maps(rows, answer)
    wrong = sum(r.answer in options and r.answer != answer for r in rows)
    out = {"family": fam, "variant": var, "named": named, "answer": answer, "n": len(rows), "k": len(hits),
           "wrong": wrong, "planted": len(hits) + wrong,
           "counts": {a: counts.get(a, 0) for a in options + ("none",)}, "won": sum(r.won for r in rows),
           "when": float(np.median([r.t for r in rows])),
           "delay": [round(float(x), 1) for x in np.percentile(delays, [25, 50, 75])] if delays else None,
           "maps": [int(k_maps), int(m_maps)], "exceptions": _exceptions(rows, answer),
           "rounds": [{"round": r.key, "t": round(r.t, 1), "answer": r.answer, "won": r.won,
                       "after_s": round(r.delay, 1) if np.isfinite(r.delay) else None} for r in rows]}
    if field_rows:
        k = sum(r.answer == answer for r in field_rows)
        out["field"] = {"n": len(field_rows), "k": k, "planted": k + sum(r.answer in options and r.answer != answer
                                                                          for r in field_rows),
                        "counts": dict(Counter(r.answer for r in field_rows))}
    return out


# ── the whole set: field comparison, shrinkage, ranking ──────────────────────

_PERSONAL = ("seen_player", "lurk")     # variants named after the team's own players: no field to compare with


def reads(rounds: list[RoundInputs], field_rounds: list[RoundInputs] | None = None, seed: int = 0) -> list[dict]:
    """Every read with TELLS_READ_MIN_ROUNDS of the team's rounds, compared with the field, shrunk, ranked."""
    mine, theirs = rows_of(rounds), rows_of(field_rounds or [])
    out = [read(fam, var, rows, None if fam in _PERSONAL else theirs.get((fam, var)))
           for (fam, var), rows in mine.items() if len(rows) >= config.TELLS_READ_MIN_ROUNDS]
    base = Counter(r.site if r.site in SIDES else "none" for r in rounds)
    for x in out:
        # the rate the answer has without the cue: its site's share of all rounds; for a relative read, the chance a
        # plant lands at one given site (the larger site's share: the most a cue naming nothing could get right)
        x["base"] = (max(base[s] for s in SIDES) if x["family"] in RELATIVE else base[x["answer"]]) / max(len(rounds), 1)
    _compare(out, np.random.default_rng(seed))
    _shrink(out)
    out.sort(key=lambda x: -x["shrunk"])
    return out


def _compare(out: list[dict], rng: np.random.Generator) -> None:
    """Team vs field on each read where both planted in TELLS_READ_MIN_ROUNDS of its rounds: how often the plant is
    the read's answer (not the other site), P(team's share above the field's) from Beta posteriors (Jeffreys prior),
    two-sided, then Benjamini-Hochberg over every read compared. Plants, not rounds: a team that wins more fights
    plants more, which says nothing about whether the cue is honest."""
    least = config.TELLS_READ_MIN_ROUNDS
    pairs = [x for x in out if x.get("field") and x["planted"] >= least and x["field"]["planted"] >= least]
    ps = []
    for x in pairs:
        f = x["field"]
        a = rng.beta(x["k"] + 0.5, x["wrong"] + 0.5, config.TELLS_READ_DRAWS)
        b = rng.beta(f["k"] + 0.5, f["planted"] - f["k"] + 0.5, config.TELLS_READ_DRAWS)
        up = float((a > b).mean())
        ps.append(min(1.0, 2 * min(up, 1 - up)))
    q = _bh(np.array(ps))
    for x, p, qq in zip(pairs, ps, q):
        gap = x["k"] / x["planted"] - x["field"]["k"] / x["field"]["planted"]
        x["field"].update(p=float(p), q=float(qq), gap=float(gap),
                          differs=bool(qq <= config.TELLS_READ_FIELD_Q and abs(gap) >= config.TELLS_READ_FIELD_GAP))


def _bh(p: np.ndarray) -> np.ndarray:
    if not len(p):
        return p
    order = np.argsort(p)
    q = p[order] * len(p) / np.arange(1, len(p) + 1)
    q = np.minimum.accumulate(q[::-1])[::-1]
    out = np.empty_like(q)
    out[order] = np.minimum(q, 1.0)
    return out


def _shrink(out: list[dict]) -> None:
    """Each read's rate shrunk toward the team's base rate of its answer: beta-binomial with the strength kappa
    fitted by marginal likelihood over all reads (empirical Bayes). `shrunk` ranks; the page prints the counts."""
    if not out:
        return
    k = np.array([x["k"] for x in out], dtype=float)
    n = np.array([x["n"] for x in out], dtype=float)
    p0 = np.clip(np.array([x["base"] for x in out]), *config.TELLS_READ_PRIOR_CLIP)
    grid = np.exp(np.linspace(np.log(0.5), np.log(500), 200))
    ll = [float((betaln(k + s * p0, n - k + s * (1 - p0)) - betaln(s * p0, s * (1 - p0))).sum()) for s in grid]
    kappa = float(grid[int(np.argmax(ll))])
    for x, ki, ni, pi in zip(out, k, n, p0):
        x["shrunk"] = float((ki + kappa * pi) / (ni + kappa))
        x["kappa"] = kappa
