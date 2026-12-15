"""The map's laws (designs/indicators_v2_design.md, section 4): what a sign by a checkpoint says about a side's state
on this map, learned on the POOL (every other team's rounds on the side, the scouted team's own left out), then
confirmed on the scouted team, a sample the law never saw. The confirmation is the law's held-out test.

  `states`      the Ys of a read (section 3): the scouted CTs' living players per group at their setup
                (FINDINGS_READ_DEFENDERS), the scouted Ts' site, a hit within FINDINGS_READ_SOON_SEC of the
                checkpoint, none for FINDINGS_READ_QUIET_SEC, a plan change. Each over the rounds still open.
  `scan`        per checkpoint, every sign of signs.py's vocabulary and its absence with FINDINGS_LAW_MIN_ROUNDS
                field rounds on both sides x every state, never a sign on its state's own ground (`circular`): the pooled 2 x 2, one-sided Fisher, a law at FINDINGS_LAW_P
                with FINDINGS_MIN_GAIN; in how many of the pool's teams it points the same way (`teams_up`).
  `confirm`     each law on the scouted team: one-sided, exact within its matches (stats.row), confirmed at
                FINDINGS_CONFIRM_P; q by BH over the laws of the side. The pooled Fisher is kept as `p_fisher`.
  `departures`  for EVERY law, confirmed or not: the team's rate in the cell against the pool's (Fisher, two-sided),
                BH over the laws only; `breaks` at FINDINGS_READ_MAX_Q.
  `roots`       laws that are one statement get one root: the same sign at another checkpoint or for another state
                (a law and its mirror "no X -> not Y"), and signs whose rounds are the same as the root's
                strongest law's (an area's under its group's: Jaccard FINDINGS_ROOT_OVERLAP of the rounds with the
                sign, and of the rounds without it).
  `build`       all of it; `write` the file maplaws_<map>_<side>.json (per map and side, reusable: `left_out` names
                the team whose rounds it never read).

    python -m src.layer3_reads.findings.laws data/*.dem --roster r.txt --facts facts.json --side CT --out dir
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import fisher_exact, hypergeom

from src import config
from src.layer3_reads.findings import signs as sg
from src.layer3_reads.findings import stats
from src.layer3_reads.findings.frame import Frame, from_facts
from src.layer3_reads.playmatch.result import read_roster


@dataclass
class Table:
    """The rounds of one frame still open at W: `x` (sign, absent) -> per round; `y` state -> per round."""
    w: float
    rows: pd.DataFrame
    x: dict[tuple[str, bool], np.ndarray]
    y: dict[str, np.ndarray]


@dataclass
class Scan:
    """One side's laws: per checkpoint the pool's and the team's tables, the pairs tested, the laws."""
    side: str
    map_name: str
    team: dict[float, Table]
    field: dict[float, Table]
    tested: dict[float, int] = field(default_factory=dict)
    laws: list[dict] = field(default_factory=list)
    groups: dict[str, str] = field(default_factory=dict)


def _defender_id(group: str, lo: int | None, hi: int | None) -> str:
    return f"{group}>={lo}" if lo is not None else f"{group}<={hi}"


def state_specs(side: str) -> dict[str, dict]:
    """State id -> {y: the card's Y (model: cls, value, min / max / sec, plan), negated, mirror: the id of its
    complement or None}. A negated state counts the rounds WITHOUT the Y's phrase ("hit within 15 s")."""
    if side == "CT":
        ids = {_defender_id(*d) for d in config.FINDINGS_READ_DEFENDERS}
        out = {}
        for g, lo, hi in config.FINDINGS_READ_DEFENDERS:
            mirror = _defender_id(g, None, lo - 1) if lo is not None else _defender_id(g, hi + 1, None)
            y = {"cls": "defenders", "value": g, "plan": True} | ({"min": lo} if lo is not None else {"max": hi})
            out[_defender_id(g, lo, hi)] = {"y": y, "negated": False, "mirror": mirror if mirror in ids else None}
        return out
    soon, quiet = int(config.FINDINGS_READ_SOON_SEC), int(config.FINDINGS_READ_QUIET_SEC)
    pace = {"cls": "pace", "value": "no_hit_for", "plan": True}
    return {"site A": {"y": {"cls": "site", "value": "A", "plan": False}, "negated": False, "mirror": None},
            "site B": {"y": {"cls": "site", "value": "B", "plan": False}, "negated": False, "mirror": None},
            "soon": {"y": pace | {"sec": soon}, "negated": True, "mirror": None},
            "quiet": {"y": pace | {"sec": quiet}, "negated": False, "mirror": None},
            "plan change": {"y": {"cls": "plan_change", "value": "", "plan": False}, "negated": False,
                            "mirror": None}}


