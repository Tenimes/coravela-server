"""The tactical board as a round the app's replay plays (designs/chat_design.md section 5d): a laid-out board
(src/app/chat/board.py) becomes a synthetic round packed by the viewer's own packer (src/viewer/pack.pack_round), so
the shared replay draws it as any round, with nothing drawn of its own:

  - each token is a player (its name, else "T1" / "CT2"), sampled on the replay's clock (config.SAMPLE_HZ): it holds
    its spot for config.CHAT_BOARD_HOLD_SEC, then walks its NavMesh route to its spot in the next frame at a
    rifle's running pace (a lurk walking); a token missing from a later frame is dead from that frame on;
  - each grenade is the replay's own grenade event, thrown by its token on arrival when it has a `from`, flying
    straight, lasting the game's time (config.GAME_LIFE_SEC);
  - the frames are the replay's marks on the seek bar, at the moment each frame is reached;
  - an arrow's style (lurk, fake, rotate, push) is a "move" highlight on its walk, a note a "who" ring on its token
    or a "nade" label on its grenade (src/report/highlights.py's items).

The round is served by the app's rounds API under the demo stem `board-<hash>` (round 1), from the team's
chat_boards folder: `save` writes it, `load` reads it (src/app/api/rounds.py)."""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from src import config

PREFIX = "board-"
FOLDER = "chat_boards"


def make(board: dict) -> dict:
    """{payload (the rounds API's answer for the board's round), marks, hl, demo}: `board` as board.build lays it
    out (game units)."""
    from src.app import workspace
    from src.data.map_transform import coord_transform
    from src.viewer import pack
    game = workspace.game_map(board["map"])
    times = frame_times(board)
    grid = np.arange(0.0, times["end"] + 1e-9, 1.0 / config.SAMPLE_HZ)
    mv = samples(board, times, grid)
    utils, nades = grenades(board, times)
    meta = pd.DataFrame([{"round": 0, "team_T": "", "team_CT": "", "score_T": 0, "score_CT": 0, "winner_side": ""}])
    bundle = SimpleNamespace(meta=meta, c4=[], kills=[], utils=utils,
                             events={"spotted": [], "hurt": [], "shots": [], "blind": []})
    wep = [""]
    # the clock is the board's own: a board of grenades only has no player rows to take it from
    packed = pack.pack_round(bundle, mv, 0, coord_transform(game), wep) | {
        "weapons": wep, "n": len(grid), "t": pack._b64(np.round(grid * 1000), "<i4")}
    # the team panels show a player's health only where a moment's row gave it (replay_hud.js); the rest is made up
    real = {slots(board["frames"])[t["id"]] for f in board["frames"] for t in f["tokens"] if t.get("hp") is not None}
    for p in packed["players"]:
        p["hp_known"] = p["slot"] in real
    blob = base64.b64encode(gzip.compress(json.dumps(packed, separators=(",", ":")).encode("utf-8"), 9)).decode("ascii")
    demo = PREFIX + hashlib.sha1(blob.encode("ascii")).hexdigest()[:12]
    label = board.get("caption") or "The board"
    payload = {"key": f"{demo}:1", "demo": demo, "round": 1, "map": game, "side": None, "label": label, "buy": None,
               "end": None, "won": None, "blob": blob, "kill_icons": {}}
    marks = [{"t": round(t, 2), "label": lab or f"Step {k + 1}"} for k, (t, lab) in enumerate(zip(times["at"],
                                                                                                    board["labels"]))]
    return {"payload": payload, "demo": demo, "marks": marks, "hl": highlights(board, times, nades)}


SIGN = {"sketch": ("Sketch", "Sketch: an illustration of the idea, not counted from their rounds."),
        "data": ("From the data", "From the data: every piece stands where a round put it; those rounds follow in "
                                  "the list.")}


