"""The movement result's findings (movement.py): every number set against the other teams', kept when the gap is
large for its counts, in plain sentences with the counts, largest first, each with the team's rounds behind it.

A gap is "large for its counts" when it clears a floor that matters to a coach (APP_MOVE_SAME_SEC, _SAME_SHARE,
_SAME_U, _SAME_REGIONS) and is APP_MOVE_FINDING_Z or more standard errors (a share: the pooled two-share one; a
median: 1.25 x the middle half / 1.35 over the counts). A rate over players (the lanes) is counted per round, since
the five of a round move together. The page shows the sentences and the counts, never the score."""
from __future__ import annotations

import math

from src import config
from src.report.glossary import metres

SHAPE_WORDS = {"pack": "moved as a pack", "split": "were split in two groups", "loose": "were spread out"}
LANE_WORDS = {"Spawn": "still in spawn", "A": "on the A side", "Mid": "in Mid", "B": "on the B side"}


def pct(share: float | None) -> str:
    return "–" if share is None else f"{round(share * 100)}%"


def share_z(a: dict, b: dict, na: int | None = None, nb: int | None = None) -> float:
    """The gap of two shares in standard errors (pooled); `na`/`nb` count the independent units when not a['n']."""
    na, nb = na or a["n"], nb or b["n"]
    if not a["n"] or not b["n"] or a["share"] is None or b["share"] is None:
        return 0.0
    if abs(a["share"] - b["share"]) < config.APP_MOVE_SAME_SHARE or min(na, nb) < config.APP_MOVE_MIN_ROUNDS:
        return 0.0
    p = (a["share"] * na + b["share"] * nb) / (na + nb)
    se = math.sqrt(max(p * (1 - p), 1e-6) * (1 / na + 1 / nb))
    return abs(a["share"] - b["share"]) / se


def median_z(a: dict, b: dict, floor: float) -> float:
    if a.get("n", 0) < config.APP_MOVE_MIN_ROUNDS or b.get("n", 0) < config.APP_MOVE_MIN_ROUNDS:
        return 0.0
    gap = abs(a["median"] - b["median"])
    if gap < floor:
        return 0.0
    s = max(((a["q3"] - a["q1"]) + (b["q3"] - b["q1"])) / 2 / 1.35, floor / 2)
    return gap / (1.25 * s * math.sqrt(1 / a["n"] + 1 / b["n"]))


def _f(fid: str, z: float, text: str, rounds: list, t0: float | None = None) -> dict:
    return {"id": fid, "z": round(z, 2), "text": text, "rounds": rounds, "t0": t0}


def _reach(res: dict, team: str, who: str) -> list[dict]:
    out = []
    for a in res["reach"]:
        tm, ot = a["team"], a["others"]
        if tm["time"].get("n") and ot["time"].get("n"):
            out.append(_f(f"reach:{a['id']}", median_z(tm["time"], ot["time"], config.APP_MOVE_SAME_SEC),
                          f"{team}'s first {who} reached {a['label']} {tm['time']['median']:.0f} s in (median of the "
                          f"{tm['time']['n']} rounds they got there); other teams {ot['time']['median']:.0f} s.", tm["rounds"]))
        e, oe = tm["early"], ot["early"]
        out.append(_f(f"early:{a['id']}", share_z(e, oe),
                      f"{team} had a {who} in {a['label']} within the first {config.APP_MOVE_EARLY_SEC:.0f} s in {e['k']} of "
                      f"{e['n']} rounds ({pct(e['share'])}); other teams {pct(oe['share'])} ({oe['k']} of {oe['n']}).",
                      [x for x in tm["rounds"] if x[1] <= config.APP_MOVE_EARLY_SEC]))
        out.append(_f(f"reached:{a['id']}", share_z(tm["reached"], ot["reached"]),
                      f"{team} got a {who} to {a['label']} before the plant in {tm['reached']['k']} of "
                      f"{tm['reached']['n']} rounds ({pct(tm['reached']['share'])}); other teams "
                      f"{pct(ot['reached']['share'])} ({ot['reached']['k']} of {ot['reached']['n']}).", tm["rounds"]))
    return out


