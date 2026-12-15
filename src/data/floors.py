"""The floors of a two-floor map (Nuke: B under A; Train), from awpy's map data: the height that splits them and the
lower floor's radar image. Both radars share one coordinate transform, so a position's radar pixel is the same on
either; only its height says which radar it belongs on."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np


@lru_cache(maxsize=None)
def floor_split(map_name: str) -> float | None:
    """The highest game Z on the lower floor (awpy's `lower_level_max_units`), when awpy also has the lower floor's
    radar; None for a one-floor map (awpy writes a huge negative number for those)."""
    import awpy.data.map_data
    from awpy.data import MAPS_DIR
    split = awpy.data.map_data.MAP_DATA.get(map_name, {}).get("lower_level_max_units")
    if split is None or split <= -1e6 or not lower_radar(map_name, MAPS_DIR).exists():
        return None
    return float(split)


def lower_radar(map_name: str, maps_dir) -> Path:
    """The lower floor's radar image in awpy's maps folder."""
    return Path(maps_dir) / f"{map_name}_lower.png"


def levels(split: float, z) -> np.ndarray:
    """(n,) uint8: 1 where the height is on the lower floor, else 0 (a missing height counts as the upper floor)."""
    z = np.asarray(z, dtype=float)
    return (np.nan_to_num(z, nan=np.inf) <= split).astype(np.uint8)
