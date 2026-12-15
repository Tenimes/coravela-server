"""The Ask chat's tactical board (designs/chat_design.md section 5d): a small tactics diagram the model writes in
`answer.show` as {"as": "board", "board": {map?, caption?, frames: [{label?, tokens, arrows, utility, notes}]}},
checked and laid out here, then played as a round by the app's own replay (src/app/chat/board_round.py turns the
layout into a packed round; the page mounts the shared replay on it).

The model never gives a coordinate. A position is a region name of the map's region file (the region editor's;
placed at a spot inside its polygon, tokens of one region spread `config.CHAT_BOARD_SPREAD_U` apart) or a reference
"r1|<row>" ("|other" for a kill's victim or a grenade's throw) to a row of this turn with a real position: a replay
moment's player or grenade (its radar point, src/app/chat/moment.py) or a group of a query on the events table (the
medoid of the events it counted, src/app/chat/radar.group_rows). A token moves from frame to frame along the NavMesh
(`NavManager.nav_route`); an arrow only names such a walk's style, a grenade's `from` is a token that throws it, a
note rings a token or labels a grenade (the replay's highlights), so nothing needs a drawing of its own. The badge
is the code's: "data" when every token, grenade and note stands on a reference and the board draws nothing between
them (no arrow, walk, death or throw: the facts hold none behind them; no player named on a group's spot), else
"sketch". A token's player must be a name the facts hold. Words (caption, labels, notes) are checked as the answer's text by the caller's
`check_text`.

The coach's own board (the chat's inline map, src/app/chat/board_user.py) is the same spec with one more kind of
position, a pin: "<region>@<x>,<y>" (radar pixels; "@<x>,<y>" where no region holds the spot), the exact spot a
piece was put by hand. `build(..., raw=True)` reads the coach's spec: it takes any pin on the radar, names its region
itself and writes every token's id, side and player out. The model may only copy a pin of the coach's board of this
turn (`pins`): it still never gives a coordinate of its own. A pinned piece is placed by hand, so the board is a
sketch. `pinned` turns a laid-out board into that editable form.

Anything wrong is collected and raised once as BoardError, whose message the loop sends back to the model."""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Callable

import numpy as np
from matplotlib.path import Path as MplPath

from src import config
from src.app.chat import query, radar
from src.app.chat.query_hints import did_you_mean

SIDES = ("T", "CT")
STYLES = ("run", "rotate", "lurk", "push", "fake")
KINDS = ("smoke", "molotov", "flash", "he")
KIND_ALIASES = {"molly": "molotov", "incendiary": "molotov", "inc": "molotov", "fire": "molotov",
                "flashbang": "flash", "hegrenade": "he", "grenade": "he", "nade": "he", "smokegrenade": "smoke"}
DATA, SKETCH = "data", "sketch"
_REF = re.compile(r"^\s*(r\d+)\s*\|(.+)$")
_PIN = re.compile(r"^\s*([^@]*)@\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*$")
MAX_PROBLEMS = 8                # the model fixes a few at a time; more would only lengthen the retry
CheckText = Callable[[str, list[str]], tuple[str, list[str]]]


class BoardError(ValueError):
    """The board cannot be drawn as written; the message lists what to fix."""


@dataclass
class Geo:
    """A map for the board: its regions (game units) and the ways between game units, radar pixels and routes."""
    map: str                                            # the facts' map key ("ancient")
    regions: dict[str, np.ndarray]
    to_px: Callable[[float, float], tuple[float, float]]
    to_game: Callable[[float, float], tuple[float, float]]
    route: Callable[[tuple, tuple], np.ndarray | None] = lambda a, b: None
    _spread: dict = field(default_factory=dict)
    _paths: dict = field(default_factory=dict)

    def region_at(self, xy: tuple[float, float]) -> str | None:
        """The region holding a spot (game units), None on no region's floor."""
        if not self._paths:
            self._paths.update({n: MplPath(p) for n, p in self.regions.items() if len(p) >= 3})
        return next((n for n, path in self._paths.items() if path.contains_point(xy)), None)

    def pin(self, px: tuple[float, float]) -> str:
        """A spot on the radar as a pin: "<region>@<x>,<y>" (whole pixels), "@<x>,<y>" outside every region."""
        x, y = int(round(px[0])), int(round(px[1]))
        return f"{self.region_at(self.to_game(x, y)) or ''}@{x},{y}"

    def find(self, name: str) -> str | None:
        if name in self.regions:
            return name
        low = {n.lower(): n for n in self.regions}
        return low.get(name.strip().lower())

    def spots(self, region: str, n: int) -> list[tuple[float, float]]:
        """n spots inside the region: its representative point, then the free interior points nearest it, at
        least CHAT_BOARD_SPREAD_U apart (closer when the region is too small)."""
        key = (region, n)
        if key not in self._spread:
            self._spread[key] = _spread(self.regions[region], n, config.CHAT_BOARD_SPREAD_U)
        return self._spread[key]


