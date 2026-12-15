"""A demo -> a roster's T and CT rounds with their plan and plan change and what the side knew
(designs/plan_changes_design.md), cached per demo and roster (output/.cache/plan_<stem>_<hash>.json; the hash covers
the layer-2 triggers' own key (the demo, the roster, their code, the layer-2 code and config they read), the plan
modules, their config (TROT_, PLAY_FAKE_, PLAN_, the setup moment's, area control's) and the map's opening utility).

T round: `plan` (layer 2's plan_changes.t_plan on t_rotations' reading, the setup moment from formation matching's
formation_setup), `rotations` (t_rotations: the fake's utility is every U1 site call (the triggers' site_calls), the
match's staples and the map's opening utility (openers.py) left out as no work), `cues` (what the Ts knew
beyond the indicators' own knowledge of the side, indicators/own.py, which result.py adds: t_rotation_cues' cues about
the plan's site and the fog, area control's flips), the plant, the end, the buy.
CT round: `plan` (plan_changes.ct_plan), `cues` (area control's flips from the CTs' view; the rest of what the CTs
knew is the indicators' own, indicators/own.py, read by result.py), the plant, the end, the CTs' buy.
What the other side could perceive comes from the indicators' own extraction (src/layer3_reads/indicators/extract.py),
read by result.py."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np

from src import config
from src.data.control import demo_control
from src.data.view_geometry import CACHE_DIR
from src.layer2_round import ct_round, default_utility, plan_changes, round_timeline, site_hits, t_rotation_cues, \
    t_rotations
from src.layer2_round.control_story import key_areas
from src.layer2_round.demo_rounds import player_names, team_ct_rounds, team_t_rounds
from src.layer2_round.fog import demo_fog
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.plan_changes import ct_plan, t_plan
from src.layer2_round.tactical_map import load_tactical_map
from src.layer2_round.t_rotation_cues import control_flips, site_cues
from src.layer2_round.t_rotations import round_rotations
from src.layer2_round.triggers.demo import _staples as staple_throws, cache_key as trigger_key, round_extras
from src.layer2_round.triggers.utility import site_calls
from src.layer2_round.triggers.view import RoundView
from src.layer3_reads.playmatch import formation_setup
from src.layer3_reads.rotations import openers as openers_module
from src.layer3_reads.rotations.openers import Openers

_SOURCES = [Path(__file__)] + [Path(m.__file__) for m in (t_rotations, t_rotation_cues, plan_changes, ct_round,
                                                         site_hits, round_timeline, default_utility, openers_module,
                                                         formation_setup)]
_KNOBS = ("TROT_", "PLAY_FAKE_", "PLAN_", "CONTROL_", "FORMATION_SETUP", "FORMATION_SLOW", "FORMATION_SEQ",
          "CT_SETUP_", "PLAYMATCH_SETUP_HOLD")


def site_work(v: RoundView, skip: frozenset) -> tuple[dict[str, list[float]], dict[str, list[float]]]:
    """(work, opening): site -> the times (as the CTs first knew) of the Ts' site calls there, those of a `skip` throw
    (thrower, throw t to 0.01 s: the staples and the opening utility) apart."""
    work: dict[str, list[float]] = {}
    opening: dict[str, list[float]] = {}
    for site, n in site_calls(v):
        out = opening if (n.thrower, round(n.t_throw, 2)) in skip else work
        out.setdefault(site, []).append(float(n.t_known))
    return work, opening


def _setup(r, geo) -> tuple[float, dict[str, str]]:
    """Formation matching's T setup moment of the round and the dead's role regions by then."""
    m = formation_setup.read(r, geo)[(r.key, "T")]
    return m.setup_t, dict(m.held)


def _compute(path: Path, roster: set[str], openers: Openers | None) -> dict:
    from src.pipeline import load_demo_bundle
    bundle = load_demo_bundle(path)
    tmap = load_tactical_map(bundle.map_name)
    geo = nav_geometry(tmap)
    fogs, ctls, areas = demo_fog(bundle), demo_control(bundle), key_areas(bundle.map_name)
    names = player_names([bundle])
    out = {"demo": path.stem, "map": bundle.map_name, "T": [], "CT": []}
    rounds = team_t_rounds(bundle, roster, geo, tag=path.stem)
    skip = staple_throws(rounds, tmap) | (openers.throws(rounds) if openers is not None else frozenset())
    for r in rounds:
        rnd = int(r.key.rsplit(":", 1)[1]) - 1
        v = RoundView(r, round_extras(bundle, rnd, r, tmap, fogs.get(rnd), None, "T"), geo)
        rot = round_rotations(r, geo, *site_work(v, skip))
        plan = t_plan(r, geo, rot, _setup(r, geo))
        out["T"].append(_record(r, names, r.round_type_t, None)      # the bomb carrier alone can still move the plan
                        | {"plan": plan.as_dict(), "rotations": rot.as_dict(),
                           "cues": site_cues(v, plan.plan, plan.plan_t, fogs.get(rnd))
                           + control_flips(ctls.get(rnd), "T", areas)})
    for r in team_ct_rounds(bundle, roster, geo, tag=path.stem):
        plan = ct_plan(r, geo)
        if plan is None:
            continue
        rnd = int(r.key.rsplit(":", 1)[1]) - 1
        out["CT"].append(_record(r.ct, names, r.round_type_ct, _too_few(r.ct.deaths, r.ct.players,
                                                                         config.PLAN_CT_MIN_PLAYERS))
                         | {"won": None if r.won is None else not r.won, "end": float(r.end_t),
                            "plant": None if r.plant is None else [float(r.plant[0]), r.plant[1]],
                            "plan": plan.as_dict(), "cues": control_flips(ctls.get(rnd), "CT", areas)})
    return out


def _record(lane, names: dict[str, str], buy: str, low: float | None) -> dict:
    """What every round record shares: key, end, won (the T side's; a CT record overrides it), buy, plant, the moment
    too few are alive, the players' names."""
    return {"key": lane.key, "end": float(lane.end_t), "won": lane.won, "buy": buy,
            "plant": None if lane.plant is None else [float(lane.plant[0]), lane.plant[1]],
            "alive_low": low, "names": {p: names.get(p, p) for p in lane.players}}


def _too_few(deaths, players: list[str], need: int) -> float | None:
    """When fewer than `need` of the side are alive (no change can be made after), None if never."""
    ts = sorted(d.t for d in deaths)
    k = len(players) - need
    return float(ts[k]) if 0 <= k < len(ts) else None


def cache_key(path: Path, roster: set[str], openers: Openers | None = None) -> str:
    h = hashlib.sha1(trigger_key(path, roster).encode())
    for src in _SOURCES:
        h.update(src.read_bytes())
    for name in sorted(vars(config)):
        if name.startswith(_KNOBS):
            h.update(f"{name}={getattr(config, name)!r}".encode())
    h.update((openers.key() if openers is not None else "-").encode())
    return h.hexdigest()[:12]


def demo_plans(path: Path, roster: set[str], openers: Openers | None = None) -> dict:
    """{"demo", "map", "T": [round records], "CT": [...]} (module doc); `openers`: the demo's map's opening utility
    (openers.py), None to leave out the match's staples only. Read from output/.cache when demo, roster, code, config
    and openers match."""
    path = Path(path)
    cache = CACHE_DIR / f"plan_{path.stem}_{cache_key(path, roster, openers)}.json"
    if cache.exists():
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    out = _compute(path, roster, openers)
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_name(f"{cache.stem}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(out, default=_json), encoding="utf-8")
    os.replace(tmp, cache)
    return out


def _json(v):
    if isinstance(v, (np.bool_, np.integer)):
        return v.item()
    if isinstance(v, np.floating):
        return round(float(v), 3)
    raise TypeError(type(v))
