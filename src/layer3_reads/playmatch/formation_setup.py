"""When a round's setup stands and where its opening ends, per side (designs/formation_design.md, section 2).

The setup moment (`Moment.setup_t`, `rule` says which applied; never past the plant):
  hit      T: the start of the team's first hit (layer 2's site_hits, a one-man hit not counted) less
           FORMATION_SETUP_LEAD_SEC: the formation they stood in when the call to go came.
  hold     CT: the moment the last CT held his spot (layer 2's ct_round.hold, as ct_setups.py reads CT setups).
  slow     neither: the team's slowest FORMATION_SLOW_WINDOW_SEC (mean speed of the living), from
           FORMATION_SLOW_FROM_SEC up to the round's first death (either side), the plant or FORMATION_SEQ_MAX_SEC.
  fixed    no such window: FORMATION_SETUP_FALLBACK_SEC.
The opening's end (`Moment.end_t`), what the sequence reads: the earliest of the first team hit's start (T), the
first death, the plant, FORMATION_SEQ_MAX_SEC and the round's end, but never before the setup moment.
The dead's spots (`Moment.held`): each player of the side who died before the setup moment, with the region of his
role: where he last held a position (his last stretch of PLAYMATCH_SETUP_HOLD_SEC or longer below
PLAYMATCH_SETUP_HOLD_SPEED_U outside his spawn before dying), else where he died. He was part of the plan; the setup
counts him there (formation_result.py).

Read from the demo's layer-2 rounds (each round once, the T side as `r`, the CT side as `r.ct`), cached per demo
under output/.cache (formation_setup_<stem>_<hash>.pkl; the hash covers the demo, this code, the layer-2 code it
reads, the region polygons and the config values it reads).
"""
from __future__ import annotations

import hashlib
import pickle
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from src import config
from src.data.subregions import SUB_REGIONS_DIR
from src.layer2_round import ct_round, demo_rounds, model as round_model, round_timeline, site_hits
from src.layer2_round.ct_round import hold
from src.layer2_round.demo_rounds import rosters, team_ct_rounds, team_t_rounds
from src.layer2_round.geometry import Geometry, nav_geometry
from src.layer2_round.model import TRound
from src.layer2_round.round_timeline import Timeline
from src.layer2_round.site_hits import hits_at
from src.layer2_round.tactical_map import SITES, load_tactical_map
from src.pipeline import load_demo_bundle
from src.parsing.stamp import demo_stamp

_SOURCES = [Path(m.__file__) for m in (ct_round, demo_rounds, round_model, round_timeline, site_hits)] + [Path(__file__)]
_CONFIG_PREFIXES = ("TACTICS_", "CT_SETUP_", "FORMATION_SETUP", "FORMATION_SLOW", "FORMATION_SEQ", "TEAM_SIZE",
                    "HALFTIME_ROUND", "PLAYMATCH_SETUP_HOLD")


@dataclass(frozen=True)
class Moment:
    setup_t: float
    rule: str                  # "hit" | "hold" | "slow" | "fixed"
    end_t: float
    held: tuple = ()           # ((player, region), ...): the side's players dead before setup_t, at their role's spot


def moments(demos: list[Path]) -> dict[tuple[str, str], Moment]:
    """(round key, side) -> its Moment, for every round of the demos on both sides."""
    out: dict[tuple[str, str], Moment] = {}
    for d in demos:
        out |= _demo(Path(d))
    return out


def _demo(path: Path) -> dict[tuple[str, str], Moment]:
    cache = config.OUTPUT_DIR / ".cache" / f"formation_setup_{path.stem}_{_key(path)}.pkl"
    if cache.exists():
        with open(cache, "rb") as f:
            return pickle.load(f)
    bundle = load_demo_bundle(path)
    geo = nav_geometry(load_tactical_map(bundle.map_name))
    first = set(rosters(bundle)["starts_T"])
    out = {}
    for r in team_t_rounds(bundle, first, geo, tag=path.stem) + team_ct_rounds(bundle, first, geo, tag=path.stem):
        out |= read(r, geo)
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        pickle.dump(out, f, protocol=pickle.HIGHEST_PROTOCOL)
    tmp.replace(cache)
    return out


def read(r: TRound, geo: Geometry) -> dict[tuple[str, str], Moment]:
    """Both sides' Moments of one round (`r` the T side, `r.ct` the CT side)."""
    deaths = [d.t for d in r.deaths] + ([d.t for d in r.ct.deaths] if r.ct is not None else [])
    first_death = min(deaths, default=None)
    hit = _first_hit(r, geo)
    z = geo.zones
    out = {(r.key, "T"): _with_dead(r, _moment(r, hit - config.FORMATION_SETUP_LEAD_SEC if hit is not None else None,
                                               "hit", first_death, hit), z.spawn_t)}
    if r.ct is not None and r.ct.players:
        held = [h[0] for h in (hold(r.ct, p, z) for p in r.ct.players) if h is not None]
        out[(r.key, "CT")] = _with_dead(r.ct, _moment(r.ct, max(held) if held else None, "hold", first_death, None),
                                        z.spawn_ct)
    return out