def states(side: str, rows: pd.DataFrame, w: float) -> dict[str, np.ndarray]:
    """State id -> per row, the state holds (module doc). A CT round without a setup count holds none."""
    if side == "CT":
        out = {}
        for g, lo, hi in config.FINDINGS_READ_DEFENDERS:
            n = rows[f"n_{g}"].to_numpy(float)
            out[_defender_id(g, lo, hi)] = (n >= lo) if lo is not None else (n <= hi)
        return out
    hit, site = rows["hit_t"].to_numpy(float), rows["hit_site"].to_numpy(object)
    return {"site A": site == "A", "site B": site == "B", "soon": hit <= w + config.FINDINGS_READ_SOON_SEC,
            "quiet": ~(hit < w + config.FINDINGS_READ_QUIET_SEC),
            "plan change": rows["plan_change"].notna().to_numpy()}


def table(rows: pd.DataFrame, firsts: dict[str, dict[str, float]], side: str, w: float, vocab: list[str]) -> Table:
    live = rows[sg.open_at(rows, w)].reset_index(drop=True)
    return Table(w, live, sg.columns(firsts, live, w, vocab), states(side, live, w))


def cell(x: np.ndarray, y: np.ndarray) -> dict:
    return {"k": int((x & y).sum()), "n": int(x.sum()), "k0": int((~x & y).sum()), "n0": int((~x).sum())}


def fisher_greater(c: dict) -> float:
    """One-sided Fisher of the 2 x 2 `c`: the rate with X above the rate without."""
    return float(hypergeom.sf(c["k"] - 1, c["n"] + c["n0"], c["k"] + c["k0"], c["n"]))


def gain(c: dict) -> float:
    return c["k"] / c["n"] - c["k0"] / c["n0"] if c["n"] and c["n0"] else 0.0


def law_id(w: float, sign: str, absent: bool, state: str) -> str:
    return f"{w:g}|{'no ' if absent else ''}{sign}|{state}"


def circular(sign: str, state: str, side: str, groups: dict[str, str]) -> bool:
    """A sign on the ground its state counts (a group's defenders, a site's hit): it watches the Y, it does not
    announce it ("two heard in Middle -> two hold Mid", "no steps in Donut -> at most one on A"). Never asked."""
    y = state_specs(side)[state]["y"]
    return y["cls"] in ("defenders", "site") and sg.on_ground(sign, y["value"], groups)


def _pool_laws(f: Table, side: str, groups: dict[str, str]) -> tuple[int, list[dict]]:
    """The pairs tested on the pool at one checkpoint and the laws among them (no circular pair)."""
    need, tested, out = config.FINDINGS_LAW_MIN_ROUNDS, 0, []
    for (sign, absent), x in f.x.items():
        if x.sum() < need or (~x).sum() < need:
            continue
        for state, y in f.y.items():
            if circular(sign, state, side, groups):
                continue
            tested += 1
            c = cell(x, y)
            p = fisher_greater(c)
            if p <= config.FINDINGS_LAW_P and gain(c) >= config.FINDINGS_MIN_GAIN - 1e-9:
                by_team = stats.by_match(x, y, f.rows["team"].to_numpy(object), 1)
                out.append({"id": law_id(f.w, sign, absent, state), "w": f.w, "sign": sign, "absent": absent,
                            "state": state, "field": c, "p_field": p, "teams": by_team["matches"],
                            "teams_up": by_team["up"]})
    return tested, out


def confirm(law: dict, t: Table) -> None:
    """The law on the scouted team (module doc), in place: its cell, p within matches, the matches in the
    direction, `confirmed`; and its departure's p (the team's cell against the pool's)."""
    x, y = t.x[(law["sign"], law["absent"])], t.y[law["state"]]
    r = stats.row(None, x, y, t.rows["match"].to_numpy(object), "greater")
    c, f = cell(x, y), law["field"]
    law |= {"team": c, "p": r["p"], "p_fisher": fisher_greater(c) if c["n"] and c["n0"] else 1.0,
            "matches": r["matches"], "up": r["up"],
            "confirmed": bool(c["n"] and c["n0"] and r["p"] <= config.FINDINGS_CONFIRM_P and gain(c) > 0),
            "depart_p": float(fisher_exact([[c["k"], c["n"] - c["k"]], [f["k"], f["n"] - f["k"]]])[1])}


def scan(team: pd.DataFrame, pool: pd.DataFrame, s: sg.Signs) -> Scan:
    """The laws of the side over every checkpoint: learned on `pool`, confirmed on `team`, q and departures."""
    vocab = sg.vocabulary(s.field, s.team)
    out = Scan(s.side, s.map_name, {}, {}, groups=s.groups)
    for w in config.FINDINGS_CHECKPOINTS_SEC:
        out.team[w] = table(team, s.team, s.side, w, vocab)
        out.field[w] = table(pool, s.field, s.side, w, vocab)
        out.tested[w], laws = _pool_laws(out.field[w], s.side, s.groups)
        for law in laws:
            confirm(law, out.team[w])
        out.laws += laws
    if out.laws:
        q = stats.bh(np.array([x["p"] for x in out.laws]))
        dq = stats.bh(np.array([x["depart_p"] for x in out.laws]))
        for law, a, b in zip(out.laws, q, dq):
            law |= {"q": float(a), "family_n": len(out.laws), "depart_q": float(b),
                    "breaks": bool(b <= config.FINDINGS_READ_MAX_Q)}
    return out


