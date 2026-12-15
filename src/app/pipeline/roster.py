"""The team to analyse and its roster, proposed from the demos' metadata (src/app/pipeline/intake.py); the founder
confirms or edits it (PUT /api/teams/<id>/roster).

A team is followed across demos by its players, not its name (clan names vary: "FUT" and "FUT Esports"): two demo
teams are one when they share config.APP_TEAM_SAME_PLAYERS players. The team proposed is the one in the most demos
(ties: more rounds). Its usual five (config.TEAM_SIZE) are the players in the most of its demos (ties: more rounds);
any other player with config.VIEWER_STANDIN_ROUNDS rounds for it is a stand-in, named with the regular he replaced
(the regular missing from the demos he played)."""
from __future__ import annotations

import re
from collections import Counter

from src import config

_FILLER = {"team", "esports", "esport", "gaming", "club", "gg"}


def teams_across(metas: list[dict]) -> list[dict]:
    """The demos' teams joined across demos: [{names: Counter, demos: {stem: team}}], most demos first."""
    groups: list[dict] = []
    for m in metas:
        for team in m.get("teams", []):
            ids = {p["steamid"] for p in team["players"]}
            group = next((g for g in groups if len(ids & g["ids"]) >= config.APP_TEAM_SAME_PLAYERS
                          and m["stem"] not in g["demos"]), None)
            if group is None:
                group = {"ids": set(), "names": Counter(), "demos": {}}
                groups.append(group)
            group["ids"] |= ids
            group["demos"][m["stem"]] = team
            if team.get("name"):
                group["names"][team["name"]] += 1
    rounds = lambda g: sum(p["rounds"] for t in g["demos"].values() for p in t["players"])   # noqa: E731
    return sorted(groups, key=lambda g: (-len(g["demos"]), -rounds(g)))


def propose(metas: list[dict]) -> dict:
    """{name, tag, roster: [{steamid, name, stand_in?, replaces?}], demos: {stem: opponent}, missing: [stem]}: the
    team in most demos, its usual five then its stand-ins; `missing` lists the demos it does not play in."""
    groups = teams_across(metas)
    if not groups:
        raise ValueError("no players in these demos")
    group = groups[0]
    played: dict[str, dict] = {}
    for stem, team in group["demos"].items():
        for p in team["players"]:
            row = played.setdefault(p["steamid"], {"steamid": p["steamid"], "names": Counter(), "demos": set(), "rounds": 0})
            row["names"][p["name"]] += 1
            row["demos"].add(stem)
            row["rounds"] += p["rounds"]
    ranked = sorted(played.values(), key=lambda r: (-len(r["demos"]), -r["rounds"], r["steamid"]))
    regulars = ranked[:config.TEAM_SIZE]
    roster = [{"steamid": r["steamid"], "name": r["names"].most_common(1)[0][0]} for r in regulars]
    for r in ranked[config.TEAM_SIZE:]:
        if r["rounds"] >= config.VIEWER_STANDIN_ROUNDS:
            entry = {"steamid": r["steamid"], "name": r["names"].most_common(1)[0][0], "stand_in": True}
            missing = Counter(x["steamid"] for x in regulars for stem in r["demos"] if stem not in x["demos"])
            if missing:
                entry["replaces"] = missing.most_common(1)[0][0]
            roster.append(entry)
    name = group["names"].most_common(1)[0][0] if group["names"] else roster[0]["name"]
    return {"name": name, "tag": tag(name), "roster": roster,
            "demos": {m["stem"]: opponent_of(m, roster) for m in metas if m["stem"] in group["demos"]},
            "missing": [m["stem"] for m in metas if m["stem"] not in group["demos"]]}


def plays_in(meta: dict, roster: list[dict]) -> bool:
    """The roster's team is in this demo (config.APP_TEAM_SAME_PLAYERS of its players on one team)."""
    ids = {p["steamid"] for p in roster}
    return any(len(ids & {p["steamid"] for p in t["players"]}) >= config.APP_TEAM_SAME_PLAYERS for t in meta.get("teams", []))


def opponent_of(meta: dict, roster: list[dict]) -> str:
    """The other team's name in a demo, for a team known by its roster."""
    ids = {p["steamid"] for p in roster}
    teams = sorted(meta.get("teams", []), key=lambda t: len(ids & {p["steamid"] for p in t["players"]}))
    return (teams[0].get("name") or "") if len(teams) == 2 else ""


def tag(name: str) -> str:
    """A short tag from a clan name: "FUT Esports" -> "FUT", "Team Spirit" -> "SPIRIT"."""
    words = [w for w in re.split(r"\s+", name.strip()) if w]
    kept = [w for w in words if w.lower() not in _FILLER] or words
    return (kept[0] if kept else "TEAM").upper()


def slug(text: str) -> str:
    """A folder-safe id: lower case letters, digits and dashes."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "team"


def regulars(roster: list[dict]) -> list[str]:
    """The steamids the builders take as the team (--roster): every player not marked a stand-in. The builders find
    stand-ins themselves (a player on the roster's side), so this matches the hand-made roster files."""
    return [p["steamid"] for p in roster if not p.get("stand_in")]
