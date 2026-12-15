"""Enhanced 2D replay generator for macrostate testing.

CLI: python -m src.replay.builder <demo.dem> [--rounds 5,6] [--out-dir output] [--layers all] [--extra spans.json]

Generates a self-contained HTML file with interactive radar replay showing
player weapons, stance, macrostate labels, and state transition logs.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd

from src import config, theme
from src.pipeline import load_demo_bundle, DemoBundle, coord_transform as _coord_transform
from src.data.control import RoundControl, demo_control
from src.layer2_round.fog import RoundFog, demo_fog, with_scouting
from src.layer2_round.side_map import SideMap, side_maps, with_habits
from src.layer2_round.control_story import changes, key_areas
from src.replay.tactics_feed import demo_feed
from src.layer2_round.labels import CHOICES as LABEL_CHOICES, FIELDS as LABEL_FIELDS
from src.layer1_states.engine import compute_macrostates
from src.layer1_states import prepared_data
from src.data.site_geometry import representative_point
from src.data.subregions import SubRegionMap, load_subregion_map
from src.data.visibility import vis_grid
from src.replay._template import TEMPLATE
from src.replay.layers import LAYER_NAMES, load_extra, parse_layers, round_extra


RADAR_PX = 1024  # awpy radar image size
RADAR_DIR = Path(__file__).parent  # radar.js / radar.css: the renderer the viewer shares


def radar_pixel(transform: tuple, x: float, y: float) -> list[float]:
    """Game units -> radar pixels, `transform` = (origin, sx, sy) from coord_transform (AGENTS 1.11)."""
    (ox, oy), sx, sy = transform
    return [round(ox + x * sx, 1), round(oy + y * sy, 1)]


def page_json(payload: dict) -> str:
    """The payload as JSON that is safe inside a <script> block: every "<" is escaped, so no text from the demo
    (player or region names) can close the block or open an HTML comment in it."""
    return json.dumps(payload, separators=(",", ":")).replace("<", "\\u003c")


def radar_data_uri(map_name: str) -> str:
    """Base64-encode the radar PNG for embedding in HTML."""
    from awpy.data import MAPS_DIR

    img_path = MAPS_DIR / f"{map_name}.png"
    if not img_path.exists():
        raise FileNotFoundError(f"Radar image not found: {img_path}")
    data = img_path.read_bytes()
    b64 = base64.b64encode(data).decode("ascii")
    return f"data:image/png;base64,{b64}"


# ─────────────────────────── weapon list builder ───────────────────────────

def _build_weapon_list(mv: pd.DataFrame) -> list[str]:
    """Build ordered unique weapon short-name list from the mv data."""
    raw_weapons = mv["active_weapon_name"].dropna().unique().tolist()
    wep_set = set()
    for w in raw_weapons:
        short = config.WEAPON_SHORT.get(str(w), str(w).replace("weapon_", "").capitalize())
        wep_set.add(short)

    # Fixed ordering: always include common weapons first
    base = ["?", "Knife", "Glock", "USP", "P2000", "P250", "Five7", "Tec9",
            "CZ75", "Deagle", "R8", "Duals",
            "MAC10", "MP9", "MP7", "MP5", "UMP", "P90", "Bizon",
            "FAMAS", "Galil", "M4A4", "M4A1S", "AK", "AUG", "SG",
            "Scout", "AWP", "SCAR", "G3SG1",
            "Nova", "XM", "Sawed", "MAG7", "M249", "Negev",
            "HE", "Flash", "Smoke", "Inc", "Molotov", "Decoy",
            "Zeus", "C4"]
    # Add any extras not in base
    for w in sorted(wep_set):
        if w not in base:
            base.append(w)
    return base


def _weapon_index(wep_name: str | None, wep_list: list[str]) -> int:
    """Get index of weapon short name in wep_list."""
    if not wep_name or pd.isna(wep_name):
        return 0  # "?"
    short = config.WEAPON_SHORT.get(str(wep_name), str(wep_name))
    try:
        return wep_list.index(short)
    except ValueError:
        return 0


# ─────────────────────────── zone list builder ─────────────────────────────

def _build_zone_list(rmv: pd.DataFrame) -> list[str]:
    """Zone lookup for one round's rows."""
    return ["?"] + sorted(rmv["display"].dropna().unique().tolist())


def _build_subregion_list(rmv: pd.DataFrame) -> list[str]:
    """Subregion lookup for one round's rows."""
    if "subregion" not in rmv.columns:
        return ["Unknown"]
    return ["Unknown"] + sorted(rmv["subregion"].dropna().unique().tolist())


