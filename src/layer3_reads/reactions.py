"""Reactions: how a team's T side changes with the situation ("after losing the pistol they force A with a Scout").

Habits (habits.py) say what a team usually does; this says what it does DIFFERENTLY when something happened. Each
round becomes a set of facts:
  situations  known before or early in the round: the buy (pistol / eco / force), the round after a lost or won
              pistol, after a lost or won round (and on which site), the opening duel won or lost before the commit,
              a mid fight won or lost before the commit, the CTs stacking a site (3+ there at the setup), a man down
  choices     what they did: the site, the play's kind (rush / fast / default / late / fake, strats.py), the entry
              lane, each player's lane at the commit, entry, lurk, bomb, and a notable main weapon (a Scout, an AWP,
              a shotgun, an auto-sniper: pistols, rifles and SMGs only follow the money)
A reaction is a (situation, choice) pair whose share with the situation beats its share without it: a one-sided
two-sample test (stats.lift_p) with a lift of at least TACTICS_REACT_MIN_LIFT, both sides with at least
TACTICS_REACT_MIN_ROUNDS rounds. Rounds of one match are alike, so each side's count is deflated by the design
effect of the team's matches (stats.design_effect with the shrunk ICC). Each situation is its own Benjamini-Hochberg
family: below TACTICS_REACT_Q a reaction is stated, below TACTICS_REACT_LEAN_Q it is "leaning" (about that
share of the leaning ones may be chance: check the rounds). The rates are half the habits': many families on one
page add up (shuffling the situations of FUT's 117 rounds, 100 times: a stated line on 16 % of the pages and any
line on 40 % at 0.10 / 0.25; 12 % and 20 % at 0.05 / 0.12). One family for all made a strong situation (ecos,
where everything changes at once) loosen the bar for the others: a simulated team with no reactions got a stated
pistol-round rule at p = 0.054. A full buy is the baseline, not a situation (it only mirrored the eco rules). The correction counts every pair
tried, not only those whose lift looked big (filtering first and correcting after is selection bias). Situations
inside the round (an opening duel, a mid fight, a man down) pair only with team decisions (site, tempo, fake,
route): "after winning the opening duel p4 is at Ramp" says where he won it, not how they reacted.
A reaction whose rounds all sit inside a stronger one of the same situation is its detail, not a new reaction
("on ecos they rush" carries "p1 at Mid" instead of repeating the eco rounds a dozen times). A player's lane is
compared within the site it belongs to ("dziugss at Ramp" among their B rounds), or it only repeats their site
choice. "No site hit" is no choice (after a lost mid fight it is the same event).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from src import config
from src.layer2_round.stats import benjamini_hochberg, design_effect, lift_p, shrunk_icc
from src.layer3_reads.strats import Attempt, lane_of
from src.layer2_round.tactical_map import TacticalMap

SITUATION_TEXT = {
    "pistol": "on pistol rounds", "eco": "on eco rounds", "force": "on force buys",
    "after_pistol_loss": "the round after a lost pistol", "after_pistol_win": "the round after a won pistol",
    "after_loss": "after a lost round", "after_win": "after a won round",
    "opening_won": "after winning the opening duel", "opening_lost": "after losing the opening duel",
    "mid_won": "after winning a mid fight", "mid_lost": "after losing a mid fight",
    "man_down": "a man down at the commit",
    "after_loss_A": "after losing a round on A", "after_win_A": "after winning a round on A",
    "after_loss_B": "after losing a round on B", "after_win_B": "after winning a round on B",
    "stack_A": "when the CTs stack A (3+)", "stack_B": "when the CTs stack B (3+)",
}
BUY_SITUATIONS = frozenset({"pistol", "eco", "force", "after_pistol_loss", "after_pistol_win"})   # the buy decides them
IN_ROUND = ("opening_won", "opening_lost", "mid_won", "mid_lost", "man_down", "stack_A", "stack_B")
NOTABLE_GUNS = ("a Scout", "an AWP", "a shotgun", "an auto-sniper", "a machine gun")



@dataclass
class RoundFacts:
    key: str
    site: str | None = None
    situations: set[str] = field(default_factory=set)
    choices: set[str] = field(default_factory=set)


@dataclass
class Reaction:
    situation: str
    choice: str
    k1: int                     # rounds in the situation that made the choice ...
    n1: int                     # ... of the rounds in the situation
    k0: int                     # the same without the situation
    n0: int
    p: float
    level: str                  # "stated" / "leaning"
    keys: list[str]             # rounds in the situation that made the choice
    details: list["Reaction"] = field(default_factory=list)   # weaker reactions inside these rounds

    @property
    def text(self) -> str:
        return f"{SITUATION_TEXT.get(self.situation, self.situation)}: {self.choice}"


# ── facts ────────────────────────────────────────────────────────────────────

def round_facts(rd, tr, attempt: Attempt, prev, tmap: TacticalMap, names: dict[str, str],
                prev_site: str | None = None) -> RoundFacts:
    """One round's situations and choices. `prev` = the team's previous round of the same half (a TRound or None:
    the first round of a half has none), `prev_site` the site it went to."""
    f = RoundFacts(rd.key, attempt.site)
    if tr.round_type_t in SITUATION_TEXT:
        f.situations.add(tr.round_type_t)
    if prev is not None and prev.won is not None:
        f.situations.add("after_win" if prev.won else "after_loss")
        if prev.round_type_t == "pistol":
            f.situations.add("after_pistol_win" if prev.won else "after_pistol_loss")
        if prev_site:
            f.situations.add(f"{'after_win' if prev.won else 'after_loss'}_{prev_site}")
    if attempt.ct_setup:
        a_n, _, b_n = (int(x) for x in attempt.ct_setup.split("-"))
        f.situations |= {f"stack_{site}" for site, n in (("A", a_n), ("B", b_n)) if n >= 3}
    commit = attempt.commit_t if attempt.commit_t is not None else float("inf")
    if rd.opening is not None and rd.opening.t < commit:
        f.situations.add("opening_won" if rd.opening.kind == "kill" else "opening_lost")
    if rd.mid is not None and rd.mid.t0 < commit and rd.mid.kills != rd.mid.deaths:
        f.situations.add("mid_won" if rd.mid.kills > rd.mid.deaths else "mid_lost")
    if attempt.men is not None and attempt.men < config.TEAM_SIZE:
        f.situations.add("man_down")
    f.choices |= _choices(attempt, tmap, names)
    # pistols, rifles and SMGs only follow the money ("on pistol rounds they buy pistols", "an SMG after a won
    # pistol" is every team's anti-eco); a Scout, an AWP or a shotgun is a choice worth a line
    f.choices |= {f"{names.get(p, p)} buys {w}" for p, w in main_weapons(tr).items() if w in NOTABLE_GUNS}
    return f


def _choices(a: Attempt, tmap: TacticalMap, names: dict[str, str]) -> set[str]:
    if not a.site:
        return set()
    who = lambda p: names.get(p, p)                                     # noqa: E731
    out = {f"go {a.site}", "fake first" if a.first else a.tempo, f"{a.site} via {a.route}"}
    for pl in a.places:
        out.add(f"{who(pl.player)} lurks" if pl.how == "lurk" else f"{who(pl.player)} at {lane_of(tmap, pl.place)}")
    if a.entry:
        out.add(f"{who(a.entry)} entries")
    if a.bomb:
        out.add(f"{who(a.bomb)} carries the bomb")
    return out


def main_weapons(tr) -> dict[str, str]:
    """Each player's main gun over the first TACTICS_REACT_BUY_SEC after freeze end: a Scout or an AWP by name,
    other guns by class ("a rifle", "an SMG"), only a pistol as "a pistol"."""
    i = int(np.searchsorted(tr.times, config.TACTICS_REACT_BUY_SEC))
    out = {}
    for p in tr.players:
        held = [w for w in tr.weapon.get(p, [])[:max(i, 1)] if w]
        guns = Counter(w for w in held if config.WEAPON_KIND.get(w) in config.FIREARM_KINDS)
        main = [w for w, _ in guns.most_common() if config.WEAPON_KIND[w] != "pistol"]
        if main:
            out[p] = _gun_word(main[0])
        elif guns:
            out[p] = "a pistol"
    return out


def _gun_word(w: str) -> str:
    if w in ("Scout", "AWP"):
        return f"a {w}" if w == "Scout" else "an AWP"
    kind = config.WEAPON_KIND[w]
    return {"smg": "an SMG", "rifle": "a rifle", "sniper": "an auto-sniper", "shotgun": "a shotgun",
            "mg": "a machine gun"}[kind]


# ── mining ───────────────────────────────────────────────────────────────────

def mine(facts: list[RoundFacts]) -> list[Reaction]:
    """Every (situation, choice) pair tested (module doc); stated and leaning ones returned with their details,
    strongest first."""
    demo = lambda key: key.rsplit(":", 1)[0]                            # noqa: E731
    deff = _design_effect(facts, demo)
    out = []
    for s in sorted({s for f in facts for s in f.situations}):
        out += _family(s, facts, deff)
    return sorted(out, key=lambda r: (r.level != "stated", r.p, r.situation, r.choice))


def team_choice(c: str) -> bool:
    """A decision of the team (site, play kind, route), not of one player."""
    return c.startswith(("go ", "A via ", "B via ")) or c in ("rush", "fast", "default", "late", "fake first")


def _family(s: str, facts: list[RoundFacts], deff: float) -> list[Reaction]:
    """One situation's reactions: every pair tried goes into Benjamini-Hochberg; the kept ones need the rounds and
    the lift; details folded in."""
    need, lift = config.TACTICS_REACT_MIN_ROUNDS, config.TACTICS_REACT_MIN_LIFT
    inside = [f for f in facts if s in f.situations]
    outside = [f for f in facts if s not in f.situations]
    if len(inside) < need or len(outside) < need:
        return []
    tried = []
    for c in sorted({c for f in facts for c in f.choices}):
        if s in IN_ROUND and not team_choice(c):
            continue
        ins, outs, shown = inside, outside, c
        if " at " in c:     # a lane is compared within its site, or it only repeats the site choice
            site = Counter(f.site for f in facts if c in f.choices).most_common(1)[0][0]
            ins, outs = [f for f in inside if f.site == site], [f for f in outside if f.site == site]
            shown = f"{c} when they go {site}"
            if len(ins) < need or len(outs) < need:
                continue
        k1, k0 = sum(c in f.choices for f in ins), sum(c in f.choices for f in outs)
        p = lift_p(k1, len(ins), deff, k0, len(outs), deff, 1)
        tried.append(Reaction(s, shown, k1, len(ins), k0, len(outs), p, "", [f.key for f in ins if c in f.choices]))
    pvals = [r.p for r in tried]
    stated = benjamini_hochberg(pvals, config.TACTICS_REACT_Q)
    leaning = benjamini_hochberg(pvals, config.TACTICS_REACT_LEAN_Q)
    for i, r in enumerate(tried):
        r.level = "stated" if i in stated else "leaning"
    kept = sorted((r for i, r in enumerate(tried) if i in leaning and r.k1 >= need and r.k1 / r.n1 - r.k0 / r.n0 >= lift),
                  key=lambda r: (r.p, r.choice))
    heads: list[Reaction] = []
    for r in kept:
        home = next((h for h in heads if set(r.keys) <= set(h.keys)), None)
        (home.details if home is not None else heads).append(r)
    return heads


def _design_effect(facts: list[RoundFacts], demo) -> float:
    """The design effect of the team's matches on a typical choice (going to its favourite site): rounds of one
    match are alike, so a count is worth less than its size."""
    by: dict[str, list[float]] = {}
    for f in facts:
        by.setdefault(demo(f.key), []).append(float("go A" in f.choices))
    groups = list(by.values())
    rho = shrunk_icc(groups, config.TACTICS_HABIT_ICC_PRIOR, config.TACTICS_HABIT_ICC_PRIOR_DEMOS)
    return max(1.0, design_effect(groups, rho))


def team_reactions(rounds: list, readings: list, attempts: list[Attempt], tmap: TacticalMap,
                   names: dict[str, str]) -> list[Reaction]:
    """The team's reactions over its T rounds (readings and attempts in the same order as the rounds). A round's
    previous round is the team's T round numbered one lower in the same demo (none at a half's start: the round
    before was a CT round)."""
    by_key = {r.key: r for r in rounds}
    site_of = {a.key: a.site for a in attempts}
    facts = []
    for rd, a in zip(readings, attempts):
        demo, num = rd.key.rsplit(":", 1)
        before = f"{demo}:{int(num) - 1}"
        facts.append(round_facts(rd, by_key[rd.key], a, by_key.get(before), tmap, names, site_of.get(before)))
    return mine(facts)


def site_tables(rounds: list, attempts: list[Attempt]) -> dict:
    """Counts, not claims: the site they went to after winning / losing a round on each site, and against each CT
    stack (3+ CTs on one site at the setup) or a balanced setup. Shown next to the tested reactions so a coach can
    weigh a hunch the test cannot confirm yet."""
    won = {r.key: r.won for r in rounds}
    site_of = {a.key: a.site for a in attempts}
    after: dict[str, Counter] = {}
    stack: dict[str, Counter] = {}
    for a in attempts:
        if not a.site:
            continue
        demo, num = a.key.rsplit(":", 1)
        before = f"{demo}:{int(num) - 1}"
        if site_of.get(before) and won.get(before) is not None:
            after.setdefault(f"{'won' if won[before] else 'lost'} on {site_of[before]}", Counter())[a.site] += 1
        if a.ct_setup:
            a_n, _, b_n = (int(x) for x in a.ct_setup.split("-"))
            which = "A stacked" if a_n >= 3 else "B stacked" if b_n >= 3 else "balanced"
            stack.setdefault(which, Counter())[a.site] += 1
    rows = lambda d: [{"when": k, "A": v.get("A", 0), "B": v.get("B", 0)} for k, v in sorted(d.items())]   # noqa: E731
    return {"after": rows(after), "stack": rows(stack)}
