"""A demo -> the scouted team's T and CT rounds with their triggers and conditions, cached per demo.

The adapter builds TRound (demo_rounds) and RoundExtras from the bundle's events: event records name players by slot,
mapped per round (a slot is another player after halftime); grenades and sounds are placed in game units (`world`,
the player's X/Y/Z), never radar pixels. The cache (output/.cache/triggers_<stem>_<hash>.json) covers the demo, the
roster, this package's code and the layer-2 code it reads, the region polygons and the config it reads."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from src import config
from src.data.control import SIDES, demo_control
from src.data.subregions import SUB_REGIONS_DIR
from src.data.view_geometry import CACHE_DIR
from src.layer2_round import ct_round, default_utility, demo_rounds, fog as fog_mod, geometry, lineups, model as round_model
from src.layer2_round.default_utility import provisional_staples
from src.layer2_round.demo_rounds import _slot_map, match_tags, team_ct_rounds, team_t_rounds
from src.layer2_round.fog import demo_fog, weapon_name
from src.layer2_round.geometry import Geometry, nav_geometry
from src.layer2_round.lineups import learn_tokens
from src.layer2_round.model import TRound
from src.layer2_round.tactical_map import SITES, UNKNOWN, TacticalMap, load_tactical_map
from src.layer2_round.triggers.model import Kill, Nade, RoundExtras, Sound
from src.layer2_round.triggers.round import round_triggers
from src.parsing.stamp import demo_stamp

AWP = "AWP"
_PACKAGE = Path(__file__).resolve().parent
_LAYER2 = [Path(m.__file__) for m in (ct_round, default_utility, demo_rounds, fog_mod, geometry, lineups, round_model)]
_KNOB_PREFIXES = ("TRIGGER_", "TACTICS_", "FOG_", "CONTROL_", "WALK_", "GAME_")
_KNOBS = ("SAMPLE_HZ", "STEP_FOG", "STEP_TACTICS", "HALFTIME_ROUND", "OT_HALF_ROUNDS", "WEAPON_KIND", "WEAPON_SHORT",
          "WEAPON_EVENT_ALIASES", "TELLS_READ_LATE_SEC", "BLIND_MIN_SEC", "TEAM_SIZE")


# ── one round's extras ───────────────────────────────────────────────────────

def _regions(tmap: TacticalMap, xyz: np.ndarray) -> list[str]:
    """Region per point (unrelated points: no carrying over between them as tmap.locate does along a track)."""
    if not len(xyz):
        return []
    names = tmap.sr_map.find_subregions_vectorized(xyz[:, 0], xyz[:, 1], xyz[:, 2])
    return [str(n) if n != UNKNOWN else tmap.nearest(float(x), float(y)) for n, (x, y, _) in zip(names, xyz)]


def _side(slot: str | None) -> str | None:
    return None if not slot else "T" if slot.startswith("T") else "CT" if slot.startswith("CT") else None


def _nades(bundle, rnd: int, slot_of: dict, tmap: TacticalMap, rf) -> list[Nade]:
    known = {(g["slot"], round(g["t_throw"], 3)): g["known"] for g in (rf.utility if rf is not None else [])}
    rows = [u for u in bundle.utils if u.get("round") == rnd and u.get("type") in config.GAME_LIFE_SEC
            and u.get("world") is not None and u.get("side") in SIDES]
    where = _regions(tmap, np.array([[float(c) for c in u["world"][:3]] for u in rows]).reshape(-1, 3))
    out = []
    for u, region in zip(rows, where):
        t_throw = float((u.get("throw") or {}).get("t", u["t"]))
        k = known.get((u.get("slot"), round(t_throw, 3))) if config.TRIGGER_GRENADE_TIME == "perceived" else None
        t_known, how = (float(k[0]), str(k[1])) if k else (float(u["t"]), "landed")
        out.append(Nade(u["side"], u["type"], u.get("thrower") or slot_of.get(u.get("slot", "")), t_throw,
                        float(u["t"]), min(t_known, float(u["t"])), how, region))
    return out


def _kills(bundle, rnd: int, slot_of: dict) -> list[Kill]:
    out = []
    for k in bundle.kills:
        victim = slot_of.get(k.get("victim", ""))
        if k.get("round") != rnd or victim is None:
            continue
        killer_side = k.get("attacker_side") if k.get("attacker_side") in SIDES else None
        out.append(Kill(float(k["t"]), slot_of.get(k.get("attacker") or ""), victim, killer_side,
                        str(k.get("victim_side")), weapon_name(str(k.get("weapon", "")))))
    return sorted(out, key=lambda k: k.t)


def _sounds(bundle, rnd: int, slot_of: dict, tracks: dict[str, pd.DataFrame], tmap: TacticalMap) -> list[Sound]:
    """Footsteps (player_sound steps, their own radius) and shots (placed at the shooter's 8 Hz position)."""
    rows = []
    for s in bundle.events.get("sounds", []):
        if s.get("round") == rnd and s.get("step") and s.get("slot") in slot_of:
            rows.append((float(s["t"]), slot_of[s["slot"]], "step", [float(c) for c in s["world"][:3]],
                         float(s["radius"]), None))
    for s in bundle.events.get("shots", []):
        p = slot_of.get(s.get("slot", ""))
        if s.get("round") == rnd and p in tracks:
            rows_p = tracks[p]
            i = int(np.clip(np.searchsorted(rows_p["second_in_round"].to_numpy(), s["t"], side="right") - 1, 0,
                            len(rows_p) - 1))
            xyz = rows_p[["X", "Y", "Z"]].iloc[i].to_numpy(dtype=float)
            if np.isfinite(xyz).all():
                rows.append((float(s["t"]), p, "shot", list(xyz), None, weapon_name(str(s.get("weapon", "")))))
    where = _regions(tmap, np.array([r[3] for r in rows], dtype=float).reshape(-1, 3))
    return [Sound(t, p, kind, tuple(xyz), region, radius, w) for (t, p, kind, xyz, radius, w), region in zip(rows, where)]


def _seen(bundle, rnd: int, slot_of: dict, rc) -> dict[str, list[tuple[float, float]]]:
    """Player -> intervals a living enemy saw him (TRIGGER_SIGHT_SOURCE)."""
    out: dict[str, list[tuple[float, float]]] = {}
    if config.TRIGGER_SIGHT_SOURCE == "control":
        if rc is None:
            return out
        for q, slot in enumerate(rc.slots):
            side, p = _side(slot), slot_of.get(slot)
            if side is None or p is None:
                continue
            on = rc.spots[:, SIDES.index("CT" if side == "T" else "T"), q]
            starts = np.flatnonzero(on & ~np.r_[False, on[:-1]])
            ends = np.flatnonzero(on & ~np.r_[on[1:], False])
            out[p] = [(float(rc.times[a]), float(rc.times[b])) for a, b in zip(starts, ends)]
        return out
    for s in bundle.events.get("spotted", []):
        p, side = slot_of.get(s.get("slot", "")), _side(s.get("slot"))
        if s.get("round") == rnd and p is not None and any(_side(x) not in (None, side) for x in s.get("alive", [])):
            out.setdefault(p, []).append((float(s["t0"]), float(s["t1"])))
    return out


def _kits(tracks: dict[str, pd.DataFrame], track: TRound) -> tuple[dict, dict]:
    """(player -> inventory at TRIGGER_BUY_SEC, player -> AWP in inventory per TRound sample)."""
    kit, awp = {}, {}
    for p, rows in tracks.items():
        ts = rows["second_in_round"].to_numpy(dtype=float)
        inv = rows["inventory"].fillna("").astype(str).to_numpy()
        i = min(int(np.searchsorted(ts, config.TRIGGER_BUY_SEC)), len(ts) - 1)
        kit[p] = tuple(x for x in inv[i].split("|") if x)
        idx = np.clip(np.searchsorted(ts, track.times, side="right") - 1, 0, len(ts) - 1)
        awp[p] = np.array([AWP in x.split("|") for x in inv])[idx]
    return kit, awp


def _prev(bundle, rnd: int, team_side: str, tmap: TacticalMap) -> dict | None:
    """The round before in the same half (the same side for the team): did the scouted team win it, where was the
    bomb planted. None at a half's first round or a gap."""
    meta = bundle.meta.set_index("round")
    if rnd not in meta.index:
        return None
    cur = meta.loc[rnd]
    prev = meta[(meta["rounds_played"] == cur.get("rounds_played") - 1) & (meta["half"] == cur.get("half"))]
    if prev.empty:
        return None
    p_rnd = int(prev.index[0])
    planted = next((c for c in bundle.c4 if c.get("round") == p_rnd and c.get("type") == "planted" and c.get("world")), None)
    site = None
    if planted is not None:
        g = tmap.group_of(tmap.nearest(float(planted["world"][0]), float(planted["world"][1])))
        site = g if g in SITES else None
    return {"won": str(prev.iloc[0]["winner_side"]) == team_side, "plant": site}


def round_extras(bundle, rnd: int, track: TRound, tmap: TacticalMap, rf, rc, team_side: str) -> RoundExtras:
    rmv = bundle.mv[bundle.mv["round"] == rnd]
    slot_of = _slot_map(rmv)
    tracks = {str(p): rows.sort_values("second_in_round") for p, rows in rmv.groupby(rmv["steamid"].astype(str))}
    kit, awp = _kits(tracks, track)
    carried = [(float(c["t0"]), float(c["t1"]), slot_of[c["slot"]]) for c in bundle.c4
               if c.get("round") == rnd and c.get("type") == "carried" and c.get("slot") in slot_of]
    return RoundExtras(_nades(bundle, rnd, slot_of, tmap, rf), _kills(bundle, rnd, slot_of),
                       _sounds(bundle, rnd, slot_of, tracks, tmap), _seen(bundle, rnd, slot_of, rc), kit, awp, carried,
                       _prev(bundle, rnd, team_side, tmap), match_tags(bundle.demo_path.stem), team_side)


# ── a demo ───────────────────────────────────────────────────────────────────

def _staples(rounds: list[TRound], tmap: TacticalMap) -> frozenset:
    """(thrower, throw t to 0.01 s) of every throw of a provisional staple among these rounds (one match, one side)."""
    if not config.TRIGGER_SITE_CALL_SKIP_STAPLES or not rounds:
        return frozenset()
    tokens, throws = learn_tokens(rounds, tmap)
    staples = provisional_staples(tokens, throws, rounds)
    return frozenset((th.thrower, round(th.throw_t, 2)) for ths in throws.values() for th in ths if th.token in staples)


def _round_record(track: TRound, bundle, tmap: TacticalMap, geo: Geometry, fogs: dict, ctls: dict, team_side: str,
                  staples: frozenset) -> dict:
    rnd = int(track.key.rsplit(":", 1)[1]) - 1
    extras = round_extras(bundle, rnd, track, tmap, fogs.get(rnd), ctls.get(rnd), team_side)
    trig, cond = round_triggers(track, extras, geo, staples)
    return {"key": track.key, "team_side": team_side, "end": round(float(track.end_t), 3),
            "plant": None if track.plant is None else {"t": round(track.plant[0], 3), "site": track.plant[1]},
            "won": track.won if team_side == "T" or track.won is None else not track.won,
            "conditions": cond, "triggers": [x.as_dict() for x in trig]}


def _compute(path: Path, roster: set[str]) -> dict:
    from src.pipeline import load_demo_bundle
    bundle = load_demo_bundle(path)
    tmap = load_tactical_map(bundle.map_name)
    geo = nav_geometry(tmap)
    fogs = demo_fog(bundle) if config.TRIGGER_GRENADE_TIME == "perceived" else {}
    ctls = demo_control(bundle) if config.TRIGGER_SIGHT_SOURCE == "control" else {}
    out = {"demo": path.stem, "map": bundle.map_name, "T": [], "CT": []}
    for side, rounds in (("T", team_t_rounds(bundle, roster, geo, tag=path.stem)),
                         ("CT", team_ct_rounds(bundle, roster, geo, tag=path.stem))):
        staples = _staples(rounds, tmap)
        out[side] = [_round_record(r, bundle, tmap, geo, fogs, ctls, side, staples) for r in rounds]
    return out


def _knob(v) -> str:
    return repr(sorted(v)) if isinstance(v, (set, frozenset)) else repr(v)


def cache_key(path: Path, roster: set[str]) -> str:
    h = hashlib.sha1(f"{demo_stamp(path)}|{sorted(roster)}".encode())
    for src in sorted(_PACKAGE.glob("*.py")) + _LAYER2 + sorted(SUB_REGIONS_DIR.glob("*_subregions.json")):
        h.update(src.read_bytes())
    for name in sorted(vars(config)):
        if name.startswith(_KNOB_PREFIXES) or name in _KNOBS:
            h.update(f"{name}={_knob(getattr(config, name))}".encode())
    return h.hexdigest()[:12]


def demo_triggers(path: Path, roster: set[str]) -> dict:
    """{"demo", "map", "T": [round records], "CT": [...]}: the roster's T and CT rounds, each with its triggers (every
    occurrence, whole round) and conditions. Read from output/.cache when the demo, roster, code and config match."""
    path = Path(path)
    cache = CACHE_DIR / f"triggers_{path.stem}_{cache_key(path, roster)}.json"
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
