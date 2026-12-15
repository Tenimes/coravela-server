"""Per-player CT cards (designs/formation_design.md section 13): where each CT of the team holds, read from his holds,
not from the team's setup moment (which reads arrivals: the CT review, 2026-11-19).

Per player and round (layer 2's holds, src/layer2_round/ct_holds_demo.py; formation matching's areas):
  window      freeze end to his own first duel (his first kill, death or firearm damage either way), capped at the
              round's cut (layer 2's ct_pushes: the Ts' first team hit, else the plant, else the end), so a rotation
              after the hit never counts; PLAYER_SPOT_END "round" ends it at the round's first contact instead (on
              FUT that is 18 s median, before many CTs have stopped: a third of Krabeni's rounds had no spot).
  spot        his longest stay (consecutive holds in one area, a sample or less apart, are one) that starts in the
              window, counted up to the window's end; a stay in a transit area counts only from
              PLAYER_TRANSIT_SPOT_SEC (dem0n's 13 s in Red Room is his spot, not a 4 s stop in B Short on his way
              back: the founder's review, 2026-11-19). Its area is his position that round, its region the one he
              held longest in it. Without a stay (he never stopped: Krabeni running through B into Cave and dying
              in Lamp Room) his spot is where his window ended, the last area outside the transit areas he was in
              (`moving`, no point on the heat map); none only when he was never outside them.
  transit     an area is transit when fewer than PLAYER_TRANSIT_HELD_SHARE of the CTs' visits to it (team and field,
              starting before the first contact, the whole visit) overlap a hold there, read from
              PLAYER_TRANSIT_MIN_VISITS visits or more (Ancient: CT spawn 6%, Connector 22%; every other area 39%+).
  time        the seconds he held each area (stays that can be a spot, in the window) over his seconds alive.
  pushes      his CT pushes (layer 2's ct_pushes): "take" when he had not yet held a stay that can be a spot
              PLAYER_HOLD_MIN_SEC before the push started (the push is how he reaches his spot: taking Cave or
              Middle early), "off" when he had (he leaves a held spot for the Ts' ground).
  duel        his first duel (layer 2): its area, his kills and whether he died.
Against the field (`versus`): each rate the page compares (the team's push rates; per card's main area the share of
rounds someone holds it and its holders' push rates; his own push rates there) with its luck check exact within
matches and a tag: "FUT-specific", "like other teams" or "unclear" (config's PLAYER_FIELD_* note).
`push_rounds` counts rounds with a push (any, early take, off a held spot) for the team and the field;
`push_kinds` labels each pusher's push take or off (the CT pushes page's column).
Per player (`card`): rounds, spots (areas with their regions, share of rounds and of time), by lineup (which five
played; a stand-in's rounds apart), by buy, per match, pushes, duels, the holds for a heat map, the rounds. The field
(the opponents' CT rounds in the same demos) cannot be compared by name, so by role (`baseline`): per area, the share
of field rounds where someone's spot is there, and the push rates of field CTs whose spot is there.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

import numpy as np

from src import config
from src.layer2_round.ct_holds_demo import demo_ct_holds
from src.layer2_round.ct_pushes_demo import demo_ct_pushes
from src.layer2_round.ct_round import area as group_of
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.tactical_map import load_tactical_map
from src.layer3_reads.indicators.search import bh, match_p
from src.layer3_reads.playmatch.formation import area_names

ROLE_ORDER = ("B", "Mid", "A")


def visits(runs: list, area_of: dict[str, str]) -> list[tuple[str, float, float]]:
    """(area, from, to) of each stay in one area, from a player's region runs (ct_holds.runs)."""
    gap = 1.5 / config.TACTICS_SAMPLE_HZ
    out: list[list] = []
    for region, t0, t1 in runs:
        a = area_of.get(region, region)
        if out and out[-1][0] == a and t0 - out[-1][2] <= gap:
            out[-1][2] = t1
        else:
            out.append([a, t0, t1])
    return [tuple(x) for x in out]


