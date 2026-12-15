"""DemoBundle -> TRound: one team's T rounds as raw facts at TACTICS_SAMPLE_HZ.

A team is identified by its roster (steamids), so rounds from many demos of the same team can be
analysed together (TACTICS_ROSTER_MIN_OVERLAP players in common: stand-ins, roster changes).

Formats this reads (events layer v5, parse p3):
  * movement table: X/Y/Z, is_alive, is_connected (0 = connected), is_walking, speed, active weapon
  * event records name players by SLOT, and a slot is a different player in each half, so slots are
    mapped per (round, slot) through that round's own movement rows (a global map would swap players
    after halftime)
  * utility records: `thrower` (steamid), `world` (landing, game units), `throw` (release pose), `t_end`
  * dropped-bomb records carry radar pixels only; (0, 0) means "unknown" and is skipped
Site distances are travel distances (Geometry: NavMesh on real demos), computed on the 8 Hz track and
smoothed with a running median over TACTICS_NAVD_SMOOTH_SEC before thinning.
"""
from __future__ import annotations

import json
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from src import config
from src.parsing.tick_processor import CT_TEAM, T_TEAM
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import Blind, Contact, Death, Grenade, Shot, TRound
from src.layer2_round.tactical_map import SITES, TacticalMap

if TYPE_CHECKING:
    from src.pipeline import DemoBundle

NOT_FIREARM = {"hegrenade", "inferno", "molotov", "incgrenade", "flashbang", "smokegrenade", "decoy", "world",
               "planted_c4", "c4"}


def with_layer1(bundle: DemoBundle, params: dict | None = None) -> DemoBundle:
    """The bundle with layer 1's macrostate and microstate columns on its movement table, so every TRound built
    from it carries them (TRound.macro / .micro). About 30 s per demo (view rays are cached)."""
    from src.layer1_states.engine import compute_macrostates
    if "macrostate" in bundle.mv.columns:
        return bundle
    states, _ = compute_macrostates(bundle, params=params)
    keys = ["round", "steamid", "tick"]
    lanes = states[keys + ["macrostate", "microstate"]].drop_duplicates(keys)
    bundle.mv = bundle.mv.merge(lanes, on=keys, how="left")
    bundle.mv[["macrostate", "microstate"]] = bundle.mv[["macrostate", "microstate"]].fillna("NONE")
    return bundle


def rosters(bundle: DemoBundle) -> dict[str, frozenset[str]]:
    """The two teams by first-half side: {"starts_T": ..., "starts_CT": ...}. Each player goes to the
    team he played most first-half rounds for (a knife round or restart can shift round numbers);
    at most five per team, those with the most rounds."""
    mv = bundle.mv[(bundle.mv["round"] < config.HALFTIME_ROUND) & bundle.mv["team_num"].isin([T_TEAM, CT_TEAM])]
    per_player = mv.groupby([mv["steamid"].astype(str), "team_num"])["round"].nunique()
    best = (per_player.reset_index()
            .sort_values(["round", "steamid"], ascending=[False, True], kind="stable")
            .drop_duplicates("steamid"))
    out = {}
    for label, team in (("starts_T", T_TEAM), ("starts_CT", CT_TEAM)):
        rows = best[best["team_num"] == team].head(config.TEAM_SIZE)
        out[label] = frozenset(rows["steamid"])
    return out


def player_names(bundles: list[DemoBundle]) -> dict[str, str]:
    """steamid -> player name, when the parsed table carries names."""
    out: dict[str, str] = {}
    for b in bundles:
        if "name" in b.mv.columns:
            pairs = b.mv[["steamid", "name"]].drop_duplicates("steamid")
            out.update({str(s): str(n) for s, n in zip(pairs["steamid"], pairs["name"])})
    return out


def match_tags(stem: str) -> tuple:
    """The tags Aurelio gave this demo's match in config.MATCH_INFO_FILE ({"<demo stem>": ["tier1", "playoffs"]}),
    sorted; () without the file or the demo. A trigger by opponent or match type is an exception condition on them."""
    path = config.MATCH_INFO_FILE
    if not path.exists():
        return ()
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    return tuple(sorted(str(t) for t in info.get(stem, [])))


