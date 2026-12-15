"""Team habits over many T rounds (design K): what a team does again and again, each with its evidence.

Every habit is a share k of n rounds from d demos, tested against its OWN baseline p0, never a flat bar: a site
against a coin flip, a role against a random player, a player's grenades against the team's average player,
a position against the team-wide share of that region, a conditional site (round type, after a won / lost round,
a lineup thrown before the commit) against the same site in the other rounds. Rounds of one match are alike, so
counts shrink by the Kish design effect 1 + (m* - 1) ICC, with the ICC shrunk towards HABIT_ICC_PRIOR
(stats.shrunk_icc) but never below the measured one. A one-sample habit is an exact binomial test on the effective
counts; a two-sample one a Rao-Scott score test (normal reference: measured within the target false discovery
rate at ICC 0-0.3, where Student t with demos - 1 df cost most of the power on tells). A claim picked from the data
(the majority site, the site a condition lifts, the player's most used region) pays a selection factor. Within
each family (site preference, conditional site, tells, roles, positions, utility) the p-values go through
Benjamini-Hochberg at HABIT_FDR_Q. A habit is STATED only with n >= HABIT_MIN_ROUNDS from HABIT_MIN_DEMOS effective
demos (Kish n^2 / sum m_d^2; a lift's comparison rounds too), a BH rejection and share - p0 >= HABIT_MIN_LIFT;
everything else is an observation with its counts. "Not stated" means the rounds cannot tell it from the
baseline, not that the habit is absent. The range shown is the exact interval on the effective counts with
HABIT_FDR_Q in each tail (80 % at q = 0.10): its lower end is the one-sided bound the test uses, so a stated
one-sample habit never shows a range that reaches its baseline.
Plant spots, post-plant holds and team numbers are descriptive rates (no baseline, no claim). Each habit keeps
the round keys behind it (evidence). Objects:
  * site choice in buy rounds, by round type and after a won / lost round;
  * site tells: a non-staple lineup thrown before the commit and the site the round went to;
  * roles per player (entry, lurk, bomb, AWP, other-site player) and default positions;
  * plant spots per site (where the carrier stood at the plant, clustered) with the planters;
  * utility load per player (grenades thrown before the plant, per round) and team numbers (trade rate,
    pace and first contact medians).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage

from src import config
from src.layer2_round.demo_rounds import team_ct_rounds
from src.layer2_round.ct_round import CTReading, read_ct
from src.layer2_round.lineups import Throw
from src.layer2_round.model import ROUND_TYPES, TRound
from src.layer2_round.round_reading import RoundReading
from src.clock import clock
from src.layer2_round.default_utility import BUYS
from src.layer2_round.stats import (benjamini_hochberg, binomial_p, design_effect, exact_interval, icc, kish_clusters, lift_p,
                               shrunk_icc)
from src.layer2_round.tactical_map import TacticalMap

Outcomes = list[tuple[str, bool]]          # (round key, yes / no)


@dataclass
class Habit:
    section: str
    text: str                      # what it says, without the numbers
    k: int
    n: int
    demos: int
    lo: float
    hi: float
    stated: bool
    keys: list[str] = field(default_factory=list)    # rounds behind it (evidence)
    kind: str = "habit"            # "habit" (tested against its baseline), "rate" (always shown), "count" (a median)
    n_eff: float = 0.0             # rounds the interval counts (n / design effect)
    p0: float | None = None        # the baseline the habit is tested against (habits only)
    vs: str = ""                   # what the baseline is: "for a coin flip", "for a random player", ...
    p_value: float = 1.0           # one-sided, selection factor included (before Benjamini-Hochberg)
    family: str = ""               # the Benjamini-Hochberg family
    k0: int | None = None          # two-sample habits: the comparison rounds behind p0 (k0 of n0 from demos0_eff)
    n0: int | None = None
    demos0_eff: float | None = None
    demos_eff: float = 0.0         # Kish effective demos n^2 / sum m_d^2 (eligibility)

    def line(self) -> str:
        where = "one match" if self.demos == 1 else f"{self.demos} demos"
        if self.kind == "count":
            return f"{self.text} ({self.n} rounds, {where})"
        if not self.n:
            return f"{self.text}: no rounds"
        base = "" if self.p0 is None else f" vs {self.p0:.0%} {self.vs}"
        if self.n0:
            base = f" vs {self.k0} of {self.n0} ({self.p0:.0%}) {self.vs}"
        tail = "" if self.kind != "habit" or self.stated else ", not stated"
        level = 1 - 2 * config.TACTICS_HABIT_FDR_Q
        return (f"{self.text}: {self.k} of {self.n} ({self.k / self.n:.0%}{base}; {level:.0%} range "
                f"{self.lo:.0%}-{self.hi:.0%}, "
                f"{where}{tail})")


def demo_of(key: str) -> str:
    return key.rsplit(":", 1)[0]


def _by_demo(outcomes: Outcomes) -> list[list[float]]:
    by: dict[str, list[float]] = defaultdict(list)
    for key, ok in outcomes:
        by[demo_of(key)].append(float(ok))
    return list(by.values())


def _deff(groups: list[list[float]]) -> float:
    """The shrunk ICC, but never below the measured one: shrinking only protects against an ICC measured too LOW
    from 3-10 demos; pulling a measured 0.3 down to the prior made the tests claim too often."""
    shrunk = shrunk_icc(groups, config.TACTICS_HABIT_ICC_PRIOR, config.TACTICS_HABIT_ICC_PRIOR_DEMOS)
    rho = max(shrunk, icc(groups) or 0.0)
    return design_effect(groups, rho)


def _eligible(n: int, demos_eff: float) -> bool:
    return n >= config.TACTICS_HABIT_MIN_ROUNDS and demos_eff >= config.TACTICS_HABIT_MIN_DEMOS


def share(section: str, text: str, outcomes: Outcomes, kind: str = "rate") -> Habit:
    """A share from (round key, yes/no) outcomes with its display interval. A "rate" or "count" is stated on rounds
    and demos alone: it describes the team, it is not a claim. A "habit" starts unstated; versus / lift test it."""
    n, k = len(outcomes), sum(ok for _, ok in outcomes)
    groups = _by_demo(outcomes)
    deff = _deff(groups)
    n_eff = n / deff
    lo, hi = exact_interval(k, n, deff, config.TACTICS_HABIT_FDR_Q)
    stated = kind != "habit" and _eligible(n, kish_clusters(groups))
    return Habit(section, text, k, n, len(groups), lo, hi, stated, [key for key, ok in outcomes if ok], kind, n_eff,
                 demos_eff=kish_clusters(groups))


def versus(section: str, family: str, text: str, outcomes: Outcomes, p0: float, vs: str, selection: int) -> Habit:
    """A habit tested against a fixed baseline p0 (one-sample score test); selection = candidates it was picked from."""
    h = share(section, text, outcomes, "habit")
    h.p0, h.vs, h.family = p0, vs, family
    h.p_value = binomial_p(h.k, h.n, p0, _deff(_by_demo(outcomes)), selection)
    return h


def lift(section: str, family: str, text: str, outcomes: Outcomes, rest: Outcomes, vs: str, selection: int) -> Habit:
    """A habit tested against the same outcome in the complementary rounds (two-sample score test)."""
    h = share(section, text, outcomes, "habit")
    k0 = sum(ok for _, ok in rest)
    h.p0, h.vs, h.family = (k0 / len(rest) if rest else None), vs, family
    h.k0, h.n0, h.demos0_eff = k0, len(rest), kish_clusters(_by_demo(rest))
    h.p_value = lift_p(h.k, h.n, _deff(_by_demo(outcomes)), k0, len(rest), _deff(_by_demo(rest)), selection)
    return h


def gate(habits: list[Habit]) -> list[Habit]:
    """States the habits that beat their baseline: Benjamini-Hochberg per family over the eligible ones (enough rounds
    and demos, decided before looking at the outcome; a two-sample habit needs as many comparison rounds), then the
    effect floor HABIT_MIN_LIFT."""
    tested = [h for h in habits if h.kind == "habit" and h.p0 is not None and _eligible(h.n, h.demos_eff)
              and (h.n0 is None or _eligible(h.n0, h.demos0_eff))]     # a baseline from 2 rounds is no baseline
    for family in dict.fromkeys(h.family for h in tested):
        mine = [h for h in tested if h.family == family]
        for i in benjamini_hochberg([h.p_value for h in mine], config.TACTICS_HABIT_FDR_Q):
            mine[i].stated = mine[i].k / mine[i].n - mine[i].p0 >= config.TACTICS_HABIT_MIN_LIFT
    return habits


def team_habits(rounds: list[TRound], readings: list[RoundReading], throws: dict[str, list[Throw]],
                staples: set[str], names: dict[str, str], tmap: TacticalMap) -> list[Habit]:
    by_key = {r.key: r for r in rounds}
    who = lambda p: names.get(p, p)                                           # noqa: E731
    attempts = [rd for rd in readings if rd.primary is not None]
    return gate(_site_choice(attempts, by_key) + _site_tells(attempts, throws, staples) + _carrier_sites(attempts, who)
                + _roles(attempts, by_key, who) + _default_positions(attempts, who)
                + _plant_spots(rounds, readings, who) + _post_plant(rounds, readings, tmap)
                + _utility_load(rounds, readings, who) + _team(readings))


def _majority_site(group: list[RoundReading]) -> str:
    return Counter(rd.primary.site for rd in group).most_common(1)[0][0]


def _lifted_site(group: list[RoundReading], rest: list[RoundReading]) -> str:
    """The site the condition rounds go to MORE often than the other rounds: the direction of the lift, not the
    majority (after a lost round A 12 of 24 vs 42 of 48 elsewhere tested A, p = 1, and never the real B 50 % vs
    12 %). Picking the better of two directions is what the selection factor 2 pays for."""
    if not rest:
        return _majority_site(group)
    share = lambda rds, s: sum(rd.primary.site == s for rd in rds) / len(rds)    # noqa: E731
    return max(sorted({rd.primary.site for rd in group + rest}), key=lambda s: share(group, s) - share(rest, s))


def _site_choice(attempts: list[RoundReading], by_key: dict[str, TRound]) -> list[Habit]:
    """The buy-round site against a coin flip (the majority site); each condition against the same site in the other
    rounds (the site it lifts). Both pick one of two sites from the data, so both pay a selection factor of 2."""
    out = []
    buy = [rd for rd in attempts if by_key[rd.key].round_type_t in BUYS]
    if buy:
        site = _majority_site(buy)
        out.append(versus("Site choice", "site preference", f"buy rounds: {site}",
                          [(rd.key, rd.primary.site == site) for rd in buy], 0.5, "for a coin flip", 2))
    conditions = [(f"{kind} rounds", lambda rd, kind=kind: by_key[rd.key].round_type_t == kind) for kind in ROUND_TYPES]
    conditions += [(label, lambda rd, won=won: _previous_won(rd.key, by_key) is won)
                   for won, label in ((True, "after a won round"), (False, "after a lost round"))]
    for label, cond in conditions:
        group, rest = [rd for rd in attempts if cond(rd)], [rd for rd in attempts if not cond(rd)]
        if group:
            site = _lifted_site(group, rest)
            out.append(lift("Site choice", "conditional site", f"{label}: {site}",
                            [(rd.key, rd.primary.site == site) for rd in group],
                            [(rd.key, rd.primary.site == site) for rd in rest], "in the other rounds", 2))
    return out


def _previous_won(key: str, by_key: dict[str, TRound]) -> bool | None:
    demo, rnd = key.rsplit(":", 1)
    prev = by_key.get(f"{demo}:{int(rnd) - 1}")
    return None if prev is None else prev.won


def _site_tells(attempts: list[RoundReading], throws: dict[str, list[Throw]], staples: set[str]) -> list[Habit]:
    """Per non-staple lineup: the rounds it was thrown before the commit, and where those rounds went, against the
    same site in the rounds without it."""
    seen: dict[str, list[tuple[RoundReading, float]]] = defaultdict(list)
    for rd in attempts:
        cut = rd.commit_t if rd.commit_t is not None else rd.primary.hit_t
        for tok in {t.token for t in throws.get(rd.key, []) if t.throw_t < cut and t.token not in staples}:
            seen[tok].append((rd, min(t.throw_t for t in throws[rd.key] if t.token == tok)))
    out = []
    for tok, hits in sorted(seen.items()):
        with_it = {rd.key for rd, _ in hits}
        rest = [rd for rd in attempts if rd.key not in with_it]
        site = _lifted_site([rd for rd, _ in hits], rest)
        when = clock(float(np.median([t for _, t in hits])), None)
        out.append(lift("Site tells", "tells", f"{tok} (thrown about {when}) before the commit -> {site}",
                        [(rd.key, rd.primary.site == site) for rd, _ in hits],
                        [(rd.key, rd.primary.site == site) for rd in rest], "in rounds without it", 2))
    return out


def _carrier_sites(attempts: list[RoundReading], who) -> list[Habit]:
    """Aurelio: the bomb carrier matters only when a pattern comes with it ("if XANTARES carries, it's A"). Per player:
    the rounds he carried the bomb at the commit and where they went, against the same site in the rounds someone
    else carried it. Same family as the lineup tells (the carrier is seen like a grenade is)."""
    out = []
    carried = [rd for rd in attempts if rd.roles is not None and rd.roles.bomb]
    for p in sorted({rd.roles.bomb for rd in carried}):
        mine = [rd for rd in carried if rd.roles.bomb == p]
        rest = [rd for rd in carried if rd.roles.bomb != p]
        site = _lifted_site(mine, rest)
        out.append(lift("Site tells", "tells", f"{who(p)} carries the bomb -> {site}",
                        [(rd.key, rd.primary.site == site) for rd in mine],
                        [(rd.key, rd.primary.site == site) for rd in rest], "when another player carries it", 2))
    return out


# role -> (does player p hold it in this round, how many hold it in the round; None = exactly one, a random player)
ROLES = {
    "entry": (lambda rd, p: rd.roles.entry == p, None),
    "lurk": (lambda rd, p: any(lk.player == p for lk in rd.roles.lurkers),
             lambda rd: len({lk.player for lk in rd.roles.lurkers})),
    "bomb": (lambda rd, p: rd.roles.bomb == p, None),
    # "as main gun": the weapon he held most before the commit; economy.t_awps counts any AWP round (FUT: 23 vs 29)
    "AWP as main gun": (lambda rd, p: any(s[0] == p for s in rd.roles.snipers), lambda rd: len({s[0] for s in rd.roles.snipers})),
    "other-site player": (lambda rd, p: p in rd.roles.o_players, lambda rd: len(set(rd.roles.o_players))),
}
WHEN_HELD = ("AWP as main gun",)        # roles counted only in the rounds where someone holds them


def _roles(attempts: list[RoundReading], by_key: dict[str, TRound], who) -> list[Habit]:
    """A player's role share against his fair share: 1 / players for the one-per-round roles (entry, bomb), the
    team's role holders / players for the others (a team that lurks a lot makes every lurker look frequent)."""
    players = sorted({p for rd in attempts for p in by_key[rd.key].players})
    out = []
    for p in players:
        mine = [rd for rd in attempts if p in by_key[rd.key].players]
        for role, (test, holders) in ROLES.items():
            # a team that rarely buys a sniper rifle has no AWPer in most rounds: "his in 21 of 117" would read as
            # a part-time AWPer, so the AWP role is counted over the rounds where someone held one
            counted = [rd for rd in mine if holders(rd)] if role in WHEN_HELD else mine
            outcomes = [(rd.key, test(rd, p)) for rd in counted]
            if any(ok for _, ok in outcomes):
                p0 = float(np.mean([(1 if holders is None else holders(rd)) / len(by_key[rd.key].players)
                                    for rd in counted]))
                vs = "for a random player" if holders is None else "for an average player"
                out.append(versus("Roles", "roles", f"{who(p)} {role}", outcomes, p0, vs, 1))
    return out


