from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import numpy as np

@dataclass
class PlayerRoundContext:
    """All per-player, per-round data shared across algorithms."""
    # Identity
    rnd: int
    slot: str
    side: str

    # Timeseries (all same length = N ticks)
    times:   np.ndarray
    xs:      np.ndarray
    ys:      np.ndarray
    zs:      np.ndarray
    speeds:  np.ndarray
    alive:   np.ndarray
    hp:      np.ndarray
    subregions: np.ndarray | None = None
    spotted:    np.ndarray | None = None   # the demo's flag: some enemy (possibly dead) sees me
    spotted_alive: np.ndarray | None = None  # a LIVING enemy sees me (spotted-by data)
    sees_enemy:    np.ndarray | None = None  # I see a LIVING enemy (I appear in an enemy's spotted-by list)

    # Per-player events
    kill_times: set[float] = field(default_factory=set)
    shot_times: set[float] = field(default_factory=set)
    events:     dict       = field(default_factory=dict)  # Generic event lookups: kills, shots, seen_by, spotting

    # Map context (shared, read-only)
    map_name:    str | None = None
    sr_map:      object     = None     # SubRegionMap
    c4_round:    list[dict] = field(default_factory=list)

    # Round-level shared data (for lurking)
    lurk_context: dict | None         = None
    lurk_cache:   dict | None         = None

    # Microstates: view signals (None when the table or the map geometry lacks them)
    yaws:      np.ndarray | None = None  # view yaw in degrees (Source: 0 = +X, counter-clockwise); NaN replaced by 0
    view_dist: np.ndarray | None = None  # farthest wall/floor across the middle of the view (u); inf = open view
    weapons:   np.ndarray | None = None  # active weapon name per sample (dtype object, "" when unknown)

    # ── Mutable output (modified in-place by each algorithm) ──
    states: np.ndarray     = field(default=None)   # dtype=object, shape (N,)
    micro:  np.ndarray     = field(default=None)   # microstate lane, dtype=object, shape (N,), "NONE" = unassigned
    logs:   list[dict]     = field(default_factory=list)
    # states as they were BEFORE each algorithm ran (NAME -> copy); lets explain() replay one algorithm
    before: dict           = field(default_factory=dict)
    # every player-round of the same round (shared list); only read it in process_round()/explain()
    round_ctxs: list       = field(default_factory=list)
    scratch: dict          = field(default_factory=dict)   # private per-algorithm cache, rebuilt each recompute

    @property
    def n(self) -> int:
        return len(self.times)


class MacroState(ABC):
    """Base class for all macrostate algorithms."""

    NAME: str = "NONE"           # state label written into ctx.states
    PRIORITY: int = 0            # execution order (lower = runs first)

    @abstractmethod
    def process(self, ctx: PlayerRoundContext) -> None:
        """Evaluate and modify ctx.states / ctx.logs in-place."""

    def process_round(self, ctxs: list[PlayerRoundContext]) -> None:
        """Optional second pass, run ONCE per round after every player's process() has finished.

        The only place an algorithm may look at teammates (`ctx.round_ctxs`). Mutates ctx.states /
        ctx.logs in place like process(). Default: nothing.
        """

    def explain(self, ctx: PlayerRoundContext, i: int) -> dict | None:
        """Evaluate this algorithm at tick `i` WITHOUT mutating ctx; return a debug.build() payload.

        Must reuse the same predicates `process()` uses (never a second copy of the rules) and use
        `ctx.before[self.NAME]` for the states this algorithm saw. Its verdict (`ok`) must equal
        whether `process()` claimed tick `i`. Return None if the algorithm cannot explain a tick.
        """
        return None



class MicroState(MacroState):
    """Base class for microstate algorithms: same contract as MacroState, but they write `ctx.micro`.

    They run after every macrostate (so `ctx.states` is final and may be read), in their own lane: a
    microstate never replaces a macrostate. A later algorithm claims only "NONE" micro ticks unless it
    documents why it overrides. `ctx.before[NAME]` is a copy of `ctx.micro`, so `explain()` works as for
    macrostates. NAMEs must be unique across both lanes (`ctx.before` and the Debug panel share the keys).
    """
