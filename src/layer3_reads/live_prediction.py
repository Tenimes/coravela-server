"""Live read: from what the CTs can know at a moment of the round, which site is coming? (fog of war)

At each checkpoint (TACTICS_LIVE_CHECKPOINTS_SEC after freeze end) a round is reduced to what a CT could know by then:
  landed      each grenade that has gone off, by kind and landing region ("smoke Mid Donut"): CTs see where it lands,
              not who threw it or from where
  seen        the lane a T was in when a CT saw him (the demo's spotted-by list, living players only)
  fight       the lane of every fight so far (damage, kills, deaths)
Never the T positions themselves, never the future. Only rounds whose site hit comes after the checkpoint are scored
(a hit already on the site needs no prediction).

The read is the side of the map with more evidence: each token counts for the side its region is on (the region
editor's group; Mid counts for neither), a grenade TACTICS_LIVE_W_LANDED, a sighting or a fight TACTICS_LIVE_W_CONTACT; a tie or no
evidence reads as the team's favourite site. It learns nothing, so it cannot overfit. A naive Bayes model on the same
tokens, learned leave-one-demo-out, did worse than the favourite site on FUT (dozens of thin, correlated tokens): the
counted side beat it, 66 % against 56 % for "always B" at 1:40 and 65 % against 55 % at 1:30 (107 / 84 undecided
rounds), and faded to the baseline by 1:10 (the rounds still undecided then are the slow ones built to mislead).
On MOUZ, a team it was never looked at for (3 demos, 23 hits): 70 % / 74 % against 65 % at 1:40 / 1:30. Counting only
a site's entrances and the site itself instead of its whole side did worse on both teams (FUT 60 % at 1:40).
"Noise on the wrong side" (the read pointed at the other site) is how often their early noise misleads a CT.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import numpy as np

from src import config
from src.layer3_reads.strats import Attempt, lane_of
from src.layer2_round.tactical_map import SITES, TacticalMap


@dataclass(frozen=True)
class Snapshot:
    key: str
    t: float                    # the checkpoint, seconds after freeze end
    site: str                   # the answer
    tokens: frozenset[str]


def snapshots(rounds: list, attempts: list[Attempt], tmap: TacticalMap) -> list[Snapshot]:
    """Every (round, checkpoint) with the site still to be hit."""
    by = {r.key: r for r in rounds}
    out = []
    for a in attempts:
        r = by.get(a.key)
        if r is None or not a.site or a.hit_t is None:
            continue
        for t in config.TACTICS_LIVE_CHECKPOINTS_SEC:
            if a.hit_t > t:
                out.append(Snapshot(a.key, t, a.site, frozenset(_tokens(r, t, tmap))))
    return out


def _tokens(r, t: float, tmap: TacticalMap) -> set[str]:
    toks = {f"landed {g.kind} {tmap.land_region(g)}" for g in r.grenades if g.land_t <= t and g.kind != "decoy"}
    for p, spans in (r.seen or {}).items():
        for t0, _t1 in spans:
            if t0 <= t:
                i = int(np.searchsorted(r.times, t0))
                region = str(r.regions[p][min(i, len(r.times) - 1)])
                toks.add(f"seen at {lane_of(tmap, region)}")
    toks |= {f"fight at {lane_of(tmap, c.region)}" for c in r.contacts if c.t <= t}
    return toks


def side_of(tok: str, tmap: TacticalMap) -> str | None:
    """The side of the map a token's place is on: the region editor's group of the landing region, or of the lane a
    T was seen or fought in (a lane is named after its region); Mid and spawn count for neither."""
    place = tok.split(" ", 2)[2]
    f = tmap.flags.get(place)
    return f.group if f is not None and f.group in SITES else None


def read(s: Snapshot, tmap: TacticalMap, favourite: str) -> tuple[str, float]:
    """(the site the evidence points at, its margin: A-side weight minus B-side weight)."""
    margin = 0.0
    for tok in s.tokens:
        w = config.TACTICS_LIVE_W_LANDED if tok.startswith("landed") else config.TACTICS_LIVE_W_CONTACT
        side = side_of(tok, tmap)
        margin += w if side == SITES[0] else -w if side == SITES[1] else 0.0
    return (SITES[0] if margin > 0 else SITES[1] if margin < 0 else favourite), margin


def score(snaps: list[Snapshot], tmap: TacticalMap) -> list[dict]:
    """Per checkpoint: rounds still undecided, the read's accuracy, the favourite site's, and how often the
    evidence pointed at the wrong site (a tie is no evidence), with the favourite site's accuracy on those rounds."""
    fav = Counter(s.site for s in snaps).most_common(1)[0][0] if snaps else SITES[1]
    rows = []
    for t in config.TACTICS_LIVE_CHECKPOINTS_SEC:
        mine = [s for s in snaps if s.t == t]
        if not mine:
            continue
        reads = [read(s, tmap, fav) for s in mine]
        decided = [(r, s) for r, s in zip(reads, mine) if r[1] != 0]
        rows.append({"t": t, "n": len(mine), "accuracy": round(sum(r[0] == s.site for r, s in zip(reads, mine)) / len(mine), 3),
                     "baseline": round(sum(s.site == fav for s in mine) / len(mine), 3),
                     "evidence": len(decided), "wrong_side": sum(r[0] != s.site for r, s in decided),
                     "baseline_evidence": round(sum(s.site == fav for _, s in decided) / len(decided), 3) if decided else None})
    return rows
