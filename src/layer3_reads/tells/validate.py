r"""Does the tell engine find real things? Everything is fitted on every match but one and counted on the one left out,
then the same again with each round's outcome (its events, plant and result) handed to another round of its match:
nothing real to find there.

    python -m src.layer3_reads.tells.validate data/*.dem --roster roster.txt [--part reads|leads|calibration] [--runs 100]

reads        each read (the fixed questions) answered on the other matches with TELLS_READ_SOLID_ROUNDS rounds or more:
             on the left-out match, how often its answer came (O) against the rate it was found with (P) and the
             team's base rate (B), and the Brier score of the read's rate against the base rate's.
leads        the open search on the other matches: its leads (false-discovery rate TELLS_LEAD_Q or lower, not obvious),
             counted on the left-out match: went there (O) against the CTs' knowledge (E) and against what follows
             that moment of a round anyway (S, the shuffled expectation).
calibration  the baseline on shuffled rounds: every cue with TELLS_JUDGE_MIN_ROUNDS rounds, observed against expected
             per class; near 1 means the baseline's "expected" can be quoted.
"""
from __future__ import annotations

import argparse
import copy
from pathlib import Path

import numpy as np

from src import config
from src.pipeline import load_demo_bundle
from src.layer1_states.engine import compute_macrostates
from src.layer3_reads.tells.inputs import RoundInputs, demo_inputs
from src.layer3_reads.tells.reads import reads, rows_of
from src.layer3_reads.tells.lead_search import search, table


def shuffled(rounds: list[RoundInputs], seed: int) -> list[RoundInputs]:
    """The rounds with each one's outcome (events, plant, result) handed to another round of the same match."""
    rng = np.random.default_rng(seed)
    out = copy.deepcopy(rounds)
    by: dict[str, list[int]] = {}
    for i, r in enumerate(out):
        by.setdefault(r.match, []).append(i)
    what = [(r.events, r.site, r.won, r.proof) for r in rounds]
    for idx in by.values():
        for a, b in zip(idx, rng.permutation(idx)):
            out[a].events, out[a].site, out[a].won, out[a].proof = copy.deepcopy(what[b])
    return out


def reads_left_out(rounds: list[RoundInputs], field: list[RoundInputs]) -> dict:
    """Every read with TELLS_READ_SOLID_ROUNDS rounds on the other matches, on the left-out match: O, P, B, Brier."""
    o = p = b = n = 0.0
    brier_read = brier_base = 0.0
    for name in sorted({r.match for r in rounds}):
        train = [r for r in rounds if r.match != name]
        test = rows_of([r for r in rounds if r.match == name])
        for x in reads(train, field):
            if x["n"] < config.TELLS_READ_SOLID_ROUNDS or x["answer"] == "none":
                continue
            rows = test.get((x["family"], x["variant"]), [])
            hit = np.array([r.answer == x["answer"] for r in rows], dtype=float)
            if not len(hit):
                continue
            rate = x["shrunk"]
            o, p, b, n = o + hit.sum(), p + rate * len(hit), b + x["base"] * len(hit), n + len(hit)
            brier_read += float(((hit - rate) ** 2).sum())
            brier_base += float(((hit - x["base"]) ** 2).sum())
    return {"rows": int(n), "O": int(o), "P": round(p, 1), "B": round(b, 1),
            "brier_skill": round(1 - brier_read / brier_base, 3) if brier_base else float("nan")}


def leads_left_out(rounds: list[RoundInputs], runs: int) -> dict:
    """The open search's leads found without each match, counted on that match."""
    full = table(rounds)
    shuf = [table(shuffled(rounds, s)) for s in range(3)]
    o = e = s = n = k = 0.0
    for m, name in enumerate(sorted({r.match for r in rounds})):
        tells, _ = search([r for r in rounds if r.match != name], runs, held=False)
        for t in tells:
            if t["q"] > config.TELLS_LEAD_Q or t["obvious"] or t["cue"] not in full.cues:
                continue
            c = full.cues.index(t["cue"])
            rows = np.flatnonzero(full.row_cue == c)
            rows = rows[full.match[full.row_rnd[rows]] == m]
            if t["sign"] < 0:
                rows = rows[full.y[t["cls"]][1][rows] < len(full.dirs)]
            if not len(rows):
                continue
            d = full.dirs.index(t["dir"])
            k += 1
            o += float((full.y[t["cls"]][1][rows] == d).sum())
            e += float(full.expect[t["cls"]][rows, d].sum())
            s += float(np.mean([(sh.y[t["cls"]][1][rows] == d).sum() for sh in shuf]))
            n += len(rows)
    return {"leads": int(k), "rows": int(n), "O": int(o), "E": round(e, 1), "S": round(s, 1)}


def calibration(rounds: list[RoundInputs], seeds: int = 5) -> dict:
    """Observed against the baseline's expected, per class, over every cue row, on shuffled rounds."""
    out: dict[str, list[float]] = {}
    for seed in range(seeds):
        tb = table(shuffled(rounds, seed))
        for cls in config.TELLS_CLASSES:
            y, ex = tb.y[cls][1], tb.expect[cls]
            for d in range(len(tb.dirs)):
                acc = out.setdefault(cls, [0.0, 0.0])
                acc[0] += float((y == d).sum())
                acc[1] += float(ex[:, d].sum())
    return {cls: round(v[0] / v[1], 3) if v[1] else float("nan") for cls, v in out.items()}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True)
    ap.add_argument("--runs", type=int, default=100)
    ap.add_argument("--part", choices=["reads", "leads", "calibration"], default="reads")
    args = ap.parse_args()
    roster = {s.strip() for s in args.roster.read_text().replace("\n", ",").split(",") if s.strip()}
    rounds, field = [], []
    for path in args.demos:
        bundle = load_demo_bundle(path)
        mv = compute_macrostates(bundle)[0]
        rounds += demo_inputs(bundle, mv, roster)
        field += demo_inputs(bundle, mv, roster, field=True)
    if len({r.match for r in rounds}) < 3:
        raise SystemExit("needs at least three matches: each fit leaves one out and fits across the rest")
    for label, rs in (("real", rounds), ("shuffled", shuffled(rounds, 7))):
        if args.part == "reads":
            print(label, reads_left_out(rs, field))
        elif args.part == "leads":
            print(label, leads_left_out(rs, args.runs))
        elif label == "real":
            print("baseline on shuffled rounds, observed / expected per class:", calibration(rounds))


if __name__ == "__main__":
    main()
