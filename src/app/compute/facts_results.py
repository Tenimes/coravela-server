"""The facts store's round columns read from the team's other results (facts.py), never worked out again: where each
side stood at its own setup moment, by the formation result's area groups (results/<map>/formation_<side>.json: its
`plays` are the scouted team's rounds on that side, its `field_plays` the opponents' rounds on it, each with the setup
formation as formation matching counts it, src/layer3_reads/playmatch/formation_result.py), and the plan changes of
layer 2 (src/layer2_round/plan_changes.py, results/<map>/plan_changes_<side>.json: `tendencies` per round of the
team on that side, `field_tendencies` per round of its opponents on it). The groups are levels.area_groups' (each
formation area in the editor group most of its regions are in), the ones the plan family's stack rule counts by
(levels.shape); the caller reads them once per map."""
from __future__ import annotations

# The setup string's fixed group order (levels.STACKS' three groups, written A, Mid, B), then any other group with a
# player in it, spelt as the events' group column spells it (a T still in spawn: T_spawn).
GROUP_ORDER = ("A", "Mid", "B")
NO_SETUP = {"setup": None, "A": None, "Mid": None, "B": None, "t": None}
NO_PLAN = (None, None)


def group_counts(living: list[int], names: list[str], groups: dict[str, str]) -> dict:
    """{"setup": "2 A, 1 Mid, 2 B", "A": 2, "Mid": 1, "B": 2}: living players per area summed by its group. An area
    the map's groups do not know is an error, never a group of its own: a formation result built before the regions
    were renamed ("B Short" for "B-Short") once dropped 111 CTs out of B without a word. Rebuild the formations."""
    unknown = sorted({a for a, n in zip(names, living) if a not in groups})
    if unknown:
        raise ValueError(f"areas {unknown} are not in the map's groups {sorted(groups)}: the formation result is older "
                         "than the map's regions; rebuild the formations before the facts")
    by: dict[str, int] = {}
    for area, n in zip(names, living):
        by[groups[area]] = by.get(groups[area], 0) + int(n)
    rest = sorted(g for g, n in by.items() if n and g not in GROUP_ORDER)
    words = [f"{by.get(g, 0)} {g}" for g in (*GROUP_ORDER, *rest)]
    return {"setup": ", ".join(words), **{g: by.get(g, 0) for g in GROUP_ORDER}}


def setups(res: dict | None, field: bool, groups: dict[str, str]) -> dict[str, dict]:
    """round key -> the side's setup by group (NO_SETUP's keys; `t` its setup moment): the team's rounds (`plays`), or
    with `field` its opponents' (`field_plays`). Living players only: the result's setup counts the dead before the
    moment at their role's spot (`setup_dead`), taken out here. `groups`: the map's levels.area_groups."""
    if not res:
        return {}
    names = [a["name"] for a in res["areas"]]
    out = {}
    for p in res.get("field_plays" if field else "plays") or []:
        living = [a - d for a, d in zip(p["setup"], p.get("setup_dead") or [0] * len(names))]
        t = p.get("setup_t")
        out[p["key"]] = group_counts(living, names, groups) | {"t": None if t is None else round(float(t), 2)}
    return out


def plan_marks(res: dict | None, field: bool) -> dict[str, tuple[str | None, float | None]]:
    """round key -> (the plan change's class as plan_changes.py names it, its time), (None, None) without one: the
    team's rounds (`tendencies`), or with `field` its opponents' on the same side (`field_tendencies`)."""
    out = {}
    for x in (res or {}).get("field_tendencies" if field else "tendencies") or []:
        change = bool(x.get("change"))
        t = x.get("t") if change else None
        out[x["key"]] = (x.get("kind") if change else None, None if t is None else round(float(t), 2))
    return out


def round_cols(key: str, us: dict, them: dict, plans: dict, opp_plans: dict) -> dict:
    """The rounds table's setup and plan-change columns of one round (facts_schema.ROUNDS)."""
    a, b = us.get(key, NO_SETUP), them.get(key, NO_SETUP)
    plan, opp_plan = plans.get(key, NO_PLAN), opp_plans.get(key, NO_PLAN)
    return {"us_setup": a["setup"], "us_A": a["A"], "us_Mid": a["Mid"], "us_B": a["B"],
            "opp_setup": b["setup"], "opp_A": b["A"], "opp_Mid": b["Mid"], "opp_B": b["B"], "opp_setup_t": b["t"],
            "plan_change": plan[0], "plan_change_t": plan[1],
            "opp_plan_change": opp_plan[0], "opp_plan_change_t": opp_plan[1]}
