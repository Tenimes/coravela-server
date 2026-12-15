from __future__ import annotations

import functools
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
import pandas as pd
import json as _json

from src import config
from src.data.map_transform import coord_transform
from src.data.zones import load_zone_map
from src.parsing.demo_parser import (check_demo_read, get_parser, extract_header, extract_events, extract_grenades, extract_ticks,
                                     extract_spotted_by, extract_sounds, extract_inventory_state, extract_round_rules, extract_pose, extract_flash_state,
                                     FREEZE_EQUIP_FIELD)
from src.parsing.round_info import (build_round_timeline, build_sample_ticks, add_round_economy, add_round_teams,
                                   add_loss_bonus)
from src.parsing.tick_processor import process_raw_ticks, compute_movement, inventory_text
from src.events.utility import process_utility, UTILITY_EVENT_NAMES
from src.events.c4 import process_c4, C4_EVENT_NAMES
from src.events.kills import process_assists, process_kill_feed
from src.events.hurt import process_hurt
from src.events.blind import process_blind, blinds_from_flash, flash_ticks, BLIND_EVENT_NAMES
from src.events.shots import process_shots
from src.events.spotted import process_spotted
from src.events.sounds import process_sounds
from src.events.timeouts import FLAGS as TIMEOUT_FLAGS, process_timeouts, timeout_ticks
from src.events.transfers import process_transfers, transfer_ticks
from src.parsing.stamp import demo_stamp

CACHE_DIR = config.OUTPUT_DIR / ".cache"
EVENTS_BUNDLE_VERSION = "v17"


@dataclass
class DemoBundle:
    """Consolidated demo data package containing movement, rounds metadata, map info, and all events."""
    demo_path: Path
    map_name: str
    mv: pd.DataFrame
    meta: pd.DataFrame
    origin: tuple[float, float]
    sx: float
    sy: float
    events: dict[str, list[dict]] = field(default_factory=dict)

    @property
    def utils(self) -> list[dict]:
        return self.events.get("utility", [])

    @property
    def c4(self) -> list[dict]:
        return self.events.get("c4", [])

    @property
    def kills(self) -> list[dict]:
        return self.events.get("kills", [])

    @property
    def shots(self) -> list[dict]:
        return self.events.get("shots", [])


PARSE_VERSION = "p15"   # bump when the parsed table layout changes; the key never contains `rounds`


def _cache_key(demo_path: Path) -> str:
    """Cache key from the demo's name and content (src/parsing/stamp.py). One cache per demo holds ALL rounds."""
    raw = f"{PARSE_VERSION}|{demo_stamp(demo_path)}"
    return hashlib.md5(raw.encode()).hexdigest()[:12]


def _load_cache(key: str) -> tuple[pd.DataFrame, pd.DataFrame, str] | None:
    mv_path = CACHE_DIR / f"{key}_mv.parquet"
    meta_path = CACHE_DIR / f"{key}_meta.parquet"
    info_path = CACHE_DIR / f"{key}_info.txt"
    if mv_path.exists() and meta_path.exists() and info_path.exists():
        mv = pd.read_parquet(mv_path)
        meta = pd.read_parquet(meta_path)
        map_name = info_path.read_text().strip()
        return mv, meta, map_name
    return None

def _save_cache(key: str, mv: pd.DataFrame, meta: pd.DataFrame, map_name: str):
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    mv.to_parquet(CACHE_DIR / f"{key}_mv.parquet", index=False)
    meta.to_parquet(CACHE_DIR / f"{key}_meta.parquet", index=False)
    (CACHE_DIR / f"{key}_info.txt").write_text(map_name)

def _round_rules(parser, raw: dict) -> pd.DataFrame:
    """Round rules read at every round_freeze_end tick of the raw `extract_events` result."""
    freeze = raw.get("round_freeze_end", pd.DataFrame()).get("tick", pd.Series(dtype=int))
    return extract_round_rules(parser, freeze.dropna().astype(int).tolist())


