"""Validation tooling (design section 9 steps 4 and 6): tune the five knobs on labels, check stability.

Tuning: at most the knobs in TACTICS_TUNE_GRID, one at a time in that order, each on its 3-value grid; the
value with the best hit-time plus commit agreement against the labels is kept before the next knob (the
design's coordinate pass). Only the TUNING demos may be given here: the hold-out is scored once, afterwards,
with --score. The result is printed as a recommendation; config.py is never edited.

Stability: the demos (in the order given, e.g. by date) are split in two halves, the team is fitted on each,
and the share of set plays (core match) and stated habits of the first half that reappear in the second is
reported against TACTICS_STABILITY_MIN_SHARE.
"""
from __future__ import annotations

from dataclasses import dataclass

from src import config
from src.layer2_round.demo_rounds import rosters, team_t_rounds
from src.layer3_reads.playbook import align_tokens, analyze_team, fit_team, same_set
from src.layer2_round.geometry import Geometry
from src.layer3_reads.habits import team_habits
from src.layer2_round.labels import engine_fields, load_labels
from src.layer2_round.model import TRound
from src.layer2_round.label_score import pairs, references, shares


@dataclass
class Team:
    stem: str                          # the labelled demo
    rounds: list[TRound]               # the team's T rounds in every given demo (keys "<demo>:<round>")
    refs: dict[int, dict]              # labels of the labelled demo's rounds


def labelled_teams(bundles: list, geo: Geometry, labeller: str | None) -> list[Team]:
    """Every team that plays T in a labelled demo, with its T rounds in all given demos (built once)."""
    out = []
    for b in bundles:
        refs = references(load_labels(b.demo_path.stem), labeller)
        if not refs:
            continue
        for roster in rosters(b).values():
            rounds = [r for o in bundles for r in team_t_rounds(o, set(roster), geo, tag=o.demo_path.stem)]
            out.append(Team(b.demo_path.stem, rounds, refs))
    return out


def objective(teams: list[Team], geo: Geometry) -> tuple[float, dict[str, tuple[int, int]]]:
    """Hit-time share plus commit share over every labelled round (leave-one-demo-out when possible)."""
    merged: dict[str, list] = {}
    for team in teams:
        pb = analyze_team(team.rounds, geo, lodo=True)
        sets = {s.id: s for s in pb.sets} | pb.fold_sets
        engine = {int(rd.key.rsplit(":", 1)[1]) - 1: engine_fields(rd, sets)
                  for rd in pb.readings if rd.key.rsplit(":", 1)[0] == team.stem}
        for key, rows in pairs(engine, team.refs).items():
            merged.setdefault(key, []).extend(rows)
    got = {s.name: (s.k, s.n) for s in shares(merged) if s.name in ("hit_t", "commit_t")}
    score = sum(k / n for k, n in got.values() if n)
    return score, got


def tune(teams: list[Team], geo: Geometry) -> list[str]:
    """The coordinate pass over TACTICS_TUNE_GRID; returns the report lines. config is restored afterwards."""
    original = {name: getattr(config, name) for name in config.TACTICS_TUNE_GRID}
    lines = [f"{'knob':<26}{'value':>8}{'hit':>10}{'commit':>10}{'score':>8}"]
    try:
        for name, grid in config.TACTICS_TUNE_GRID.items():
            results = []
            for value in grid:
                setattr(config, name, value)
                score, got = objective(teams, geo)
                results.append((score, value))
                lines.append(f"{name:<26}{value:>8}" + "".join(f"{_cell(got.get(k)):>10}" for k in ("hit_t", "commit_t"))
                             + f"{score:>8.3f}")
            best = max(results, key=lambda sv: (sv[0], sv[1] == original[name]))[1]   # ties keep the current value
            setattr(config, name, best)
            lines.append(f"  -> {name} = {best}" + (" (unchanged)" if best == original[name] else f" (was {original[name]})"))
    finally:
        chosen = {name: getattr(config, name) for name in original}
        for name, value in original.items():
            setattr(config, name, value)
    lines.append("Recommended (not written to config.py): " + ", ".join(f"{k} = {v}" for k, v in chosen.items()))
    return lines


def _cell(kn: tuple[int, int] | None) -> str:
    return "-" if not kn or not kn[1] else f"{kn[0]}/{kn[1]}"


def stability(first: list[TRound], second: list[TRound], geo: Geometry, names: dict[str, str]) -> list[str]:
    """Sets and stated habits fitted on the first half of a team's demos that reappear on the second half."""
    if not first or not second:
        return ["stability needs rounds in both halves (at least two demos)"]
    fits = []
    for rounds in (first, second):
        pb = analyze_team(rounds, geo)
        # only claims: descriptive rates (plant spots, post-plant, CT setups) are always "stated" and would
        # count as habits that reappear
        stated = {h.text for h in team_habits(rounds, pb.readings, pb.throws, pb.staples, names, geo.tmap)
                  if h.stated and h.kind == "habit"}
        fits.append((fit_team(rounds, geo)[0], stated))
    (fit1, hab1), (fit2, hab2) = fits
    sets2 = align_tokens(fit2, fit1).sets          # lineup names follow the first half (they are numbered by order)
    again = [s for s in fit1.sets if any(s.site == t.site and same_set(s.core, t.core) for t in sets2)]
    demos = lambda rs: len({r.key.rsplit(":", 1)[0] for r in rs})          # noqa: E731
    lines = [f"First half: {demos(first)} demos, {len(first)} rounds; second half: {demos(second)} demos, {len(second)} rounds."]
    for label, k, n in (("set plays", len(again), len(fit1.sets)), ("stated habits", len(hab1 & hab2), len(hab1))):
        verdict = "-" if not n else ("pass" if k / n >= config.TACTICS_STABILITY_MIN_SHARE else "FAIL")
        share = f"{k / n:.0%}" if n else "-"
        lines.append(f"{label} of the first half seen again: {k} of {n} ({share}; needs "
                     f"{config.TACTICS_STABILITY_MIN_SHARE:.0%}) {verdict}")
    lines += [f"  habit kept: {h}" for h in sorted(hab1 & hab2)]
    return lines