def _default_positions(attempts: list[RoundReading], who) -> list[Habit]:
    """A player's most used region against the team-wide share of that region; picked from the regions he used."""
    team = Counter(reg for rd in attempts for reg in rd.roles.default_pos.values() if reg)
    out = []
    for p in sorted({p for rd in attempts for p in rd.roles.default_pos}):
        mine = [rd for rd in attempts if rd.roles.default_pos.get(p)]
        used = Counter(rd.roles.default_pos[p] for rd in mine)
        region, _ = used.most_common(1)[0]
        out.append(versus("Default positions", "positions", f"{who(p)} at {region} before the commit",
                          [(rd.key, rd.roles.default_pos[p] == region) for rd in mine],
                          team[region] / sum(team.values()), "team-wide", len(used)))
    return out


def _plant_spots(rounds: list[TRound], readings: list[RoundReading], who) -> list[Habit]:
    """Where the carrier stood at the plant, clustered per site (average linkage, PLANT_SPOT_EPS_U). Descriptive
    rates: the spots are found in the same rounds they are counted on, so there is no baseline to test them against."""
    by_key = {r.key: r for r in rounds}
    plants = []
    for rd in readings:
        r = by_key[rd.key]
        if r.plant is None or r.carrier is None or rd.final_site is None:
            continue
        i = r.sample(r.plant[0])
        planter = str(r.carrier[max(i - 1, 0)]) or str(r.carrier[i])
        if planter in r.pos:
            # the plant's own site: a round read as "A, then B" planted on B, not on A
            plants.append((rd, planter, r.pos[planter][i][:2], r.regions[planter][i], r.plant[1] or rd.final_site))
    out = []
    for site in ("A", "B"):
        mine = [p for p in plants if p[4] == site]
        if not mine:
            continue
        labels = np.ones(len(mine), dtype=int) if len(mine) == 1 else fcluster(
            linkage(np.array([p[2] for p in mine]), "average"), t=config.TACTICS_PLANT_SPOT_EPS_U, criterion="distance")
        for num, (lab, _) in enumerate(Counter(labels.tolist()).most_common(), 1):
            spot = [p for p, l in zip(mine, labels) if l == lab]
            region = Counter(p[3] for p in spot).most_common(1)[0][0]
            x, y = np.mean([p[2] for p in spot], axis=0)
            planters = ", ".join(f"{who(pl)} {c}" for pl, c in Counter(p[1] for p in spot).most_common())
            # several spots share a region: the number and the centre (game units) tell them apart
            out.append(share("Plant spots", f"{site} plant spot {num} in {region} (around {x:.0f}, {y:.0f}; {planters})",
                             [(p[0].key, l == lab) for p, l in zip(mine, labels)]))
    return out