def _zone_index(display: str | None, zone_list: list[str]) -> int:
    if not display or pd.isna(display):
        return 0
    try:
        return zone_list.index(display)
    except ValueError:
        return 0


# ─────────────────────────── build round data ──────────────────────────────

def _build_track(slot, g: pd.DataFrame, zone_list: list[str], subregion_list: list[str], wep_list: list[str],
                 origin: tuple[float, float], sx: float, sy: float, loadouts: dict[str, int]) -> dict:
    """One player's per-sample arrays for the template (rows already sorted by time)."""
    n = len(g)

    def col(name: str, dtype, default):
        return g[name].to_numpy(dtype=dtype) if name in g.columns else default

    px = origin[0] + g["X"].to_numpy(dtype=float) * sx
    py = origin[1] + g["Y"].to_numpy(dtype=float) * sy
    health = col("health", float, np.full(n, 100.0))
    yaw = col("yaw", float, np.zeros(n))
    speed = col("speed", float, np.zeros(n))
    ducking = col("ducking", bool, np.zeros(n, dtype=bool))
    walking = col("is_walking", bool, np.zeros(n, dtype=bool))
    spotted = col("spotted", bool, np.zeros(n, dtype=bool))
    jumping = col("is_jumping", bool, np.zeros(n, dtype=bool))
    states = g["macrostate"] if "macrostate" in g.columns else ["NONE"] * n     # layer 1 not built (--layers)
    track = {
        "slot": str(slot),
        "name": str(g["name"].iloc[0]) if "name" in g.columns else str(slot),
        "side": str(g["side"].iloc[0]),
        "t": [round(float(v), 3) for v in g["second_in_round"]],
        "x": [round(float(v), 1) for v in px],
        "y": [round(float(v), 1) for v in py],
        "a": [int(bool(v)) for v in g["is_alive"]],
        "h": [int(max(0, min(100, v))) for v in health],
        "yaw": [round(float(v), 1) for v in yaw],
        "spd": [int(round(v)) for v in speed],
        "wep": [_weapon_index(w, wep_list) for w in g["active_weapon_name"]],
        "duck": [int(v) for v in ducking],
        "walk": [int(v) for v in walking],
        "spot": [int(v) for v in spotted],
        "jump": [int(v) for v in jumping],
        "zn": [_zone_index(d, zone_list) for d in g["display"]],
        "sr": [_zone_index(sr, subregion_list) for sr in g.get("subregion", ["Unknown"] * n)],
        "st": [config.STATE_LIST.index(s) if s in config.STATE_LIST else 0 for s in states],
    }
    if "microstate" in g.columns:   # second lane, its own index space (config.MICROSTATE_LIST)
        track["ms"] = [config.MICROSTATE_LIST.index(s) if s in config.MICROSTATE_LIST else 0 for s in g["microstate"]]
    if "inventory" in g.columns:
        track.update(equipment_runs(g, loadouts))
    return track


# Team-list order of a player's items: guns first, then pistol, grenades, zeus, the bomb.
_LOADOUT_ORDER = ("rifle", "sniper", "smg", "shotgun", "mg", "pistol", "grenade", "zeus", "c4", "other")


def _loadout(inventory: str) -> str:
    """The inventory text in team-list order (same grenades side by side)."""
    def rank(w: str) -> tuple[int, str]:
        kind = config.WEAPON_KIND.get(w, "other")
        return (_LOADOUT_ORDER.index(kind) if kind in _LOADOUT_ORDER else len(_LOADOUT_ORDER), w)
    return "|".join(sorted((w for w in inventory.split("|") if w), key=rank))


def equipment_runs(g: pd.DataFrame, loadouts: dict[str, int]) -> dict:
    """Armour, helmet, kit, money and items as runs (they change a few times a round). `loadouts` maps each
    distinct item list to its index in the round's "loadouts" and grows as new ones appear."""
    def ints(name: str) -> np.ndarray:
        return g[name].fillna(0).to_numpy(dtype=np.int64) if name in g.columns else np.zeros(len(g), dtype=np.int64)
    items = np.array([loadouts.setdefault(_loadout(str(v)), len(loadouts)) for v in g["inventory"].fillna("")])
    return {"arm": _runs(ints("armor_value")), "helm": _runs(ints("has_helmet")), "kit": _runs(ints("has_defuser")),
            "cash": _runs(ints("balance")), "inv": _runs(items)}


