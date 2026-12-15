"""Formation matching, the core (designs/formation_design.md): where the team stands, not who walked which route.

A tactic is where the team ends up and how it is spread, reached by different routes, speeds and players. So a
round is read as FORMATIONS: at each second, how many living players stand in each coarse AREA of the map (identity
ignored; the dead are one more bin), from the play's regions (describe.py, 1 / PLAYMATCH_HZ s).

  areas        ~13 per map from the region editor's own fields (`areas`): the two sites, the two spawns, each
               entrance with the regions the editor marks as feeding it (the T side's and the CT side's), and the
               rest of each editor group (A / B / Mid) split by side (the editor's affinity; a contested region by
               the spawn nearer on the NavMesh); an area is named
               after its entrance, else after its largest region. Ancient: T spawn, Split, Water, A Main, Donut,
               Middle, Connector, Ramp, Cave, A site, B site, B Short, CT spawn.
  setup        the formation at the round's setup time (formation_setup.py: before the first hit, else the team's
               slowest moment before the first death, else a fixed second).
  sequence     the opening (freeze end to formation_setup's end) as the distinct formations held FORMATION_HOLD_SEC or
               longer, in order, without their clock; the side's spawn-only formation left out.

Distances (all in [0, 1]):
  formation    earth mover's distance between two formations' shares of the living players, the ground cost
               NavMesh travel between the areas' anchors over FORMATION_SCALE_U (capped at 1): the mean distance each
               living player would move. The dead are left out (a death changes the shares only). Exact (`emd`,
               `emd_unequal`).
  sequence     symmetric DTW over two sequences with the formation distance as the cost, over their lengths summed:
               order only, no time band (`dtw`).
  route        per player the order of the areas he went through to the setup moment, players paired blind to who
               (formation_route.py).
  combined     FORMATION_W_SETUP x setup + FORMATION_W_SEQ x sequence + FORMATION_W_ROUTE x route (`weights`;
               FORMATION_HYBRID False: the formation-only weights, no routes).
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

import numpy as np
from scipy.optimize import linear_sum_assignment

from src import config
from src.data.nav_field import footprint_row
from src.data.nav_manager import NavManager
from src.layer2_round.tactical_map import SITES, TacticalMap
from src.layer3_reads.playmatch.model import DEAD, Play

SPAWN_AREA = {"T": "T spawn", "CT": "CT spawn"}


@dataclass(frozen=True)
class Areas:
    """A map's areas: `names` (index i), `of` region -> i, each area's anchor region and its point (game units),
    `ground` (n + 1, n + 1): the cost of moving one player between areas, the last row / column the dead."""
    names: list[str]
    of: dict[str, int]
    regions: list[list[str]]
    anchors: list[str]
    anchor_xy: list[tuple[float, float]]
    ground: np.ndarray

    @property
    def dead(self) -> int:
        return len(self.names)

    def spawn(self, side: str) -> int:
        return self.names.index(SPAWN_AREA[side])


def area_names(tmap: TacticalMap) -> dict[str, str]:
    """Region -> area name (see the module doc), from the editor's fields only."""
    z = tmap.site_zones()
    out: dict[str, str] = {}
    rest: dict[str, list[str]] = {}
    for n in tmap.names:
        f = tmap.flags[n]
        if f.site in SITES:
            out[n] = f"{f.site} site"
        elif f.spawn in SPAWN_AREA:
            out[n] = SPAWN_AREA[f.spawn]
        elif f.feeds:
            out[n] = f.feeds                               # an entrance and the regions feeding it, T or CT side
        else:
            rest.setdefault(f"{tmap.group_of(n)}|{_side(tmap, n, z.spawn_t, z.spawn_ct)}", []).append(n)
    for members in rest.values():
        main = max(members, key=lambda m: (_area(tmap, m), m))
        out |= {m: main for m in members}
    return out


def _area(tmap: TacticalMap, region: str) -> float:
    """The region's polygon area (the largest region names a group's rest: Middle, not Cubby)."""
    p = np.asarray(tmap.sr_map.all_regions[tmap.index[region]].polygon, dtype=float)
    return float(abs(np.dot(p[:, 0], np.roll(p[:, 1], 1)) - np.dot(p[:, 1], np.roll(p[:, 0], 1))) / 2)


