"""Round tracks for the app's replay (src/app/static/components/replay.js), one round at a time, on request.

GET /rounds/<team>/<demo stem>/<round>  one round (1-based) of a workspace demo: the reviewer's packed round (gzip +
                                        base64 of src/viewer/pack.pack_round, review_rounds.packed: the blob the
                                        indicator page embeds) with what the round strip and the overlay need beside it
                                        (label, the team's side, its buy, the plant's site, won, how the round ended:
                                        the game's reason), each player's kills, deaths and assists in the match's
                                        earlier rounds (kda, by steamid), the match's rounds for the strip (match:
                                        each one's number, the team's side, won, how) and its kill icons
GET /rounds/batch?team=<team>&rounds=<demo>:<round>,...
                                        up to BATCH_MAX of those in one answer ({rounds, missing}): the replay loads a
                                        player's hundred rounds in a few requests, the ones on screen first
GET /rounds/matches/<team>              the team's demos for the Replay tab (opponent, date, score, map), newest first
GET /rounds/match/<team>/<demo stem>    that demo's rounds: each one's side, buys, score before it, plant site, result
GET /rounds/config                      what the reviewer and the overlay need besides the rounds (page_config, the
                                        lead / mark / trail / overlay seconds, the track rate)
GET /rounds/radar/<map>[?level=lower]   the map's radar image (the lower floor's of a two-floor map)
GET /rounds/lib/<renderer.js|renderer.css>
                                        the existing renderer as one classic script (words.js, radar_host.js around
                                        radar.js, round_decode.js, highlight.js, round_colours.js, review.js:
                                        makeRadar, makeReviewer, ...) and their styles: assembled, because radar.js
                                        lives inside radar_host.js's closure (the server's /lib/ serves files as they are)

A demo stem `board-<hash>` (round 1) is an Ask chat board's own round, read from the team's chat_boards folder
(src/app/chat/board_round.py), so the replay plays a board as any round.

A demo is packed whole on its first request (one bundle load) and kept under output/.cache, keyed by the demo and the
code that packs it, so a warm request reads no demo. A published bundle (src/app/publish.py, workspace.served())
answers every round and match from its files (workspace.rounds_file): no demo, no packing.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import pickle
import threading
from collections import Counter
from functools import lru_cache
from pathlib import Path

from src import config
from src.app import workspace
from src.app.chat import board_round
from src.data import floors
from src.pipeline import coord_transform, load_demo_bundle
from src.replay.builder import kill_icons
from src.report import highlights, review_rounds
from src.report.glossary import words_js
from src.report.overlay import COLOURS_JS, OVERLAY_CSS
from src.report.playmatch_page import round_labels
from src.theme import tokens_css
from src.viewer import pack
from src.viewer.page import DECODE_JS, HIGHLIGHT_CSS, HIGHLIGHT_JS, renderer
from src.parsing.stamp import demo_stamp

RADAR_CSS = config.BASE_DIR / "src" / "replay" / "radar.css"
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()
_MEMO: dict[Path, dict] = {}
BATCH_MAX = 48                     # rounds in one batch answer (~50 KB each)


# ── where things are ─────────────────────────────────────────────────────────────────────────────────────────────
def _team(team_id: str) -> dict:
    team = workspace.load_team(workspace.safe(team_id))
    if team is None:
        raise FileNotFoundError(f"no team {team_id!r}")
    return team


def _demo_path(team_id: str, team: dict, stem: str) -> Path:
    """The team's demo with this stem (its copy in demos/, else the file its entry references)."""
    for d in team.get("demos", []):
        if Path(d.get("file", "")).stem == stem:
            path = workspace.demo_path(team_id, d)
            if path.exists():
                return path
    raise FileNotFoundError(f"no demo {stem!r} in team {team_id!r}")


def _stems(team: dict) -> list[str]:
    return sorted({Path(d["file"]).stem for d in team.get("demos", []) if d.get("file")})


