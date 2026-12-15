"""The records of the findings result (designs/indicators_v2_design.md, section 6): one `Card` a finding, one
`Checked` line a family tested with nothing to show. `findings_<side>.json` is
{side, team, map, built, config, demos, matches, pool: {teams, rounds}, cards: [Card], checked: [Checked], laws}.

Usage (WP2-4): build a card from a stats row and its field comparison, fill the words and the gate later:

    v = stats.versus(r, f)
    card = Card.from_row("A:won2:fast", KIND_SITUATION, x="ctx_won2", y="fast", r=r, v=v)
    card.words, card.action, card.level = ..., ..., LEVELS[0]
    card.to_dict()"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from dataclasses import field as _default

KIND_SITUATION, KIND_READ, KIND_HABIT, KIND_HYPOTHESIS = "A", "B", "C", "D"
KINDS = (KIND_HYPOTHESIS, KIND_READ, KIND_SITUATION, KIND_HABIT)         # the page's order within a level
LEVELS = ("Strong", "Lead")
HABIT = "Habit"                 # a habit that passes every gate: a count to plan on, never "Strong" (it has no test)
ORIGINS = ("theirs", "map_follow", "map_break")                         # or None: not compared with the field
WHEN = ("before", "checkpoint", "habit")                                  # before the round, at W, at the event


@dataclass
class Card:
    """One finding. k of n with X (k0 of n0 without); `expect` the shrunk rate; `field` the same cell on the field
    {k, n, k0, n0}; `when` the kind of moment and `lead` the seconds the reader has (None: before the round); p / q
    and the family's size; `matches` / `up` the matches with X and those in the direction; `held` the held-out count
    {k, n} (A, D: the pooled left-out count with its `expect`; B: the folds); `rounds` the round keys of the reviewer
    {both, x_only, y_only}; `controls` the named controls ("on full buys only") as their own rows; `story` the
    declared story the card belongs to (FINDINGS_STORIES), its members' ids in `members`."""
    id: str
    kind: str
    x: str
    y: str
    k: int
    n: int
    k0: int
    n0: int
    expect: float
    p: float
    matches: int
    up: int
    level: str | None = None
    words: str = ""
    action: str = ""
    field: dict | None = None
    origin: str | None = "theirs"
    when: str = "before"
    lead: float | None = None
    checkpoint: float | None = None
    q: float | None = None
    family_n: int | None = None
    held: dict = _default(default_factory=dict)
    rounds: dict = _default(default_factory=lambda: {"both": [], "x_only": [], "y_only": []})
    controls: list = _default(default_factory=list)
    story: str | None = None
    members: list = _default(default_factory=list)
    score: float | None = None

    @classmethod
    def from_row(cls, id: str, kind: str, x: str, y: str, r: dict, v: dict, **kw) -> Card:
        """A card from stats.row's `r` and stats.versus's `v` (the rest by keyword)."""
        return cls(id=id, kind=kind, x=x, y=y, k=r["k"], n=r["n"], k0=r["k0"], n0=r["n0"], expect=v["expect"],
                   p=r["p"], matches=r["matches"], up=r["up"], field=v.get("field"), origin=v.get("origin", "theirs"),
                   q=r.get("q"), family_n=r.get("family_n"), held=dict(r.get("held", {})), **kw)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Checked:
    """A family tested with no finding: "Their site from the score, the buy or the round before: 44 questions,
    nothing" (`n` the questions, `best_p` the smallest p, `words` the line)."""
    family: str
    n: int
    words: str
    best_p: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)
