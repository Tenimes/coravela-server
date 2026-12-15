"""Which of the replay's layers are built (`--layers`), and precomputed span files shown as a layer (`--extra`).

The radar (tracks, utility, kills, shots, the HUD) is always built. `macro` is layer 1 (macro- and microstates);
the others are the heavy readers: area control, the fog of war, the side maps, the Tactics feed (layer 2/3). A
layer that is not built is absent from the page's data; the page hides its tab and greys its map-layer switches.

Extra span file (`--extra FILE`, any number): a JSON object
    {"name": "playmatch T", "spans": [{"round": 3, "t0": 12.5, "t1": 31.0, "label": "A split", "color": "#ff8a3d"}]}
`round` is the movement table's round (0-based, as in the Tactics feed; the page shows it as R4), `t0` / `t1` are
seconds on the replay's round clock (since freeze end, `second_in_round`), `t1` may be left out for a moment,
`label` is the tooltip text and `color` (optional) any CSS colour, else the file gets one of the page's. `demo`
(optional, a demo file's stem) keeps a span to that demo's replay, so one file can cover several demos (play
matching's, `python -m src.layer3_reads.playmatch.spans`). A bare list
of spans is read as {"name": <file stem>, "spans": list}. Nothing is computed: the spans go on the seek bar as they
are, so a feature that wrote such a file can be checked against the replay without running it again.
"""
from __future__ import annotations

import json
from pathlib import Path

RADAR = "radar"
LAYER_NAMES = ("macro", "control", "fog", "sidemap", "tactics")    # what --layers can switch on, besides the radar
DEFAULT_LAYERS = frozenset({"macro"})                               # the fast start: radar plus layer 1


def parse_layers(text: str | None) -> frozenset[str]:
    """--layers text -> the set of built layers: "all", or names joined by commas ("radar" may be named; it is
    always built). None or "" is the fast default."""
    if not text:
        return DEFAULT_LAYERS
    names = {n.strip().lower() for n in text.split(",") if n.strip()}
    if "all" in names:
        return frozenset(LAYER_NAMES)
    unknown = names - set(LAYER_NAMES) - {RADAR}
    if unknown:
        raise ValueError(f"unknown layer(s) {', '.join(sorted(unknown))}; choose from all, {RADAR}, "
                         + ", ".join(LAYER_NAMES))
    return frozenset(names - {RADAR})


def load_extra(paths: list[Path] | tuple = ()) -> list[dict]:
    """The --extra files as [{"name", "color", "spans": [{"round", "t0", "t1", "label"}]}] (format in the module
    docstring). A malformed file raises ValueError naming it."""
    out = []
    for path in map(Path, paths):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            raw = {"spans": raw} if isinstance(raw, list) else raw
            spans = [_span(s) for s in raw["spans"]]
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"--extra {path}: {type(exc).__name__}: {exc}") from exc
        out.append({"name": str(raw.get("name") or path.stem), "color": raw.get("color"), "spans": spans})
    return out


def _span(s: dict) -> dict:
    t0 = float(s["t0"])
    t1 = float(s["t1"]) if s.get("t1") is not None else t0
    span = {"round": int(s["round"]), "t0": round(t0, 3), "t1": round(max(t0, t1), 3), "label": str(s.get("label", ""))}
    if s.get("color"):
        span["color"] = str(s["color"])
    if s.get("demo"):
        span["demo"] = str(s["demo"])
    return span


def round_extra(extra: list[dict], rnd: int, demo: str | None = None) -> list[dict]:
    """One round's spans of every extra file, for the page: [{"layer": file index, "t0", "t1", "label", "color"?}];
    a span naming another demo than `demo` (the replay's stem) is left out."""
    return [{"layer": i, **{k: v for k, v in s.items() if k not in ("round", "demo")}}
            for i, f in enumerate(extra) for s in f["spans"]
            if s["round"] == rnd and (demo is None or s.get("demo") in (None, demo))]
