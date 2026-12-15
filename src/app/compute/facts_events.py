"""The facts store's event rows (facts.py, facts_schema.EVENTS), one round at a time, both teams, each from the
extractor that already makes it: the kill feed, the utility records (landing and throw spots in game units, never the
radar pixels: AGENTS 1.11), the bomb's planted record, layer 2's pushes, layer 1's ROTATING / RUSHING / LURKING /
CONTACT segments (on each player's living samples, as the tell engine reads them) and the spotted-by sightings
(living players only, both ways: AGENTS 1.9; one player's sightings of one enemy TRIGGER_SIGHT_GAP_SEC apart or
closer are one, as layer 2's triggers merge them). Kill details use one vocabulary with the grenade rows
(facts_demo.kill_detail).

Kills, grenades and the bomb also carry `px` / `opx`: the spot of `region` / `other_region` in radar pixels (a
grenade's `opx` is where it was thrown from), for placing only (the chat board's positions, AGENTS 1.11); facts.build
moves them out of the rows into the events table's own arrays, beside its columns (not columns: nothing counts them)."""
from __future__ import annotations

import numpy as np

from src import config
from src.app.compute import roles
from src.app.compute.facts_demo import Demo
from src.app.compute.facts_rows import Round
from src.clock import after_plant, clock, seconds_left
from src.layer1_states.macrostates.contact import Contact
from src.layer1_states.macrostates.lurking import Lurking
from src.layer1_states.macrostates.rotating import Rotating
from src.layer1_states.macrostates.rushing import Rushing

SEGMENTS = {Rotating.NAME: "rotate", Rushing.NAME: "rush", Lurking.NAME: "lurk", Contact.NAME: "contact"}
MOVES_TO = ("rotate", "rush", "push")       # placed where the move ends; a lurk or a fight where it starts
GRENADES = ("smoke", "flash", "he", "molotov", "decoy")


def _t(x: float | None) -> float | None:
    return None if x is None else round(float(x), 2)


def _spot(x: float | None, y: float | None) -> list[float] | None:
    """A record's radar pixels as an event's `px` (None when it has none)."""
    if x is None or y is None or not (np.isfinite(float(x)) and np.isfinite(float(y))):
        return None
    return [round(float(x), 1), round(float(y), 1)]


def time_left(t: float, plant_t: float | None) -> float:
    """Seconds left on the running timer at t (src/clock.py seconds_left): the round's, after the plant the bomb's."""
    return round(seconds_left(t, plant_t), 2)


def _event(d: Demo, r: Round, map_key: str, kind: str, t: float, p: str | None, region: str | None, *,
           team: str | None = None, t_end: float | None = None, start: str | None = None, other: str | None = None,
           other_region: str | None = None, detail: str | None = None, headshot: bool | None = None,
           opening: bool = False, px: list | None = None, opx: list | None = None) -> dict:
    area, group = d.place(region)
    o_area, o_group = d.place(other_region)
    team = r.team_of.get(p, team) if p else team
    plant = r.plant_t
    us, them = r.alive("us", t), r.alive("them", t)
    hit = None if r.hit_t is None else round(float(t) - r.hit_t, 2)
    return {"key": r.key, "match": d.stem, "round": r.n, "map": map_key, "t": _t(t), "t_end": _t(t_end),
            "clock": clock(t, plant), "after_plant": after_plant(t, plant), "kind": kind, "team": team,
            "side": None if team is None else (r.side if team == "us" else ("CT" if r.side == "T" else "T")),
            "player": d.names.get(p, p) if p else None, "region": region, "area": area, "group": group,
            "from_area": d.place(start)[0], "other_player": d.names.get(other, other) if other else None,
            "other_region": other_region, "other_area": o_area, "other_group": o_group, "detail": detail,
            "headshot": headshot, "first": False, "nth": None, "opening": opening, "traded": None, "trade_of": None,
            "alive_us": us, "alive_them": them,
            "man_adv": us - them, "t_from_hit": hit, "before_hit": None if hit is None else hit < 0,
            "time_left": time_left(t, plant), "px": px, "opx": opx}


