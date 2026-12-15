"""Deductions: sentences a coach acts on, each with the rounds behind it and a test of whether it could be chance
(designs/deductions_design.md). Built so far:

  dependency  who holds them together: on bought rounds (full or force), the round when a player is their FIRST death against the rounds
              where a teammate died first (losing a man first costs every team; the question is whether losing HIM
              costs more). T side: their T rounds; CT side: their CT rounds (the attackers' kills).
  cause       why a play wins: per play with TACTICS_DEDUCE_PLAY_MIN rounds, events before or at the hit (mid held
              first, the entry traded when he died, a flash blinding a CT in the execute) against the rounds without
              them, outcome the round.
  tell        what a position gives away: per player and region he spends the early round in, read up to
              TACTICS_DEDUCE_TELL_LEAD_SEC before the commit, the site hit with him there against without, outcome "B".
  counter     what beats a play: per play, its full-buy rounds without a big man gap, the CT answer met (two or more
              CTs on the site at the setup, a CT rotating in before the hit) against the rest, outcome the
              round. The answers are other teams' CTs: what worked against them, not what they plan for.
  sequence    what comes next: T rounds that follow one of their T rounds with a site hit, after a lost round against
              after a won one, outcome "the same site again" (overall, and per site of the round before).

Every comparison is a two-sided Cochran-Mantel-Haenszel test with one stratum per match (stats.stratified_p: the
opponent cancels inside a match), Benjamini-Hochberg over every comparison tried: a read below TACTICS_DEDUCE_Q, a
lean below TACTICS_DEDUCE_LEAN_Q, and a difference of at least TACTICS_DEDUCE_MIN_GAP. Calibrated on FUT (each
condition shuffled within its matches, 200 pages): a read on 4 %, a lean on 7.5 % of the pages. A third tier (its own
test below 0.05 and the same in both halves of the demos) was dropped: it put a line on a third of the shuffled pages.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from src import config
from src.layer3_reads.ct_scout import fights_mid, plays_forward
from src.layer3_reads.habits import demo_of
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import BOUGHT, TRound
from src.layer2_round.round_reading import RoundReading
from src.layer2_round.stats import benjamini_hochberg, detectable_gap, stratified_p
from src.layer3_reads.strats import Attempt, on_site, uneven


@dataclass
class Deduction:
    template: str                   # "dependency" / "cause"
    side: str                       # "T" / "CT": whose rounds
    subject: str                    # a player, or a play's name
    condition: str                  # what happened: "dies first", "mid held first", ...
    k1: int                         # rounds won with the condition, of n1
    n1: int
    k0: int                         # ... and without it, of n0
    n0: int
    p: float = 1.0
    level: str = ""                 # "read" / "lean"
    keys: list[str] = field(default_factory=list)       # the rounds with the condition (the page's chips)
    rows: list[tuple[str, bool, bool]] = field(default_factory=list, repr=False)   # (key, condition, outcome) behind it
    outcome: str = "win"            # what k1/k0 count: "win" (the round) / "same site" (sequence) / "B" (tell)

    @property
    def gap(self) -> float:
        return self.k1 / self.n1 - self.k0 / self.n0

    @property
    def weight(self) -> float:
        """How much it changes a match: the size of the difference times how often the condition comes up."""
        return abs(self.gap) * self.n1 / (self.n1 + self.n0)


def compare(template: str, side: str, subject: str, condition: str, rows: list[tuple[str, bool, bool]],
             outcome: str = "win") -> Deduction | None:
    """rows: (round key, condition holds, outcome: the round won unless said). None when either side has too few
    rounds."""
    yes = [(k, won) for k, c, won in rows if c]
    no = [(k, won) for k, c, won in rows if not c]
    if len(yes) < config.TACTICS_DEDUCE_MIN_ROUNDS or len(no) < config.TACTICS_DEDUCE_MIN_ROUNDS:
        return None
    k1, k0 = sum(w for _, w in yes), sum(w for _, w in no)
    by: dict[str, list[tuple[bool, bool]]] = {}
    for k, c, y in rows:
        by.setdefault(demo_of(k), []).append((c, y))
    p = stratified_p(list(by.values()))
    return Deduction(template, side, subject, condition, k1, len(yes), k0, len(no), p, keys=[k for k, _ in yes], rows=rows,
                     outcome=outcome)


def dependency(rounds: list[TRound], side: str, who: Callable[[str], str]) -> list[Deduction]:
    """Per player: bought rounds (full or force) where he was his team's first death, against those where a teammate
    was."""
    out = []
    full = [r for r in rounds if (r.round_type_t if side == "T" else r.round_type_ct) in BOUGHT and r.won is not None]
    firsts = [(r, _first_death(r, side)) for r in full]
    firsts = [(r, f) for r, f in firsts if f is not None]
    players = sorted({p for r, _ in firsts for p in (r.players if side == "T" else r.ct.players)}, key=who)
    for p in players:
        rows = [(r.key, f == p, r.won if side == "T" else not r.won) for r, f in firsts
                if p in (r.players if side == "T" else r.ct.players)]
        d = compare("dependency", side, who(p), "dies first", rows)
        if d is not None:
            out.append(d)
    return out


def ct_style(rounds: list[TRound], geo: Geometry, who: Callable[[str], str]) -> list[Deduction]:
    """Their CT side: per player, the bought rounds he played forward early, or took his first gunfight in mid,
    against the rounds he did not; outcome their round (a CT win)."""
    mine = [r for r in rounds if r.ct is not None and r.round_type_ct in BOUGHT and r.won is not None]
    out = []
    for p in sorted({p for r in mine for p in r.ct.players}, key=who):
        played = [r for r in mine if p in r.ct.players]
        for condition, test in (("plays forward early", plays_forward), ("takes his first fight in mid", fights_mid)):
            d = compare("style", "CT", who(p), condition, [(r.key, test(r, p, geo), not r.won) for r in played])
            if d is not None:
                out.append(d)
    return out


def _first_death(r: TRound, side: str) -> str | None:
    if side == "T":
        deaths = [d for d in r.deaths if d.player in r.players]
    else:
        deaths = list(r.ct.deaths) if r.ct is not None else []
    return min(deaths, key=lambda d: d.t).player if deaths else None


# Events of a play's round, each a condition its won rounds could share (None: the comparison does not apply to the
# round). Winning the opening duel is not one, nor killing a CT before the hit: every team wins more a man up, so they
# say nothing about this team. A trade is compared only among the rounds where the entry died.
CAUSES = {
    "they held mid first": lambda a: bool(a.mid),
    "the entry was traded": lambda a: a.traded if a.entry_died else None,
    "a flash blinded a CT in the execute": lambda a: any(nd.blinded for nd in a.nades if nd.stage == "execute"),
}


def cause(plays: list[tuple[str, list[Attempt]]]) -> list[Deduction]:
    """Per play with enough rounds and per event: the play's rounds won with the event against without it."""
    out = []
    for name, rounds in plays:
        mine = [a for a in rounds if a.won is not None]
        if len(mine) < config.TACTICS_DEDUCE_PLAY_MIN:
            continue
        for condition, test in CAUSES.items():
            rows = [(a.key, c, bool(a.won)) for a in mine for c in [test(a)] if c is not None]
            d = compare("cause", "T", name, condition, rows)
            if d is not None:
                out.append(d)
    return out


