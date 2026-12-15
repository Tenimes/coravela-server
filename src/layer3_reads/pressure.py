"""How they play under pressure: their last man against two or more, and what changes after a lost round.

  last_men     T rounds where one T is left against two or more CTs (after the 4th T death): per player, how often
               he is that last man, wins, survives (saves) and plants. FUT: Krabeni 18 times, won 1, never survived.
  after_loss   their bought rounds after a lost round against after a won one, on both sides: how soon their first
               firefight comes (T side; a within-match shuffle test of the median) and how often a CT of theirs is
               up past the T entrances early (CT side; the stratified test). Shown with the test's p: FUT's are
               signs (p 0.07 and 0.09), not reads.
  opening      their bought T rounds after the opening duel: won or lost, how often they still hit a site, how soon
               the hit follows the duel (median, the within-match shuffle test) and how often the clock ran out on them.
               FUT: still hit a site after losing it 56 of 59; the hit ~13 s after a won duel, ~22 s after a lost one.
  trades       on their bought rounds, each death of theirs by a gun: traded (the killer killed by a teammate within
               TACTICS_TRADE_SEC) or not; per player against his teammates (stratified test, BH over the players).
               With the geometry, only deaths with a living teammate within TACTICS_TRADE_NEAR_U of travel are tested
               (a lurker dying alone is his role, not a trade problem: unconditioned, Krabeni was traded 7 of 67 against
               64 of 246); the deaths with nobody that near are counted per player as `alone`. On CT the fights are
               recorded from the attackers' side, so their deaths are the Ts' kills.
  next_round   tilt or caution: on their bought T rounds, does a player who died first in the round before die first
               again, against his rounds after a teammate died first (stratified test, BH over the players). FUT:
               xfl0ud dies first again 2 of 17 against 18 of 43, read: he plays safer after an early death.
  situations   their bought T rounds in a score situation (behind, ahead by TACTICS_PRESSURE_LEAD or more, after 2 or more
               losses in a row, after 2 or more wins) against their other bought T rounds: won, B, a fast hit (fast or
               rush); the stratified test, Benjamini-Hochberg over the table. FUT: nothing passes (behind -> B looked like
               10 of 12 on full buys; inside each match it is 12 of 18 against 40 of 76, p 0.60).
"""
from __future__ import annotations

import random
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable

from src import config
from src.layer3_reads.ct_scout import plays_forward
from src.layer3_reads.deductions import compare, demo_of
from src.layer2_round.stats import benjamini_hochberg
from src.layer3_reads.strats import Attempt
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import BOUGHT, TRound


def last_men(rounds: list[TRound], who: Callable[[str], str]) -> list[dict]:
    """Per player: the T rounds he was the last T against two or more CTs, and what came of it."""
    per: dict[str, Counter] = defaultdict(Counter)
    for r in rounds:
        if r.ct is None:
            continue
        deaths = sorted(d.t for d in r.deaths if d.player in r.players)
        if len(deaths) < len(r.players) - 1 or len(r.players) < 2:
            continue
        t = deaths[len(r.players) - 2]                   # the death that left one T
        last = [p for p in r.players if (r.death_t(p) or float("inf")) > t]
        if len(last) != 1 or sum((r.ct.death_t(p) or float("inf")) > t for p in r.ct.players) < 2:
            continue
        c = per[last[0]]
        c["n"] += 1
        c["won"] += bool(r.won)
        c["survived"] += r.death_t(last[0]) is None
        c["planted"] += bool(r.plant and r.plant[0] > t)
    return sorted(({"player": who(p), **c} for p, c in per.items()), key=lambda x: -x["n"])


def after_loss(rounds: list[TRound], ct_rounds: list[TRound], geo: Geometry) -> dict:
    """Their bought rounds after a lost round against after a won one (the match's first round has no streak; the
    streak runs on over halftime, as a team's mood does, though the money resets)."""
    t_rows = [(r.key, r.streak < 0, f) for r in rounds if r.round_type_t in BOUGHT and r.streak != 0
              for f in [_first_fight(r)] if f is not None]
    ct_rows = [(r.key, r.streak < 0, any(plays_forward(r, p, geo) for p in r.ct.players)) for r in ct_rounds
               if r.ct is not None and r.round_type_ct in BOUGHT and r.streak != 0]
    out: dict = {}
    if len({c for _, c, _ in t_rows}) == 2:
        lost, won = [v for _, c, v in t_rows if c], [v for _, c, v in t_rows if not c]
        out["first_fight"] = {"lost": round(statistics.median(lost), 1), "n_lost": len(lost), "won": round(statistics.median(won), 1),
                              "n_won": len(won), "p": round(_median_shuffle_p(t_rows), 3)}
    d = compare("pressure", "CT", "their CTs", "after a lost round", ct_rows, "forward")
    if d is not None:
        out["forward"] = {"k1": d.k1, "n1": d.n1, "k0": d.k0, "n0": d.n0, "p": round(d.p, 3)}
    return out


