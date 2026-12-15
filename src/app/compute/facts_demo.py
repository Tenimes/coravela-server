"""One demo's reads for the facts store (facts.py), each from the code that already makes it: the bundle (meta, kill
feed, utility, bomb, spotted-by), layer 1's lanes (with_layer1), layer 2's pushes (on the demo's cached area control),
the indicators' public facts per round (their per-demo cache), each player's kit and spending once the buy is done
(round_info's per-player buys, the viewer's kit reading), his grenades (per kind the most he held before the round's
first death, from the movement table's inventory, and the ones he threw), his damage to enemies (hurt records, capped
as ADR counts it) and the enemies his flashes blinded (blind records), and every player's region on the 8 Hz track
(the region editor's regions, game units: AGENTS 1.11) and his spot in radar pixels (drawing only: the chat's radar
card)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from src import config
from src.data.control import demo_control
from src.data.map_transform import coord_transform
from src.layer2_round.demo_rounds import _slot_map, player_names, with_layer1
from src.layer2_round.pushes import Push, round_pushes
from src.layer2_round.tactical_map import TacticalMap, load_tactical_map
from src.layer3_reads.indicators.extract import demo_indicators
from src.layer3_reads.playmatch.formation import area_names
from src.parsing.round_info import _player_buys
from src.pipeline import load_demo_bundle
from src.viewer.loadout import _kit

# Kill-feed weapons that are no gun, as the facts name them (the grenade kinds as the grenade rows name them).
_KILL_DETAIL = {"inferno": "molotov", "planted_c4": "bomb"}


@dataclass
class Track:
    """One player's round on the movement table (8 Hz): times, region per sample, alive, layer 1's macrostate and
    the spot in radar pixels (n x 2, NaN where the sample has no position; drawing only, AGENTS 1.11)."""
    ts: np.ndarray
    regions: np.ndarray
    alive: np.ndarray
    macro: np.ndarray
    px: np.ndarray | None = None


@dataclass
class Demo:
    path: Path
    stem: str
    bundle: object
    tmap: TacticalMap
    area_of: dict[str, str]
    names: dict[str, str]
    slots: dict[int, dict[str, str]] = field(default_factory=dict)          # round -> slot -> steamid
    tracks: dict[tuple[int, str], Track] = field(default_factory=dict)     # (round, steamid) -> his track
    meta: dict[int, dict] = field(default_factory=dict)                     # round -> the bundle's meta row
    public: dict[str, dict] = field(default_factory=dict)                   # round key -> the indicators' facts
    kits: dict[int, dict[str, dict]] = field(default_factory=dict)          # round -> slot -> kit
    buys: pd.DataFrame | None = None                                        # (round, side, steamid) -> spent, kept
    carried: dict[tuple[int, str], list[str]] = field(default_factory=dict)  # (round, steamid) -> grenades bought
    thrown: dict[tuple[int, str], list[str]] = field(default_factory=dict)   # (round, steamid) -> grenades thrown
    pushes: dict[int, list[Push]] = field(default_factory=dict)             # round -> layer 2's pushes
    damage: dict[tuple[int, str], int] = field(default_factory=dict)        # (round, steamid) -> damage to enemies
    flashed: dict[tuple[int, str], int] = field(default_factory=dict)       # (round, steamid) -> enemies he blinded

    def who(self, rnd: int, slot: str | None) -> str | None:
        return self.slots.get(rnd, {}).get(str(slot)) if slot else None

    def region(self, rnd: int, sid: str | None, t: float, living: bool = False) -> str | None:
        """His region at his last sample at or before t (his first sample when t is earlier); with `living`, None
        when he was dead at that sample."""
        tr = self.tracks.get((rnd, sid)) if sid else None
        if tr is None or not len(tr.ts):
            return None
        i = max(0, int(np.searchsorted(tr.ts, t, side="right")) - 1)
        if living and not tr.alive[i]:
            return None
        return str(tr.regions[i])

    def pixel(self, rnd: int, sid: str | None, t: float) -> list[float] | None:
        """His spot in radar pixels at his last sample at or before t, as `region` reads it (None without one)."""
        tr = self.tracks.get((rnd, sid)) if sid else None
        if tr is None or tr.px is None or not len(tr.ts):
            return None
        i = max(0, int(np.searchsorted(tr.ts, t, side="right")) - 1)
        x, y = tr.px[i]
        return [round(float(x), 1), round(float(y), 1)] if np.isfinite(x) and np.isfinite(y) else None

    def region_at(self, world) -> str | None:
        """The region of a point in game units (a grenade's or the bomb's `world`), its height read where floors stack."""
        if not world:
            return None
        z = np.array([float(world[2])]) if len(world) > 2 else None
        return str(self.tmap.locate(np.array([float(world[0])]), np.array([float(world[1])]), z)[0])

    def place(self, region: str | None) -> tuple[str | None, str | None]:
        """(area, group) of a region; (None, None) outside the editor's regions."""
        if region is None or region not in self.tmap.index:
            return None, None
        return self.area_of.get(region), self.tmap.group_of(region)