def _post_plant(rounds: list[TRound], readings: list[RoundReading], tmap: TacticalMap) -> list[Habit]:
    """Where the Ts hold POST_PLANT_SETTLE_DELAY_SEC after the plant: per site, the regions a living T stood in
    outside that site (someone is on the site after every plant, so "A planted: a T holds Bombsite A" says nothing).
    Descriptive rates (the three most held regions, picked from the same rounds)."""
    by_key = {r.key: r for r in rounds}
    out = []
    for site in ("A", "B"):
        planted = [rd for rd in readings if rd.final_site == site and rd.plant_t is not None]
        held: dict[str, set[str]] = {}
        for rd in planted:
            r = by_key[rd.key]
            i = r.sample(rd.plant_t + config.TACTICS_POST_PLANT_SETTLE_DELAY_SEC)
            held[rd.key] = {str(r.regions[p][i]) for p in r.players
                            if r.alive[p][i] and tmap.site_of_region(str(r.regions[p][i])) != site}
        for region, _ in Counter(reg for regs in held.values() for reg in regs).most_common(3):
            out.append(share("Post-plant", f"{site} planted: a T holds {region}",
                             [(rd.key, region in held[rd.key]) for rd in planted]))
    return out


def _utility_load(rounds: list[TRound], readings: list[RoundReading], who) -> list[Habit]:
    """Grenades a player throws before the plant per round, as 'threw at least one smoke' shares, against the
    team's average player (every player-round of the team pooled)."""
    by_key = {r.key: r for r in rounds}
    players = sorted({p for r in rounds for p in r.players})
    out = []
    for kind in ("smoke", "molotov", "flash"):
        per_player = {p: _threw(kind, p, [rd for rd in readings if p in by_key[rd.key].players], by_key)
                      for p in players}
        pooled = [ok for outcomes in per_player.values() for _, ok in outcomes]
        for p, outcomes in per_player.items():
            if any(ok for _, ok in outcomes):
                out.append(versus("Utility load", "utility", f"{who(p)} throws a {kind} before the plant", outcomes,
                                  sum(pooled) / len(pooled), "for the team's average player", 1))
    return out


