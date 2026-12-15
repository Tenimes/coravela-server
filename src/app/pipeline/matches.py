"""A team's demos grouped into matches: the maps of one series between the same two teams.

Two demos are maps of one match when both their teams are the same (config.APP_TEAM_SAME_PLAYERS players in common,
as the roster proposal joins teams) and they were recorded within config.APP_MATCH_GAP_SEC of each other (the file
time the archive kept; a demo without one joins demos that came in the same archive or folder, or that HLTV's names
put in one series: "a-vs-b-m<k>-..."), and never twice on one map. A map recorded in parts ("...-p1", "...-p2": the
server restarted the recording) is one map of its match, its parts in order. Maps are ordered by the name's "-m<k>-"
when every map has one (HLTV's names), else by time, else by name."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from src import config
from src.report import match_names

_MAP_NO = re.compile(r"(?:^|[-_])m(\d)(?:[-_]|$)", re.I)
_PART = re.compile(r"[-_]p(\d+)$", re.I)
_SERIES = re.compile(r"^(.+-vs-.+?)-m\d(?:[-_]|$)", re.I)


def base(stem: str) -> str:
    """The map's name without its part: "a-vs-b-m2-mirage-p1" -> "a-vs-b-m2-mirage"."""
    return _PART.sub("", stem)


def _part(stem: str) -> int:
    m = _PART.search(stem)
    return int(m.group(1)) if m else 0


def _sides(meta: dict) -> list[set[str]]:
    return [{p["steamid"] for p in t.get("players", [])} for t in meta.get("teams", [])]


def same_teams(a: dict, b: dict) -> bool:
    sa, sb = _sides(a), _sides(b)
    if len(sa) != 2 or len(sb) != 2:
        return False
    k = config.APP_TEAM_SAME_PLAYERS
    return any(len(sa[0] & x) >= k and len(sa[1] & y) >= k for x, y in ((sb[0], sb[1]), (sb[1], sb[0])))


def _close(a: dict, b: dict) -> bool:
    if base(a["stem"]) == base(b["stem"]):
        return True
    ta, tb = a.get("recorded"), b.get("recorded")
    if ta is not None and tb is not None:
        return abs(ta - tb) <= config.APP_MATCH_GAP_SEC
    sa, sb = _SERIES.match(a["stem"]), _SERIES.match(b["stem"])
    if sa and sb and sa.group(1).lower() == sb.group(1).lower():
        return True
    return bool(a.get("archive")) and a.get("archive") == b.get("archive")


def group(metas: list[dict]) -> list[list[dict]]:
    """The demos' metadata (intake's, plus `recorded` epoch seconds or None and `archive`, the upload file it came
    in) as matches, each in map order; one-map matches included."""
    out: list[list[dict]] = []
    for m in sorted(metas, key=lambda x: (x.get("recorded") is None, x.get("recorded") or 0, x["stem"])):
        match = next((g for g in out if same_teams(g[0], m) and any(_close(x, m) for x in g)
                      and m.get("map") not in {x.get("map") for x in g if base(x["stem"]) != base(m["stem"])}), None)
        if match is None:
            out.append([m])
        else:
            match.append(m)
    return [_ordered(g) for g in out]


def _ordered(maps: list[dict]) -> list[dict]:
    """The maps in order, a map's parts together in theirs."""
    bases = list(dict.fromkeys(base(m["stem"]) for m in maps))
    nos = [_MAP_NO.search(b) for b in bases]
    if all(nos) and len({n.group(1) for n in nos}) == len(bases):
        rank = {b: int(n.group(1)) for b, n in zip(bases, nos)}
    else:
        first = {}
        for m in sorted(maps, key=lambda x: (x.get("recorded") is None, x.get("recorded") or 0, x["stem"])):
            first.setdefault(base(m["stem"]), len(first))
        rank = first
    return sorted(maps, key=lambda m: (rank[base(m["stem"])], _part(m["stem"])))


def numbers(maps: list[dict]) -> list[int]:
    """Each demo's map number in its ordered match: a map's parts share one."""
    order = list(dict.fromkeys(base(m["stem"]) for m in maps))
    return [order.index(base(m["stem"])) + 1 for m in maps]


def match_id(maps: list[dict]) -> str:
    return "m-" + hashlib.sha1("|".join(sorted(m["stem"] for m in maps)).encode()).hexdigest()[:10]


def label(maps: list[dict], first: set[str] | None = None, team: str | None = None) -> str:
    """"FUT vs MOUZ, 12 Aug 2026" (the date when a map has a time); the team sharing most players with `first`
    (steamids: the team's roster) named first. A side the demo leaves unnamed is `team` (the scouted team's name) or
    the other side of the file name (match_names, as the overview names it)."""
    sides = sorted(maps[0].get("teams", [])[:2], key=lambda t: -len((first or set()) & {p["steamid"] for p in t["players"]}))
    stem = maps[0]["stem"]
    unnamed = [team, match_names.opponents([m["stem"] for m in maps], team)[stem]]
    names = [t.get("name") or unnamed[k] or "unknown" for k, t in enumerate(sides)]
    when = next((m["recorded"] for m in maps if m.get("recorded")), None)
    day = datetime.fromtimestamp(when, timezone.utc).strftime(", %d %b %Y") if when else ""
    return " vs ".join(names) + day
