"""A replay moment the coach asks about (designs/chat_design.md section 5c): the shared replay's "Ask about this
moment" sends {demo, round, t} (t: seconds since freeze end), and the question goes to the model with that moment's
facts as four results it reads and references like any query result (r1 to r4; its own queries go on from r5), so
every number about the moment is printed from a cell and checked as the rest (src/app/chat/render.py, verify.py):

    r1  the players: one row per player of both teams, alive, health, the weapon in hand, region (null when dead)
    r2  the grenades in the air or still burning: kind, team, thrower, landing region, in the air / landed, seconds
        left of a landed smoke or fire
    r3  what happened in the config.CHAT_MOMENT_BEFORE_SEC before it: the facts store's own event rows of the round
    r4  the round: clock, side, score, the men alive, both buys and money (the facts' rounds row), the bomb

Only that moment: nothing of other rounds (the model queries those with the normal tools, "what usually happens
after this"). The players and grenades come from the replay's own packed round (src/app/api/rounds.py, the blob the
page draws, decoded here as src/viewer/static/round_decode.js decodes it), their regions from the region editor's
map (game units: the radar pixels turned back, AGENTS 1.11); the round and the events from the facts. r1 and r2 carry
`points` for the page (the board's positions, src/app/chat/board.py; the replay at the moment, src/app/chat/radar.py),
stripped from what the model reads (llm.PAGE_ONLY).

An interval (the replay's "Ask about this" over a span of its timeline): the same request with `t0`, its start
(`t` its end), and the same four results read over the span: r1 the players at its end plus where each started
(`from`), the regions he passed (`via`) and the damage he dealt and took in it; r2 the grenades thrown in it; r3 the
facts' events of it; r4 the round at its end plus the clock and the men alive at its start.

`build` is pure (a decoded round and a `locate(x_px, y_px) -> region` in), `load` finds the round of a team's demo."""
from __future__ import annotations

import base64
import gzip
import json
from typing import Callable

import numpy as np

from src import config
from src.app.chat import board_round, query
from src.clock import clock

IDS = ("r1", "r2", "r3", "r4")
EVENT_COLS = ("kind", "team", "player", "detail", "region", "other_player")
TEAMS = ["us", "them"]          # a moment point's group: its team


class MomentError(ValueError):
    """The moment cannot be read (no such round in the facts, a malformed request)."""


# ── the request ──────────────────────────────────────────────────────────────────────────────────────────────────
def parse(spec: object) -> dict:
    """{demo, round, t} (an interval: + t0, its start) from the request body's `moment`, checked; MomentError (the
    route's 400) otherwise."""
    if not isinstance(spec, dict):
        raise MomentError('a moment is {"demo": "<demo stem>", "round": <in-game round>, "t": <seconds>}')
    demo, rnd, t = spec.get("demo"), spec.get("round"), spec.get("t")
    if not isinstance(demo, str) or not demo.strip() or "/" in demo or "\\" in demo:
        raise MomentError("moment.demo must be a demo stem")
    if isinstance(rnd, bool) or not isinstance(rnd, int) or rnd < 1:
        raise MomentError("moment.round must be a round number from 1")
    if isinstance(t, bool) or not isinstance(t, (int, float)) or not np.isfinite(t) or not 0 <= t <= config.CHAT_MOMENT_MAX_SEC:
        raise MomentError("moment.t must be the seconds since freeze end")
    out = {"demo": demo, "round": rnd, "t": round(float(t), 2)}
    t0 = spec.get("t0")
    if t0 is not None:
        if isinstance(t0, bool) or not isinstance(t0, (int, float)) or not np.isfinite(t0) or not 0 <= t0 < t:
            raise MomentError("moment.t0 must be the interval's start, in seconds since freeze end, before moment.t")
        if t - t0 > config.CHAT_SPAN_MAX_SEC:
            raise MomentError(f"an interval is at most {config.CHAT_SPAN_MAX_SEC:g} s long: select a shorter one")
        out["t0"] = round(float(t0), 2)
    return out


