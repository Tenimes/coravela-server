"""The indicator records (designs/indicators_design.md): one occurrence of something the OTHER team can perceive,
timed in seconds since freeze end (before the round: -1).

`perceived_by` is "public" (the scoreboard, the round history, a timeout: both teams and the casters know it) or the
side that perceives it ("CT" when the Ts are scouted, "T" when the CTs are). `evidence` says how: who saw, who heard,
the kill feed."""
from __future__ import annotations

from dataclasses import dataclass, field

PRE_ROUND_T = -1.0          # the time of an indicator known before the round starts

FAMILIES = {"before": "Before the round (scoreboard)", "history": "Their earlier rounds",
            "visible": "Seen: players, weapons, buy, grenades", "heard": "Heard: footsteps and shots",
            "fights": "Fights and kills"}
# the layer-2 triggers by what the other side notices (a trigger id's family)
TRIGGER_FAMILIES = {"U": "visible", "I": "visible", "B": "visible", "S": "heard", "C": "fights", "M": "fights",
                    "K": "fights", "CT4": "visible", "CT5": "visible"}

# id -> (family, short name); the layer-2 triggers keep their own ids (src/layer2_round/triggers/model.py SPECS)
SPECS: dict[str, tuple[str, str]] = {
    "round": ("before", "Round of the half"),
    "score": ("before", "Score"),
    "streak": ("before", "Streak"),
    "match_point": ("before", "Match point"),
    "opponent": ("before", "Opponent"),
    "timeout": ("before", "Timeout before the round"),
    "prev_outcome": ("before", "Previous round won or lost"),
    "prev_result": ("before", "Previous round"),
    "prev_site": ("before", "Previous round's site"),
    "prev_type": ("history", "Previous round's formation type"),
    "prev_family": ("history", "Previous round's family"),
    "prev_plant": ("history", "Previous round's plant"),
    "prev2_type": ("history", "Formation type two rounds before"),
    "prev2_family": ("history", "Family two rounds before"),
    "prev2_plant": ("history", "Plant two rounds before"),
    "family_repeat": ("history", "Family repeated last round"),
    "plant_repeat": ("history", "Plant site repeated last round"),
    "family_gap": ("history", "Rounds since a family"),
    "type_gap": ("history", "Rounds since a formation type"),
    "prev_family_result": ("history", "Previous round's family and result"),
    "prev_type_result": ("history", "Previous round's setup and result"),
    "prev_fight": ("before", "Previous round's fight"),
    "prev_pace": ("history", "Previous round's setup speed"),
    "pace": ("visible", "Not set up early"),
    "prev_eco": ("before", "Previous round lost to an eco"),
    "prev_saved": ("before", "Alive at the previous round's end"),
    "prev_first_death": ("before", "Previous round's first death, by name"),
    "loss_level": ("before", "Loss bonus level"),
    "weapon": ("visible", "Weapon shown"),
    "shown": ("visible", "Buy shown by the first fight"),
    "nade": ("visible", "Grenade perceived"),
    "seen": ("visible", "Player seen"),
    "seen_p": ("visible", "Player seen, by name"),
    "weapon_p": ("visible", "Weapon shown, by player"),
    "steps": ("heard", "Footsteps heard"),
    "runners": ("heard", "Runners heard"),
    "first_step": ("heard", "First footstep heard"),
    "quiet": ("heard", "No footstep heard yet"),
    "contact": ("fights", "First contact"),
    "first_kill": ("fights", "First kill"),
    "first_death": ("fights", "First death, by name"),
    "first_kill_by": ("fights", "First kill, by the killer's name"),
    "absent": ("visible", "Did NOT happen by a time"),     # the catalogue gives it the family of the sign it negates
}

# layer-2 triggers that rest on true positions or on what the kill feed does not show: never indicators
NOT_PERCEIVED = frozenset({"CT1", "CT2", "CT3", "M2", "B3"})


@dataclass
class Indicator:
    id: str
    variant: str
    t: float
    perceived_by: str
    evidence: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.id}:{self.variant}"

    def as_dict(self) -> dict:
        return {"id": self.id, "variant": self.variant, "t": round(float(self.t), 3), "perceived_by": self.perceived_by,
                "evidence": self.evidence}


def family(ind_id: str) -> str:
    """The sign's family (FAMILIES): its SPECS entry, a trigger's by its id (TRIGGER_FAMILIES)."""
    if ind_id in SPECS:
        return SPECS[ind_id][0]
    return TRIGGER_FAMILIES.get(ind_id, TRIGGER_FAMILIES.get(ind_id.rstrip("0123456789"), "fights"))


def other(side: str) -> str:
    return "CT" if side == "T" else "T"


def first_each(items: list[Indicator]) -> list[Indicator]:
    """The first occurrence of each id and variant, by time."""
    out: dict[str, Indicator] = {}
    for x in sorted(items, key=lambda x: x.t):
        out.setdefault(x.key, x)
    return list(out.values())


def time_bin(t: float, size: float) -> str:
    lo = int(max(t, 0.0) // size * size)
    return f"{lo}-{lo + int(size)} s"