# ── a demo's rounds, packed once ─────────────────────────────────────────────────────────────────────────────────
def _cache_file(demo: Path) -> Path:
    """Keyed by the demo and only the code that makes the cached data (pack.py, review_rounds.packed, _pack_demo,
    _kda_before): an edit to this module's answers, the labels or the reviewer's page keeps every demo's packed rounds
    (hashing whole files made any such edit re-pack every demo on its next open, one demo after another)."""
    h = hashlib.sha1(demo_stamp(demo).encode())
    h.update(_packing_code())
    return config.OUTPUT_DIR / ".cache" / f"app_rounds_{demo.stem}_{h.hexdigest()[:12]}.pkl"


@lru_cache(maxsize=1)
def _packing_code() -> bytes:
    h = hashlib.sha1(Path(pack.__file__).read_bytes())
    for fn in (review_rounds.packed, _pack_demo, _kda_before):
        h.update(inspect.getsource(fn).encode())
    return h.digest()


def demo_rounds(demo: Path) -> dict:
    """{"map", "rounds": {round 1-based: {blob, killed, sides, buy: {T, CT}, site, winner, reason, kda}}} for every round
    of the demo."""
    cache = _cache_file(demo)
    if cache in _MEMO:
        return _MEMO[cache]
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(str(demo.resolve()), threading.Lock())
    with lock:                         # the replay prefetches: one bundle load per demo however many ask at once
        if cache in _MEMO:
            return _MEMO[cache]
        if cache.exists():
            with open(cache, "rb") as f:
                out = pickle.load(f)
        else:
            out = _pack_demo(demo)
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_suffix(".tmp")
            with open(tmp, "wb") as f:
                pickle.dump(out, f, protocol=pickle.HIGHEST_PROTOCOL)
            tmp.replace(cache)
        _MEMO[cache] = out
        return out


def _pack_demo(demo: Path) -> dict:
    from src.viewer.build import _site_finder      # the plant's site by the region editor's groups (the viewer's)
    bundle = load_demo_bundle(demo)
    wep, transform, site_of = pack.weapons(bundle.mv), coord_transform(bundle.map_name), _site_finder(bundle.map_name)
    meta = bundle.meta.set_index("round")
    kda = _kda_before(bundle)
    rounds = {}
    for rnd in sorted(int(r) for r in bundle.mv["round"].unique()):
        blob, killed = review_rounds.packed(bundle, rnd, transform, wep)
        m = meta.loc[rnd] if rnd in meta.index else {}
        plant = next((c for c in bundle.c4 if c.get("round") == rnd and c.get("type") == "planted"), None)
        rmv = bundle.mv[bundle.mv["round"] == rnd]
        rounds[rnd + 1] = {"blob": blob, "killed": killed,
                           "sides": {str(k): str(v) for k, v in rmv.groupby("steamid")["side"].first().items()},
                           "buy": {s: str(m.get(f"round_type_{s}", "") or "") or None for s in ("T", "CT")},
                           "site": site_of(plant.get("world")) if plant else None,
                           "winner": str(m.get("winner_side", "") or "") or None,
                           "reason": str(m.get("end_reason", "") or "") or None, "kda": kda.get(rnd, {})}
    return {"map": bundle.map_name, "rounds": rounds}


def _kda_before(bundle) -> dict[int, dict[str, list[int]]]:
    """Before each round (0-based), each player's kills, deaths and assists over the match's earlier rounds, by
    steamid: a kill and its assist count against an enemy only, a death always (the scoreboard's way, team kills not
    taken off)."""
    first = bundle.mv.groupby(["round", "slot"])["steamid"].first()
    who = {(int(r), str(slot)): str(sid) for (r, slot), sid in first.items()}
    helped = {(a["round"], a["t"], a["victim"]): a["assister"] for a in bundle.events.get("assists", [])}
    by_round: dict[int, list[dict]] = {}
    for k in bundle.kills:
        by_round.setdefault(int(k["round"]), []).append(k)
    total: dict[str, list[int]] = {}
    out: dict[int, dict[str, list[int]]] = {}

    def add(rnd: int, slot, i: int) -> None:
        sid = who.get((rnd, str(slot)))
        if sid:
            total.setdefault(sid, [0, 0, 0])[i] += 1
    for rnd in sorted(int(r) for r in bundle.mv["round"].unique()):
        out[rnd] = {sid: list(v) for sid, v in total.items()}
        for k in by_round.get(rnd, []):
            add(rnd, k["victim"], 1)
            if k.get("attacker_side") and k.get("victim_side") and k["attacker_side"] != k["victim_side"]:
                add(rnd, k["attacker"], 0)
                add(rnd, helped.get((rnd, k["t"], k["victim"])), 2)
    return out


