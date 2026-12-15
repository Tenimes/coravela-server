"""Radar image <-> game coordinate transform per map.

Uses database/map_transforms.json (pos_x, pos_y, scale per map, taken from awpy's map data) so that
loading a demo does not have to import awpy.plot, which drags in matplotlib and scipy (about 4 s).
Maps missing from the table fall back to awpy.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_TABLE = Path(__file__).resolve().parents[2] / "database" / "map_transforms.json"


@lru_cache(maxsize=1)
def _load_table() -> dict[str, dict[str, float]]:
    return json.loads(_TABLE.read_text(encoding="utf-8")) if _TABLE.exists() else {}


def game_to_pixel(map_name: str, x: float, y: float) -> tuple[float, float]:
    """Same arithmetic as awpy.plot.utils.game_to_pixel (x, y only)."""
    m = _load_table().get(map_name)
    if m is None:
        from awpy.plot.utils import game_to_pixel as awpy_game_to_pixel
        px, py, _ = awpy_game_to_pixel(map_name, (x, y, 0.0))
        return px, py
    return (x - m["pos_x"]) / m["scale"], (m["pos_y"] - y) / m["scale"]


def coord_transform(map_name: str) -> tuple[tuple[float, float], float, float]:
    """Radar origin and scale so that pixel_x = origin[0] + game_X * sx, pixel_y = origin[1] + game_Y * sy."""
    p0 = game_to_pixel(map_name, 0.0, 0.0)
    p1 = game_to_pixel(map_name, 1000.0, 0.0)
    p2 = game_to_pixel(map_name, 0.0, 1000.0)
    return (p0[0], p0[1]), (p1[0] - p0[0]) / 1000.0, (p2[1] - p0[1]) / 1000.0


def pixel_to_game(map_name: str, px: float, py: float) -> tuple[float, float]:
    """Inverse of game_to_pixel (x, y only): radar pixels of an event back to game units."""
    m = _load_table().get(map_name)
    if m is None:
        (ox, oy), sx, sy = coord_transform(map_name)
        return (px - ox) / sx, (py - oy) / sy
    return px * m["scale"] + m["pos_x"], m["pos_y"] - py * m["scale"]
