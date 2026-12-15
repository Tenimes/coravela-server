"""How long and how distinctively two openings stay together (designs/play_match_design.md, sections 2 and 2b).

v7 (the founder's decision): only the OPENING is matched, anchored at freeze end. Both plays are a round's pre-plant
part (segment.opening) and start at t = 0; the score reads them from there on.
  1. Per player pair, a banded DTW over the two region sequences from (0, 0) to the end of the shorter (1 /
     PLAYMATCH_HZ s a step). The band grows with the round clock (`band_steps`): PLAYMATCH_BAND_START_SEC at freeze
     end to PLAYMATCH_BAND_MAX_SEC by PLAYMATCH_BAND_FULL_AT_SEC, the timing tolerance. A cell costs the NavMesh
     travel between the two regions (/ PLAYMATCH_REGION_SCALE_U) plus the drift |dt| / PLAYMATCH_ALIGN_TIME_SCALE_SEC,
     capped at 1. The path, read back, gives each second of the pair (cell (i, j) is second (i + j) // 2) a cost and a
     drift.
  2. The players paired: Hungarian on each player pair's own prefix score, blind to who is who, the tie going to the
     same steamid; one pair dropped when 3 or more are matched (best n - 1 of n): of every drop, the one whose group
     score is highest.
  3. The play's gain at second k (v5): the SUM over the kept pairs where someone is alive of w_kp (THETA - cost_kp),
     w_kp the mean distinctiveness (weights.py) of the pair's two players, divided by PLAYMATCH_FULL_TEAM_KEPT; 0 where
     fewer than PLAYMATCH_MIN_ALIVE_ALIGN of either play are alive. Quorum (v7): a second where fewer than
     PLAYMATCH_QUORUM kept pairs are together (cost under THETA) gains only its negative part: a duo together on rare
     ground no longer outscores the others apart on common ground.
  4. Rule A (v7): the opening ends at the first second either play has fewer than PLAYMATCH_MIN_ALIVE_START alive.
  5. R_t = the running sum of the gains from 0; S = max(0, max R_t); the split time t* the EARLIEST second reaching it
     (later seconds of zero gain, a dead player's or spawn's, are not part of the match).
S is symmetric: every pair is computed in one canonical orientation (by play key), ties included. One match per pair.

Speed: the DTW is the heavy part. It runs in numpy across every player pair of a chunk of play pairs at once: the
band makes it a fixed-width recurrence (one row of 2 * band + 1 cells per step, cells outside the growing band at
inf), the read-back is one vectorised walk, the player pairing a minimum over the 120 permutations of 5.
"""
from __future__ import annotations

import hashlib
import itertools
import pickle
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

from src import config
from src.layer2_round.geometry import Geometry, nav_geometry
from src.layer2_round.tactical_map import load_tactical_map
from src.layer3_reads.playmatch import weights as weights_mod
from src.layer3_reads.playmatch.model import DEAD, Play
from src.layer3_reads.playmatch.weights import Occupancy, play_weights

MAX_PLAYERS = 5              # a side's players: every play's paths are padded to this many
CHUNK_PAIRS = 1200           # play pairs per numpy batch (memory, not results)
PERMS = np.array(list(itertools.permutations(range(MAX_PLAYERS))), dtype=np.int64)
# Taken off a player pairing's assignment score (never off a reported score) when the two paths are different players.
# Equally good pairings are common (five players stacking one route, identical copies): the plain argmax then picks
# any and "N of 5 roles by the same player" turns arbitrary. Summed over five pairs it is at most 5e-6, far under any
# score difference that means anything.
OTHER_PLAYER_TIE = 1e-6
# the config the score reads (the words' and the page's constants are not here: changing them must not rescore)
SCORE_CONFIG = ("PLAYMATCH_HZ", "PLAYMATCH_REGION_SCALE_U", "PLAYMATCH_BAND_START_SEC", "PLAYMATCH_BAND_MAX_SEC",
                "PLAYMATCH_BAND_FULL_AT_SEC", "PLAYMATCH_ALIGN_TIME_SCALE_SEC", "PLAYMATCH_ALIGN_THETA",
                "PLAYMATCH_WEIGHT_BIN_SEC", "PLAYMATCH_WEIGHT_COMMON_P", "PLAYMATCH_WEIGHT_RARE_P",
                "PLAYMATCH_FULL_TEAM_KEPT", "PLAYMATCH_MIN_ALIVE_ALIGN", "PLAYMATCH_MIN_ALIVE_START", "PLAYMATCH_QUORUM")
