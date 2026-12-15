"""Holds (designs/formation_design.md sections 13-14): where each player stood still, one round at a time, for the
per-player cards (src/layer3_reads/players/ct_cards.py, t_cards.py). CT: the round's `.ct` lane; T: its own lane.

Read from layer 2's round (`TRound` at TACTICS_SAMPLE_HZ), up to the round's end:
  hold      a stretch of a CT alive within CT_SETUP_HOLD_RADIUS_U of its first point (ct_round.hold's radius: a CT
            holding an angle swings across it) for PLAYER_HOLD_MIN_SEC or more: stationary or slow (its start can be
            the last second of the walk in, up to the radius away at a run). Holds are read
            greedily from freeze end and never overlap; a hold's region is the one he spent most of it in, its spot
            the mean of its positions (game units).
  runs      his regions in order (region, from, to), alive, to the round's end: what layer 3 needs to tell a transit
            area (players pass through it) from a held one.
  duel      his first duel (his first kill, death or firearm damage either way): where he stood, his kills and
            whether he died from it to PLAYER_DUEL_SEC after.
T only (`t_round_holds`): the round's cut (ct_pushes.cut_time: the Ts' first team hit, else the plant, else the end)
and the primary attempt's roles (round_roles: the entry, the lurkers; door time as the commit).
The round's first contact is its first kill or firearm damage (either side): an early grenade's damage is not one
(counting it ends the opening at 10.6 s median instead of 16 s, before most CTs are in their spots).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from src import config
from src.layer2_round.ct_pushes import cut_time
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import TRound
from src.layer2_round.round_roles import roles
from src.layer2_round.round_timeline import Timeline
from src.layer2_round.site_hits import episodes, hits_at, primary
from src.layer2_round.tactical_map import SITES


@dataclass(frozen=True)
class Hold:
    t0: float
    t1: float
    region: str
    x: float
    y: float

    @property
    def dur(self) -> float:
        return self.t1 - self.t0


def holds(times: np.ndarray, xy: np.ndarray, alive: np.ndarray, regions: np.ndarray, radius: float, need: float
          ) -> list[Hold]:
    """Every hold of one player (module doc), by start."""
    out, n, i = [], len(times), 0
    ok = alive & np.isfinite(xy).all(axis=1)
    while i < n:
        if not ok[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and ok[j + 1] and np.hypot(*(xy[j + 1] - xy[i])) <= radius:
            j += 1
        if times[j] - times[i] >= need:
            names, counts = np.unique(regions[i:j + 1].astype(str), return_counts=True)
            mx, my = xy[i:j + 1].mean(axis=0)
            out.append(Hold(float(times[i]), float(times[j]), str(names[np.argmax(counts)]), float(mx), float(my)))
            i = j + 1
        else:
            i += 1
    return out


def runs(times: np.ndarray, regions: np.ndarray, alive: np.ndarray, end: float) -> list[tuple[str, float, float]]:
    """(region, from, to) of each stay in one region, alive, before `end`."""
    keep = np.flatnonzero(alive & (times < end))
    out: list[tuple[str, float, float]] = []
    for k in keep:
        name, t = str(regions[k]), float(times[k])
        if out and out[-1][0] == name and k > 0 and alive[k - 1]:
            out[-1] = (name, out[-1][1], t)
        else:
            out.append((name, t, t))
    return out


def first_contact(r: TRound) -> float:
    """The round's first contact (module doc), else its end."""
    return float(min((c.t for c in r.contacts if c.firearm or c.kind in ("kill", "death")), default=r.end_t))


def duel(r: TRound, p: str, side: str = "CT") -> dict | None:
    """His first duel (module doc): {"t", "region", "kills", "died"}; None without one. The round's contacts are the
    Ts' (a CT is their `other`)."""
    mine = (lambda c: c.other == p) if side == "CT" else (lambda c: c.player == p)
    duels = [c.t for c in r.contacts if mine(c) and (c.firearm or c.kind in ("kill", "death"))]
    if not duels:
        return None
    t = min(duels)
    end = t + config.PLAYER_DUEL_SEC
    kill = "death" if side == "CT" else "kill"
    kills = sum(1 for c in r.contacts if c.kind == kill and mine(c) and t <= c.t <= end)
    lane = r.ct if side == "CT" else r
    died = any(d.player == p and t <= d.t <= end for d in lane.deaths)
    k = min(int(np.searchsorted(lane.times, t, side="right")) - 1, len(lane.times) - 1)
    return {"t": round(float(t), 2), "region": str(lane.regions[p][max(k, 0)]), "kills": kills, "died": died}


def _players(r: TRound, lane: TRound, side: str) -> dict:
    out = {}
    for p in lane.players:
        hs = holds(lane.times, lane.pos[p][:, :2], lane.alive[p], lane.regions[p], config.CT_SETUP_HOLD_RADIUS_U,
                   config.PLAYER_HOLD_MIN_SEC)
        out[p] = {"holds": [[h.t0, h.t1, h.region, round(h.x, 1), round(h.y, 1)] for h in hs],
                  "runs": [[a, round(t0, 2), round(t1, 2)] for a, t0, t1 in
                           runs(lane.times, lane.regions[p], lane.alive[p], float(r.end_t) + 1.0)],
                  "duel": duel(r, p, side)}
    return out


def round_holds(r: TRound) -> dict:
    """One CT round: {"key", "buy", "won" (the CTs won), "plant", "first", "players": {id: {"holds": [[t0, t1,
    region, x, y]], "runs": [[region, t0, t1]], "duel"}}}."""
    return {"key": r.key, "buy": r.round_type_ct, "won": None if r.won is None else not r.won,
            "plant": r.plant[1] if r.plant else None, "first": round(first_contact(r), 2),
            "players": _players(r, r.ct, "CT")}


def t_round_holds(r: TRound, geo: Geometry) -> dict:
    """One T round, as round_holds (won: the Ts won) plus "cut" and "roles" {"site", "entry", "lurkers"} (None
    without an attempt)."""
    tl = Timeline(r, geo)
    main = primary([e for s in SITES for e in episodes(hits_at(tl, s))])
    ro = None
    if main is not None:
        x = roles(tl, main, main.door_t)
        ro = {"site": main.site, "entry": x.entry, "lurkers": [lk.player for lk in x.lurkers]}
    return {"key": r.key, "buy": r.round_type_t, "won": r.won, "plant": r.plant[1] if r.plant else None,
            "first": round(first_contact(r), 2), "cut": round(cut_time(r, geo), 2), "roles": ro,
            "players": _players(r, r, "T")}
