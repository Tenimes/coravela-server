"""Situation search (designs/analyst_design.md section 4): a board, a replay moment or interval, a play or a round
moment -> the real moments of the team's rounds that looked most like it, one per round, closest first, each with
what happened next. The engine matches; the narrator tells it.

    search(team_id, query, k=None, side=None, team="scouted", include_self=None, opponents=None, keys=None,
           buy=None, opp_buy=None, include_pistols=False, util_side=None)
        -> {"columns": [...], "rows": [{column: value}], "keys": [round key per row], "explain": {...}}

The query (similar_query.py) is read as formations: per side, how many living players stand in each of formation
matching's areas (src/layer3_reads/playmatch/formation.py). The candidates are every round of the searched team on
the searched side (similar_cache.py: the plays' formations at every sample, cached per team), each at every
CHAT_SIMILAR_STEP_SEC within CHAT_SIMILAR_WINDOW_SEC of the query's clock (the whole round when it has none; then a
candidate's formation is read over the FORMATION_HOLD_SEC from it, formation matching's hold, so a formation passed
through on the way is no match). Like is compared with like first (similar_filter.py): only moments in the query's
phase (before / after the plant; after it, aligned on the time since the plant), only rounds on the query's buy (a
moment's own team buy; a board or a play: full buys, the opponent's too where known), no pistol or post-pistol round
unless asked. At each candidate moment c:

    formation  formation.py's distance (EMD over the living players' shares, ground cost NavMesh travel between the
               areas' anchors / FORMATION_SCALE_U): the mean distance a living player would move, in [0, 1]; over the
               sides the query shows (an interval: also over its samples, compared in step), weighted: a moment's
               other side (not the asking side, below) weighs CHAT_SIMILAR_W_OTHER_SIDE, as it came with the moment
               rather than being asked about
    utility    the asking side's grenades: the scouted team's side in a moment (the searched side; `util_side` T, CT
               or "both" to choose), a board's of the sides it shows (a grenade without a thrower counts for any);
               the query's against the round's landed around c (a moment's
               window CHAT_SIMILAR_UTIL_BEFORE_SEC / _AFTER_SEC; an interval's own length): paired one to one at the
               least cost, same kind and area 0, same kind another area CHAT_SIMILAR_UTIL_OTHER_AREA, a query
               grenade without a pair or a round grenade of a kind the query shows without one 1, over the items
               (pairs + unpaired), in [0, 1]; 0 when the query shows no grenade (it says nothing about utility)
    time       |c - the query's t| / CHAT_SIMILAR_TIME_SCALE_SEC (0 without a clock)
    men        |living players - the query's| / TEAM_SIZE, over the sides shown, weighted as formation

    distance   = formation + W_UTIL x utility + W_TIME x time + W_MEN x men    (CHAT_SIMILAR_W_*; a moment's or an
                 interval's utility weighs CHAT_SIMILAR_W_UTIL_MOMENT: its grenades came with it, not chosen)
    closeness  = exp(-distance / CHAT_SIMILAR_CLOSE_SCALE): 1 the same, 0.37 at distance CLOSE_SCALE (one of five
                 players moved from A site to B site), 0.14 at twice that
    positions  = exp(-formation / CHAT_SIMILAR_CLOSE_SCALE): the same for where the players stood only (the asking
                 side's formation when the query shows it, as a moment does; else the sides compared), so "same
                 positions, other grenades" reads as a high positions beside a lower closeness
    percentile = the share of all the searched candidate moments (every round's, not only the best) closer than
                 this one: the match against the team's own spread
    alike      = the closeness in words (`alike`, CHAT_SIMILAR_ALIKE): the first tier whose positions floor the row
                 reaches AND whose percentile ceiling it stays under

The best moment per round is kept (ties: nearer the query's clock, or a play's setup moment, then earlier). The rows
are ordered by one score that agrees with their words: the alike tier first (very close > close > loosely alike >
not alike), then the distance (closeness), then nearer the query's clock, then the key; so a "close" row never stands
below a "loosely alike" one, and within a word the closer comes first. Rounds left out for the opponent's buy alone
are still scored: `explain.left_out_closer` names the closest of those that would rank above the top row (its key,
alike, closeness, the opponent's buy classes), so the narrator can say a closer round was left out and the search
rerun with `opp_buy="any"`. `explain.left_out` counts "buy" (the searched team's), "opp_buy" (the opponent's),
"pistol" and "phase" apart; `explain.searched_by_opponent` the rounds searched per the scouted team's opponent (in the field scope: per
searched team). `team`: "scouted" the team's own
rounds; "field" their opponents' rounds in the same demos (the other team in each, on the searched side); "own" the
rounds of the workspace team marked as ours (team.json "own": true). A moment's own round is left out unless
`include_self` (a board's and a play's are kept: finding them is the point).

    python -m src.app.analyst.similar --team workspace/teams/fut/team.json --key <key> --t 30 [--team-scope field]"""