def _side(tmap: TacticalMap, region: str, spawn_t: frozenset[str], spawn_ct: frozenset[str]) -> str:
    """The side a leftover region joins: the editor's affinity (T or CT); a contested one, the spawn nearer on foot.
    Never a count of regions crossed: regions differ widely in size, so one step can be a doorway or a long hall."""
    side = tmap.flags[region].side
    if side in SPAWN_AREA:
        return side
    return "T" if _walk(tmap, region, spawn_t) <= _walk(tmap, region, spawn_ct) else "CT"


def _walk(tmap: TacticalMap, region: str, zone: frozenset[str]) -> float:
    """NavMesh travel from the region's anchor to the nearest region of `zone` (one cached field per zone region)."""
    row = footprint_row(NavManager.area_table(tmap.map_name), *tmap.anchor_xy(region))
    return min((float(NavManager.nav_field(tmap.map_name, tmap.anchor_xy(z)).dist[row]) for z in zone), default=np.inf)


def build_areas(tmap: TacticalMap, travel: np.ndarray) -> Areas:
    """The map's areas with their anchors (each area's central region on foot) and the ground cost: travel between
    anchors / FORMATION_SCALE_U capped at 1 (the dead's row and column are never read: distances leave them out)."""
    names_of = area_names(tmap)
    names = list(dict.fromkeys(names_of[n] for n in tmap.names))
    regions = [[n for n in tmap.names if names_of[n] == a] for a in names]
    anchors = []
    for members in regions:
        idx = [tmap.index[m] for m in members]
        anchors.append(members[int(np.argmin(travel[np.ix_(idx, idx)].sum(axis=1)))])
    k = [tmap.index[a] for a in anchors]
    g = np.minimum(1.0, travel[np.ix_(k, k)] / config.FORMATION_SCALE_U)
    ground = np.ones((len(names) + 1, len(names) + 1))
    ground[:-1, :-1] = np.where(np.isfinite(g), g, 1.0)
    ground[-1, -1] = 0.0
    return Areas(names, {n: names.index(a) for n, a in names_of.items()}, regions, anchors,
                 [tmap.anchor_xy(a) for a in anchors], ground)


# ── formations ───────────────────────────────────────────────────────────────

def player_tokens(play: Play, areas: Areas) -> np.ndarray:
    """(samples, TEAM_SIZE) each player's area per sample of the play, a column per path (the dead and the missing:
    `areas.dead`). Sorted along a row it is the formation (`np.sort(..., axis=1)`): identity dropped."""
    size = config.TEAM_SIZE
    length = max((len(p.regions) for p in play.paths), default=0)
    tok = np.full((max(length, 1), size), areas.dead, dtype=np.int16)
    for c, p in enumerate(play.paths[:size]):
        tok[:len(p.regions), c] = [areas.dead if r == DEAD else areas.of.get(r, areas.dead) for r in p.regions]
    return tok


def code(tokens: np.ndarray, areas: Areas) -> np.ndarray:
    """One integer per formation (rows of sorted tokens)."""
    base = areas.dead + 1
    return (tokens.astype(np.int64) * base ** np.arange(tokens.shape[-1], dtype=np.int64)).sum(axis=-1)


def decode(c: int, areas: Areas) -> np.ndarray:
    base, out = areas.dead + 1, []
    for _ in range(config.TEAM_SIZE):
        out.append(c % base)
        c //= base
    return np.array(out, dtype=np.int16)


def counts(tokens: np.ndarray, areas: Areas) -> list[int]:
    """Living players per area (the formation as a vector)."""
    return np.bincount(tokens[tokens != areas.dead], minlength=areas.dead).tolist()


def words(tokens: np.ndarray, areas: Areas) -> str:
    """"2 B site, 2 Middle, 1 Cave" (most first; "all dead" when nobody lives)."""
    c = counts(tokens, areas)
    parts = sorted(((n, areas.names[i]) for i, n in enumerate(c) if n), key=lambda x: (-x[0], x[1]))
    return ", ".join(f"{n} {a}" for n, a in parts) or "all dead"


def setup_row(tok: np.ndarray, k: int, areas: Areas, held: dict[int, int] | None = None) -> np.ndarray:
    """The setup's per-player tokens at sample k (unsorted, a column per player), the dead included: a player dead at
    k stands at `held[column]` (his role's area, formation_setup.py), else where he died, marked dead (`died`); one
    never alive this round is left out (`areas.dead`)."""
    row = tok[k].copy()
    for c in np.flatnonzero(row == areas.dead):
        alive = np.flatnonzero(tok[:k + 1, c] != areas.dead)
        if len(alive):
            row[c] = (held or {}).get(int(c), int(tok[alive[-1], c])) + died_offset(areas)
    return row