@lru_cache(maxsize=8)
def geo(map_key: str) -> Geo | None:
    """The map's Geo from its region file and NavMesh (None without a region file)."""
    from src.app import workspace
    from src.data.map_transform import game_to_pixel, pixel_to_game
    from src.data.nav_manager import NavManager
    from src.data.subregions import load_subregion_map
    try:
        game = workspace.game_map(map_key)
    except ValueError:
        return None
    sr = load_subregion_map(game)
    if sr is None:
        return None
    regions = {r.name: np.asarray(r.polygon, dtype=float) for r in sr.all_regions}
    return Geo(workspace.map_key(game), regions, lambda x, y: game_to_pixel(game, x, y),
               lambda x, y: pixel_to_game(game, x, y), lambda a, b: NavManager.nav_route(game, a, b))


def region_names(map_key: str) -> list[str]:
    g = geo(map_key)
    return list(g.regions) if g else []


@dataclass
class _Place:
    xy: tuple[float, float]                 # game units
    region: str | None = None               # placed by name
    pin: str | None = None                  # placed by hand: the pin as written out (Geo.pin)
    ref: dict | None = None                 # {key, t, clock} of a moment, {keys} of a query group
    data: dict = field(default_factory=dict)  # what the row says: side, player, kind


class _Board:
    def __init__(self, spec: dict, results: dict, facts: query.Facts, check_text: CheckText, geo_for,
                 pins: set[str] | None = None, raw: bool = False) -> None:
        self.spec, self.results, self.facts, self.check_text = spec, results, facts, check_text
        self.pins, self.raw = pins or set(), raw
        self.problems: list[str] = []
        self.geo: Geo | None = None
        self.geo_for = geo_for
        self.used: list[str] = []           # the results its references read, for the page's cards

    def fail(self, msg: str) -> None:
        self.problems.append(msg)

    # ── the map and the positions ────────────────────────────────────────────
    def pick_map(self) -> None:
        maps = list(self.facts.maps or [])
        name = self.spec.get("map")
        if name is None and len(maps) == 1:
            name = maps[0]
        if not isinstance(name, str) or not name.strip():
            self.fail(f"board.map is required: one of {maps}")
            return
        self.geo = self.geo_for(name.strip().lower().removeprefix("de_"))
        if self.geo is None:
            self.fail(f"no region map for {name!r}: a board needs one (maps: {maps})")

    def place(self, pos: object, where: str) -> _Place | None:
        if not isinstance(pos, str) or not pos.strip():
            self.fail(f"{where}: a position is a region name or a reference like \"r1|<row>\"")
            return None
        m = _REF.match(pos)
        if m:
            return self._ref(m.group(1), m.group(2), where)
        m = _PIN.match(pos)
        if m:
            return self._pin(pos.strip(), float(m.group(2)), float(m.group(3)), where)
        name = self.geo.find(pos)
        if name is None:
            self.fail(f"{where}: no region {pos.strip()!r} on {self.geo.map}; "
                      f"{did_you_mean(pos.strip(), list(self.geo.regions)).strip() or 'use a name from the region list'}")
            return None
        return _Place(self.geo.spots(name, 1)[0], region=name)

    def _pin(self, pos: str, x: float, y: float, where: str) -> _Place | None:
        """A piece put by hand: the coach's own spot (`raw`: any spot on the radar), or the model's copy of one."""
        if not self.raw and pos not in self.pins:
            self.fail(f"{where}: {pos!r} is no spot of the coach's board: copy one of its positions unchanged, or use "
                      f"a region name")
            return None
        from src.replay.builder import RADAR_PX
        if not (0 <= x <= RADAR_PX and 0 <= y <= RADAR_PX):
            self.fail(f"{where}: {pos!r} is off the radar")
            return None
        xy = self.geo.to_game(x, y)
        return _Place((round(float(xy[0]), 1), round(float(xy[1]), 1)), pin=self.geo.pin((x, y)))

    def _ref(self, rid: str, rest: str, where: str) -> _Place | None:
        parts = [p.strip() for p in rest.split("|")]
        at = parts.pop() if len(parts) > 1 and parts[-1] in radar.AT else "place"
        row = " | ".join(p for p in " | ".join(parts).split(" & "))
        res = self.results.get(rid)
        if rid not in self.used:
            self.used.append(rid)
        if not res or not res.get("ok"):
            self.fail(f"{where}: {rid} is no successful result of this turn")
            return None
        labels = list(res.get("rounds") or {})
        if row not in labels:
            self.fail(f"{where}: {rid} has no row {row!r}; {did_you_mean(row, labels) or f'rows: {labels[:8]}'}")
            return None
        if isinstance(res.get("points"), dict):
            return self._moment_row(res, rid, row, at, where)
        try:
            return self._event_group(res, rid, row, at, where)
        except radar.NoRadar:
            self.fail(f"{where}: {rid}'s rows carry no position: only a replay moment's players (r1) and grenades "
                      f"(r2), or a group of a query on the events table, can place an element")
            return None

    def _moment_row(self, res: dict, rid: str, row: str, at: str, where: str) -> _Place | None:
        if at != "place":
            self.fail(f"{where}: a moment's rows have one spot each: drop |other")
            return None
        pt = next((p for p in res["points"].get("points") or [] if len(p) > 6 and str(p[6]) == row), None)
        if pt is None:
            self.fail(f"{where}: {rid}|{row} has no spot at this moment (dead, or no landing yet)")
            return None
        if res["points"].get("map") and res["points"]["map"] != self.geo.map:
            self.fail(f"{where}: {rid}|{row} is on {res['points']['map']}, the board on {self.geo.map}")
            return None
        cols = res.get("columns") or []
        cells = next((r for r in res.get("rows") or [] if str(r[0]) == row), [])
        data = {c: cells[j] for j, c in enumerate(cols) if j < len(cells) and c in ("side", "player", "kind", "hp")}
        return _Place(self.geo.to_game(float(pt[0]), float(pt[1])),
                      ref={"key": pt[3], "t": pt[4], "clock": pt[5]}, data=data)

    def _event_group(self, res: dict, rid: str, row: str, at: str, where: str) -> _Place | None:
        if (res.get("query") or {}).get("table") != "events" or res.get("measure") == "list":
            raise radar.NoRadar(rid)
        rows = radar.group_rows(self.facts, res).get(row, [])
        ev = self.facts.data["tables"]["events"]
        spots, maps = ev.get(radar.AT[at]) or [], self.facts.column("events", "map").raw
        pts = [s for i in rows if i < len(spots) and str(maps[i]) == self.geo.map
               and (s := radar._spot(spots[i])) is not None]
        if not pts:
            self.fail(f"{where}: none of {rid}|{row}'s events has a spot on {self.geo.map} (only kills, grenades "
                      f"and the plant have one)")
            return None
        arr = np.asarray(pts)
        medoid = arr[int(np.argmin(np.linalg.norm(arr[:, None] - arr[None], axis=2).sum(axis=1)))]
        details = {str(v) for i in rows if (v := self.facts.column("events", "detail").raw[i]) is not None} \
            if self.facts.has("events", "detail") else set()
        return _Place(self.geo.to_game(float(medoid[0]), float(medoid[1])),
                      ref={"keys": list((res.get("rounds") or {}).get(row) or [])}, data={"details": details})

    # ── the elements ─────────────────────────────────────────────────────────
    def text(self, raw: object, where: str, limit: int, required: bool = False) -> str | None:
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            if required:
                self.fail(f"{where}: text is required")
            return None
        if not isinstance(raw, str):
            self.fail(f"{where}: text must be a string")
            return None
        if len(raw) > limit:
            self.fail(f"{where}: at most {limit} characters (has {len(raw)}): shorten it")
            return None
        shown, bad = self.check_text(raw.strip(), list(self.geo.regions) if self.geo else [])
        for b in bad:
            self.fail(f"{where} {raw.strip()!r}: {b}")
        return shown

    def items(self, frame: dict, key: str, k: int) -> list[dict]:
        got = frame.get(key) or []
        if not isinstance(got, list) or not all(isinstance(x, dict) for x in got):
            self.fail(f"frame {k + 1}.{key} must be a list of objects")
            return []
        cap = getattr(config, f"CHAT_BOARD_MAX_{'UTILITY' if key == 'utility' else key.upper()}")
        if len(got) > cap:
            self.fail(f"frame {k + 1} has {len(got)} {key}: at most {cap}; keep what matters")
        return got

    def player(self, v: object, where: str) -> str | None:
        """The model's player name, which must be one the facts hold (as a region must be a region of the map)."""
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        names = sorted({str(x) for t in self.facts.tables if self.facts.has(t, "player")
                        for x in self.facts.column(t, "player").levels})
        name = str(v).strip()
        hit = next((n for n in names if n.lower() == name.lower()), None)
        if hit is None:
            self.fail(f"{where}: no player {name!r} in the facts; "
                      f"{did_you_mean(name, names).strip() or 'leave player out or use a name of their roster'}")
        return hit

    def side(self, v: object, where: str, required: bool = True) -> str | None:
        s = v.upper() if isinstance(v, str) else v
        if s in SIDES:
            return s
        if v is None and not required:
            return None
        self.fail(f"{where}: side is T or CT")
        return None


