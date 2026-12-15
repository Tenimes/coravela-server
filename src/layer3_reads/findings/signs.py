"""The signs of a read (designs/indicators_v2_design.md, section 2.B): what the READER'S side has perceived of the
scouted side by a fixed checkpoint W, and what it has not. Nothing is extracted here: the occurrences are
`indicators/extract.py`'s cached ones (a sighting by a living enemy, a footstep within a living enemy's hearing, a
grenade at the moment the other side first knows of it, the first duel and the kill feed), for the scouted team with
its roster and for the field with each demo's other roster, as `indicators/result.py` reads them.

The vocabulary is fixed and names nobody (a name is a habit, kind C). Each occurrence gives its sign from the
general to the specific, by group (the editor's A / B / Mid, `levels.area_groups`) and by formation area:

  nade     any | <kind> | any @ <group> | <kind> @ <group> | <kind> @ <area>     (fire: a molotov or an incendiary)
  seen     any | <group> | <area>                                                (a player of theirs seen there)
  steps    any | <group> | <area> | <area> @ 2+ | <area> @ 3+                    (different players heard there)
  runners  any | <area>
  fight    any | <group> | <area>          the round's first duel by the victim's area; a group's first duel (C1)
  kill     any | <side> | <side> @ <group> the round's first kill by the side that died

A sign's time in a round is its first occurrence. `has(first, w)` is the sign by W; its absence by W is the same
column negated (only for a sign the reader cannot miss: `absence_ok`), over the rounds still open at W (`open_at`): a
round whose T hit comes FINDINGS_MIN_LEAD_SEC or more after W, or never, with fewer than FINDINGS_OPEN_KILLS deaths. `landed=True` reads a grenade at its landing instead of the moment it was first known (the
prototype's version of a sign: reads.py reports both for a card)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from src import config
from src.layer3_reads.indicators.extract import demo_indicators
from src.layer3_reads.indicators.levels import area_groups
from src.layer3_reads.indicators.tree import NADE_KIND
from src.layer3_reads.indicators.words import where
from src.layer3_reads.playmatch.load import opponents

ANY = "any"
SIGHT, HEARD, FIGHT = "seen", "heard", "fights"          # how the reader knows (the card's icon and filter)
FAMILY = {"nade": SIGHT, "seen": SIGHT, "steps": HEARD, "runners": HEARD, "fight": FIGHT, "kill": FIGHT}
_NADE_WORDS = {"smoke": "smoke", "fire": "molotov", "flash": "flash", "he": "HE grenade", "decoy": "decoy",
               ANY: "grenade"}
_SIDES = ("T", "CT")


@dataclass
class Signs:
    """One side's signs: `team` and `field`, each round key -> {sign: first time}; `landed` the same with every
    grenade at its landing; `groups` the map's area -> group; `map_name`; `heard` per who ("team" / "field"), round
    key -> [(t, area, player)]: each player of the scouted side the reader first heard in an area (`heard_count`)."""
    side: str
    map_name: str
    groups: dict[str, str]
    team: dict[str, dict[str, float]]
    field: dict[str, dict[str, float]]
    team_landed: dict[str, dict[str, float]]
    field_landed: dict[str, dict[str, float]]
    heard: dict[str, dict[str, list[tuple[float, str, str]]]] = None

    def of(self, who: str, landed: bool = False) -> dict[str, dict[str, float]]:
        return getattr(self, f"{who}_landed" if landed else who)

    def heard_count(self, who: str, rows: pd.DataFrame, w: float, areas: set[str]) -> np.ndarray:
        """Per frame row: how many different players of the scouted side the reader has heard in `areas` by W."""
        h = self.heard[who]
        return np.array([len({p for t, a, p in h.get(k, []) if t <= w and a in areas}) for k in rows["key"]], dtype=int)


def heard(rec: dict) -> list[tuple[float, str, str]]:
    """A round record's footsteps as (t, area, the player heard): extract.py names the one each count adds."""
    return [(float(x["t"]), x["variant"].split(" @ ")[0], ((x.get("evidence") or {}).get("made_by") or [""])[0])
            for x in rec["indicators"] if x["id"] == "steps"]


def _group(groups: dict[str, str], area: str) -> str | None:
    g = groups.get(area)
    return g if g in ("A", "B", "Mid") else None


def _places(what: str, area: str, groups: dict[str, str]) -> list[str]:
    g = _group(groups, area)
    return [f"{what} @ {area}"] + ([f"{what} @ {g}"] if g else [])


