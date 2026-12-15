"""Per-player T cards (designs/formation_design.md section 14): the CT cards' reading (ct_cards.py) on the T side,
where each T of the team stands before his first duel or the hit, read from his holds (layer 2's t_round_holds,
src/layer2_round/ct_holds_demo.py with side "T").

Per player and round, as on CT (ct_cards' module doc): the window runs from freeze end to his own first duel, capped
at the round's cut (the Ts' first team hit, else the plant, else the end); his spot is his longest stay in it (in a
transit area, T spawn on Ancient, from PLAYER_TRANSIT_SPOT_SEC), else where his window ended (on the move); the
transit areas are read from the T rounds (team and field) as on CT. T only:
  roles     layer 2's roles in the round's primary attempt (round_roles): the entry (first onto the site or first
            in a duel at its door) and the lurkers (detached from the pack by travel distance). No attempt: neither.
  route     the areas he passed through, outside the transit areas, from freeze end to his spot (the spot's area
            last): "Ramp > Cave".
Against the field (`versus`): per card's main area the share of rounds someone's spot is there, team against field,
exact within matches with BH over the page's comparisons (ct_cards._test, tag), as on CT. No pushes on T.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

import numpy as np

from src import config
from src.layer2_round.ct_holds_demo import demo_ct_holds
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.tactical_map import load_tactical_map
from src.layer3_reads.indicators.search import bh
from src.layer3_reads.players.ct_cards import (CONFIG_KEYS, _held, _row, _test, baseline, card, mates, roles,
                                               sorted_cards, tag, transit_areas, visits)
from src.layer3_reads.playmatch.formation import area_names

MAX_ROUTES = 3


def route(runs: list, end: float, area_of: dict[str, str], transit: frozenset[str]) -> str:
    """The areas he passed through before `end`, outside the transit areas, in order (module doc)."""
    out: list[str] = []
    for a, t0, _ in visits(runs, area_of):
        if t0 > end:
            break
        if a not in transit and (not out or out[-1] != a):
            out.append(a)
    return " > ".join(out)


def _t_row(r: dict, p: str, demo: str, area_of: dict[str, str], transit: frozenset[str], roster: set[str],
           names: dict[str, str]) -> dict:
    """One T player's round: the CT row's reading (ct_cards._row, no pushes) plus his roles and route."""
    row = _row(r, p, demo, float(r["cut"]), [], area_of, transit, roster, names)
    ro = r.get("roles") or {}
    end = row["spot"]["t0"] if row["spot"] else row["end"]
    return row | {"entry": ro.get("entry") == p, "lurk": p in (ro.get("lurkers") or []),
                  "attempt": bool(ro), "route": route(r["players"][p]["runs"], end, area_of, transit)}


def _side_rows(holds: dict, side: str, roster: set[str], area_of: dict[str, str],
               transit: frozenset[str]) -> list[list[dict]]:
    own = roster if side == "team" else set(holds["field_roster"])
    return [[_t_row(r, p, holds["demo"], area_of, transit, own, holds["names"]) for p in r["players"]]
            for r in holds[side]]


def t_card(pid: str, name: str, standin: bool, rows: list[dict], geo) -> dict:
    """ct_cards.card plus his roles (entry, lurk, of his rounds with an attempt) and his top routes to his spots."""
    c = card(pid, name, standin, rows, geo)
    att = [r for r in rows if r["attempt"]]
    routes = Counter(r["route"] for r in rows if r["route"])
    c |= {"roles": {"attempts": len(att), "entry": sum(r["entry"] for r in att), "lurk": sum(r["lurk"] for r in att)},
          "routes": [[w, k] for w, k in sorted(routes.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_ROUTES]],
          "route_n": sum(routes.values())}
    for x, r in zip(c["rounds"], rows):
        x |= {"entry": r["entry"], "lurk": r["lurk"]}
    return c


def versus(res: dict, team: list[list[dict]], field: list[list[dict]]) -> list[dict]:
    """Per main area of a card, the share of rounds someone's spot is there against the field's
    (`res["team"]["areas"][a]["vs"]["share"]`); BH over them and each one's tag (ct_cards.tag)."""
    tests = []
    for a in dict.fromkeys(c["main"] for c in res["cards"] if c["main"]):
        res["team"]["areas"][a]["vs"] = {"share": _test(_held(team, a), _held(field, a))}
        tests.append(res["team"]["areas"][a]["vs"]["share"])
    tested = [t for t in tests if t["p"] is not None]
    for t, q in zip(tested, bh(np.array([t["p"] for t in tested], dtype=float))):
        t["q"] = round(float(q), 4)
    for t in tests:
        t["tag"] = tag(t)
    return tests


def result(demos: list[Path], roster: set[str]) -> dict:
    """The T cards of the roster's players and the field baseline (module doc), in the CT cards' shape."""
    holds = [demo_ct_holds(d, roster, "T") for d in demos]
    map_name = holds[0]["map"]
    tmap = load_tactical_map(map_name)
    geo, area_of = nav_geometry(tmap), area_names(tmap)
    transit, stats = transit_areas([r for h in holds for s in ("team", "field") for r in h[s]], area_of)
    team, field = [], []
    for h in holds:
        team += _side_rows(h, "team", roster, area_of, transit)
        field += _side_rows(h, "field", roster, area_of, transit)
    names = {k: v for h in holds for k, v in h["names"].items()}
    per: dict[str, list[dict]] = {}
    for r in (r for rr in team for r in rr):
        per.setdefault(r["player"], []).append(r)
    cards = [t_card(p, names.get(p, p), p not in roster, rows, geo) | {"mates": mates(team, p)} for p, rows in per.items()]
    roles(cards, field, geo)
    cards = sorted_cards(cards)
    order = list(dict.fromkeys(area_of[n] for n in tmap.names))
    res = {"side": "T", "map": map_name, "transit": sorted(transit), "transit_stats": stats, "rounds": len(team),
           "field_rounds": len(field), "cards": cards, "team": baseline(team, order),
           "field": baseline(field, order), "config": {k: getattr(config, k) for k in CONFIG_KEYS}}
    versus(res, team, field)
    return res