def trade_marks(r: Round) -> tuple[set[str], dict[str, str]]:
    """(the players whose death was traded, killer -> the player whose death the kill on that killer avenged) by the
    Roles tab's rule (src/app/compute/roles.py `trades`: a teammate kills the killer within TACTICS_TRADE_SEC, layer
    2's firearm kills only: no grenade or fire). A player dies once a round, so a traded death names its kill row and
    the kill on its killer is the trade; a killer who took several of them before he fell avenges the latest."""
    traded, avenged = set(), {}
    for side in ("T", "CT"):
        _, was = roles.trades(r.tr, side)
        for _, victim, killer in sorted(roles.deaths(r.tr, side)):
            if was[victim]:
                traded.add(victim)
                avenged[killer] = victim
    return traded, avenged


def kills(d: Demo, r: Round, mk: str) -> list[dict]:
    """An enemy killed: `kill` (the killer's; `opening` on the round's first; `traded`, `trade_of`: trade_marks); any
    other death (a teammate, the bomb, a fall, himself): `other_death` (the victim's, the killer as the other
    player)."""
    out = []
    ks = r.enemy_kills()
    traded, avenged = trade_marks(r)
    for k in r.kills:
        t, a, v = float(k["t"]), k["a"], k["v"]
        before = d.region(r.rnd, v, t - 1.0 / config.SAMPLE_HZ)
        if k["team"] is not None and k["victim_team"] not in (None, k["team"]):
            out.append(_event(d, r, mk, "kill", t, a, d.region(r.rnd, a, t), other=v, other_region=before,
                              detail=k["gun"], headshot=bool(k.get("headshot")), opening=k is ks[0],
                              px=d.pixel(r.rnd, a, t), opx=d.pixel(r.rnd, v, t - 1.0 / config.SAMPLE_HZ)))
            of = avenged.get(v)
            out[-1] |= {"traded": v in traded, "trade_of": d.names.get(of, of) if of else None}
        elif v is not None and v in r.team_of:
            other = a not in (None, v)
            out.append(_event(d, r, mk, "other_death", t, v, before, other=a if other else None,
                              other_region=d.region(r.rnd, a, t) if other else None, detail=k["gun"],
                              px=d.pixel(r.rnd, v, t - 1.0 / config.SAMPLE_HZ),
                              opx=d.pixel(r.rnd, a, t) if other else None))
    return out


def grenades(d: Demo, r: Round, mk: str) -> list[dict]:
    """Every grenade that went off (a fizzled one never did): where it went off and where it was thrown from."""
    out = []
    for u in d.bundle.utils:
        if int(u.get("round", -1)) != r.rnd or u.get("type") not in GRENADES:
            continue
        p = u.get("thrower") if u.get("thrower") in r.team_of else d.who(r.rnd, u.get("slot"))
        side = u.get("side")
        team = None if side not in ("T", "CT") else ("us" if side == r.side else "them")
        throw = (u.get("throw") or {}).get("world")
        out.append(_event(d, r, mk, "grenade", float(u["t"]), p if p in r.team_of else None,
                          d.region_at(u.get("world")), team=team, start=d.region_at(throw), detail=u["type"],
                          px=_spot(u.get("x"), u.get("y")), opx=_spot(u.get("x0"), u.get("y0"))))
    return out