def _threw(kind: str, p: str, mine: list[RoundReading], by_key: dict[str, TRound]) -> Outcomes:
    outcomes = []
    for rd in mine:
        end = rd.plant_t if rd.plant_t is not None else np.inf
        outcomes.append((rd.key, any(g.thrower == p and g.kind == kind and g.throw_t < end
                                     for g in by_key[rd.key].grenades)))
    return outcomes


def _team(readings: list[RoundReading]) -> list[Habit]:
    died = [rd for rd in readings if rd.primary is not None and rd.roles.entry_died]
    out = [share("Team", "the entry's death is traded", [(rd.key, rd.roles.traded_by is not None) for rd in died],
                 "rate")] if died else []
    for site in ("A", "B"):
        hits = [rd for rd in readings if rd.final_site == site]
        if hits:
            when = clock(float(np.median([rd.primary.hit_t for rd in hits])), None)
            out.append(share("Team", f"{site} hits: median hit {when}", [(rd.key, True) for rd in hits], "count"))
    first = [rd for rd in readings if rd.opening is not None]
    if first:
        when = clock(float(np.median([rd.opening.t for rd in first])), None)
        out.append(share("Team", f"first duel won (median first duel {when})",
                         [(rd.key, rd.opening.kind == "kill") for rd in first], "rate"))
    return out


