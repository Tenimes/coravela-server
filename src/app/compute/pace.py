r"""How fast the team plays, on every map and per map: the Team overview's pace.

    python -m src.app.compute.pace data/*.dem --roster roster.txt --out workspace/teams/<id>/results

writes results/general/pace.json. Seconds since freeze end, per round, on T: left spawn (APP_PACE_SPAWN_LEFT_PLAYERS
of the living Ts outside T spawn), at the site (layer 2's set-up moment: the group stood in the site's approach,
staging or on it, unbroken up to the hit), the first contact (the round's first firearm damage or kill), the hit
(layer 2's primary attempt, one-man hits left out) and the plant; on CT: set (formation matching's setup moment, the
last CT holding his spot; rounds read by another rule left out) and the first contact. Each as median and middle half,
for the team and the other teams (their opponents in the same demos, same side), by plan, by buy and per match. The
tempo of a T round is its hit: fast up to TACTICS_STRAT_FAST_HIT_SEC, slow from APP_PACE_SLOW_HIT_SEC, normal between,
no hit apart."""
from __future__ import annotations

import numpy as np

from src import config
from src.app.compute.data import MapRounds, TeamRounds, demo_of, map_key, parser, plan_label, spread, stamp, team_from_args, write
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.model import ROUND_TYPES, TRound
from src.layer2_round.tactical_map import load_tactical_map

T_STEPS = (("spawn", "Left spawn"), ("site", "At the site"), ("contact", "First contact"), ("hit", "Hit"),
           ("plant", "Plant"))
CT_STEPS = (("set", "Set"), ("contact", "First contact"))
TEMPOS = ("fast", "normal", "slow", "no hit")


def left_spawn(tr: TRound, spawn: frozenset[str]) -> float | None:
    """When APP_PACE_SPAWN_LEFT_PLAYERS of the living players (all of them, when fewer live) stood outside spawn."""
    if not tr.players:
        return None
    alive = np.array([tr.alive[p] for p in tr.players], dtype=bool)
    out = np.array([~np.isin(np.asarray(tr.regions[p], dtype=object), list(spawn)) for p in tr.players]) & alive
    need = np.minimum(alive.sum(axis=0), config.APP_PACE_SPAWN_LEFT_PLAYERS)
    ok = (out.sum(axis=0) >= need) & (need > 0)
    return float(tr.times[int(np.argmax(ok))]) if ok.any() else None


def first_contact(r: TRound) -> float | None:
    return min((c.t for c in r.contacts if c.firearm), default=None)


def tempo(hit: float | None) -> str:
    if hit is None:
        return "no hit"
    if hit <= config.TACTICS_STRAT_FAST_HIT_SEC:
        return "fast"
    return "slow" if hit >= config.APP_PACE_SLOW_HIT_SEC else "normal"


def t_row(mr: MapRounds, r: TRound, spawn: frozenset[str]) -> dict:
    rd = mr.reads.get(r.key)
    ep = rd.primary if rd is not None else None
    hit = ep.hit_t if ep is not None and not ep.solo else None
    return {"key": r.key, "buy": r.round_type_t, "plan": mr.plan.get((r.key, "T")), "spawn": left_spawn(r, spawn),
            "site": rd.setup[0] if rd is not None and rd.setup else None, "contact": first_contact(r), "hit": hit,
            "plant": r.plant[0] if r.plant else None, "tempo": tempo(hit)}


def ct_row(mr: MapRounds, r: TRound) -> dict:
    when = mr.setup.get((r.key, "CT"))
    return {"key": r.key, "buy": r.round_type_ct, "plan": mr.plan.get((r.key, "CT")),
            "set": when[0] if when and when[1] == "hold" else None, "contact": first_contact(r)}


def rows(mr: MapRounds) -> dict[str, dict[str, list[dict]]]:
    """{"T": {"team": [...], "others": [...]}, "CT": {...}}: one row per round."""
    spawn = nav_geometry(load_tactical_map(mr.map_name)).zones.spawn_t
    return {"T": {"team": [t_row(mr, r, spawn) for r in mr.t], "others": [t_row(mr, r, spawn) for r in mr.ct]},
            "CT": {"team": [ct_row(mr, r) for r in mr.ct], "others": [ct_row(mr, r) for r in mr.t]}}


