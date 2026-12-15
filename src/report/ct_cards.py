"""The player cards on the formation pages' Players view (designs/formation_design.md sections 13-14): layer 3's cards
(src/layer3_reads/players/ct_cards.py, t_cards.py) made ready for the page: each hold and each teammate's spot as a
radar pixel, each match by its short name. The view itself is ct_cards.js / ct_cards.css, inlined by formation_page.py. `hold_spots`: the same reading for
the other CT pages (a player's usual spot is his hold-based spot everywhere, and the transit areas never name a
setup)."""
from __future__ import annotations

from pathlib import Path

from src.data.map_transform import game_to_pixel
from src.report.playmatch_page import round_labels

HERE = Path(__file__).parent
CARDS_JS = HERE / "ct_cards.js"
CARDS_CSS = HERE / "ct_cards.css"


def page_data(res: dict) -> dict:
    """The page's copy of the result: heat points as [px, py, seconds, area], teammates' spots as [px, py, area],
    matches as "mouz m1"."""
    stems = sorted({m["demo"] for c in res["cards"] for m in c["matches"]})
    short = {s: lab.rsplit(" R", 1)[0] for s, lab in zip(stems, (round_labels([f"{s}:1" for s in stems])[f"{s}:1"]
                                                                 for s in stems))}
    cards = []
    for c in res["cards"]:
        heat = [[*(round(v, 1) for v in game_to_pixel(res["map"], x, y)), dur, area] for x, y, dur, area in c["heat"]]
        mates = [[*(round(v) for v in game_to_pixel(res["map"], x, y)), area] for x, y, area in c.get("mates", [])]
        matches = [m | {"label": short.get(m["demo"], m["demo"])} for m in c["matches"]]
        cards.append(c | {"heat": heat, "mates": mates, "matches": matches})
    return res | {"cards": cards}


def hold_spots(res: dict) -> dict:
    """The CT cards' reading the other pages show: the transit areas and, per player (steamid), his hold-based spot
    (`main`, held in `main_k` of his `n` rounds) and `no_spot` (rounds he held nowhere outside the transit areas)."""
    return {"transit": list(res["transit"]),
            "players": {c["id"]: {"name": c["name"], "main": c["main"], "main_k": c["main_k"], "n": c["n"],
                                  "no_spot": c["no_spot"]} for c in res["cards"]}}


def push_context(res: dict) -> dict:
    """What the CT pushes page takes from the cards: rounds with a push for the team and the other teams, each
    pusher's take / off label, and the cards' player-by-player comparison of both rates (its counts and verdict)."""
    vs = (res["team"]["all"].get("vs") or {})
    return {"rounds": res.get("push_rounds"), "kinds": res.get("push_kinds"),
            "vs": {k: {c: vs[k].get(c) for c in ("k", "n", "fk", "fn", "tag")} for k in ("take", "off") if vs.get(k)}}
