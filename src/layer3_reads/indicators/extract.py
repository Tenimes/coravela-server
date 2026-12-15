"""A demo -> the scouted team's T and CT rounds with every indicator the other team could perceive, cached per demo
(output/.cache/indicators_<stem>_<hash>.json; the hash covers the layer-2 triggers' own key (the demo, the roster,
their code, the layer-2 code and config they read), this package and the INDICATOR_ config).

Per round: its public facts (public.round_facts), families A (before the round, without the opponent and the
previous formation type: result.py adds them), B and C (perceived.py), and the layer-2 triggers whose perceiver is
the other team or both (`SPECS[id].perceived_by`), less those resting on true positions (model.NOT_PERCEIVED).
Every occurrence is kept, first per id and variant; the search cuts at the setup moment."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np

from src import config
from src.data.control import demo_control
from src.data.view_geometry import CACHE_DIR
from src.layer2_round.demo_rounds import _slot_map, player_names, team_ct_rounds, team_t_rounds
from src.layer2_round.fog import demo_fog
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.tactical_map import load_tactical_map
from src.layer2_round.triggers.demo import cache_key as trigger_key, demo_triggers, round_extras
from src.layer2_round.triggers.model import SPECS as TRIGGER_SPECS
from src.layer2_round.triggers.view import RoundView
from src.layer3_reads.indicators.model import NOT_PERCEIVED, Indicator, first_each, other
from src.layer3_reads.indicators.perceived import Perceived
from src.layer3_reads.indicators.public import pre_round, round_class, round_facts, scoreboard
from src.layer3_reads.playmatch.formation import area_names

_PACKAGE = Path(__file__).resolve().parent


def _named(v, names: dict[str, str]):
    """A trigger's detail with player ids as names."""
    if isinstance(v, str):
        return names.get(v, v)
    if isinstance(v, list):
        return [_named(x, names) for x in v]
    if isinstance(v, dict):
        return {k: _named(x, names) for k, x in v.items()}
    return v


def trigger_indicators(triggers: list[dict], side: str, names: dict[str, str]) -> list[Indicator]:
    """The layer-2 triggers the other side (or both) can perceive, first per id and variant (players by name)."""
    by = other(side)
    out = []
    for x in triggers:
        spec = TRIGGER_SPECS.get(x["id"])
        if spec is None or x["id"] in NOT_PERCEIVED or x["perceived_by"] not in (by, "both"):
            continue
        out.append(Indicator(x["id"], x["variant"], float(x["t"]), x["perceived_by"],
                             _named(x.get("detail") or {}, names)))
    return first_each(out)


def _spotters(bundle, rnd: int, slot_of: dict) -> dict[str, list[tuple[float, float, list[str]]]]:
    """Player -> (t0, t1, the living enemies who saw him) from the demo's spotted-by list."""
    out: dict[str, list] = {}
    for s in bundle.events.get("spotted", []):
        p = slot_of.get(s.get("slot", ""))
        if s.get("round") == rnd and p is not None and s.get("alive"):
            out.setdefault(p, []).append((float(s["t0"]), float(s["t1"]), [slot_of.get(x, x) for x in s["alive"]]))
    return out


def _compute(path: Path, roster: set[str]) -> dict:
    from src.pipeline import load_demo_bundle
    bundle = load_demo_bundle(path)
    tmap = load_tactical_map(bundle.map_name)
    geo = nav_geometry(tmap)
    fogs = demo_fog(bundle) if config.TRIGGER_GRENADE_TIME == "perceived" else {}
    ctls = demo_control(bundle) if config.TRIGGER_SIGHT_SOURCE == "control" else {}
    names, area_of = player_names([bundle]), area_names(tmap)
    trig = demo_triggers(path, roster)
    meta = {int(r["round"]): r for r in bundle.meta.to_dict("records")}
    calls: dict[int, set[str]] = {}
    for x in bundle.events.get("timeouts", []):
        calls.setdefault(int(x["round"]), set()).add(x["side"])
    out = {"demo": path.stem, "map": bundle.map_name, "timeouts_read": "timeouts" in bundle.events, "T": [], "CT": []}
    for side, rounds in (("T", team_t_rounds(bundle, roster, geo, tag=path.stem)),
                         ("CT", team_ct_rounds(bundle, roster, geo, tag=path.stem))):
        recs = {x["key"]: x for x in trig[side]}
        prev = None
        for r in rounds:
            rnd = int(r.key.rsplit(":", 1)[1]) - 1
            extras = round_extras(bundle, rnd, r, tmap, fogs.get(rnd), ctls.get(rnd), side)
            v = RoundView(r, extras, geo)
            rec = recs.get(r.key, {"conditions": {}, "triggers": []})
            f = round_facts(v, side, rec["conditions"], meta.get(rnd, {}), calls.get(rnd, set()), area_of, names)
            f["board"] = scoreboard(meta, rnd, side)        # the round reviewer's scoreboard line (the page)
            same = prev is not None and prev["n"] == f["n"] - 1 and prev["half"] == f["half"]
            spot = _spotters(bundle, rnd, _slot_map(bundle.mv[bundle.mv["round"] == rnd]))
            pistol = round_class(f).startswith("pistol")
            perc = Perceived(v, side, area_of, names, spot)
            ind = (pre_round(f, prev if same else None) + perc.all(pistol)
                   + perc.witnesses(trigger_indicators(rec["triggers"], side, names)))
            out[side].append({"key": r.key, "facts": f, "prev": f"{path.stem}:{f['n'] - 1}" if same else None,
                              "indicators": [x.as_dict() for x in sorted(ind, key=lambda x: (x.t, x.id, x.variant))]})
            prev = f
    return out


def cache_key(path: Path, roster: set[str]) -> str:
    h = hashlib.sha1(trigger_key(path, roster).encode())
    for src in sorted(_PACKAGE.glob("*.py")):
        h.update(src.read_bytes())
    for name in sorted(vars(config)):
        if name.startswith("INDICATOR_"):
            h.update(f"{name}={getattr(config, name)!r}".encode())
    return h.hexdigest()[:12]


def demo_indicators(path: Path, roster: set[str]) -> dict:
    """{"demo", "map", "timeouts_read", "T": [round records], "CT": [...]}: each record {key, facts, prev (the key of
    the round before in the same half), indicators}. Read from output/.cache when demo, roster, code and config match."""
    path = Path(path)
    cache = CACHE_DIR / f"indicators_{path.stem}_{cache_key(path, roster)}.json"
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


def _json(v):
    if isinstance(v, (np.bool_, np.integer)):
        return v.item()
    if isinstance(v, np.floating):
        return round(float(v), 3)
    raise TypeError(type(v))