from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

from src import config
from src.app import workspace
from src.app.analyst import similar_cache as sc
from src.app.analyst import similar_filter as sf
from src.app.analyst import similar_next
from src.app.analyst.similar_cache import OTHER, SimilarError
from src.app.analyst.similar_query import Query, parse
from src.clock import clock
from src.layer3_reads.playmatch import formation as fm

SCOPES = ("scouted", "field", "own")
COLUMNS = {
    "key": "the round, \"<match>:<round>\"",
    "label": "the round as the app names it",
    "t": "the matched moment, seconds since freeze end",
    "clock": "the round clock at t (src/clock.py; after the plant, the time since it)",
    "alike": "the closeness in words: very close, close, loosely alike, not alike (CHAT_SIMILAR_ALIKE: positions "
             "and percentile)",
    "closeness": "exp(-distance / CHAT_SIMILAR_CLOSE_SCALE): 1 the same situation, 0.37 one player of five moved "
                 "from A site to B site",
    "positions": "exp(-formation / CHAT_SIMILAR_CLOSE_SCALE): closeness of where the asking side stood only",
    "percentile": "the share of the searched candidate moments closer than this one (0 none closer)",
    "distance": "formation + W_UTIL x utility + W_TIME x time + W_MEN x men",
    "formation": "where the players stood: the mean distance a living player would move (0..1, NavMesh), the mean "
                 "over the sides compared",
    "formation_T": "the Ts' part of formation (null when the query shows no T)",
    "formation_CT": "the CTs' part of formation (null when the query shows no CT)",
    "utility": "the grenades' cost (0..1; 0 when the query shows none)",
    "time": "|clock difference| / CHAT_SIMILAR_TIME_SCALE_SEC",
    "men": "men-alive difference / TEAM_SIZE (mean over the sides compared)",
    "team": "the searched team",
    "opponent": "who they played",
    "side": "the searched team's side in the round",
    "stood": "where each compared side's living players stood at t, by area",
    "smokes": "the asking side's smokes landed in the utility window around t, by area (null: none)",
    "buy": "the searched team's buy in the round (pistol, eco, half, force, full)",
    "opp_buy": "their opponent's buy",
    "alive_us": "the searched team's living players at t",
    "alive_them": "their opponent's living players at t",
    "first_kill": "the round's first kill after t, and how many seconds after",
    "hit_site": "the site the round's T side hit",
    "plant": "the plant: its site and how many seconds after t (or already down)",
    "won": "the searched team won the round",
    "next": "what happened next in a short line, in time order: the first death after t (whose player, where), the "
            "hit and the plant, every time as seconds after t (the result is won's; who killed him first_kill's)",
}