def rounds_with(s: sg.Signs, sign: str, w: float) -> frozenset[str]:
    """The rounds, team and pool, whose reader perceived `sign` by W: what `roots` compares."""
    return frozenset(k for f in (s.team, s.field) for k, r in f.items() if r.get(sign, np.inf) <= w)


def _jaccard(a: frozenset, b: frozenset) -> float:
    return len(a & b) / len(a | b) if a | b else 1.0


def roots(items: list[dict], s: sg.Signs) -> list[list[dict]]:
    """`items` (laws or reads: each {sign, w, ...}, strongest first) grouped into roots (module doc): an item joins
    the first root whose HEAD (its first item) has the same sign, a more general or a more specific one
    (signs.related), or whose head's forms have the same rounds as it, both the rounds with the sign and the rounds
    without it (so two signs that are nearly always there are not one sign); else it heads a new root. No chaining
    through an unrelated sign."""
    every = frozenset(s.team) | frozenset(s.field)
    out: list[tuple[str, list[frozenset], list[dict]]] = []
    for x in items:
        mine = rounds_with(s, x["sign"], x["w"])
        for head, forms, group in out:
            kin = sg.related(head, x["sign"])
            if kin or any(min(_jaccard(mine, f), _jaccard(every - mine, every - f)) >= config.FINDINGS_ROOT_OVERLAP
                          for f in forms):
                group.append(x)
                if kin:
                    forms.append(mine)
                break
        else:
            out.append((x["sign"], [mine], [x]))
    return [group for _, _, group in out]


def build(demos: list[Path], roster: set[str], side: str, facts: Frame | Path) -> tuple[Scan, sg.Signs]:
    """The side's laws from the demos' cached occurrences and the round frame (`facts`: the frame, or the path of
    the team's facts.json)."""
    team, pool = (facts if isinstance(facts, Frame) else from_facts(facts))(side)
    s = sg.load(demos, roster, side)
    out = scan(team, pool, s)
    # a law and its mirror share one p: the rarer branch first (it is the news: "no flash", not "a flash")
    out.laws.sort(key=lambda x: (not x["confirmed"], round(x["p"], 6), x["team"]["n"], x["p_field"]))
    for n, group in enumerate(roots(out.laws, s)):
        for law in group:
            law["root"] = n
    return out, s


def payload(sc: Scan, left_out: str) -> dict:
    """maplaws_<map>_<side>.json: the laws with what the pool was, what was tested and what chance would give."""
    pool = sc.field[config.FINDINGS_CHECKPOINTS_SEC[0]].rows
    per = {f"{w:g}": {"tested": n, "by_chance": round(n * config.FINDINGS_LAW_P, 1),
                      "laws": sum(x["w"] == w for x in sc.laws),
                      "confirmed": sum(x["w"] == w and x["confirmed"] for x in sc.laws)}
           for w, n in sc.tested.items()}
    return {"map": sc.map_name, "side": sc.side, "left_out": left_out,
            "pool": {"teams": sorted(set(pool["team"])), "rounds": int(len(sc.field[min(sc.field)].rows))},
            "checkpoints": per, "roots": len({x["root"] for x in sc.laws}),
            "confirmed_roots": len({x["root"] for x in sc.laws if x["confirmed"]}), "laws": sc.laws}


def write(sc: Scan, left_out: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"maplaws_{sc.map_name.removeprefix('de_')}_{sc.side}.json"
    path.write_text(json.dumps(payload(sc, left_out), indent=1), encoding="utf-8")
    return path


def _count(c: dict) -> str:
    return f"{c['k']} of {c['n']} against {c['k0']} of {c['n0']}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.layer3_reads.findings.laws", description=__doc__.split("\n\n")[0])
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True)
    ap.add_argument("--facts", type=Path, required=True, help="the team's results/general/facts.json (the frame)")
    ap.add_argument("--side", choices=("T", "CT"), required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--name", default="the team")
    a = ap.parse_args(argv)
    sc, _ = build(a.demos, read_roster(a.roster), a.side, a.facts)
    doc = payload(sc, a.name)
    for w, c in doc["checkpoints"].items():
        print(f"{a.side} at {w} s: {c['tested']} pairs on the pool, {c['laws']} laws ({c['by_chance']} by chance), "
              f"{c['confirmed']} confirmed on {a.name}")
    for x in sc.laws:
        mark = "confirmed" if x["confirmed"] else "breaks" if x["breaks"] else "-"
        print(f"  root {x['root']:>2} {x['id']:<44} pool {_count(x['field'])} p {x['p_field']:.4f} "
              f"({x['teams_up']} of {x['teams']} teams) | {a.name} {_count(x['team'])} p {x['p']:.4f} "
              f"q {x['q']:.3f} | apart q {x['depart_q']:.2f} {mark}")
    print(f"{doc['roots']} roots, {doc['confirmed_roots']} confirmed -> {write(sc, a.name, a.out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
