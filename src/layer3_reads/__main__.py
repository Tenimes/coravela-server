r"""Run the tactics engine on real demos of one team.

    python -m src.layer3_reads data/a.dem data/b.dem --team starts_T
    python -m src.layer3_reads data/*.dem --roster 7656119...,7656119...,7656119...
    python -m src.layer3_reads data/a.dem --check          # step 0: is this demo's data good enough for layer 2?
    python -m src.layer3_reads data/*.dem --score          # the engine against the hand labels (output/labels)
    python -m src.layer3_reads data/tune*.dem --tune       # design step 4: the five knobs on the tuning demos' labels
    python -m src.layer3_reads data/*.dem --team starts_T --stability   # first vs second half of the demos
    python -m src.layer3_reads data/*fut*.dem --roster ... --strats-key designs/fut_strat_answer_keys.json
                                                      # the report's plays (strats.py) against hand groupings

--team picks a roster from the FIRST demo (the team that starts T or CT there); --roster names the
players directly (three of five in common is enough in later demos). Prints the team's playbook and
two lines per T round. All demos must be on the same map.
"""
from __future__ import annotations

import argparse
import json
import sys

from src.pipeline import audit_demo, load_demo_bundle
from src.layer2_round.demo_rounds import player_names, rosters, team_t_rounds
from src.layer3_reads.consistency_audit import audit
from src.layer3_reads.playbook import analyze_team
from src.layer3_reads.demo_feed import demo_feed
from src.layer2_round.labels import load_labels
from src.layer3_reads.label_tuning import labelled_teams, stability, tune
from src.layer3_reads.evidence import write_evidence
from src.layer2_round.geometry import nav_geometry
from src.layer3_reads.habits import habits_text, roster_ct_habits, team_habits
from src.layer3_reads.round_text import ct_text, playbook_summary, round_lines, story_lines
from src.layer3_reads import live_prediction, site_prediction
from src.layer2_round.data_check import run_step0
from src.layer3_reads.strats import attempt_from_reading, group_strats
from src.layer2_round.tactical_map import load_tactical_map
from src.layer2_round.label_score import grouping_agreement, irr, pairs, references, report, shares


def _args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="python -m src.layer3_reads", description="T-side playbook of one team")
    ap.add_argument("demos", nargs="+")
    who = ap.add_mutually_exclusive_group(required=True)
    who.add_argument("--team", choices=["starts_T", "starts_CT"], help="roster taken from the first demo")
    who.add_argument("--roster", help="comma-separated steamids")
    who.add_argument("--check", action="store_true", help="step 0: check each demo's data for layer 2, then stop")
    who.add_argument("--score", action="store_true", help="compare the engine with the hand labels in output/labels")
    who.add_argument("--tune", action="store_true", help="tune the five knobs on the labels of these (tuning) demos")
    ap.add_argument("--labeller", help="--score: reference labeller when a round has several and none is 'consensus'")
    ap.add_argument("--stability", action="store_true", help="with --team/--roster: first vs second half of the demos")
    ap.add_argument("--evidence", help="write every habit and every round's printed fields with their evidence (JSON)")
    ap.add_argument("--audit", action="store_true",
                    help="with --team/--roster: check the readings are possible (audit.py) and list the rounds that are not")
    ap.add_argument("--predict", action="store_true",
                    help="with --team/--roster: leave one demo out, predict each round's site (site_prediction.py) vs the baseline")
    ap.add_argument("--strats-key", help="with --team/--roster: score the report's plays against hand groupings (JSON)")
    ap.add_argument("--in-sample", action="store_true",
                    help="read every demo with the fit on all demos (default with 2+ demos: leave-one-demo-out)")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _args(sys.argv[1:] if argv is None else argv)
    if args.check:
        return _check(args.demos)
    if args.score:
        return _score(args.demos, args.labeller, not args.in_sample)
    if args.tune:
        return _tune(args.demos, args.labeller)
    bundles = [load_demo_bundle(d) for d in args.demos]
    maps = {b.map_name for b in bundles}
    if len(maps) != 1:
        print(f"demos are on different maps: {sorted(maps)}")
        return 1
    geo = nav_geometry(load_tactical_map(maps.pop()))
    roster = set(rosters(bundles[0])[args.team]) if args.team else set(args.roster.split(","))
    rounds = [r for b in bundles for r in team_t_rounds(b, roster, geo, tag=b.demo_path.stem)]
    if not rounds:
        print("no T rounds found for this roster")
        return 1
    names = player_names(bundles)
    if args.stability:
        half = len(bundles) // 2
        first, second = ([r for r in rounds if r.key.rsplit(":", 1)[0] in {b.demo_path.stem for b in part}]
                         for part in (bundles[:half], bundles[half:]))
        print("\n".join(stability(first, second, geo, names)))
        return 0
    pb = analyze_team(rounds, geo, lodo=not args.in_sample)
    if args.strats_key:
        return _strats_key(args.strats_key, pb, rounds, geo)
    if args.audit:
        return _audit(pb, rounds, geo)
    if args.predict:
        by = {r.key: r for r in rounds}
        rows = site_prediction.known(rounds, [attempt_from_reading(rd, by[rd.key].round_type_t, geo.tmap, by[rd.key])
                                      for rd in pb.readings])
        for name, m in site_prediction.score(rows).items():
            print(f"{name}: {m}")
        attempts = [attempt_from_reading(rd, by[rd.key].round_type_t, geo.tmap, by[rd.key]) for rd in pb.readings]
        for row in live_prediction.score(live_prediction.snapshots(rounds, attempts, geo.tmap), geo.tmap):
            print(f"live read at {row['t']:.0f} s: {row}")
        return 0
    print(playbook_summary(pb))
    habits = (team_habits(rounds, pb.readings, pb.throws, pb.staples, names, geo.tmap)
              + roster_ct_habits(bundles, roster, geo, names))
    print(habits_text(habits))
    sets = {s.id: s for s in pb.sets} | pb.fold_sets
    if args.evidence:
        write_evidence(args.evidence, pb, habits, sets, names)
        print(f"\nevidence written to {args.evidence}")
    for rd in pb.readings:
        line1, line2 = round_lines(rd, names, sets)
        line3 = ct_text(rd, names)
        print(f"\n{rd.key}\n  {line1}" + "".join(f"\n  {x}" for x in (line2, line3) if x))
        print("".join(f"\n    {i}. {step}" for i, step in enumerate(story_lines(rd, names), 1)))
    return 0


