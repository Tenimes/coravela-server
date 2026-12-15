r"""How the team spends its money, both sides, per map and over every map: the Economy tab and the overview's panel.

    python -m src.app.compute.economy --team workspace/teams/<id>/team.json             # its demos, results beside it
    python -m src.app.compute.economy data/*.dem --roster roster.txt --out workspace/teams/<id>/results

writes results/<map>/economy_<side>.json and results/general/economy.json. Every number is a count over a count, the
team against the other teams (their opponents in the same demos, on the same side), with the rounds behind it:

  spend      the buy (eco, half, force, full; economy_ledger.py) in the situations that decide it: after a lost
             pistol, after a won pistol, after a lost full buy, a lost force, a lost eco, when the money says save
             (saving now gives a full buy next round), on match point, on the half's last round
  predict    what the other side can know before the buy -> the buy (economy_predict.py), checked one match left out
             at a time, against the plain guess; and where the team breaks what the money says (`breaks`)
  plays      the setups, plan families and (T) plant sites per buy (economy_plays.py), from formation_<side>.json
  estimate   how close the money the other side can estimate came to the money the team really had"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import numpy as np

from src import config
from src.app.compute import economy_plays, economy_predict
from src.app.compute.data import map_key, parser, team_demos, write
from src.app.compute.economy_ledger import BUYS, SIDES, SPENT, demo_rows
from src.layer3_reads.playmatch.result import read_roster
from src.pipeline import load_demo_bundle
from src.report.playmatch_page import round_labels

# id -> (which rounds); the words are the view's (components/economy_words.js)
SITUATIONS = (
    ("after_pistol_loss", lambda r: r["context"] == "after_pistol_loss"),
    ("after_pistol_win", lambda r: r["context"] == "after_pistol_win"),
    ("after_lost_full", lambda r: _prev(r, ("full",), False)),
    ("after_lost_force", lambda r: _prev(r, ("force", "half"), False)),
    ("after_lost_eco", lambda r: _prev(r, ("eco",), False)),
    ("money_save", lambda r: r["option_est"] == "save" and r["context"] in ("gun", "match_point")),
    ("match_point", lambda r: r["match_point"] and not r["pistol"]),
    ("last", lambda r: r["context"] == "last"),
)
# id -> (which rounds, the buys that break what the money says)
BREAKS = (
    ("save_forced", lambda r: r["option_est"] == "save" and r["context"] in ("gun", "match_point"), ("force", "full")),
    ("pistol_loss_forced", lambda r: r["context"] == "after_pistol_loss", SPENT),
    ("full_short", lambda r: r["option_est"] == "full" and not r["pistol"], ("eco", "half", "force")),
    ("broken_forced", lambda r: r["option_est"] == "broken" and not r["pistol"], ("force", "full")),
    ("last_saved", lambda r: r["context"] == "last", ("eco",)),
)


def _prev(r: dict, buys: tuple[str, ...], won: bool) -> bool:
    p = r.get("prev")
    return bool(p) and p["buy"] in buys and p["won"] is won and not r["pistol"]


def verdict(k: int, n: int, k0: int, n0: int) -> str:
    """The team's rate against the other teams': more, less, same (a gap that could be chance), few (too few rounds)."""
    if min(n, n0) < config.APP_ECON_MIN_N:
        return "few"
    from scipy.stats import fisher_exact
    _, more = fisher_exact([[k, n - k], [k0, n0 - k0]], alternative="greater")
    _, less = fisher_exact([[k, n - k], [k0, n0 - k0]], alternative="less")
    return "more" if more < config.APP_ECON_CHANCE else "less" if less < config.APP_ECON_CHANCE else "same"


def _split(rows: list[dict]) -> dict:
    """{n, buys: {buy: [keys]}, spent: k}"""
    buys = {b: [r["key"] for r in rows if r["buy"] == b] for b in BUYS}
    return {"n": len(rows), "buys": {b: ks for b, ks in buys.items() if ks}, "spent": sum(r["buy"] in SPENT for r in rows)}


def spend(team: list[dict], others: list[dict]) -> list[dict]:
    out = []
    for sid, rule in SITUATIONS:
        a, b = _split([r for r in team if rule(r)]), _split([r for r in others if rule(r)])
        if a["n"] or b["n"]:
            out.append({"id": sid, "team": a, "others": b, "verdict": verdict(a["spent"], a["n"], b["spent"], b["n"])})
    return out


def breaks(team: list[dict], others: list[dict]) -> list[dict]:
    """Per pattern, the rounds where the team bought against what the money the other side can estimate says; `real`:
    what the team's real money allowed in those rounds (an estimate short of money they kept reads as a break too)."""
    out = []
    for bid, rule, bad in BREAKS:
        a, b = [r for r in team if rule(r)], [r for r in others if rule(r)]
        ka, kb = [r for r in a if r["buy"] in bad], [r for r in b if r["buy"] in bad]
        if a:
            out.append({"id": bid, "n": len(a), "k": len(ka), "keys": [r["key"] for r in ka],
                        "buys": dict(Counter(r["buy"] for r in ka)), "others_n": len(b), "others_k": len(kb),
                        "real": dict(Counter(r["option"] for r in ka)),
                        "others_keys": [r["key"] for r in kb],
                        "verdict": verdict(len(ka), len(a), len(kb), len(b))})
    return out