def team_ct_rounds(bundle: DemoBundle, roster: set[str], geo: Geometry, tag: str | None = None) -> list[TRound]:
    """Every round in which this roster plays CT, as the T side's round with the roster's tracks in `.ct`."""
    return _team_rounds(bundle, roster, geo, tag, CT_TEAM)


def team_t_rounds(bundle: DemoBundle, roster: set[str], geo: Geometry, tag: str | None = None) -> list[TRound]:
    """Every round of the bundle in which this roster plays T. tag prefixes the round keys (default:
    the demo's full path, so two demos with the same file name never share keys)."""
    return _team_rounds(bundle, roster, geo, tag, T_TEAM)


def _team_rounds(bundle: DemoBundle, roster: set[str], geo: Geometry, tag: str | None, team_num: int) -> list[TRound]:
    mv = bundle.mv.assign(steamid=bundle.mv["steamid"].astype(str))
    prefix = tag or str(bundle.demo_path)
    by_round = _events_by_round(bundle)
    knife = _knife_rounds(bundle.meta)
    out = []
    context = _score_context(bundle, mv, roster, knife)
    for rnd, rmv in mv.groupby("round", sort=True):
        if int(rnd) not in knife and len(set(rmv[rmv["team_num"] == team_num]["steamid"]) & set(roster)) >= config.TACTICS_ROSTER_MIN_OVERLAP:
            r = _round(bundle, int(rnd), rmv, f"{prefix}:{int(rnd) + 1}", geo, by_round.get(int(rnd), {}))
            r.score, r.streak = context.get(int(rnd), (None, 0))
            out.append(r)
    return out


def _score_context(bundle: DemoBundle, mv: pd.DataFrame, roster: set[str], knife: set[int]) -> dict[int, tuple[tuple[int, int], int]]:
    """Round -> (the roster's score before it as (theirs, the opponent's), its streak before it: +n won, -n lost in a
    row), over both sides: the roster's side in a round is the side most of its players are on."""
    meta = bundle.meta
    if meta is None or meta.empty or "winner_side" not in meta.columns:
        return {}
    winner = dict(zip(meta["round"].astype(int), meta["winner_side"]))
    us = them = streak = 0
    out = {}
    for rnd, rmv in mv[mv["steamid"].isin(roster)].groupby("round", sort=True):
        if int(rnd) in knife or int(rnd) not in winner:
            continue
        out[int(rnd)] = ((us, them), streak)
        side = "T" if (rmv["team_num"] == T_TEAM).mean() >= 0.5 else "CT"
        won = winner[int(rnd)] == side
        us, them = us + won, them + (not won)
        streak = (max(streak, 0) + 1) if won else (min(streak, 0) - 1)
    return out


def _knife_rounds(meta: pd.DataFrame | None) -> set[int]:
    """Rounds nobody carried a gun in. The timeline drops the knife round by its game counter; this is the
    fallback when the demo lacks the rules props."""
    if meta is None or meta.empty or "knife_round" not in meta.columns:
        return set()
    return {int(r) for r in meta.loc[meta["knife_round"].fillna(False).astype(bool), "round"]}


def _events_by_round(bundle: DemoBundle) -> dict[int, dict[str, list[dict]]]:
    out: dict[int, dict[str, list[dict]]] = {}
    for kind, records in bundle.events.items():
        for e in records:
            out.setdefault(int(e.get("round", -1)), {}).setdefault(kind, []).append(e)
    return out


def _round(bundle: DemoBundle, rnd: int, rmv: pd.DataFrame, key: str, geo: Geometry,
           events: dict[str, list[dict]]) -> TRound:
    """All T players of the round are kept (a stand-in's position and grenades still count)."""
    tmap = geo.tmap
    t_mv = rmv[rmv["team_num"] == T_TEAM]
    end_t = float(rmv["second_in_round"].max())
    times = np.arange(0.0, end_t + 1e-9, 1.0 / config.TACTICS_SAMPLE_HZ)
    r = TRound(key, [], times, {}, {}, end_t=end_t, won=_t_won(bundle, rnd))
    for p, pmv in t_mv.groupby("steamid", sort=True):
        if pmv["is_alive"].any():         # never alive this round: a coach, a bot slot or a disconnected player
            _add_player(r, p, pmv.sort_values("second_in_round"), geo)
    slot_of = _slot_map(rmv)
    _add_events(r, events, slot_of, tmap)
    _add_bomb(r, bundle, events.get("c4", []), slot_of, tmap)
    _add_round_classes(r, bundle.meta, rnd)
    r.ct = TRound(key, [], times, {}, {}, end_t=end_t)
    for p, pmv in rmv[rmv["team_num"] == CT_TEAM].groupby("steamid", sort=True):
        if pmv["is_alive"].any():
            _add_player(r.ct, p, pmv.sort_values("second_in_round"), geo)
    r.ct.first_contact = _first_contacts(events, slot_of, set(r.ct.players))
    return r


