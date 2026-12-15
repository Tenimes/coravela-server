"""The shared types of play matching (designs/play_match_design.md, section 1). Times are seconds since freeze end."""
from __future__ import annotations

from dataclasses import dataclass, field

DEAD = ""                    # a path's region once the player is dead


@dataclass
class Path:
    player: str                              # steamid
    name: str
    regions: list[str]                       # region every 1 / PLAYMATCH_HZ s from the play's t0; "" once dead
    steps: list[tuple[str, float]] = field(default_factory=list)   # collapsed: (region, entered at t)


@dataclass
class Util:
    kind: str                                # smoke / molotov / flash / he / decoy
    thrower: str                             # steamid ("" when unknown)
    t: float                                 # landed at
    land_region: str


@dataclass
class Play:
    """One side's round, or one phase of it (v4, segment.phases): the whole round from freeze end (t0 = 0) to its
    end (t1) as described; its pre-plant part (0 to the plant) or its post-plant part (the plant to the end) as
    matched. Paths and utility are on the play's own clock (sample k is t0 + k / PLAYMATCH_HZ)."""
    key: str                                 # "<demo stem>:<round>", the viewer's r= value
    side: str                                # "T" | "CT"
    team: str                                # "team" | "field" (comparison only, never a filter)
    t0: float
    t1: float
    buy: str                                 # pistol / eco / force / full (reported, never scored)
    paths: list[Path]
    utility: list[Util]                      # reported, never scored
    won: bool | None = None                  # the round's result for this side
    round_plant: str | None = None           # the site letter the round was planted at
    plant_t: float | None = None             # when (s since freeze end)
    phase: str = "round"                     # "round" (as described), "pre" / "post" (the plant splits it)
