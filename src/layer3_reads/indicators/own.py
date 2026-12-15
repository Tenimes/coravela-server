"""What the scouted side itself knew (designs/ct_pushes_design.md, section 2): the "triggers" list of an event
outcome ("what the CTs knew right before" a CT push), next to the indicators list (what the other side could see).
Generic over the side; per round of the side, cached per demo (output/.cache/own_<stem>_<hash>.json; the hash covers
the indicators' own cache key, this module and the EVENTY_ config).

Per round, every occurrence (first per id and variant):
  - what the side perceived of the enemy: perceived.py turned round (the enemies its living players saw, the enemy
    footsteps and shots they heard, the enemy grenades at the side's first knowledge, the first contact and kill):
    the same rules as the indicators, the perceiver swapped;
  - the layer-2 triggers it perceives (perceived_by the side or both), less model.NOT_PERCEIVED;
  - its own facts: a teammate down (`mate_down`: the count so far, `mate_down_at`: where), the men alive after each
    kill (`men`: up / even / down from the side's view, the kill feed), the round clock (`clock`: each
    INDICATOR_BY_SEC mark passed, while the round is on).
The public, pre-round signs (the scoreboard, the round history) are the indicators' own: a reader adds them.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from src import config
from src.clock import clock
from src.data.control import demo_control
from src.data.view_geometry import CACHE_DIR
from src.layer2_round.demo_rounds import _slot_map, player_names, team_ct_rounds, team_t_rounds
from src.layer2_round.fog import demo_fog
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.tactical_map import load_tactical_map
from src.layer2_round.triggers.demo import demo_triggers, round_extras
from src.layer2_round.triggers.view import RoundView
from src.layer3_reads.indicators.extract import _json, _spotters, cache_key as indicator_key, trigger_indicators
from src.layer3_reads.indicators.model import Indicator, first_each, other
from src.layer3_reads.indicators.perceived import Perceived
from src.layer3_reads.indicators.words import where
from src.layer3_reads.playmatch.formation import area_names

OWN = {"mate_down": "A teammate down", "mate_down_at": "A teammate down in an area", "men": "Men alive",
       "clock": "The round clock"}


def _men(diff: int) -> str:
    if diff == 0:
        return "even"
    return f"{'up' if diff > 0 else 'down'} {'2+' if abs(diff) >= 2 else 1}"


def say_own(ind_id: str, variant: str, side: str) -> str:
    """An own fact in plain words, lower case first ("a CT teammate is down in Middle")."""
    if ind_id == "mate_down":
        n = variant.replace("+", " or more")
        return f"{n} of the {side}s {'is' if n == '1' else 'are'} dead"
    if ind_id == "mate_down_at":
        return f"a {side} has died {where(variant)}"
    if ind_id == "men":
        n = variant.replace("2+", "2 or more")
        return "the sides are even on players" if n == "even" else f"the {side}s are {n} on players"
    if ind_id == "clock":
        return f"the round clock is past {clock(float(variant.split()[0]))}"
    raise KeyError(f"no words for the own fact {ind_id!r}")


def own_facts(v: RoundView, side: str, area_of: dict[str, str], names: dict[str, str]) -> list[Indicator]:
    """The side's own facts (module doc), each perceived by the side itself."""
    alive = {"T": len(v.r.players), "CT": len(v.ct.players)}
    out, dead = [], 0
    for k in sorted(v.x.kills, key=lambda k: k.t):
        if k.victim_side not in alive:
            continue
        alive[k.victim_side] -= 1
        if k.victim_side == side:
            dead += 1
            who = {"victim": names.get(k.victim, k.victim), "killer": names.get(k.killer or "", k.killer)}
            out.append(Indicator("mate_down", "3+" if dead >= 3 else str(dead), k.t, side, who))
            region = v.region(k.victim, k.t - 1.0 / config.SAMPLE_HZ)
            if area_of.get(region or ""):
                out.append(Indicator("mate_down_at", area_of[region], k.t, side, who))
        out.append(Indicator("men", _men(alive[side] - alive[other(side)]), k.t, side,
                             {"alive": f"{alive[side]}v{alive[other(side)]}"}))
    out += [Indicator("clock", f"{s:g} s", s, side, {}) for s in config.INDICATOR_BY_SEC if v.end > s]
    return first_each(out)


def knowledge(v: RoundView, side: str, area_of: dict[str, str], names: dict[str, str], spotters: dict,
              triggers: list[dict]) -> list[Indicator]:
    """Everything the side knew in the round, timed (module doc)."""
    enemy = other(side)
    seen = Perceived(v, enemy, area_of, names, spotters).all(v.r.round_type_t == "pistol")
    return first_each(seen + trigger_indicators(triggers, enemy, names) + own_facts(v, side, area_of, names))


def _compute(path: Path, roster: set[str]) -> dict:
    from src.pipeline import load_demo_bundle
    bundle = load_demo_bundle(path)
    tmap = load_tactical_map(bundle.map_name)
    geo = nav_geometry(tmap)
    fogs = demo_fog(bundle) if config.TRIGGER_GRENADE_TIME == "perceived" else {}
    ctls = demo_control(bundle) if config.TRIGGER_SIGHT_SOURCE == "control" else {}
    names, area_of = player_names([bundle]), area_names(tmap)
    trig = demo_triggers(path, roster)
    out = {"demo": path.stem, "map": bundle.map_name, "T": [], "CT": []}
    for side, rounds in (("T", team_t_rounds(bundle, roster, geo, tag=path.stem)),
                         ("CT", team_ct_rounds(bundle, roster, geo, tag=path.stem))):
        recs = {x["key"]: x for x in trig[side]}
        for r in rounds:
            rnd = int(r.key.rsplit(":", 1)[1]) - 1
            v = RoundView(r, round_extras(bundle, rnd, r, tmap, fogs.get(rnd), ctls.get(rnd), side), geo)
            spot = _spotters(bundle, rnd, _slot_map(bundle.mv[bundle.mv["round"] == rnd]))
            ind = knowledge(v, side, area_of, names, spot, recs.get(r.key, {}).get("triggers", []))
            out[side].append({"key": r.key, "indicators": [x.as_dict() for x in
                                                            sorted(ind, key=lambda x: (x.t, x.id, x.variant))]})
    return out


def cache_key(path: Path, roster: set[str]) -> str:
    h = hashlib.sha1(indicator_key(path, roster).encode())
    h.update(Path(__file__).read_bytes())
    for name in sorted(vars(config)):
        if name.startswith("EVENTY_"):
            h.update(f"{name}={getattr(config, name)!r}".encode())
    return h.hexdigest()[:12]


def demo_knowledge(path: Path, roster: set[str]) -> dict:
    """{"demo", "map", "T": [{key, indicators}], "CT": [...]}: what the roster's side knew in each of its rounds."""
    path = Path(path)
    cache = CACHE_DIR / f"own_{path.stem}_{cache_key(path, roster)}.json"
    if cache.exists():
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    out = _compute(path, roster)
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_name(f"{cache.stem}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(out, default=_json), encoding="utf-8")
    os.replace(tmp, cache)
    return out
