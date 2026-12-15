"""Data the tactics engine reads: one team's T half of one round, as raw facts.

The adapter (src/layer2_round/demo_rounds.py) builds these from a DemoBundle; the test simulator builds them
directly. The engine never touches pandas or demo files. Everything threshold-dependent (who counts
as present, contact windows, need, ...) is computed later from config, so editing a TACTICS_* value
never needs a rebuild.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

ROUND_TYPES = ("pistol", "eco", "force", "full")   # TRound.round_type_t / round_type_ct values
BOUGHT = ("full", "force")      # an eco or a pistol is lost or won on money, not on who died


@dataclass(frozen=True)
class Grenade:
    kind: str                       # smoke / molotov / flash / he / decoy (src/events/utility.py names)
    thrower: str | None             # player id; None when the throw could not be attributed
    throw_t: float                  # seconds since freeze end
    throw_xy: tuple[float, float]   # game units (meaningless when throw_known is False)
    land_t: float
    land_xy: tuple[float, float]
    throw_known: bool = True        # False: no throw tick or spot was found
    t_end: float | None = None      # when the smoke / fire ended (None: use GAME_LIFE_SEC)
    throw_z: float | None = None    # heights (game units): on stacked floors (Nuke's A over B) the spot alone is not
    land_z: float | None = None     # the place; TacticalMap.land_region / throw_region read them


@dataclass(frozen=True)
class Death:
    player: str
    t: float
    region: str


@dataclass(frozen=True)
class Contact:
    """A firefight record with one of the team's players: damage dealt or taken, a kill or a death.
    `region` is where OUR player stood at that moment (event records carry no positions)."""
    t: float
    player: str
    region: str
    kind: str                       # "hurt_dealt", "hurt_taken", "kill", "death"
    firearm: bool                   # False: grenade, fire or world damage (not a duel)
    other: str | None = None        # the enemy (or the killer, for a death)
    damage: float = 0.0


@dataclass(frozen=True)
class Blind:
    """An enemy blinded by one of our flashes (player_blind, src/events/blind.py)."""
    t: float                        # the flash's detonation (the event's tick)
    thrower: str                    # our player
    victim: str                     # the enemy
    dur: float                      # seconds of blindness


@dataclass(frozen=True)
class Shot:
    t: float
    player: str
    region: str


@dataclass
class TRound:
    """Samples at config.TACTICS_SAMPLE_HZ. Per player, arrays of length n:
    regions (names), alive, present (connected, with a position), pos (n, 3) game units,
    navd {site: travel distance to the site}, speed (XY, u/s), walking (shift-walk), weapon (short name)."""
    key: str
    players: list[str]
    times: np.ndarray
    regions: dict[str, np.ndarray]
    alive: dict[str, np.ndarray]
    grenades: list[Grenade] = field(default_factory=list)
    deaths: list[Death] = field(default_factory=list)
    plant: tuple[float, str | None] | None = None   # (seconds, site letter or None if unknown)
    end_t: float = 0.0
    won: bool | None = None                          # T side won the round; None if unknown
    present: dict[str, np.ndarray] = field(default_factory=dict)
    pos: dict[str, np.ndarray] = field(default_factory=dict)
    navd: dict[str, dict[str, np.ndarray]] = field(default_factory=dict)   # player -> site -> (n,)
    speed: dict[str, np.ndarray] = field(default_factory=dict)
    walking: dict[str, np.ndarray] = field(default_factory=dict)
    weapon: dict[str, np.ndarray] = field(default_factory=dict)
    macro: dict[str, np.ndarray] = field(default_factory=dict)   # player -> layer 1 macrostate per sample (empty: not run)
    micro: dict[str, np.ndarray] = field(default_factory=dict)   # player -> layer 1 microstate per sample
    contacts: list[Contact] = field(default_factory=list)
    shots: list[Shot] = field(default_factory=list)
    blinds: list[Blind] = field(default_factory=list)  # enemies our flashes blinded, by time
    sees: dict[str, list[tuple[float, float]]] = field(default_factory=dict)   # player -> intervals he saw a CT
    seen: dict[str, list[tuple[float, float]]] = field(default_factory=dict)   # player -> intervals a CT saw him
    carrier: np.ndarray | None = None                # (n,) bomb carrier id per sample, "" when dropped / unknown
    drops: list[tuple[float, float, str]] = field(default_factory=list)       # (t0, t1, region where it lies)
    ct_utility: list[tuple[float, str, str]] = field(default_factory=list)    # (t, kind, region) CT grenades
    ct_grenades: list[Grenade] = field(default_factory=list)                  # the same CT grenades in full (thrower, spots)
    round_type_t: str = "full"                       # pistol / eco / force / full
    round_type_ct: str = "full"
    is_ot: bool = False
    half: int = 1                                    # 1, 2, then overtime halves 3, 4, ...
    money_t: int = 0                                 # team money left at freeze end (equipment + money = what they had)
    money_ct: int = 0
    equip_t: int = 0                                 # team equipment value at freeze end
    equip_ct: int = 0
    decision_t: str = ""                             # the buy against what the side could do (round_info.add_loss_bonus)
    decision_ct: str = ""
    score: tuple[int, int] | None = None             # the scouted team's score before the round: (them, the opponent)
    streak: int = 0                                  # the scouted team's rounds in a row before this one: +won, -lost
    end_reason: str = ""                             # round_end reason: t_killed, time_ran_out, bomb_defused, ...
    ct: "TRound | None" = None                       # the CT players' tracks (same fields; src/layer2_round/ct_round.py)
    first_contact: dict[str, float] = field(default_factory=dict)   # player -> first kill / damage either way

    def death_t(self, player: str) -> float | None:
        return next((d.t for d in self.deaths if d.player == player), None)

    def sample(self, t: float) -> int:
        """Index of the last sample at or before t (clamped to the round)."""
        i = int(np.searchsorted(self.times, t, side="right")) - 1
        return max(0, min(i, len(self.times) - 1))