def _first_fight(r: TRound) -> float | None:
    ts = [c.t for c in r.contacts if c.firearm]
    return min(ts) if ts else None


def _median_shuffle_p(rows: list[tuple[str, bool, float]]) -> float:
    """Two-sided p of the median difference, the group shuffled within each match (TACTICS_PRESSURE_SHUFFLES times)."""
    def gap(groups: list[bool]) -> float:
        a = [v for (_, _, v), g in zip(rows, groups) if g]
        b = [v for (_, _, v), g in zip(rows, groups) if not g]
        return statistics.median(a) - statistics.median(b) if a and b else 0.0
    real = abs(gap([c for _, c, _ in rows]))
    by: dict[str, list[int]] = defaultdict(list)
    for i, (k, _, _) in enumerate(rows):
        by[demo_of(k)].append(i)
    rng, hits = random.Random(0), 0
    for _ in range(config.TACTICS_PRESSURE_SHUFFLES):
        groups = [c for _, c, _ in rows]
        for idx in by.values():
            vals = [groups[i] for i in idx]
            rng.shuffle(vals)
            for i, v in zip(idx, vals):
                groups[i] = v
        hits += abs(gap(groups)) >= real
    return (hits + 1) / (config.TACTICS_PRESSURE_SHUFFLES + 1)      # never 0: the real split is one of the orders


def situations(rounds: list[TRound], attempts: list[Attempt]) -> list[dict]:
    """Per score situation: its rounds, and won / B / fast in them against the other bought rounds, with p and level."""
    att = {a.key: a for a in attempts}
    mine = [r for r in rounds if r.round_type_t in BOUGHT and r.score is not None and r.won is not None]
    lead, streak = config.TACTICS_PRESSURE_LEAD, config.TACTICS_PRESSURE_STREAK
    cases = {"behind on the score": lambda r: r.score[0] < r.score[1],
             f"ahead by {lead} or more": lambda r: r.score[0] - r.score[1] >= lead,
             f"after {streak} or more losses in a row": lambda r: r.streak <= -streak,
             f"after {streak} or more wins in a row": lambda r: r.streak >= streak}
    outcomes = {"won": lambda r, a: bool(r.won), "B": lambda r, a: a is not None and a.site == "B",
                "fast": lambda r, a: a is not None and a.tempo in ("fast", "rush")}
    rows, tried = [], []
    for label, cond in cases.items():
        row = {"situation": label, "n": sum(cond(r) for r in mine), "tests": {}}
        for name, out in outcomes.items():
            d = compare("situation", "T", label, name, [(r.key, cond(r), out(r, att.get(r.key))) for r in mine], name)
            if d is not None:
                row["tests"][name] = {"k1": d.k1, "n1": d.n1, "k0": d.k0, "n0": d.n0, "p": round(d.p, 3), "level": ""}
                tried.append((row["tests"][name], d.p))
        rows.append(row)
    ps = [p for _, p in tried]
    read, lean = benjamini_hochberg(ps, config.TACTICS_DEDUCE_Q), benjamini_hochberg(ps, config.TACTICS_DEDUCE_LEAN_Q)
    for i, (t, _) in enumerate(tried):
        t["level"] = "read" if i in read else "lean" if i in lean else ""
    return [r for r in rows if r["n"]]


def opening(rounds: list[TRound], attempts: list[Attempt]) -> dict:
    """After the opening duel (strats.Attempt.opening): per result, rounds, site hits, wins, the median time from the
    duel to the hit; the p of the difference in that time; and their lost rounds that ran out of time."""
    att = {a.key: a for a in attempts}
    rows = [(r, att[r.key]) for r in rounds if r.round_type_t in BOUGHT and r.key in att and att[r.key].opening in ("won", "lost")]
    out: dict = {}
    gaps: list[tuple[str, bool, float]] = []
    for result in ("won", "lost"):
        mine = [(r, a) for r, a in rows if a.opening == result]
        gap = [a.hit_t - a.opening_t for _, a in mine if a.hit_t is not None and a.opening_t is not None and a.hit_t > a.opening_t]
        gaps += [(r.key, result == "won", a.hit_t - a.opening_t) for r, a in mine
                 if a.hit_t is not None and a.opening_t is not None and a.hit_t > a.opening_t]
        out[result] = {"n": len(mine), "hit": sum(a.site is not None for _, a in mine), "won": sum(bool(r.won) for r, _ in mine),
                       "to_hit": round(statistics.median(gap), 1) if gap else None, "n_hit": len(gap)}
    if len({g for _, g, _ in gaps}) == 2:
        out["p"] = round(_median_shuffle_p(gaps), 3)
    lost = [r for r in rounds if r.won is False]
    out["clock"] = {"lost": len(lost), "ran_out": sum(r.end_reason == "time_ran_out" for r in lost)}
    return out