def _parse_all(demo_path: Path, use_cache: bool) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    """Parse the whole demo (every round) or load it from the per-demo cache."""
    key = _cache_key(demo_path)
    if use_cache:
        cached = _load_cache(key)
        if cached is not None:
            print(f"[cache] Loaded from cache ({key})")
            return cached

    parser = get_parser(str(demo_path))
    map_name = extract_header(parser).get("map_name", "de_ancient")
    raw_round_events = extract_events(parser, ["round_start", "round_freeze_end", "round_end", "bomb_planted",
                                               "player_death"])
    meta = build_round_timeline(raw_round_events, _round_rules(parser, raw_round_events))
    wanted_ticks = build_sample_ticks(meta, raw_round_events, config.SAMPLE_HZ)

    _TICK_FIELDS = [
        "X", "Y", "Z", "yaw", "pitch",
        "is_alive", "team_num", "last_place_name",
        "is_walking", "ducking", "health", "active_weapon_name",
        "spotted",
        FREEZE_EQUIP_FIELD, "current_equip_value", "is_connected", "balance",
        "armor_value", "has_helmet", "has_defuser", "inventory",
        "team_clan_name", "team_rounds_total",
    ]
    raw_ticks = extract_ticks(parser, _TICK_FIELDS, wanted_ticks.tolist())
    raw_ticks = raw_ticks.rename(columns={FREEZE_EQUIP_FIELD: "freeze_equip"})
    raw_ticks["inventory"] = raw_ticks["inventory"].map(inventory_text)   # a list per row does not cache well
    processed_ticks = process_raw_ticks(raw_ticks, meta)
    mv = compute_movement(processed_ticks, load_zone_map(map_name))
    meta = add_round_teams(meta, mv)
    mv = mv.drop(columns=["team_clan_name", "team_rounds_total"])   # per round in meta; per sample they only cost memory

    if use_cache:
        _save_cache(key, mv, meta, map_name)
        print(f"[cache] Saved to cache ({key})")
    return mv, meta, map_name


