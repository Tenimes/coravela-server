"""Situation search's words for a matched round (designs/analyst_design.md section 4): who the round was against, and
what happened next from the matched moment, read from the team's facts (results/general/facts.json).

    facts(team_id)              the team's query.Facts, cached per file version (None when not computed)
    Digest(facts)               per round key: the rounds row's columns the search prints, its kills and plant in order
    Digest.next(key, t, us)     what followed t: the first kill after it, the hit, the plant, the result, seen
                                from the searched team (`us`: True for the facts' own team, False for its opponents);
                                every time as seconds after t ("hit B 18 s later"), so no clock is printed; `next`
                                the short line of it a coach reads
    Digest.buys(key, us)        (the searched team's buy, its opponent's), the facts' classes (None unknown)
    Digest.pistolish(key)       a pistol round or a post-pistol round (similar_filter.py)"""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass

from src.app import workspace
from src.app.chat import query

_LOCK = threading.Lock()
_FACTS: dict[str, tuple[int, query.Facts, "Digest"]] = {}
ROUND_COLS = ("opponent", "side", "won", "plant", "plant_t", "hit_site", "hit_t", "opp_hit_t", "end_reason", "end_t",
              "buy", "opp_buy", "pistol", "half_round", "post_pistol")
EVENT_COLS = ("key", "t", "kind", "team", "player", "other_player", "other_area", "area", "detail")


def facts(team_id: str) -> tuple[query.Facts, "Digest"] | tuple[None, None]:
    """The team's Facts and Digest, cached per file version; (None, None) when the facts are not computed."""
    path = workspace.result_path(team_id, workspace.GENERAL, "facts")
    if not path.exists():
        return None, None
    mtime = path.stat().st_mtime_ns
    with _LOCK:
        hit = _FACTS.get(str(path))
        if hit and hit[0] == mtime:
            return hit[1], hit[2]
    f = query.Facts(query.load(path))
    d = Digest(f)
    with _LOCK:
        _FACTS[str(path)] = (mtime, f, d)
    return f, d


@dataclass
class Event:
    t: float
    kind: str
    team: str
    player: str | None
    other_player: str | None
    area: str | None


class Digest:
    """The facts' rounds and their kills and plants, by key (module doc)."""

    def __init__(self, f: query.Facts) -> None:
        self.team = f.team or "them"
        self.index = f.index
        cols = f.data["tables"]["rounds"]["columns"]
        self.rounds = {k: {c: cols[c][i] for c in ROUND_COLS if c in cols} for i, k in enumerate(cols["key"])}
        ev = f.data["tables"]["events"]["columns"]
        self.events: dict[str, list[Event]] = {}
        for i, k in enumerate(ev["key"]):
            kind = ev["kind"][i]
            if kind in ("kill", "plant"):
                area = ev["other_area"][i] if kind == "kill" else ev["area"][i]
                self.events.setdefault(k, []).append(Event(float(ev["t"][i]), kind, ev["team"][i], ev["player"][i],
                                                           ev["other_player"][i], area))
        for v in self.events.values():
            v.sort(key=lambda e: e.t)

    def label(self, key: str) -> str:
        return (self.index.get(key) or {}).get("label", key)

    def opponent(self, key: str) -> str | None:
        return self.rounds.get(key, {}).get("opponent")

    def name(self, key: str, team: str) -> str:
        """A facts team ("us" / "them") as a name: the facts' own team, or the round's opponent."""
        return self.team if team == "us" else (self.opponent(key) or "their opponent")

    def plant_t(self, key: str) -> float | None:
        v = self.rounds.get(key, {}).get("plant_t")
        return None if v is None else float(v)

    def buys(self, key: str, us: bool) -> tuple[str | None, str | None]:
        r = self.rounds.get(key, {})
        return (r.get("buy"), r.get("opp_buy")) if us else (r.get("opp_buy"), r.get("buy"))

    def pistolish(self, key: str) -> bool:
        """A pistol round, or a half's second round for both teams (the pistol winner's post-pistol buy, the loser's
        eco against it) or one the facts mark post_pistol (that column when the facts have it)."""
        r = self.rounds.get(key, {})
        return bool(r.get("pistol")) or r.get("half_round") == 2 or bool(r.get("post_pistol"))

    def hit_t(self, key: str) -> float | None:
        """When the round's T side started its hit (the facts' hit_t on the scouted team's T rounds, else opp_hit_t)."""
        r = self.rounds.get(key, {})
        v = r.get("hit_t") if r.get("side") == "T" else r.get("opp_hit_t")
        return None if v is None else float(v)

    def next(self, key: str, t: float, us: bool) -> dict:
        """{first_kill, hit_site, plant, won, next}: what followed t in the round, `won` for the searched team, every
        time as seconds after t. `next` is one short line for the coach, in time order: who died first and where, the
        hit, the plant ("FUT's xfl0ud died first in Middle at once; hit B 44 s later; planted 49 s later"); the
        result is `won`'s, and who killed him `first_kill`'s."""
        r = self.rounds.get(key, {})
        plant_t, hit_t = self.plant_t(key), self.hit_t(key)
        kill = next((e for e in self.events.get(key, []) if e.kind == "kill" and e.t >= t), None)
        first = None
        if kill is not None:
            first = (f"{kill.player} ({self.name(key, kill.team)}) killed {kill.other_player}"
                     f"{f' in {kill.area}' if kill.area else ''}, {_later(kill.t - t)}")
        won = r.get("won")
        won = None if won is None else bool(won) == us
        plant = None
        if r.get("plant"):
            plant = (f"{r['plant']}, {_later(plant_t - t)}" if plant_t is not None and plant_t >= t
                     else f"{r['plant']}, already down")
        return {"first_kill": first, "hit_site": r.get("hit_site"), "plant": plant, "won": won,
                "next": self._line(key, t, kill, hit_t, plant_t)}

    def _line(self, key: str, t: float, kill: Event | None, hit_t: float | None, plant_t: float | None) -> str:
        """`next`'s short line: the first death, the hit and the plant after t in time order (one already under way
        or down first), each missing one said in two words."""
        r = self.rounds.get(key, {})
        site, planted = r.get("hit_site"), r.get("plant")
        parts: list[tuple[float, str]] = []
        if kill is not None:
            victim = "us" if kill.team == "them" else "them"     # the victim's team is the killer's other one
            where = f" in {kill.area}" if kill.area else ""
            parts.append((kill.t, f"{self.name(key, victim)}'s {kill.other_player or 'player'} died first{where} "
                                  f"{_later(kill.t - t)}"))
        if site:
            parts.append((-1.0, f"hit {site} under way") if hit_t is not None and hit_t < t
                         else (hit_t if hit_t is not None else math.inf, f"hit {site}"
                               + (f" {_later(hit_t - t)}" if hit_t is not None else "")))
        if planted:
            at = "" if planted == site else f" {planted}"
            parts.append((-1.0, f"bomb{at} already down") if plant_t is None or plant_t < t
                         else (plant_t, f"planted{at} {_later(plant_t - t)}"))
        parts.sort(key=lambda p: p[0])
        missing = [w for w, have in (("no hit", site), ("no plant", planted)) if not have]
        return "; ".join([p[1] for p in parts] + missing) or "nothing after it"


def _later(sec: float) -> str:
    """Seconds after the matched moment in words: "18 s later", "at once" under a second."""
    return "at once" if sec < 1.0 else f"{sec:.0f} s later"
