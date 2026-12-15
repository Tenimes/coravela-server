"""Hand labels for layer 2: which of the engine's claims are right, and the correct value when they are not.

One JSON file per demo in output/labels/<demo stem>.json, written by the replay's Tactics tab (server
`POST /labels`) and read by the scorer (validate.py):

    {"demo": stem, "rounds": {"<round>": {"<labeller>": {"updated": iso, "notes": str,
                                                          "fields": {key: {"verdict": "right" | "wrong",
                                                                           "engine": value, "value": value}}}}}}

`engine` is what the engine said when the field was labelled, `value` the labeller's correction (only for
"wrong"). The truth of a field is therefore `value` when wrong, else `engine`, and stays valid when the
engine changes later. Players are steamids (slots differ between halves and demos), times are seconds since
freeze end. Rounds are 0-based, as in the movement table and the replay's round selector.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from src import config
from src.layer2_round.round_reading import RoundReading
from src.layer2_round.set_plays import SetPlay

# key -> kind: "time" (seconds), "player" (steamid or None), "players" (list), "choice" (one of CHOICES[key]),
# "set" (the printed set play as its sorted core grenades: set ids change between fits, cores do not)
FIELDS: dict[str, str] = {
    "primary_site": "choice",
    "set_up_t": "time",
    "commit_t": "time",
    "hit_t": "time",
    "entry": "player",
    "lurkers": "players",
    "bomb": "player",
    "set_play": "set",
    "other_first": "choice",
}
CHOICES: dict[str, list[str]] = {
    "primary_site": ["A", "B", "none"],
    "other_first": ["none", "control", "pressure", "contact", "loud", "utility", "hit"],
}
# the engine's prior grades in the labellers' words (design section 9: control/default for "position")
_OTHER_FIRST = {"position": "control", "pressure": "pressure", "contact": "contact", "loud": "loud",
                "utility": "utility", "hit": "hit"}


def engine_fields(rd: RoundReading, sets: dict[str, SetPlay]) -> dict:
    """The engine's value for every labelled field of one round reading (`sets`: the fit's set plays by id)."""
    ep = rd.primary
    return {
        "primary_site": ep.site if ep is not None else "none",
        "set_up_t": rd.setup[0] if rd.setup is not None else None,
        "commit_t": rd.commit_t,
        "hit_t": ep.hit_t if ep is not None else None,
        "entry": rd.roles.entry,
        "lurkers": sorted(lurk.player for lurk in rd.roles.lurkers),
        "bomb": rd.roles.bomb,
        "set_play": sorted(sets[rd.set_id].core) if rd.set_id in sets else [],
        "other_first": _OTHER_FIRST.get(rd.prior.grade, "none") if rd.prior is not None else "none",
    }


def truth(label: dict):
    """The correct value of one labelled field."""
    return label.get("value") if label.get("verdict") == "wrong" else label.get("engine")


def labels_path(demo_stem: str) -> Path:
    return config.OUTPUT_DIR / "labels" / f"{demo_stem}.json"


def load_labels(demo_stem: str) -> dict:
    path = labels_path(demo_stem)
    if not path.exists():
        return {"demo": demo_stem, "rounds": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_round_label(demo_stem: str, rnd: int, labeller: str, fields: dict, notes: str = "") -> dict:
    """Store one labeller's labels for one round (replacing that labeller's earlier ones) and return the file.
    ValueError when no claim is marked right or wrong: an empty record would count the round as labelled."""
    clean = {k: v for k, v in fields.items()
             if k in FIELDS and isinstance(v, dict) and v.get("verdict") in ("right", "wrong")}
    if not clean:
        raise ValueError("mark at least one claim right or wrong")
    data = load_labels(demo_stem)
    data["rounds"].setdefault(str(int(rnd)), {})[labeller] = {
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "notes": notes, "fields": clean}
    path = labels_path(demo_stem)
    path.parent.mkdir(parents=True, exist_ok=True)
    # written to a temporary file first, so a crash mid-write never leaves half a label file
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)
    return data
