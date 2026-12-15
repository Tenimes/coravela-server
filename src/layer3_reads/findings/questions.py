"""The coach's questions, answered (designs/coach_questions.md): the fixed list per Indicators tab, each one share of
the team's rounds against the other teams' (or against the team's own rounds otherwise), with the findings' statistics
core (stats.row: exact within matches, the matches in the direction; BH within one tab's questions of one side).
Nothing is searched and nothing is dropped: every question of a tab is in the result with its counts and a level.

    python -m src.layer3_reads.findings.questions --facts facts.json --side CT --out dir
        [--pushes ct_pushes_CT.json] [--plan-changes plan_changes_T.json] [--map ancient] [--name FUT]

writes `questions_<side>.json`: {side, team, map, built, config, rounds, field_rounds, matches, levels, tabs: {tab:
[answer]}}, tabs findings / plays / economy / pushing (CT) / plan-changes (T), the app's Indicators tabs. An answer:

    id ask kind       the question's id and short words ({eco}, {B}, {flash}: symbols the page draws), share|cond|who
    level verdict     LEVELS and three words for it ("more than other teams")
    k n               the team's rounds of the situation with the behaviour (cond: of the rounds with X)
    k0 n0             cond: the rounds without X ("otherwise")
    fk fn fk0 fn0     the other teams' same counts (None when there is no comparison)
    name              who: the top player or place; a top-place share: the place
    p q family_n matches up     the luck check, BH within the tab, the matches that can say and those in the direction
    note              why it is not measured, or what the count leaves out
    rounds            {yes: [[key, t]], no: [[key, t]]}: the team's rounds to watch, with and without the behaviour

A question is a function of the side's Data (questions_data.py) returning a Spec; the lists are in questions_list.py."""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binom

from src import config
from src.layer3_reads.findings import stats
from src.layer3_reads.findings.questions_data import Data, load

FINDING, LEAD, SAME, FEW, COUNT, NOT_MEASURED = "Finding", "Lead", "Not in their data", "Too few rounds", "Count", \
    "Not measured"
LEVELS = (FINDING, LEAD, SAME, COUNT, FEW, NOT_MEASURED)
TABS = {"T": ("findings", "plays", "economy", "plan-changes"), "CT": ("findings", "plays", "economy", "pushing")}
CONFIG = ("QUESTIONS_MIN_ROUNDS", "QUESTIONS_Q", "QUESTIONS_LEAD_P", "QUESTIONS_MIN_GAIN", "QUESTIONS_MIN_MATCH_SHARE",
          "QUESTIONS_MIN_MATCHES", "FINDINGS_FAST_HIT_SEC", "FINDINGS_SLOW_HIT_SEC")


@dataclass
class Spec:
    """What one question counts: rows `df` (who, match, key and maybe t), the situation `pop`, the behaviour `y`;
    `x` makes it conditional (with X against without); `col` makes it a "who" (the top value of the column among the
    team's rows); `cands` the choices a named top was picked from (its p is multiplied by it); `field` False when the
    other teams cannot be counted the same way; `why` set: not measured, with the reason."""
    df: pd.DataFrame | None = None
    y: pd.Series | None = None
    pop: pd.Series | None = None
    x: pd.Series | None = None
    col: str | None = None
    cands: int = 1
    field: bool = True
    name: str | None = None
    note: str = ""
    why: str = ""


@dataclass
class Question:
    id: str
    tab: str
    ask: str
    fn: object                                   # Data -> Spec
    sides: tuple = ("T", "CT")


def _b(s: pd.Series | np.ndarray | None, n: int) -> np.ndarray:
    if s is None:
        return np.ones(n, dtype=bool)
    a = pd.Series(np.asarray(s, dtype=object))
    return a.where(a.notna(), False).astype(bool).to_numpy()


def _watch(df: pd.DataFrame, mask: np.ndarray) -> list[list]:
    t = df["t"].to_numpy(float) if "t" in df else np.zeros(len(df))
    seen = dict.fromkeys((k, round(float(v), 1) if np.isfinite(v) else 0.0) for k, v in zip(df["key"][mask], t[mask]))
    return [list(kv) for kv in seen]