def _with_dead(r: TRound, m: Moment, spawn: frozenset[str]) -> Moment:
    """The moment with its dead's spots: every player who died at or before the setup, at his role's region."""
    held = tuple((d.player, _role_region(r, d.player, d.t, d.region, spawn))
                 for d in r.deaths if d.t <= m.setup_t + 1e-9 and d.player in r.speed)
    return Moment(m.setup_t, m.rule, m.end_t, held)


def _role_region(r: TRound, p: str, death_t: float, death_region: str, spawn: frozenset[str]) -> str:
    """Where the player last held a position before dying: the region he spent most of his last stretch of
    PLAYMATCH_SETUP_HOLD_SEC or longer below PLAYMATCH_SETUP_HOLD_SPEED_U (outside his spawn) in; else where he died."""
    end = r.sample(death_t)
    alive = np.asarray(r.alive[p][:end], dtype=bool)
    regions = np.asarray(r.regions[p][:end], dtype=object)
    slow = alive & (np.nan_to_num(np.asarray(r.speed[p][:end], dtype=float), nan=np.inf)
                    < config.PLAYMATCH_SETUP_HOLD_SPEED_U) & ~np.isin(regions, list(spawn))
    need = max(1, int(round(config.PLAYMATCH_SETUP_HOLD_SEC * config.TACTICS_SAMPLE_HZ)))
    j = len(slow) - 1
    while j >= 0:
        if not slow[j]:
            j -= 1
            continue
        i = j
        while i > 0 and slow[i - 1]:
            i -= 1
        if j - i + 1 >= need:
            return Counter(str(x) for x in regions[i:j + 1]).most_common(1)[0][0]
        j = i - 1
    return death_region


def _first_hit(r: TRound, geo: Geometry) -> float | None:
    """The start of the team's first hit at either site (one-man hits left out)."""
    tl = Timeline(r, geo)
    starts = [h.t_start for s in SITES for h in hits_at(tl, s) if not h.solo]
    return min(starts, default=None)


def _moment(r: TRound, t: float | None, rule: str, first_death: float | None, hit: float | None) -> Moment:
    plant = float(r.plant[0]) if r.plant else None
    limit = min(x for x in (plant, config.FORMATION_SEQ_MAX_SEC, float(r.end_t)) if x is not None)
    if t is None:
        t, rule = _slowest(r, min(limit, first_death if first_death is not None else limit)), "slow"
    if t is None:
        t, rule = config.FORMATION_SETUP_FALLBACK_SEC, "fixed"
    t = float(max(0.0, min(t, limit - 1.0 / config.PLAYMATCH_HZ if plant is not None else limit)))
    end = min(x for x in (hit, first_death, limit) if x is not None)
    return Moment(round(t, 2), rule, round(max(end, t), 2))


def _slowest(r: TRound, until: float) -> float | None:
    """The middle of the team's slowest FORMATION_SLOW_WINDOW_SEC (mean XY speed of the living players) between
    FORMATION_SLOW_FROM_SEC and `until`; None when that leaves no full window."""
    lo, hi = r.sample(config.FORMATION_SLOW_FROM_SEC), r.sample(until)
    w = max(1, int(round(config.FORMATION_SLOW_WINDOW_SEC * config.TACTICS_SAMPLE_HZ)))
    if hi - lo + 1 < w or not r.players:
        return None
    alive = np.array([r.alive[p][lo:hi + 1] for p in r.players], dtype=bool)
    speed = np.array([np.nan_to_num(r.speed[p][lo:hi + 1]) if p in r.speed else np.zeros(hi - lo + 1)
                      for p in r.players])
    n = alive.sum(axis=0)
    mean = np.where(n > 0, (speed * alive).sum(axis=0) / np.maximum(n, 1), np.inf)
    win = np.convolve(mean, np.ones(w) / w, mode="valid")
    if not np.isfinite(win).any():
        return None
    k = int(np.argmin(win))
    return float(r.times[lo + k + w // 2])


def _key(path: Path) -> str:
    h = hashlib.sha1(demo_stamp(path).encode())
    for src in _SOURCES + sorted(SUB_REGIONS_DIR.glob("*_subregions.json")):
        h.update(src.read_bytes())
    for name in sorted(k for k in dir(config) if k.startswith(_CONFIG_PREFIXES)):
        h.update(f"{name}={getattr(config, name)!r}".encode())
    return h.hexdigest()[:12]
