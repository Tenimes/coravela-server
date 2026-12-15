"""The viewer page: static/index.html with static/viewer.css and static/viewer.js inlined and the map's radar image
embedded, so the built folder needs nothing else (the rounds come from data/ next to it). The replay's renderer
(src/replay/radar.js) is inlined too, inside static/radar_host.js's closure: the viewer draws with the replay's code.
The Coravela theme (src/theme: tokens, the embedded fonts, the logo) is inlined as well: coaches open the folder
offline, and a font fetched from the web would fail there (a console error, then the system font)."""
from __future__ import annotations

from html import escape
from pathlib import Path

from src import theme
from src.replay.builder import RADAR_DIR

STATIC = Path(__file__).parent / "static"
RADAR_MARK = "/*{{RADAR_JS}}*/"
DECODE_JS = STATIC / "round_decode.js"           # a packed round decoded (the viewer and the indicator reviewer)
HIGHLIGHT_JS = STATIC / "highlight.js"          # a round's highlights drawn (src/report/highlights.py's items)
HIGHLIGHT_CSS = STATIC / "highlight.css"        # ... and their list (the viewer and the indicator reviewer)


def renderer() -> str:
    """radar_host.js with radar.js inside its closure (makeRadar)."""
    host = (STATIC / "radar_host.js").read_text(encoding="utf-8")
    return host.replace(RADAR_MARK, (RADAR_DIR / "radar.js").read_text(encoding="utf-8"))


def render(map_name: str, radar_uri: str, title: str = "") -> str:
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    values = {"{{TITLE}}": escape(title or map_name), "{{THEME}}": theme.css(), "{{LOGO}}": theme.logo_svg(),
              "{{CSS}}": (STATIC / "viewer.css").read_text(encoding="utf-8") + "\n" + HIGHLIGHT_CSS.read_text(encoding="utf-8"),
              "{{RENDERER}}": renderer(),
              "{{JS}}": "\n".join(f.read_text(encoding="utf-8") for f in (DECODE_JS, HIGHLIGHT_JS, STATIC / "viewer.js")),
              "{{RADAR}}": radar_uri}
    for k, v in values.items():
        page = page.replace(k, v)
    return page
