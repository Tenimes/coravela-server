"""A demo -> both teams' T rounds read for the setup cross-check: the scouted team's ("team") and its opponents'
("field"), cached per demo and roster (output/.cache/setup_check_<stem>_<hash>.json; the hash covers the demo, the
roster, this code, the layer-2 code it reads, the region polygons and the config it reads).

Per round, everything compare.py needs without the demo:
  sets      method 2 (layer 2's setup_timeline): every setup, its site, start, end, players, regions;
  moment    formation matching's setup moment (formation_setup.read: the first team hit less the lead, else the
            slowest moment) and the first team hit it rests on (site, start);
  hits      every hit layer 2's site_hits finds at either site, one-man hits too (`solo`), and the hit mask's
            bursts of any length (a burst shorter than TACTICS_HIT_MIN_SEC is a peek to the detector);
  doors     the runs with TACTICS_CONTACT_MIN_PRES or more Ts counted in a site's door, with the most there, the
            most the hit needed then (`need`: a group) and the most on the site proper;
  deaths, contacts (firearm, the T's region), grenades (kind, thrower, throw and land time, the region it landed in).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from src import config
from src.data.subregions import SUB_REGIONS_DIR
from src.data.view_geometry import CACHE_DIR
from src.layer2_round import ct_holds, demo_rounds, model, round_timeline, setup_timeline, site_hits
from src.layer2_round.ct_holds_demo import opponents
from src.layer2_round.demo_rounds import player_names, team_t_rounds
from src.layer2_round.geometry import Geometry, nav_geometry
from src.layer2_round.model import TRound
from src.layer2_round.round_timeline import Timeline
from src.layer2_round.setup_timeline import approach_regions, setups
from src.layer2_round.site_hits import hit_mask, hits_at
from src.layer2_round.tactical_map import SITES, TacticalMap, load_tactical_map
from src.layer3_reads.playmatch import formation_setup

_SOURCES = [Path(__file__)] + [Path(m.__file__) for m in (ct_holds, demo_rounds, model, round_timeline,
                                                         setup_timeline, site_hits, formation_setup)]
_PREFIXES = ("SETUP_TL_", "TACTICS_", "FORMATION_", "PLAYMATCH_SETUP_HOLD", "CT_SETUP_", "SAMPLE_HZ", "STEP_",
             "TEAM_SIZE", "HALFTIME_ROUND")


def demo_rounds_read(path: Path, roster: set[str]) -> dict:
    """{"demo", "map", "names", "approach": {site: [regions]}, "team": [round], "field": [round]} (module doc)."""
    path = Path(path)
    cache = CACHE_DIR / f"setup_check_{path.stem}_{_key(path, roster)}.json"
    if cache.exists():
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    out = _compute(path, roster)
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_name(f"{cache.stem}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(out, default=_plain), encoding="utf-8")
    os.replace(tmp, cache)
    return out


def _compute(path: Path, roster: set[str]) -> dict:
    from src.pipeline import load_demo_bundle
    bundle = load_demo_bundle(path)
    tmap = load_tactical_map(bundle.map_name)
    geo = nav_geometry(tmap)
    appr = approach_regions(tmap, geo.zones)
    opp = set(opponents(bundle, roster))
    return {"demo": path.stem, "map": bundle.map_name, "names": player_names([bundle]),
            "approach": {s: sorted(v) for s, v in appr.items()},
            "team": [read_round(r, geo, appr) for r in team_t_rounds(bundle, roster, geo, tag=path.stem)],
            "field": [read_round(r, geo, appr) for r in team_t_rounds(bundle, opp, geo, tag=path.stem)]}


def read_round(r: TRound, geo: Geometry, appr: dict[str, frozenset[str]]) -> dict:
    """One T round's record (module doc)."""
    tl = Timeline(r, geo)
    mom = formation_setup.read(r, geo)[(r.key, "T")]
    hits = [h for s in SITES for h in hits_at(tl, s)]
    team_hits = [h for h in hits if not h.solo]
    first = min(team_hits, key=lambda h: h.t_start, default=None)
    return {"key": r.key, "buy": r.round_type_t, "won": r.won, "end_t": float(r.end_t),
            "plant": r.plant[1] if r.plant else None, "plant_t": float(r.plant[0]) if r.plant else None,
            "sets": [{"site": x.site, "t0": x.t0, "t1": x.t1, "players": list(x.players), "peak": x.peak,
                      "regions": list(x.regions)} for x in setups(r, appr)],
            "moment": {"setup_t": mom.setup_t, "rule": mom.rule,
                       "hit_site": first.site if first else None, "hit_t": first.t_start if first else None},
            "hits": [{"site": h.site, "t0": h.t_start, "t1": h.t_end, "hit_t": h.hit_t, "solo": h.solo,
                      "on": h.max_on, "peak": h.peak_pres, "deaths_in": h.deaths_in, "plant": h.plant} for h in hits],
            "bursts": [{"site": s, "t0": float(tl.times[a]), "t1": float(tl.times[b])}
                       for s in SITES for a, b in tl.runs(hit_mask(tl, s), 0.0)],
            "doors": _doors(tl),
            "deaths": [{"player": d.player, "t": d.t, "region": d.region} for d in r.deaths],
            "contacts": [{"t": c.t, "player": c.player, "region": c.region, "kind": c.kind}
                         for c in r.contacts if c.firearm or c.kind in ("kill", "death")],
            "grenades": _grenades(r, geo.tmap)}


def _doors(tl: Timeline) -> list[dict]:
    out = []
    for s in SITES:
        pres = tl.pres[s]
        for a, b in tl.runs(pres >= config.TACTICS_CONTACT_MIN_PRES, 0.0):
            out.append({"site": s, "t0": float(tl.times[a]), "t1": float(tl.times[b]),
                        "most": int(pres[a:b + 1].max()), "need": int(tl.need[a:b + 1].max()),
                        "on": int(tl.on[s][a:b + 1].max())})
    return out


def _grenades(r: TRound, tmap: TacticalMap) -> list[dict]:
    return [{"kind": g.kind, "thrower": g.thrower, "throw_t": g.throw_t, "land_t": g.land_t,
             "region": tmap.land_region(g)} for g in r.grenades]


def _plain(x):
    """numpy scalars (a round's won, a hit's flags) as Python values."""
    return x.item() if hasattr(x, "item") else str(x)


def _key(path: Path, roster: set[str]) -> str:
    h = hashlib.sha1(f"{path.resolve()}|{path.stat().st_mtime_ns}|{sorted(roster)}".encode())
    for src in _SOURCES + sorted(SUB_REGIONS_DIR.glob("*_subregions.json")):
        h.update(src.read_bytes())
    for name in sorted(vars(config)):
        if name.startswith(_PREFIXES):
            h.update(f"{name}={getattr(config, name)!r}".encode())
    return h.hexdigest()[:12]
