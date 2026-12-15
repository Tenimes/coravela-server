"""Situation search's like-for-like rules (designs/analyst_design.md section 4): which rounds and which moments of
them may be compared with the query at all, before any distance.

    economy(q, own_buy, buy, opp_buy, include_pistols) -> Economy
    Economy.reason(searched_buy, their_buy, pistolish) -> None (kept) | "buy" | "opp_buy" | "pistol"
    phase_ok(q, plant_t, ts, hold_sec) -> bool per candidate moment
    anchor(q, plant_t) -> the candidate round's moment of reference (None: the whole round)

Economy. By default the searched team's buy class must match the query's: a moment's (an interval's) own team, the
scouted team's buy in the moment's round (`own_buy`); a board or a play, full buys, and the opponent on a full buy too
where the facts know its buy. Pistol rounds and post-pistol rounds (Digest.pistolish: a half's second round, for both
teams) are left out, unless asked: `buy` given (a class, a list of classes, or "any"; then exactly those, pistol and
post-pistol rounds included, the opponent's buy unmatched unless `opp_buy` is given too), or `include_pistols=True`
(which also lets the default buy take "pistol"), or the query's own round is one of them (a moment in a pistol round
asks about pistol rounds). `opp_buy` given alone replaces only the opponent's default (a board's "full" with "any":
the same search with the opponent on any buy; the searched team's buy and the pistol rule stay). A round is left out
for "buy" (the searched team's) before "opp_buy" (the opponent's), so the two counts never overlap. The query's own
round, when the search keeps it (a play's example round), is never left out for its buy.

Phase. A pre-plant query is compared only with moments before the round's plant (the whole held formation before it);
a post-plant query only with moments after it, in rounds with a plant, aligned on the time since the plant (its clock
and time term are the time since the plant, as players read the bomb timer)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from src.app.analyst.similar_cache import SimilarError
from src.app.analyst.similar_query import Query

BUYS = ("pistol", "eco", "half", "force", "full")
ANY = "any"


@dataclass(frozen=True)
class Economy:
    """The buy classes kept for the searched team and its opponent (None: any) and whether pistol and post-pistol
    rounds are kept."""
    buy: frozenset[str] | None
    opp_buy: frozenset[str] | None
    pistols: bool

    def reason(self, searched_buy: str | None, their_buy: str | None, pistolish: bool) -> str | None:
        """Why a round is left out (None: kept). An unknown buy of the searched team fails a buy match; an unknown
        opponent buy passes it (the opponent is matched only where known)."""
        if pistolish and not self.pistols:
            return "pistol"
        if self.buy is not None and searched_buy not in self.buy:
            return "buy"
        if self.opp_buy is not None and their_buy is not None and their_buy not in self.opp_buy:
            return "opp_buy"
        return None

    def words(self) -> dict:
        return {"buy": None if self.buy is None else sorted(self.buy),
                "opp_buy": None if self.opp_buy is None else sorted(self.opp_buy), "pistols": self.pistols}


def economy(q: Query, own_buy: str | None, own_pistolish: bool, buy: object = None, opp_buy: object = None,
            include_pistols: bool = False) -> Economy:
    """The query's Economy (module doc). `own_buy` / `own_pistolish`: the scouted team's buy in the query's own round
    and whether that round is a pistol or post-pistol round (a board's: None / False)."""
    if not isinstance(include_pistols, bool):
        raise SimilarError("include_pistols is true or false")
    asked, asked_opp = _classes(buy, "buy"), _classes(opp_buy, "opp_buy")
    if buy is not None:                                   # asked: exactly that, pistol rounds included
        return Economy(asked, asked_opp, True)
    full = frozenset({"full", "pistol"} if include_pistols else {"full"})
    if q.self_key is not None and q.kind != "play":
        want, want_opp = (None if own_buy is None else frozenset({own_buy})), None
    else:
        want, want_opp = full, full
    if opp_buy is not None:                               # the opponent's alone: the rest stays the default
        want_opp = asked_opp
    return Economy(want, want_opp, include_pistols or own_pistolish)


def _classes(v: object, name: str) -> frozenset[str] | None:
    if v is None or v == ANY:
        return None
    got = [v] if isinstance(v, str) else v
    if not isinstance(got, (list, tuple)) or not got or not all(isinstance(x, str) and x in BUYS for x in got):
        raise SimilarError(f"{name} is one of {list(BUYS)}, a list of them, or {ANY!r}")
    return frozenset(got)


def anchor(q: Query, plant_t: float | None) -> float | None:
    """The candidate round's moment of reference: the query's clock; after the plant, as long after this round's
    plant as the query is after its own; None for a clock-free query (the whole round)."""
    if q.planted:
        return None if plant_t is None else plant_t + q.since_plant
    return q.t


def phase_ok(q: Query, plant_t: float | None, ts: np.ndarray, hold_sec: float) -> np.ndarray:
    """Per candidate moment ts: in the query's phase (module doc). Before the plant the formation read from ts over
    hold_sec must end before it."""
    if q.planted:
        return np.zeros(len(ts), dtype=bool) if plant_t is None else ts >= plant_t
    if plant_t is None:
        return np.ones(len(ts), dtype=bool)
    return ts + hold_sec < plant_t
