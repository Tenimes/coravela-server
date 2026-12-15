"""T rotations (designs/t_rotations_design.md): one T round's team rotations, and whether it was a fake.

A rotation: TROT_MIN_PLAYERS living Ts held one group's approach together for TROT_SETUP_SEC (A or B: the site's
staging, entrances and site; Mid: the mid regions), from TROT_SETUP_FROM_SEC on (the walk out of spawn is no setup);
then that many of the players who were there moved to the other site's approach before the plant, each by NavMesh
progress: his travel distance to that site falls TROT_PROGRESS_U or more from his departure to his arrival, within
TROT_MOVE_MAX_SEC, and the departures lie within TROT_SYNC_SEC of each other. A player's departure is where his move
began: read back from the arrival while his distance to the new site keeps rising, up to his hold (TROT_DEPART_HOLD_SEC
about as far, within TROT_DEPART_TOL_U). One or two players walking over (a lurker, a late join) are never a rotation.

t0 is the first departure of the rotation's movers (the earliest anyone could notice it), t1 the arrival of the
TROT_MIN_PLAYERS-th. Each rotation says whether it came before any team hit, after the round's first firearm duel,
after a fight at the site it left, and what followed at the new site (a hit, the plant). Destinations are the two
sites; Mid is an origin only (going to Mid is no rotation onto a site).

A fake: the team worked the other site from PLAY_FAKE_MIN_START_SEC on (a site call there: a T smoke or molotov on it
or a CT entrance to it, the side's staples and the map's opening utility left out; or a firearm duel with a T in its
site or entrances) and then hit the site it went to (the plant's, else the primary attempt's) within
PLAY_FAKE_MAX_GAP_SEC of the last of that work, without a team hit at the worked site first; `rotation` says whether a
team rotation carried it. A late call after a default (no fake): the other site touched first (that work, earlier
work, the opening utility or the staples on it) and the hit more than PLAY_FAKE_MAX_GAP_SEC after the last touch:
Ancient's B Frontside molotov at 1:43, then a slow A call 40 s later, is a default.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from src import config
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import TRound
from src.layer2_round.round_timeline import Timeline
from src.layer2_round.site_hits import Hit, episodes, hits_at, primary
from src.layer2_round.tactical_map import SITES

GROUPS = ("A", "B", "Mid")
SITE_NADES = ("smoke", "molotov")       # the grenades that call a site (as layer 2's U1)
OPENING = "opening utility"             # a sign that is no site work: the staples and the map's opening utility


@dataclass
class Rotation:
    t0: float                   # the first mover's departure
    t1: float                   # the TROT_MIN_PLAYERS-th mover's arrival
    src: str                    # A / B / Mid
    dst: str                    # A / B
    players: list[str]
    departs: list[float]
    arrives: list[float]
    before_hit: bool            # no team hit at either site started before t0
    after_contact: bool         # the round's first firearm duel came before t0
    fight_at_src: bool          # a firearm duel with a T in the source's approach before t0
    deaths_before: int          # Ts dead by t0
    hit_t: float | None         # the first team hit at the new site starting after t0
    outcome: str                # "plant" (at the new site), "hit, no plant", "plant elsewhere", "no hit"


@dataclass
class Fake:
    worked: str                 # the site worked first
    hit: str                    # the site they went to
    how: list[str]              # "utility", "contact" (a late call: also "opening utility")
    t: float                    # the first sign at the worked site
    last_t: float               # the last sign there before the hit
    hit_t: float                # the start of the hit at the other site (or the plant)
    rotation: bool              # a team rotation from the worked site to the hit one carried it


@dataclass
class LateCall(Fake):
    """A default, then a late call (module doc): the other site touched first, the hit long after."""


@dataclass
class RoundRotations:
    key: str
    rotations: list[Rotation]
    fake: Fake | None
    late_call: LateCall | None
    first_group: str | None     # where the team first set up (A / B / Mid)
    first_t: float | None
    first_site: str | None      # the first site (A / B) they set up at: "the first site" of the Ts' cues
    first_site_t: float | None
    final_site: str | None
    plant: str | None

    def as_dict(self) -> dict:
        return asdict(self)


def approach(geo: Geometry) -> dict[str, frozenset[str]]:
    """Each group's ground: a site's staging, entrances and site; Mid's regions."""
    z = geo.zones
    return {**{s: frozenset(z.stage[s] | z.door[s]) for s in SITES}, "Mid": frozenset(z.mid)}