def _build_round(rnd: int, rmv: pd.DataFrame, meta_row: pd.Series,
                 logs: list[dict], wep_list: list[str],
                 utils: list[dict], c4: list[dict],
                 origin: tuple[float, float], sx: float, sy: float,
                 kills: list[dict] | None = None,
                 shots: list[dict] | None = None) -> dict:
    """Build JSON-serializable round data for the template; `rmv` holds only this round's rows."""
    zone_list = _build_zone_list(rmv)
    subregion_list = _build_subregion_list(rmv)
    loadouts: dict[str, int] = {}
    tracks = [_build_track(slot, g.sort_values("second_in_round"), zone_list, subregion_list, wep_list, origin, sx, sy,
                           loadouts)
              for slot, g in rmv.groupby("slot", sort=False) if not g.empty]
    events = [{"t": 0.0, "text": f"Round {rnd} start — Winner: {meta_row.get('winner_side', '?')}", "side": ""}]
    return {
        "round": rnd,
        "t0": 0.0,
        "t1": round(float((meta_row["end_tick"] - meta_row["start_tick"]) / config.TICKS_PER_SEC), 3),
        "tracks": tracks,
        "events": events,
        "logs": [l for l in logs if l.get("round") == rnd],
        "utils": [u for u in utils if u.get("round") == rnd],
        "c4": [c for c in c4 if c.get("round") == rnd],
        "kills": [k for k in (kills or []) if k.get("round") == rnd],
        "shots": [[s["t"], s["slot"]] for s in (shots or []) if s["round"] == rnd],   # [t, shooter] for the tracers
        "zones": zone_list,
        "subregions": subregion_list,
        "loadouts": [k.split("|") if k else [] for k in loadouts],   # a track's "inv" runs index this list
        "teams": {s: str(meta_row.get(f"team_{s}", "") or "") for s in ("T", "CT")},
        "score": {s: int(meta_row.get(f"score_{s}", 0) or 0) for s in ("T", "CT")},   # before the round
        "winner": str(meta_row.get("winner_side", "") or ""),
    }


# ─────────────────────────── HTML generation ───────────────────────────────

def _resolve_inputs(demo_path, mv, meta, map_name, utils, c4_data, kills):
    """Accept a DemoBundle or a path plus explicit frames; returns (stem, map, meta, mv, utils, c4, kills)."""
    if hasattr(demo_path, "mv"):
        bundle = demo_path
        return (bundle.demo_path.stem, map_name or bundle.map_name,
                meta if meta is not None else bundle.meta, mv if mv is not None else bundle.mv,
                utils if utils is not None else bundle.utils, c4_data if c4_data is not None else bundle.c4,
                kills if kills is not None else bundle.kills)
    if map_name is None:
        raise ValueError("map_name required when passing Path instead of DemoBundle")
    if meta is None or mv is None:
        raise ValueError("meta and mv required when passing Path instead of DemoBundle")
    return Path(demo_path).stem, map_name, meta, mv, utils, c4_data, kills


def _site_pixels(origin: tuple[float, float], sx: float, sy: float, sr_map) -> tuple[list | None, list | None]:
    """Radar-pixel positions of bombsites A and B (None when the map has no site data)."""
    def pixel(key: str, fixed):
        site = fixed or (sr_map.get_centroid(sr_map.anchor_name(key)) if sr_map else None)
        return radar_pixel((origin, sx, sy), site[0], site[1]) if site else None
    return (pixel("A", prepared_data.A_SITE_POS), pixel("B", prepared_data.B_SITE_POS))


def _macro_zones(map_name: str) -> dict:
    zfile = Path("database/region_to_zone.json")
    return json.loads(zfile.read_text(encoding="utf-8")).get(map_name, {}) if zfile.exists() else {}


def page_rounds(mv: pd.DataFrame, meta: pd.DataFrame) -> list[int]:
    """The rounds a page shows: in both the movement table and the round table."""
    return sorted({int(r) for r in mv["round"].unique()} & {int(r) for r in meta["round"]})