def ct_habits(rounds: list[TRound], readings: list[CTReading], who) -> list[Habit]:
    """The team's CT side over the rounds it defended (design C): setups, stacks, rotations, retakes, pushes. All are
    descriptive rates (the modal setup is picked from the rounds it is counted on, with no baseline to beat)."""
    pairs = [(r, c) for r, c in zip(rounds, readings) if c.setup]
    out = []
    for kind in ROUND_TYPES:
        mine = [(r, c) for r, c in pairs if r.round_type_t == kind]
        if mine:
            modal, _ = Counter(c.setup for _, c in mine).most_common(1)[0]
            out.append(share("CT side", f"vs {kind} rounds: setup {modal} (A-Mid-B)", [(r.key, c.setup == modal) for r, c in mine]))
    stacked = [(r.key, max(int(x) for x in c.setup.split("-")[::2]) >= 4) for r, c in pairs]
    if stacked:
        out.append(share("CT side", "stack of 4+ on one site", stacked, "rate"))
    rotated = [(r, c) for r, c in zip(rounds, readings) if c.rotations]
    if rotated:
        when = clock(float(np.median([c.rotations[0].t for _, c in rotated])), None)
        out.append(share("CT side", f"a CT rotates (median first rotation {when})",
                         [(r.key, bool(c.rotations)) for r, c in zip(rounds, readings)], "rate"))
    planted = [(r, c) for r, c in zip(rounds, readings) if c.retake]
    if planted:
        out.append(share("CT side", "retake after a plant", [(r.key, c.retake["t"] is not None) for r, c in planted], "rate"))
        tried = [(r.key, c.retake["defused"]) for r, c in planted if c.retake["t"] is not None]
        if tried:
            out.append(share("CT side", "retake ends in a defuse", tried, "rate"))
    light = [(r.key, c.push) for r, c in zip(rounds, readings) if r.round_type_t in ("eco", "force")]
    if light:
        out.append(share("CT side", "anti-eco push against an eco / force", light, "rate"))
    return out