def _team_side(sides: dict[str, str], roster: set[str]) -> str | None:
    """The side the team's players (roster steamids, stand-ins too) were on in this round."""
    found = Counter(side for sid, side in sides.items() if sid in roster)
    return found.most_common(1)[0][0] if found else None


@lru_cache(maxsize=None)
def _kill_icon(weapon: str) -> dict[str, str]:
    return kill_icons([{"weapon": weapon}])


def _payload(team_id: str, team: dict, key: str, labels: dict[str, str]) -> dict:
    stem, n = key.rsplit(":", 1)
    if not n.isdigit():
        raise ValueError(f"not a round: {key!r}")
    if workspace.served():
        return _published(team_id, team, stem, f"{int(n)}.json")
    data = demo_rounds(_demo_path(team_id, team, workspace.safe(stem)))
    r = data["rounds"].get(int(n))
    if r is None:
        raise KeyError(f"no round {n} in {stem}")
    roster = {str(p["steamid"]) for p in team.get("roster", []) if p.get("steamid")}
    side = _team_side(r["sides"], roster)
    return {"key": key, "demo": stem, "round": int(n), "map": data["map"], "side": side, "label": labels.get(key, key),
            "team_name": team.get("name") or team_id, "roster": sorted(roster),
            "buy": r["buy"].get(side) if side else None, "end": r["site"], "won": r["winner"] == side if side else None,
            "how": r.get("reason"), "kda": r.get("kda", {}),
            "match": _match(data, roster),
            "blob": r["blob"], "kill_icons": {k: v for w in r["killed"] for k, v in _kill_icon(w).items()}}


def _match(data: dict, roster: set[str]) -> list[dict]:
    """Every round of the demo for the replay's strip and the Replay tab's round list: its number, the team's side,
    won, how it ended, the team's buy and the other side's, the plant's site and the score before it (the team's
    first)."""
    out, score = [], [0, 0]
    for n, r in sorted(data["rounds"].items()):
        side = _team_side(r["sides"], roster)
        won = r["winner"] == side if side else None
        other = {"T": "CT", "CT": "T"}.get(side)
        out.append({"n": n, "side": side, "won": won, "how": r.get("reason"), "buy": r["buy"].get(side) if side else None,
                    "opp_buy": r["buy"].get(other) if other else None, "end": r["site"], "score": list(score)})
        if won is not None:
            score[0 if won else 1] += 1
    return out


def _published(team_id: str, team: dict, stem: str, name: str) -> dict:
    """A published bundle's answer (src/app/publish.py wrote it with _payload / match_rounds), for a demo of the team."""
    path = workspace.rounds_file(team_id, workspace.safe(stem), name)
    if workspace.safe(stem) not in _stems(team) or not path.is_file():
        raise FileNotFoundError(f"no round {name[:-5]} of {stem} in team {team_id!r}")
    return json.loads(path.read_text(encoding="utf-8"))


def published_rounds(team_id: str, stem: str) -> tuple[dict[int, dict], dict]:
    """What a bundle holds for one demo (src/app/publish.py): every round's answer as the API gives it, and the demo's
    match_rounds. Packs the demo when its packed rounds are not cached."""
    team = _team(team_id)
    data = demo_rounds(_demo_path(team_id, team, workspace.safe(stem)))
    keys = [f"{stem}:{n}" for n in sorted(data["rounds"])]
    labels = _labels(team, keys)
    return ({int(k.rsplit(":", 1)[1]): _payload(team_id, team, k, labels) for k in keys},
            match_rounds(team_id, stem))


