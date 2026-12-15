"""Zone resolver — maps last_place_name to region/coarse_zone/display.

Clean reimplementation from narrative_v1/zones.py for the statemachine package.
"""

from __future__ import annotations

import json
import re as _re

from src import config


_DISPLAY_OVERRIDES = {
    "BombsiteA": "a_site",
    "BombsiteB": "b_site",
    "CTSpawn": "ct_spawn",
    "TSpawn": "t_spawn",
    "Middle": "mid",
    "TopofMid": "top_mid",
}


def _to_snake(name: str) -> str:
    """CamelCase / spaced name -> lower_snake_case."""
    if not name:
        return "unknown"
    s = _re.sub(r"(?<!^)(?=[A-Z])", "_", name.replace(" ", ""))
    return s.lower()


class ZoneMap:
    """Resolves last_place_name -> (region, coarse_zone, display) for one map."""

    def __init__(self, map_name: str, region_to_zone: dict[str, str]):
        self.map_name = map_name
        self._region_to_zone = region_to_zone
        self._display_cache: dict[str, str] = {}

    def region(self, last_place_name: str | None) -> str:
        return last_place_name if last_place_name else "unknown"

    def coarse_zone(self, last_place_name: str | None) -> str:
        if not last_place_name:
            return "unknown"
        return self._region_to_zone.get(last_place_name, "Mid")

    def display(self, last_place_name: str | None) -> str:
        if not last_place_name:
            return "unknown"
        if last_place_name in self._display_cache:
            return self._display_cache[last_place_name]
        d = _DISPLAY_OVERRIDES.get(last_place_name, _to_snake(last_place_name))
        self._display_cache[last_place_name] = d
        return d

    def resolve(self, last_place_name: str | None) -> tuple[str, str, str]:
        """Return (region, coarse_zone, display)."""
        return (
            self.region(last_place_name),
            self.coarse_zone(last_place_name),
            self.display(last_place_name),
        )


def load_zone_map(map_name: str) -> ZoneMap:
    """Load the coarse region->zone mapping for `map_name`."""
    with open(config.REGION_TO_ZONE_FILE, encoding="utf-8") as f:
        data = json.load(f)
    map_zones = data.get(map_name, {})
    if not map_zones:
        raise ValueError(
            f"No region_to_zone mapping for '{map_name}'. "
            f"Available: {sorted(data.keys())}"
        )
    return ZoneMap(map_name, map_zones)