def load(path: Path, regulars: set[str]) -> Demo:
    """Every read of one demo (module doc); the indicators' cache is the job's (keyed by the regulars)."""
    bundle = with_layer1(load_demo_bundle(path))
    tmap = load_tactical_map(bundle.map_name)
    d = Demo(path, path.stem, bundle, tmap, area_names(tmap), player_names([bundle]))
    mv = bundle.mv.assign(steamid=bundle.mv["steamid"].astype(str))
    d.meta = {int(r["round"]): r for r in bundle.meta.to_dict("records")}
    d.slots = {int(rnd): _slot_map(rmv) for rnd, rmv in mv.groupby("round", sort=True)}
    d.tracks = _tracks(mv, tmap, coord_transform(bundle.map_name))
    ind = demo_indicators(path, regulars)
    d.public = {rec["key"]: rec["facts"] for side in ("T", "CT") for rec in ind[side]}
    d.kits = _kits(mv, d.slots)
    d.carried = _carried(mv, bundle.kills)
    d.thrown = _thrown(d, bundle.utils + list(bundle.events.get("fizzled", [])))
    d.buys = _player_buys(mv, bundle.meta)
    d.pushes = {rnd: round_pushes(bundle, rc) for rnd, rc in demo_control(bundle).items()}
    d.damage = _damage(d, bundle.events.get("hurt", []), mv)
    d.flashed = _flashed(d, bundle.events.get("blind", []))
    return d


def _damage(d: Demo, hurt: list[dict], mv: pd.DataFrame) -> dict[tuple[int, str], int]:
    """(round, steamid) -> the health damage he dealt to enemies (src/events/hurt.py's `enemy` hits), each hit capped
    at the health the victim had left, as the game's scoreboard counts ADR: the event's damage can exceed it (an AWP
    body shot on a 30 hp player). The health left starts at the victim's first sample of the round and falls with
    every hit he takes, an enemy's or not (a fall, a teammate, the bomb)."""
    first = mv.sort_values("second_in_round").groupby(["round", "steamid"], sort=False)["health"].first()
    start = {(int(rnd), str(sid)): float(hp) for (rnd, sid), hp in pd.to_numeric(first, errors="coerce").items()
             if hp == hp}
    left: dict[tuple[int, str], float] = {}
    out: dict[tuple[int, str], int] = {}
    for h in sorted(hurt, key=lambda h: (int(h["round"]), float(h["t"]))):
        rnd = int(h["round"])
        v = d.who(rnd, h.get("victim"))
        if v is None:
            continue
        hp = left.setdefault((rnd, v), start.get((rnd, v), np.inf))
        took = min(float(h["dmg"]), max(hp, 0.0))
        left[(rnd, v)] = hp - took
        a = d.who(rnd, h.get("attacker")) if h.get("enemy") else None
        if a is not None:
            out[(rnd, a)] = out.get((rnd, a), 0) + int(took)
    return out