def build(spec: object, results: dict, facts: query.Facts, check_text: CheckText, geo_for=geo,
          pins: set[str] | None = None, raw: bool = False) -> dict:
    """The board laid out from the model's `spec` (see the module docstring); BoardError when anything is wrong.
    `pins`: the coach's pins the model may copy; `raw`: the coach's own spec (any pin; `spec` in the answer is then
    written out: pins with their region, tokens with id, side and player).
    `check_text(raw, names) -> (printed, problems)` checks the board's words as the answer's text. Returns {spec,
    map, badge, sketch_why, caption, routed, labels, frames: [{tokens: [{id, side, name, xy}], utility: [{kind, xy,
    from, thrower}], notes: [{text, token | utility}]}] (a token's hp: a moment's row's, else None), moves: [{id: {path, style}} per frame, the first empty],
    rounds, results}, every point in game units (src/app/chat/board_round.py makes it a round)."""
    if not isinstance(spec, dict):
        raise BoardError('board must be an object: {"map"?, "caption"?, "frames": [...]}')
    if raw:
        spec = copy.deepcopy(spec)
    b = _Board(spec, results, facts, check_text, geo_for, pins, raw)
    frames = spec.get("frames")
    if not isinstance(frames, list) or not frames or not all(isinstance(f, dict) for f in frames):
        raise BoardError("board.frames must be a list of 1 or more frames (objects)")
    if len(frames) > config.CHAT_BOARD_MAX_FRAMES:
        raise BoardError(f"at most {config.CHAT_BOARD_MAX_FRAMES} frames (has {len(frames)})")
    b.pick_map()
    if b.geo is None:
        raise BoardError("; ".join(b.problems))
    caption = b.text(spec.get("caption"), "caption", config.CHAT_BOARD_CAPTION_CHARS)
    placed = [_frame(b, f, k) for k, f in enumerate(frames)]
    if not b.problems:
        _attach(b, placed)
    if b.problems:
        raise BoardError("; ".join(b.problems[:MAX_PROBLEMS]) + (f"; and {len(b.problems) - MAX_PROBLEMS} more"
                                                                if len(b.problems) > MAX_PROBLEMS else ""))
    return _layout(b, placed, caption)


