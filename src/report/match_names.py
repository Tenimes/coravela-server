"""Who a demo was against and what a round is called, from the demo's file name when nothing better is known.

HLTV's names read "[<event>_]<a>-vs-<b>[-m<N>]-<map>[-p<k>][-<n>]" ("magic-vs-eternal-fire-m2-ancient",
"1win-vs-eternal-fire-cache", "metizport-vs-inner-circle-m2-mirage-p1", "mibr-vs-eternal-fire-m1-ancient-2"). The
scouted team is the side named in every one of its demos, else the side its name spells; the opponent is the other
side, upper case ("MAGIC"), unless the caller knows a better name (the demo's own team names). Every page and the app
name matches and rounds through here, so one match never reads two ways."""
from __future__ import annotations

import re
from dataclasses import dataclass

_STEM = re.compile(r"^(?:.*_)?(?P<a>.+?)-vs-(?P<b>.+?)(?:-(?P<no>m\d+))?(?:-(?P<map>[a-z0-9]+))?(?:-p(?P<part>\d+))?(?:-\d+)?$",
                   re.I)


@dataclass(frozen=True)
class Name:
    event: str              # the event's first word, "" without one
    sides: tuple[str, str]  # the two teams as the file names them ("eternal-fire")
    no: str                 # "m2", "" when the name has no map number
    map: str                # "" when the name has none ("a-vs-b-m1")
    part: str               # "2" for "-p2" (the server restarted the recording), "" otherwise


def parse(stem: str) -> Name | None:
    m = _STEM.match(stem)
    if not m:
        return None
    event = stem.split("_")[0].split("-")[0] if "_" in stem else ""
    return Name(event, (m["a"].lower(), m["b"].lower()), (m["no"] or "").lower(), (m["map"] or "").lower(), m["part"] or "")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _shown(side: str) -> str:
    return side.replace("-", " ").upper()


def opponents(stems: list[str], team: str | None = None, given: dict[str, str | None] | None = None
              ) -> dict[str, str | None]:
    """stem -> the other team's name: `given`'s when it has one, else the file name's side that is not the scouted
    team (the side in every name of `stems`, else the one `team` spells), upper case; None when neither tells."""
    given = given or {}
    names = {s: parse(s) for s in stems}
    sides = [set(n.sides) for n in names.values() if n]
    common = set.intersection(*sides) if len(sides) > 1 else set()
    ours = {_slug(team)} if team else set()
    out: dict[str, str | None] = {}
    for s, n in names.items():
        other = set(n.sides) - (ours if ours & set(n.sides) else common) if n else set()
        out[s] = given.get(s) or (_shown(other.pop()) if len(other) == 1 else None)
    return out


def round_labels(keys: list[str], names: dict[str, str | None] | None = None) -> dict[str, str]:
    """"demo stem:round" -> "vs MAGIC m2 R6": the opponent (`names`' when given, else `opponents`' from the keys' own
    file names) and the map number; the event's first word, else the map, when two demos would read alike; both teams
    when the opponent cannot be told; the stem when the name follows no "a-vs-b"."""
    stems = sorted({k.rsplit(":", 1)[0] for k in keys})
    opp = opponents(stems, given=names)
    base = {}
    for s in stems:
        n = parse(s)
        who = opp[s] or (" vs ".join(_shown(x) for x in n.sides) if n else None)
        base[s] = " ".join(x for x in (f"vs {who}" if opp[s] else who, n.no if n else "") if x) if who else s
    name = _apart(stems, base)
    return {k: f"{name[k.rsplit(':', 1)[0]]} R{k.rsplit(':', 1)[1]}" for k in keys}


def _apart(stems: list[str], base: dict[str, str]) -> dict[str, str]:
    """Demos that would read alike told apart: by the event ("ewc vs MOUZ m1") when the events differ, else by the
    map ("vs MIBR m2 Inferno"), else by the recording's part ("part 2"), else (one map recorded twice) by the order of
    their names ("(2)")."""
    groups: dict[str, list[str]] = {}
    for s in stems:
        groups.setdefault(base[s], []).append(s)
    name = dict(base)
    for b, twins in groups.items():
        if len(twins) < 2:
            continue
        parsed = [parse(t) for t in twins]
        events = [n.event if n else "" for n in parsed]
        maps = [n.map.capitalize() if n else "" for n in parsed]
        parts = [f"part {n.part}" if n and n.part else "" for n in parsed]
        for t, e, m, pt in zip(twins, events, maps, parts):
            name[t] = (f"{e} {b}" if all(events) and len(set(events)) > 1
                       else f"{b} {m}" if all(maps) and len(set(maps)) > 1
                       else f"{b} {pt}" if all(parts) and len(set(parts)) > 1 else b)
        told = {t: name[t] for t in twins}
        for t in twins:
            same = [u for u in twins if told[u] == told[t]]
            if len(same) > 1:
                name[t] = f"{told[t]} ({same.index(t) + 1})"
    return name