def estimate(rows: list[dict]) -> dict:
    """How far the money the other side can estimate was from the money the side had (team wealth, both directions),
    and how often the two gave the same option (full, save, broken, last)."""
    rs = [r for r in rows if r.get("est") is not None and not r["pistol"]]
    if not rs:
        return {"n": 0}
    gap = np.abs([r["est"] - r["wealth"] for r in rs])
    return {"n": len(rs), "median_gap": int(np.median(gap)), "q3_gap": int(np.percentile(gap, 75)),
            "same_option": sum(r["option_est"] == r["option"] for r in rs)}


def _team(rows: list[dict], side: str) -> list[dict]:
    return [r for r in rows if r["team"] and r["side"] == side]


def _others(rows: list[dict], side: str) -> list[dict]:
    return [r for r in rows if r["has_team"] and not r["team"] and r["side"] == side]


def side_result(name: str, map_name: str, side: str, rows: list[dict], formation: dict | None,
                pool: list[dict] | None = None) -> dict:
    """One map and side: the module doc's parts, and every round (team and other teams) for the lists. The buy calls
    are learned on `pool` (every map's rows; default this map's)."""
    team, others = _team(rows, side), _others(rows, side)
    pool = rows if pool is None else pool
    check = economy_predict.check(team, _team(pool, side))
    plays = economy_plays.plays_of(formation) if formation else {}
    by_buy = economy_plays.by_buy(team, others, plays, side, economy_plays.setup_names(formation)) if formation else None
    labels = round_labels([r["key"] for r in team + others], {r["demo"]: r["opponent"] for r in team if r.get("opponent")})
    calls = check.pop("calls")
    return {"kind": "economy", "team": name, "map": map_key(map_name), "side": side,
            "matches": len({r["demo"] for r in team}), "rounds": len(team), "others_rounds": len(others),
            "buys": {"team": _split([r for r in team if not r["pistol"]]), "others": _split([r for r in others if not r["pistol"]])},
            "spend": spend(team, others), "breaks": breaks(team, others),
            "predict": {**check, "others": {k: v for k, v in economy_predict.check(others, _others(pool, side)).items() if k != "calls"},
                        "cells": economy_predict.cells(team, others), "usual": economy_predict.expected_vs(team, others)},
            "plays": by_buy, "estimate": estimate(team), "estimate_others": estimate(others),
            "round_rows": {r["key"]: _round(r, labels, calls, plays) for r in team + others},
            "rule": _rule()}