def transit_areas(rounds: list[dict], area_of: dict[str, str]) -> tuple[frozenset[str], dict[str, dict]]:
    """(the transit areas, per area {"visits", "held"}) over CT rounds (ct_holds.round_holds records; module doc)."""
    n, held = Counter(), Counter()
    for r in rounds:
        for x in r["players"].values():
            hs = [(h[0], h[1], area_of.get(h[2], h[2])) for h in x["holds"]]
            for a, t0, t1 in visits(x["runs"], area_of):
                if t0 < r["first"]:
                    n[a] += 1
                    held[a] += any(ha == a and h0 <= t1 and h1 >= t0 for h0, h1, ha in hs)
    stats = {a: {"visits": n[a], "held": round(held[a] / n[a], 3)} for a in sorted(n, key=lambda a: -n[a])}
    return frozenset(a for a, s in stats.items() if s["visits"] >= config.PLAYER_TRANSIT_MIN_VISITS
                     and s["held"] < config.PLAYER_TRANSIT_HELD_SHARE), stats


def stays(holds: list, area_of: dict[str, str]) -> list[list]:
    """Consecutive holds in one area, a sample or less apart, joined: [t0, t1, area, region, x, y] (the region and
    point of its longest hold)."""
    gap = 1.0 / config.TACTICS_SAMPLE_HZ + 1e-6
    out: list[list] = []
    for h in holds:
        a = area_of.get(h[2], h[2])
        if out and out[-1][2] == a and h[0] - out[-1][1] <= gap:
            best = out[-1][6]
            out[-1][1] = h[1]
            if h[1] - h[0] > best[1] - best[0]:
                out[-1][3:7] = [h[2], h[3], h[4], h]
        else:
            out.append([h[0], h[1], a, h[2], h[3], h[4], h])
    return [x[:6] for x in out]


def counts(area: str, dur: float, transit: frozenset[str]) -> bool:
    """A stay of `dur` seconds in `area` can be a spot: anywhere but a transit area, there from PLAYER_TRANSIT_SPOT_SEC."""
    return area not in transit or dur >= config.PLAYER_TRANSIT_SPOT_SEC - 1e-9


def spot(holds: list, end: float, area_of: dict[str, str], transit: frozenset[str]) -> list | None:
    """His spot in a round from his stays (module doc): [t0, t1 (up to `end`), area, region, x, y], or None."""
    ok = [x for x in stays(holds, area_of) if x[0] < end and counts(x[2], min(x[1], end) - x[0], transit)]
    if not ok:
        return None
    s = max(ok, key=lambda x: (min(x[1], end) - x[0], -x[0]))
    return [s[0], min(s[1], end), *s[2:]]


def moving_spot(runs: list, end: float, area_of: dict[str, str], transit: frozenset[str]) -> list | None:
    """Without a stay (module doc): [t0 (his arrival in that area), end, area, region] of the last region outside the
    transit areas he was in before `end`, or None."""
    last = None
    for region, t0, _ in runs:
        if t0 >= end:
            break
        a = area_of.get(region, region)
        if a not in transit:
            last = [t0 if last is None or last[2] != a else last[0], end, a, region]
    return last


def window_end(r: dict, x: dict, cut: float) -> float:
    """The end of his window (module doc)."""
    if config.PLAYER_SPOT_END == "round":
        return float(r["first"])
    return float(min(x["duel"]["t"] if x["duel"] else cut, cut))


def push_kind(push_t0: float, holds: list, area_of: dict[str, str], transit: frozenset[str]) -> str:
    """"off" when, before the push started, he had held a stay that can be a spot (`counts`) PLAYER_HOLD_MIN_SEC,
    else "take"."""
    held = any(s[0] + config.PLAYER_HOLD_MIN_SEC <= push_t0 + 1e-9 and counts(s[2], min(s[1], push_t0) - s[0], transit)
               for s in stays(holds, area_of) if s[0] < push_t0)
    return "off" if held else "take"