def died_offset(areas: Areas) -> int:
    """A setup row's token for a player dead at the setup: his area plus this."""
    return areas.dead + 1


def split_row(row: np.ndarray, areas: Areas) -> tuple[np.ndarray, np.ndarray]:
    """(the setup's tokens, every counted player at his area; the dead's areas), each sorted and padded with
    `areas.dead` to TEAM_SIZE: two formation codes."""
    off = died_offset(areas)
    dead = row >= off
    pos = np.where(dead, row - off, row)
    died = np.full(len(row), areas.dead, dtype=np.int16)
    died[:int(dead.sum())] = np.sort(row[dead] - off)
    return np.sort(pos).astype(np.int16), died


def setup_matrix(a: list[tuple[int, int]], b: list[tuple[int, int]], areas: Areas, m: np.ndarray,
                 at: dict[int, int]) -> np.ndarray:
    """Setup distance between setups given as (positions code, dead code): the earth mover's distance between the
    counted players' shares, a living player weighing 1 and a dead one PLAYMATCH_SETUP_DEAD_WEIGHT. With nobody
    dead on either side it is the formation distance (`m` over the codes `at` indexes)."""
    none = int(code(np.full(config.TEAM_SIZE, areas.dead), areas))
    w = Fraction(config.PLAYMATCH_SETUP_DEAD_WEIGHT).limit_denominator(8)
    out = np.zeros((len(a), len(b)))
    for i, (pa, da) in enumerate(a):
        for j, (pb, db) in enumerate(b):
            if da == none and db == none:
                out[i, j] = m[at[pa], at[pb]]
            else:
                out[i, j] = _weighted(_units(pa, da, areas, w), _units(pb, db, areas, w), areas)
    return out


def _units(pos: int, dead: int, areas: Areas, w: Fraction) -> np.ndarray:
    """A setup as unit masses on areas: a living player w.denominator units, a dead one w.numerator."""
    p, d = decode(pos, areas), decode(dead, areas)
    p, d = list(p[p != areas.dead]), list(d[d != areas.dead])
    for x in d:
        p.remove(x)
    return np.array(np.repeat(p, w.denominator).tolist() + np.repeat(d, w.numerator).tolist(), dtype=np.int64)


def _weighted(ua: np.ndarray, ub: np.ndarray, areas: Areas) -> float:
    """The transport between two sets of unit masses' shares, exact: an assignment between a's units each repeated
    len(b) times and b's each repeated len(a) times. One side empty: 1."""
    if not len(ua) or not len(ub):
        return 1.0
    ra, rb = np.repeat(ua, len(ub)), np.repeat(ub, len(ua))
    cost = areas.ground[ra[:, None], rb[None, :]]
    i, j = linear_sum_assignment(cost)
    return float(cost[i, j].sum() / len(ra))


def sequence(tokens: np.ndarray, end: int, areas: Areas, side: str) -> list[int]:
    """The codes of the distinct formations held FORMATION_HOLD_SEC or longer in samples [0, end], in order (runs
    shorter than that dropped, then repeats merged), the side's spawn-only formation left out."""
    hold = max(1, int(round(config.FORMATION_HOLD_SEC * config.PLAYMATCH_HZ)))
    cs = code(tokens[:max(1, end + 1)], areas)
    spawn = areas.spawn(side)
    tk = tokens[:max(1, end + 1)]
    only_spawn = ((tk == spawn) | (tk == areas.dead)).all(axis=1) & (tk == spawn).any(axis=1)
    out: list[int] = []
    i = 0
    while i < len(cs):
        j = i
        while j + 1 < len(cs) and cs[j + 1] == cs[i]:
            j += 1
        if j - i + 1 >= hold and not only_spawn[i] and (not out or out[-1] != cs[i]):
            out.append(int(cs[i]))
        i = j + 1
    return out


# ── distances ────────────────────────────────────────────────────────────────