def load(team_id: str, facts: query.Facts, spec: dict) -> dict:
    """The moment of `spec` (parse) in a workspace team's demo: build() on the replay's own round. MomentError when
    the round is not in the team's facts, FileNotFoundError / KeyError when its demo or round cannot be read."""
    from src.app.api import rounds               # the route's packed rounds: imported when a moment is asked about
    from src.data.map_transform import pixel_to_game
    from src.layer2_round.tactical_map import load_tactical_map
    key = f"{spec['demo']}:{spec['round']}"
    if board_round.is_board(spec["demo"]):
        raise MomentError("this is a board the chat drew, not a round of their demos: ask about it in words")
    if key not in facts.index:
        raise MomentError(f"round {spec['round']} of {spec['demo']} is not in this team's facts")
    payload = rounds.round_payload(team_id, spec["demo"], spec["round"])
    packed = json.loads(gzip.decompress(base64.b64decode(payload["blob"])))
    tmap = load_tactical_map(payload["map"])

    def locate(x: float, y: float) -> str | None:
        gx, gy = pixel_to_game(payload["map"], x, y)
        region = tmap.locate(np.array([gx]), np.array([gy]), None)[0]
        return None if region is None else str(region)
    return build(facts, key, spec["t"], packed, locate, spec.get("t0"))


# ── the facts of one moment ──────────────────────────────────────────────────────────────────────────────────────
def build(facts: query.Facts, key: str, t: float, packed: dict, locate: Callable[[float, float], str | None],
          t0: float | None = None) -> dict:
    """{key, t, clock, label, results: {r1..r4}} for the moment `t` of round `key`; `packed` the round as
    src/viewer/pack.pack_round packs it (plus its `weapons`). With `t0` the interval from t0 to t (+ t0, clock0):
    the same results over the span (module doc)."""
    from src.viewer.pack import FLAGS, POS_SCALE
    rnd = _round_row(facts, key)
    side = rnd.get("side")
    grid = _arr(packed["t"], "<i4") / 1000.0
    i = _sample(grid, t)
    plant = lambda at: next((float(c["t0"]) for c in packed.get("bomb") or [] if c.get("type") == "planted"  # noqa: E731
                             and c.get("t0") is not None and float(c["t0"]) <= at), None)
    now = clock(t, plant(t))
    start = None if t0 is None else clock(t0, plant(t0))
    name = (facts.index.get(key) or {}).get("label", key)
    label = f"{name}, {now}" if t0 is None else f"{name}, from {start} to {now}"
    players = [_player(p, i, side, packed.get("weapons") or [], locate, POS_SCALE, FLAGS["alive"])
               for p in packed.get("players") or []]
    team_of = {p["slot"]: p["row"][1] for p in players}
    at = (key, t, now)
    res = {
        "r1": _players(at, label, players),
        "r2": _grenades(at, label, packed.get("grenades") or [], team_of, {p["slot"]: p["row"][0] for p in players},
                        locate, t0),
        "r3": _before(facts, key, label, t, t0),
        "r4": _round(key, label, rnd, now, players, packed.get("bomb") or [], t),
    }
    if t0 is not None:
        _over_span(res, packed, players, (_sample(grid, t0), i), (t0, t, start), side, locate)
    for r in res.values():          # the points' map: the facts' name of it (the board checks it)
        if "points" in r:
            r["points"]["map"] = (facts.index.get(key) or {}).get("map")
            if t0 is not None:
                r["points"]["span"] = [t0, t]
    return {"key": key, "t": t, "clock": now, "label": label, "results": res,
            **({} if t0 is None else {"t0": t0, "clock0": start})}


def _sample(grid: np.ndarray, t: float) -> int:
    return max(0, int(np.searchsorted(grid, t, side="right")) - 1)