def _flashed(d: Demo, blinds: list[dict]) -> dict[tuple[int, str], int]:
    """(round, steamid) -> the enemies his flashes blinded, one per blinded enemy per flash (src/events/blind.py: its
    records are already BLIND_MIN_SEC or longer; `enemy`: thrower and victim on opposite sides). Not layer 2's
    TRound.blinds (the Roles tab's): demo_rounds fills it on the T lane only, so the CTs' flashes would count zero."""
    out: dict[tuple[int, str], int] = {}
    for b in blinds:
        rnd = int(b["round"])
        a = d.who(rnd, b.get("attacker")) if b.get("enemy") else None
        if a is not None:
            out[(rnd, a)] = out.get((rnd, a), 0) + 1
    return out


def _tracks(mv: pd.DataFrame, tmap: TacticalMap, transform: tuple) -> dict[tuple[int, str], Track]:
    (ox, oy), sx, sy = transform
    out = {}
    for (rnd, sid), rows in mv.groupby(["round", "steamid"], sort=False):
        rows = rows.sort_values("second_in_round")
        xyz = rows[["X", "Y", "Z"]].to_numpy(dtype=float)
        ok = np.isfinite(xyz).all(axis=1)
        regions = np.full(len(rows), None, dtype=object)
        if ok.any():
            regions[ok] = tmap.locate(xyz[ok, 0], xyz[ok, 1], xyz[ok, 2])
        macro = rows["macrostate"].to_numpy(dtype=object) if "macrostate" in rows else np.full(len(rows), "NONE")
        px = np.stack([ox + xyz[:, 0] * sx, oy + xyz[:, 1] * sy], axis=1)
        out[(int(rnd), str(sid))] = Track(rows["second_in_round"].to_numpy(dtype=float), regions,
                                          rows["is_alive"].to_numpy(dtype=bool), macro, px)
    return out


def _kits(mv: pd.DataFrame, slots: dict[int, dict[str, str]]) -> dict[int, dict[str, dict]]:
    """round -> slot -> kit (gun, pistol, nades) with armour, helmet and kit, read at the first sample from
    ECON_KIT_SEC after freeze end: the moment round_info reads each player's buy."""
    rows = mv[mv["second_in_round"] >= config.ECON_KIT_SEC].sort_values("second_in_round")
    props = [c for c in ("inventory", "armor_value", "has_helmet", "has_defuser") if c in rows.columns]
    first = rows.groupby(["round", "steamid"], sort=False)[props].first()
    slot_of = {(rnd, sid): slot for rnd, m in slots.items() for slot, sid in m.items()}
    out: dict[int, dict[str, dict]] = {}
    for (rnd, sid), r in first.iterrows():
        slot = slot_of.get((int(rnd), str(sid)))
        if slot is None:
            continue
        armor = bool(pd.to_numeric(r.get("armor_value"), errors="coerce") > 0)
        items = [w for w in str(r.get("inventory") or "").split("|") if w]
        out.setdefault(int(rnd), {})[slot] = {**_kit(items), "armor": armor,
                                              "helmet": armor and bool(r.get("has_helmet", False)),
                                              "kit": bool(r.get("has_defuser", False))}
    return out


def _nade_counts(inventory) -> dict[str, int]:
    """An inventory string's grenades: utility kind -> how many."""
    out: dict[str, int] = {}
    for w in str(inventory or "").split("|"):
        if w in config.GRENADE_HELD_KIND:
            out[config.GRENADE_HELD_KIND[w]] = out.get(config.GRENADE_HELD_KIND[w], 0) + 1
    return out


def _held_rows(mv: pd.DataFrame, kills: list[dict]) -> pd.DataFrame:
    """One row per (round, steamid, sample, grenade kind) he held while alive before the round's first death, with
    the count: the samples _carried reads."""
    first: dict[int, float] = {}
    for k in kills:
        rnd = int(k.get("round", -1))
        first[rnd] = min(first.get(rnd, np.inf), float(k["t"]))
    cut = mv["round"].map(first).fillna(np.inf)
    rows = mv.loc[mv["is_alive"].astype(bool) & (mv["second_in_round"] < cut),
                  ["round", "steamid", "second_in_round", "inventory"]]
    counts = {v: list(_nade_counts(v).items()) for v in rows["inventory"].unique()}
    rows = rows.assign(nade=rows["inventory"].map(counts)).explode("nade").dropna(subset=["nade"])
    return rows.assign(kind=rows["nade"].str[0], n=rows["nade"].str[1].astype(int))


