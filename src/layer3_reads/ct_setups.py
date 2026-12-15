"""A team's CT setups: who holds which area (A / Mid / B) once the five have taken their spots, grouped across rounds.

Each CT's spot is where he first held (layer2_round.ct_round.hold: his first stop after leaving CT spawn, or where he
died before stopping), read per player, so a setup is not tied to a fixed second: the last CT holds by 13.5 s median
on FUT (17 s in 9 rounds of 10). His post is the spot's area (ct_round.area; the region editor's groups, CT spawn and
Mid Donut read as A on Ancient). A setup is an assignment of the lineup's five to areas. Among the rounds of one
lineup against one attackers' buy (CT_SETUP_BUYS), the assignment played exactly in most rounds (the core; ties: the
one with most rounds within CT_SETUP_OFF players of it) takes the rounds within CT_SETUP_OFF players of it, then the
next; a group of SETUP_MIN_ROUNDS or more is a setup. So every setup is one the five really played, with its near
variants. Each setup keeps its exact rounds, which player was off and where, each player's exact spots (regions) and
how often he held on the T side (ct_scout.beyond), the moment the last one held, and the CTs' record.

What it can claim (FUT, 109 CT rounds, 10 demos): 88 rounds fall in a setup, but the players' own areas shuffled
across rounds (each CT keeps his shares, lineup and buy) give 84 (95th percentile 90): within one player, a setup is
mostly their roles added up. The exact rounds say a little more, at the edge of chance: 40 against 34 in shuffles
(95th percentile 40). `expected` is the same baseline per setup (the exact rounds their usual areas alone would give,
every player independent): an exact count well above it is a setup the five make together (FUT's 1 B / 3 Mid / 1 A
with dem0n in mid: 3 exact rounds against 0.7), one near it is roles meeting by chance. Held out (one half of the
demos against the other, both splits) 54 % of the other half's rounds fall in a setup found on the first, against
36 % for the fixed-second shapes at 1:40.

    python -m src.layer3_reads.setups data/*.dem --team-of Krabeni     (prints these with the T setups)
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from src import config
from src.layer2_round.ct_round import area, hold
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import TRound
from src.layer3_reads.ct_scout import beyond

Posts = dict[str, str | None]


@dataclass
class CTSetup:
    buy: str                                    # a CT_SETUP_BUYS key
    core: dict[str, str]                        # player -> area: the exact assignment the setup is built around
    rounds: list[str]                           # round keys, exact ones first
    exact: int                                  # rounds with exactly the core
    expected: float                             # exact rounds the players' own area shares alone would give
    off: Counter = field(default_factory=Counter)        # (player, area) -> rounds he was the one off the core
    spots: dict[str, Counter] = field(default_factory=dict)   # player -> regions he held, over the setup's rounds
    up: Counter = field(default_factory=Counter)         # player -> rounds he held on the T side
    settled: float | None = None                # median moment the last CT held
    won: int = 0                                # rounds the CTs won
    known: int = 0                              # rounds whose winner is known


@dataclass(eq=False)
class _Read:
    r: TRound
    posts: Posts                                # player -> area (None: no spot)
    regions: dict[str, str]                     # player -> region of his spot
    last: float | None                          # when the last CT held


def buy_of(r: TRound) -> str | None:
    return next((b for b, kinds in config.CT_SETUP_BUYS.items() if r.round_type_t in kinds), None)


def read_round(r: TRound, geo: Geometry) -> _Read | None:
    """Every CT's post in one round (the roster's CT tracks in r.ct)."""
    ct = r.ct
    if ct is None or not ct.players:
        return None
    z = geo.tmap.site_zones()
    posts, regions, ts = {}, {}, []
    for p in ct.players:
        h = hold(ct, p, z)
        posts[p] = None if h is None else area(geo, h[1])
        if h is not None:
            regions[p] = h[1]
            ts.append(h[0])
    return _Read(r, posts, regions, max(ts) if ts else None)


def off_by(a: Posts, b: Posts) -> int:
    """Players placed differently (a player without a post, or in only one of the two, counts as off)."""
    return sum(1 for p in set(a) | set(b) if a.get(p) is None or a.get(p) != b.get(p))


def ct_setups(rounds: list[TRound], geo: Geometry) -> tuple[list[CTSetup], int]:
    """(setups, most rounds first; how many rounds were read)."""
    reads = [x for x in (read_round(r, geo) for r in rounds) if x is not None and buy_of(x.r) is not None]
    cells: dict[tuple[frozenset, str], list[_Read]] = {}
    for x in reads:
        cells.setdefault((frozenset(x.posts), buy_of(x.r)), []).append(x)
    out = []
    for (_, buy), cell in cells.items():
        out += _group(cell, buy, geo)
    out.sort(key=lambda s: (-len(s.rounds), -s.exact))
    return out, len(reads)


def _group(cell: list[_Read], buy: str, geo: Geometry) -> list[CTSetup]:
    """Greedy: the assignment played exactly in most of the rounds left takes those within CT_SETUP_OFF of it."""
    left, out = list(cell), []
    while len(left) >= config.SETUP_MIN_ROUNDS:
        cores = {tuple(sorted(x.posts.items())) for x in left if None not in x.posts.values()}
        best, members = None, []
        for key in sorted(cores):
            core = dict(key)
            m = [x for x in left if off_by(core, x.posts) <= config.CT_SETUP_OFF]
            if (_exact(core, m), len(m)) > ((_exact(best, members), len(members)) if best else (-1, -1)):
                best, members = core, m
        if best is None or len(members) < config.SETUP_MIN_ROUNDS:
            break
        out.append(_setup(best, members, cell, buy, geo))
        left = [x for x in left if x not in members]
    return out


def _exact(core: dict[str, str], members: list[_Read]) -> int:
    return sum(off_by(core, x.posts) == 0 for x in members)


def _setup(core: dict[str, str], members: list[_Read], cell: list[_Read], buy: str, geo: Geometry) -> CTSetup:
    members = sorted(members, key=lambda x: off_by(core, x.posts))
    expected = len(cell) * float(np.prod([sum(x.posts[p] == a for x in cell) / len(cell) for p, a in core.items()]))
    s = CTSetup(buy, core, [x.r.key for x in members], _exact(core, members), round(expected, 1))
    forward = beyond(geo.tmap.site_zones())
    for x in members:
        for p, a in x.posts.items():
            if a != core[p]:
                s.off[(p, a)] += 1
            if p in x.regions:
                s.spots.setdefault(p, Counter())[x.regions[p]] += 1
                s.up[p] += x.regions[p] in forward
    lasts = [x.last for x in members if x.last is not None]
    s.settled = float(np.median(lasts)) if lasts else None
    results = [x.r.won for x in members if x.r.won is not None]
    s.won, s.known = sum(not w for w in results), len(results)        # TRound.won is the T side's
    return s


def ct_setup_text(s: CTSetup, who, clock) -> list[str]:
    """Lines for one setup: the assignment and its counts, then each player's spots."""
    by_area = {a: sorted(who(p) for p, x in s.core.items() if x == a) for a in ("A", "Mid", "B")}
    head = (" / ".join(f"{a}: {', '.join(ps) or '-'}" for a, ps in by_area.items()) +
            f" ({s.buy}): {len(s.rounds)} rounds, {s.exact} exact (their usual areas alone: {s.expected:g})" +
            (f", held by {clock(s.settled)}" if s.settled is not None else "") +
            (f", CTs won {s.won} of {s.known}" if s.known else ""))
    off = ", ".join(f"{who(p)} {a or 'no spot'} {k}" for (p, a), k in s.off.most_common())
    spots = "; ".join(f"{who(p)} " + ", ".join(f"{reg} {k}" for reg, k in c.most_common(2)) +
                      (f", up front {s.up[p]}" if s.up[p] else "") for p, c in sorted(s.spots.items(), key=lambda kv: who(kv[0])))
    return [head] + (["    one off: " + off] if off else []) + ["    spots: " + spots]