def _over_span(res: dict, packed: dict, players: list[dict], ij: tuple[int, int], span: tuple, side: str | None,
               locate) -> None:
    """The interval's own columns on the moment's results: r1 gets each player's region at the start (`from`), the
    regions he passed in order (`via`) and the damage he dealt and took in the span (the round's hurt records);
    r4 the clock and the men alive at the start and the span's length."""
    from src.viewer.pack import FLAGS, POS_SCALE
    t0, t1, start = span
    dealt, taken = {}, {}
    for when, victim, attacker, dmg in packed.get("hurt") or []:
        if t0 <= float(when) <= t1:
            taken[victim] = taken.get(victim, 0) + int(dmg)
            dealt[attacker] = dealt.get(attacker, 0) + int(dmg)
    by_slot = {p.get("slot"): p for p in packed.get("players") or []}
    was = {"us": 0, "them": 0}
    extra = {}
    for p in players:
        raw = by_slot[p["slot"]]
        first = _player(raw, ij[0], side, [], locate, POS_SCALE, FLAGS["alive"])["row"]
        if first[3] and first[1] in was:
            was[first[1]] += 1
        extra[p["row"][0]] = [first[6], _via(raw, ij, locate, POS_SCALE, FLAGS["alive"]),
                              dealt.get(p["slot"], 0), taken.get(p["slot"], 0)]
    r1 = res["r1"]
    r1["columns"] += ["from", "via", "dealt", "taken"]
    r1["units"].update({c: None for c in ("from", "via", "dealt", "taken")})
    for row in r1["rows"]:
        row += extra[row[0]]
    r1["title"] = "The players over this interval"
    r1["describe"] += ("; over the interval: from (his region at its start), via (the regions he passed, in order), "
                       "dealt and taken (damage to and from enemies in it); alive, hp, weapon and region are at "
                       "its end")
    r4 = res["r4"]
    r4["columns"] += ["clock_start", "alive_us_start", "alive_them_start", "seconds"]
    r4["units"].update({"clock_start": None, "alive_us_start": None, "alive_them_start": None, "seconds": "s"})
    r4["rows"][0] += [start, was["us"], was["them"], round(t1 - t0, 1)]
    r4["title"] = "The round over this interval"
    r4["describe"] += "; clock, the men alive and the bomb are at the interval's end, the _start columns at its start"


def _via(p: dict, ij: tuple[int, int], locate, scale: float, alive_flag: int) -> str | None:
    """The regions a player passed from sample i to j while alive, in the order he first entered each ("Middle >
    Donut > A-Main"), read every config.CHAT_SPAN_STEP_SEC; None when he was dead throughout."""
    xs, ys, fl = _arr(p["x"], "<i2"), _arr(p["y"], "<i2"), _arr(p["fl"], "u1")
    step = max(1, int(round(config.CHAT_SPAN_STEP_SEC * config.SAMPLE_HZ)))
    seen: list[str] = []
    for k in [*range(ij[0], ij[1], step), ij[1]]:
        if not fl[k] & alive_flag:
            continue
        region = locate(float(xs[k]) / scale, float(ys[k]) / scale)
        if region is not None and region not in seen:        # each region once, at his first step into it
            seen.append(region)
    return " > ".join(seen) if seen else None


def intro(m: dict) -> str:
    """The words that bring the moment (or the interval) to the model, before the coach's question (its results
    follow as JSON)."""
    tail = (f"reference their cells as any result's: a row is named by its first column (a player, a grenade, an "
            f"event), r4's one row is all. Your own tools' results are numbered from r5. Start your answer from these "
            f"facts, the coach's situation: who is low on hp or hurt, which smokes and fires are up and where they "
            f"cut, who just pushed, traded or died and where, the men alive, and both buys (an eco or half buy said "
            f"as such); say what they mean for the next seconds. Then, for what usually follows a moment like this, "
            f"run similar_rounds with match moment and tell the closest rounds and what happened in them, as support "
            f"for that read or against it, never in its place; query or look up only what it does not answer.")
    if m.get("t0") is not None:
        return (f"The coach selected an interval of a replay and is asking about it: {m['label']} (round key "
                f"{m['key']}, from {m['t0']} s to {m['t']} s after freeze end). Its facts are already in this turn "
                f"as results r1 to r4 (r1 the players: where each started, the regions he passed, where he ended, "
                f"the damage he dealt and took; r2 the grenades thrown in it; r3 what happened in it; r4 the round: "
                f"score, the men alive at its start and end, buys, money, the bomb); {tail}")
    return (f"The coach is asking about a moment of a replay: {m['label']} (round key {m['key']}, {m['t']} s after "
            f"freeze end). Its facts are already in this turn as results r1 to r4 (r1 the players, r2 the grenades "
            f"in the air or burning, r3 what happened in the {config.CHAT_MOMENT_BEFORE_SEC:g} s before, r4 the "
            f"round: score, men alive, buys, money); {tail}")