def _frame(b: _Board, f: dict, k: int) -> dict:
    """One frame's elements with their places (game units), checked; nothing laid out yet."""
    w = f"frame {k + 1}"
    if f.get("zones"):
        b.fail(f"{w}.zones: the replay draws no shaded areas; say it in the frame's label or in a note on a player")
    out = {"label": b.text(f.get("label"), f"{w}.label", config.CHAT_BOARD_LABEL_CHARS), "tokens": [], "arrows": [],
           "utility": [], "notes": []}
    seen: set[str] = set()
    for j, t in enumerate(b.items(f, "tokens", k)):
        p = b.place(t.get("at"), f"{w}.tokens[{j}].at")
        side = b.side(t.get("side"), f"{w}.tokens[{j}]", required=not (p and p.data.get("side")))
        if p and p.data.get("side"):
            if side and side != p.data["side"]:
                b.fail(f"{w}.tokens[{j}]: {t.get('at')} is a {p.data['side']} player, not {side}")
            side = p.data["side"]
        player = p.data.get("player") if p and p.data.get("player") else b.player(t.get("player"),
                                                                                   f"{w}.tokens[{j}].player")
        tid = str(t.get("id") or player or f"{side}-{j}")
        if tid in seen:
            b.fail(f"{w}.tokens[{j}]: id {tid!r} twice in one frame")
        seen.add(tid)
        # A group's medoid is some event's spot, not this player's: naming him there invents where he stood.
        named = bool(player) and not (p and p.data.get("player")) and bool(p and p.ref and "keys" in p.ref)
        player = None if player is None else str(player)[:24]
        if b.raw:
            t.update({"id": tid, "side": side, "at": _where(t.get("at"), p), **({"player": player} if player else {})})
        out["tokens"].append({"id": tid, "side": side, "player": player,
                              "at": _where(t.get("at"), p), "place": p, "named_on_group": named,
                              "hp": p.data.get("hp") if p else None})
    for j, a in enumerate(b.items(f, "arrows", k)):
        style = a.get("style", "run")
        if style not in STYLES:
            b.fail(f"{w}.arrows[{j}].style is one of {list(STYLES)}")
        pa, pb = b.place(a.get("from"), f"{w}.arrows[{j}].from"), b.place(a.get("to"), f"{w}.arrows[{j}].to")
        out["arrows"].append({"style": style, "a": pa, "b": pb, "from": _where(a.get("from"), pa),
                              "to": _where(a.get("to"), pb)})
    for j, u in enumerate(b.items(f, "utility", k)):
        p = b.place(u.get("at"), f"{w}.utility[{j}].at")
        kind = _kind(u.get("kind"), p)
        if kind is None:
            b.fail(f"{w}.utility[{j}].kind is one of {list(KINDS)}"
                   + (f" and, at {u.get('at')}, the row's ({sorted(p.data.get('details') or [p.data.get('kind')])})"
                      if p and p.ref else ""))
        src = b.place(u["from"], f"{w}.utility[{j}].from") if u.get("from") is not None else None
        if b.raw:
            u.update({"at": _where(u.get("at"), p), **({"from": _where(u.get("from"), src)} if src else {})})
        out["utility"].append({"kind": kind, "place": p, "at": _where(u.get("at"), p), "from": src,
                               "from_at": _where(u.get("from"), src) if src else None})
    for j, n in enumerate(b.items(f, "notes", k)):
        p = b.place(n.get("at"), f"{w}.notes[{j}].at")
        out["notes"].append({"place": p, "at": _where(n.get("at"), p),
                             "text": b.text(n.get("text"), f"{w}.notes[{j}].text", config.CHAT_BOARD_NOTE_CHARS,
                                            required=True)})
    return out