def _select_rounds(mv: pd.DataFrame, meta: pd.DataFrame,
                   rounds: list[int] | None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Keep only `rounds` (None keeps all)."""
    if rounds is None:
        return mv, meta
    meta = meta[meta["round"].isin(rounds)].reset_index(drop=True)
    if meta.empty:
        raise ValueError(f"No matching rounds: {rounds}")
    return mv[mv["round"].isin(rounds)], meta


def pipeline_pose(parser) -> pd.DataFrame:
    """Exact player pose at every grenade release and every plant, in one decode (shared by utility and c4)."""
    raw = extract_events(parser, ["grenade_thrown", "bomb_planted"])
    ticks = [int(t) for df in raw.values() if not df.empty for t in df["tick"].dropna()]
    return extract_pose(parser, ticks)


def pipeline_utility_events(parser, meta: pd.DataFrame, origin: tuple[float, float], sx: float, sy: float,
                            mv: pd.DataFrame, pose: pd.DataFrame) -> tuple[list[dict], list[dict]]:
    """(detonation records, fizzled grenades)."""
    raw_events = extract_events(parser, UTILITY_EVENT_NAMES)
    raw_grenades = extract_grenades(parser)
    return process_utility(raw_events, raw_grenades, meta, origin, sx, sy, mv, pose)

def pipeline_c4_events(parser, meta: pd.DataFrame, origin: tuple[float, float], sx: float, sy: float,
                       mv: pd.DataFrame, pose: pd.DataFrame) -> list[dict]:
    raw_events = extract_events(parser, C4_EVENT_NAMES)
    return process_c4(raw_events, meta, origin, sx, sy, mv, pose)

def pipeline_kill_events(parser, meta: pd.DataFrame, mv: pd.DataFrame) -> list[dict]:
    raw_events = extract_events(parser, ["player_death"])
    return process_kill_feed(raw_events, meta, mv)

def pipeline_assist_events(parser, meta: pd.DataFrame, mv: pd.DataFrame) -> list[dict]:
    raw_events = extract_events(parser, ["player_death"])
    return process_assists(raw_events, meta, mv)

def pipeline_hurt_events(parser, meta: pd.DataFrame, mv: pd.DataFrame) -> list[dict]:
    raw_events = extract_events(parser, ["player_hurt"])
    return process_hurt(raw_events, meta, mv)

def pipeline_blind_events(parser, meta: pd.DataFrame, mv: pd.DataFrame) -> list[dict]:
    raw_events = extract_events(parser, BLIND_EVENT_NAMES)
    if raw_events.get("player_blind", pd.DataFrame()).empty:   # GOTV demos: rebuilt from the pawns' flash state
        det = raw_events.get("flashbang_detonate", pd.DataFrame())
        raw_events["player_blind"] = blinds_from_flash(det, extract_flash_state(parser, flash_ticks(det)))
    return process_blind(raw_events, meta, mv)


def pipeline_spotted_events(parser, mv: pd.DataFrame) -> list[dict]:
    raw = extract_spotted_by(parser, sorted(mv["tick"].unique().tolist()))
    return process_spotted(raw, mv)


def pipeline_shots_events(parser, meta: pd.DataFrame, mv: pd.DataFrame) -> list[dict]:
    raw_events = extract_events(parser, ["weapon_fire"])
    return process_shots(raw_events, meta, mv)


def pipeline_sound_events(parser, meta: pd.DataFrame, mv: pd.DataFrame) -> list[dict]:
    return process_sounds(extract_sounds(parser), meta, mv)


def pipeline_transfer_events(parser, meta: pd.DataFrame, mv: pd.DataFrame) -> list[dict]:
    raw = extract_events(parser, ["item_pickup", "grenade_thrown"])
    pickups = raw.get("item_pickup", pd.DataFrame())
    inventory = extract_inventory_state(parser, transfer_ticks(pickups))
    return process_transfers(pickups, inventory, raw.get("grenade_thrown", pd.DataFrame()), meta, mv)


def pipeline_timeout_events(parser, meta: pd.DataFrame) -> list[dict]:
    ticks = timeout_ticks(meta)
    raw = parser.parse_ticks(list(TIMEOUT_FLAGS.values()), ticks=ticks) if ticks else pd.DataFrame()
    return process_timeouts(raw, meta)


_EVENT_STEPS = (
    ("utility", "parsing_utils"), ("fizzled", "parsing_utils"), ("c4", "parsing_c4"), ("kills", "parsing_kills"),
    ("shots", "parsing_shots"), ("spotted", "parsing_spotted"), ("hurt", "parsing_hurt"), ("blind", "parsing_blind"),
    ("sounds", "parsing_sounds"), ("transfers", "parsing_transfers"), ("timeouts", "parsing_timeouts"),
    ("assists", "parsing_kills"),
)


def _extract_events(parser, meta, mv, origin, sx, sy, have: dict, status_cb) -> dict:
    """Extract every event kind missing from `have` (all rounds), reporting each step."""
    pose = functools.cache(lambda: pipeline_pose(parser))
    utility = functools.cache(lambda: pipeline_utility_events(parser, meta, origin, sx, sy, mv, pose()))
    makers = {
        "utility": lambda: utility()[0],
        "fizzled": lambda: utility()[1],
        "c4": lambda: pipeline_c4_events(parser, meta, origin, sx, sy, mv, pose()),
        "kills": lambda: pipeline_kill_events(parser, meta, mv),
        "shots": lambda: pipeline_shots_events(parser, meta, mv),
        "spotted": lambda: pipeline_spotted_events(parser, mv),
        "hurt": lambda: pipeline_hurt_events(parser, meta, mv),
        "blind": lambda: pipeline_blind_events(parser, meta, mv),
        "sounds": lambda: pipeline_sound_events(parser, meta, mv),
        "transfers": lambda: pipeline_transfer_events(parser, meta, mv),
        "timeouts": lambda: pipeline_timeout_events(parser, meta),
        "assists": lambda: pipeline_assist_events(parser, meta, mv),
    }
    events = dict(have)
    for kind, step in _EVENT_STEPS:
        if kind not in events:
            if status_cb:
                status_cb(step)
            events[kind] = makers[kind]()
    return events


def _load_events(demo_path: Path, key: str, meta, mv, origin, sx, sy, use_cache: bool, status_cb) -> dict:
    """All-rounds events from the per-demo bundle cache; missing kinds are extracted and added to it."""
    path = CACHE_DIR / f"{key}_events_{EVENTS_BUNDLE_VERSION}.json"
    cached: dict = {}
    if use_cache and path.exists():
        try:
            cached = _json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"[cache] Failed reading events bundle: {e}, re-extracting")
    if cached and status_cb:
        status_cb("events_cached")
    if all(kind in cached for kind, _ in _EVENT_STEPS):
        return cached

    events = _extract_events(get_parser(str(demo_path)), meta, mv, origin, sx, sy, cached, status_cb)
    if use_cache:
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            path.write_text(_json.dumps(events), encoding="utf-8")
        except Exception as e:
            print(f"[cache] Warning: could not write events cache: {e}")
    return events


AUDIT_EVENTS = ["round_start", "round_freeze_end", "round_end", "round_officially_ended", "grenade_thrown",
                "bomb_planted", "bomb_beginplant"]


def audit_demo(demo_path: str | Path) -> dict:
    """Raw facts for the step-0 data check (python -m src.layer3_reads --check): event counts, the rounds the
    round timeline dropped and why, and grenade releases per weapon. Reads events only (a few seconds)."""
    parser = get_parser(str(demo_path))
    raw = extract_events(parser, AUDIT_EVENTS)
    dropped: list[str] = []
    build_round_timeline(raw, _round_rules(parser, raw), dropped)
    thrown = raw.get("grenade_thrown", pd.DataFrame())
    return {"events": {n: len(raw.get(n, ())) for n in AUDIT_EVENTS}, "dropped": dropped,
            "thrown": thrown["weapon"].value_counts().to_dict() if not thrown.empty else {}}


def load_demo_bundle(demo_path: str | Path, rounds: list[int] | None = None,
                     use_cache: bool = True, status_cb: callable | None = None) -> DemoBundle:
    """End-to-end unified demo loader.

    Parses/caches the WHOLE demo once (movement, round meta, map, all event feeds) and returns
    the requested `rounds` (all if None), so switching rounds never re-parses.
    """
    demo_path = Path(demo_path)
    check_demo_read(demo_path)          # the app's serve mode reads no demo, not even a cached one
    if status_cb:
        status_cb("parsing_demo")
    mv_all, meta_all, map_name = _parse_all(demo_path, use_cache)
    # a coach or spectator listed with a team is never alive in the whole demo (often no position or money either):
    # dropped here, once, so no reader takes him for a player (one crashed the replay's packing). Not by slot number:
    # a substitute who joins later is numbered past the five too, and he plays
    played = mv_all.groupby("steamid")["is_alive"].any()
    if not played.all():
        mv_all = mv_all[mv_all["steamid"].isin(played.index[played])].reset_index(drop=True)
    # the buy classes and the loss bonus are cheap (the cached samples and the round table): never cached, so rules can change
    meta_all = add_loss_bonus(add_round_economy(meta_all, mv_all))
    origin, sx, sy = coord_transform(map_name)

    events = _load_events(demo_path, _cache_key(demo_path), meta_all, mv_all, origin, sx, sy,
                          use_cache, status_cb)
    mv, meta = _select_rounds(mv_all, meta_all, rounds)
    if rounds is not None:
        wanted = set(rounds)
        events = {k: [e for e in v if e.get("round") in wanted] for k, v in events.items()}
    return DemoBundle(demo_path=demo_path, map_name=map_name, mv=mv, meta=meta,
                      origin=origin, sx=sx, sy=sy, events=events)