def search(team_id: str, query: object, k: int | None = None, side: str | None = None, team: str = "scouted",
           include_self: bool | None = None, opponents: list[str] | None = None,
           keys: list[str] | None = None, buy: object = None, opp_buy: object = None,
           include_pistols: bool = False, util_side: str | None = None) -> dict:
    """The rounds most like the query (module doc); `opponents` keeps the matches against those teams only (the
    facts' opponent column: in the field scope that is the searched team itself), `keys` those rounds only; `buy`,
    `opp_buy`, `include_pistols` the economy (similar_filter.py); `util_side` whose grenades are compared; `k` None:
    config.CHAT_SIMILAR_K."""
    start = time.perf_counter()
    k = config.CHAT_SIMILAR_K if k is None else k
    if team not in SCOPES:
        raise SimilarError(f"team is one of {list(SCOPES)}")
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise SimilarError("k is a positive number of rounds")
    q = parse(team_id, query, side)
    _ask_util(q, util_side)
    scope_id = own_team(team_id) if team == "own" else team_id
    idx = sc.index(scope_id, q.map_key)
    if idx.areas != sc.index(team_id, q.map_key).areas:
        raise SimilarError(f"{scope_id} and {team_id} read {q.map_key} with different areas: rebuild their results")
    _, digest = similar_next.facts(scope_id)
    econ = _economy(q, team_id, buy, opp_buy, include_pistols)
    keep_self = include_self if include_self is not None else q.kind in ("board", "play")
    c = _candidates(q, idx, digest, team, econ, keep_self, opponents, keys)
    every = np.sort(np.concatenate(c.spread)) if c.spread else np.zeros(0)
    found = sorted(c.found, key=lambda x: _rank(q, x[2], every, x[0].key))
    rows = [_row(q, idx, digest, team, r, searched, best, every) for r, searched, best in
            found[:min(k, config.CHAT_SIMILAR_K_MAX)]]
    top = _rank(q, found[0][2], every, found[0][0].key) if found else None
    ex = _explain(q, team, scope_id, digest, c.n, econ, c.left, time.perf_counter() - start)
    ex["searched_by_opponent"] = dict(sorted(c.by_opponent.items(), key=lambda x: (-x[1], str(x[0]))))
    ex["left_out_closer"] = _closer_left_out(q, idx, digest, team, c.held_out, every, top)
    return {"columns": list(COLUMNS), "rows": rows, "keys": [r["key"] for r in rows], "explain": ex}


@dataclass
class _Found:
    """One search's candidates: `found` (round, searched side, best moment) per kept round, `spread` every kept
    candidate moment's distance, `held_out` the same for the rounds left out for the opponent's buy only, `n` the
    rounds searched, `left` the left-out counts by reason, `by_opponent` the searched rounds per opponent."""
    found: list = field(default_factory=list)
    spread: list = field(default_factory=list)
    held_out: list = field(default_factory=list)
    n: int = 0
    left: dict = field(default_factory=lambda: {"buy": 0, "opp_buy": 0, "pistol": 0, "phase": 0})
    by_opponent: Counter = field(default_factory=Counter)


def _candidates(q: Query, idx: sc.Index, digest: similar_next.Digest | None, team: str, econ: sf.Economy,
                keep_self: bool, opponents: list[str] | None, keys: list[str] | None) -> _Found:
    """Every round of the scope on the searched side, through the like-for-like rules, with its best moment. A
    round left out for the opponent's buy alone is still scored (`held_out`), only to say whether a closer one was
    left out (_closer_left_out); it never joins the spread or the rows."""
    dist = {(s, j): _to_codes(idx, s, q.forms[s][j]) for s in q.sides for j in range(len(q.offsets))}
    out = _Found()
    for r in idx.rounds:
        searched = OTHER[r.team_side] if team == "field" else r.team_side
        if (q.search_side and searched != q.search_side) or (r.key == q.self_key and not keep_self):
            continue
        if (keys is not None and r.key not in keys) or (opponents is not None and (
                digest is None or digest.opponent(r.key) not in opponents)):
            continue
        why = None if digest is None or r.key == q.self_key else econ.reason(*digest.buys(r.key, team != "field"),
                                                                              digest.pistolish(r.key))
        if why is not None:
            out.left[why] += 1
            best = _best(q, r, dist) if why == "opp_buy" else None
            if best is not None:
                best.pop("all")
                out.held_out.append((r, searched, best))
            continue
        out.n += 1
        out.by_opponent[None if digest is None else digest.opponent(r.key)] += 1   # the round's other team
        best = _best(q, r, dist)
        if best is None:
            out.left["phase"] += 1
            continue
        out.spread.append(best.pop("all"))
        out.found.append((r, searched, best))
    return out