def _row(r: dict, p: str, demo: str, cut: float, pushes: list[dict], area_of: dict[str, str],
         transit: frozenset[str], roster: set[str], names: dict[str, str]) -> dict:
    """One player's round: his spot, time, pushes, duel (module doc)."""
    x = r["players"][p]
    end = window_end(r, x, cut)
    s = spot(x["holds"], end, area_of, transit)
    moving = s is None
    if moving:
        m = moving_spot(x["runs"], end, area_of, transit)
        s = None if m is None else [*m, None, None]
    held = Counter()
    for st in stays(x["holds"], area_of):
        if st[0] < end and counts(st[2], min(st[1], end) - st[0], transit):
            held[st[2]] += min(st[1], end) - st[0]
    dt = 1.0 / config.TACTICS_SAMPLE_HZ
    alive = sum(min(t1, end) - t0 + dt for _, t0, t1 in x["runs"] if t0 < end)
    mine = [m for q in pushes for m in q["members"] if m["player"] == p]
    d = x["duel"]
    return {"player": p, "key": r["key"], "demo": demo, "buy": r["buy"], "won": r["won"], "end": round(end, 2),
            "lineup": sorted(names.get(q, q) for q in r["players"] if q not in roster),
            "spot": None if s is None else {"area": s[2], "region": s[3], "t0": s[0], "t1": s[1], "x": s[4], "y": s[5],
                                             "moving": moving},
            "held": dict(held), "alive": alive,
            "pushes": [{"t0": m["t0"], "t1": m["t1"], "kind": push_kind(m["t0"], x["holds"], area_of, transit),
                        "to": area_of.get(m["to_region"], m["to_region"]), "outcome": m["outcome"]} for m in mine],
            "duel": None if d is None else {"area": area_of.get(d["region"], d["region"]), "t": d["t"],
                                            "kills": d["kills"], "died": d["died"]}}


def _share(rows: list[dict], area: str) -> float | None:
    return round(sum(1 for r in rows if r["spot"] and r["spot"]["area"] == area) / len(rows), 3) if rows else None


def _top(rows: list[dict]) -> tuple[str | None, int]:
    c = Counter(r["spot"]["area"] for r in rows if r["spot"])
    return min(c.items(), key=lambda kv: (-kv[1], kv[0])) if c else (None, 0)


def _split(rows: list[dict], key, main: str | None) -> list[dict]:
    """Per value of key(row): its rounds, his main area's share there, and his own top area there."""
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(key(r), []).append(r)
    out = []
    for k, g in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        top, kt = _top(g)
        out.append({"label": k, "n": len(g), "main_share": _share(g, main) if main else None, "top": top,
                    "top_k": kt, "read": len(g) >= config.PLAYER_CARD_MIN_ROUNDS})
    return out


def _pushes(rows: list[dict]) -> dict:
    """Rounds with a push of each kind and how his "off" pushes ended."""
    off = [q for r in rows for q in r["pushes"] if q["kind"] == "off"]
    return {"n": len(rows), "any": sum(bool(r["pushes"]) for r in rows),
            "take": sum(any(q["kind"] == "take" for q in r["pushes"]) for r in rows),
            "off": sum(any(q["kind"] == "off" for q in r["pushes"]) for r in rows),
            "off_pushes": len(off), "off_kills": sum(q["outcome"] == "kill" for q in off),
            "off_deaths": sum(q["outcome"] == "death" for q in off),
            "off_to": Counter(q["to"] for q in off).most_common()}


def _duels(rows: list[dict]) -> list[dict]:
    by: dict[str, list[dict]] = {}
    for r in rows:
        if r["duel"]:
            by.setdefault(r["duel"]["area"], []).append(r["duel"])
    return [{"area": a, "n": len(d), "kills": sum(x["kills"] for x in d), "deaths": sum(x["died"] for x in d)}
            for a, d in sorted(by.items(), key=lambda kv: (-len(kv[1]), kv[0]))]


def _group(geo, row: dict) -> str:
    """The map group (A, Mid, B) of a player-round's spot, by its region."""
    return group_of(geo, row["spot"]["region"])


def roles(cards: list[dict], field: list[list[dict]], geo) -> None:
    """Each card's role, in place: the group where his share of his rounds most exceeds the other teams' players'
    share there (`role_lift`), not the group of his single main area. One group can hold most of every side's
    player-rounds (the Ts wait at B on Ancient), and a player's rounds in a group can be split over several areas,
    so the main area alone made four Ts out of five "B" (dziugss stands in A areas in 41% of his rounds)."""
    base = Counter(_group(geo, r) for rr in field for r in rr if r["spot"])
    total = sum(base.values())
    if not total:
        return
    for c in cards:
        n = sum(c["groups"].values())
        if not n:
            continue
        lift = {g: (k / n) / (base[g] / total) for g, k in c["groups"].items() if base[g]}
        if lift:
            c["role"] = max(lift, key=lambda g: (lift[g], -ROLE_ORDER.index(g) if g in ROLE_ORDER else -9))
            c["role_lift"] = round(lift[c["role"]], 2)