def matches(team_id: str) -> list[dict]:
    """The team's demos for the Replay tab, the newest first: {demo (its stem), map, opponent, date, event, score,
    rounds}, from team.json (no demo is read)."""
    out = [{"demo": Path(d["file"]).stem, **{k: d.get(k) for k in ("map", "opponent", "date", "event", "score", "rounds")}}
           for d in _team(team_id).get("demos", []) if d.get("file")]
    return sorted(out, key=lambda m: (m["date"] or "", m["demo"]), reverse=True)


def match_rounds(team_id: str, stem: str) -> dict:
    """One demo's rounds for the Replay tab: {demo, map, rounds: _match's rows}."""
    team = _team(team_id)
    if workspace.served():
        return _published(team_id, team, stem, "match.json")
    data = demo_rounds(_demo_path(team_id, team, workspace.safe(stem)))
    roster = {str(p["steamid"]) for p in team.get("roster", []) if p.get("steamid")}
    return {"demo": stem, "map": data["map"], "rounds": _match(data, roster)}


def _labels(team: dict, keys: list[str]) -> dict[str, str]:
    """The rounds' names as the pages give them ("vs MOUZ m1 R5"), against all the team's demos."""
    return round_labels(keys + [f"{s}:1" for s in _stems(team)], workspace.opponents(team))


def round_payload(team_id: str, stem: str, n: int) -> dict:
    """One round for the replay (module doc), from the workspace's team; an Ask chat board's own round
    (src/app/chat/board_round.py) under its `board-<hash>` stem."""
    team, key = _team(team_id), f"{stem}:{n}"
    if board_round.is_board(stem):
        return board_round.load(team_id, stem)
    return _payload(team_id, team, key, _labels(team, [key]))


def batch_payload(team_id: str, keys: list[str]) -> dict:
    """Up to BATCH_MAX rounds in one answer, in the order asked: {"rounds": [payload], "missing": [key]}."""
    if len(keys) > BATCH_MAX:
        raise ValueError(f"at most {BATCH_MAX} rounds a request")
    team = _team(team_id)
    boards = {k for k in keys if board_round.is_board(k.rsplit(":", 1)[0])}
    labels, out, missing = _labels(team, [k for k in keys if k not in boards]), [], []
    for key in keys:
        try:
            out.append(board_round.load(team_id, key.rsplit(":", 1)[0]) if key in boards
                       else _payload(team_id, team, key, labels))
        except (FileNotFoundError, KeyError):
            missing.append(key)
    return {"rounds": out, "missing": missing}


# ── what the renderer needs ──────────────────────────────────────────────────────────────────────────────────────
def client_config() -> dict:
    """review_rounds.page_config (kill icons come with each round) and the seconds the reviewer and the overlay read
    from their sections' data-* on the pages; `v` a bundle's version, which the replay adds to its round requests so
    a published round can be cached for good (src/app/server.py)."""
    return {"v": workspace.version(), **review_rounds.page_config(set()), "hl": highlights.page_config(),
            "review": {"lead": config.INDICATOR_REVIEW_LEAD_SEC, "mark": config.INDICATOR_REVIEW_MARK_SEC,
                       "trail": config.OVERLAY_TRAIL_SEC, "light": config.REVIEW_LIGHT_ROUNDS},
            "overlay": {"from": config.OVERLAY_FROM_SEC, "to": config.OVERLAY_TO_SEC, "trail": config.OVERLAY_TRAIL_SEC,
                        "death": config.OVERLAY_DEATH_SEC, "ring": config.OVERLAY_RING_SEC,
                        "kill": config.OVERLAY_KILL_SEC, "fade": config.OVERLAY_FADE},
            "hz": config.BRIEF_TRACK_HZ}


def renderer_js() -> str:
    """The pages' renderer as one classic script; window.CV (words.js) only if the app has none yet."""
    words = words_js("").replace("\n", "\n  ")
    parts = [f"if (!window.CV) {{\n  {words}\n}}", renderer(), DECODE_JS.read_text(encoding="utf-8"),
             HIGHLIGHT_JS.read_text(encoding="utf-8"), COLOURS_JS.read_text(encoding="utf-8"),
             review_rounds.REVIEW_JS.read_text(encoding="utf-8")]
    return "\n;\n".join(parts)