def _share(s: Spec) -> dict:
    df = s.df.reset_index(drop=True)
    pop, y = _b(s.pop, len(df)), _b(s.y, len(df))
    team = (df["who"] == "team").to_numpy() & pop
    fld = (df["who"] == "field").to_numpy() & pop
    out = {"kind": "share", "k": int((team & y).sum()), "n": int(team.sum()), "name": s.name,
           "rounds": {"yes": _watch(df, team & y), "no": _watch(df, team & ~y)}}
    if not s.field or not fld.sum() or not team.sum():
        return out
    r = stats.row(None, team[pop], y[pop], df["match"].to_numpy(object)[pop])
    return out | {"fk": int((fld & y).sum()), "fn": int(fld.sum()), "p": min(1.0, r["p"] * s.cands),
                  "gain": r["gain"], "matches": r["matches"], "up": r["up"]}


def _cond(s: Spec) -> dict:
    df = s.df.reset_index(drop=True)
    pop, y, x = _b(s.pop, len(df)), _b(s.y, len(df)), _b(s.x, len(df))
    team = (df["who"] == "team").to_numpy() & pop
    fld = (df["who"] == "field").to_numpy() & pop
    r = stats.row(None, x[team], y[team], df["match"].to_numpy(object)[team])
    out = {"kind": "cond", "k": r["k"], "n": r["n"], "k0": r["k0"], "n0": r["n0"], "name": s.name,
           "rounds": {"yes": _watch(df, team & x & y), "no": _watch(df, team & x & ~y)}}
    if r["n"] and r["n0"]:
        out |= {"p": r["p"], "gain": r["gain"], "matches": r["matches"], "up": r["up"]}
    if s.field and fld.sum():
        out |= {"fk": int((fld & x & y).sum()), "fn": int((fld & x).sum()), "fk0": int((fld & ~x & y).sum()),
                "fn0": int((fld & ~x).sum())}
    return out


def _who(s: Spec) -> dict:
    df = s.df.reset_index(drop=True)
    df = df[(df["who"] == "team").to_numpy() & _b(s.pop, len(df)) & df[s.col].notna().to_numpy()]
    counts = df[s.col].value_counts()
    if not len(counts):
        return {"kind": "who", "k": 0, "n": 0, "name": None, "rounds": {"yes": [], "no": []}}
    name, k, n, c = counts.index[0], int(counts.iloc[0]), len(df), max(s.cands, len(counts), 2)
    his = (df[s.col] == name).to_numpy()
    per = [(his[m].mean(), int(m.sum())) for m in (df["match"].to_numpy(object) == v for v in pd.unique(df["match"]))]
    return {"kind": "who", "k": k, "n": n, "name": str(name), "cands": c, "gain": k / n - 1 / c,
            "p": min(1.0, float(binom.sf(k - 1, n, 1 / c)) * c), "matches": len(per),
            "up": int(sum(share > 1 / c for share, _ in per)), "rounds": {"yes": _watch(df, his), "no": []}}


def level_of(a: dict) -> str:
    """The answer's level by the file's rules (module doc; `q` is set on the answers of a family beforehand)."""
    if a["n"] < config.QUESTIONS_MIN_ROUNDS:
        return FEW
    if a.get("p") is None:
        return COUNT
    held = a["matches"] < config.QUESTIONS_MIN_MATCHES or a["up"] >= config.QUESTIONS_MIN_MATCH_SHARE * a["matches"]
    big = abs(a["gain"]) >= config.QUESTIONS_MIN_GAIN - 1e-9
    if big and held and a.get("q", 1.0) <= config.QUESTIONS_Q:
        return FINDING
    return LEAD if big and a["p"] <= config.QUESTIONS_LEAD_P else SAME


def verdict(a: dict) -> str:
    """Three words for the level: the direction and against whom."""
    lv, kind = a["level"], a["kind"]
    if lv in (FEW, NOT_MEASURED):
        return lv.lower()
    if lv == COUNT:
        return "no comparison"
    if kind == "who":
        return {FINDING: "clearly", LEAD: "leans"}.get(lv, "shared around")
    than = "otherwise" if kind == "cond" else "other teams"
    if lv == SAME:
        return f"like {than}"
    return f"{'more' if a['gain'] > 0 else 'less'} than {than}"


