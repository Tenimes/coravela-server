"""Consistency audit: is what the engine says about a team's rounds even possible? A coach who finds one impossible
line ("bomb down since 2:13", two plants in one round) stops trusting every other line, and review panels kept
finding these by hand. Each check returns the round keys that fail it; `python -m src.layer3_reads ... --audit` prints them.

Checks (a reading's times are seconds after freeze end; the round clock runs GAME_ROUND_TIME_SEC, a planted bomb
GAME_BOMB_SEC more):
  times        the commit, the hit and the plant fall inside the round, in that order (commit <= hit)
  plant        a planted round has one plant, on the site the reading names (or the later site of an "A, then B")
  shape        no more players entered a site than the team has
  bomb         the bomb carrier is known in a round with a site hit (the page prints "bomb ?" otherwise)
  plays        every round with a site hit is in exactly one play or listed as a one-off
"""
from __future__ import annotations

from collections import Counter

from src import config
from src.layer3_reads.strats import Attempt, Strat


def audit(rounds: list, readings: list, attempts: list[Attempt], strats: list[Strat], one_offs: list[Attempt]) -> dict:
    """Check name -> round keys that fail it (empty lists when all is well)."""
    by = {r.key: r for r in rounds}
    end = config.GAME_ROUND_TIME_SEC + config.GAME_BOMB_SEC
    out: dict[str, list[str]] = {"times": [], "plant": [], "shape": [], "bomb": [], "plays": []}
    for rd, a in zip(readings, attempts):
        times = [t for t in (a.commit_t, a.hit_t, rd.plant_t) if t is not None]
        if any(t < 0 or t > end for t in times) or (a.commit_t is not None and a.hit_t is not None
                                                     and a.commit_t > a.hit_t + config.TACTICS_AUDIT_SLACK_SEC):
            out["times"].append(rd.key)
        tr = by.get(rd.key)
        if rd.planted and (tr is None or tr.plant is None or (tr.plant[1] and tr.plant[1] != rd.final_site
                                                                and tr.plant[1] != a.site)):
            out["plant"].append(rd.key)
        if sum(n for label, n in a.entries) > len(tr.players if tr is not None else ()) > 0:
            out["shape"].append(rd.key)
        if a.site and rd.planted and not a.bomb:
            out["bomb"].append(rd.key)
    grouped = Counter(x.key for s in strats for x in s.rounds) + Counter(x.key for x in one_offs)
    out["plays"] = sorted(k for k in {a.key for a in attempts if a.site} if grouped.get(k, 0) != 1)
    return out