def emd(a: np.ndarray, b: np.ndarray, areas: Areas) -> np.ndarray:
    """Formation distance for rows of sorted tokens a (P, size) against b (P, size), all with the same number n of
    living players: the cheapest one-to-one assignment of a's living tokens to b's (an exact transport between equal
    masses; a bitmask DP over b's tokens, vectorised over the rows), over n."""
    p = len(a)
    n = int((a[0] != areas.dead).sum()) if p else 0
    if not p or n == 0:
        return np.zeros(p)
    a, b = a[:, :n], b[:, :n]                       # sorted tokens: the dead (the largest index) come last
    cost = areas.ground[a[:, :, None], b[:, None, :]]
    full = 1 << n
    dp = np.full((p, full), np.inf)
    dp[:, 0] = 0.0
    pop = np.array([bin(m).count("1") for m in range(full)])
    for i in range(n):
        for m in np.flatnonzero(pop == i + 1):
            best = np.full(p, np.inf)
            for j in range(n):
                if m >> j & 1:
                    best = np.minimum(best, dp[:, m ^ (1 << j)] + cost[:, i, j])
            dp[:, m] = best
    return dp[:, full - 1] / n


def emd_unequal(a: np.ndarray, b: np.ndarray, areas: Areas) -> float:
    """Formation distance between two formations with different numbers of living players (na, nb): the transport
    between their living players' shares, solved exactly as an assignment between a's living tokens each repeated
    nb times and b's each repeated na times. One side with nobody alive: 1."""
    la, lb = a[a != areas.dead], b[b != areas.dead]
    if not len(la) or not len(lb):
        return 1.0
    ra, rb = np.repeat(la, len(lb)), np.repeat(lb, len(la))
    cost = areas.ground[ra[:, None], rb[None, :]]
    i, j = linear_sum_assignment(cost)
    return float(cost[i, j].sum() / len(ra))


def matrix(codes: list[int], areas: Areas, chunk: int = 200_000) -> np.ndarray:
    """The formation distance between every two of `codes` (symmetric, zero diagonal): the earth mover's distance
    between their living players' shares of the areas (the dead left out: the setup is the call, who died is how it
    went; a death changes the shares only)."""
    n = len(codes)
    tok = np.array([decode(c, areas) for c in codes], dtype=np.int16).reshape(n, config.TEAM_SIZE)
    alive = (tok != areas.dead).sum(axis=1)
    out = np.zeros((n, n))
    iu, ju = np.triu_indices(n, k=1)
    same = alive[iu] == alive[ju]
    for k in np.unique(alive):
        sel = same & (alive[iu] == k)
        i_all, j_all = iu[sel], ju[sel]
        for s in range(0, len(i_all), chunk):
            i, j = i_all[s:s + chunk], j_all[s:s + chunk]
            out[i, j] = out[j, i] = emd(tok[i], tok[j], areas)
    for i, j in zip(iu[~same], ju[~same]):
        out[i, j] = out[j, i] = emd_unequal(tok[i], tok[j], areas)
    return out


def dtw(sa: list[np.ndarray], sb: list[np.ndarray], m: np.ndarray) -> np.ndarray:
    """Symmetric DTW (a diagonal step counts its cost twice) between sa[k] and sb[k] (indices into m), over
    len(a) + len(b): the mean cost along the best alignment, order only. Vectorised over the pairs."""
    p = len(sa)
    if not p:
        return np.zeros(0)
    la = np.array([len(x) for x in sa])
    lb = np.array([len(x) for x in sb])
    pa, pb = np.zeros((p, la.max()), dtype=np.int64), np.zeros((p, lb.max()), dtype=np.int64)
    for k in range(p):
        pa[k, :la[k]], pb[k, :lb[k]] = sa[k], sb[k]
    d = np.full((p, la.max() + 1, lb.max() + 1), np.inf)
    d[:, 0, 0] = 0.0
    for i in range(1, la.max() + 1):
        for j in range(1, lb.max() + 1):
            c = m[pa[:, i - 1], pb[:, j - 1]]
            d[:, i, j] = np.minimum(np.minimum(d[:, i - 1, j] + c, d[:, i, j - 1] + c), d[:, i - 1, j - 1] + 2 * c)
    return d[np.arange(p), la, lb] / (la + lb)


def weights() -> tuple[float, float, float]:
    """(setup, sequence, route) weights of the combined distance: the hybrid's, or with FORMATION_HYBRID off the
    formation-only weights (no routes, the first version)."""
    if config.FORMATION_HYBRID:
        return config.FORMATION_W_SETUP, config.FORMATION_W_SEQ, config.FORMATION_W_ROUTE
    return config.FORMATION_ONLY_W_SETUP, config.FORMATION_ONLY_W_SEQ, 0.0


def combined(setup: np.ndarray, seq: np.ndarray, route: np.ndarray | None = None) -> np.ndarray:
    ws, wq, wr = weights()
    return ws * setup + wq * seq + (wr * route if route is not None else 0.0)