def bomb(d: Demo, r: Round, mk: str) -> list[dict]:
    """The plant (the planter's) and, when the round ended by it, the defuse (the CTs'; the demo names no defuser)."""
    c = next((c for c in d.bundle.c4 if int(c.get("round", -1)) == r.rnd and c.get("type") == "planted"), None)
    if c is None or not r.tr.plant:
        return []
    site, where, px = r.tr.plant[1], d.region_at(c.get("world")), _spot(c.get("x"), c.get("y"))
    out = [_event(d, r, mk, "plant", float(c["t0"]), d.who(r.rnd, c.get("slot")), where,
                  team="us" if r.side == "T" else "them", detail=site, px=px)]
    if r.tr.end_reason == "bomb_defused":
        out.append(_event(d, r, mk, "defuse", float(c["t1"]), None, where, team="us" if r.side == "CT" else "them",
                          detail=site, px=px))
    return out


def pushes(d: Demo, r: Round, mk: str) -> list[dict]:
    return [_event(d, r, mk, "push", p.t0, d.who(r.rnd, p.slot), p.region1, t_end=p.t1, start=p.region0)
            for p in d.pushes.get(r.rnd, [])]


def segments(d: Demo, r: Round, mk: str) -> list[dict]:
    """Layer 1's runs of each player's living samples (SEGMENTS), as the tell engine reads them."""
    out = []
    for p in r.players():
        tr = d.tracks.get((r.rnd, p))
        if tr is None:
            continue
        ts, st, reg = tr.ts[tr.alive], tr.macro[tr.alive], tr.regions[tr.alive]
        if not len(ts):
            continue
        cut = np.flatnonzero(st[1:] != st[:-1]) + 1
        for a, b in zip(np.r_[0, cut], np.r_[cut, len(st)]):
            kind = SEGMENTS.get(str(st[a]))
            if kind is None:
                continue
            here = reg[b - 1] if kind in MOVES_TO else reg[a]
            out.append(_event(d, r, mk, kind, float(ts[a]), p, None if here is None else str(here),
                              t_end=float(ts[b - 1]), start=None if reg[a] is None else str(reg[a])))
    return out


def sightings(d: Demo, r: Round, mk: str) -> list[dict]:
    """Each time a living player saw a living enemy (the spotted-by list's living spotters)."""
    spans: dict[tuple[str, str], list[list[float]]] = {}
    for s in d.bundle.events.get("spotted", []):
        if int(s.get("round", -1)) != r.rnd:
            continue
        seen = d.who(r.rnd, s.get("slot"))
        for x in s.get("alive", []):
            who = d.who(r.rnd, x)
            if who in r.team_of and seen in r.team_of and r.team_of[who] != r.team_of[seen]:
                spans.setdefault((who, seen), []).append([float(s["t0"]), float(s["t1"])])
    out = []
    for (who, seen), xs in spans.items():
        merged: list[list[float]] = []
        for t0, t1 in sorted(xs):
            if merged and t0 - merged[-1][1] <= config.TRIGGER_SIGHT_GAP_SEC:
                merged[-1][1] = max(merged[-1][1], t1)
            else:
                merged.append([t0, t1])
        out += [_event(d, r, mk, "sighting", t0, who, d.region(r.rnd, who, t0), t_end=t1, other=seen,
                       other_region=d.region(r.rnd, seen, t0)) for t0, t1 in merged]
    return out


def event_rows(d: Demo, r: Round, mk: str) -> list[dict]:
    """Every event of the round by time, `nth` counting each team's events of each kind in that order (a grenade: of
    its grenade kind, so its first smoke and its first flash are both 1) and `first` on each nth 1."""
    rows = kills(d, r, mk) + grenades(d, r, mk) + bomb(d, r, mk) + pushes(d, r, mk) + segments(d, r, mk) + sightings(d, r, mk)
    rows.sort(key=lambda e: (e["t"], e["kind"], e["player"] or ""))
    seen: dict[tuple, int] = {}
    for e in rows:
        what = (e["team"], e["kind"], e["detail"] if e["kind"] == "grenade" else None)
        if e["team"] is not None:
            seen[what] = e["nth"] = seen.get(what, 0) + 1
            e["first"] = e["nth"] == 1
    return rows