def shown(board: dict, index: dict, title: str | None = None) -> dict:
    """What the page gets for a board: the board's words and badge, `payload` (the route stores it, the rounds API
    serves it) and `replay`, the shared replay's open() options: the board's round with its frames as marks and
    its highlights, then the rounds a data board stands on (a moment's at its second). For the page's editor
    (components/chat_edit.js): `edit`, the board as a spec of pins (board.pinned), and `layout` (below). `title`:
    the replay's title when the board has no caption (a play's name: the code's words, not the board's)."""
    from src.app.chat.board import pinned
    made = make(board)
    sign, sentence = SIGN[board["badge"]]
    real = []
    for r in board["rounds"]:
        info = index.get(r["key"]) or {}
        stem, n = r["key"].rsplit(":", 1)
        real.append({"demo": info.get("match", stem), "round": int(info.get("round", n)),
                     **({"label": info["label"]} if info.get("label") else {}),
                     **({"t0": r["t"], "marks": [{"t": r["t"], "label": "the board"}]} if r.get("t") is not None else {})})
    name = board.get("caption") or title or "The board"
    first = {"demo": made["demo"], "round": 1, "label": name, "marks": made["marks"],
             "highlights": made["hl"], "invented": True}
    keep = ("spec", "map", "badge", "sketch_why", "caption", "routed", "rounds", "results")
    return {**{k: board[k] for k in keep}, "payload": made["payload"], "edit": pinned(board), "layout": layout(board),
            "replay": {"map": made["payload"]["map"], "title": name, "sign": sign,
                       "sentence": sentence, "rounds": [first, *real]}}


def layout(board: dict) -> list[dict]:
    """Per frame, where its pieces are on the radar (pixels) and the second of the board's round that shows the
    frame at rest (its grenades down, nobody walking yet): what the page's editor picks a piece up by."""
    from src.app import workspace
    from src.data.map_transform import game_to_pixel
    game = workspace.game_map(board["map"])
    px = lambda p: [round(v, 1) for v in game_to_pixel(game, float(p[0]), float(p[1]))]  # noqa: E731
    rest = config.CHAT_BOARD_HOLD_SEC - 1.0 / config.SAMPLE_HZ
    return [{"t": round(at + rest, 3),
             "tokens": [{"id": t["id"], "side": t["side"], "name": t["name"], "px": px(t["xy"])} for t in f["tokens"]],
             "utility": [{"kind": u["kind"], "px": px(u["xy"])} for u in f["utility"]]}
            for at, f in zip(frame_times(board)["at"], board["frames"])]


# ── the clock ────────────────────────────────────────────────────────────────────────────────────────────────────
def frame_times(board: dict) -> dict:
    """{at: when each frame is reached, start: when its tokens leave for it (None for the first), arrive: {k: {id:
    t}}, end}: frame k is reached once its slowest walker arrives."""
    at, start, arrive = [0.0], [None], {}
    for k in range(1, len(board["frames"])):
        go = at[-1] + config.CHAT_BOARD_HOLD_SEC
        arrive[k] = {tid: go + _length(m["path"]) / _speed(m["style"]) for tid, m in board["moves"][k].items()}
        start.append(go)
        at.append(max([go + config.CHAT_BOARD_MIN_MOVE_SEC, *arrive[k].values()]))
    return {"at": at, "start": start, "arrive": arrive, "end": at[-1] + config.CHAT_BOARD_END_SEC}


def _speed(style: str) -> float:
    return config.CHAT_BOARD_WALK_U_S if style == "lurk" else config.CHAT_BOARD_RUN_U_S


def _length(path: list) -> float:
    p = np.asarray(path, dtype=float)
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) if len(p) > 1 else 0.0


def along(path: list, d: float) -> tuple[float, float]:
    """The point `d` game units along a polyline (its end past it)."""
    p = np.asarray(path, dtype=float)
    seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
    for i, s in enumerate(seg):
        if d <= s and s > 0:
            return tuple(p[i] + (p[i + 1] - p[i]) * (d / s))
        d -= s
    return tuple(p[-1])


