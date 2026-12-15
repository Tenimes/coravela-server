"""Which plays the team runs on each buy: the formation result's setups and plan families (results/<map>/
formation_<side>.json, as the Formations tab shows them) and, on T, the site of the plant, per buy class, against the
other teams on the same buy. Each kind also checked one match at a time: the play the team ran most on that buy in the
other matches, read on the match left out, against the play it ran most on any buy (the same check without the buy).

A round's family is read as the Formations tab reads it (indicators levels.coarse): the setup of its type's example
round when it has a type at the result's own How alike setting, else its own setup; the other teams' rounds by their
type in `field_type` (the result's match of each of their rounds to the team's setups) the same way."""
from __future__ import annotations

import re
from collections import Counter

from src.app.compute.data import plan_label
from src.app.compute.economy_ledger import BUYS
from src.app.compute.economy_predict import majority
from src.layer3_reads.indicators import levels as lv

NO_PLANT = "no plant"
_DEAD = re.compile(r" \(\d+ dead.*\)$")


def setting(result: dict) -> int:
    """The index of the result's own How alike setting among its settings."""
    grid = result["lambdas"]
    return min(range(len(grid)), key=lambda k: abs(grid[k] - result["lambda"]))


def plays_of(result: dict) -> dict[str, dict]:
    """round key -> {family, setup (the type's number, None outside one), site, team}: the team's rounds and the
    other teams' rounds of the formation result."""
    k = setting(result)
    types = result["types"][k]
    names = [a["name"] for a in result["areas"]]
    groups = lv.area_groups(result["map"])
    plays, side = result["plays"], result["side"]
    type_of = [-1] * len(plays)
    for t, x in enumerate(types):
        for i, _ in x["members"]:
            type_of[i] = t
    medoid = [plays[x["medoid"]]["setup"] for x in types]
    out = {}
    for i, p in enumerate(plays):
        out[p["key"]] = _play(p, type_of[i], medoid, names, groups, side, True)
    for p, t in zip(result.get("field_plays") or [], result.get("field_type") or []):
        out[p["key"]] = _play(p, t, medoid, names, groups, side, False)
    return out


def _play(p: dict, t: int, medoid: list, names: list[str], groups: dict, side: str, team: bool) -> dict:
    setup = medoid[t] if t is not None and t >= 0 else p["setup"]
    return {"family": lv.shape(setup, names, groups), "setup": t if t is not None and t >= 0 else None,
            "site": (p.get("round_plant") or NO_PLANT) if side == "T" else None, "team": team}


def setup_names(result: dict) -> list[str]:
    """Each setup (type) named by its example round's setup in words, the dead-before note dropped."""
    k = setting(result)
    plays = result["plays"]
    return [_DEAD.sub("", plays[x["medoid"]]["setup_words"]) for x in result["types"][k]]


def by_buy(rows: list[dict], others: list[dict], plays: dict[str, dict], side: str, setups: list[str]) -> dict:
    """Per buy class and per kind (family, setup, site): the team's counts with their rounds, the other teams' on the
    same buy, and the check on matches left out."""
    kinds = ["family", "setup"] + (["site"] if side == "T" else [])
    mine = [r for r in rows if r["key"] in plays]
    theirs = [r for r in others if r["key"] in plays]
    out = {"kinds": kinds, "buys": [], "held": {kind: _held(mine, plays, kind) for kind in kinds},
           "names": {"family": {f: plan_label(f, side) for f in {p["family"] for p in plays.values()}},
                     "setup": {str(i): name for i, name in enumerate(setups)}}}
    for b in BUYS:
        team_b = [r for r in mine if r["buy"] == b]
        field_b = [r for r in theirs if r["buy"] == b]
        if not team_b and not field_b:
            continue
        entry = {"buy": b, "n": len(team_b), "others_n": len(field_b), "won": sum(r["won"] is True for r in team_b)}
        for kind in kinds:
            entry[kind] = _counts(team_b, field_b, plays, kind)
        out["buys"].append(entry)
    return out


def _value(plays: dict, key: str, kind: str):
    v = plays[key][kind]
    return None if v is None else str(v)


def _counts(team: list[dict], field: list[dict], plays: dict, kind: str) -> list[dict]:
    """Each value the team ran on this buy, most first: k of n with the rounds, the other teams' k of n on it."""
    c = Counter(_value(plays, r["key"], kind) for r in team)
    f = Counter(_value(plays, r["key"], kind) for r in field)
    c.pop(None, None)
    rows = []
    for v, k in sorted(c.items(), key=lambda x: (-x[1], x[0])):
        rows.append({"value": v, "k": k, "keys": [r["key"] for r in team if _value(plays, r["key"], kind) == v],
                     "others_k": f.get(v, 0), "others_keys": [r["key"] for r in field if _value(plays, r["key"], kind) == v]})
    return rows


def _held(rows: list[dict], plays: dict, kind: str) -> dict:
    """The play the team ran most on the buy in the other matches, read on each match left out (`held`), against the
    play it ran most on any buy (`base`), in all and per buy; rounds outside a setup (kind setup) are left out."""
    rows = [r for r in rows if _value(plays, r["key"], kind) is not None]
    per: dict[str, list[int]] = {}
    for demo in sorted({r["demo"] for r in rows}):
        train = [r for r in rows if r["demo"] != demo]
        overall = majority(Counter(_value(plays, r["key"], kind) for r in train))
        for r in (x for x in rows if x["demo"] == demo):
            on_buy = Counter(_value(plays, x["key"], kind) for x in train if x["buy"] == r["buy"])
            call = majority(on_buy) if on_buy else overall
            truth = _value(plays, r["key"], kind)
            cell = per.setdefault(r["buy"], [0, 0, 0])
            cell[0] += call == truth
            cell[1] += overall == truth
            cell[2] += 1
    total = [sum(c[i] for c in per.values()) for i in range(3)]
    return {"k": total[0], "base_k": total[1], "n": total[2],
            "by_buy": {b: {"k": c[0], "base_k": c[1], "n": c[2]} for b, c in per.items()}}