def _attach(b: _Board, frames: list[dict]) -> None:
    """What the replay draws an arrow, a thrower and a note with: an arrow is its token's walk to the next frame (it
    names the walk's style), a grenade's `from` is where a token of the frame stands when that token throws it, and
    a note rings a token of the frame or labels a grenade of it. Anything else has nothing to draw it by."""
    for k, f in enumerate(frames):
        w, used = f"frame {k + 1}", set()
        nxt = {t["id"]: t["at"] for t in frames[k + 1]["tokens"]} if k + 1 < len(frames) else {}
        for j, a in enumerate(f["arrows"]):
            tok = next((t["id"] for t in f["tokens"] if t["at"] == a["from"] and t["id"] not in used), None)
            if tok is None or nxt.get(tok) != a["to"]:
                b.fail(f"{w}.arrows[{j}]: an arrow is a token's walk: put a token at {a['from']} in this frame and the "
                       f"same id at {a['to']} in the next (the replay draws the walk; the arrow names its style)")
                continue
            used.add(tok)
            a["token"] = tok
        for j, u in enumerate(f["utility"]):
            u["thrower"] = next((t["id"] for t in f["tokens"] if u["from_at"] and t["at"] == u["from_at"]), None)
        for j, n in enumerate(f["notes"]):
            n["token"] = next((t["id"] for t in f["tokens"] if t["at"] == n["at"]), None)
            n["utility"] = next((i for i, u in enumerate(f["utility"]) if u["at"] == n["at"]), None) \
                if n["token"] is None else None
            if n["token"] is None and n["utility"] is None:
                b.fail(f"{w}.notes[{j}]: a note is shown on a player or a grenade: put it at the place of a token or "
                       f"a grenade of this frame")


def _where(pos: object, p: _Place | None) -> str:
    """What a position names, to match a token with an arrow, a throw or a note: its region (however the model
    spelt it), its pin as written out, else the reference as written."""
    return (p.region or p.pin) if p is not None and (p.region or p.pin) else str(pos).strip()