def card(pid: str, name: str, standin: bool, rows: list[dict], geo) -> dict:
    """One player's card (module doc) from his rounds (_row)."""
    main, k = _top(rows)
    regions: dict[str, Counter] = {}
    for r in rows:
        if r["spot"]:
            regions.setdefault(r["spot"]["area"], Counter())[r["spot"]["region"]] += 1
    alive = sum(r["alive"] for r in rows) or 1.0
    held = Counter()
    for r in rows:
        held.update(r["held"])
    areas = [{"area": a, "k": sum(c.values()), "share": round(sum(c.values()) / len(rows), 3),
              "time": round(held[a] / alive, 3), "regions": c.most_common()}
             for a, c in sorted(regions.items(), key=lambda kv: (-sum(kv[1].values()), kv[0]))]
    groups = Counter(_group(geo, r) for r in rows if r["spot"])
    role = group_of(geo, regions[main].most_common(1)[0][0]) if main else "Mid"     # until roles() compares the field
    return {"id": pid, "name": name, "standin": standin, "n": len(rows), "role": role, "groups": dict(groups),
            "main": main, "main_k": k,
            "main_share": round(k / len(rows), 3) if rows else 0.0, "no_spot": sum(not r["spot"] for r in rows),
            "moving": sum(bool(r["spot"] and r["spot"]["moving"]) for r in rows),
            "areas": areas,
            "lineups": _split(rows, lambda r: "with " + ", ".join(r["lineup"]) if r["lineup"] else "regular five", main),
            "buys": _split(rows, lambda r: r["buy"], main),
            "matches": [{"demo": s["label"], "n": s["n"], "share": s["main_share"], "read": s["read"]}
                        for s in sorted(_split(rows, lambda r: r["demo"], main), key=lambda s: s["label"])],
            "pushes": _pushes(rows), "duels": _duels(rows),
            "heat": [[r["spot"]["x"], r["spot"]["y"], round(r["spot"]["t1"] - r["spot"]["t0"], 1), r["spot"]["area"]]
                     for r in rows if r["spot"] and not r["spot"]["moving"]],
            "rounds": [{"key": r["key"], "area": r["spot"]["area"] if r["spot"] else None,
                        "region": r["spot"]["region"] if r["spot"] else None,
                        "t0": r["spot"]["t0"] if r["spot"] else None,
                        "moving": bool(r["spot"] and r["spot"]["moving"]), "buy": r["buy"], "won": r["won"],
                        "pushes": [[q["t0"], q["kind"], q["to"], q["outcome"]] for q in r["pushes"]]} for r in rows]}


def baseline(rounds: list[list[dict]], areas: list[str]) -> dict:
    """Per area: the share of rounds where someone's spot is there and, of the player-rounds whose spot is there,
    the share pushing off and taking; plus every player-round pooled ("all"). `rounds`: each round's player rows."""
    rows = [r for rr in rounds for r in rr]
    out = {"rounds": len(rounds), "all": _rates(rows), "areas": {}}
    for a in areas:
        mine = [r for r in rows if r["spot"] and r["spot"]["area"] == a]
        held = sum(any(r["spot"] and r["spot"]["area"] == a for r in rr) for rr in rounds)
        out["areas"][a] = {"rounds_held": held, "share": round(held / len(rounds), 3) if rounds else None,
                           **_rates(mine)}
    return out


def _rates(rows: list[dict]) -> dict:
    n = len(rows)
    off = sum(any(q["kind"] == "off" for q in r["pushes"]) for r in rows)
    take = sum(any(q["kind"] == "take" for q in r["pushes"]) for r in rows)
    return {"n": n, "off": off, "take": take, "off_rate": round(off / n, 3) if n else None,
            "take_rate": round(take / n, 3) if n else None}


