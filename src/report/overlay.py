"""The overlay (overlay.js / overlay.css), shared by the formation page and the indicator page: every round of a type
on ONE radar at once, both sides (the opponents as rings), the kills (a line for OVERLAY_KILL_SEC), the bomb and the
grenades. From round start (the default) every round runs whole from its freeze end on the round clock, each one's
setup moment ticked on the seek bar in its colour and its dots ringed for OVERLAY_RING_SEC when it gets there; Sync at hit runs each at seconds from its own setup moment (t = 0
at the hit, or when they are set), OVERLAY_FROM_SEC to OVERLAY_TO_SEC. Each round its own colour (or by buy, or by ending), a short fading
trail, the medoid drawn stronger, a death's cross; a checklist shows or hides each round; grenades on a toggle; the
map's formation areas labelled. It reads the page's round tracks (playmatch_tracks.py) through playmatch_player.js,
so the page inlines overlay.js after it.
"""
from __future__ import annotations

from html import escape
from pathlib import Path

from src import config
from src.data.map_transform import game_to_pixel

HERE = Path(__file__).parent
OVERLAY_JS = HERE / "overlay.js"
OVERLAY_CSS = HERE / "overlay.css"
COLOURS_JS = HERE / "round_colours.js"   # the rounds' colours, also the reviewer's (review.js)
MOMENT = {"T": "they are set", "CT": "they are set"}      # a round's setup moment in words, per side (t = 0): set,
#                                                         the last player in position (T: a few seconds before the hit)


def overlay_js() -> str:
    """overlay.js with the rounds' colours it reads (round_colours.js) before it: what a page inlines."""
    return COLOURS_JS.read_text(encoding="utf-8") + "\n" + OVERLAY_JS.read_text(encoding="utf-8")


def area_labels(map_name: str, areas: list[dict]) -> list[dict]:
    """The formation areas (formation_result's `areas`) as names at radar pixels, as the formation minimap draws them."""
    return [{"name": a["name"], "regions": a["regions"],
             "px": [round(v, 1) for v in game_to_pixel(map_name, *a["xy"])]} for a in areas]


def sheet(moment: str) -> str:
    """The overlay's empty sheet (overlay.js fills and opens it); `moment`: what t = 0 is, in words ("the hit")."""
    return (f'<section id="ov" class="ov" hidden aria-label="Overlay" data-from="{config.OVERLAY_FROM_SEC:g}" '
            f'data-to="{config.OVERLAY_TO_SEC:g}" data-trail="{config.OVERLAY_TRAIL_SEC:g}" '
            f'data-death="{config.OVERLAY_DEATH_SEC:g}" data-ring="{config.OVERLAY_RING_SEC:g}" '
            f'data-kill="{config.OVERLAY_KILL_SEC:g}" data-fade="{config.OVERLAY_FADE:g}" data-moment="{escape(moment)}"></section>')