def renderer_css() -> str:
    """The side colours (config), the replay's HUD, the reviewer's and the highlights' styles, and the controls'
    (overlay.css: the seek bar, its ticks and the toggles the reviewer is built from)."""
    return "\n".join([tokens_css()] + [p.read_text(encoding="utf-8") for p in
                                       (RADAR_CSS, review_rounds.REVIEW_CSS, HIGHLIGHT_CSS, OVERLAY_CSS)])


LIB = {"renderer.js": (renderer_js, "text/javascript; charset=utf-8"),
       "renderer.css": (renderer_css, "text/css; charset=utf-8")}


# ── handlers ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _parts(req) -> list[str]:
    """The path's segments after /api/rounds (the handler reads them itself, whatever the router passes)."""
    path = req if isinstance(req, str) else getattr(req, "path", "")
    segs = [s for s in path.split("?", 1)[0].split("/") if s]
    if segs[:1] == ["api"]:
        segs = segs[1:]
    return segs[1:] if segs[:1] == ["rounds"] else segs


def _err(status: int, msg: str):
    return status, {"error": msg}, None


def get_round(req):
    segs = _parts(req)
    if len(segs) != 3 or not segs[2].isdigit():
        return _err(404, "a round is /rounds/<team>/<demo>/<round>")
    try:
        return 200, round_payload(segs[0], segs[1], int(segs[2])), None
    except ValueError as e:
        return _err(400, str(e))
    except (FileNotFoundError, KeyError) as e:
        return _err(404, str(e).strip("'\""))


def get_batch(req):
    q = getattr(req, "query", None) or {}
    keys = [k for k in str(q.get("rounds", "")).split(",") if k]
    if not q.get("team") or not keys:
        return _err(400, "a batch is /rounds/batch?team=<team>&rounds=<demo>:<round>,...")
    try:
        return 200, batch_payload(q["team"], keys), None
    except ValueError as e:
        return _err(400, str(e))
    except FileNotFoundError as e:
        return _err(404, str(e))


def get_matches(req):
    segs = _parts(req)
    try:
        return 200, matches(segs[-1] if len(segs) == 2 else ""), None
    except FileNotFoundError as e:
        return _err(404, str(e))


def get_match(req):
    segs = _parts(req)
    try:
        return 200, match_rounds(segs[1], segs[2]), None
    except (FileNotFoundError, IndexError) as e:
        return _err(404, str(e) or "a match is /rounds/match/<team>/<demo>")


def get_config(req):
    return 200, client_config(), None


def get_radar(req):
    """The map's radar image; `?level=lower` the lower floor's of a two-floor map (src/data/floors.py)."""
    from awpy.data import MAPS_DIR
    segs = _parts(req)
    name = segs[-1] if segs else ""
    name = workspace.safe(name if name.startswith("de_") else f"de_{name}")
    lower = req.query.get("level") == "lower"
    if lower and floors.floor_split(name) is None:
        return _err(404, f"{name} has one floor")
    p = floors.lower_radar(name, MAPS_DIR) if lower else MAPS_DIR / f"{name}.png"
    if not p.exists():
        return _err(404, f"no radar for {name}")
    return 200, p.read_bytes(), "image/png"


def get_lib(req):
    segs = _parts(req)
    item = LIB.get(segs[-1] if segs else "")
    if item is None:
        return _err(404, "no such file")
    build, ctype = item
    return 200, build().encode("utf-8"), ctype


ROUTES = [
    ("GET", "/rounds/config", get_config),
    ("GET", "/rounds/batch", get_batch),
    ("GET", "/rounds/radar/<map>", get_radar),
    ("GET", "/rounds/lib/<name>", get_lib),
    ("GET", "/rounds/matches/<team>", get_matches),
    ("GET", "/rounds/match/<team>/<demo>", get_match),
    ("GET", "/rounds/<team>/<demo>/<round>", get_round),
]