def _first_contacts(events: dict[str, list[dict]], slot_of: dict[str, str], players: set[str]) -> dict[str, float]:
    """Each player's first kill, death or enemy damage of the round (either way)."""
    out: dict[str, float] = {}
    records = events.get("kills", []) + [h for h in events.get("hurt", []) if h.get("enemy", True)]
    for e in records:
        for side in ("attacker", "victim"):
            p = slot_of.get(e.get(side, ""))
            if p in players:
                out[p] = min(out.get(p, float(e["t"])), float(e["t"]))
    return out


def _add_player(r: TRound, p: str, pmv: pd.DataFrame, geo: Geometry) -> None:
    tmap, times = geo.tmap, r.times
    ts = pmv["second_in_round"].to_numpy(dtype=float)
    xyz = pmv[["X", "Y", "Z"]].to_numpy(dtype=float)
    finite = np.isfinite(xyz).all(axis=1)
    regions8 = np.full(len(pmv), "Unknown", dtype=object)
    if finite.any():
        regions8[finite] = tmap.locate(xyz[finite, 0], xyz[finite, 1], xyz[finite, 2])
    idx = np.clip(np.searchsorted(ts, times, side="right") - 1, 0, len(pmv) - 1)
    connected = pmv["is_connected"].to_numpy() == 0 if "is_connected" in pmv else np.ones(len(pmv), dtype=bool)
    r.players.append(p)
    r.regions[p] = regions8[idx]
    r.alive[p] = pmv["is_alive"].to_numpy(dtype=bool)[idx]
    r.present[p] = (np.abs(ts[idx] - times) <= config.TACTICS_PRESENT_GAP_SEC) & connected[idx] & finite[idx]
    r.pos[p] = xyz[idx]
    r.navd[p] = {s: _smoothed_navd(geo, s, xyz, finite, regions8)[idx] for s in SITES}
    r.speed[p] = pmv["speed"].to_numpy(dtype=float)[idx] if "speed" in pmv else np.zeros(len(times))
    r.walking[p] = pmv["is_walking"].to_numpy(dtype=bool)[idx] if "is_walking" in pmv else np.zeros(len(times), bool)
    weapons = pmv["active_weapon_name"].map(config.WEAPON_SHORT) if "active_weapon_name" in pmv else None
    r.weapon[p] = weapons.to_numpy(dtype=object)[idx] if weapons is not None else np.full(len(times), None)
    for col, lane in (("macrostate", r.macro), ("microstate", r.micro)):       # layer 1, when with_layer1 ran
        if col in pmv:
            lane[p] = pmv[col].to_numpy(dtype=object)[idx]
    death = _death(pmv, tmap)
    if death is not None:
        r.deaths.append(Death(p, death[0], death[1]))
        r.deaths.sort(key=lambda d: d.t)


def _smoothed_navd(geo: Geometry, site: str, xyz: np.ndarray, finite: np.ndarray, regions: np.ndarray) -> np.ndarray:
    """Travel distance to the site at 8 Hz, running median over TACTICS_NAVD_SMOOTH_SEC (removes the
    remaining steps at nav-area borders before any difference is taken)."""
    d = np.full(len(xyz), np.nan)
    if finite.any():
        d[finite] = geo.navd(site, xyz[finite], regions[finite])
    win = max(1, int(round(config.TACTICS_NAVD_SMOOTH_SEC * config.SAMPLE_HZ)))
    return pd.Series(d).rolling(win, center=True, min_periods=1).median().to_numpy()


def _death(pmv: pd.DataFrame, tmap: TacticalMap) -> tuple[float, str] | None:
    """(time, region) of the first alive -> dead transition."""
    live = pmv["is_alive"].to_numpy(dtype=bool)
    falls = np.flatnonzero(live[:-1] & ~live[1:])
    if not len(falls):
        return None
    i = int(falls[0])
    t = float(pmv["second_in_round"].iloc[i + 1])
    return t, tmap.nearest(float(pmv["X"].iloc[i]), float(pmv["Y"].iloc[i]))