def _kind(v: object, p: _Place | None) -> str | None:
    """The grenade's kind: the model's, which must agree with a referenced row's (a moment's grenade sets it)."""
    kind = KIND_ALIASES.get(str(v).strip().lower(), str(v).strip().lower()) if v is not None else None
    if p is not None and p.data.get("kind"):
        row = KIND_ALIASES.get(str(p.data["kind"]).lower(), str(p.data["kind"]).lower())
        return row if kind in (None, row) and row in KINDS else None
    if p is not None and p.data.get("details") and kind not in {KIND_ALIASES.get(d, d) for d in p.data["details"]}:
        return None
    return kind if kind in KINDS else None


# ── layout: spots, names, routes, the badge ──────────────────────────────────
def _layout(b: _Board, frames: list[dict], caption: str | None) -> dict:
    g = b.geo
    slots = _slots(g, frames)
    names = _names(frames)
    routed = [True]

    def route(a: tuple, c: tuple) -> list[list[float]]:
        pts = g.route(a, c)
        if pts is None or len(pts) < 2:
            routed[0] = False
            pts = np.array([a, c], dtype=float)
        return [[round(float(x), 1), round(float(y), 1)]
                for x, y in _simplify(_unhook(np.asarray(pts, dtype=float)), config.CHAT_BOARD_SIMPLIFY_U)]

    out, moves, rounds = [], [], []
    for k, f in enumerate(frames):
        styles = {a["token"]: a["style"] for a in (frames[k - 1]["arrows"] if k else [])}
        moves.append({tid: {"path": route(slots[k - 1][tid], end), "style": styles.get(tid, "run")}
                      for tid, end in slots[k].items() if k and tid in slots[k - 1]
                      and np.hypot(slots[k - 1][tid][0] - end[0], slots[k - 1][tid][1] - end[1]) >= 1.0})
        out.append({"tokens": [{"id": t["id"], "side": t["side"], "name": names[t["id"]], "xy": list(slots[k][t["id"]]),
                                "hp": t["hp"], "player": t["player"]} for t in f["tokens"]],
                    "utility": [{"kind": u["kind"], "xy": list(u["place"].xy), "thrower": u["thrower"],
                                 "from": list(slots[k][u["thrower"]] if u["thrower"] else u["from"].xy)
                                 if u["from"] else None} for u in f["utility"]],
                    "notes": [{"text": n["text"], "token": n["token"], "utility": n["utility"]} for n in f["notes"]]})
        rounds += [_ref_out(p) for p in _places(f) if p.ref]
    badge, why = _badge(frames, moves)
    return {"spec": b.spec, "map": g.map, "badge": badge, "sketch_why": why, "caption": caption, "routed": routed[0],
            "labels": [f["label"] for f in frames], "frames": out, "moves": moves, "rounds": _rounds(rounds),
            "results": b.used}


def pinned(board: dict, geo_for=geo) -> dict:
    """A laid-out board (`build`'s answer) as a spec the coach can edit: every piece a pin at the spot it was laid
    out on, a walk's style as its arrow, each note on its piece. Words that print a number (a referenced clock, a
    share) are left out: a pin board stands on no result to print them from."""
    g = geo_for(board["map"])
    pin = lambda xy: g.pin(g.to_px(float(xy[0]), float(xy[1])))  # noqa: E731
    plain = lambda s: s if isinstance(s, str) and s and not any(c.isdigit() for c in s) else None  # noqa: E731
    frames = []
    for k, f in enumerate(board["frames"]):
        at = {t["id"]: pin(t["xy"]) for t in f["tokens"]}
        ahead = {t["id"]: pin(t["xy"]) for t in board["frames"][k + 1]["tokens"]} if k + 1 < len(board["frames"]) else {}
        walks = board["moves"][k + 1] if k + 1 < len(board["moves"]) else {}
        util = [pin(u["xy"]) for u in f["utility"]]
        out = {"tokens": [{"id": t["id"], "side": t["side"], "at": at[t["id"]],
                           **({"player": t["player"]} if t.get("player") else {})} for t in f["tokens"]],
               "arrows": [{"from": at[tid], "to": ahead[tid], "style": m["style"]} for tid, m in walks.items()
                          if m["style"] != "run" and tid in at and tid in ahead],
               "utility": [{"kind": u["kind"], "at": util[i], **({"from": pin(u["from"])} if u["from"] else {})}
                           for i, u in enumerate(f["utility"])],
               "notes": [{"at": at[n["token"]] if n["token"] is not None else util[n["utility"]], "text": n["text"]}
                         for n in f["notes"] if plain(n["text"])]}
        label = plain(board["labels"][k])
        frames.append({**({"label": label} if label else {}), **{key: v for key, v in out.items() if v}})
    caption = plain(board.get("caption"))
    return {"map": board["map"], **({"caption": caption} if caption else {}), "frames": frames}