def position_tells(rounds: list[TRound], readings: list[RoundReading], who: Callable[[str], str]) -> list[Deduction]:
    """Per player and region: the rounds he spent most of the early round there, read only up to
    TACTICS_DEDUCE_TELL_LEAD_SEC before the commit (a tell the CTs can still rotate on; the walk into the hit would make
    any route a "tell"), against his other such rounds, outcome "they hit B"."""
    by = {r.key: r for r in rounds}
    early: dict[str, dict[str, str]] = {}
    for rd in readings:
        if rd.primary is None or rd.primary.site not in ("A", "B") or rd.key not in by:
            continue
        r, commit = by[rd.key], rd.commit_t if rd.commit_t is not None else rd.primary.hit_t
        i0, i1 = r.sample(config.TACTICS_PRE_WINDOW_START_SEC), r.sample(commit - config.TACTICS_DEDUCE_TELL_LEAD_SEC)
        if i1 <= i0:
            continue                    # a rush: nothing to read before it
        early[rd.key] = {p: reg for p in r.players
                         for reg in [_modal_region(r.regions[p][i0:i1 + 1], r.alive[p][i0:i1 + 1])] if reg}
    site = {rd.key: rd.primary.site for rd in readings if rd.key in early}
    out = []
    for p in sorted({p for e in early.values() for p in e}, key=who):
        his = [k for k, e in early.items() if p in e]
        used = sorted(Counter(early[x][p] for x in his).items())
        if len(used) == 2:
            used = used[:1]             # two regions: "at X" against the rest is "at Y" against the rest, one test
        for region, k in used:
            if k < config.TACTICS_DEDUCE_MIN_ROUNDS:
                continue
            d = compare("tell", "T", who(p), f"is at {region} early",
                         [(x, early[x][p] == region, site[x] == "B") for x in his], "B")
            if d is not None:
                out.append(d)
    return out