def keys(x: dict, groups: dict[str, str]) -> list[str]:
    """The signs one occurrence of extract.py gives (module doc); none for an id outside the vocabulary."""
    i, parts = x["id"], x["variant"].split(" @ ")
    if i == "nade":
        kind, area = NADE_KIND.get(parts[0], parts[0]), parts[1]
        g = _group(groups, area)
        return [f"nade:{ANY}", f"nade:{kind}", f"nade:{kind} @ {area}"] + \
            ([f"nade:{ANY} @ {g}", f"nade:{kind} @ {g}"] if g else [])
    if i == "seen":
        area = parts[1]
        g = _group(groups, area)
        return [f"seen:{ANY}", f"seen:{area}"] + ([f"seen:{g}"] if g else [])
    if i == "steps":
        area, count = parts[0], int(parts[1].rstrip("+"))
        g = _group(groups, area)
        if count == 1:
            return [f"steps:{ANY}", f"steps:{area}"] + ([f"steps:{g}"] if g else [])
        return [f"steps:{area} @ {count}+"]
    if i == "runners":
        return [f"runners:{ANY}", f"runners:{parts[0]}"]
    if i == "contact":
        area = parts[0]
        g = _group(groups, area)
        return [f"fight:{ANY}", f"fight:{area}"] + ([f"fight:{g}"] if g else [])
    if i == "C1":
        return [f"fight:{ANY}"] + ([f"fight:{parts[0]}"] if parts[0] in ("A", "B", "Mid") else [])
    if i == "first_kill":
        side, g = (x.get("evidence") or {}).get("victim_side"), _group(groups, parts[1]) if len(parts) > 1 else None
        if side not in _SIDES:
            return [f"kill:{ANY}"]
        return [f"kill:{ANY}", f"kill:{side}"] + ([f"kill:{side} @ {g}"] if g else [])
    return []


def first(rec: dict, groups: dict[str, str], landed: bool = False) -> dict[str, float]:
    """A round record of extract.py -> {sign: the first time the reader's side perceived it}."""
    out: dict[str, float] = {}
    for x in rec["indicators"]:
        t = float(x["t"])
        if landed and x["id"] == "nade":
            t = float((x.get("evidence") or {}).get("t_land", t))
        for k in keys(x, groups):
            if t < out.get(k, np.inf):
                out[k] = t
    return out


def load(demos: list[Path], roster: set[str], side: str) -> Signs:
    """The scouted team's rounds on `side` and the field's (each demo's other team on the same side), from the
    per-demo caches of extract.py."""
    demos = [Path(d) for d in demos]
    theirs = opponents(demos, roster)
    recs: dict[str, dict[str, dict]] = {"team": {}, "field": {}}
    map_name = ""
    for d in demos:
        for who, ids in (("team", roster), ("field", set(theirs[d.stem]))):
            got = demo_indicators(d, set(ids))
            map_name = got["map"]
            recs[who] |= {r["key"]: r for r in got[side]}
    groups = area_groups(map_name)
    read = {(who, landed): {k: first(r, groups, landed) for k, r in recs[who].items()}
            for who in recs for landed in (False, True)}
    return Signs(side, map_name, groups, read[("team", False)], read[("field", False)], read[("team", True)],
                 read[("field", True)], {who: {k: heard(r) for k, r in recs[who].items()} for who in recs})


def open_at(rows: pd.DataFrame, w: float) -> np.ndarray:
    """The frame's rounds still open at W: no T hit, or one FINDINGS_MIN_LEAD_SEC or more after W; and fewer than
    FINDINGS_OPEN_KILLS deaths by W (frame's `death_ts`), so no side is down to its last player (a 1 v N needs four
    deaths): a round already decided by the kills says nothing about a plan."""
    hit = rows["hit_t"].to_numpy(float)
    dead = np.array([sum(t <= w for t in ts) for ts in rows["death_ts"]], dtype=int)
    return (np.isnan(hit) | (hit >= w + config.FINDINGS_MIN_LEAD_SEC)) & (dead < config.FINDINGS_OPEN_KILLS)


def has(firsts: dict[str, dict[str, float]], rows: pd.DataFrame, sign: str, w: float) -> np.ndarray:
    """Per frame row: the reader's side has perceived `sign` by W (a round without a record: nothing perceived)."""
    return np.array([firsts.get(k, {}).get(sign, np.inf) <= w for k in rows["key"]], dtype=bool)


def vocabulary(*firsts: dict[str, dict[str, float]]) -> list[str]:
    """Every sign that occurs in the rounds given, sorted."""
    return sorted({s for f in firsts for r in f.values() for s in r})