class LayerSource:
    """The heavy layers of one demo (area control, fog, side maps, Tactics), each computed on first use and kept, so
    the static builder only builds what --layers asks for and the live server builds a layer when the page first
    asks for it (GET /layer). Area control and the fog are also cached per demo on disk (their own modules)."""

    def __init__(self, bundle: DemoBundle, scout: list[DemoBundle] | tuple = (), team_demos: list[Path] | tuple = (),
                 tactics: dict[int, dict] | None = None):
        self.bundle, self.scout, self.team_demos = bundle, list(scout), list(team_demos)
        self.map_name = bundle.map_name
        self.sr_map = load_subregion_map(self.map_name)
        self.transform = _coord_transform(self.map_name)
        self._made: dict[str, object] = {} if tactics is None else {"tactics_feed": tactics}
        self._lock = threading.RLock()     # the server's request threads share one source

    def _get(self, key: str, make):
        with self._lock:
            if key not in self._made:
                self._made[key] = make()
            return self._made[key]

    def control(self) -> dict:
        return self._get("control", lambda: demo_control(self.bundle))

    def fog(self) -> dict:
        def make():
            fog = demo_fog(self.bundle) if self.control() else {}
            if fog and self.scout:
                with_scouting(self.bundle, fog, self.scout)   # a second belief; the fog layers and side maps keep the fog
            return fog
        return self._get("fog", make)

    def sides(self) -> dict:
        def make():
            fog = self.fog()
            sides = side_maps(self.control(), fog, self.map_name, keep_fog=True) if fog else {}
            with_habits(list(sides.values()), self.map_name)   # surprises against the fog and this demo's other rounds
            return sides
        return self._get("sides", make)

    def tactics(self) -> dict[int, dict]:
        return self._get("tactics_feed", lambda: demo_tactics(self.bundle.demo_path, self.team_demos))

    def layer(self, name: str, rounds: list[int]) -> dict:
        """{"rounds": {round: {page key: value}}, "data": {page key: value}}: one layer's part of the page."""
        return self._get(f"page:{name}:{rounds}", lambda: self._page_part(name, rounds))

    def _page_part(self, name: str, rounds: list[int]) -> dict:
        sr, rounds_out, data = self.sr_map, {}, {}
        if name == "control":
            control = self.control()
            for rnd in rounds:
                part = round_control(control.get(rnd), sr)
                if part:
                    part["moves"] = changes(self.bundle, control[rnd], key_areas(self.map_name))
                rounds_out[rnd] = {"control": part}
            if control:
                data = {"control_area": _control_area(self.map_name, sr),
                        "control_key": _control_key_areas(self.map_name, sr)}
        elif name == "fog":
            fog = self.fog()
            rounds_out = {rnd: {"fog": fog_layers(fog.get(rnd), sr)} for rnd in rounds}
        elif name == "sidemap":
            sides = self.sides()
            rounds_out = {rnd: {"sidemap": _round_side_map(sides[rnd][0] if rnd in sides else None, sr)}
                          for rnd in rounds}
        elif name == "tactics":
            feed, mv = self.tactics(), self.bundle.mv
            frames = {int(r): df for r, df in mv[mv["round"].isin(rounds)].groupby("round", sort=False)}
            rounds_out = {rnd: {"tactics": _round_tactics(feed.get(rnd), frames[rnd], self.transform)}
                          for rnd in rounds if rnd in frames}
        else:
            raise ValueError(f"no such layer: {name}")
        return {"rounds": rounds_out, "data": data}


