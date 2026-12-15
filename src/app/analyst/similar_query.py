"""Situation search's query (designs/analyst_design.md section 4): what the coach or the model asks with, read as
formations on the areas of formation matching (src/layer3_reads/playmatch/formation.py).

    parse(team_id, q, side=None) -> Query

`q` is one of:
    {"board": <spec>, "t"?: s | "clock"?: "1:15", "step"?: frame, "moment"?: {demo, round, t}}
        the chat's board (designs/chat_design.md 5d/5e, src/app/chat/board.py: positions are region names, pins
        "<region>@x,y" or a moment's rows "r1|<player>", for which `moment` is the moment they stand on). Laid out by
        board.build itself; each piece stands in its region (the name or the pin's region, a reference's spot located
        on the region map), so in its area. One frame is compared (`step`, default the first): its players per side,
        its grenades. Without t / clock the board has no clock: every moment of a round is a candidate, no time term.
    {"demo", "round", "t", "t0"?} or {"key", "t", "t0"?}
        a replay moment (both sides as they stood, the grenades landed around it) or an interval t0..t (the
        formations every CHAT_SIMILAR_STEP_SEC across it, compared in step; the grenades landed in it).
    {"play": "<setup words>" | {"side", "n"}, "map"?}
        a formation type of the team's formation results (board_user.plays: the types offered on the board): its
        medoid round at its setup moment, the scouted side only, no utility and no clock (a type is clock-free).

`side` is the searched team's side in the candidate rounds; by default the side the query shows (a moment: the
scouted team's side in its round; a board of one side: that side; a board of both sides: either).

The query's phase: a moment (an interval: at its end) or a play is after the plant when its round's bomb was down by
then (`planted`, with `since_plant`); a board is always before the plant (a board has no bomb to show)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

from src import config
from src.app.analyst import similar_cache as sc
from src.app.analyst.similar_cache import SIDES, SimilarError
from src.layer3_reads.playmatch import formation as fm

_PIN = re.compile(r"^\s*([^@]*)@")
_CLOCK = re.compile(r"^\s*(\d+):([0-5]\d)\s*$")
KINDS = ("smoke", "molotov", "flash", "he")


@dataclass
class Query:
    """The query as the search reads it: per side compared, the formation (sorted area tokens) at each offset from
    the query's moment (0 last; an interval's earlier samples negative), its living players at 0; its grenades as
    (kind, side or None, area); its clock t (None: none); the searched team's side (None: either)."""
    kind: str
    map_key: str
    sides: list[str]
    offsets: list[float]
    forms: dict[str, list[np.ndarray]]
    alive: dict[str, int]
    util: list[tuple[str, str | None, int]]
    t: float | None
    span: float = 0.0                       # an interval's length (its grenades: landed within it)
    search_side: str | None = None
    self_key: str | None = None             # the round the query was read from (a moment, a play)
    label: str = ""
    words: dict[str, str] = field(default_factory=dict)
    area_names: list[str] = field(default_factory=list)
    ref_t: float | None = None              # a clock-free query's moment of reference (a play: its setup), ties only
    since_plant: float | None = None        # after the plant (module doc): seconds since it; None before the plant
    util_sides: list[str] = field(default_factory=list)     # whose grenades are compared (similar.search sets it)

    @property
    def planted(self) -> bool:
        return self.since_plant is not None


def parse(team_id: str, q: object, side: str | None = None) -> Query:
    if side is not None and side not in SIDES:
        raise SimilarError("side is T or CT")
    if not isinstance(q, dict):
        raise SimilarError('a query is {"board": ...}, {"demo", "round", "t"}, {"key", "t"} or {"play": ...}')
    if "board" in q:
        out = _board(team_id, q)
    elif "play" in q:
        out = _play(team_id, q)
    elif "key" in q or "demo" in q:
        out = _moment(team_id, q)
    else:
        raise SimilarError('a query is {"board": ...}, {"demo", "round", "t"}, {"key", "t"} or {"play": ...}')
    out.search_side = side or out.search_side
    return out


