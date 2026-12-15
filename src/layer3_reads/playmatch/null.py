"""How high a group of n rounds must score to be more than chance (v7, designs/play_match_design.md section 3c).

A group is a centre and its n - 1 members; its statistic is the members' mean S to the centre. Chance groups come
from rounds that share no plan with the centre, scoring high anyway. Two kinds of such rounds (the null pool):
  pseudo  PLAYMATCH_NULL_PSEUDO pseudo-rounds, five of the team's own players each taken from another round
          (`pseudo_rounds`): the team's habits and paths without one call behind them (the old coordination null);
  field   the opponents' rounds on the same side (another team, another plan); already scored against every team
          round for field.py, so free.
PLAYMATCH_NULL_KINDS picks which the null holds; the default is pseudo only: c(n) asks "more alike than chance". The
field answers another question, "theirs or the map's standard" (field.py's badge): with it in the null, c(n) became
the bar of "more alike than the standard", and the map's standard openings, run by every team, set it so high that
FUT's T kept one play. Every team round is a centre that could
gather a chance group. Per centre, PLAYMATCH_NULL_DRAWS draws of a pool as large as the team's other rounds from its own
null S (without replacement while its null is that large: each null round at most once a draw); a chance group of size n is the best n - 1
of a draw, its statistic their mean (the greedy centre pick takes the best neighbours, so this is the selection a
real group goes through, the share rule left out: conservative). Over all centres and draws that gives, per n, the
distribution of the best chance statistic one centre reaches; the run has as many centres as team rounds, so

    expected chance groups of size n at statistic x = team rounds x P(chance statistic >= x)

and c(n) is the statistic above which that is under PLAYMATCH_CHANCE_GROUPS (1.0): about the quantile 1 - 1 / team
rounds of the chance statistic. A group is a play when its statistic is above c(n).
The best n - 1 of a draw has a lower mean as n grows, so c(n) falls with n (made non-increasing): a pair of rounds
needs a far higher S than a group of ten. A null S under PLAYMATCH_PAIR_LIST_MIN_S, or ruled out (rules.py), counts
0: such a round could never join a group. Deterministic (PLAYMATCH_NULL_SEED)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from src import config
from src.layer3_reads.playmatch.model import Path, Play

EPS = 1e-9


def pseudo_rounds(team: list[Play], n: int, seed: int) -> list[Play]:
    """n pseudo-rounds (team "pseudo", keys "null:<k>"): each of five distinct team rounds gives one path of a player
    not yet taken, so a pseudo-round is five different people from five rounds. It is as long as its shortest source
    (it "plants" when the first of them did: a real opening also ends at its plant)."""
    rng = np.random.default_rng(seed)
    usable = [p for p in team if p.paths and max(len(x.regions) for x in p.paths) > 0]
    out: list[Play] = []
    for k in range(n if len(usable) >= 2 else 0):
        picked = rng.choice(len(usable), size=min(5, len(usable)), replace=False)
        used: set[str] = set()
        paths: list[Path] = []
        for r in picked:
            options = [x for x in usable[r].paths if x.player not in used]
            if options:
                x = options[int(rng.integers(len(options)))]
                used.add(x.player)
                paths.append(x)
        length = min(len(x.regions) for x in paths)
        hz = config.PLAYMATCH_HZ
        paths = [Path(x.player, x.name, x.regions[:length], [s for s in x.steps if s[1] < length / hz]) for x in paths]
        out.append(Play(f"null:{k}", team[0].side, "pseudo", 0.0, max(length - 1, 0) / hz, "full", paths, [],
                        phase="pre"))
    return out


@dataclass
class Chance:
    """The chance thresholds of one run: c(n) per group size and the expected chance groups at a statistic."""
    team_rounds: int
    samples: np.ndarray              # (centres x draws, sizes): the best chance statistic for n = 2, 3, ...
    c: np.ndarray                    # c(n) for n = 2, 3, ... (index n - 2), non-increasing

    def passes(self, stat: float, n: int) -> bool:
        """Whether a group of n with this statistic is more than chance: above c(n)."""
        return stat > self.threshold(n) + EPS

    def threshold(self, n: int) -> float:
        """c(n); past the sizes simulated, the largest one's (c only falls with n: conservative)."""
        return float(self.c[min(max(n, 2), len(self.c) + 1) - 2]) if len(self.c) else float("inf")

    def expected(self, stat: float, n: int) -> float:
        """How many groups of n rounds with at least this statistic chance alone gives over the run."""
        if not len(self.c):
            return float("nan")
        col = self.samples[:, min(max(n, 2), len(self.c) + 1) - 2]
        return float(self.team_rounds * np.mean(col >= stat - EPS))

    def table(self) -> dict[str, float]:
        return {str(n): round(self.threshold(n), 3) for n in range(2, len(self.c) + 2)}


def chance(null: list[np.ndarray], team_rounds: int, max_n: int) -> Chance:
    """The run's Chance from each team round's null S (its S with every field round and pseudo-round, 0 where it is
    under PLAYMATCH_PAIR_LIST_MIN_S or ruled out), for group sizes 2 .. max_n."""
    rng = np.random.default_rng(config.PLAYMATCH_NULL_SEED)
    pool = max(team_rounds - 1, 1)
    k = max(min(max_n, team_rounds) - 1, 1)
    tops = []
    for s in null:
        if not len(s):
            continue
        s = np.asarray(s, dtype=float)
        if len(s) >= pool:          # each null round at most once in a draw, as each team round is in the run
            draw = np.take_along_axis(np.broadcast_to(s, (config.PLAYMATCH_NULL_DRAWS, len(s))),
                                      np.argsort(rng.random((config.PLAYMATCH_NULL_DRAWS, len(s))), axis=1)[:, :pool], axis=1)
        else:
            draw = rng.choice(s, size=(config.PLAYMATCH_NULL_DRAWS, pool), replace=True)
        top = -np.sort(-draw, axis=1)[:, :k]
        tops.append(np.cumsum(top, axis=1) / np.arange(1, top.shape[1] + 1))
    if not tops:
        return Chance(team_rounds, np.zeros((0, 0)), np.zeros(0))
    samples = np.concatenate(tops)
    # the ceil(T)-th best sample, T the tail a run may hold: fewer than T samples lie above it, so a statistic above
    # it is expected fewer than PLAYMATCH_CHANCE_GROUPS times over the run's centres
    tail = config.PLAYMATCH_CHANCE_GROUPS * len(samples) / max(team_rounds, 1)
    at = int(np.clip(len(samples) - np.ceil(tail - EPS), 0, len(samples) - 1))
    c = np.minimum.accumulate(np.sort(samples, axis=0)[at])
    return Chance(team_rounds, samples, c)