def round_rotations(r: TRound, geo: Geometry, work: dict[str, list[float]] | None = None,
                    opening: dict[str, list[float]] | None = None) -> RoundRotations:
    """The round's rotations, fake and late call. `work`: site -> the times of the Ts' site calls there (layer 2's U1
    calls: a T smoke or molotov on the site or a CT entrance to it, the staples and the map's opening utility left
    out); `opening`: site -> the times of those left out. None: read from the round's grenades (placed in 2D, nothing
    left out)."""
    tl, zone = Timeline(r, geo), approach(geo)
    live = np.array([r.alive[p] & r.present.get(p, r.alive[p]) for p in tl.players]).reshape(len(tl.players), -1)
    inside = {g: live & np.isin(r_regions(r, tl.players), list(zone[g])) for g in GROUPS}
    runs = sorted((a, b, g) for g in GROUPS for a, b in _setups(tl, inside[g]))
    hits = {s: [h for h in hits_at(tl, s) if not h.solo] for s in SITES}
    rots = _dedupe(sorted((rot for a, b, g in runs for s in SITES if s != g
                           for rot in [_rotation(r, tl, live, inside, g, s, a, b, hits, zone)] if rot is not None),
                          key=lambda x: x.t0))
    main = primary(episodes(hits["A"]) + episodes(hits["B"]))
    plant = r.plant[1] if r.plant is not None and r.plant[1] in SITES else None
    final = plant or (main.site if main is not None else None)
    work = work if work is not None else site_calls(r, geo)
    first = runs[0] if runs else None
    site = next((x for x in runs if x[2] in SITES), None)
    return RoundRotations(r.key, rots, *_other_site(r, geo, hits, final, rots, work, opening or {}),
                          first[2] if first else None, float(tl.times[first[0]]) if first else None,
                          site[2] if site else None, float(tl.times[site[0]]) if site else None, final, plant)


def r_regions(r: TRound, players: list[str]) -> np.ndarray:
    return np.array([r.regions[p] for p in players], dtype=object).reshape(len(players), -1)


def _setups(tl: Timeline, inside: np.ndarray) -> list[tuple[int, int]]:
    held = (inside.sum(axis=0) >= config.TROT_MIN_PLAYERS) & (tl.times >= config.TROT_SETUP_FROM_SEC)
    return tl.runs(held, config.TROT_SETUP_SEC)


def movers(r: TRound, tl: Timeline, live: np.ndarray, inside: dict, src: str, dst: str, a: int, b: int
           ) -> list[tuple[str, int, int]]:
    """(player, departure sample, arrival sample) of each player who was in `src` during the setup run [a, b] and then
    reached `dst` by NavMesh progress (module doc)."""
    out = []
    for k, p in enumerate(tl.players):
        there = np.flatnonzero(inside[src][k, a:b + 1])
        if not len(there):
            continue
        start = a + int(there[0])
        later = np.flatnonzero(inside[dst][k, start:])
        if not len(later):
            continue
        arr = start + int(later[0])
        d = r.navd[p][dst]
        seg = d[start:arr + 1]
        if not np.isfinite(seg).any():
            continue
        dep = departure(d, tl.times, start, arr)
        if (d[dep] - d[arr] >= config.TROT_PROGRESS_U and tl.times[arr] - tl.times[dep] <= config.TROT_MOVE_MAX_SEC
                and live[k, dep:arr + 1].all()):
            out.append((p, dep, arr))
    return out


def departure(d: np.ndarray, times: np.ndarray, start: int, arr: int) -> int:
    """The start of the move that ends at `arr`: read backwards from the arrival while the distance to the new site
    keeps rising (by TROT_DEPART_TOL_U steps), up to where it stayed within that for TROT_DEPART_HOLD_SEC (his hold)
    or was already smaller (he had come from nearer). Never before `start`."""
    m, best = d[arr], arr
    for j in range(arr - 1, start - 1, -1):
        if not np.isfinite(d[j]):
            continue
        if d[j] < m - config.TROT_DEPART_TOL_U:
            break
        if d[j] > m + config.TROT_DEPART_TOL_U:
            m, best = d[j], j
        elif times[best] - times[j] >= config.TROT_DEPART_HOLD_SEC:
            break
    return best


def together(moves: list[tuple[str, int, int]], times: np.ndarray, k: int | None = None, sync: float | None = None
             ) -> list[tuple[str, int, int]]:
    """The first `k` (TROT_MIN_PLAYERS) or more movers whose departures lie within `sync` (TROT_SYNC_SEC) s, by
    departure; [] if none."""
    moves = sorted(moves, key=lambda m: m[1])
    k = config.TROT_MIN_PLAYERS if k is None else k
    sync = config.TROT_SYNC_SEC if sync is None else sync
    for i in range(len(moves) - k + 1):
        t = times[moves[i][1]]
        if times[moves[i + k - 1][1]] - t <= sync:
            return [m for m in moves[i:] if times[m[1]] - t <= sync]
    return []


