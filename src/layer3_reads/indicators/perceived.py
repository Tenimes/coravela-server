"""What the other team perceives of the scouted side in one round (designs/indicators_design.md, families B and C),
read from layer 2's RoundView (src/layer2_round/triggers/view.py): sightings by living enemies only (AGENTS 1.9),
sounds heard by a living enemy (TRIGGER_SOUND_MODEL), grenades at the moment the enemy first knows of them (the fog's
`known`, TRIGGER_GRENADE_TIME), the kill feed. Places are the formation areas (formation.area_names). Nothing here
reads a position nobody of the other side saw or heard: a footstep gives its area and that someone made it, never
who (sounds carry no name); a name comes only from a sighting or the kill feed.

The evidence also says what the round reviewer highlights (src/report/highlights.py): who saw or heard, who was seen,
the grenade (kind, thrown, landed), the killer and his victim. `made_by` (who made a sound) is the replay's truth for
that highlight only: no sign, variant or tree node reads it, so a sound still names nobody in the search.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from src import config
from src.layer2_round.triggers.contact import duels
from src.layer2_round.triggers.model import Sound
from src.layer2_round.triggers.view import RoundView, windows
from src.layer3_reads.indicators.model import Indicator, first_each, other, time_bin

FIREARMS = ("rifle", "smg", "sniper", "shotgun", "mg", "pistol")
SIGHT_TRIGGERS = ("I1", "I2", "CT4")      # layer-2 triggers naming the player seen, not who saw him
SOUND_TRIGGERS = {"S1": "step", "S2": "step", "S3": "shot"}   # ... the player heard, not who heard him


def weapon_class(name: str | None) -> str | None:
    """"AWP" for the AWP, else the WEAPON_KIND of a firearm (rifle, smg, sniper, shotgun, mg, pistol); None otherwise."""
    if not name:
        return None
    short = config.WEAPON_SHORT.get(name, name)
    if short == "AWP":
        return "AWP"
    kind = config.WEAPON_KIND.get(short)
    return kind if kind in FIREARMS else None


class Perceived:
    """One round as the other side perceives the scouted `side`."""

    def __init__(self, v: RoundView, side: str, area_of: dict[str, str], names: dict[str, str],
                 spotters: dict[str, list[tuple[float, float, list[str]]]]):
        self.v, self.side, self.by = v, side, other(side)
        self.area_of, self.names, self.spotters = area_of, names, spotters

    def name(self, p: str | None) -> str:
        return self.names.get(p or "", p or "?")

    def area(self, region: str | None) -> str | None:
        return self.area_of.get(region) if region else None

    def ind(self, ind_id: str, variant: str, t: float, evidence: dict) -> Indicator:
        return Indicator(ind_id, variant, float(t), self.by, evidence)

    # ── perception ───────────────────────────────────────────────────────────

    def sightings(self) -> list[tuple[float, float, str, str | None, list[str]]]:
        """(t0, t1, player, area at t0, the living enemies who saw him) each time a scouted player came into sight."""
        out = []
        for t0, t1, p in self.v.sightings(self.side):
            who = sorted({self.name(s) for a, b, ss in self.spotters.get(p, []) if a <= t0 + config.TRIGGER_SIGHT_GAP_SEC
                          and b >= t0 for s in ss})
            out.append((t0, t1, p, self.area(self.v.region(p, t0)), who))
        return out

    def ears(self, s: Sound) -> list[str]:
        """The living enemies within the sound's reach (its player_sound radius; a shot CONTROL_SHOT_HEAR_U)."""
        radius = s.radius if s.radius is not None else config.CONTROL_SHOT_HEAR_U
        src = np.asarray(s.xyz, dtype=float)
        out = []
        for p in self.v.living(self.by, s.t):
            e = self.v.pos(p, s.t)
            if e is not None and float(np.linalg.norm(e - src)) <= radius:
                out.append(self.name(p))
        return sorted(out)

    def heard(self, kind: str) -> list[tuple[Sound, str | None, list[str]]]:
        """(sound, its area, who heard it) of every `kind` sound ("step" / "shot") of the side a living enemy heard."""
        out = []
        for s in sorted(self.v.x.sounds, key=lambda s: s.t):
            if s.kind == kind and self.v.sides.get(s.player) == self.side and self.v.heard(s):
                out.append((s, self.area(s.region), self.ears(s)))
        return out

    # ── the indicators ───────────────────────────────────────────────────────

    def all(self, pistol_round: bool = False) -> list[Indicator]:
        sights, steps = self.sightings(), self.heard("step")
        guns = self.weapons(sights)
        out = self.seen(sights) + guns + self.nades() + self.footsteps(steps) + self.pace(steps)
        return first_each(out + self.contact() + ([] if pistol_round else self.shown(guns)))

    def shown(self, guns: list[Indicator]) -> list[Indicator]:
        """The buy the other side sees by the round's first duel (at its time): only pistols shown ("only pistols",
        an eco) or a rifle or the AWP shown ("a rifle"). Outside pistol rounds (the caller says)."""
        d = duels(self.v)
        if not d:
            return []
        t = float(d[0][0])
        kinds = {g.variant for g in guns if g.t <= t}
        how = {"first duel": round(t, 2), "weapons": sorted(kinds), "attacker": self.name(d[0][1]),
               "victim": self.name(d[0][2])}
        if kinds == {"pistol"}:
            return [self.ind("shown", "only pistols", t, how)]
        return [self.ind("shown", "a rifle", t, how)] if kinds & {"rifle", "AWP"} else []

    def seen(self, sights) -> list[Indicator]:
        """A named player seen in an area (each sighting's start)."""
        return [self.ind("seen", f"{self.name(p)} @ {a}", t0, {"seen_by": who, "player": self.name(p)})
                for t0, _, p, a, who in sights if a]

    def weapons(self, sights) -> list[Indicator]:
        """Each weapon class the enemy learns of: a sighting with it in hand, its shot heard, a kill with it."""
        out = []
        for t0, t1, p, _, who in sights:
            lane = self.v.lane(p)
            held = lane.weapon.get(p) if lane is not None else None
            if held is None:
                continue
            for i in range(lane.sample(t0), lane.sample(t1) + 1):
                c = weapon_class(held[i])
                if c:
                    out.append(self.ind("weapon", c, max(t0, float(lane.times[i])),
                                        {"how": "seen", "player": self.name(p), "seen_by": who}))
                    break
        for s, _, ears in self.heard("shot"):
            c = weapon_class(s.weapon)
            if c:
                out.append(self.ind("weapon", c, s.t, {"how": "shot heard", "player": None, "heard_by": ears,
                                                       "made_by": [self.name(s.player)]}))
        for k in self.v.x.kills:
            c = weapon_class(k.weapon) if k.killer_side == self.side else None
            if c:
                out.append(self.ind("weapon", c, k.t, {"how": "kill feed", "player": self.name(k.killer),
                                                       "victim": self.name(k.victim)}))
        return out

    def nades(self) -> list[Indicator]:
        """Each grenade of the side by type, where it went off and when the enemy first knew of it (10 s bins)."""
        out = []
        for n in self.v.x.nades:
            a = self.area(n.region)
            if n.side == self.side and a:
                out.append(self.ind("nade", f"{n.kind} @ {a} @ {time_bin(n.t_known, config.INDICATOR_TIME_BIN_SEC)}",
                                    n.t_known, {"how": n.how, "thrower": self.name(n.thrower), "kind": n.kind,
                                                "t_throw": round(n.t_throw, 3), "t_land": round(n.t_land, 3)}))
        return out

    def footsteps(self, steps) -> list[Indicator]:
        """Per area: footsteps of 1, 2, ... STEPS_MAX+ different players heard there since freeze end, and
        TRIGGER_RUNNERS_MIN different players heard there within TRIGGER_RUNNERS_SEC (runners)."""
        out, who, by_area = [], {}, {}
        top = config.INDICATOR_STEPS_MAX
        for s, a, ears in steps:
            if not a:
                continue
            seen = who.setdefault(a, set())
            if s.player not in seen and len(seen) < top:
                seen.add(s.player)
                c = len(seen)
                out.append(self.ind("steps", f"{a} @ {c}{'+' if c == top else ''}", s.t,
                                    {"heard_by": ears, "made_by": [self.name(s.player)]}))
            by_area.setdefault(a, []).append((s.t, s.player, ears))
        for a, ev in by_area.items():
            bursts = windows([(t, p) for t, p, _ in ev], config.TRIGGER_RUNNERS_MIN, config.TRIGGER_RUNNERS_SEC)
            for t, members in bursts[:1]:
                made = {p for _, p in members}
                ears = sorted({e for t1, p, es in ev if p in made and members[0][0] <= t1 <= t for e in es})
                out.append(self.ind("runners", a, t, {"players": len(made), "heard_by": ears,
                                                      "made_by": sorted(self.name(p) for p in made)}))
        return out

    def witnesses(self, items: list[Indicator]) -> list[Indicator]:
        """The layer-2 triggers' sightings (SIGHT_TRIGGERS) and sounds (SOUND_TRIGGERS) with who saw or heard them,
        for the reviewer's highlight: a sighting from its start within TRIGGER_PAIR_SEEN_SEC before the trigger, a
        sound within TRIGGER_RUNNERS_SEC before it (S1) or at it. Evidence only: nothing searches these names."""
        out = []
        for x in items:
            ev = x.evidence
            who = {ev["player"]} if isinstance(ev.get("player"), str) else {p for p in ev.get("players") or []
                                                                             if isinstance(p, str)}
            if not who or "seen_by" in ev or "heard_by" in ev or x.id not in SIGHT_TRIGGERS + tuple(SOUND_TRIGGERS):
                out.append(x)
                continue
            if x.id in SIGHT_TRIGGERS:
                lo = x.t - config.TRIGGER_PAIR_SEEN_SEC
                got = {e for t0, _, p, _, ws in self.sightings() if self.name(p) in who
                       and lo - 1e-3 <= t0 <= x.t + 1e-3 for e in ws}
                out.append(replace(x, evidence=ev | {"seen_by": sorted(got)}))
                continue
            lo = x.t - (config.TRIGGER_RUNNERS_SEC if x.id == "S1" else 0.0)
            got = {e for s, _, es in self.heard(SOUND_TRIGGERS[x.id]) if self.name(s.player) in who
                   and lo - 1e-3 <= s.t <= x.t + 1e-3 for e in es}
            out.append(replace(x, evidence=ev | {"heard_by": sorted(got)}))
        return out

    def pace(self, steps) -> list[Indicator]:
        """The first footstep heard (10 s bins); none heard yet at each INDICATOR_QUIET_SEC (the round still on)."""
        out = []
        if steps:
            s, a, ears = steps[0]
            out.append(self.ind("first_step", time_bin(s.t, config.INDICATOR_TIME_BIN_SEC), s.t,
                                {"area": a, "heard_by": ears, "made_by": [self.name(s.player)]}))
        first = steps[0][0].t if steps else float("inf")
        for q in config.INDICATOR_QUIET_SEC:
            if first > q and self.v.end > q:
                out.append(self.ind("quiet", f"{q:g} s", q, {}))
        return out

    def contact(self) -> list[Indicator]:
        """The round's first duel (firearm damage either way: the victim's area, 10 s bins) and its first kill (who
        died where): both sides know both."""
        out = []
        d = duels(self.v)
        if d:
            t, attacker, victim, _ = d[0]
            a = self.area(self.v.region(victim, t))
            if a:
                out.append(Indicator("contact", f"{a} @ {time_bin(t, config.INDICATOR_TIME_BIN_SEC)}", t, "both",
                                     {"attacker": self.name(attacker), "victim": self.name(victim)}))
        kills = sorted(self.v.x.kills, key=lambda k: k.t)
        if kills:
            k = kills[0]
            a = self.area(self.v.region(k.victim, k.t - 1.0 / config.SAMPLE_HZ))
            if a:
                out.append(Indicator("first_kill", f"{self.name(k.victim)} @ {a}", k.t, "both",
                                     {"killer": self.name(k.killer), "victim": self.name(k.victim),
                                      "weapon": k.weapon, "victim_side": k.victim_side}))
        return out