def _near(r: TRound, side: str, p: str, t: float, geo: Geometry) -> bool:
    """A teammate of p alive at his death within TACTICS_TRADE_NEAR_U of travel (region to region, NavMesh)."""
    tr = r if side == "T" else r.ct
    i = r.sample(t)
    here = str(tr.regions[p][i])
    return any(tr.alive[q][i] and geo.between(here, str(tr.regions[q][i])) <= config.TACTICS_TRADE_NEAR_U
               for q in tr.players if q != p and q in tr.alive)


def trades(rounds: list[TRound], side: str, who: Callable[[str], str], geo: Geometry | None = None) -> dict:
    """Their deaths by a gun on bought rounds, traded or not: the team's share and median delay, and per player
    against his teammates with a level, and how many of his teammates' deaths he traded himself (shown, not tested).
    With `geo`, only deaths with a teammate near enough to trade are tested; the others are counted as `alone`."""
    rows: list[tuple[str, str, bool]] = []          # (round key, player, traded)
    delays = []
    traders: Counter = Counter()
    alone: Counter = Counter()
    deaths_all: Counter = Counter()
    for r in rounds:
        if (r.round_type_t if side == "T" else r.round_type_ct) not in BOUGHT:
            continue
        if side == "T":     # (t, player, the other) from our players' records
            deaths = [(c.t, c.player, c.other) for c in r.contacts if c.kind == "death" and c.firearm and c.other]
            kills = [(c.t, c.player, c.other) for c in r.contacts if c.kind == "kill" and c.other]
        else:               # their CT rounds are recorded from the attackers: a T's kill is their death
            deaths = [(c.t, c.other, c.player) for c in r.contacts if c.kind == "kill" and c.firearm and c.other]
            kills = [(c.t, c.other, c.player) for c in r.contacts if c.kind == "death" and c.other]
        team = set(r.players if side == "T" else (r.ct.players if r.ct is not None else []))
        for t0, p, killer in deaths:
            if killer in team or p not in team:
                continue            # a teamkill: nobody on the other side to trade
            deaths_all[p] += 1
            if geo is not None and not _near(r, side, p, t0, geo):
                alone[p] += 1
                continue
            gaps = sorted((t1 - t0, q) for t1, q, victim in kills if victim == killer and q != p and 0 <= t1 - t0 <= config.TACTICS_TRADE_SEC)
            rows.append((r.key, p, bool(gaps)))
            if gaps:
                delays.append(gaps[0][0])
                traders[gaps[0][1]] += 1    # the first teammate to kill the killer
    players = sorted({p for _, p, _ in rows}, key=who)
    tested = [(p, d) for p in players for d in [compare("trade", side, who(p), "dies", [(k, q == p, t) for k, q, t in rows], "traded")]
              if d is not None]
    ps = [d.p for _, d in tested]
    read, lean = benjamini_hochberg(ps, config.TACTICS_DEDUCE_Q), benjamini_hochberg(ps, config.TACTICS_DEDUCE_LEAN_Q)
    per = [{"player": who(p), "died": d.n1, "traded": d.k1, "others": [d.k0, d.n0], "p": round(d.p, 3), "traded_others": traders[p],
            "level": "read" if i in read else "lean" if i in lean else "", "alone": alone[p], "deaths": deaths_all[p],
            "alone_others": [sum(alone.values()) - alone[p], sum(deaths_all.values()) - deaths_all[p]]}
           for i, (p, d) in enumerate(tested)]
    return {"died": len(rows), "traded": sum(t for _, _, t in rows), "near": geo is not None,
            "alone": sum(alone.values()), "deaths": sum(deaths_all.values()),
            "delay": round(statistics.median(delays), 1) if delays else None, "players": per}


def next_round(rounds: list[TRound], who: Callable[[str], str]) -> list[dict]:
    """Per player: after he died first, how often he dies first in their next bought T round, against after a teammate
    died first; with p and level."""
    by = {r.key: r for r in rounds}
    rows: dict[str, list[tuple[str, bool, bool]]] = defaultdict(list)
    for r in rounds:
        nxt = by.get(f"{demo_of(r.key)}:{int(r.key.rsplit(':', 1)[1]) + 1}")
        if nxt is None or r.round_type_t == "pistol" or nxt.round_type_t not in BOUGHT:
            continue
        a, b = _first_death(r), _first_death(nxt)
        if a and b:
            for p in nxt.players:
                rows[p].append((nxt.key, a == p, b == p))
    tested = [(p, d) for p in sorted(rows, key=who) for d in [compare("next", "T", who(p), "died first", rows[p], "dies first")] if d is not None]
    ps = [d.p for _, d in tested]
    read, lean = benjamini_hochberg(ps, config.TACTICS_DEDUCE_Q), benjamini_hochberg(ps, config.TACTICS_DEDUCE_LEAN_Q)
    return [{"player": who(p), "k1": d.k1, "n1": d.n1, "k0": d.k0, "n0": d.n0, "p": round(d.p, 3),
             "level": "read" if i in read else "lean" if i in lean else ""} for i, (p, d) in enumerate(tested)]


def _first_death(r: TRound) -> str | None:
    deaths = [d for d in r.deaths if d.player in r.players]
    return min(deaths, key=lambda d: d.t).player if deaths else None