def _rotation(r: TRound, tl: Timeline, live: np.ndarray, inside: dict, src: str, dst: str, a: int, b: int,
              hits: dict[str, list[Hit]], zone: dict) -> Rotation | None:
    group = together(movers(r, tl, live, inside, src, dst, a, b), tl.times)
    if not group:
        return None
    t = tl.times
    t0 = float(t[group[0][1]])
    if t0 < t[a] + config.TROT_SETUP_SEC - tl.dt or (r.plant is not None and t0 >= r.plant[0]):
        return None                     # they left before they had held it; after the plant it is no rotation
    t1 = float(sorted(t[m[2]] for m in group)[config.TROT_MIN_PLAYERS - 1])
    duels = [c for c in r.contacts if c.firearm]
    after = [h for h in hits[dst] if h.t_start >= t0]
    return Rotation(t0, t1, src, dst, [m[0] for m in group], [float(t[m[1]]) for m in group],
                    [float(t[m[2]]) for m in group],
                    before_hit=not any(h.t_start < t0 for s in SITES for h in hits[s]),
                    after_contact=any(c.t < t0 for c in duels),
                    fight_at_src=any(c.t < t0 and c.region in zone[src] for c in duels),
                    deaths_before=sum(d.t < t0 for d in r.deaths),
                    hit_t=after[0].hit_t if after else None, outcome=_outcome(r, dst, t0, bool(after)))


def _outcome(r: TRound, dst: str, t0: float, hit: bool) -> str:
    if r.plant is not None and r.plant[0] >= t0:
        return "plant" if r.plant[1] == dst else "plant elsewhere"
    return "hit, no plant" if hit else "no hit"


def _dedupe(rots: list[Rotation]) -> list[Rotation]:
    """One rotation per move: a later candidate to the same site overlapping an accepted one in time is the same."""
    out: list[Rotation] = []
    for x in rots:
        if not any(y.dst == x.dst and x.t0 <= y.t1 and y.t0 <= x.t1 for y in out):
            out.append(x)
    return out


def site_calls(r: TRound, geo: Geometry) -> dict[str, list[float]]:
    """Site -> the times of the T smokes and molotovs going off on it or a CT entrance to it (2D placement)."""
    z, out = geo.zones, {}
    for g in sorted(r.grenades, key=lambda g: g.land_t):
        reg = geo.tmap.land_region(g)
        for s in SITES:
            if g.kind in SITE_NADES and reg in z.door[s] | z.ct_entry[s]:
                out.setdefault(s, []).append(float(g.land_t))
    return out


def _signs(r: TRound, geo: Geometry, site: str, cut: float, work: dict[str, list[float]],
           opening: dict[str, list[float]]) -> list[tuple[str, float]]:
    """(kind, t) of every touch of `site` before `cut`: its site calls, the opening utility on it, its duels."""
    out = [("utility", t) for t in work.get(site, []) if t < cut]
    out += [(OPENING, t) for t in opening.get(site, []) if t < cut]
    out += [("contact", c.t) for c in r.contacts if c.firearm and c.t < cut and c.region in geo.zones.door[site]]
    return sorted(out, key=lambda x: x[1])


def _other_site(r: TRound, geo: Geometry, hits: dict[str, list[Hit]], final: str | None, rots: list[Rotation],
                work: dict[str, list[float]], opening: dict[str, list[float]]) -> tuple[Fake | None, LateCall | None]:
    """The fake or the late call: the other site touched before the hit at the final site, no team hit there first
    (module doc). Work counts from PLAY_FAKE_MIN_START_SEC, the opening utility never; within PLAY_FAKE_MAX_GAP_SEC
    of the hit it is a fake, a touch further back a late call."""
    if final is None:
        return None, None
    go = [h.t_start for h in hits[final]] + ([r.plant[0]] if r.plant is not None and r.plant[1] == final else [])
    worked = "B" if final == "A" else "A"
    if not go or any(h.t_start < min(go) for h in hits[worked]):
        return None, None
    cut = float(min(go))
    signs = _signs(r, geo, worked, cut, work, opening)
    real = [(k, t) for k, t in signs if k != OPENING and t >= config.PLAY_FAKE_MIN_START_SEC]
    rotation = any(x.src == worked and x.dst == final for x in rots)
    if real and cut - real[-1][1] <= config.PLAY_FAKE_MAX_GAP_SEC:
        return _sign_span(Fake, worked, final, real, cut, rotation), None
    if signs and cut - signs[-1][1] > config.PLAY_FAKE_MAX_GAP_SEC:
        return None, _sign_span(LateCall, worked, final, signs, cut, rotation)
    return None, None


def _sign_span(cls: type, worked: str, final: str, signs: list[tuple[str, float]], cut: float, rotation: bool
               ) -> Fake:
    return cls(worked, final, sorted({k for k, _ in signs}), float(signs[0][1]), float(signs[-1][1]), cut, rotation)