def build_replay_html(demo_path: Path | DemoBundle,
                      mv: pd.DataFrame | None = None,
                      meta: pd.DataFrame | None = None,
                      logs: list[dict] | None = None,
                      map_name: str | None = None,
                      utils: list[dict] | None = None,
                      c4_data: list[dict] | None = None,
                      kills: list[dict] | None = None,
                      saved_params: dict | None = None,
                      progress_cb=None,
                      tactics: dict[int, dict] | None = None,
                      scout: list[DemoBundle] | None = None,
                      layers: frozenset[str] | set[str] | None = None,
                      extra: list[dict] | None = None,
                      source: LayerSource | None = None,
                      lazy: bool = False) -> str:
    """Generate self-contained HTML replay. `tactics`: src.replay.tactics_feed.demo_feed output (layer 2), optional.
    `scout`: other demos of the map, for the scouted fog layers (fog.with_scouting), optional.
    `layers`: the heavy layers to build (src/replay/layers.py; None = all of them), read from `source` (made here
    from the bundle when not given). `extra`: layers.load_extra output, marked on the seek bar. `lazy`: the page may
    ask the live server for a layer it was built without (GET /layer)."""
    demo_stem, map_name, meta, mv, utils, c4_data, kills = _resolve_inputs(
        demo_path, mv, meta, map_name, utils, c4_data, kills)
    logs, utils, c4_data, kills, extra = logs or [], utils or [], c4_data or [], kills or [], extra or []
    layers = frozenset(LAYER_NAMES if layers is None else layers)
    origin, sx, sy = _coord_transform(map_name)
    wep_list = _build_weapon_list(mv)
    events = getattr(demo_path, "events", {})    # shots exist only when a DemoBundle was passed
    shots = events.get("shots", [])
    sr_map = load_subregion_map(map_name)
    # the heavy layers need the whole bundle (utility, flashes); a bare path plus frames gets none of them
    if source is None and isinstance(demo_path, DemoBundle):
        source = LayerSource(demo_path, scout=scout or [], tactics=tactics)
    heavy = sorted(layers - {"macro"}) if source is not None else []

    meta_by_round = {int(r["round"]): r for _, r in meta.iterrows()}
    frames = {int(rnd): df for rnd, df in mv.groupby("round", sort=False)}     # grouped once, not per round
    rounds_present = page_rounds(mv, meta)
    built = {name: source.layer(name, rounds_present) for name in heavy}
    rounds_data = []
    for idx, rnd in enumerate(rounds_present):
        if progress_cb:
            progress_cb(idx + 1, len(rounds_present))
        rounds_data.append(_build_round(rnd, frames[rnd], meta_by_round[rnd], logs, wep_list,
                                        utils, c4_data, origin, sx, sy, kills, shots))
        for part in built.values():
            rounds_data[-1].update(part["rounds"].get(rnd, {}))
        rounds_data[-1]["extra"] = round_extra(extra, rnd, demo_stem)

    payload = {
        **_map_payload(demo_stem, map_name, (origin, sx, sy), sr_map),
        "rounds": rounds_data,
        # what this page carries ("radar" always) and, from the live server, what it can still ask for
        "built": ["radar", *sorted(layers & {"macro"}), *heavy],
        "lazy": sorted(set(LAYER_NAMES) - {"macro"} - set(heavy)) if lazy else [],
        "extra": [{"name": f["name"], "color": f.get("color")} for f in extra],
    }
    for part in built.values():
        payload.update(part["data"])
    replacements = _placeholders(demo_stem, map_name, payload, wep_list, saved_params, kills)
    # one pass: text already inserted (player names in DATA_JSON) is never searched for placeholders again
    pattern = re.compile("|".join(re.escape(k) for k in replacements))
    return pattern.sub(lambda m: replacements[m.group(0)], TEMPLATE)


def _map_payload(demo_stem: str, map_name: str, transform: tuple, sr_map) -> dict:
    """The page's map-wide data (the Control layer adds control_area / control_key when it is built)."""
    origin, sx, sy = transform
    a_site_px, b_site_px = _site_pixels(origin, sx, sy, sr_map)
    return {
        "demo": demo_stem,
        "map": map_name,
        "sx": abs(sx),
        "usx": sx,           # signed scale for cursor world-coordinate readout
        "usy": sy,
        "ox": origin[0],
        "oy": origin[1],
        "a_site": a_site_px,
        "b_site": b_site_px,
        "subregion_affinity": {r.name: r.affinity for r in sr_map.all_regions} if sr_map else {},
        "regions": region_shapes(sr_map, origin, sx, sy),
        "control_area": [],
        "control_key": [],
    }


def _placeholders(demo_stem: str, map_name: str, payload: dict, wep_list: list[str],
                  saved_params: dict | None, kills: list[dict]) -> dict[str, str]:
    """Template placeholder -> its text."""
    return {
        "{{DEMO}}": demo_stem,
        "{{MAP}}": map_name,
        "{{THEME}}": theme.css(),
        "{{LOGO}}": theme.logo_svg(),
        "{{RADAR_SRC}}": radar_data_uri(map_name),
        "{{RADAR_PX}}": str(RADAR_PX),
        "{{DATA_JSON}}": page_json(payload),
        "{{STATE_LIST_JSON}}": json.dumps(config.STATE_LIST),
        # Colours and codes of BOTH lanes share one lookup in the page (names are unique across lanes), so the
        # Debug panel, Parameters tabs and log colouring resolve a microstate exactly like a macrostate.
        "{{STATE_COLORS_JSON}}": json.dumps({**config.STATE_COLORS, **config.MICROSTATE_COLORS}),
        "{{STATE_SHORT_JSON}}": json.dumps({**config.STATE_SHORT, **config.MICROSTATE_SHORT}),
        "{{MICROSTATE_LIST_JSON}}": json.dumps(config.MICROSTATE_LIST),
        "{{WEP_LIST_JSON}}": json.dumps(wep_list),
        "{{WEP_KIND_JSON}}": json.dumps({w: config.WEAPON_KIND.get(w, "other") for w in wep_list}),
        "{{WEP_ICONS_JSON}}": json.dumps(weapon_icons(wep_list)),
        "{{KILL_ICONS_JSON}}": json.dumps(kill_icons(kills)),
        "{{GEAR_ICONS_JSON}}": json.dumps(icon_map(config.GEAR_ICON_FILE)),
        "{{UTIL_ICONS_JSON}}": json.dumps(icon_map(config.UTIL_ICON_FILE)),
        "{{MACRO_ZONES_JSON}}": json.dumps(_macro_zones(map_name), separators=(",", ":")),
        "{{SAVED_PARAMS_JSON}}": json.dumps(saved_params or {}),
        "{{PARAM_UI_JSON}}": json.dumps(config.param_ui_specs()),
        "{{PARAM_GROUPS_JSON}}": json.dumps(config.PARAM_GROUPS),
        "{{SAMPLE_HZ}}": str(config.SAMPLE_HZ),
        "{{ROUND_TIME_SEC}}": str(config.GAME_ROUND_TIME_SEC),
        "{{BOMB_SEC}}": str(config.GAME_BOMB_SEC),
        "{{LABEL_FIELDS_JSON}}": json.dumps(LABEL_FIELDS),
        "{{LABEL_CHOICES_JSON}}": json.dumps(LABEL_CHOICES),
        "{{CONTROL_LABELS_JSON}}": json.dumps(config.CONTROL_LABELS),
        "{{CONTROL_COLORS_JSON}}": json.dumps(config.CONTROL_COLORS),
        "{{SIDE_MAP_LABELS_JSON}}": json.dumps(config.SIDE_MAP_LABELS),
        "{{SIDE_MAP_STYLE_JSON}}": json.dumps(config.SIDE_MAP_STYLE),
        "{{STATE_CHIP_SEC}}": str(config.REPLAY_STATE_CHIP_SEC),
        "{{RADAR_JS}}": (RADAR_DIR / "radar.js").read_text(encoding="utf-8"),
        "{{RADAR_CSS}}": (RADAR_DIR / "radar.css").read_text(encoding="utf-8"),
    }


