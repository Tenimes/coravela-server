"""How telling it is to be in a region at a moment (designs/play_match_design.md, section 2): the distinctiveness
weight that keeps the score off spawn.

From every play of the side in the run (the team's and the field's), the share p of living players in each region
per PLAYMATCH_WEIGHT_BIN_SEC time bin. A player-second in a region that p of the side occupy then weighs
    w = clip(log(COMMON_P / p) / log(COMMON_P / RARE_P), 0, 1)
0 where at least PLAYMATCH_WEIGHT_COMMON_P of the side stand (spawn, the first seconds out of it: every round has
them), 1 at PLAYMATCH_WEIGHT_RARE_P or rarer, linear in log p between (-log p is the surprise of being there). A dead
player weighs 0. Built once per run; a play's weights are on its own clock (second k of the play).
"""
from __future__ import annotations

import numpy as np

from src import config
from src.layer3_reads.playmatch.model import DEAD, Play


class Occupancy:
    """The side's occupancy table: counts[bin, region code] of living player-seconds, over a run's plays."""

    def __init__(self, plays: list[Play], code: dict[str, int]):
        self.code = code
        self.bin = max(1, int(round(config.PLAYMATCH_WEIGHT_BIN_SEC * config.PLAYMATCH_HZ)))   # samples per bin
        n_bins = 1 + max((len(p.regions) for pl in plays for p in pl.paths), default=1) // self.bin
        self.counts = np.zeros((n_bins, len(code) + 1), dtype=np.float64)       # last column: a name not in `code`
        for pl in plays:
            for path in pl.paths:
                r, k = self._codes(path.regions)
                ok = r >= 0
                np.add.at(self.counts, (k[ok] // self.bin, r[ok]), 1.0)
        totals = self.counts.sum(axis=1, keepdims=True)
        self.share = np.divide(self.counts, totals, out=np.zeros_like(self.counts), where=totals > 0)

    def _codes(self, regions: list[str]) -> tuple[np.ndarray, np.ndarray]:
        """(region column per sample, -1 when dead; the sample index)."""
        other = len(self.code)
        r = np.array([-1 if g == DEAD else self.code.get(g, other) for g in regions], dtype=np.int64)
        return r, np.arange(len(regions))

    def weights(self, regions: list[str]) -> np.ndarray:
        """One path's weight per sample (0 when dead)."""
        r, k = self._codes(regions)
        b = np.minimum(k // self.bin, len(self.share) - 1).astype(np.int64)
        p = np.where(r >= 0, self.share[b, np.maximum(r, 0)], 1.0)
        return np.where(r >= 0, weight(p), 0.0).astype(np.float32)


def weight(p: np.ndarray) -> np.ndarray:
    """The distinctiveness of an occupancy share p (section 2): 0 at COMMON_P or above, 1 at RARE_P or below."""
    common, rare = config.PLAYMATCH_WEIGHT_COMMON_P, config.PLAYMATCH_WEIGHT_RARE_P
    p = np.maximum(np.asarray(p, dtype=np.float64), 1e-9)
    return np.clip(np.log(common / p) / np.log(common / rare), 0.0, 1.0)


def play_weights(plays: list[Play], occ: Occupancy, slots: int, length: int) -> np.ndarray:
    """(n_plays, slots, length) every path's weights, zero past its end and in unused slots."""
    out = np.zeros((len(plays), slots, length), dtype=np.float32)
    for k, pl in enumerate(plays):
        for s, path in enumerate(pl.paths[:slots]):
            w = occ.weights(path.regions)[:length]
            out[k, s, :len(w)] = w
    return out
