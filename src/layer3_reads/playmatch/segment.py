"""A round as a play (designs/play_match_design.md, section 1): described from freeze end to the round's end (`cut`);
v7 matches only its OPENING (`opening`): from freeze end to the plant, the planned part of the round (what follows the
plant, and much of mid-round, is reaction). Where two openings stop being alike is found by the score, not by a cut
here."""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

from src import config
from src.layer2_round.model import TRound
from src.layer3_reads.playmatch.model import Path, Play


@dataclass(frozen=True)
class Cut:
    t0: float
    t1: float


def track(r: TRound, side: str) -> TRound:
    """The side's players: the round itself for T, `r.ct` for CT."""
    return r if side == "T" else r.ct


def cut(r: TRound) -> Cut:
    """The round described as one play: 0 to its end."""
    return Cut(0.0, max(0.0, float(r.end_t)))


def opening(play: Play) -> Play:
    """The round's opening (phase "pre"): the whole round when it was never planted, else its samples before the
    plant (time < plant_t) and the grenades landed before it."""
    if play.plant_t is None:
        return replace(play, phase="pre")
    length = max((len(p.regions) for p in play.paths), default=0)
    cut_at = max(0, min(length, math.ceil((play.plant_t - play.t0) * config.PLAYMATCH_HZ - 1e-9)))
    t_cut = play.t0 + cut_at / config.PLAYMATCH_HZ
    return replace(play, phase="pre", t1=min(play.t1, t_cut - 1.0 / config.PLAYMATCH_HZ) if cut_at else play.t0,
                   paths=[_slice(p, 0, cut_at, play.t0) for p in play.paths],
                   utility=[u for u in play.utility if u.t < t_cut])


def _slice(p: Path, lo: int, hi: int, t0: float) -> Path:
    """The path's samples lo .. hi - 1, its steps those entered in that window (the first one at the window's start)."""
    hz = config.PLAYMATCH_HZ
    regions = p.regions[lo:hi]
    start, end = t0 + lo / hz, t0 + hi / hz
    inside = [(g, t) for g, t in p.steps if start < t < end]
    head = [(regions[0], start)] if regions else []
    return Path(p.player, p.name, regions, head + inside)