UNMATCHED = 1e-3             # a real path left unmatched loses this, so of equal pairings the one matching most wins
ENDED = -1e6                 # a second past rule A's end or the overlap: no running score climbs past it


class RegionCost:
    """The region x region cost of one map, with three extra symbols after the regions: dead, other (a name the
    map does not know: 1 against everything, itself included) and void (past a sequence's end: never a cell)."""

    def __init__(self, names: list[str], travel: np.ndarray, scale: float):
        r = len(names)
        self.names = names
        self.index = {n: i for i, n in enumerate(names)}
        self.dead, self.other, self.void = r, r + 1, r + 2
        m = np.ones((r + 3, r + 3), dtype=np.float32)
        m[:r, :r] = np.minimum(np.nan_to_num(np.asarray(travel, dtype=float), nan=np.inf) / scale, 1.0)
        np.fill_diagonal(m[:r, :r], 0.0)
        m[self.dead, self.dead] = 0.0
        m[self.void, :] = np.inf
        m[:, self.void] = np.inf
        self.matrix = m
        self.size = r + 3

    def code(self, region: str) -> int:
        if region == DEAD:
            return self.dead
        return self.index.get(region, self.other)

    def between(self, a: str, b: str) -> float:
        return float(self.matrix[self.code(a), self.code(b)])


@lru_cache(maxsize=None)
def _nav_travel(map_name: str) -> tuple[tuple[str, ...], np.ndarray]:
    """The NavMesh region matrix, built once per map per process (nav_geometry caches its own fields on disk)."""
    geo = nav_geometry(load_tactical_map(map_name))
    return tuple(geo.tmap.names), geo.rn


def region_cost(map_name: str, geo: Geometry | None = None) -> RegionCost:
    """The map's region cost at the current PLAYMATCH_REGION_SCALE_U; `geo` replaces the NavMesh (tests: flat)."""
    names, travel = (tuple(geo.tmap.names), geo.rn) if geo is not None else _nav_travel(map_name)
    return RegionCost(list(names), travel, config.PLAYMATCH_REGION_SCALE_U)


def band_steps(t: np.ndarray) -> np.ndarray:
    """The DTW band (steps) at round time t (s): PLAYMATCH_BAND_START_SEC at 0 rising linearly to
    PLAYMATCH_BAND_MAX_SEC by PLAYMATCH_BAND_FULL_AT_SEC, then flat."""
    lo, hi, full = config.PLAYMATCH_BAND_START_SEC, config.PLAYMATCH_BAND_MAX_SEC, config.PLAYMATCH_BAND_FULL_AT_SEC
    sec = lo + (hi - lo) * np.clip(np.asarray(t, dtype=float) / max(full, 1e-9), 0.0, 1.0)
    return np.floor(sec * config.PLAYMATCH_HZ + 1e-9).astype(np.int64)


def max_band() -> int:
    """The widest the band gets (steps): the DTW's fixed width."""
    return int(band_steps(np.array([max(config.PLAYMATCH_BAND_FULL_AT_SEC, 0.0)]))[0])


def in_band(i: np.ndarray, j: np.ndarray) -> np.ndarray:
    """Whether cell (i, j) lies in the band: |j - i| within the band at its time (i + j) / 2, symmetric in i and j."""
    return np.abs(j - i) <= band_steps((i + j) / 2.0 / config.PLAYMATCH_HZ)


def cell_costs(rc: RegionCost, band: int) -> np.ndarray:
    """(2 * band + 1, size * size): a cell's cost per band column (offset d = column - band steps): the region cost
    plus |d| / PLAYMATCH_HZ / PLAYMATCH_ALIGN_TIME_SCALE_SEC, capped at 1; void stays inf."""
    dt = np.abs(np.arange(2 * band + 1) - band) / config.PLAYMATCH_HZ / config.PLAYMATCH_ALIGN_TIME_SCALE_SEC
    m = rc.matrix[None, :, :]
    return np.where(np.isinf(m), np.inf, np.minimum(m + dt[:, None, None], 1.0)).reshape(len(dt), -1).astype(np.float32)


# ── the alignment ───────────────────────────────────────────────────────────