def _icon_uri(stem: str | None) -> str | None:
    """Data URI of the game icon `stem`.svg in config.ICONS_DIR, None when it is not there."""
    path = config.ICONS_DIR / f"{stem}.svg" if stem else None
    if path is None or not path.exists():
        return None
    return "data:image/svg+xml;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def icon_map(files: dict[str, str]) -> dict[str, str]:
    """Page key -> data URI of its game icon, for the files present in config.ICONS_DIR."""
    return {k: uri for k, stem in files.items() for uri in [_icon_uri(stem)] if uri}


def weapon_icons(wep_list: list[str]) -> dict[str, str]:
    """Short weapon name -> its game icon, for the ones present in config.ICONS_DIR (none: the page draws its own
    silhouettes)."""
    return {w: uri for w in wep_list for uri in [_icon_uri(config.WEAPON_ICON_FILE.get(w))] if uri}


def kill_icons(kills: list[dict]) -> dict[str, str]:
    """Kill-feed weapon (the game's own name, e.g. "ak47", which is also its icon's file name) -> its icon."""
    return {w: uri for w in sorted({str(k.get("weapon")) for k in kills}) for uri in [_icon_uri(w)] if uri}


def _runs(values: np.ndarray) -> list[int]:
    """[first sample, value, first sample, value, ...]: a value holds for many samples, so this stays small."""
    starts = np.r_[0, np.nonzero(np.diff(values))[0] + 1]
    return [int(v) for i in starts for v in (i, values[i])]


def _control_key_areas(map_name: str, sr_map: SubRegionMap | None) -> list[int]:
    """DATA.regions indices of control.key_areas (the Control tab's strips, the map bar)."""
    key = set(key_areas(map_name)) if sr_map else set()
    return [i for i, r in enumerate(sr_map.all_regions) if r.name in key] if sr_map else []


def _control_area(map_name: str, sr_map: SubRegionMap | None) -> list[float]:
    """Each region's share of the map's walkable floor (DATA.regions order), for the map-control bar."""
    g = vis_grid(map_name)
    if g is None or not sr_map:
        return []
    floor = {name: float(g.weight[g.region == i].sum()) for i, name in enumerate(g.regions)}
    total = sum(floor.values()) or 1.0
    return [round(floor.get(r.name, 0.0) / total, 5) for r in sr_map.all_regions]


def round_control(rc: RoundControl | None, sr_map: SubRegionMap | None) -> dict | None:
    """The Area control layers of one round, per region in DATA.regions order: its label (`runs`) and whether each
    side saw CONTROL_KNOWN_SHARE of it within CONTROL_SEEN_SEC (`known_T`, `known_CT`: 1 or 0), as runs."""
    if rc is None or not sr_map:
        return None
    col = {name: i for i, name in enumerate(rc.regions)}
    blank = np.zeros(len(rc.times), dtype=np.int8)
    pick = lambda arr, name: arr[:, col[name]] if name in col else blank
    return {"t": [round(float(t), 3) for t in rc.times],
            "runs": [_runs(pick(rc.label, r.name)) for r in sr_map.all_regions],
            **{f"known_{side}": [_runs((pick(rc.known[:, s], r.name) >= config.CONTROL_KNOWN_SHARE).astype(np.int8))
                                for r in sr_map.all_regions]
               for s, side in enumerate(("T", "CT"))}}


