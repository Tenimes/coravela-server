"""Staples: lineups a team throws whatever site it plays (spawn smokes), so they never point to a site.

A staple never votes for a set play's site, never sets the commit and never makes an "other site first" prior
on its own. Two rules (design U2):
  * provisional, below STAPLE_MIN_ELIGIBLE eligible rounds: thrown before the plant in PROVISIONAL_STAPLE_SHARE of
    buy rounds (counted on those buy rounds only: counting pistol / eco throws over buy rounds gave shares above 1);
  * decided, with enough rounds: the token shows no site preference, shown and not assumed (the whole
    Newcombe interval of P(token | primary A) - P(token | primary B) lies within +- STAPLE_SITE_DELTA_UB),
    and it is thrown far from the commit (median |throw - commit| >= STAPLE_DECOUPLE_SEC), unlike an execute.
Eligible rounds are buy rounds (full / force) with a primary attempt; "thrown" means before the plant.

A map's opening utility (opening_tokens) is wider than one team's staples: the lineups every team throws in the first
seconds of many rounds (Ancient's B Frontside molotov), thrown before PLAY_FAKE_MIN_START_SEC in PLAY_FAKE_OPENER_SHARE
of the buy rounds of each group (the scouted team, the field). It is no site work for a fake (t_rotations.py).
"""
from __future__ import annotations

from collections import Counter

import numpy as np

from src import config
from src.layer2_round.lineups import Throw, Token
from src.layer2_round.model import TRound
from src.layer2_round.round_reading import RoundReading
from src.layer2_round.stats import newcombe

BUYS = ("full", "force")


def provisional_staples(tokens: dict[str, Token], throws: dict[str, list[Throw]], rounds: list[TRound]) -> set[str]:
    buys = [r for r in rounds if r.round_type_t in BUYS]
    if len(buys) < config.TACTICS_LINEUP_MIN_ROUNDS:
        return set()
    thrown = Counter(tok for r in buys for tok in {t.token for t in throws.get(r.key, [])
                                                   if t.throw_t < (r.plant[0] if r.plant else np.inf)})
    return {t for t in tokens if thrown[t] / len(buys) >= config.TACTICS_PROVISIONAL_STAPLE_SHARE}


def decided_staples(tokens: dict[str, Token], throws: dict[str, list[Throw]], readings: list[RoundReading],
                    rounds: list[TRound]) -> set[str] | None:
    """The decided staples, or None while there are fewer than STAPLE_MIN_ELIGIBLE eligible rounds."""
    buy = {r.key for r in rounds if r.round_type_t in BUYS}
    eligible = [rd for rd in readings if rd.key in buy and rd.primary is not None]
    if len(eligible) < config.TACTICS_STAPLE_MIN_ELIGIBLE:
        return None
    by_site = {s: [rd for rd in eligible if rd.primary.site == s] for s in ("A", "B")}
    if not by_site["A"] or not by_site["B"]:
        return None
    return {tok for tok in tokens if _site_free(tok, by_site, throws) and _decoupled(tok, eligible, throws)}


def _thrown(tok: str, rd: RoundReading, throws: dict[str, list[Throw]]) -> list[Throw]:
    end = rd.plant_t if rd.plant_t is not None else np.inf
    return [t for t in throws.get(rd.key, []) if t.token == tok and t.throw_t < end]


def _site_free(tok: str, by_site: dict[str, list[RoundReading]], throws: dict[str, list[Throw]]) -> bool:
    k = {s: sum(1 for rd in rds if _thrown(tok, rd, throws)) for s, rds in by_site.items()}
    lo, hi = newcombe(k["A"], len(by_site["A"]), k["B"], len(by_site["B"]), config.TACTICS_STAPLE_CI_Z)
    return max(abs(lo), abs(hi)) <= config.TACTICS_STAPLE_SITE_DELTA_UB


def _decoupled(tok: str, eligible: list[RoundReading], throws: dict[str, list[Throw]]) -> bool:
    gaps = [abs(t.throw_t - rd.commit_t) for rd in eligible if rd.commit_t is not None
            for t in _thrown(tok, rd, throws)]
    return bool(gaps) and float(np.median(gaps)) >= config.TACTICS_STAPLE_DECOUPLE_SEC


def opening_tokens(throws: dict[str, list[Throw]], groups: list[list[TRound]]) -> set[str]:
    """The tokens thrown before PLAY_FAKE_MIN_START_SEC in PLAY_FAKE_OPENER_SHARE or more of every group's buy rounds
    (module doc); `throws` per round key, from tokens learned on all the groups' rounds together."""
    shares = []
    for rounds in groups:
        buys = [r for r in rounds if r.round_type_t in BUYS]
        if not buys:
            return set()
        early = Counter(tok for r in buys for tok in {t.token for t in throws.get(r.key, [])
                                                      if t.throw_t < config.PLAY_FAKE_MIN_START_SEC})
        shares.append({tok: k / len(buys) for tok, k in early.items()})
    if not shares:
        return set()
    return {tok for tok in shares[0] if all(s.get(tok, 0.0) >= config.PLAY_FAKE_OPENER_SHARE for s in shares)}
