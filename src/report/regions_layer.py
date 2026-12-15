"""The regions on the radar, a shared component (regions_layer.js): any page with a radar (the round reviewer, the
overlay; on the CT pushes, formation and scouting report pages) includes it to offer a "Regions" toggle: the region
under the pointer and the regions a view names, shaded on the map's floor in their side's colour (CT, T, contested:
the editor's affinity, TacticalMap's `side`) and named, never the editor's polygons as shapes. A page includes
`blob(map)` (the polygons in radar pixels, as JSON) in its body and REGIONS_JS in its script; a radar adds a slot for
the toggle (`<span data-cv-regions></span>`), calls `CV_REGIONS.mount(root)` once its slot exists, repaints on the
document's "cv-regions" event, passes the pointer to `CV_REGIONS.hover(radar, x, y)` and calls
`CV_REGIONS.draw(radar, ctx, unit, places)` under its players while `CV_REGIONS.on`."""
from __future__ import annotations

import json
from pathlib import Path

from src.data.floors import floor_split
from src.data.map_transform import game_to_pixel
from src.layer2_round.tactical_map import load_tactical_map

HERE = Path(__file__).parent
REGIONS_JS = HERE / "regions_layer.js"


def regions(map_name: str) -> list[dict]:
    """Every region: its name, side ("CT" / "T" / "contested"), polygon and label point in radar pixels; on a
    two-floor map `"f": 1` for a region on the lower floor (its height range under the split: the lower radar's)."""
    tmap = load_tactical_map(map_name)
    px = lambda x, y: [round(v, 1) for v in game_to_pixel(map_name, x, y)]      # noqa: E731
    split = floor_split(map_name)
    lower = lambda r: split is not None and r.z_max is not None and r.z_max <= split      # noqa: E731
    return [{"n": r.name, "s": tmap.flags[r.name].side, "p": [px(x, y) for x, y in r.polygon],
             "c": px(*tmap.anchor_xy(r.name)), **({"f": 1} if lower(r) else {})} for r in tmap.sr_map.all_regions]


def blob(map_name: str) -> str:
    """The page's regions data (regions_layer.js reads it)."""
    data = json.dumps({"map": map_name, "regions": regions(map_name)}, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/json" id="cv-regions">{data}</script>'