def _round_row(facts: query.Facts, key: str) -> dict:
    if "rounds" not in facts.tables:
        return {}
    keys = facts.column("rounds", "key").raw
    hit = [j for j, k in enumerate(keys) if k == key]
    if not hit:
        return {}
    return {c: facts.column("rounds", c).raw[hit[0]] for c in facts.columns("rounds")}


def _arr(b64: str, dtype: str) -> np.ndarray:
    return np.frombuffer(base64.b64decode(b64), dtype=dtype)


def _player(p: dict, i: int, side: str | None, weapons: list[str], locate, scale: float, alive_flag: int) -> dict:
    x, y = float(_arr(p["x"], "<i2")[i]) / scale, float(_arr(p["y"], "<i2")[i]) / scale
    alive = bool(_arr(p["fl"], "u1")[i] & alive_flag)
    wep = int(_arr(p["wep"], "u1")[i])
    team = None if side is None else ("us" if p.get("side") == side else "them")
    region = locate(x, y) if alive else None
    row = [str(p.get("name")), team, p.get("side"), alive, int(_arr(p["hp"], "u1")[i]) if alive else 0,
           (weapons[wep] or None) if alive and 0 < wep < len(weapons) else None, region]
    return {"slot": p.get("slot"), "row": row, "xy": [round(x, 1), round(y, 1)] if alive else None}


def _result(rid: str, key: str, title: str, describe: str, columns: list[str], rows: list[list],
            label_cols: int, units: dict | None = None) -> dict:
    labels = [query._label(tuple(r[:label_cols])) for r in rows] if label_cols else ["all"]
    return {"id": rid, "ok": True, "query": None, "measure": "moment", "title": title, "describe": describe,
            "total_rounds": 1, "columns": columns, "units": {c: (units or {}).get(c) for c in columns},
            "label_cols": label_cols, "rows": rows, "rows_total": len(rows), "test": None,
            "rounds": {lab: [key] for lab in labels}, "warnings": [], "notes": []}


def _spots(groups: list[str], pts: list[list]) -> dict:
    """A moment result's spots: each point [x, y, group index, key, t, clock, its row]."""
    return {"map": None, "groups": groups, "points": pts}


def _players(at: tuple, label: str, players: list[dict]) -> dict:
    key = at[0]
    rows = sorted((p for p in players), key=lambda p: (p["row"][1] != "us", not p["row"][3], p["row"][0]))
    res = _result("r1", key, "The players at this moment",
                  f"every player of both teams at {label}: team (us = the scouted team), side, alive, health, the "
                  f"weapon in hand, region (null when dead)",
                  ["player", "team", "side", "alive", "hp", "weapon", "region"], [p["row"] for p in rows], 1)
    res["points"] = _spots(TEAMS, [[*p["xy"], _team_index(p["row"][1]), *at, p["row"][0]] for p in rows if p["xy"]])
    return res


def _team_index(team: str | None) -> int:
    return TEAMS.index(team) if team in TEAMS else 0


def _grenades(at: tuple, label: str, nades: list[dict], team_of: dict, name_of: dict, locate,
              since: float | None = None) -> dict:
    """The grenades in the air or burning at the moment; with `since` (an interval's start) the ones thrown in the
    interval instead, each with its state at the end (a grenade that went off and is gone: "over")."""
    key, t = at[0], at[1]
    rows, pts, seen = [], [], set()
    for g in sorted(nades, key=lambda g: float(g.get("t0") or 0)):
        t0, land, gone = (None if g.get(k) is None else float(g[k]) for k in ("t0", "t", "t1"))
        if t0 is None or t0 > t or (since is not None and t0 < since):
            continue
        flying = land is not None and t < land
        burning = not flying and gone is not None and land is not None and gone > land and t <= gone
        if not (flying or burning or since is not None):
            continue
        to = g.get("to") or [None, None]
        region = locate(float(to[0]), float(to[1])) if None not in to else None
        who = name_of.get(g.get("slot"))
        name = f"{g.get('kind')} by {who or 'unknown'}"
        if name in seen:
            name = f"{name} at {region}"
        if name in seen:
            continue
        seen.add(name)
        left = round(gone - t, 1) if burning else None
        team = team_of.get(g.get("slot"))
        rows.append([name, g.get("kind"), team, who, region, "in the air" if flying else "landed" if burning
                     else "over", left])
        if None not in to:
            pts.append([round(float(to[0]), 1), round(float(to[1]), 1), _team_index(team), *at, name])
    what = ("the grenades in the air or still burning at" if since is None else "the grenades thrown in the interval")
    res = _result("r2", key, "Grenades in the air or burning" if since is None else "Grenades thrown in this interval",
                  f"{what} {label}: kind, team, thrower, region (where it lands), state"
                  f"{'' if since is None else ' at the end of the interval'}, seconds left of a landed smoke or fire",
                  ["grenade", "kind", "team", "player", "region", "state", "left"], rows, 1, {"left": "s"})
    res["points"] = _spots(TEAMS, pts)
    return res