def summary(rs: list[dict], side: str) -> dict:
    steps = T_STEPS if side == "T" else CT_STEPS
    out = {"n": len(rs), **{k: spread([x[k] for x in rs]) for k, _ in steps}}
    if side == "T":
        out["tempo"] = {t: sum(x["tempo"] == t for x in rs) for t in TEMPOS}
    return out


def block(both: dict[str, list[dict]], side: str, opponents: dict[str, str | None]) -> dict:
    """One side's pace: the steps, team against the other teams, by plan, by buy and per match."""
    team, others = both["team"], both["others"]
    plans = sorted({x["plan"] for x in team + others if x["plan"]}, key=lambda k: -sum(x["plan"] == k for x in team))
    demos = sorted({demo_of(x["key"]) for x in team})
    return {
        "steps": [{"id": k, "label": label} for k, label in (T_STEPS if side == "T" else CT_STEPS)],
        "team": summary(team, side), "others": summary(others, side),
        "by_plan": [{"plan": k, "label": plan_label(k, side),
                     "team": summary([x for x in team if x["plan"] == k], side),
                     "others": summary([x for x in others if x["plan"] == k], side)} for k in plans],
        "by_buy": [{"buy": b, "team": summary([x for x in team if x["buy"] == b], side),
                    "others": summary([x for x in others if x["buy"] == b], side)}
                   for b in ROUND_TYPES if any(x["buy"] == b for x in team + others)],
        "matches": [{"demo": d, "opponent": opponents.get(d),
                     "team": summary([x for x in team if demo_of(x["key"]) == d], side),
                     "others": summary([x for x in others if demo_of(x["key"]) == d], side)} for d in demos],
    }


def headline(t: dict) -> dict:
    """The T hit against the other teams': faster, slower or about the same (within APP_PACE_SAME_SEC)."""
    a, b = t["team"]["hit"].get("median"), t["others"]["hit"].get("median")
    if a is None or b is None:
        return {"verdict": "unknown", "team": a, "others": b}
    gap = round(a - b, 1)
    verdict = "same" if abs(gap) < config.APP_PACE_SAME_SEC else "faster" if gap < 0 else "slower"
    n, m = t["team"]["n"] or 1, t["others"]["n"] or 1
    ca, cb = t["team"]["contact"].get("median"), t["others"]["contact"].get("median")
    return {"verdict": verdict, "team": a, "others": b, "gap": gap,
            "contact": [ca, cb] if ca is not None and cb is not None else None,
            "fast": [round(t["team"]["tempo"]["fast"] / n, 3), round(t["others"]["tempo"]["fast"] / m, 3)],
            "slow": [round(t["team"]["tempo"]["slow"] / n, 3), round(t["others"]["tempo"]["slow"] / m, 3)]}


def result(team: TeamRounds) -> dict:
    per_map = {m: rows(mr) for m, mr in team.maps.items()}
    opp = {d: o for mr in team.maps.values() for d, o in mr.opponents.items()}
    merged = {s: {w: [x for r in per_map.values() for x in r[s][w]] for w in ("team", "others")} for s in ("T", "CT")}
    every = {s: block(merged[s], s, opp) for s in ("T", "CT")}
    return stamp(team, "pace") | {
        "maps": {map_key(m): {s: block(r[s], s, opp) for s in ("T", "CT")} for m, r in per_map.items()},
        "all": every, "headline": headline(every["T"]),
        "rule": {"fast_until": config.TACTICS_STRAT_FAST_HIT_SEC, "slow_from": config.APP_PACE_SLOW_HIT_SEC,
                 "spawn_players": config.APP_PACE_SPAWN_LEFT_PLAYERS, "same_within": config.APP_PACE_SAME_SEC,
                 "round_sec": config.GAME_ROUND_TIME_SEC}}


def main(argv: list[str] | None = None) -> int:
    args = parser("python -m src.app.compute.pace", __doc__).parse_args(argv)
    res = result(team_from_args(args))
    write(args.out / "general" / "pace.json", res)
    t = res["all"]["T"]
    for k, label in T_STEPS:
        print(f"  {label:<14} {t['team'][k]}   other teams {t['others'][k]}")
    print(f"  tempo {t['team']['tempo']}   other teams {t['others']['tempo']}   -> {res['headline']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