def roster_ct_habits(bundles: list, roster: set[str], geo, names: dict[str, str]) -> list[Habit]:
    """The roster's own CT rounds read on the CT side (setups, rotations, retakes, pushes)."""
    z = geo.tmap.site_zones()
    rounds = [r for b in bundles for r in team_ct_rounds(b, roster, geo, tag=b.demo_path.stem)]
    return ct_habits(rounds, [read_ct(r, geo, z) for r in rounds], lambda p: names.get(p, p))


def habits_text(habits: list[Habit]) -> str:
    """Stated habits and shown rates per section; the rest is counted (all of them are in the evidence file). A rate
    is shown, never stated: it describes, it claims nothing. Not stated means the rounds cannot tell a habit from its
    baseline, not that the team never does it."""
    lines = []
    for section in dict.fromkeys(h.section for h in habits):
        claims = [h for h in habits if h.section == section and h.kind == "habit"]
        rates = [h for h in habits if h.section == section and h.kind != "habit"]
        stated = sorted((h for h in claims if h.stated), key=lambda h: h.p_value)
        shown = [h for h in rates if h.stated]
        counts = ([f"{len(stated)} stated, {len(claims) - len(stated)} not stated"] if claims else []) + (
            [f"{len(shown)} shown, {len(rates) - len(shown)} on too few rounds"] if rates else [])
        lines.append(f"\n{section} ({'; '.join(counts)}):")
        lines += [f"  - {h.line()}" for h in stated + shown]
    return "\n".join(lines)