def versus_levels(rows: list[dict], team: list[dict], field: list[dict], has) -> list[dict]:
    """Another page's rows "the team k of n, the other teams fk of fn" judged by this file's rule, so a tab's headline
    never contradicts its questions: per row has(row, round) says whether a round counts; the luck check is exact
    within matches (stats.row, a round's match is its key before the last ":"), BH over the rows, then level_of.
    Returns copies with p, gain, matches, up, q, level, verdict (the questions' words, "leans" before a lead's) and
    own (a finding above the other teams); a row's own keys (its "kind") are kept."""
    rows = [dict(w) for w in rows]
    every = team + field
    x = np.array([True] * len(team) + [False] * len(field), dtype=bool)
    match = np.array([r["key"].rsplit(":", 1)[0] for r in every], dtype=object)
    fam = []
    for w in rows:
        if team and field:
            y = np.array([bool(has(w, r)) for r in every], dtype=bool)
            w |= {k: v for k, v in stats.row(None, x, y, match).items() if k in ("p", "gain", "matches", "up")}
            fam.append(w)
    if fam:
        stats.qvalues(fam)
    for w in rows:
        w["level"] = level_of(w) if "p" in w else FEW
        w["verdict"] = ("leans " if w["level"] == LEAD else "") + verdict({**w, "kind": "share"})
        w["own"] = w["level"] == FINDING and w["gain"] > 0
    return rows


def answer(q: Question, d: Data) -> dict:
    """One question's answer without its level (the family's BH comes first: `tab_answers`)."""
    base = {"id": q.id, "ask": q.ask, "kind": "share", "k": 0, "n": 0, "name": None, "note": "",
            "rounds": {"yes": [], "no": []}}
    s = q.fn(d)
    if s.why:
        return base | {"note": s.why, "level": NOT_MEASURED}
    out = base | (_who(s) if s.col and s.y is None else _cond(s) if s.x is not None else _share(s)) | {"note": s.note}
    for key in ("p", "gain"):
        if out.get(key) is not None:
            out[key] = round(float(out[key]), 5)
    return out


def tab_answers(tab: str, d: Data) -> list[dict]:
    """The tab's questions for the side, answered; BH over those with a luck check and rounds enough."""
    from src.layer3_reads.findings.questions_list import QUESTIONS
    out = [answer(q, d) for q in QUESTIONS if q.tab == tab and d.side in q.sides]
    fam = [a for a in out if a.get("p") is not None and a["n"] >= config.QUESTIONS_MIN_ROUNDS and "level" not in a]
    if fam:
        stats.qvalues(fam)
    for a in out:
        a.setdefault("level", None)
        a["level"] = a["level"] or level_of(a)
        a["verdict"] = verdict(a)
        if a.get("q") is not None:
            a["q"] = round(a["q"], 5)
    return out


def result(d: Data, map_name: str | None, demos: list[str] | None = None) -> dict:
    tabs = {tab: tab_answers(tab, d) for tab in TABS[d.side]}
    team = d.P["who"] == "team"
    return {"side": d.side, "team": d.team, "map": map_name, "built": datetime.now().isoformat(timespec="seconds"),
            "config": {k: getattr(config, k) for k in CONFIG}, "demos": demos or [],
            "rounds": int(team.sum()), "field_rounds": int((~team).sum()),
            "matches": int(d.P.loc[team, "match"].nunique()), "levels": list(LEVELS), "tabs": tabs}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("demos", nargs="*", type=Path, help="the demos of the result (named in it; the facts are read)")
    ap.add_argument("--facts", type=Path, required=True, help="the team's facts store (results/general/facts.json)")
    ap.add_argument("--side", choices=("T", "CT"), required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--pushes", type=Path, help="the Pushing tab's result (ct_pushes_CT.json)")
    ap.add_argument("--plan-changes", type=Path, help="the T plan-change result (plan_changes_T.json)")
    ap.add_argument("--map", help="the map of the result (the facts hold every map of the team)")
    ap.add_argument("--roster", type=Path, help="unused: the facts name the team (kept so every builder takes it)")
    ap.add_argument("--name", help="unused: the facts name the team")
    a = ap.parse_args(argv)
    facts = json.loads(a.facts.read_text(encoding="utf-8"))
    map_name = a.map
    if map_name is None and a.demos:
        from src.layer3_reads.findings.frame import map_of
        map_name = map_of(facts, a.demos)
    d = load(facts, a.side, a.pushes, a.plan_changes, map_name)
    res = result(d, map_name, [str(p) for p in a.demos])
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / f"questions_{a.side}.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    for tab, rows in res["tabs"].items():
        print(f"{a.side} {tab}: {len(rows)} questions; " + ", ".join(
            f"{sum(r['level'] == lv for r in rows)} {lv}" for lv in LEVELS if any(r["level"] == lv for r in rows)))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