def _test(team: list[tuple[str, bool]], field: list[tuple[str, bool]]) -> dict:
    """The team's rate against the field's from their units ((demo, Y) each), the luck check exact within matches
    (config's PLAYER_FIELD_* note): p twice the smaller tail; `dir` the side the team lies on within the matches."""
    k, n, fk, fn = sum(y for _, y in team), len(team), sum(y for _, y in field), len(field)
    strata = []
    for d in sorted({d for d, _ in team} | {d for d, _ in field}):
        ys = [y for dd, y in team + field if dd == d]
        strata.append((len(ys), sum(ys), sum(1 for dd, _ in team if dd == d)))
    out = {"k": k, "n": n, "rate": round(k / n, 3) if n else None, "fk": fk, "fn": fn,
           "f_rate": round(fk / fn, 3) if fn else None, "matches": len({d for d, _ in team} & {d for d, _ in field}),
           "p": None, "q": None, "tag": 0}
    if n and fn and out["matches"]:
        hi = match_p(k, strata)
        lo = match_p(n - k, [(m, m - my, mx) for m, my, mx in strata])
        expect = sum(mx * my / m for m, my, mx in strata)
        out |= {"p": round(min(1.0, 2 * min(hi, lo)), 4), "dir": (k > expect + 1e-9) - (k < expect - 1e-9)}
    return out


def _units(rows: list[dict], area: str | None, kind: str) -> list[tuple[str, bool]]:
    """(demo, pushed of this kind) of each player-round whose spot is the area (None: every player-round)."""
    return [(r["demo"], any(q["kind"] == kind for q in r["pushes"])) for r in rows
            if area is None or (r["spot"] and r["spot"]["area"] == area)]


def _held(rounds: list[list[dict]], area: str) -> list[tuple[str, bool]]:
    """(demo, someone's spot is the area) of each round."""
    return [(rr[0]["demo"], any(r["spot"] and r["spot"]["area"] == area for r in rr)) for rr in rounds if rr]


def tag(t: dict) -> int:
    """2 "FUT-specific", 1 "like other teams", 0 "unclear" (config's PLAYER_FIELD_* note), from t's q."""
    if t["rate"] is None or t["f_rate"] is None:
        return 0
    gap = t["rate"] - t["f_rate"]
    if t["q"] is not None and t["q"] <= config.PLAYER_FIELD_Q and abs(gap) >= config.PLAYER_FIELD_POINTS - 1e-9 \
            and t.get("dir", 0) == (gap > 0) - (gap < 0):
        return 2
    if min(t["n"], t["fn"]) >= config.PLAYER_FIELD_MIN_N and abs(gap) <= config.PLAYER_FIELD_SAME_POINTS + 1e-9:
        return 1
    return 0


def versus(res: dict, team: list[list[dict]], field: list[list[dict]], per: dict[str, list[dict]]) -> list[dict]:
    """The page's comparisons with the field, in place: the team's push rates (`res["team"]["all"]["vs"]`), per main
    area of a card the share of rounds someone holds it and its holders' push rates (`res["team"]["areas"][a]["vs"]`),
    per card his own push rates at his main area (`card["vs"]`); then BH over all of them and each one's tag."""
    tr, fr = [r for rr in team for r in rr], [r for rr in field for r in rr]
    tests = []
    res["team"]["all"]["vs"] = {k: _test(_units(tr, None, k), _units(fr, None, k)) for k in ("off", "take")}
    tests += res["team"]["all"]["vs"].values()
    for a in dict.fromkeys(c["main"] for c in res["cards"] if c["main"]):
        vs = {"share": _test(_held(team, a), _held(field, a)),
              **{k: _test(_units(tr, a, k), _units(fr, a, k)) for k in ("off", "take")}}
        res["team"]["areas"][a]["vs"] = vs
        tests += vs.values()
    for c in res["cards"]:
        c["vs"] = {k: _test(_units(per[c["id"]], c["main"], k), _units(fr, c["main"], k)) for k in ("off", "take")} \
            if c["main"] else {}
        tests += c["vs"].values()
    tested = [t for t in tests if t["p"] is not None]
    for t, q in zip(tested, bh(np.array([t["p"] for t in tested], dtype=float))):
        t["q"] = round(float(q), 4)
    for t in tests:
        t["tag"] = tag(t)
    return tests


def _side_rows(holds: dict, pushes: dict, side: str, roster: set[str], area_of: dict[str, str],
               transit: frozenset[str]) -> list[list[dict]]:
    """Each round of one side ("team" / "field") of a demo as its players' rows."""
    by_key = {r["key"]: r for r in pushes["rounds"]}
    own = roster if side == "team" else set(holds["field_roster"])
    out = []
    for r in holds[side]:
        q = by_key.get(r["key"], {})
        out.append([_row(r, p, holds["demo"], float(q.get("cut", 1e9)), q.get("pushes", []), area_of, transit,
                         own, holds["names"]) for p in r["players"]])
    return out