# ── the players ──────────────────────────────────────────────────────────────────────────────────────────────────
COLUMNS = ("round", "second_in_round", "slot", "steamid", "name", "side", "X", "Y", "is_alive", "is_walking", "yaw",
           "health")


def samples(board: dict, times: dict, grid: np.ndarray) -> pd.DataFrame:
    """The movement table pack_round reads: one row per token per sample of the grid, from the frame he first
    stands in to the end (dead from the first later frame he is missing from)."""
    frames, at = board["frames"], np.asarray(times["at"])
    rows = []
    slot = slots(frames)
    for tid, (side, name) in _players(frames).items():
        here = [next((t for t in f["tokens"] if t["id"] == tid), None) for f in frames]
        first = next(k for k, t in enumerate(here) if t is not None)
        k_of = np.searchsorted(at, grid, side="right") - 1          # the frame each sample belongs to
        x, y, walk = _walk(board, times, tid, here, grid, k_of)
        alive = np.array([here[k] is not None for k in k_of])
        health = np.array([100 if here[k] is None or here[k].get("hp") is None else int(here[k]["hp"]) for k in k_of])
        keep = grid >= at[first]
        yaw = _yaw(x, y)
        # the replay writes a player's slot on his marker and his name beside it
        rows.append(pd.DataFrame({"round": 0, "second_in_round": grid[keep], "slot": slot[tid], "steamid": name,
                                  "name": name,
                                  "side": side, "X": x[keep], "Y": y[keep], "is_alive": alive[keep],
                                  "is_walking": walk[keep], "yaw": yaw[keep], "health": health[keep]}))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=list(COLUMNS))


def slots(frames: list[dict]) -> dict[str, str]:
    """Each token's slot, the mark on his disc: a short name as it is ("T1", "CT2"); a player's name, which does not
    fit the disc, his number among the board's tokens, as the replay numbers a round's players."""
    return {tid: name if len(name) <= 3 else str(k + 1) for k, (tid, (_, name)) in enumerate(_players(frames).items())}


def _players(frames: list[dict]) -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    for f in frames:
        for t in f["tokens"]:
            out.setdefault(t["id"], (t["side"], t["name"]))
    return out


def _walk(board: dict, times: dict, tid: str, here: list, grid: np.ndarray, k_of: np.ndarray):
    """x, y (game units) and walking per sample: at his spot of the frame, or on his way to the next one."""
    x, y, walk = np.zeros(len(grid)), np.zeros(len(grid)), np.zeros(len(grid), dtype=bool)
    last = None
    for i, (t, k) in enumerate(zip(grid, k_of)):
        spot = here[k]["xy"] if here[k] is not None else last
        nxt = k + 1
        m = board["moves"][nxt].get(tid) if nxt < len(board["moves"]) else None
        if m is not None and t >= times["start"][nxt]:
            d = (t - times["start"][nxt]) * _speed(m["style"])
            spot = along(m["path"], d)
            walk[i] = m["style"] == "lurk" and d < _length(m["path"])
        if spot is None:
            spot = next(h["xy"] for h in here if h is not None)
        x[i], y[i] = spot
        last = spot
    return x, y, walk