def _before(facts: query.Facts, key: str, label: str, t: float, since: float | None = None) -> dict:
    """The facts' event rows of the round from CHAT_MOMENT_BEFORE_SEC before the moment to it, in time order; with
    `since` (an interval's start) the ones from there to it."""
    rows = []
    if "events" in facts.tables:
        keys, ts = facts.column("events", "key").raw, facts.column("events", "t").raw
        lo = t - config.CHAT_MOMENT_BEFORE_SEC if since is None else since
        cols = {c: facts.column("events", c).raw for c in ("clock", *EVENT_COLS) if facts.has("events", c)}
        hits = sorted((float(ts[j]), j) for j in range(len(keys)) if keys[j] == key and ts[j] is not None
                      and lo <= float(ts[j]) <= t)
        seen: set[str] = set()
        for when, j in hits:
            get = {c: v[j] for c, v in cols.items()}
            what = get.get("detail") if get.get("kind") == "grenade" and get.get("detail") else get.get("kind")
            name = f"{what} by {get.get('player') or get.get('team') or 'unknown'}"
            for extra in (f" on {get.get('other_player')}", f" in {get.get('region')}"):
                if name in seen:
                    name += extra
            if name in seen:
                continue
            seen.add(name)
            rows.append([name, round(t - when, 1), get.get("clock"), *[get.get(c) for c in EVENT_COLS]])
    sec = f"{config.CHAT_MOMENT_BEFORE_SEC:g}"
    title, what = (f"The {sec} s before this moment", f"what happened in the {sec} s before {label}") \
        if since is None else ("What happened in this interval", f"what happened in the interval {label}")
    return _result("r3", key, title,
                   f"{what} (the facts' events of the round): ago (seconds before "
                   f"{'the moment' if since is None else 'its end'}), clock, kind, team, player, detail, region, "
                   f"other_player",
                   ["event", "ago", "clock", *EVENT_COLS], rows, 1, {"ago": "s"})


def _round(key: str, label: str, rnd: dict, now: str, players: list[dict], bomb: list[dict], t: float) -> dict:
    alive = {team: sum(1 for p in players if p["row"][1] == team and p["row"][3]) for team in ("us", "them")}
    planted = next((c for c in bomb if c.get("type") == "planted" and c.get("t0") is not None
                    and float(c["t0"]) <= t), None)
    dropped = any(c.get("type") == "dropped" and c.get("t0") is not None and float(c["t0"]) <= t
                  and (c.get("t1") is None or t <= float(c["t1"])) for c in bomb)
    state = (f"planted at {rnd.get('plant')}" if rnd.get("plant") else "planted") if planted else \
        "dropped" if dropped else "carried"
    row = [now, rnd.get("side"), rnd.get("opponent"), rnd.get("score_us"), rnd.get("score_them"), alive["us"],
           alive["them"], rnd.get("buy"), rnd.get("opp_buy"), rnd.get("money"), rnd.get("opp_money"), state]
    return _result("r4", key, "The round at this moment",
                   f"the round at {label}: clock, the scouted team's side, the opponent, the score before the "
                   f"round, the men alive now, both teams' buys and money left at freeze end, the bomb",
                   ["clock", "side", "opponent", "score_us", "score_them", "alive_us", "alive_them", "buy",
                    "opp_buy", "money", "opp_money", "bomb"], [row], 0, {"money": "$", "opp_money": "$"})