def fog_layers(rf: RoundFog | None, sr_map: SubRegionMap | None) -> dict | None:
    """The fog layers of one round: per side and sample, one character per region in DATA.regions order for how
    likely that side thinks an enemy is there (the sum over enemies, capped at 1): '-' surely empty, '0'..'9' tenths.
    With the scouted belief also 'Ts' / 'CTs', the same for the scouted fog."""
    if rf is None or not sr_map:
        return None
    col = {name: i for i, name in enumerate(rf.regions)}
    order = [col.get(r.name, -1) for r in sr_map.all_regions]
    out = {"t": [round(float(t), 3) for t in rf.times]}
    beliefs = {"": rf.belief, "s": rf.belief_scouted}
    for side in ("T", "CT"):
        enemies = [p for p, sl in enumerate(rf.slots) if sl.startswith("T") != (side == "T")]
        for tag, belief in beliefs.items():
            if belief is None:
                continue
            total = np.clip(belief[:, enemies].sum(axis=1), 0.0, 1.0)            # (k, R)
            out[side + tag] = ["".join("-" if c < 0 or row[c] <= 0 else str(min(9, int(row[c] * 10))) for c in order)
                               for row in total]
    return out


def _round_side_map(m: SideMap | None, sr_map: SubRegionMap | None) -> dict | None:
    """The T map / CT map layers of one round (layer2_round/side_map.py): per side and fog sample, one letter per
    region in DATA.regions order, 'a' + its SIDE_MAP_LABELS index, upper case when an enemy there was a surprise
    (from GAPS_FROM_SEC on: before it every player walks to his spot, see layer3_reads/gaps.py);
    '?' for a region the side map does not have."""
    if m is None or not sr_map:
        return None
    col = {name: i for i, name in enumerate(m.regions)}
    order = [col.get(r.name, -1) for r in sr_map.all_regions]
    out = {"t": [round(float(t), 3) for t in m.times]}
    for s, side in enumerate(("T", "CT")):
        lab, hit = m.label[:, s], m.surprise[:, s] & (m.times >= config.GAPS_FROM_SEC)[:, None]   # not the walk to spots
        out[side] = ["".join("?" if c < 0 else (chr(97 + int(lab[n, c])).upper() if hit[n, c] else chr(97 + int(lab[n, c])))
                             for c in order) for n in range(len(m.times))]
    return out


def region_shapes(sr_map, origin: tuple[float, float], sx: float, sy: float) -> list[dict]:
    """Every region as radar pixels for the Regions layer: outline, a label point inside it, its site flag."""
    if not sr_map:
        return []
    t = (origin, sx, sy)
    return [{"name": r.name, "poly": [radar_pixel(t, x, y) for x, y in r.polygon],
             "at": radar_pixel(t, *representative_point(r.polygon)), "flag": r.flag} for r in sr_map.all_regions]


def _round_tactics(entry: dict | None, rmv: pd.DataFrame, transform: tuple) -> dict | None:
    """The round's layer-2 reading with its roles keyed by this round's slots (the feed uses steamids), plus
    the T players by slot (steamid, name) so the labelling form can name them and store steamids. The set
    play's lineups go to radar pixels (`transform` = origin, sx, sy)."""
    if not entry:
        return entry
    entry = {**entry, "lineups": [{**u, "throw": radar_pixel(transform, *u["throw"]),
                                   "land": radar_pixel(transform, *u["land"])} for u in entry.get("lineups", [])]}
    if "steamid" not in rmv.columns:
        return entry
    slot_of = dict(zip(rmv["steamid"].astype(str), rmv["slot"]))
    roles = {slot_of[p]: tags for p, tags in entry["roles"].items() if p in slot_of}
    t_rows = rmv[rmv["side"] == "T"].drop_duplicates("slot")
    players = {str(r.slot): {"steamid": str(r.steamid), "name": str(getattr(r, "name", r.slot))}
               for r in t_rows.itertuples() if not str(r.slot).endswith("_6")}
    return {**entry, "roles": roles, "players": players}