def _round(r: dict, labels: dict, calls: dict, plays: dict) -> dict:
    p = plays.get(r["key"], {})
    prev = r.get("prev") or {}
    return {"label": labels.get(r["key"], r["key"]), "team": r["team"], "buy": r["buy"], "won": r["won"],
            "score": r["score"], "context": r["context"], "band": r["band"], "option_est": r["option_est"],
            "est": r["est"], "wealth": r["wealth"], "level": r["level"], "prev_won": prev.get("won"),
            "prev_buy": prev.get("buy"), "survivors": prev.get("survivors"), "call": calls.get(r["key"]),
            "family": p.get("family"), "setup": p.get("setup"), "site": p.get("site"), "end": r["end"],
            "planted": r["planted"]}


def _rule() -> dict:
    return {"half_spend": config.APP_ECON_HALF_SPEND, "full_buy": config.ECON_FULL_BUY, "bands": config.APP_ECON_BANDS,
            "cell_min": config.APP_ECON_CELL_MIN, "min_n": config.APP_ECON_MIN_N, "break_min": config.APP_ECON_BREAK_MIN,
            "force_spend": config.ECON_FORCE_SPEND}


def general(name: str, per_side: list[dict]) -> dict:
    """Every map pooled per side, for the overview's panel: the buys, the situations and breaks summed, the
    prediction's checks summed over the maps (one table learned on every map, so the sum is that table's record)."""
    out = {"kind": "economy", "team": name, "maps": sorted({x["map"] for x in per_side}), "sides": {}}
    for side in SIDES:
        xs = [x for x in per_side if x["side"] == side]
        if not xs:
            continue
        out["sides"][side] = {
            "matches": sum(x["matches"] for x in xs), "rounds": sum(x["rounds"] for x in xs),
            "buys": {w: _sum_split([x["buys"][w] for x in xs]) for w in ("team", "others")},
            "spend": _pool(xs, "spend"), "breaks": _pool(xs, "breaks"),
            "predict": {k: _sum_rate([x["predict"][k] for x in xs]) for k in ("held", "money", "base", "not_full", "base_not_full")}
            | {"others": {k: _sum_rate([x["predict"]["others"][k] for x in xs]) for k in ("held", "base")}},
            "plays": [{"map": x["map"], "buys": _top_plays(x["plays"])} for x in xs if x["plays"]],
            "plays_all": _pooled_plays([x["plays"] for x in xs if x["plays"]])}
    return out


def _sum_split(splits: list[dict]) -> dict:
    buys: dict[str, list] = {}
    for s in splits:
        for b, ks in s["buys"].items():
            buys.setdefault(b, []).extend(ks)
    return {"n": sum(s["n"] for s in splits), "buys": buys, "spent": sum(s["spent"] for s in splits)}


def _sum_rate(rates: list[dict]) -> dict:
    k, n = sum(r["k"] for r in rates), sum(r["n"] for r in rates)
    return {"k": k, "n": n, "share": round(k / n, 3) if n else None}


def _pool(xs: list[dict], part: str) -> list[dict]:
    """The situations (or breaks) of every map summed by id, the verdict worked out again on the sums."""
    out: dict[str, dict] = {}
    for x in xs:
        for s in x[part]:
            if s["id"] not in out:
                out[s["id"]] = json.loads(json.dumps(s))
                continue
            o = out[s["id"]]
            if part == "spend":
                o["team"], o["others"] = _sum_split([o["team"], s["team"]]), _sum_split([o["others"], s["others"]])
            else:
                for k in ("n", "k", "others_n", "others_k"):
                    o[k] += s[k]
                o["keys"] += s["keys"]
                o["others_keys"] += s["others_keys"]
                o["buys"] = dict(Counter(o["buys"]) + Counter(s["buys"]))
                o["real"] = dict(Counter(o["real"]) + Counter(s["real"]))
    for o in out.values():
        o["verdict"] = (verdict(o["team"]["spent"], o["team"]["n"], o["others"]["spent"], o["others"]["n"]) if part == "spend"
                        else verdict(o["k"], o["n"], o["others_k"], o["others_n"]))
    return list(out.values())