def spec_pins(spec: object) -> set[str]:
    """Every pin a spec holds (the coach's board of a turn: what the model may copy)."""
    found: set[str] = set()
    for f in (spec.get("frames") or []) if isinstance(spec, dict) else []:
        for key, fields in (("tokens", ("at",)), ("utility", ("at", "from")), ("notes", ("at",)), ("arrows", ("from", "to"))):
            for item in (f.get(key) or []) if isinstance(f, dict) else []:
                found |= {item[x].strip() for x in fields if isinstance(item, dict) and isinstance(item.get(x), str)
                          and _PIN.match(item[x])}
    return found


def _names(frames: list[dict]) -> dict[str, str]:
    """Each token's name on the replay: its player, else its side and number by first appearance ("T1", "CT2")."""
    out, count = {}, {}
    for f in frames:
        for t in f["tokens"]:
            if t["id"] not in out:
                count[t["side"]] = count.get(t["side"], 0) + 1
                out[t["id"]] = t["player"] or f"{t['side']}{count[t['side']]}"
    return out


def _places(f: dict) -> list[_Place]:
    return [t["place"] for t in f["tokens"]] + [u["place"] for u in f["utility"]] \
        + [u["from"] for u in f["utility"] if u["from"]] + [n["place"] for n in f["notes"]] \
        + [x for a in f["arrows"] for x in (a["a"], a["b"])]


def _badge(frames: list[dict], moves: list[dict]) -> tuple[str, list[str]]:
    """"data" when every token, grenade and note stands on a referenced row and nothing between them is drawn by the
    board: no arrow, no walk or death between frames, no throw, no player named on a group's spot; else "sketch" with
    the reasons."""
    why = []
    named = sorted({p.region for f in frames for p in _places(f) if p.region})
    if named:
        why.append("placed by region name: " + ", ".join(named[:4]) + (f" and {len(named) - 4} more" if len(named) > 4 else ""))
    if any(p.pin for f in frames for p in _places(f)):
        why.append("pieces were placed by hand")
    if any(f["arrows"] for f in frames):
        why.append("arrows are drawn, not read from the rounds")
    if any(moves):
        why.append("the walks between frames are drawn, not read from the rounds")
    if any(t["id"] not in {x["id"] for x in b["tokens"]} for a, b in zip(frames, frames[1:]) for t in a["tokens"]):
        why.append("a player left out of a later frame is drawn dead")
    if any(u["from"] for f in frames for u in f["utility"]):
        why.append("a grenade's throw and flight are drawn")
    if any(t.get("named_on_group") for f in frames for t in f["tokens"]):
        why.append("a player is named on a group's spot, which is some event's place, not his")
    if not any(_places(f) for f in frames):
        why.append("nothing on it comes from a result")
    return (SKETCH, why) if why else (DATA, [])


def _ref_out(p: _Place) -> dict:
    return {k: v for k, v in p.ref.items() if v is not None}


def _rounds(refs: list[dict]) -> list[dict]:
    """The rounds behind the board's references, each once (a moment's at its second), in order of appearance."""
    out: dict[str, dict] = {}
    for r in refs:
        for key in [r["key"]] if "key" in r else r.get("keys", []):
            if key not in out:
                out[key] = {"key": key, **({"t": r["t"], "clock": r.get("clock")} if "key" in r and "t" in r else {})}
    return list(out.values())


def _slots(g: Geo, frames: list[dict]) -> list[dict[str, tuple]]:
    """Each frame's token spots (game units). Tokens placed in one region share its spread spots; a token that
    stood in the same region in the frame before keeps its spot, so a standing group does not shuffle."""
    need: dict[str, int] = {}
    for f in frames:
        count: dict[str, int] = {}
        for t in f["tokens"]:
            if t["place"].region:
                count[t["place"].region] = count.get(t["place"].region, 0) + 1
        for r, n in count.items():
            need[r] = max(need.get(r, 0), n)
    out, before = [], {}
    for f in frames:
        here, taken = {}, {}
        for t in f["tokens"]:
            r = t["place"].region
            if r and before.get(t["id"], (None,))[0] == r:
                here[t["id"]] = (r, before[t["id"]][1])
                taken.setdefault(r, set()).add(before[t["id"]][1])
        for t in f["tokens"]:
            r = t["place"].region
            if r and t["id"] not in here:
                i = next(i for i in range(need[r]) if i not in taken.setdefault(r, set()))
                here[t["id"]] = (r, i)
                taken[r].add(i)
        out.append({t["id"]: g.spots(here[t["id"]][0], need[here[t["id"]][0]])[here[t["id"]][1]]
                    if t["id"] in here else t["place"].xy for t in f["tokens"]})
        before = here
    return out