# ── a replay moment, an interval, a round key ───────────────────────────────
def _moment(team_id: str, q: dict) -> Query:
    if "key" in q:
        key = str(q["key"])
    else:
        if not isinstance(q.get("round"), int) or isinstance(q.get("round"), bool):
            raise SimilarError("a moment's round is its number in the match")
        key = f"{q.get('demo')}:{q['round']}"
    t, t0 = _seconds(q.get("t"), "t"), q.get("t0")
    if t is None:
        raise SimilarError("a moment needs t, the seconds since freeze end")
    t0 = None if t0 is None else _seconds(t0, "t0")
    if t0 is not None and not 0 <= t0 < t:
        raise SimilarError("an interval's t0 is before its t")
    if t0 is not None and t - t0 > config.CHAT_SPAN_MAX_SEC:
        raise SimilarError(f"an interval is at most {config.CHAT_SPAN_MAX_SEC:g} s long")
    idx = sc.index(team_id, _map_of(team_id, key))
    r = idx.round(key)
    offsets = [0.0] if t0 is None else _offsets(t - t0)
    forms = {s: [_tokens_at(idx, r, s, t + o) for o in offsets] for s in SIDES}
    if t0 is None:
        lo, hi = t - config.CHAT_SIMILAR_UTIL_BEFORE_SEC, t + config.CHAT_SIMILAR_UTIL_AFTER_SEC
    else:
        lo, hi = t0, t
    util = [(kind, s, a) for s in SIDES for kind, tl, a in r.util[s] if kind in KINDS and lo <= tl <= hi]
    return _finish(Query("interval" if t0 is not None else "moment", idx.map_key, list(SIDES), offsets, forms, {},
                         util, t, 0.0 if t0 is None else t - t0, r.team_side, key,
                         since_plant=_since_plant(r, t)), idx)


def _since_plant(r: sc.RoundForms, t: float) -> float | None:
    return None if r.plant_t is None or r.plant_t > t else t - r.plant_t


def _offsets(span: float) -> list[float]:
    step = config.CHAT_SIMILAR_STEP_SEC
    n = int(np.floor(span / step + 1e-9))
    return [-k * step for k in range(n, -1, -1)]


def _tokens_at(idx: sc.Index, r: sc.RoundForms, side: str, t: float) -> np.ndarray:
    k = int(np.clip(round(t * config.PLAYMATCH_HZ), 0, len(r.forms[side]) - 1))
    return fm.decode(int(idx.codes[side][r.forms[side][k]]), idx.fm_areas())


def _map_of(team_id: str, key: str) -> str:
    from src.app.analyst import similar_next
    f, _ = similar_next.facts(team_id)
    m = (f.index.get(key) or {}).get("map") if f is not None else None
    if m is None:
        tj, _, _ = sc.team_info(team_id)
        stem = key.rpartition(":")[0]
        m = next((d.get("map") for d in tj.get("demos", []) if d.get("file", "").removesuffix(".dem") == stem), None)
    if m is None:
        raise SimilarError(f"round {key!r} is not in {team_id}'s demos")
    return sc.workspace.map_key(m)


# ── a play ──────────────────────────────────────────────────────────────────
def _play(team_id: str, q: dict) -> Query:
    from src.app.chat import board_user
    tj, _, _ = sc.team_info(team_id)
    maps = [str(q["map"])] if q.get("map") else sc.team_maps(tj)
    want, side = q["play"], None
    if isinstance(want, str) and want.partition(":")[0].strip().upper() in SIDES:
        side, want = want.partition(":")[0].strip().upper(), want.partition(":")[2]
    offered = [p for m in maps for s in SIDES for p in board_user.plays(team_id, m, s)]
    if isinstance(want, dict):
        found = [p for p in offered if p["side"] == want.get("side") and p["n"] == want.get("n")]
    else:
        found = [p for p in offered if p["name"].lower() == str(want).strip().lower() and side in (None, p["side"])]
    if not found:
        names = [p["side"] + ": " + p["name"] for p in offered]
        raise SimilarError(f"no play {q['play']!r}; the plays: {names}")
    if len(found) > 1:
        which = [{"side": p["side"], "n": p["n"]} for p in found]
        raise SimilarError(f"{len(found)} plays have that name: ask for one by side and number, one of {which}")
    p = found[0]
    idx = sc.index(team_id, p["map"])
    r = idx.round(p["key"])
    s = p["side"]
    q = Query("play", idx.map_key, [s], [0.0], {s: [_tokens_at(idx, r, s, p["t"])]}, {}, [], None, 0.0, s, p["key"],
              label=f"{s} play {p['name']}", ref_t=float(p["t"]), since_plant=_since_plant(r, float(p["t"])))
    return _finish(q, idx)


