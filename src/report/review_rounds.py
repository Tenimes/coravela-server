"""The indicator page's rounds in full, for its round reviewer (review.js, the replay's renderer): each round packed as
the coach viewer packs it (src/viewer/pack.pack_round: every player on the demo's grid with view, health, weapon and
gear; kills, damage, shots, grenades with their flight, the bomb), then gzip and base64, so a round costs ~45 KB of
page and is decoded only when the reviewer shows it (DecompressionStream). Kept under output/.cache per demo, keyed
by the demo and the code that packs it: a warm rerun reads no demo.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import pickle
from html import escape
from pathlib import Path

from src import config
from src.pipeline import coord_transform, load_demo_bundle
from src.replay.builder import icon_map, kill_icons, weapon_icons
from src.report import highlights
from src.viewer import pack
from src.parsing.stamp import demo_stamp

HERE = Path(__file__).parent
REVIEW_JS = HERE / "review.js"
REVIEW_CSS = HERE / "review.css"


def reviewer(moment: str) -> str:
    """The reviewer's empty section (review.js fills it); `moment`: the setup moment in words ("the hit")."""
    return (f'<section id="rv" class="rv" hidden aria-label="Round reviewer" data-trail="{config.OVERLAY_TRAIL_SEC:g}" '
            f'data-lead="{config.INDICATOR_REVIEW_LEAD_SEC:g}" data-mark="{config.INDICATOR_REVIEW_MARK_SEC:g}" '
            f'data-light="{config.REVIEW_LIGHT_ROUNDS}" data-from="{config.OVERLAY_FROM_SEC:g}" data-fade="{config.OVERLAY_FADE:g}" '
            f'data-moment="{escape(moment)}"></section>')


def rounds(demos: list[Path], keys: set[str]) -> tuple[dict[str, str], set[str]]:
    """({round key: its packed round, gzip + base64}, the kill-feed weapon names) for the keys these demos hold."""
    out: dict[str, str] = {}
    killed: set[str] = set()
    for d in map(Path, demos):
        want = {k for k in keys if k.rsplit(":", 1)[0] == d.stem}
        if want:
            blobs, names = _demo(d, want)
            out |= blobs
            killed |= names
    return out, killed


def page_config(killed: set[str]) -> dict:
    """What the reviewer needs besides the rounds: the packing's scale, the weapons' short names and kinds, the game's
    icons (the replay's: weapons, gear, utility, kill feed), the round and bomb timers, a sample's tolerance."""
    return {"pos_scale": pack.POS_SCALE, "wshort": config.WEAPON_SHORT, "kind": config.WEAPON_KIND,
            "icons": {"wep": weapon_icons(list(config.WEAPON_ICON_FILE)), "gear": icon_map(config.GEAR_ICON_FILE),
                      "util": icon_map(config.UTIL_ICON_FILE), "kill": kill_icons([{"weapon": w} for w in killed])},
            "round_time": config.GAME_ROUND_TIME_SEC, "bomb_sec": config.GAME_BOMB_SEC,
            "plant_tol": 1.0 / config.TACTICS_SAMPLE_HZ, "hl": highlights.page_config()}


def packed(bundle, rnd: int, transform: tuple, wep: list[str]) -> tuple[str, list[str]]:
    """One round (0-based) packed for the reviewer: (gzip + base64 of pack_round, its kill-feed weapon names). The app's
    round endpoint (src/app/api/rounds.py) serves the same blob."""
    full = pack.pack_round(bundle, bundle.mv, rnd, transform, wep) | {"weapons": wep}
    blob = gzip.compress(json.dumps(full, separators=(",", ":")).encode("utf-8"), 9)
    return base64.b64encode(blob).decode("ascii"), sorted({str(k["weapon"]) for k in full["kills"]})


def _demo(demo: Path, keys: set[str]) -> tuple[dict[str, str], set[str]]:
    h = hashlib.sha1(demo_stamp(demo).encode())
    for src in (pack.__file__, __file__):
        h.update(Path(src).read_bytes())
    cache = config.OUTPUT_DIR / ".cache" / f"review_rounds_{demo.stem}_{h.hexdigest()[:12]}.pkl"
    kept: dict[str, tuple[str, list[str]]] = {}
    if cache.exists():
        with open(cache, "rb") as f:
            kept = pickle.load(f)
    missing = keys - kept.keys()
    if missing:
        bundle = load_demo_bundle(demo)
        wep, transform = pack.weapons(bundle.mv), coord_transform(bundle.map_name)
        have = {int(r) for r in bundle.mv["round"].unique()}
        for key in sorted(missing):
            rnd = int(key.rsplit(":", 1)[1]) - 1
            if rnd in have:
                kept[key] = packed(bundle, rnd, transform, wep)
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix(".tmp")
        with open(tmp, "wb") as f:
            pickle.dump(kept, f, protocol=pickle.HIGHEST_PROTOCOL)
        tmp.replace(cache)
    hits = {k: kept[k] for k in keys if k in kept}
    return {k: v[0] for k, v in hits.items()}, {w for v in hits.values() for w in v[1]}