def _slot_map(rmv: pd.DataFrame) -> dict[str, str]:
    """slot -> steamid for THIS round (a slot names a different player in each half)."""
    if "slot" not in rmv.columns:
        return {}
    first = rmv.drop_duplicates("slot")
    return dict(zip(first["slot"].astype(str), first["steamid"].astype(str)))


# ── events ───────────────────────────────────────────────────────────────────

def _region_at(r: TRound, p: str, t: float) -> str:
    return str(r.regions[p][r.sample(t)]) if p in r.regions else "Unknown"


def _add_events(r: TRound, events: dict[str, list[dict]], slot_of: dict[str, str], tmap: TacticalMap) -> None:
    mine = set(r.players)
    for k in events.get("kills", []):
        a, v = slot_of.get(k.get("attacker", "")), slot_of.get(k.get("victim", ""))
        firearm = str(k.get("weapon", "")) not in NOT_FIREARM
        if a in mine and v not in mine:
            r.contacts.append(Contact(float(k["t"]), a, _region_at(r, a, k["t"]), "kill", firearm, v))
        if v in mine:
            r.contacts.append(Contact(float(k["t"]), v, _region_at(r, v, k["t"]), "death", firearm, a))
    for h in events.get("hurt", []):
        if not h.get("enemy", True):
            continue
        a, v = slot_of.get(h.get("attacker", "")), slot_of.get(h.get("victim", ""))
        firearm = str(h.get("weapon", "")) not in NOT_FIREARM
        for who, kind, enemy in ((a, "hurt_dealt", v), (v, "hurt_taken", a)):
            if who in mine:
                r.contacts.append(Contact(float(h["t"]), who, _region_at(r, who, h["t"]), kind, firearm,
                                          enemy, float(h.get("dmg", 0))))
    r.contacts.sort(key=lambda c: c.t)
    r.shots = [Shot(float(s["t"]), slot_of[s["slot"]], _region_at(r, slot_of[s["slot"]], s["t"]))
               for s in events.get("shots", []) if slot_of.get(s.get("slot", "")) in mine]
    _add_spotting(r, events.get("spotted", []), slot_of)
    _add_utility(r, events.get("utility", []), tmap)
    r.blinds = sorted((Blind(float(b["t"]), slot_of[b["attacker"]], slot_of[b["victim"]], float(b["dur"]))
                       for b in events.get("blind", [])
                       if slot_of.get(b.get("attacker") or "") in mine and slot_of.get(b.get("victim", "")) not in mine
                       and slot_of.get(b.get("victim", "")) is not None), key=lambda b: b.t)


def _add_spotting(r: TRound, records: list[dict], slot_of: dict[str, str]) -> None:
    """Living players only, both ways: who of ours a living CT saw, and which CTs we saw (AGENTS 1.9)."""
    mine = set(r.players)
    for s in records:
        target = slot_of.get(s.get("slot", ""))
        living = [slot_of.get(x) for x in s.get("alive", [])]
        span = (float(s["t0"]), float(s["t1"]))
        if target in mine and any(x not in mine for x in living if x):
            r.seen.setdefault(target, []).append(span)
        elif target not in mine:
            for x in living:
                if x in mine:
                    r.sees.setdefault(x, []).append(span)


def _add_utility(r: TRound, records: list[dict], tmap: TacticalMap) -> None:
    """Our grenades (thrower on this team; unattributed ones unless thrown by a CT), and CT grenades with
    where they landed (an "after CT molotov landed" candidate)."""
    mine = set(r.players)
    for u in records:
        if u.get("type") not in config.GAME_LIFE_SEC or u.get("world") is None:
            continue
        land = (float(u["world"][0]), float(u["world"][1]))
        thrower = u.get("thrower")
        if thrower in mine or (thrower is None and u.get("side") != "CT"):
            r.grenades.append(_grenade(u, thrower, land))
        elif u.get("side") == "CT" or (thrower is not None and thrower not in mine):
            r.ct_utility.append((float(u["t"]), u["type"], tmap.nearest(*land, _z(u["world"]))))
            r.ct_grenades.append(_grenade(u, thrower, land))
    r.grenades.sort(key=lambda g: g.throw_t)
    r.ct_grenades.sort(key=lambda g: g.throw_t)