def _yaw(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Facing the way he walks; standing, the way he last walked (or will first walk)."""
    dx, dy = np.diff(x, prepend=x[0]), np.diff(y, prepend=y[0])
    moving = np.hypot(dx, dy) > 1e-3
    yaw = pd.Series(np.where(moving, np.degrees(np.arctan2(dy, dx)), np.nan)).ffill().bfill().fillna(0.0)
    return yaw.to_numpy()


# ── the grenades, the highlights ─────────────────────────────────────────────────────────────────────────────────
def grenades(board: dict, times: dict) -> tuple[list[dict], list[list[dict]]]:
    """The round's grenades as the bundle's utility records (radar pixels, src/events/utility.py's fields) and, per
    frame, each one's kind, thrower, throw and landing (for its note's highlight)."""
    from src.app import workspace
    from src.data.map_transform import game_to_pixel
    game = workspace.game_map(board["map"])
    px = lambda p: [round(v, 1) for v in game_to_pixel(game, float(p[0]), float(p[1]))]  # noqa: E731
    out, per, slot = [], [], slots(board["frames"])
    for k, f in enumerate(board["frames"]):
        mine = []
        for i, u in enumerate(f["utility"]):
            thrown = times["at"][k] + i * config.CHAT_BOARD_STAGGER_SEC
            src = u["from"] or u["xy"]
            lo, hi = config.CHAT_BOARD_FLIGHT_SEC
            fly = float(np.clip(np.hypot(src[0] - u["xy"][0], src[1] - u["xy"][1]) / config.CHAT_BOARD_THROW_U_S,
                                lo, hi)) if u["from"] else 0.0
            land = thrown + fly
            (x0, y0), (x1, y1) = px(src), px(u["xy"])
            by = next((t for t in f["tokens"] if t["id"] == u["thrower"]), None)
            out.append({"round": 0, "type": u["kind"], "slot": slot[by["id"]] if by else None,
                        "side": by["side"] if by else None, "t0": round(thrown, 3),
                        "t": round(land, 3), "t_end": round(land + config.GAME_LIFE_SEC.get(u["kind"], 0.0), 3),
                        "x0": x0, "y0": y0, "x": x1, "y": y1,
                        "bounces": [{"x": x0, "y": y0, "t": thrown}, {"x": x1, "y": y1, "t": land}]})
            mine.append({"kind": u["kind"], "thrower": u["thrower"], "throw": thrown, "land": land})
        per.append(mine)
    return out, per


def highlights(board: dict, times: dict, nades: list[list[dict]]) -> list[dict]:
    """The replay's highlight items (src/report/highlights.py): an arrow's style on its walk ("move"), a note on its
    token ("who") or its grenade ("nade"); players by their names on the replay."""
    name = {t["id"]: t["name"] for f in board["frames"] for t in f["tokens"]}
    out = []
    for k in range(1, len(board["frames"])):
        for tid, m in board["moves"][k].items():
            if m["style"] != "run":
                out.append({"k": "move", "t": round(times["start"][k], 2), "t1": round(times["arrive"][k][tid], 2),
                            "label": m["style"], "to": [name[tid]]})
    for k, f in enumerate(board["frames"]):
        for n in f["notes"]:
            if n["token"] is not None:
                out.append({"k": "who", "t": round(times["at"][k], 2), "label": n["text"], "to": [name[n["token"]]]})
            else:
                g = nades[k][n["utility"]]
                out.append({"k": "nade", "t": round(g["land"], 2), "label": n["text"], "nade": g["kind"],
                            "land": round(g["land"], 2), "throw": round(g["throw"], 2),
                            "by": [name[g["thrower"]]] if g["thrower"] else []})
    return out


# ── where the rounds API finds it ────────────────────────────────────────────────────────────────────────────────
def is_board(stem: str) -> bool:
    tail = stem[len(PREFIX):]
    return stem.startswith(PREFIX) and bool(tail) and all(c in "0123456789abcdef" for c in tail)


def _path(team_id: str, stem: str) -> Path:
    from src.app import workspace
    return workspace.team_dir(workspace.safe(team_id)) / FOLDER / f"{workspace.safe(stem)}.json"


def save(team_id: str, payload: dict) -> None:
    """The board's round in the team's folder (its name is its content's hash: the same board is one file)."""
    path = _path(team_id, payload["demo"])
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def load(team_id: str, stem: str) -> dict:
    """The board's round as the rounds API answers it; KeyError when there is none."""
    path = _path(team_id, stem)
    if not is_board(stem) or not path.exists():
        raise KeyError(f"no board {stem}")
    return json.loads(path.read_text(encoding="utf-8"))
