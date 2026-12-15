r"""One map at a glance, per side: the Map overview's numbers.

    python -m src.app.compute.map_overview data/*.dem --roster roster.txt --out workspace/teams/<id>/results

writes results/<map>/map_overview_T.json and _CT.json. Every rate is a count over a count: the matches and their
scores (rounds won on both sides), the rounds won on the side, by buy (the side's buy class, layer 2), where the bomb
went down (T: their plants; CT: the Ts' plants against them) and the rounds won after it (on CT, a won retake or a
defuse), the pistol rounds, and the plans (each round's own setup formation by the indicators' family rule, data.py),
each against the other teams: their opponents in the same demos, on the same side."""
from __future__ import annotations

from collections import Counter

from src import config
from src.app.compute.data import MapRounds, TeamRounds, demo_of, map_key, parser, plan_label, rate, stamp, team_from_args, write
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.model import ROUND_TYPES, TRound
from src.layer2_round.tactical_map import SITES, load_tactical_map

NONE = "none"


def won(r: TRound, side: str) -> bool | None:
    """The side's result of a round (`r` is always the T side's TRound)."""
    return r.won if side == "T" or r.won is None else not r.won


def buy(r: TRound, side: str) -> str:
    return r.round_type_t if side == "T" else r.round_type_ct


def site(r: TRound) -> str:
    return r.plant[1] if r.plant and r.plant[1] in SITES else (NONE if not r.plant else "unknown")


def won_rate(rs: list[TRound], side: str) -> dict:
    decided = [won(r, side) for r in rs if won(r, side) is not None]
    return rate(sum(decided), len(decided))


def plants(rs: list[TRound], side: str) -> dict:
    """Rounds per plant site (and none), each with the side's wins; the post-plant win rate."""
    by = {s: [r for r in rs if site(r) == s] for s in (*SITES, NONE, "unknown")}
    planted = [r for r in rs if r.plant]
    return {"n": len(rs), "sites": {s: won_rate(v, side) for s, v in by.items() if v or s != "unknown"},
            "planted": rate(len(planted), len(rs)), "after_plant": won_rate(planted, side)}


def side_block(team: list[TRound], others: list[TRound], side: str, mr: MapRounds) -> dict:
    keys = {"team": team, "others": others}
    plans = Counter(mr.plan.get((r.key, side)) for r in team + others)
    order = sorted((k for k in plans if k), key=lambda k: -sum(mr.plan.get((r.key, side)) == k for r in team))
    return {
        "rounds": {w: won_rate(rs, side) for w, rs in keys.items()},
        "by_buy": [{"buy": b, **{w: won_rate([r for r in rs if buy(r, side) == b], side) for w, rs in keys.items()}}
                   for b in ROUND_TYPES if any(buy(r, side) == b for r in team + others)],
        "plants": {w: plants(rs, side) for w, rs in keys.items()},
        "pistol": {**{w: won_rate([r for r in rs if buy(r, side) == "pistol"], side) for w, rs in keys.items()},
                   "rounds": [{"demo": demo_of(r.key), "opponent": mr.opponents.get(demo_of(r.key)), "half": r.half,
                               "won": won(r, side)} for r in team if buy(r, side) == "pistol"]},
        "plans": [{"plan": k, "label": plan_label(k, side),
                   **{w: {"k": sum(mr.plan.get((r.key, side)) == k for r in rs), "n": len(rs),
                          "won": won_rate([r for r in rs if mr.plan.get((r.key, side)) == k], side)}
                      for w, rs in keys.items()}} for k in order],
    }


def matches(mr: MapRounds) -> list[dict]:
    """Per demo: the opponent and the score over both sides (rounds won by the team)."""
    out = []
    for d in mr.demos:
        res = [won(r, "T") for r in mr.t if demo_of(r.key) == d] + [won(r, "CT") for r in mr.ct if demo_of(r.key) == d]
        w, n = sum(x is True for x in res), sum(x is not None for x in res)
        out.append({"demo": d, "opponent": mr.opponents.get(d), "won": w, "lost": n - w,
                    "result": "won" if w > n - w else "lost" if w < n - w else "draw"})
    return out


def result(team: TeamRounds, mr: MapRounds, side: str) -> dict:
    mine, others = (mr.t, mr.ct) if side == "T" else (mr.ct, mr.t)
    games = matches(mr)
    return stamp(team, "map_overview") | {
        "side": side, "map": map_key(mr.map_name), "map_name": mr.map_name,
        "matches": games, "maps_won": rate(sum(g["result"] == "won" for g in games), len(games)),
        "all_rounds": rate(sum(g["won"] for g in games), sum(g["won"] + g["lost"] for g in games)),
        **side_block(mine, others, side, mr),
        "site_regions": {s: sorted(v) for s, v in nav_geometry(load_tactical_map(mr.map_name)).zones.site.items()},
        "rule": {"plans": "each round's own setup formation, the indicators' family rule",
                 "stack_min": config.INDICATOR_FAMILY_STACK_MIN},
    }


def main(argv: list[str] | None = None) -> int:
    args = parser("python -m src.app.compute.map_overview", __doc__).parse_args(argv)
    team = team_from_args(args)
    for mr in team.maps.values():
        for side in ("T", "CT"):
            res = result(team, mr, side)
            write(args.out / res["map"] / f"map_overview_{side}.json", res)
            print(f"  {side}: rounds won {res['rounds']['team']} (others {res['rounds']['others']}); plants "
                  f"{ {s: v['n'] for s, v in res['plants']['team']['sites'].items()} }; after the plant "
                  f"{res['plants']['team']['after_plant']}; pistols {res['pistol']['team']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