# ── a board ─────────────────────────────────────────────────────────────────
def _board(team_id: str, q: dict) -> Query:
    from src.app.analyst import similar_next
    from src.app.chat import board as boards
    from src.app.chat import moment
    f, _ = similar_next.facts(team_id)
    if f is None:
        raise SimilarError(f"the facts of {team_id!r} are not computed yet")
    results = {}
    if q.get("moment") is not None:
        try:
            results = dict(moment.load(team_id, f, moment.parse(q["moment"]))["results"])
        except (moment.MomentError, KeyError, FileNotFoundError) as e:
            raise SimilarError(f"the board's moment: {e}") from e
    try:
        laid = boards.build(q["board"], results, f, lambda raw, names: (raw, []), raw=True)
    except boards.BoardError as e:
        raise SimilarError(f"the board: {e}") from e
    step = q.get("step", 0)
    if not isinstance(step, int) or not 0 <= step < len(laid["frames"]):
        raise SimilarError(f"step is a frame of the board, 0 to {len(laid['frames']) - 1}")
    idx = sc.index(team_id, laid["map"])
    tmap = _tmap(laid["map"])
    frame, written = laid["frames"][step], laid["spec"]["frames"][step]
    per_side: dict[str, list[int]] = {}
    side_of: dict[str, str] = {}
    for tok, raw in zip(frame["tokens"], written.get("tokens") or []):
        per_side.setdefault(tok["side"], []).append(_area(idx, tmap, raw.get("at"), tok["xy"]))
        side_of[tok["id"]] = tok["side"]
    for s, a in per_side.items():
        if len(a) > config.TEAM_SIZE:
            raise SimilarError(f"the board's step has {len(a)} {s} players: at most {config.TEAM_SIZE}")
    util = [(u["kind"], side_of.get(u["thrower"]), _area(idx, tmap, raw.get("at"), u["xy"]))
            for u, raw in zip(frame["utility"], written.get("utility") or [])]
    sides = [s for s in SIDES if s in per_side]
    if not sides:
        raise SimilarError("the board's step has no player: put the players where they stand")
    forms = {s: [np.sort(np.array(per_side[s] + [idx.dead] * (config.TEAM_SIZE - len(per_side[s])),
                                  dtype=np.int16))] for s in sides}
    t = _seconds(q.get("t"), "t") if q.get("t") is not None else _clock(q.get("clock"))
    return _finish(Query("board", idx.map_key, sides, [0.0], forms, {}, util, t, 0.0,
                         sides[0] if len(sides) == 1 else None, None,
                         label=f"board, step {step + 1}" + (f" ({laid['labels'][step]})" if laid["labels"][step] else "")),
                   idx)


@lru_cache(maxsize=8)
def _tmap(map_key: str):
    from src.layer2_round.tactical_map import load_tactical_map
    return load_tactical_map(sc.workspace.game_map(map_key))


def _area(idx: sc.Index, tmap, at: object, xy: list[float]) -> int:
    """A piece's area: the region it was put on by name, the region its pin names, else the region its spot lies in
    (the nearest region's edge when it is on none)."""
    at = str(at or "").strip()
    region = at if at in idx.region_area else None
    m = _PIN.match(at)
    if region is None and m and m.group(1).strip() in idx.region_area:
        region = m.group(1).strip()
    if region is None:
        region = tmap.nearest(float(xy[0]), float(xy[1]))
    return idx.region_area[region]


# ── shared ──────────────────────────────────────────────────────────────────
def _finish(q: Query, idx: sc.Index) -> Query:
    areas = idx.fm_areas()
    q.alive = {s: int((q.forms[s][-1] != idx.dead).sum()) for s in q.sides}
    q.words = {s: fm.words(q.forms[s][-1], areas) for s in q.sides}
    q.area_names = list(idx.areas)
    return q


def _seconds(v: object, name: str) -> float | None:
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not np.isfinite(v) or not 0 <= v <= config.CHAT_MOMENT_MAX_SEC:
        raise SimilarError(f"{name} is seconds since freeze end")
    return float(v)


def _clock(v: object) -> float | None:
    """A clock as players read it before the plant ("1:15" left) as seconds since freeze end."""
    if v is None:
        return None
    m = _CLOCK.match(str(v))
    if not m:
        raise SimilarError('clock is the round clock before the plant, "m:ss" left')
    return max(0.0, config.GAME_ROUND_TIME_SEC - (int(m.group(1)) * 60 + int(m.group(2))))