def _clock(res: dict, team: str) -> list[dict]:
    out = []
    for row in res["shapes"]:
        for x in ("pack", "split"):
            a, b = row["team"][x], row["others"][x]
            out.append(_f(f"shape:{x}:{row['t']:.0f}", share_z(a, b),
                          f"{row['t']:.0f} s in, {team} {SHAPE_WORDS[x]} in {a['k']} of {a['n']} rounds ({pct(a['share'])}); "
                          f"other teams {pct(b['share'])} ({b['k']} of {b['n']}).", row["team"]["rounds"][x], row["t"]))
    c = res["clock"]
    j = c["t"].index(float(config.APP_MOVE_SPREAD_AT_SEC)) if float(config.APP_MOVE_SPREAD_AT_SEC) in c["t"] else None
    if j is not None:
        a, b = c["team"]["spread"][j], c["others"]["spread"][j]
        if a.get("n") and b.get("n"):
            out.append(_f("spread", median_z(a, b, config.APP_MOVE_SAME_U),
                          f"{c['t'][j]:.0f} s in, {team}'s players stood {metres(a['median'])} apart on foot (median); "
                          f"other teams {metres(b['median'])}.", [], c["t"][j]))
        a, b = c["team"]["ground"][j], c["others"]["ground"][j]
        if a.get("n") and b.get("n"):
            out.append(_f("ground", median_z(a, b, config.APP_MOVE_SAME_REGIONS),
                          f"By {c['t'][j]:.0f} s, {team} had stood in {a['median']:.0f} regions outside their spawn "
                          f"(median); other teams {b['median']:.0f}.", [], c["t"][j]))
    return out


def _lanes(res: dict, team: str) -> list[dict]:
    ln, n = res["lanes"], res["n"]
    out = []
    for x in ("A", "Mid", "B"):
        a, b = ln["team"][x], ln["others"][x]
        out.append(_f(f"lane:{x}", share_z(a, b, n["team"], n["others"]),
                      f"{ln['t']:.0f} s in, {pct(a['share'])} of {team}'s living players were {LANE_WORDS[x]} "
                      f"({a['k']} of {a['n']}); other teams {pct(b['share'])}.", ln["rounds"][x], ln["t"]))
    return out


def _stop(res: dict, team: str) -> list[dict]:
    st = res["stop"]
    a, b = st["team"]["stop"], st["others"]["stop"]
    out = []
    if a.get("n") and b.get("n"):
        out.append(_f("stop", median_z(a, b, config.APP_MOVE_SAME_SEC),
                      f"{team} first stopped running {a['median']:.0f} s in (median, {a['n']} of {st['team']['n']} rounds); "
                      f"other teams {b['median']:.0f} s.", st["team"]["stopped"]["rounds"]))
    if res["side"] == "T":
        for x, words in (("default", "stopped and waited before the hit"), ("straight", "hit without stopping first")):
            a, b = st["team"][x], st["others"][x]
            out.append(_f(f"tempo:{x}", share_z(a, b), f"{team} {words} in {a['k']} of {a['n']} T rounds with a hit "
                          f"({pct(a['share'])}); other teams {pct(b['share'])} ({b['k']} of {b['n']}).", st["team"]["rounds"][x]))
    return out


def _side(res: dict, team: str) -> list[dict]:
    out = []
    if res.get("lurk"):
        a, b = res["lurk"]["team"], res["lurk"]["others"]
        out.append(_f("lurk", share_z(a, b), f"{team} had a lurker in {a['k']} of {a['n']} site attempts "
                      f"({pct(a['share'])}); other teams {pct(b['share'])} ({b['k']} of {b['n']}).", a["rounds"]))
    if res.get("rotations"):
        a, b = res["rotations"]["team"], res["rotations"]["others"]
        if a["help"].get("n") and b["help"].get("n"):
            out.append(_f("help", median_z(a["help"], b["help"], config.APP_MOVE_SAME_SEC),
                          f"When the Ts hit a site, the first {team} CT from elsewhere got there {_after(a['help']['median'])} "
                          f"(median of {a['help']['n']} of {a['hits']} hits); other teams {_after(b['help']['median'])}.",
                          a["help_rounds"]))
        out.append(_f("before_plant", share_z(a["before_plant"], b["before_plant"]),
                      f"{team} got a CT from elsewhere onto the hit site before the plant in {a['before_plant']['k']} of "
                      f"{a['before_plant']['n']} hits ({pct(a['before_plant']['share'])}); other teams "
                      f"{pct(b['before_plant']['share'])}.", a["help_rounds"]))
    return out


def _after(gap: float) -> str:
    return f"{gap:.0f} s after the hit" if gap >= 0.5 else f"{-gap:.0f} s before the hit" if gap <= -0.5 else "with the hit"


def findings(res: dict, team: str) -> list[dict]:
    who = res["side"]
    every = _reach(res, team, who) + _clock(res, team) + _lanes(res, team) + _stop(res, team) + _side(res, team)
    keep = sorted((f for f in every if f["z"] >= config.APP_MOVE_FINDING_Z), key=lambda f: -f["z"])
    return keep[:config.APP_MOVE_FINDINGS]