def _encode(plays: list[Play], rc: RegionCost) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(paths (n_plays, MAX_PLAYERS, T) region codes, void past a play's end and in unused slots; each play's
    length in steps; its path count)."""
    lens = np.array([max((len(p.regions) for p in pl.paths), default=0) for pl in plays], dtype=np.int64)
    seq = np.full((len(plays), MAX_PLAYERS, max(int(lens.max(initial=0)), 1)), rc.void, dtype=np.int32)
    for k, pl in enumerate(plays):
        for s, path in enumerate(pl.paths[:MAX_PLAYERS]):
            seq[k, s, :lens[k]] = [rc.code(r) for r in padded(path.regions, int(lens[k]))]
    counts = np.array([min(len(pl.paths), MAX_PLAYERS) for pl in plays], dtype=np.int64)
    return seq, lens, counts


def padded(regions: list[str], length: int) -> list[str]:
    """A path as long as its play: dead from its end on (a short path is a player who died)."""
    return list(regions[:length]) + [DEAD] * (length - len(regions[:length]))


def _forward(x: np.ndarray, y: np.ndarray, flat: np.ndarray, size: int, band: int) -> np.ndarray:
    """The banded DTW's choices, (L, 2 * band + 1, n) int8: 0 diagonal, 1 from above (x moved, y waited), 2 from the
    left. Cell (i, i + d) for |d| <= band lives in column d + band; cells outside the growing band (`in_band`) cost
    inf. The cell left of it in the same row is the one sequential dependency, the two from the row above are vector
    reads. Ties go diagonal, then above, then left."""
    n, length = x.shape
    w = 2 * band + 1
    xt = np.ascontiguousarray((x * size).T)
    yt = np.ascontiguousarray(np.pad(y, ((0, 0), (band, band)), constant_values=size - 1).T)
    col = (np.arange(w) * size * size)[:, None]
    rows = np.arange(length)[:, None]
    shut = np.where(in_band(rows, rows + np.arange(w)[None, :] - band), 0.0, np.inf).astype(np.float32)   # (L, w)
    inf = np.float32(np.inf)
    prev = np.full((w + 1, n), inf, dtype=np.float32)   # one spare row of inf: the "above-right" of the edge
    prev[band] = 0.0                                     # the virtual cell before (0, 0)
    cur = np.full_like(prev, inf)
    ptr = np.empty((length, w, n), dtype=np.int8)
    for i in range(length):
        cost = flat[col + xt[i][None, :] + yt[i:i + w]] + shut[i][:, None]     # (w, n)
        take_v = prev[1:] < prev[:w]
        best = np.where(take_v, prev[1:], prev[:w])
        choice = take_v.astype(np.int8)
        for c in range(w):
            b, pc = best[c], choice[c]
            if c:
                take_h = cur[c - 1] < b
                b, pc = np.where(take_h, cur[c - 1], b), np.where(take_h, np.int8(2), pc)
            np.add(cost[c], b, out=cur[c])
            ptr[i, c] = pc
        prev, cur = cur, prev
    return ptr


def align(x: np.ndarray, y: np.ndarray, length: np.ndarray, rc: RegionCost, band: int
          ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Each row of x aligned with the same row of y over its first `length` steps, from (0, 0) to the end, within the
    growing band (`band` its widest): per second k (cells with (i + j) // 2 == k), (mean cell cost, someone alive,
    mean offset j - i in steps), each (n, L); past `length` cost 0 and nobody alive."""
    n, size = len(x), rc.size
    L = int(length.max(initial=1))
    valid = np.arange(L) < length[:, None]
    x, y = np.where(valid, x[:, :L], rc.void), np.where(valid, y[:, :L], rc.void)
    flat = cell_costs(rc, band).ravel()
    ptr = _forward(x, y, flat, size, band)
    total, count, shift = (np.zeros((n, L), dtype=np.float32) for _ in range(3))
    alive = np.zeros((n, L), dtype=bool)
    i, c = length.astype(np.int64) - 1, np.full(n, band, dtype=np.int64)
    live = np.nonzero(i >= 0)[0]
    while len(live):
        ii, cc = i[live], c[live]
        jj = ii + cc - band
        xi, yj = x[live, ii], y[live, jj]
        k = (ii + jj) // 2
        total[live, k] += flat[cc * size * size + xi * size + yj]
        count[live, k] += 1
        shift[live, k] += jj - ii
        alive[live, k] |= (xi != rc.dead) | (yj != rc.dead)
        step = ptr[ii, cc, live]
        i[live] = ii - (step != 2)
        c[live] = cc + (step == 1) - (step == 2)
        live = live[i[live] >= 0]
    count = np.maximum(count, 1)
    return total / count, alive & valid, shift / count


