"""Records of the trigger layer: a Trigger (one occurrence, timed), the facts a round needs beyond TRound
(RoundExtras), and the registry of every trigger and condition of the proposal (SPECS, CONDITIONS).

Times are seconds since freeze end. Positions are game units (never radar pixels, AGENTS 1.11). A trigger's
`side` is whose action it is; `perceived_by` says who in the game can know it (R1): "CT" the defenders, "T" the
attackers, "both" (the killfeed, a fight), "own" a fact of the acting side's own (its pace, its bomb pass).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class Trigger:
    id: str                     # "U2"
    variant: str                # "B" (a group, a site, a direction); "" when the trigger has none
    t: float                    # seconds since freeze end
    side: str                   # "T" / "CT": whose action
    perceived_by: str           # "CT" / "T" / "both" / "own"
    detail: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"id": self.id, "variant": self.variant, "t": round(float(self.t), 3), "side": self.side,
                "perceived_by": self.perceived_by, "detail": self.detail}


@dataclass(frozen=True)
class Spec:
    name: str
    tier: str                   # "T1" tested, "T2" shown with counts only (the proposal's verdict)
    side: str
    perceived_by: str
    circ: str                   # circularity against route-only plays: "none" / "part"
    once: bool                  # True: the first occurrence per variant only; False: every occurrence


SPECS: dict[str, Spec] = {
    "U1": Spec("Site call", "T1", "T", "CT", "none", True),
    "U2": Spec("Execute burst", "T1", "T", "CT", "none", False),
    "U3": Spec("CT blinded", "T1", "T", "CT", "none", False),
    "U4": Spec("Utility lull", "T1", "T", "CT", "part", False),
    "U5": Spec("Other-site call", "T2", "T", "CT", "none", True),
    "U6": Spec("Mid smoke (anchor)", "T2", "T", "CT", "none", True),
    "C1": Spec("First duel", "T1", "T", "both", "part", True),
    "C2": Spec("Opening kill", "T1", "T", "both", "none", True),
    "C3": Spec("T death untraded", "T1", "CT", "both", "none", False),
    "C4": Spec("Site fight", "T1", "T", "both", "part", False),
    "C5": Spec("Flash kill", "T2", "T", "CT", "none", False),
    "C6": Spec("CT AWP pick", "T2", "CT", "both", "none", False),
    "M1": Spec("Two up / two down", "T1", "T", "both", "none", True),
    "M2": Spec("AWPer dead", "T2", "CT", "both", "none", False),
    "I1": Spec("T seen", "T1", "T", "CT", "part", False),
    "I2": Spec("Two Ts seen together", "T2", "T", "CT", "part", False),
    "I3": Spec("AWP shown", "T1", "T", "CT", "none", True),
    "I4": Spec("Quiet start", "T1", "T", "CT", "part", True),
    "S1": Spec("Three runners heard", "T1", "T", "CT", "part", False),
    "S2": Spec("Footsteps before seen", "T2", "T", "CT", "part", True),
    "S3": Spec("Shots heard", "T2", "T", "CT", "part", True),
    "V1": Spec("Team slows", "T1", "T", "own", "part", False),
    "V2": Spec("The go", "T2", "T", "own", "part", False),
    "K1": Spec("0:50, side worked, no plant", "T1", "T", "CT", "part", True),
    "CT1": Spec("CT stack", "T1", "CT", "T", "none", True),
    "CT2": Spec("CT rotation", "T1", "CT", "T", "none", False),
    "CT3": Spec("CT forward", "T2", "CT", "T", "none", False),
    "CT4": Spec("T spots a CT", "T2", "CT", "T", "none", False),
    "CT5": Spec("CT utility", "T2", "CT", "T", "none", False),
    "B1": Spec("Carrier seen", "T1", "T", "CT", "part", False),
    "B2": Spec("Bomb dropped alive", "T1", "T", "own", "none", False),
    "B3": Spec("Carrier killed", "T2", "CT", "both", "none", False),
}

# round-level conditions (t = 0): id -> what its value is
CONDITIONS: dict[str, str] = {
    "E1": "T buy: pistol / eco / force / full",
    "E2": "a T has an AWP at TRIGGER_BUY_SEC",
    "E3": "T grenades at TRIGGER_BUY_SEC, band by TRIGGER_UTIL_BANDS: low / mid / high (E3n: the count)",
    "E4": "CT buy: pistol / eco / force / full",
    "E5": "a CT has an AWP at TRIGGER_BUY_SEC",
    "K2": "the first duel at or before TRIGGER_FAST_CONTACT_SEC (None: no duel)",
    "X1": "the scouted team's previous round: won / lost (None: a half's first round or a gap)",
    "X2": "the previous round's plant: A / B / none (None: no previous round)",
    "X3": "pistol round, half (1, 2; overtime 3, ...), overtime",
    "X4": "the scouted team's score before the round: ahead / level / behind (X4mp: match point us / them / both)",
    "X5": "the match's tags (config.MATCH_INFO_FILE)",
}


def spec_trigger(tid: str, variant: str, t: float, detail: dict | None = None, side: str | None = None) -> Trigger:
    """A Trigger with its perception from SPECS, and its side unless the occurrence names it (a kill, a duel)."""
    s = SPECS[tid]
    return Trigger(tid, variant, float(t), side or s.side, s.perceived_by, detail or {})


@dataclass(frozen=True)
class Nade:
    """A grenade as the side it is thrown at perceives it."""
    side: str                   # the thrower's side
    kind: str                   # smoke / molotov / flash / he / decoy
    thrower: str | None         # player id
    t_throw: float
    t_land: float
    t_known: float              # when the other side first knows of it (TRIGGER_GRENADE_TIME)
    how: str                    # "landed", "throw heard", "flew over <region>"
    region: str                 # where it went off


@dataclass(frozen=True)
class Kill:
    t: float
    killer: str | None
    victim: str
    killer_side: str | None     # "T" / "CT" / None (the world)
    victim_side: str
    weapon: str                 # display name ("AWP", "AK-47")


@dataclass(frozen=True)
class Sound:
    """A footstep or a shot: where it was made (game units, 3D) and how far the game lets it carry."""
    t: float
    player: str
    kind: str                   # "step" / "shot"
    xyz: tuple[float, float, float]
    region: str                 # where it was made
    radius: float | None        # the player_sound radius; None for a shot (CONTROL_SHOT_HEAR_U)
    weapon: str | None = None   # a shot's weapon (display name)


@dataclass
class RoundExtras:
    """What a round's triggers read beyond TRound, both sides' players by id (steamids)."""
    nades: list[Nade] = field(default_factory=list)
    kills: list[Kill] = field(default_factory=list)
    sounds: list[Sound] = field(default_factory=list)
    seen: dict[str, list[tuple[float, float]]] = field(default_factory=dict)  # player -> intervals a living enemy saw him
    kit: dict[str, tuple[str, ...]] = field(default_factory=dict)       # player -> inventory at TRIGGER_BUY_SEC
    awp: dict[str, np.ndarray] = field(default_factory=dict)           # player -> AWP in inventory, per TRound sample
    carried: list[tuple[float, float, str]] = field(default_factory=list)   # (t0, t1, carrier) the bomb carried
    prev: dict | None = None    # the previous round of the same half: {"won": bool (the scouted team), "plant": A/B/None}
    tags: tuple = ()
    team_side: str = "T"        # the scouted team's side in this round