def demo_tactics(demo_path: Path, team_demos: list[Path] | tuple = ()) -> dict[int, dict]:
    """Layer 2 for every round, read on the WHOLE demo (cached parse); with `team_demos` (more demos of the same
    map) a team that also plays there is read leave-one-demo-out. Empty when the reading fails, so a tactics
    problem never stops the replay."""
    try:
        bundle = load_demo_bundle(demo_path)
        others = [b for b in (load_demo_bundle(d) for d in team_demos if Path(d) != Path(demo_path))
                  if b.map_name == bundle.map_name]
        return demo_feed(bundle, others)
    except Exception as exc:
        print(f"[tactics] layer-2 reading skipped: {type(exc).__name__}: {exc}")
        return {}


# ─────────────────────────── CLI ───────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Generate enhanced 2D macrostate test replay HTML"
    )
    parser.add_argument("demo", type=Path, help="Path to .dem file")
    parser.add_argument("--rounds", type=str, default=None,
                        help="Comma-separated round indices (e.g. '0,5,10')")
    parser.add_argument("--with", dest="team_demos", type=Path, nargs="*", default=[],
                        help="more demos of the same map: layer 2 reads this demo with a fit on those (leave-one-demo-out), "
                             "and the scouted fog layers scout its players from them")
    parser.add_argument("--out-dir", type=Path, default=None,
                        help="Output directory (default: <project>/output)")
    add_layer_args(parser)
    args = parser.parse_args()

    if not args.demo.exists():
        print(f"ERROR: Demo file not found: {args.demo}", file=sys.stderr)
        sys.exit(1)
    layers, extra = layer_args(parser, args)

    rounds = None
    if args.rounds:
        rounds = [int(r.strip()) for r in args.rounds.split(",")]

    out_dir = args.out_dir or config.OUTPUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    clock = _Stages()
    print(f"[bundle] Loading {args.demo.name} bundle...")
    bundle = load_demo_bundle(args.demo, rounds=rounds)
    print(f"[bundle] Ready: {len(bundle.mv)} samples, {len(bundle.meta)} rounds, map={bundle.map_name}")
    clock.lap("bundle")

    mv_computed, logs = bundle.mv, []
    if "macro" in layers:
        print("[macrostate] Computing macrostates...")
        mv_computed, logs = compute_macrostates(bundle)
        clock.lap("macro")

    scout = [b for b in (load_demo_bundle(d) for d in args.team_demos if Path(d) != args.demo)
             if b.map_name == bundle.map_name] if layers & {"fog", "sidemap"} else []
    source = LayerSource(bundle, scout=scout, team_demos=args.team_demos)
    for name in sorted(layers - {"macro"}):     # timed one by one; build_replay_html then reads them from `source`
        print(f"[{name}] Building...")
        source.layer(name, page_rounds(bundle.mv, bundle.meta))
        clock.lap(name)
    print(f"[replay] Building HTML (layers: radar, {', '.join(sorted(layers)) or 'nothing else'})...")
    html = build_replay_html(bundle, mv=mv_computed, logs=logs, layers=layers, extra=extra, source=source)
    out_file = out_dir / f"{args.demo.stem}_macrostate_replay.html"
    out_file.write_text(html, encoding="utf-8")
    clock.lap("html")
    print(f"[done] Written: {out_file} ({len(html)//1024} KB); {clock}")


def add_layer_args(parser: argparse.ArgumentParser) -> None:
    """--layers and --extra, shared by the builder and the live server (src/replay/layers.py)."""
    parser.add_argument("--layers", default=None,
                        help="layers to build: 'all', or a comma list of radar, " + ", ".join(LAYER_NAMES)
                             + " (default: radar,macro; the radar is always built)")
    parser.add_argument("--extra", type=Path, nargs="*", default=[],
                        help="precomputed span files shown on the seek bar (format: src/replay/layers.py)")


def layer_args(parser: argparse.ArgumentParser, args) -> tuple[frozenset[str], list[dict]]:
    """The parsed --layers and --extra (a bad value ends the program with the parser's message)."""
    try:
        return parse_layers(args.layers), load_extra(args.extra)
    except ValueError as exc:
        parser.error(str(exc))


class _Stages:
    """Wall time per build stage, for the closing line."""

    def __init__(self):
        self.t, self.laps = time.perf_counter(), []

    def lap(self, name: str) -> None:
        now = time.perf_counter()
        self.laps.append((name, now - self.t))
        self.t = now

    def __str__(self) -> str:
        return " ".join(f"{n} {s:.1f}s" for n, s in self.laps) + f", total {sum(s for _, s in self.laps):.1f}s"


if __name__ == "__main__":
    main()