def prefix(gain: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(S, k1) per row of per-second gains, anchored at the first second: S = max(0, the best running sum from 0),
    k1 the EARLIEST second reaching it (the split time: trailing seconds of zero gain are not part of the match);
    S = 0: k1 = 0."""
    run = np.cumsum(gain, axis=-1, dtype=np.float64)
    top = run.max(axis=-1, initial=0.0)
    k1 = np.argmax(run >= top[..., None] - 1e-9, axis=-1)
    ok = top > 1e-12
    return np.where(ok, top, 0.0), np.where(ok, k1, 0)


# ── the players paired, the play scored ─────────────────────────────────────

class Run:
    """What every pair of a run reads: the encoded plays, their weights (from the occupancy of the first `n_occ`
    plays: the real rounds, not the null's pseudo-rounds), the region cost and the band."""

    def __init__(self, plays: list[Play], rc: RegionCost, n_occ: int | None = None):
        self.plays, self.rc = plays, rc
        self.seq, self.lens, self.counts = _encode(plays, rc)
        self.occ = Occupancy(plays[:n_occ] if n_occ is not None else plays, rc.index)
        self.w = play_weights(plays, self.occ, MAX_PLAYERS, self.seq.shape[2])
        self.people = _people(plays)
        self.band = max_band()


def _people(plays: list[Play]) -> np.ndarray:
    """(n_plays, MAX_PLAYERS) a code per path's player, one code per steamid; unused slots -1."""
    ids: dict[str, int] = {}
    out = np.full((len(plays), MAX_PLAYERS), -1, dtype=np.int64)
    for k, pl in enumerate(plays):
        for s, path in enumerate(pl.paths[:MAX_PLAYERS]):
            out[k, s] = ids.setdefault(path.player, len(ids))
    return out


def _assign(own: np.ndarray, real: np.ndarray, other: np.ndarray) -> np.ndarray:
    """The best permutation of each 5 x 5 table of player-pair scores (n, 5): b's path matched to each of a's. A
    real path left unmatched loses UNMATCHED; of equally good permutations, the one pairing the most paths of the same
    player (OTHER_PLAYER_TIE)."""
    rows = np.arange(MAX_PLAYERS)
    t = np.where(real == 2, own, np.where(real == 1, -UNMATCHED, 0.0)) - OTHER_PLAYER_TIE * other
    return PERMS[t[:, rows, PERMS].sum(axis=2).argmax(axis=1)]


def _overlap(run: Run, ia: np.ndarray, ib: np.ndarray
             ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Both plays of each pair from 0 to the end of the shorter: (a's and b's region codes (n, 5, L), void past it;
    their weights (n, 5, L); the overlap length)."""
    h = np.minimum(run.lens[ia], run.lens[ib])
    L = int(max(h.max(initial=1), 1))
    valid = (np.arange(L)[None, :] < h[:, None])[:, None, :]
    xa = np.where(valid, run.seq[ia][:, :, :L], run.rc.void)
    xb = np.where(valid, run.seq[ib][:, :, :L], run.rc.void)
    return xa, xb, np.where(valid, run.w[ia][:, :, :L], 0.0), np.where(valid, run.w[ib][:, :, :L], 0.0), h


def _chunk(run: Run, ia: np.ndarray, ib: np.ndarray) -> dict[str, np.ndarray]:
    """One batch of play pairs (canonical orientation): per pair S, the split step k1 and the stretch [0, a1, 0, b1]
    (steps on each play's clock), the timing offset (steps, b against a), the permutation, the kept slots, each
    slot's own score, mean cost and mean drift over the stretch, the alive counts at k1 and why it ended.

    The players are paired by the Hungarian assignment on each player pair's own prefix score; of every choice of the
    dropped player (best n - 1 of n, n >= 3), the one whose group score is highest is kept."""
    m, theta = MAX_PLAYERS, config.PLAYMATCH_ALIGN_THETA
    xa, xb, wa, wb, h = _overlap(run, ia, ib)
    L = xa.shape[2]
    real_a = np.arange(m)[None, :] < run.counts[ia][:, None]
    real_b = np.arange(m)[None, :] < run.counts[ib][:, None]
    real = real_a[:, :, None].astype(np.int8) + real_b[:, None, :]                     # 2 both, 1 one, 0 none
    k, s, u = np.nonzero(real == 2)
    cost, alive, drift = align(xa[k, s], xb[k, u], h[k], run.rc, run.band)
    stop = _rule_a(xa, xb, h, run.rc)                                                   # (n,) first ended second
    ended = np.arange(L)[None, :] >= stop[:, None]
    # per player pair and second; a second where neither is alive (dead against dead) adds nothing
    pair_gain = np.where(alive, (wa[k, s] + wb[k, u]) / 2 * (theta - cost), 0.0)
    together = alive & (cost < theta)
    enough = _enough_alive(xa, run.rc) & _enough_alive(xb, run.rc)                    # (n, L)
    own_k = prefix(np.where(ended[k], ENDED, np.where(enough[k], pair_gain, 0.0)))[0]
    own = np.zeros(real.shape)
    own[k, s, u] = own_k
    pa, pb = run.people[ia][:, :, None], run.people[ib][:, None, :]
    inst = np.full(real.shape, -1, dtype=np.int64)
    inst[k, s, u] = np.arange(len(k))
    rows = np.arange(len(ia))[:, None]
    perm = _assign(own, real, (pa != pb) & (pa >= 0) & (pb >= 0))
    matched = inst[rows, np.arange(m)[None, :], perm]                                 # (n, 5), -1 unmatched
    best = None
    for drop in _drops(matched >= 0):
        keep = (matched >= 0) & (np.arange(m)[None, :] != drop[:, None])
        S, k1 = _group(pair_gain, together, matched, keep, enough, ended)
        opt = {"S": S, "k1": k1, "keep": keep, "drop": drop}
        best = opt if best is None else {key: _better(S > best["S"] + 1e-9, v, best[key]) for key, v in opt.items()}
    sel = np.maximum(matched, 0)
    k1 = best["k1"]
    out = _stretch(drift[sel], alive[sel], best["keep"], k1, best["S"] > 0)
    last = np.stack([run.lens[ia], run.lens[ib]], axis=1) - 1
    out["seg"][:, [1, 3]] = np.clip(out["seg"][:, [1, 3]], 0, np.maximum(last, 0))
    upto = (np.arange(L)[None, None, :] <= k1[:, None, None]) & alive[sel]
    n_up = np.maximum(upto.sum(axis=2), 1)
    at = lambda x: ((x[np.arange(len(ia)), :, k1] != run.rc.dead) & (x[np.arange(len(ia)), :, k1] != run.rc.void)).sum(axis=1)
    why = np.where(k1 + 1 >= stop, np.where(stop < h, 1, 2), 0)                      # 0 parted, 1 rule A, 2 the end
    return out | {"S": best["S"], "k1": k1, "perm": perm, "keep": best["keep"], "matched": matched >= 0,
                  "drop": best["drop"], "own": np.where(matched >= 0, own[rows, np.arange(m)[None, :], perm], 0.0),
                  "cost": (cost[sel] * upto).sum(axis=2) / n_up, "drift": (drift[sel] * upto).sum(axis=2) / n_up,
                  "alive_end": np.stack([at(xa), at(xb)], axis=1), "why": np.where(best["S"] > 0, why, 0)}


def _better(win: np.ndarray, new: np.ndarray, old: np.ndarray) -> np.ndarray:
    """Per pair `new` where `win`, else `old` (any trailing shape)."""
    return np.where(win.reshape(win.shape + (1,) * (new.ndim - 1)), new, old)


def _drops(matched: np.ndarray) -> list[np.ndarray]:
    """The dropped-player options per pair, as slot arrays (-1: none): none when fewer than 3 pairs are matched;
    else each matched slot in turn (an unmatched one repeats the first matched, so every option is a real one)."""
    n_m = matched.sum(axis=1)
    first = np.argmax(matched, axis=1)
    opts = [np.where(n_m >= 3, np.where(matched[:, d], d, first), -1) for d in range(MAX_PLAYERS)]
    return opts if (n_m >= 3).any() else opts[:1]


def _group(pair_gain: np.ndarray, together: np.ndarray, matched: np.ndarray, keep: np.ndarray, enough: np.ndarray,
           ended: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(S, k1) of the group: per second the kept pairs' gains w_kp (THETA - cost_kp) summed and divided by
    PLAYMATCH_FULL_TEAM_KEPT (v5); with fewer than PLAYMATCH_QUORUM kept pairs together (cost under THETA) only the
    negative part counts (v7: the second is a mismatch for the team, whatever a duo does); a second with too few alive
    (`enough` false) gains 0; past rule A's end (`ended`) nothing is read."""
    sel = np.maximum(matched, 0)
    g = pair_gain[sel] * keep[:, :, None]
    quorum = (together[sel] & keep[:, :, None]).sum(axis=1) >= config.PLAYMATCH_QUORUM
    full = max(config.PLAYMATCH_FULL_TEAM_KEPT, 1)
    gain = np.where(quorum, g.sum(axis=1), np.minimum(g, 0.0).sum(axis=1)) / full
    return prefix(np.where(ended, ENDED, np.where(enough, gain, 0.0)))


def _enough_alive(x: np.ndarray, rc: RegionCost) -> np.ndarray:
    """(n, L) whether at least PLAYMATCH_MIN_ALIVE_ALIGN of a play's players are alive at each second of the
    overlap (x: its region codes (n, 5, L), dead and void not alive)."""
    return ((x != rc.dead) & (x != rc.void)).sum(axis=1) >= config.PLAYMATCH_MIN_ALIVE_ALIGN


def _rule_a(xa: np.ndarray, xb: np.ndarray, h: np.ndarray, rc: RegionCost) -> np.ndarray:
    """Per pair the first second the opening has ended (v7 rule A): either play has fewer than
    PLAYMATCH_MIN_ALIVE_START alive, or the overlap is over (the plant or the round's end in the shorter)."""
    alive = lambda x: ((x != rc.dead) & (x != rc.void)).sum(axis=1)
    low = (np.minimum(alive(xa), alive(xb)) < config.PLAYMATCH_MIN_ALIVE_START) | (np.arange(xa.shape[2])[None, :] >= h[:, None])
    return np.where(low.any(axis=1), np.argmax(low, axis=1), xa.shape[2])


def _median_kept(v: np.ndarray, ok: np.ndarray) -> np.ndarray:
    """Per row the median of v over the slots where ok (the upper middle of an even count), 0 when none."""
    n = ok.sum(axis=1)
    srt = np.sort(np.where(ok, v, np.inf), axis=1)
    return np.where(n > 0, srt[np.arange(len(v)), np.minimum(n // 2, np.maximum(n - 1, 0))], 0.0)


def _stretch(drift: np.ndarray, alive: np.ndarray, keep: np.ndarray, k1: np.ndarray, ok: np.ndarray
             ) -> dict[str, np.ndarray]:
    """The opening on each play's clock and the pair's timing offset, from the kept pairs' drift (j - i of the
    alignment, (n, 5, L)): the offset is the median kept pair's mean drift over 0 .. k1; the split second k1 is a's
    step k1 - d / 2 and b's k1 + d / 2 (d: the median kept drift there). Both start at 0."""
    rows = np.arange(len(k1))
    span = (np.arange(drift.shape[2])[None, None, :] <= k1[:, None, None]) & alive
    mean = (drift * span).sum(axis=2) / np.maximum(span.sum(axis=2), 1)
    has = keep & (span.sum(axis=2) > 0)
    d1 = _median_kept(drift[rows, :, k1], keep & alive[rows, :, k1])
    zero = np.zeros(len(k1))
    seg = np.stack([zero, k1 - d1 / 2, zero, k1 + d1 / 2], axis=1)
    return {"seg": np.where(ok[:, None], seg, 0.0), "shift": np.where(ok, _median_kept(mean, has), 0.0)}


# ── reported only: utility and the buy ──────────────────────────────────────

UtilArrays = tuple[np.ndarray, np.ndarray, np.ndarray]     # a play's grenades: kind codes, landing codes, t from t0


def _util_arrays(play: Play, rc: RegionCost, kinds: dict[str, int]) -> UtilArrays:
    u = play.utility
    return (np.array([kinds.setdefault(g.kind, len(kinds)) for g in u], dtype=np.int64),
            np.array([rc.code(g.land_region) for g in u], dtype=np.int64),
            np.array([g.t - play.t0 for g in u], dtype=float))


def _within(a: UtilArrays, lo: float, hi: float) -> tuple[UtilArrays, np.ndarray]:
    """The grenades landed from `lo` to `hi` (s from the play's start), their time counted from `lo`, and their
    indices in the play's list."""
    keep = np.nonzero((a[2] >= lo) & (a[2] <= hi))[0]
    return (a[0][keep], a[1][keep], a[2][keep] - lo), keep


def utility(a: UtilArrays, b: UtilArrays, rc: RegionCost) -> tuple[float | None, list[list]]:
    """REPORTED, never scored: (how far apart the two plays' grenades are, in [0, 1]; matched grenades [[index in a,
    index in b, cost, landing cost]], the landing cost alone being what the sentence calls the same spot); None when
    neither play threw anything. A pair of grenades costs 1 when the kinds differ, else the landing regions' cost plus
    the time gap / PLAYMATCH_UTIL_TIME_SCALE_SEC (capped 1); an unmatched grenade costs 1; the total is divided by
    the larger count."""
    na, nb = len(a[0]), len(b[0])
    if not na and not nb:
        return None, []
    if not na or not nb:
        return 1.0, []
    dt = np.abs(a[2][:, None] - b[2][None, :]) / config.PLAYMATCH_UTIL_TIME_SCALE_SEC
    other = a[0][:, None] != b[0][None, :]
    spot = np.where(other, 1.0, rc.matrix[a[1][:, None], b[1][None, :]])
    c = np.minimum(spot + np.where(other, 0.0, dt), 1.0)
    r, s = linear_sum_assignment(c)
    total = float(c[r, s].sum()) + abs(na - nb)
    return total / max(na, nb), [[int(i), int(j), round(float(c[i, j]), 3), round(float(spot[i, j]), 3)]
                                 for i, j in zip(r, s)]


# ── every pair ──────────────────────────────────────────────────────────────

def comparable(a: Play, b: Play) -> bool:
    """A side only with itself, and only with the team in it: the field and the null's pseudo-rounds are only there
    to be compared with the team's rounds."""
    return a.side == b.side and (a.team == "team" or b.team == "team")


def candidate_pairs(plays: list[Play]) -> tuple[np.ndarray, np.ndarray]:
    """Every comparable pair (i < j)."""
    ia, ib = [], []
    for i, j in itertools.combinations(range(len(plays)), 2):
        if comparable(plays[i], plays[j]):
            ia.append(i)
            ib.append(j)
    return np.array(ia, dtype=np.int64), np.array(ib, dtype=np.int64)


def pairwise(plays: list[Play], map_name: str, geo: Geometry | None = None, cache: Path | None = None,
             n_occ: int | None = None) -> list[dict]:
    """Every comparable pair's match (a < b, indices into `plays`), section 4's pair shape without the text: S, seg
    (the opening on each play's clock, s from its start: [0, a1, 0, b1]), shift (the timing offset, b against a), the
    matched players, the dropped one, same_people, `alive` (alive in a and b at the split), `ended` (why the match
    ends: "parted", "deaths" (rule A) or "end" (the shorter play's plant or end)); utility and buy (over the opening)
    are reported only. Every pair has one (S 0 when nothing is shared). `cache`: a folder keeping the scored pairs
    (`_cached_scores`); `n_occ`: the weights' occupancy reads only the first n_occ plays (Run)."""
    rc = region_cost(map_name, geo)
    ia, ib = candidate_pairs(plays)
    if not len(ia):
        return []
    swap = np.array([plays[i].key > plays[j].key for i, j in zip(ia, ib)], dtype=bool)
    ca, cb = np.where(swap, ib, ia), np.where(swap, ia, ib)                # canonical: the smaller key first
    sc = _cached_scores(Run(plays, rc, n_occ), ca, cb, cache)
    kinds: dict[str, int] = {}
    nades = [_util_arrays(pl, rc, kinds) for pl in plays]
    return [_pair(plays, sc, k, int(ca[k]), int(cb[k]), nades, rc) for k in range(len(ca))]


def scores(run: Run, ia: np.ndarray, ib: np.ndarray) -> dict[str, np.ndarray]:
    """`_chunk` over every pair, in batches of similar overlap (fewer wasted rows)."""
    over = np.minimum(run.lens[ia], run.lens[ib])
    order = np.argsort(over, kind="stable")
    parts = [(sel, _chunk(run, ia[sel], ib[sel])) for sel in
             (order[lo:lo + CHUNK_PAIRS] for lo in range(0, len(order), CHUNK_PAIRS))]
    out: dict[str, np.ndarray] = {}
    for key in parts[0][1]:
        first = parts[0][1][key]
        out[key] = np.empty((len(ia),) + first.shape[1:], dtype=first.dtype)
        for sel, part in parts:
            out[key][sel] = part[key]
    return out


def _cached_scores(run: Run, ia: np.ndarray, ib: np.ndarray, cache: Path | None) -> dict[str, np.ndarray]:
    """`scores`, kept under `cache` keyed by everything it reads: the encoded plays and their weights, the pairs, the
    region cost, the config, this file and weights.py. A rerun on the same plays (the page, the words) skips it."""
    if cache is None:
        return scores(run, ia, ib)
    h = hashlib.sha1(Path(weights_mod.__file__).read_bytes() + Path(__file__).read_bytes())
    for arr in (run.seq, run.lens, run.counts, run.w, run.people, ia, ib, run.rc.matrix):
        h.update(np.ascontiguousarray(arr).tobytes())
    h.update(repr([(k, getattr(config, k)) for k in SCORE_CONFIG]).encode())
    path = cache / f"playmatch_scores_{h.hexdigest()[:16]}.pkl"
    if path.exists():
        with open(path, "rb") as f:
            return pickle.load(f)
    out = scores(run, ia, ib)
    cache.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        pickle.dump(out, f, protocol=pickle.HIGHEST_PROTOCOL)
    tmp.replace(path)
    return out


WHY = ("parted", "deaths", "end")


def _pair(plays: list[Play], sc: dict, k: int, i: int, j: int, nades: list[UtilArrays], rc: RegionCost) -> dict:
    """Pair k of the scores (i, j canonical) as section 4 writes it, `a` < `b` (slots reported in that order)."""
    a, b = plays[i], plays[j]
    hz = config.PLAYMATCH_HZ
    perm = sc["perm"][k]
    seg = [round(float(x) / hz, 1) for x in sc["seg"][k]]
    rows = [[s, int(perm[s]), round(float(sc["own"][k, s]), 2), round(float(sc["cost"][k, s]), 3),
             round(float(sc["drift"][k, s]) / hz, 1)] for s in range(MAX_PLAYERS) if sc["matched"][k, s]]
    kept = [r for r in rows if sc["keep"][k, r[0]]]
    dropped = next((r for r in rows if r[0] == sc["drop"][k]), None)
    (ua, ka), (ub, kb) = _within(nades[i], seg[0], seg[1]), _within(nades[j], seg[2], seg[3])
    util, grenades = utility(ua, ub, rc)
    grenades = [[int(ka[x]), int(kb[y]), c, spot] for x, y, c, spot in grenades]
    out = {"a": i, "b": j, "S": round(float(sc["S"][k]), 2), "seg": seg,
           "shift": round(float(sc["shift"][k]) / hz, 1), "players": kept, "dropped": dropped,
           "same_people": sum(a.paths[r[0]].player == b.paths[r[1]].player for r in kept),
           "utility": None if util is None else round(util, 3), "grenades": grenades, "same_buy": a.buy == b.buy,
           "alive": [int(x) for x in sc["alive_end"][k]], "ended": WHY[int(sc["why"][k])]}
    return out if i < j else _flip(out)


def alive_at(play: Play, step: float) -> int:
    """How many of the play's players are alive at sample `step` of its own clock."""
    k = int(round(step))
    return sum(k < len(p.regions) and p.regions[k] != DEAD for p in play.paths)


def _flip(p: dict) -> dict:
    """A pair read the other way round: a and b swapped, each matched row's slots, the opening's two clocks and the
    signs of the offset and the drifts with them."""
    row = lambda r: None if r is None else [r[1], r[0], r[2], r[3], -r[4]]
    a0, a1, b0, b1 = p["seg"]
    return p | {"a": p["b"], "b": p["a"], "players": sorted(map(row, p["players"])), "dropped": row(p["dropped"]),
                "seg": [b0, b1, a0, a1], "shift": -p["shift"], "alive": p["alive"][::-1],
                "grenades": [[y, x, c, s] for x, y, c, s in p["grenades"]]}
