"""The coach's own board (designs/chat_design.md section 5e): what the Ask chat's inline map builds and sends.

It is the tactical board's spec (src/app/chat/board.py), written by the page's editor instead of the model: a piece
put by hand is a pin ("@x,y" in radar pixels, written out here with its region), checked and laid out by the same
`board.build` and made a round for the replay by the same `board_round.shown`, so the coach's board is drawn, badged
and stored exactly as the model's. Nothing here lays out or draws.

    build(team, facts, spec, moment?)  the coach's spec as the page shows it (board_round.shown's answer, its packed
                                       round stored for the rounds API); `moment` ({demo, round, t}) when pieces
                                       stand on a replay moment's rows ("r1|<player>": a play's setup)
    kit(team, facts)                   what the editor offers: the maps with regions, the roster's names, the limits
                                       and the team's plays (formation types per side at the result's own setting,
                                       results/<map>/formation_<side>.json: each one's medoid round and setup moment)
    play(team, facts, map, side, n)    a play on the board: the scouted team's living players of the type's medoid
                                       round at its setup moment, each standing on that moment's own row, so the
                                       badge is "data" by board.py's rule and the round follows it in the replay
    intro(spec)                        the words that bring the coach's board to the model with the question

A request the board cannot be built from raises board.BoardError (the route's 400) or moment.MomentError."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from src import config
from src.app import workspace
from src.app.chat import board as boards
from src.app.chat import board_round, moment, query

SIDES = ("T", "CT")
SIDE_WORDS = {"T": "T side", "CT": "CT side"}


def _own_words(raw: str, names: list[str]) -> tuple[str, list[str]]:
    """The coach's own words on his own board are his: shown as written, nothing to verify."""
    return raw, []


def build(team_id: str, facts: query.Facts, spec: object, at: dict | None = None, title: str | None = None) -> dict:
    """The coach's board as the page shows it; `at` a parsed moment (moment.parse) its references read."""
    m = moment.load(team_id, facts, at) if at else None
    laid = boards.build(spec, dict(m["results"]) if m else {}, facts, _own_words, raw=True)
    out = board_round.shown(laid, facts.index, title)
    board_round.save(team_id, out.pop("payload"))
    return out


def kit(team_id: str, facts: query.Facts) -> dict:
    team = workspace.load_team(workspace.safe(team_id)) or {}
    known = {str(x).lower(): str(x) for t in facts.tables if facts.has(t, "player")
             for x in facts.column(t, "player").levels}
    roster = [known[str(p.get("name", "")).lower()] for p in team.get("roster", [])
              if str(p.get("name", "")).lower() in known]
    maps = [m for m in facts.maps or [] if boards.geo(m) is not None]
    return {"maps": maps, "players": roster, "plays": [p for m in maps for side in SIDES for p in plays(team_id, m, side)],
            "limits": {"frames": config.CHAT_BOARD_MAX_FRAMES, "tokens": config.CHAT_BOARD_MAX_TOKENS,
                       "utility": config.CHAT_BOARD_MAX_UTILITY}}


def plays(team_id: str, map_key: str, side: str) -> list[dict]:
    """The team's plays on one side of a map, biggest first: {map, side, n (the type's index), name (its setup in
    words), rounds (how many of their rounds are of it), key and t (its medoid round, its setup moment)}."""
    path = workspace.result_path(team_id, map_key, "formation", side)
    if not path.is_file():
        return []
    out = []
    for n, (medoid, size) in enumerate(_types(path, path.stat().st_mtime)):
        if size >= config.CHAT_PLAY_MIN_ROUNDS and medoid.get("setup_t") is not None:
            out.append({"map": map_key, "side": side, "n": n, "name": str(medoid.get("setup_words") or f"type {n + 1}"),
                        "rounds": size, "key": medoid["key"], "t": float(medoid["setup_t"])})
    return sorted(out, key=lambda p: -p["rounds"])[:config.CHAT_PLAYS_MAX]


@lru_cache(maxsize=16)
def _types(path: Path, mtime: float) -> tuple:
    """A formation result's types at its own setting: each one's medoid play and size (cached per file version)."""
    result = json.loads(path.read_text(encoding="utf-8"))
    try:
        types = result["types"][result["lambdas"].index(result["lambda"])]
        return tuple(({k: result["plays"][t["medoid"]].get(k) for k in ("key", "setup_t", "setup_words")},
                      len(t["members"])) for t in types)
    except (KeyError, ValueError, IndexError, TypeError):
        return ()


def play(team_id: str, facts: query.Facts, map_key: object, side: object, n: object) -> dict:
    """{board, moment, play}: play `n` of `side` on `map_key` on the board (module doc)."""
    if side not in SIDES or isinstance(n, bool) or not isinstance(n, int) or not isinstance(map_key, str):
        raise boards.BoardError('a play is {"map": "<map>", "side": "T" or "CT", "n": <its index>}')
    found = next((p for p in plays(team_id, workspace.safe(map_key), side) if p["n"] == n), None)
    if found is None:
        raise boards.BoardError(f"no play {n} on the {SIDE_WORDS[side]} of {map_key}")
    stem, rnd = found["key"].rsplit(":", 1)
    at = moment.parse({"demo": stem, "round": int(rnd), "t": found["t"]})
    m = moment.load(team_id, facts, at)
    cols = m["results"]["r1"]["columns"]
    own = [r[0] for r in m["results"]["r1"]["rows"] if r[cols.index("team")] == "us" and r[cols.index("alive")]]
    spec = {"map": map_key, "frames": [{"tokens": [{"at": f"r1|{name}"} for name in own]}]}
    title = f"{facts.team or 'Their'} {SIDE_WORDS[side]}: {found['name']}"
    return {"board": build(team_id, facts, spec, at, title), "moment": {**at, "label": m["label"]},
            "play": {**found, "title": title}}


def intro(spec: dict) -> str:
    """The words that bring the coach's board to the model, before the question (the spec follows as JSON)."""
    return ("The coach built a board on the map and is asking about it. It is the coach's own sketch (unless every "
            "piece stands on a row of this turn's results), written in the board format you write. A position "
            "\"<region>@<x>,<y>\" is a spot the coach chose by hand, in that region: read the region, and copy the "
            "whole string unchanged to leave a piece exactly there (never write such a position of your own; to move "
            "a piece, give a region name). To answer with a changed board (\"what if ...\", \"how would they "
            "react\"), return the whole board in `show`, the coach's pieces kept unless the answer moves them; the "
            "page shows it in the same map and the coach can go on editing it. Count from the facts where they can "
            "answer (who holds these regions, where their grenades land), and say plainly what is only the sketch.\n\n"
            f"The coach's board: {json.dumps(spec, ensure_ascii=False, separators=(',', ':'))}")