def _grenade(u: dict, thrower: str | None, land: tuple[float, float]) -> Grenade:
    throw = u.get("throw") or {}
    spot = throw.get("world")
    return Grenade(u["type"], thrower, float(throw.get("t", u["t"])), (float(spot[0]), float(spot[1])) if spot else land,
                   float(u["t"]), land, spot is not None, u.get("t_end"), _z(spot) if spot else _z(u["world"]), _z(u["world"]))


def _z(world) -> float | None:
    """A world position's height, when it has one."""
    return float(world[2]) if world is not None and len(world) > 2 and world[2] is not None else None


def _add_bomb(r: TRound, bundle: DemoBundle, records: list[dict], slot_of: dict[str, str], tmap: TacticalMap) -> None:
    """Carrier per sample, dropped intervals with their region, and the plant (site from game units)."""
    carrier = np.full(len(r.times), "", dtype=object)
    for c in records:
        if c.get("type") == "carried" and slot_of.get(c.get("slot", "")) in r.players:
            carrier[(r.times >= c["t0"]) & (r.times <= c["t1"])] = slot_of[c["slot"]]
        elif c.get("type") == "dropped" and (c.get("x"), c.get("y")) != (0.0, 0.0):
            gx, gy = _to_game(bundle, float(c["x"]), float(c["y"]))
            r.drops.append((float(c["t0"]), float(c["t1"]), tmap.nearest(gx, gy)))
        elif c.get("type") == "planted" and r.plant is None:
            r.plant = (float(c["t0"]), _plant_site(c, bundle, tmap))
    r.carrier = carrier


def _plant_site(planted: dict, bundle: DemoBundle, tmap: TacticalMap) -> str | None:
    world = planted.get("world")
    if world:                                   # game units, exact (AGENTS.md 1.11)
        region = tmap.nearest(float(world[0]), float(world[1]), float(world[2]) if len(world) > 2 else None)
    elif (planted.get("x"), planted.get("y")) not in ((None, None), (0.0, 0.0)):
        region = tmap.nearest(*_to_game(bundle, float(planted["x"]), float(planted["y"])))
    else:
        return None
    site = tmap.site_of_region(region)
    if site is None:
        hops = {s: tmap.site_hops(region, s) for s in SITES}
        site = min(hops, key=hops.get)
    return site


def _to_game(bundle: DemoBundle, px: float, py: float) -> tuple[float, float]:
    """Inverse of pixel = origin + game * scale (radar pixels are drawing units, AGENTS.md 1.11)."""
    return (px - bundle.origin[0]) / bundle.sx, (py - bundle.origin[1]) / bundle.sy


def _add_round_classes(r: TRound, meta: pd.DataFrame, rnd: int) -> None:
    rows = meta.loc[meta["round"] == rnd] if meta is not None and not meta.empty else pd.DataFrame()
    if rows.empty:
        return
    row = rows.iloc[0]
    r.round_type_t = str(row.get("round_type_T", "full"))
    r.round_type_ct = str(row.get("round_type_CT", "full"))
    r.is_ot = bool(row.get("is_ot", False))
    r.half = int(row.get("half", 1))
    for side in ("t", "ct"):
        setattr(r, f"money_{side}", int(row.get(f"money_{side.upper()}", 0) or 0))
        setattr(r, f"equip_{side}", int(row.get(f"equip_{side.upper()}", 0) or 0))
        setattr(r, f"decision_{side}", str(row.get(f"decision_{side.upper()}", "") or ""))
    r.end_reason = str(row.get("end_reason", ""))


def _t_won(bundle: DemoBundle, rnd: int) -> bool | None:
    meta = bundle.meta
    if meta is None or meta.empty or "winner_side" not in meta.columns:
        return None
    rows = meta.loc[meta["round"] == rnd, "winner_side"]
    if rows.empty:
        return None
    winner = str(rows.iloc[0]).strip().upper()
    try:
        winner = str(int(float(winner)))       # 2 / 2.0 / "2"
    except ValueError:
        pass
    if winner in ("T", "TERRORIST", str(T_TEAM)):
        return True
    if winner in ("CT", "COUNTERTERRORIST", "COUNTER-TERRORIST", str(CT_TEAM)):
        return False
    return None