def _top_plays(plays: dict) -> list[dict]:
    """Per buy (pistol rounds left out), the family run most, k of n, and the other teams' share of it on that buy."""
    out = []
    for e in plays["buys"]:
        if e["buy"] == "pistol" or not e["family"]:
            continue
        top = e["family"][0]
        held = plays["held"]["family"]["by_buy"].get(e["buy"], {})
        out.append({"buy": e["buy"], "n": e["n"], "family": top["value"], "label": plays["names"]["family"].get(top["value"]),
                    "k": top["k"], "others_k": top["others_k"], "others_n": e["others_n"], "held": held}
                   | ({"site": e["site"][0]["value"], "site_k": e["site"][0]["k"], "site_others_k": e["site"][0]["others_k"]}
                      if e.get("site") else {}))
    return out


def _pooled_plays(per_map: list[dict]) -> list[dict]:
    """Per buy (pistol rounds left out), the family run most over EVERY map (a family, A or B stack, spread, is the
    same on each map), k of n, the other teams' share of it on that buy, and the plant site the same way (T)."""
    names: dict[str, str] = {}
    by: dict[str, dict] = {}
    for plays in per_map:
        names |= plays["names"]["family"]
        for e in plays["buys"]:
            if e["buy"] == "pistol" or not e["family"]:
                continue
            b = by.setdefault(e["buy"], {"n": 0, "others_n": 0, "family": Counter(), "family_o": Counter(),
                                         "site": Counter(), "site_o": Counter()})
            b["n"] += e["n"]
            b["others_n"] += e["others_n"]
            for kind in ("family", "site"):
                for f in e.get(kind) or []:
                    b[kind][f["value"]] += f["k"]
                    b[f"{kind}_o"][f["value"]] += f["others_k"]
    out = []
    for buy, b in by.items():
        top = b["family"].most_common(1)[0][0]
        row = {"buy": buy, "n": b["n"], "family": top, "label": names.get(top), "k": b["family"][top],
               "others_k": b["family_o"][top], "others_n": b["others_n"]}
        if b["site"]:
            site = b["site"].most_common(1)[0][0]
            row |= {"site": site, "site_k": b["site"][site], "site_others_k": b["site_o"][site]}
        out.append(row)
    return out


# ── command line ────────────────────────────────────────────────────────────

def rows_by_map(demos: list[Path], roster: set[str], opponents: dict[str, str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for d in demos:
        b = load_demo_bundle(d)
        out.setdefault(b.map_name, []).extend(demo_rows(b, roster, d.stem, opponents.get(d.stem)))
    return out


def main(argv: list[str] | None = None) -> int:
    args = parser("python -m src.app.compute.economy", __doc__).parse_args(argv)
    name, opponents = args.name, {}
    if args.team:
        tj = json.loads(args.team.read_text(encoding="utf-8"))
        roster = {str(p["steamid"]) for p in tj.get("roster", []) if not p.get("stand_in")}
        opponents = {Path(d["file"]).stem: d.get("opponent") for d in tj.get("demos", []) if d.get("opponent")}
        args.demos = args.demos or team_demos(args.team, tj)
        args.out = args.out or args.team.parent / "results"
        name = name or tj.get("name")
    elif args.roster and args.demos and args.out:
        roster = read_roster(args.roster)
    else:
        raise SystemExit("give the demos, --roster and --out, or --team")
    name = name or "the team"
    per_side = []
    by_map = rows_by_map(args.demos, roster, opponents)
    pool = [r for rows in by_map.values() for r in rows]
    for map_name, rows in by_map.items():
        for side in SIDES:
            path = args.out / map_key(map_name) / f"formation_{side}.json"
            formation = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
            res = side_result(name, map_name, side, rows, formation, pool)
            write(args.out / res["map"] / f"economy_{side}.json", res)
            per_side.append(res)
            p = res["predict"]
            print(f"  {side}: buy called {p['held']['k']} of {p['held']['n']} on matches left out, the plain guess "
                  f"{p['base']['k']}; the other teams {p['others']['held']['k']} of {p['others']['held']['n']}")
    write(args.out / "general" / "economy.json", general(name, per_side))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