def _modal_region(regions: np.ndarray, alive: np.ndarray) -> str | None:
    names = [str(x) for x, a in zip(regions, alive) if a and x]
    return Counter(names).most_common(1)[0][0] if names else None


def _round_no(key: str) -> int:
    return int(key.rsplit(":", 1)[1])


def _previous(key: str) -> str:
    return f"{demo_of(key)}:{_round_no(key) - 1}"


def _money_reset(rnd: int) -> bool:
    """A half's first round (1-based): the money resets, so the round before tells nothing about this one. Teams keep
    their side into overtime, so the last regulation round and an overtime start can both be T rounds."""
    regulation = 2 * config.HALFTIME_ROUND
    return rnd in (1, config.HALFTIME_ROUND + 1) or (rnd > regulation and (rnd - regulation - 1) % config.OT_HALF_ROUNDS == 0)


def consecutive(attempts: list[Attempt]) -> list[tuple[Attempt, Attempt]]:
    """(the round before, the round) for their site hits in a row within one money cycle; a pistol is never the round
    before (its result is the money's)."""
    by = {a.key: a for a in attempts if a.site in ("A", "B") and a.won is not None}
    return [(by[prev], a) for a in by.values() for prev in [_previous(a.key)]
            if prev in by and by[prev].round_type != "pistol" and not _money_reset(_round_no(a.key))]


def sequence(attempts: list[Attempt]) -> list[Deduction]:
    """Rounds that follow one of their T rounds with a site hit: after a loss against after a win, did they hit the
    same site again. Overall and per site of the round before (a team that answers a lost B by going A shows there)."""
    pairs = consecutive(attempts)
    out = []
    for site in (None, "A", "B"):
        rows = [(a.key, not prev.won, a.site == prev.site) for prev, a in pairs if site is None or prev.site == site]
        d = compare("sequence", "T", f"after {site}" if site else "after a hit", "the round before was lost", rows, "same site")
        if d is not None:
            out.append(d)
    return out


# CT answers to a play: (condition, test on its Attempt; None = not known in that round)
COUNTERS = {
    "two or more CTs held the site": lambda a: None if on_site(a) is None else on_site(a) == "2+",
    "a CT rotated in before the hit": lambda a: None if a.hit_t is None else a.rotate_t is not None and a.rotate_t < a.hit_t,
}


def counter(plays: list[tuple[str, list[Attempt]]]) -> list[Deduction]:
    """Per play with enough fair rounds (full buys, no big man gap) and per CT answer: won with it against without."""
    out = []
    for name, rounds in plays:
        fair = [a for a in rounds if a.won is not None and a.round_type == "full" and not uneven(a)]
        if len(fair) < config.TACTICS_DEDUCE_PLAY_MIN:
            continue
        for condition, test in COUNTERS.items():
            rows = [(a.key, c, bool(a.won)) for a in fair for c in [test(a)] if c is not None]
            d = compare("counter", "T", name, condition, rows)
            if d is not None:
                out.append(d)
    return out


def detectable(rounds: list[TRound], tried: int) -> tuple[float, float]:
    """How big a difference in their win rate these rounds can show among `tried` comparisons, and with
    TACTICS_DEDUCE_POWER_MORE times the demos: the strongest true pattern passes Benjamini-Hochberg at q / tried."""
    rows = [r for r in rounds if r.won is not None]
    if not rows or not tried:
        return 1.0, 1.0
    won = sum(bool(r.won) for r in rows) / len(rows)
    share = config.TACTICS_DEDUCE_POWER_SHARE

    def gap(n: int) -> float:
        # within-match comparison: no design effect (the stratified test's own premise)
        return detectable_gap(share * n, (1 - share) * n, won, 1.0, config.TACTICS_DEDUCE_Q / tried, config.TACTICS_DEDUCE_POWER)
    return gap(len(rows)), gap(len(rows) * config.TACTICS_DEDUCE_POWER_MORE)


def judge(found: list[Deduction]) -> list[Deduction]:
    """Benjamini-Hochberg over every comparison tried: a read, a lean. Only differences of TACTICS_DEDUCE_MIN_GAP or
    more; reads first, then the heaviest."""
    ps = [d.p for d in found]
    read, lean = benjamini_hochberg(ps, config.TACTICS_DEDUCE_Q), benjamini_hochberg(ps, config.TACTICS_DEDUCE_LEAN_Q)
    kept = []
    for i, d in enumerate(found):
        if abs(d.gap) < config.TACTICS_DEDUCE_MIN_GAP:
            continue
        d.level = "read" if i in read else "lean" if i in lean else ""
        if d.level:
            kept.append(d)
    order = {"read": 0, "lean": 1}
    return sorted(kept, key=lambda d: (order[d.level], -d.weight))