def parent(sign: str) -> str | None:
    """The sign one step more general (module doc's order), None at the top: an area's under its kind's "any"."""
    kind, what = sign.split(":", 1)
    parts = what.split(" @ ")
    if what == ANY:
        return None
    if kind == "nade" and len(parts) == 2:
        return f"nade:{parts[0]}" if parts[0] != ANY else f"nade:{ANY}"
    if kind == "steps" and len(parts) == 2:
        return f"steps:{parts[0]}" if parts[1] == "2+" else f"steps:{parts[0]} @ 2+"
    if kind == "kill" and len(parts) == 2:
        return f"kill:{parts[0]}"
    return f"{kind}:{ANY}"


def related(a: str, b: str) -> bool:
    """The same sign, or one a more general form of the other (`parent`'s chain), "any" apart: every sign of a kind
    hangs under it."""
    def chain(x: str) -> set[str]:
        out = {x}
        while (x := parent(x)) is not None and not x.endswith(f":{ANY}"):
            out.add(x)
        return out
    return a in chain(b) or b in chain(a)


def _place(place: str | None) -> str:
    if not place:
        return ""
    return " in Mid" if place == "Mid" else f" on the {place} side" if place in ("A", "B") else f" {where(place)}"


def words(sign: str, absent: bool, side: str, team: str | None = None) -> str:
    """A sign by a checkpoint as a clause that follows "if": "no FUT flash has popped in Mid", "a FUT CT has been
    seen at Donut". `side` the scouted side, `team` its name (else "their")."""
    kind, what = sign.split(":", 1)
    parts = what.split(" @ ")
    own = f"{team} " if team else "their "
    if kind == "nade":
        noun, verb = _NADE_WORDS.get(parts[0], parts[0]), "popped" if parts[0] == "flash" else "landed"
        place = _place(parts[1] if len(parts) > 1 else None)
        return f"{'no' if absent else 'a'} {own}{noun} has {verb}{place}"
    if kind == "kill":
        if what == ANY:
            return "nobody has died" if absent else "somebody has died"
        place = _place(parts[1] if len(parts) > 1 else None)
        return f"the first kill is not on a {parts[0]}{place}" if absent else f"the first to die is a {parts[0]}{place}"
    place = _place(None if parts[0] == ANY else parts[0])
    if kind == "seen":
        return f"{'no' if absent else 'a'} {own}{side} has been seen{place}"
    if kind == "steps":
        n = {"2+": "two", "3+": "three"}.get(parts[1]) if len(parts) > 1 else None
        if n is None:
            return f"{'no ' if absent else ''}{own}footsteps have been heard{place}"
        return f"{'fewer than ' + n if absent else n + ' or more'} of them have been heard{place}"
    if kind == "runners":
        return f"{'no group' if absent else 'a group'} of them has been heard running{place}"
    return f"there has been {'no' if absent else 'a'} fight{place}"


def place(sign: str) -> str | None:
    """Where a sign is: its area or group ("nade:flash @ Mid" -> Mid, "steps:Middle @ 2+" -> Middle), None for "any"
    or a kill / grenade with no place."""
    kind, what = sign.split(":", 1)
    parts = what.split(" @ ")
    if kind in ("nade", "kill"):
        return parts[1] if len(parts) > 1 else None
    return None if parts[0] == ANY else parts[0]


def on_ground(sign: str, group: str, groups: dict[str, str]) -> bool:
    """The sign is in `group` (an area of it, or the group itself): a read of that group's state from it watches the
    state itself ("two heard in Middle -> two hold Mid")."""
    p = place(sign)
    return p is not None and (p == group or groups.get(p) == group)


def absence_ok(sign: str) -> bool:
    """An absence counts only for a sign the reader cannot miss (FINDINGS_ABSENCE_SIGNS: the kill feed, his own
    side's fights). No steps, sighting or grenade by W says as much about where the reader stood as about the other
    side, and the fog marks every grenade known when it lands, so "no flash" is not something the reader perceived."""
    return sign.split(":", 1)[0] in config.FINDINGS_ABSENCE_SIGNS


def columns(firsts: dict[str, dict[str, float]], rows: pd.DataFrame, w: float, signs: list[str]
            ) -> dict[tuple[str, bool], np.ndarray]:
    """(sign, absent) -> per row of `rows`, the sign by W (absent: not by W, only where `absence_ok`), for every
    sign of `signs`."""
    out = {}
    for s in signs:
        x = has(firsts, rows, s, w)
        out[(s, False)] = x
        if absence_ok(s):
            out[(s, True)] = ~x
    return out