def _carried(mv: pd.DataFrame, kills: list[dict]) -> dict[tuple[int, str], list[str]]:
    """(round, steamid) -> his grenades once the buy was done: per kind, the most of it he held at any sample while
    alive before the round's first death, capped at CS2's carry limit of that kind (a grenade just handed to a
    teammate can stay listed a moment, so two smokes read once count as one). Kinds are read separately because
    one moment can miss a kind: a smoke thrown before the molotov was bought. Over the total limit (a kind thrown,
    then another bought in its place), the kinds he held latest are kept, a flash pair cut to what fits. Before
    anyone dies nobody can pick a grenade up off the floor, so this is his buy with what a teammate dropped him (a
    grenade handed on counts for both); one thrown and bought again counts once. Every sample is read: the one at
    ECON_KIT_SEC misses grenades bought later in the buy time."""
    rows = _held_rows(mv, kills)
    peak = rows.groupby(["round", "steamid", "kind"], sort=False).agg(n=("n", "max"), last=("second_in_round", "max"))
    out: dict[tuple[int, str], list[str]] = {}
    for (rnd, sid), g in peak.reset_index().groupby(["round", "steamid"], sort=False):
        room, kept = config.GAME_GRENADE_CARRY_TOTAL, []
        for kind, n in zip(*g.sort_values("last", ascending=False)[["kind", "n"]].to_numpy().T):
            take = min(int(n), config.GAME_GRENADE_CARRY.get(kind, int(n)), room)
            kept += [kind] * take
            room -= take
        out[(int(rnd), str(sid))] = sorted(kept)
    return out


def _thrown(d: Demo, utils: list[dict]) -> dict[tuple[int, str], list[str]]:
    """(round, steamid) -> the kinds of every grenade he threw, by the throw's time (went off or fizzled; thrower as
    the grenade rows name him: the record's thrower, else his slot). A fizzled record has only its throw's time."""
    out: dict[tuple[int, str], list[tuple[float, str]]] = {}
    for u in utils:
        if u.get("type") not in config.GRENADE_HELD_KIND.values():
            continue
        rnd = int(u.get("round", -1))
        p = u.get("thrower") if u.get("thrower") in d.slots.get(rnd, {}).values() else d.who(rnd, u.get("slot"))
        if p is not None:
            t = (u.get("throw") or {}).get("t", u.get("t0", u.get("t")))
            out.setdefault((rnd, str(p)), []).append((np.inf if t is None else float(t), u["type"]))
    return {k: [kind for _, kind in sorted(v)] for k, v in out.items()}


def kill_weapon(name: str) -> str:
    """A kill feed's weapon (the game's own name, "ak47", "usp_silencer", or an already short one) as the inventory's
    short name (AK, USP), through the icon file both share (config.WEAPON_ICON_FILE); unknown names unchanged."""
    if name in config.WEAPON_ICON_FILE:
        icon = config.WEAPON_ICON_FILE[name]
    else:
        icon = name
    return next((short for short, f in config.WEAPON_ICON_FILE.items() if f == icon), name)


def kill_detail(name: str) -> str:
    """A kill's weapon as the facts name it: a gun by its short name (AK, AWP, USP), a grenade by the grenade rows'
    kind (he, molotov: an incendiary's or molotov's fire), any knife as knife, the bomb as bomb."""
    short = kill_weapon(name)
    if short in config.GRENADE_HELD_KIND:
        return config.GRENADE_HELD_KIND[short]
    if short.lower().startswith("knife") or short.lower().startswith("bayonet"):
        return "knife"
    return _KILL_DETAIL.get(short, short)
