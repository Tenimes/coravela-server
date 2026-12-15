"""The Coravela look, shared by the coach viewer (src/viewer) and the replay (src/replay): one stylesheet of design
tokens and shared parts (theme.css), the brand fonts embedded (Inter, Space Grotesk; SIL OFL, fonts/) and the logo.

The side colours are config.SIDE_COLORS: tokens_css() writes them (and the area-control colours, and config.REGION_*) as
custom properties on :root, so the pages' CSS and radar.js (which reads them at load) take them from that one place.
Everything is inlined: the viewer opens offline from disk, and a font fetched from the web would fail there."""
from __future__ import annotations

import base64
from pathlib import Path

from src import config

HERE = Path(__file__).parent
_LATIN = "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+2074,U+20AC," \
         "U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD"
# (family, weights, file, unicode-range): the variable fonts' subsets from fontsource; a name in another script falls
# back to the system font for those letters
FONTS = [
    ("Inter", "100 900", "inter-latin-wght-normal.woff2", _LATIN),
    ("Inter", "100 900", "inter-latin-ext-wght-normal.woff2",
     "U+0100-02AF,U+0304,U+0308,U+0329,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF"),
    ("Inter", "100 900", "inter-cyrillic-wght-normal.woff2", "U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116"),
    ("Space Grotesk", "300 700", "space-grotesk-latin-wght-normal.woff2", _LATIN),
]


def font_css() -> str:
    """@font-face rules with the font files inlined as data URIs."""
    rules = []
    for family, weight, name, ranges in FONTS:
        data = base64.b64encode((HERE / "fonts" / name).read_bytes()).decode("ascii")
        rules.append(f"@font-face {{ font-family: '{family}'; font-style: normal; font-display: swap; font-weight: {weight}; "
                     f"src: url(data:font/woff2;base64,{data}) format('woff2'); unicode-range: {ranges}; }}")
    return "\n".join(rules)


def _rgb(hex_color: str) -> str:
    """'#ff4f3a' -> '255, 79, 58' (for rgba() with any alpha)."""
    h = hex_color.lstrip("#")[:6]
    return ", ".join(str(int(h[i:i + 2], 16)) for i in (0, 2, 4))


def tokens_css() -> str:
    """What lives in config, as custom properties: the sides' and area control's contested and fire colours, how
    radar.js draws regions on a radar (config.REGION_*) and the smallest label on a round's radar (review.js)."""
    sides = {"t": config.SIDE_COLORS["T"], "ct": config.SIDE_COLORS["CT"],
             "contested": config.CONTROL_COLORS["contested"][:7], "fire": config.CONTROL_COLORS["fire"][:7]}
    region = {"alpha": config.REGION_FILL_ALPHA, "ground": config.REGION_GROUND_SHARE, "grow": config.REGION_GROW_PX,
              "soften": config.REGION_SOFTEN_PX, "flip": config.REGION_FLIP_SEC, "fog-min": config.REGION_FOG_MIN,
              "label": config.REGION_LABEL_PX}
    return ":root { " + " ".join(f"--{k}: {v}; --{k}-rgb: {_rgb(v)};" for k, v in sides.items()) + " " + \
        " ".join(f"--region-{k}: {v};" for k, v in region.items()) + f" --radar-label-min: {config.RADAR_LABEL_MIN_PX}; }}"


def css() -> str:
    """Everything a page needs for the theme, for one <style>: fonts, config's colours, theme.css."""
    return "\n".join([font_css(), tokens_css(), (HERE / "theme.css").read_text(encoding="utf-8")])


def logo_svg() -> str:
    """The Coravela logo (orange mark, wordmark in currentColor), inline."""
    return (HERE / "logo.svg").read_text(encoding="utf-8").strip()