def _audit(pb, rounds: list, geo) -> int:
    """audit.py over the team's readings; exit code 1 when any round fails a check."""
    by = {r.key: r for r in rounds}
    attempts = [attempt_from_reading(rd, by[rd.key].round_type_t, geo.tmap, by[rd.key]) for rd in pb.readings]
    strats, loose = group_strats(attempts)
    found = audit(rounds, pb.readings, attempts, strats, loose)
    for check, keys in found.items():
        print(f"{check}: {'ok' if not keys else f'{len(keys)} rounds: ' + ', '.join(keys)}")
    return 1 if any(found.values()) else 0


def _strats_key(path: str, pb, rounds: list, geo) -> int:
    """The report's plays (strats.py) against each reviewer's hand grouping, pair by pair, on the rounds both
    have; the reviewers against each other give the ceiling."""
    types = {r.key: r.round_type_t for r in rounds}
    strats, _ = group_strats([attempt_from_reading(rd, types[rd.key], geo.tmap) for rd in pb.readings])
    hits = {rd.key for rd in pb.readings if rd.primary is not None}
    engine = {k: None for k in hits} | {a.key: s.id for s in strats for a in s.rounds}
    reviewers = {name: {k: None for k in hits} | {k: f"{name} {i}" for i, g in enumerate(groups) for k in g["rounds"]}
                 for name, groups in json.loads(open(path, encoding="utf-8").read())["reviewers"].items()}
    missing = {k for ref in reviewers.values() for k in ref} - hits
    if missing:
        print(f"{len(missing)} answer-key rounds have no site hit here (round numbering?): {sorted(missing)[:5]}")
    names = sorted(reviewers)
    for name in names:
        g = grouping_agreement(engine, reviewers[name])
        print(f"plays vs {name}: {g['rounds']} rounds, pair precision {g['precision']:.2f}, recall {g['recall']:.2f}, "
              f"adjusted Rand {g['ari']:.2f}")
    for a, b in zip(names, names[1:]):
        g = grouping_agreement(reviewers[a], reviewers[b])
        print(f"{a} vs {b} (the ceiling): adjusted Rand {g['ari']:.2f}")
    return 0


def _tune(demos: list[str], labeller: str | None) -> int:
    bundles = [load_demo_bundle(d) for d in demos]
    geo = nav_geometry(load_tactical_map(bundles[0].map_name))
    teams = labelled_teams([b for b in bundles if b.map_name == bundles[0].map_name], geo, labeller)
    if not teams:
        print("no labelled rounds in these demos: label rounds in the replay's Tactics tab first")
        return 1
    print("\n".join(tune(teams, geo)))
    return 0


def _score(demos: list[str], labeller: str | None, lodo: bool) -> int:
    """The engine's readings of every labelled round of the given demos against the labels (validate.py); with
    `lodo` a labelled demo is read with a fit on the team's rounds in the other demos given."""
    merged: dict[str, list] = {}
    files = []
    bundles = [load_demo_bundle(d) for d in demos]
    for bundle in bundles:
        label_file = load_labels(bundle.demo_path.stem)
        if not label_file["rounds"]:
            print(f"{bundle.demo_path.name}: no labels yet")
            continue
        files.append(label_file)
        others = [b for b in bundles if b is not bundle and b.map_name == bundle.map_name] if lodo else []
        engine = {rnd: entry["fields"] for rnd, entry in demo_feed(bundle, others).items()}
        for key, rows in pairs(engine, references(label_file, labeller)).items():
            merged.setdefault(key, []).extend(rows)
    if not files:
        print("no labelled rounds: label rounds in the replay's Tactics tab first")
        return 1
    print(report(shares(merged), irr(files)))
    return 0


def _check(demos: list[str]) -> int:
    """Step 0 on every demo; exit code 1 when any demo has a STOP."""
    stops = 0
    for demo in demos:
        bundle = load_demo_bundle(demo)
        report = run_step0(bundle, audit_demo(demo), load_tactical_map(bundle.map_name))
        print(report.text())
        stops += report.stops
    return 1 if stops else 0


if __name__ == "__main__":
    sys.exit(main())