CONFIG_KEYS = ("PLAYER_HOLD_MIN_SEC", "CT_SETUP_HOLD_RADIUS_U", "PLAYER_SPOT_END", "PLAYER_TRANSIT_HELD_SHARE",
               "PLAYER_TRANSIT_SPOT_SEC", "PLAYER_TRANSIT_MIN_VISITS", "PLAYER_DUEL_SEC", "PLAYER_CARD_MIN_ROUNDS",
               "PLAYER_FIELD_Q", "PLAYER_FIELD_POINTS", "PLAYER_FIELD_SAME_POINTS", "PLAYER_FIELD_MIN_N")


def sorted_cards(cards: list[dict]) -> list[dict]:
    """By role (B, Mid, A), regulars before stand-ins, then the firmest spot first."""
    return sorted(cards, key=lambda c: (ROLE_ORDER.index(c["role"]) if c["role"] in ROLE_ORDER else 9, c["standin"],
                                        -c["main_share"], c["name"].lower()))


def mates(rounds: list[list[dict]], pid: str) -> list[list]:
    """His teammates' spots (stays only, [x, y, area]) in his rounds: the mini-map's dimmed dots."""
    return [[r["spot"]["x"], r["spot"]["y"], r["spot"]["area"]] for rr in rounds if any(r["player"] == pid for r in rr)
            for r in rr if r["player"] != pid and r["spot"] and not r["spot"]["moving"]]


def result(demos: list[Path], roster: set[str]) -> dict:
    """The CT cards of the roster's players and the field baseline (module doc)."""
    holds = [demo_ct_holds(d, roster) for d in demos]
    map_name = holds[0]["map"]
    tmap = load_tactical_map(map_name)
    geo, area_of = nav_geometry(tmap), area_names(tmap)
    transit, stats = transit_areas([r for h in holds for s in ("team", "field") for r in h[s]], area_of)
    team, field = [], []
    for d, h in zip(demos, holds):
        team += _side_rows(h, demo_ct_pushes(d, roster), "team", roster, area_of, transit)
        field += _side_rows(h, demo_ct_pushes(d, set(h["field_roster"])), "field", roster, area_of, transit)
    names = {k: v for h in holds for k, v in h["names"].items()}
    per: dict[str, list[dict]] = {}
    for r in (r for rr in team for r in rr):
        per.setdefault(r["player"], []).append(r)
    cards = [card(p, names.get(p, p), p not in roster, rows, geo) | {"mates": mates(team, p)} for p, rows in per.items()]
    roles(cards, field, geo)
    cards = sorted_cards(cards)
    order = list(dict.fromkeys(area_of[n] for n in tmap.names))
    res = {"side": "CT", "map": map_name, "transit": sorted(transit), "transit_stats": stats, "rounds": len(team),
           "field_rounds": len(field), "cards": cards, "team": baseline(team, order),
           "field": baseline(field, order), "config": {k: getattr(config, k) for k in CONFIG_KEYS}}
    res |= {"push_rounds": {"team": push_rounds(team), "field": push_rounds(field)},
            "push_kinds": push_kinds(team, names)}
    versus(res, team, field, per)
    return res


def push_rounds(rounds: list[list[dict]]) -> dict:
    """Rounds (the team's unit on the pages) with a push of any kind, with an early take, with a push off a held spot."""
    has = lambda rr, kind: any(q["kind"] == kind or kind is None for r in rr for q in r["pushes"])   # noqa: E731
    return {"n": len(rounds), "any": sum(has(rr, None) for rr in rounds), "take": sum(has(rr, "take") for rr in rounds),
            "off": sum(has(rr, "off") for rr in rounds)}


def push_kinds(rounds: list[list[dict]], names: dict[str, str]) -> dict[str, dict[str, list]]:
    """Per round key and player name, his pushes as [start, "take" / "off"] (a push page labels its pushes so)."""
    out: dict[str, dict[str, list]] = {}
    for r in (r for rr in rounds for r in rr if r["pushes"]):
        out.setdefault(r["key"], {})[names.get(r["player"], r["player"])] = [[q["t0"], q["kind"]] for q in r["pushes"]]
    return out