def _positions(q: Query, best: dict) -> float:
    """exp(-formation / CLOSE_SCALE) of the asking side's spots when the query shows it (a moment shows both; the
    question is about that team), else of the sides compared."""
    mine = best["sides"].get(q.search_side, best["formation"]) if q.search_side else best["formation"]
    return float(np.exp(-mine / config.CHAT_SIMILAR_CLOSE_SCALE))


def _percentile(every: np.ndarray, d: float) -> float:
    """The share of the searched candidate moments strictly closer than d: a tie at the bottom (a common setup)
    leaves the match at 0, not halfway up the ties."""
    return float(np.searchsorted(every, d - 1e-9, side="left") / max(len(every), 1))


def _rank(q: Query, best: dict, every: np.ndarray, key: str) -> tuple:
    """A round's place in the rows (module doc): its alike tier first, so the words never disagree with the order,
    then the distance (closeness), then nearer the query's clock, then the key."""
    tier = tier_of(_positions(q, best), _percentile(every, best["distance"]))
    return tier, best["distance"], best["gap"], key


def _closer_left_out(q: Query, idx: sc.Index, digest: similar_next.Digest | None, team: str, held_out: list,
                     every: np.ndarray, top: tuple | None) -> dict | None:
    """The rounds left out for the opponent's buy alone that would rank above the top row (all of them when no row
    came back): {rounds, opp_buy (their classes), best: the closest one's key, label, opponent, opp_buy, alike,
    closeness, positions}; None when there is none."""
    above = sorted(((_rank(q, best, every, r.key), r, searched, best) for r, searched, best in held_out),
                   key=lambda x: x[0])
    above = [x for x in above if top is None or x[0] < top]
    if not above:
        return None
    _, r, searched, best = above[0]
    row = _row(q, idx, digest, team, r, searched, best, every)
    classes = sorted({str(_row(q, idx, digest, team, x[1], x[2], x[3], every)["opp_buy"]) for x in above})
    return {"rounds": len(above), "opp_buy": classes,
            "best": {c: row[c] for c in ("key", "label", "opponent", "opp_buy", "alike", "closeness", "positions")}}


def tier_of(positions: float, percentile: float) -> int:
    """The index of CHAT_SIMILAR_ALIKE's first tier whose positions floor the match reaches and whose percentile
    ceiling it stays under (0 the best); the last tier otherwise."""
    for i, (floor, ceiling, _) in enumerate(config.CHAT_SIMILAR_ALIKE):
        if positions >= floor and percentile <= ceiling:
            return i
    return len(config.CHAT_SIMILAR_ALIKE) - 1


def alike(positions: float, percentile: float) -> str:
    """A match in words (module doc): the word of its tier (tier_of)."""
    return config.CHAT_SIMILAR_ALIKE[tier_of(positions, percentile)][2]


def _ask_util(q: Query, util_side: str | None) -> None:
    """Keep only the asking side's grenades in the query (module doc); q.util_sides the sides a round's are read on."""
    if util_side is not None and util_side not in (*sc.SIDES, "both"):
        raise SimilarError('util_side is T, CT or "both"')
    if util_side == "both" or (util_side is None and q.search_side is None):
        sides = list(q.sides)
    else:
        sides = [util_side or q.search_side]
    q.util_sides = sides
    q.util = [u for u in q.util if u[1] is None or u[1] in sides]


