r"""Saves: the rounds a team gives up, on each side, and what came of it (retakes and post-plant holds: saves_plant.py).

    python -m src.app.compute.saves --team workspace/teams/<id>/team.json
    python -m src.app.compute.saves data/*.dem --roster roster.txt --out workspace/teams/<id>/results

writes results/<map>/saves_T.json and saves_CT.json, and results/general/saves.json: every map's lost rounds read
together, per side, for the Team overview (the retakes and post-plant holds stay the maps'). Read from behaviour, per player, in a round his side LOST
(thresholds APP_SAVE_*):
  * he is alive at the round's end (its last sample, the round_end tick; kills after it are not in the tables, see
    "carried" for what catches them);
  * his save is the round's last stretch in which he dealt no damage (gunfire or grenades) and never came
    APP_SAVE_APPROACH_U of travel distance closer to the objective than he had been earlier in it. The objective is
    the site the bomb is planted on once it is down, else the nearer site. The stretch lasts APP_SAVE_MIN_SEC or
    more and he ends it APP_SAVE_FAR_U or farther from the objective (hiding on the bomb is not a save). Its start is
    his call. Alive at the end without such a stretch: still playing (a late retake, a hit when time ran out);
  * the team's call is the latest of its savers' calls: the state then is the time left (or the bomb's time left once
    it is down) and the players alive on each side. Partial: a teammate still dealt damage after it, or was still
    playing at the end;
  * kept: the saver's best primary gun (ECON_GUN_PRICE) at the end; carried: that gun still in his inventory at the
    next round's freeze end in the same half (gear resets at a half). A saver killed after round_end, or who dropped
    the gun, reads not carried; one who bought the same gun again after such a death would read carried (rare);
  * caught saving: a player who died in such a stretch (alive at the end aside, the same rule) after falling back
    APP_SAVE_AWAY_U or more from the objective in it, in a round that looked lost at his call (outnumbered two to
    one or by two, or APP_SAVE_LATE_SEC or less on the clock): hunted down, which ends many T saves before the round
    does;
  * a CT's stretch starts at the plant at the earliest (before it, holding still is defending; a CT round is lost
    with CTs alive only to the bomb).
The next round: the side's buy class after a lost round in which a gun was carried, against after its other lost
rounds (the half's last round has no next round). Everything for the team and the field: the opponents in the same
demos, on the same side."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from src import config
from src.app.compute.data import MapRounds, TeamRounds, demo_of, map_key, parser, rate, spread, stamp, team_from_args, write
from src.layer2_round.geometry import Geometry, nav_geometry
from src.layer2_round.model import TRound
from src.layer2_round.tactical_map import SITES, load_tactical_map
from src.pipeline import load_demo_bundle

DEALT = {"T": ("hurt_dealt", "kill"), "CT": ("hurt_taken", "death")}     # the T side's contacts that a side dealt
KILLED = {"T": "death", "CT": "kill"}                                       # ... and the one that kills a player of it


@dataclass
class Gear:
    """One demo's inventories: (mv round, steamid) -> item names at the round's last sample and at its freeze end.
    No armour: the tables start at freeze end, after the buy, so armour there cannot tell kept from bought."""
    last: dict[tuple[int, str], str] = field(default_factory=dict)
    first: dict[tuple[int, str], str] = field(default_factory=dict)


def gear(path) -> Gear:
    mv = load_demo_bundle(path).mv
    mv = mv[["round", "second_in_round", "steamid", "inventory"]].assign(steamid=mv["steamid"].astype(str))
    mv = mv.sort_values("second_in_round")
    by = mv.groupby(["round", "steamid"], sort=False)
    after = mv[mv["second_in_round"] > 0].groupby(["round", "steamid"], sort=False)
    last, first = by.last(), after.first()
    as_map = lambda df, c: {(int(r), s): str(v) for (r, s), v in df[c].items()}
    return Gear(as_map(last, "inventory"), as_map(first, "inventory"))


def nades(inventory: str | None) -> list[str]:
    """The grenades in an inventory text, as utility kinds (config.GRENADE_HELD_KIND), one entry per grenade."""
    return [config.GRENADE_HELD_KIND[w] for w in str(inventory or "").split("|") if w in config.GRENADE_HELD_KIND]


def best_gun(inventory: str | None) -> tuple[str, int] | None:
    """The priciest primary gun in an inventory text ("AK|Glock|Smoke"), with its price; None without one."""
    guns = [(w, config.ECON_GUN_PRICE[w]) for w in str(inventory or "").split("|") if w in config.ECON_GUN_PRICE]
    return max(guns, key=lambda g: g[1]) if guns else None


def split_key(key: str) -> tuple[str, int]:
    demo, n = key.rsplit(":", 1)
    return demo, int(n)


def tracks(r: TRound, side: str) -> tuple[TRound, TRound]:
    """(the side's players, their enemies); `r` is always the round's T-side TRound."""
    return (r, r.ct) if side == "T" else (r.ct, r)


def lost(r: TRound, side: str) -> bool:
    return r.won is (side == "CT")


def dealt(r: TRound, side: str) -> dict[str, np.ndarray]:
    """Per player of the side, the times he damaged or killed an enemy (gunfire and grenades)."""
    out: dict[str, list[float]] = {}
    mine = set(tracks(r, side)[0].players)
    for c in r.contacts:
        if c.kind in DEALT[side]:
            who = c.player if side == "T" else c.other
            if who in mine:             # a T killed by a teammate or by himself names no CT
                out.setdefault(who, []).append(c.t)
    return {p: np.sort(np.asarray(v, dtype=float)) for p, v in out.items()}


def deaths(r: TRound, side: str) -> dict[str, float]:
    """Per player of the side, when he died: the kill feed, else his alive flag falling. The kill that ends a round
    falls on its last tick, after which the tracks hold no sample to show him dead."""
    mine = tracks(r, side)[0]
    out = {d.player: d.t for d in mine.deaths}
    for c in r.contacts:
        if c.kind == KILLED[side]:
            who = c.player if side == "T" else c.other
            if who in mine.players:
                out[who] = min(out.get(who, c.t), c.t)
    return out


def objective(tr: TRound, p: str, plant: tuple[float, str | None] | None) -> np.ndarray:
    """His travel distance to the nearer site, and to the planted site from the plant on."""
    nd = tr.navd.get(p) or {}
    if not nd:
        return np.full(len(tr.times), np.nan)
    d = np.min([nd[s] for s in SITES], axis=0).astype(float)
    if plant is not None and plant[1] in nd:
        d = np.where(tr.times >= plant[0], nd[plant[1]], d)
    return d


def call_index(times: np.ndarray, d: np.ndarray, hits: np.ndarray, floor: int = 0) -> int:
    """The start of the last stretch with no damage dealt and no approach of APP_SAVE_APPROACH_U to the objective
    (module doc): the sample after the last one he came that much closer from, after his last damage and `floor`."""
    ok = np.isfinite(d)
    rest = np.minimum.accumulate(np.where(ok, d, np.inf)[::-1])[::-1]       # the nearest he came from each sample on
    ahead = np.append(rest[1:], np.inf)
    turned = np.flatnonzero(ok & (d - ahead >= config.APP_SAVE_APPROACH_U))
    start = max(int(turned[-1]) + 1 if len(turned) else 0, floor)
    if len(hits):
        start = max(start, int(np.searchsorted(times, hits[-1], side="right")))
    return min(start, len(times) - 1)


def player_save(tr: TRound, p: str, plant, hits: np.ndarray, died: float | None, side: str) -> dict:
    """One player of a lost round, up to the end or his death: his last stretch (module doc) and whether it was a
    save (alive at the end) or a save he was caught in (dead, after falling back APP_SAVE_AWAY_U). A CT's stretch
    starts at the plant at the earliest: before it, holding still is defending."""
    end = tr.sample(died) if died is not None else len(tr.times) - 1
    times, d = tr.times[:end + 1], objective(tr, p, plant)[:end + 1]
    floor = 0 if side == "T" else (tr.sample(plant[0]) if plant is not None else len(times))
    i = call_index(times, d, hits, min(floor, end))
    seen = d[i:][np.isfinite(d[i:])]
    end_u = float(seen[-1]) if len(seen) else None
    stretch = float(times[-1] - times[i])
    hid = (stretch >= config.APP_SAVE_MIN_SEC and end_u is not None and end_u >= config.APP_SAVE_FAR_U
           and (side == "T" or plant is not None))
    back = float(seen[-1] - seen[0]) if len(seen) else 0.0
    return {"id": p, "t": round(float(times[i]), 2), "stretch": round(stretch, 1),
            "end_u": round(end_u) if end_u is not None else None, "back_u": round(back),
            "saved": bool(hid and died is None), "caught": bool(hid and died is not None and back >= config.APP_SAVE_AWAY_U),
            "died": round(died, 1) if died is not None else None}


def read_round(r: TRound, side: str, gear_of: Gear, nxt: TRound | None) -> dict | None:
    """One lost round of the side: who saved, the call and its state, guns kept and carried, who was caught saving,
    the next round's buy. None when the side won (or the result is unknown)."""
    if not lost(r, side):
        return None
    mine = tracks(r, side)[0]
    hits = dealt(r, side)
    none = np.array([])
    dead = deaths(r, side)
    played = [p for p in mine.players if mine.alive[p].any()]
    rows = [player_save(mine, p, r.plant, hits.get(p, none), dead.get(p), side) for p in played]
    alive = [x for x in rows if x["died"] is None]
    savers = [x for x in rows if x["saved"]]
    caught = [x for x in rows if x["caught"] and hopeless(_state(r, side, x["t"]))]
    demo, n = split_key(r.key)
    for x in savers:
        x |= _kept(gear_of, n - 1, x["id"], nxt)
    out = {"key": r.key, "demo": demo, "round": n, "buy": _buy(r, side), "end": r.end_reason, "t_end": round(float(r.end_t), 1),
           "plant": [round(r.plant[0], 1), r.plant[1]] if r.plant else None, "alive": len(alive), "played": played,
           "savers": savers, "playing": [x["id"] for x in alive if not x["saved"]], "call": None, "caught": caught,
           "partial": False, "next_buy": _buy(nxt, side) if nxt is not None else None}
    if savers or caught:
        t = max(x["t"] for x in savers + caught)
        out["call"] = _state(r, side, t)
        out["partial"] = bool(out["playing"]) or any(np.any(v > t) for p, v in hits.items() if p in mine.players)
    return out


def hopeless(state: dict) -> bool:
    """A caught save needs a lost-looking round at his call: outnumbered two to one or by two, or APP_SAVE_LATE_SEC
    or less on the clock (the bomb's once it is down). Without it, a lurker or a rotation caught on its way reads
    the same."""
    us, them = state["us"], state["them"]
    return them >= 2 * us or them - us >= 2 or state["left"] <= config.APP_SAVE_LATE_SEC


def alive_at(r: TRound, side: str, t: float) -> list[str]:
    """The side's players alive at `t` (the kill feed's deaths, see deaths())."""
    tr, dead = tracks(r, side)[0], deaths(r, side)
    return [p for p in tr.players if tr.alive[p].any() and dead.get(p, np.inf) > t]


def _state(r: TRound, side: str, t: float) -> dict:
    """The round at the call: the clock (time left, or the bomb's time left once it is down) and the men alive."""
    planted = r.plant is not None and r.plant[0] <= t + 1.0 / config.TACTICS_SAMPLE_HZ      # the call's time is rounded
    left = min(config.GAME_BOMB_SEC - (t - r.plant[0]), config.GAME_BOMB_SEC) if planted else config.GAME_ROUND_TIME_SEC - t
    return {"t": round(t, 1), "left": round(max(left, 0.0), 1), "planted": planted,
            "site": r.plant[1] if planted else None, "us": len(alive_at(r, side, t)),
            "them": len(alive_at(r, "CT" if side == "T" else "T", t))}


def _kept(g: Gear, mv_round: int, p: str, nxt: TRound | None) -> dict:
    """What the saver keeps at the round's end and still has at the next freeze end: his best gun, his grenades (a
    grenade carried: one of that kind at both moments; one bought in the freeze time reads carried too). Not his
    armour: the next round's first sample is its freeze end, after the buy, where armour bought and kept look alike."""
    now, then = (mv_round, p), (mv_round + 1, p)
    gun, held = best_gun(g.last.get(now)), nades(g.last.get(now))
    nxt_inv = None if nxt is None else str(g.first.get(then, "")).split("|")
    out = {"gun": None, "price": 0, "carried": None, "nades": sorted(held), "nades_carried": None}
    if gun is not None:
        out |= {"gun": gun[0], "price": gun[1], "carried": None if nxt_inv is None else gun[0] in nxt_inv}
    if nxt_inv is not None:
        left = Counter(nades("|".join(nxt_inv)))
        out["nades_carried"] = sum(min(k, left[n]) for n, k in Counter(held).items())
    return out


def _buy(r: TRound | None, side: str) -> str | None:
    return None if r is None else r.round_type_t if side == "T" else r.round_type_ct


def next_rounds(rounds: list[TRound]) -> dict[str, TRound | None]:
    """Each round's next round of the same demo and half on the same side (None at a half's end)."""
    by = {split_key(r.key): r for r in rounds}
    out = {}
    for r in rounds:
        demo, n = split_key(r.key)
        nxt = by.get((demo, n + 1))
        out[r.key] = nxt if nxt is not None and nxt.half == r.half and nxt.round_type_t != "pistol" else None
    return out


def read_rounds(rounds: list[TRound], side: str, gears: dict[str, Gear]) -> list[dict]:
    """Every lost round of one team on one side (the team's or the field's rounds)."""
    nxt = next_rounds(rounds)
    out = [read_round(r, side, gears[demo_of(r.key)], nxt[r.key]) for r in rounds]
    return [x for x in out if x is not None]


# ── the side's numbers ───────────────────────────────────────────────────────

def save_block(rows: list[dict]) -> dict:
    """One team's lost rounds on one side: how often they save, the call, the guns, the next round's buy."""
    saves = [x for x in rows if x["savers"] or x["caught"]]
    savers = [s for x in rows for s in x["savers"]]
    guns = [s for s in savers if s.get("gun")]
    calls = [x["call"] for x in saves]
    men = Counter((c["us"], c["them"]) for c in calls)
    carried = [x for x in rows if any(s.get("carried") for s in x["savers"])]
    return {
        "lost": len(rows), "alive_end": rate(sum(x["alive"] > 0 for x in rows), len(rows)),
        "save_rounds": rate(len(saves), len(rows)), "kept_alive": rate(sum(bool(x["savers"]) for x in rows), len(rows)),
        "partial": sum(x["partial"] for x in saves),
        "players": {"saved": len(savers), "caught": sum(len(x["caught"]) for x in rows)},
        "guns": {"kept": len(guns), "carried": sum(bool(s["carried"]) for s in guns),
                 "known": sum(s["carried"] is not None for s in guns),
                 "value": sum(s["price"] for s in guns if s["carried"]),
                 "by_gun": dict(Counter(s["gun"] for s in guns).most_common())},
        "utility": {"kept": sum(len(s.get("nades") or []) for s in savers),
                    "carried": sum(s.get("nades_carried") or 0 for s in savers),
                    "by": dict(Counter(n for s in savers for n in s.get("nades") or []).most_common())},
        "call": {"n": len(calls), "left": spread([c["left"] for c in calls]), "planted": sum(c["planted"] for c in calls),
                 "men": [{"us": u, "them": t, "n": n} for (u, t), n in men.most_common()]},
        "next": {"carried": next_buys(carried), "other": next_buys([x for x in rows if x not in carried])},
    }


def next_buys(rows: list[dict]) -> dict:
    """The next round's buy class after these lost rounds (those with a next round in the half)."""
    buys = Counter(x["next_buy"] for x in rows if x["next_buy"])
    n = sum(buys.values())
    return {"n": n, "full": rate(buys.get("full", 0), n), "by": dict(buys)}


def players(rows: list[dict], team: TeamRounds) -> list[dict]:
    """Per player of the team: the lost rounds he played, his saves (alive at the end), the saves he was caught in,
    the guns he carried into the next round."""
    out = []
    for p in sorted(team.players):
        mine = [x for x in rows if p in x["played"]]
        if not mine:
            continue
        saved = [s for x in mine for s in x["savers"] if s["id"] == p]
        out.append({"id": p, "name": team.who(p), "standin": p in team.standins, "lost": len(mine),
                    "saved": len(saved), "caught": sum(c["id"] == p for x in mine for c in x["caught"]),
                    "carried": sum(bool(s.get("carried")) for s in saved),
                    "rounds": [x["key"] for x in mine if any(s["id"] == p for s in x["savers"] + x["caught"])]})
    return sorted(out, key=lambda x: (-(x["saved"] + x["caught"]), x["name"].lower()))


def side_rows(mr: MapRounds, side: str, gears: dict[str, Gear]) -> tuple[dict[str, list], dict[str, list[dict]]]:
    """({"team", "others"}: the side's rounds, {"team", "others"}: their lost rounds read) of one map."""
    mine, others = (mr.t, mr.ct) if side == "T" else (mr.ct, mr.t)
    return {"team": mine, "others": others}, {"team": read_rounds(mine, side, gears), "others": read_rounds(others, side, gears)}


def _saves(team: TeamRounds, played: dict[str, list], rows: dict[str, list[dict]]) -> dict:
    """The side's numbers, its save rounds and its players, from the rounds of one map or of every map."""
    saved = {w: [x for x in v if x["savers"] or x["caught"]] for w, v in rows.items()}
    return {"rounds_on_side": {w: len(v) for w, v in played.items()},
            "saves": {w: save_block(v) for w, v in rows.items()},
            "rounds": [_slim(x) for x in saved["team"]], "field_rounds": [_slim(x) for x in saved["others"]],
            "players": players(rows["team"], team)}


def general(team: TeamRounds, per_map: list[tuple[MapRounds, str, dict, dict]]) -> dict:
    """Every map's lost rounds read together, per side (`per_map`: (map, side, its rounds, its rows)): the overview's."""
    out = stamp(team, "saves") | {"maps": sorted({map_key(mr.map_name) for mr, *_ in per_map}), "sides": {},
                                  "opponents": {}, "names": {}, "rule": rule()}
    for side in ("T", "CT"):
        played: dict[str, list] = {"team": [], "others": []}
        rows: dict[str, list[dict]] = {"team": [], "others": []}
        for mr, sd, pl, rw in per_map:
            if sd != side:
                continue
            out["opponents"] |= mr.opponents
            for w in played:
                played[w] += pl[w]
                rows[w] += rw[w]
        if played["team"]:
            out["sides"][side] = {"side": side} | _saves(team, played, rows)
        ids = {p for r in played["team"] + played["others"] for tr in tracks(r, side) for p in tr.players}
        out["names"] |= {p: team.who(p) for p in sorted(ids)}
    return out


def result(team: TeamRounds, mr: MapRounds, side: str, gears: dict[str, Gear], geo: Geometry,
           read: tuple[dict, dict] | None = None) -> dict:
    """One map and side; `read`: side_rows' answer when the caller has it already."""
    from src.app.compute import saves_plant as plant      # it reads the rounds with this module's primitives
    played, rows = read or side_rows(mr, side, gears)
    mine, others = played["team"], played["others"]
    keyed = {w: {x["key"]: x for x in v} for w, v in rows.items()}
    out = stamp(team, "saves") | {
        "side": side, "map": map_key(mr.map_name), "map_name": mr.map_name, **_saves(team, played, rows),
        "opponents": mr.opponents,
        "zones": {s: {"site": sorted(geo.zones.site[s]), "door": sorted(geo.zones.door[s] - geo.zones.site[s])} for s in SITES},
        "rule": rule(),
    }
    read, block, name = (plant.retake, plant.retake_block, "retakes") if side == "CT" else \
        (plant.postplant, plant.postplant_block, "postplant")
    after = {w: [y for y in (read(r, geo, keyed[w].get(r.key)) for r in rs) if y is not None]
             for w, rs in (("team", mine), ("others", others))}
    out[name] = {"team": block(after["team"]), "others": block(after["others"]),
                 "rounds": after["team"], "field_rounds": after["others"]}
    ids = {p for r in mine + others for tr in tracks(r, side) for p in tr.players}
    out["names"] = {p: team.who(p) for p in sorted(ids)}
    return out


def _slim(x: dict) -> dict:
    """A save round for the page: the replay's moment (the call) and who did what."""
    keep = ("gun", "price", "carried", "nades", "nades_carried")
    return {k: x[k] for k in ("key", "demo", "round", "buy", "end", "plant", "alive", "call", "partial", "next_buy")} | {
        "t0": x["call"]["t"], "savers": [{"id": s["id"], "t": s["t"], **{k: s.get(k) for k in keep}} for s in x["savers"]],
        "caught": [{"id": c["id"], "t": c["t"], "died": c["died"]} for c in x["caught"]], "playing": x["playing"]}


def rule() -> dict:
    return {k: getattr(config, k) for k in ("APP_SAVE_APPROACH_U", "APP_SAVE_MIN_SEC", "APP_SAVE_FAR_U", "APP_SAVE_AWAY_U",
                                            "APP_SAVE_LATE_SEC", "APP_RETAKE_TOGETHER_SEC", "APP_POSTPLANT_LOOK_SEC",
                                            "GAME_ROUND_TIME_SEC", "GAME_BOMB_SEC")}


def main(argv: list[str] | None = None) -> int:
    args = parser("python -m src.app.compute.saves", __doc__).parse_args(argv)
    team = team_from_args(args, light=True)
    per_map = []
    for mr in team.maps.values():
        geo = nav_geometry(load_tactical_map(mr.map_name))
        gears = {p.stem: gear(p) for p in mr.paths}
        for side in ("T", "CT"):
            read = side_rows(mr, side, gears)
            per_map.append((mr, side, *read))
            res = result(team, mr, side, gears, geo, read)
            write(args.out / res["map"] / f"saves_{side}.json", res)
            s = res["saves"]
            print(f"  {side}: save rounds {s['team']['save_rounds']} (others {s['others']['save_rounds']}); guns kept "
                  f"{s['team']['guns']['kept']}, carried {s['team']['guns']['carried']}")
    write(args.out / "general" / "saves.json", general(team, per_map))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
