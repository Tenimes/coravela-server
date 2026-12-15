"""Real playback for play matching's review page (src/report/playmatch_page.py, playmatch_player.js): each play's
rounds as a compact track embedded in the page, so a pane replays the round as it happened, at the game's own pace and
on its clock (written for the coach brief, now in archive/).

Per round: every player every 1/BRIEF_TRACK_HZ s (radar pixels x POS_SCALE and alive, src/viewer/pack.coarse_track,
the viewer's own packing), the team's players flagged (every player on the roster's side: a stand-in such as FUT's
lauNX plays for the team, so its rounds show five, not four), every grenade as the replay's renderer draws it (radar.js
drawUtils: thrown, its flight, where and when it went off, how long it lasted), the plant (and how the bomb ended:
defused or exploded), the kills (who killed whom, by player index) and the bomb's carriers and drops (the overlay,
overlay.js, draws both sides and these events). Times are seconds since
freeze end, as everywhere (src/clock.py). A round is ~25 KB, so the page carries a play's every round offline.
"""
from __future__ import annotations

import json

from src import config
from src.pipeline import coord_transform
from src.viewer.pack import POS_SCALE, coarse_track, round_events

FLIGHT_EVERY = 2                    # a grenade's flight keeps every 2nd point (the bundle's are 8 Hz; the pace is kept)


def _flight(path: list[list[float]]) -> list[list[float]]:
    kept = path[::FLIGHT_EVERY] + (path[-1:] if (len(path) - 1) % FLIGHT_EVERY else [])
    return [[round(x), round(y), round(t, 2)] for x, y, t in kept]


def _util(g: dict) -> dict | None:
    """One grenade in radar.js's utils shape (type, side, t0 thrown, t went off, from, to, flight, life)."""
    if g["t"] is None or g["to"][0] is None:
        return None
    life = g["t1"] - g["t"] if g.get("t1") is not None and g["t1"] > g["t"] else None
    return {"type": g["kind"], "side": g["side"], "t0": None if g["t0"] is None else round(g["t0"], 2),
            "t": round(g["t"], 2), "x0": None if g["from"][0] is None else round(g["from"][0]),
            "y0": None if g["from"][1] is None else round(g["from"][1]), "x": round(g["to"][0]), "y": round(g["to"][1]),
            "path": _flight(g["path"]), "life": None if life is None else round(life, 2)}


def round_track(bundle, rnd: int, roster: set[str], transform: tuple) -> dict:
    """One round (0-based `rnd`) for the player."""
    rmv = bundle.mv[bundle.mv["round"] == rnd]
    end = float(rmv["second_in_round"].max())
    track = coarse_track(rmv, transform, end, config.BRIEF_TRACK_HZ)
    c4 = [c for c in bundle.c4 if c.get("round") == rnd]
    plant = next((c for c in c4 if c.get("type") == "planted"), None)
    events = round_events(bundle, rnd)
    utils = [u for u in map(_util, events["grenades"]) if u]
    side = next((p["side"] for p in track["players"] if p["steamid"] in roster), None)
    meta = bundle.meta.set_index("round").loc[rnd]
    at = {p["slot"]: i for i, p in enumerate(track["players"])}
    winner = str(meta.get("winner_side", ""))
    return {"end": round(end, 2), "n": track["n"], "side": side,         # the team's side, its buy and the result
            "buy": str(meta.get(f"round_type_{side}", "") or "") or None if side else None,
            "won": str(meta.get("winner_side", "")) == side if side else None,
            "players": [{"name": p["name"], "side": p["side"], "team": side is not None and p["side"] == side,
                         "x": p["x"], "y": p["y"], "a": p["a"]} for p in track["players"]],
            "plant": None if plant is None else {"t": round(float(plant["t0"]), 2), "x": round(plant["x"]),
                                                 "y": round(plant["y"]), **_bomb_end(plant, winner)},
            "utils": utils,
            "kills": [[round(float(k["t"]), 2), at.get(str(k["attacker"]), -1), at[str(k["victim"])]]
                      for k in events["kills"] if str(k.get("victim")) in at],
            "bomb": {"carry": [[round(float(c["t0"]), 2), round(float(c["t1"]), 2), at[str(c["slot"])]]
                               for c in c4 if c["type"] == "carried" and str(c.get("slot")) in at],
                     "drop": [[round(float(c["t0"]), 2), round(float(c["t1"]), 2), round(c["x"]), round(c["y"])]
                              for c in c4 if c["type"] == "dropped"]}}


def _bomb_end(plant: dict, winner: str) -> dict:
    """How a planted bomb ended and when: defused (the CTs won after the plant: only a defuse does that), exploded
    (the Ts won and it ran its timer), else open (the Ts won by killing the CTs first)."""
    t0, t1 = float(plant["t0"]), plant.get("t1")
    if t1 is None:
        return {"t1": None, "end": None}
    end = ("defused" if winner == "CT" else
           "exploded" if winner == "T" and float(t1) - t0 >= config.GAME_BOMB_SEC - 1.0 else None)
    return {"t1": round(float(t1), 2), "end": end}


def tracks(bundles: list, keys: set[str], roster: set[str]) -> dict[str, dict]:
    """The rounds behind `keys` ("demo stem:round", round 1-based as the report's keys) that these bundles hold."""
    by_stem = {b.demo_path.stem: b for b in bundles}
    out = {}
    for key in sorted(keys):
        stem, n = key.rsplit(":", 1)
        b = by_stem.get(stem)
        if b is not None and (b.mv["round"] == int(n) - 1).any():
            out[key] = round_track(b, int(n) - 1, roster, coord_transform(b.map_name))
    return out


def payload(rounds: dict[str, dict], labels: dict[str, str], util_icons: dict[str, str]) -> str:
    """The page's data block: the rounds with their labels, and what the player needs to draw and to tell the time
    as src/clock.py does (the round timer, a sample's tolerance at the plant)."""
    data = {"hz": config.BRIEF_TRACK_HZ, "pos_scale": POS_SCALE, "round_time": config.GAME_ROUND_TIME_SEC,
            "plant_tol": 1.0 / config.TACTICS_SAMPLE_HZ, "icons": util_icons,
            "rounds": {k: {**r, "label": labels.get(k, k)} for k, r in rounds.items()}}
    # '</' cannot end the script element from inside a string
    return json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