def _economy(q: Query, team_id: str, buy: object, opp_buy: object, include_pistols: bool) -> sf.Economy:
    """The query's economy: a moment's own buy read from the scouted team's facts (similar_filter.py)."""
    own_buy, own_pistolish = None, False
    if q.self_key is not None and q.kind != "play":
        _, mine = similar_next.facts(team_id)
        if mine is not None:
            own_buy, own_pistolish = mine.buys(q.self_key, True)[0], mine.pistolish(q.self_key)
    return sf.economy(q, own_buy, own_pistolish, buy, opp_buy, include_pistols)


def own_team(team_id: str) -> str:
    """The workspace team marked as ours (workspace.own_teams); SimilarError when there is none."""
    found = [t for t in workspace.own_teams() if t != team_id]
    if not found:
        raise SimilarError('no team in the workspace is marked as our team (team.json "own": true): add your own '
                           'demos as a team and mark it ours to search them')
    return found[0]


def _opponent(digest: similar_next.Digest | None, team: str, key: str) -> str | None:
    if digest is None:
        return None
    return digest.team if team == "field" else digest.opponent(key)


# ── distances ───────────────────────────────────────────────────────────────
def _to_codes(idx: sc.Index, side: str, tokens: np.ndarray) -> np.ndarray:
    """The formation distance from `tokens` (sorted area tokens) to every distinct formation of the index on `side`:
    formation.py's exact EMD (equal living counts: its assignment; unequal: the transport between the shares)."""
    key = (side, tokens.tobytes())
    if key in idx.memo:
        return idx.memo[key]
    areas = idx.fm_areas()
    codes = idx.codes[side]
    base = idx.dead + 1
    cand = ((codes[:, None] // base ** np.arange(config.TEAM_SIZE, dtype=np.int64)) % base).astype(np.int16)
    alive = (cand != idx.dead).sum(axis=1)
    n = int((tokens != idx.dead).sum())
    out = np.empty(len(codes))
    same = alive == n
    out[same] = fm.emd(np.repeat(tokens[None, :], int(same.sum()), axis=0), cand[same], areas)
    for i in np.flatnonzero(~same):
        out[i] = fm.emd_unequal(tokens, cand[i], areas)
    if len(idx.memo) > config.CHAT_SIMILAR_MEMO_MAX:
        idx.memo.clear()
    idx.memo[key] = out
    return out


def _steps(q: Query, n: int, at: float | None) -> np.ndarray:
    """The candidate samples of a round of n samples: every CHAT_SIMILAR_STEP_SEC within the window of `at`, the
    round's moment of reference (similar_filter.anchor; aligned on it), or across the whole round when None; never
    before an interval's start."""
    hz = config.PLAYMATCH_HZ
    stride = max(1, int(round(config.CHAT_SIMILAR_STEP_SEC * hz)))
    first = -min(int(round(o * hz)) for o in q.offsets)
    if at is None:
        ks = np.arange(first, n, stride)
    else:
        kq, w = int(round(at * hz)), int(round(config.CHAT_SIMILAR_WINDOW_SEC * hz)) // stride
        ks = kq + stride * np.arange(-w, w + 1)
    return ks[(ks >= first) & (ks < n)]


def _side_weights(q: Query) -> dict[str, float]:
    """Each compared side's weight in formation and men (module doc): a moment's other side CHAT_SIMILAR_W_OTHER_SIDE."""
    mine = q.kind in ("moment", "interval") and q.search_side is not None
    return {s: 1.0 if not mine or s == q.search_side else config.CHAT_SIMILAR_W_OTHER_SIDE for s in q.sides}


def _best(q: Query, r: sc.RoundForms, dist: dict) -> dict | None:
    """The round's best candidate moment in the query's phase: {distance, gap, t, formation, formation per side,
    utility, time, men, all: every candidate's distance}; None when the round has no candidate moment."""
    hz = config.PLAYMATCH_HZ
    n = len(r.forms[q.sides[0]])
    at = sf.anchor(q, r.plant_t)
    if q.planted and at is None:
        return None
    held = _held(q)
    ks = _steps(q, n, at)
    ks = ks[sf.phase_ok(q, r.plant_t, ks / hz, (len(held) - 1) / hz)]
    if not len(ks):
        return None
    per_side = {s: np.mean([dist[(s, j)][r.forms[s][np.minimum(ks[:, None] + int(round(o * hz)) + held, n - 1)]]
                            .mean(axis=1) for j, o in enumerate(q.offsets)], axis=0) for s in q.sides}
    w = _side_weights(q)
    total = sum(w.values())
    form = sum(w[s] * v for s, v in per_side.items()) / total
    men = sum(w[s] * np.abs(r.alive[s][ks].astype(float) - q.alive[s]) for s in q.sides) / total / config.TEAM_SIZE
    ts = ks / hz
    tim = np.zeros(len(ks)) if at is None else np.abs(ts - at) / config.CHAT_SIMILAR_TIME_SCALE_SEC
    util = _util(q, r, ts) if q.util else np.zeros(len(ks))
    w_util = config.CHAT_SIMILAR_W_UTIL_MOMENT if q.kind in ("moment", "interval") else config.CHAT_SIMILAR_W_UTIL
    d = form + w_util * util + config.CHAT_SIMILAR_W_TIME * tim + config.CHAT_SIMILAR_W_MEN * men
    gap = tim if q.ref_t is None else np.abs(ts - q.ref_t)
    i = int(np.lexsort((ts, gap, d))[0])
    return {"distance": float(d[i]), "gap": float(gap[i]), "t": float(ts[i]), "formation": float(form[i]),
            "sides": {s: float(v[i]) for s, v in per_side.items()}, "utility": float(util[i]), "time": float(tim[i]),
            "men": float(men[i]), "all": d}


def _held(q: Query) -> np.ndarray:
    """The samples a candidate moment's formation is read over: the moment itself, or for a query without a clock
    the FORMATION_HOLD_SEC from it (formation matching's hold: a formation held, not one passed through)."""
    if q.t is not None:
        return np.zeros(1, dtype=np.int64)
    return np.arange(max(1, int(round(config.FORMATION_HOLD_SEC * config.PLAYMATCH_HZ))), dtype=np.int64)


def _util(q: Query, r: sc.RoundForms, ts: np.ndarray) -> np.ndarray:
    """The utility cost at each candidate time (module doc), one assignment per distinct set of grenades."""
    from src.app.analyst.similar_query import KINDS
    items = [(kind, s, tl, a) for s in q.util_sides for kind, tl, a in r.util[s] if kind in KINDS]
    before, after = _util_window(q)
    memo: dict[tuple, float] = {}
    out = np.empty(len(ts))
    for i, t in enumerate(ts):
        got = tuple(j for j, it in enumerate(items) if t - before <= it[2] <= t + after)
        if got not in memo:
            memo[got] = util_cost(q.util, [(items[j][0], items[j][1], items[j][3]) for j in got])
        out[i] = memo[got]
    return out


def _util_window(q: Query) -> tuple[float, float]:
    """The seconds before and after a candidate moment whose landed grenades count: an interval's own length before
    it, else CHAT_SIMILAR_UTIL_BEFORE_SEC / _AFTER_SEC."""
    if q.span:
        return q.span, 0.0
    return config.CHAT_SIMILAR_UTIL_BEFORE_SEC, config.CHAT_SIMILAR_UTIL_AFTER_SEC


def _smokes(q: Query, idx: sc.Index, r: sc.RoundForms, t: float) -> str | None:
    """The asking side's smokes landed in the utility window around t, as areas ("2 B-Short, 1 Ramp"; per side,
    "T: ...; CT: ...", when both sides ask); None when there was none."""
    before, after = _util_window(q)
    said = []
    for s in q.util_sides:
        got = Counter(idx.areas[a] for kind, tl, a in r.util[s] if kind == "smoke" and t - before <= tl <= t + after)
        if got:
            words = ", ".join(f"{n} {a}" for a, n in sorted(got.items(), key=lambda x: (-x[1], x[0])))
            said.append(words if len(q.util_sides) == 1 else f"{s}: {words}")
    return "; ".join(said) or None


def util_cost(asked: list[tuple], had: list[tuple]) -> float:
    """Grenades asked (kind, side or None, area) against grenades had (kind, side, area), module doc: 0..1."""
    if not asked:
        return 0.0
    kinds = {u[0] for u in asked}
    had = [u for u in had if u[0] in kinds]            # a kind the query does not show says nothing
    if not had:
        return 1.0
    m = np.full((len(asked), len(had)), 2.0)          # 2: no pair (one missing + one extra)
    for i, (kind, side, area) in enumerate(asked):
        for j, (k2, s2, a2) in enumerate(had):
            if kind == k2 and side in (None, s2):
                m[i, j] = 0.0 if area == a2 else config.CHAT_SIMILAR_UTIL_OTHER_AREA
    i, j = linear_sum_assignment(m)
    real = m[i, j] < 2.0
    pairs = int(real.sum())
    return float((m[i, j][real].sum() + len(asked) + len(had) - 2 * pairs) / (len(asked) + len(had) - pairs))


# ── the rows ────────────────────────────────────────────────────────────────
def _row(q: Query, idx: sc.Index, digest: similar_next.Digest | None, team: str, r: sc.RoundForms, searched: str,
         best: dict, every: np.ndarray) -> dict:
    d, t = best["distance"], best["t"]
    k = int(np.clip(round(t * config.PLAYMATCH_HZ), 0, len(r.forms[searched]) - 1))
    areas = idx.fm_areas()
    stood = "; ".join(f"{s}: {fm.words(fm.decode(int(idx.codes[s][r.forms[s][k]]), areas), areas)}" for s in q.sides)
    plant_t = r.plant_t if r.plant_t is not None and r.plant_t <= t else None
    us = team != "field"
    nxt = digest.next(r.key, t, us) if digest else {}
    who = None if digest is None else digest.team if us else digest.opponent(r.key)
    opp = _opponent(digest, team, r.key)
    buy, opp_buy = digest.buys(r.key, us) if digest else (None, None)
    positions, pct = _positions(q, best), _percentile(every, d)
    return {"key": r.key, "label": digest.label(r.key) if digest else r.key, "t": round(t, 2), "clock": clock(t, plant_t),
            "alike": alike(positions, pct),
            "closeness": round(float(np.exp(-d / config.CHAT_SIMILAR_CLOSE_SCALE)), 3), "positions": round(positions, 3),
            "percentile": round(pct, 4), "distance": round(d, 4), "formation": round(best["formation"], 4),
            **{f"formation_{s}": None if s not in best["sides"] else round(best["sides"][s], 4) for s in sc.SIDES},
            "utility": round(best["utility"], 4), "time": round(best["time"], 4), "men": round(best["men"], 4),
            "team": who, "opponent": opp, "side": searched, "stood": stood, "smokes": _smokes(q, idx, r, t),
            "buy": buy, "opp_buy": opp_buy,
            "alive_us": int(r.alive[searched][k]), "alive_them": int(r.alive[OTHER[searched]][k]),
            "first_kill": nxt.get("first_kill"), "hit_site": nxt.get("hit_site"), "plant": nxt.get("plant"),
            "won": nxt.get("won"), "next": nxt.get("next")}


def _explain(q: Query, team: str, scope_id: str, digest: similar_next.Digest | None, n: int, econ: sf.Economy,
             left: dict, sec: float) -> dict:
    moment_like = q.kind in ("moment", "interval")
    return {
        "query": {"kind": q.kind, "label": q.label, "map": q.map_key, "t": q.t,
                  "clock": None if q.t is None else clock(q.t, None if not q.planted else q.t - q.since_plant),
                  "span": q.span or None, "sides": q.sides, "stood": q.words, "alive": q.alive, "round": q.self_key,
                  "phase": "after the plant" if q.planted else "before the plant",
                  "utility": [{"kind": kind, "side": s, "area": q.area_names[a]} for kind, s, a in q.util],
                  "utility_sides": q.util_sides},
        "scope": team, "team": _searched(digest, team, scope_id), "searched_side": q.search_side or "either",
        "rounds_searched": n, "economy": econ.words(), "left_out": left,
        "window": None if q.t is None else config.CHAT_SIMILAR_WINDOW_SEC, "step": config.CHAT_SIMILAR_STEP_SEC,
        "weights": {"formation": 1.0, "sides": _side_weights(q),
                    "utility": config.CHAT_SIMILAR_W_UTIL_MOMENT if moment_like else config.CHAT_SIMILAR_W_UTIL,
                    "time": config.CHAT_SIMILAR_W_TIME, "men": config.CHAT_SIMILAR_W_MEN},
        "closeness": f"exp(-distance / {config.CHAT_SIMILAR_CLOSE_SCALE:g})",
        "alike": [{"word": w, "positions_at_least": p, "percentile_at_most": c} for p, c, w in config.CHAT_SIMILAR_ALIKE],
        "columns": COLUMNS, "seconds": round(sec, 3),
    }


def _searched(digest: similar_next.Digest | None, team: str, scope_id: str) -> str:
    name = digest.team if digest else scope_id
    return f"{name}'s opponents" if team == "field" else name


# ── command line ────────────────────────────────────────────────────────────
def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m src.app.analyst.similar", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--team", type=Path, required=True, help="the workspace's team.json")
    ap.add_argument("--key", help="a round, \"<match>:<round>\"")
    ap.add_argument("--t", type=float, help="seconds since freeze end")
    ap.add_argument("--t0", type=float, help="an interval's start")
    ap.add_argument("--play", help="a play: its setup words, \"T: 4 B site, 1 Cave\"")
    ap.add_argument("--board", type=Path, help="a board spec (JSON file)")
    ap.add_argument("--side", choices=sc.SIDES)
    ap.add_argument("--scope", choices=SCOPES, default="scouted")
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--self", action="store_true", help="keep the query's own round")
    ap.add_argument("--buy", nargs="+", help="the searched team's buy classes, or any (default: the query's)")
    ap.add_argument("--pistols", action="store_true", help="keep pistol and post-pistol rounds")
    args = ap.parse_args(argv)
    workspace.set_root(args.team.resolve().parents[2])
    team_id = json.loads(args.team.read_text(encoding="utf-8"))["id"]
    if args.board:
        query = {"board": json.loads(args.board.read_text(encoding="utf-8")), "t": args.t}
    elif args.play:
        query = {"play": args.play}
    else:
        query = {"key": args.key, "t": args.t, **({"t0": args.t0} if args.t0 is not None else {})}
    try:
        out = search(team_id, query, args.k, args.side, args.scope, True if args.self else None,
                     buy=None if not args.buy else "any" if args.buy == ["any"] else args.buy,
                     include_pistols=args.pistols)
    except SimilarError as e:
        raise SystemExit(f"similar: {e}") from None
    ex = out["explain"]
    print(f"query {ex['query']['kind']} {ex['query']['label'] or ex['query']['round']} at {ex['query']['clock']}: "
          f"{ex['query']['stood']}  utility {ex['query']['utility']}")
    print(f"{ex['rounds_searched']} rounds of {ex['team']} ({ex['scope']}, {ex['searched_side']}, "
          f"{ex['query']['phase']}, {ex['economy']}; left out {ex['left_out']}) in {ex['seconds']} s")
    for r in out["rows"]:
        print(f"{r['alike']:<14} {r['closeness']:.2f} pos {r['positions']:.2f} pct {r['percentile']:.3f}  "
              f"d={r['distance']:.3f} (f {r['formation']:.3f} u {r['utility']:.2f} t {r['time']:.2f} m {r['men']:.2f})"
              f"  {r['label']:<22} {r['clock']:>6}  vs {r['opponent']}  {r['buy']}/{r['opp_buy']}")
        print(f"      {r['stood']}")
        print(f"      next: {r['next']}")


if __name__ == "__main__":
    main()