def _spread(poly: np.ndarray, n: int, gap: float) -> list[tuple[float, float]]:
    from src.data.site_geometry import representative_point
    first = representative_point(poly.tolist())
    if n <= 1:
        return [first]
    lo, hi = poly.min(axis=0), poly.max(axis=0)
    frac, cells = config.CHAT_BOARD_SPREAD_GRID
    step = max(gap * frac, float(max(hi - lo)) / cells)
    gx, gy = np.meshgrid(np.arange(lo[0], hi[0], step), np.arange(lo[1], hi[1], step))
    cand = np.c_[gx.ravel(), gy.ravel()]
    cand = cand[MplPath(poly).contains_points(cand)]
    cand = cand[np.argsort(np.hypot(cand[:, 0] - first[0], cand[:, 1] - first[1]))]
    edge = _edge_distance(poly, cand)
    by_gap, by_depth = config.CHAT_BOARD_SPREAD_EDGE
    while True:
        inner = cand[edge >= min(gap * by_gap, float(edge.max(initial=0.0)) * by_depth)] if len(cand) else cand
        chosen = [np.asarray(first)]
        for c in inner:
            if len(chosen) == n:
                break
            if min(np.hypot(*(c - q)) for q in chosen) >= gap:
                chosen.append(c)
        if len(chosen) == n or gap < config.CHAT_BOARD_SPREAD_MIN_U:
            break
        gap *= config.CHAT_BOARD_SPREAD_SHRINK
    while len(chosen) < n:
        chosen.append(chosen[len(chosen) % max(1, len(chosen))])
    return [(round(float(x), 1), round(float(y), 1)) for x, y in chosen]


def _edge_distance(poly: np.ndarray, pts: np.ndarray) -> np.ndarray:
    if not len(pts):
        return np.zeros(0)
    a, b = poly, np.roll(poly, -1, axis=0)
    ab = b - a
    t = np.clip(((pts[:, None] - a[None]) * ab[None]).sum(-1) / np.maximum((ab * ab).sum(-1), 1e-9)[None], 0, 1)
    near = a[None] + t[..., None] * ab[None]
    return np.linalg.norm(pts[:, None] - near, axis=2).min(axis=1)


def _unhook(pts: np.ndarray) -> np.ndarray:
    """A route without the hook at either end: the centre of the area an end stands in can lie beside or behind it,
    so the line would step aside before it leaves. Such a centre (the end nearer the next point than it is, or the
    line turning back at it) is dropped."""
    def hook(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> bool:
        u, v = b - a, c - b
        turn = float(u @ v) / max(float(np.hypot(*u) * np.hypot(*v)), 1e-9)
        return np.hypot(*(a - c)) <= np.hypot(*(b - c)) or turn < config.CHAT_BOARD_HOOK_COS
    out = list(pts)
    while len(out) > 2 and hook(out[0], out[1], out[2]):
        out.pop(1)
    while len(out) > 2 and hook(out[-1], out[-2], out[-3]):
        out.pop(-2)
    return np.array(out)


def _simplify(pts: np.ndarray, tol: float) -> np.ndarray:
    """Ramer-Douglas-Peucker: the route's corners, without the zigzag between area centres."""
    if len(pts) < 3:
        return pts
    a, b = pts[0], pts[-1]
    d = b - a
    norm = float(np.hypot(*d))
    dist = (np.abs(d[0] * (pts[:, 1] - a[1]) - d[1] * (pts[:, 0] - a[0])) / norm if norm > 1e-9
            else np.hypot(pts[:, 0] - a[0], pts[:, 1] - a[1]))
    i = int(np.argmax(dist[1:-1])) + 1
    if dist[i] <= tol:
        return np.array([a, b])
    return np.vstack([_simplify(pts[:i + 1], tol)[:-1], _simplify(pts[i:], tol)])
