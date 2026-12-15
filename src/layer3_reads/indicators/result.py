"""One side's indicator search from demos to the result (designs/indicators_design.md, section 5): formation matching
gives each round its type at the page's lambda and its setup moment; extract.py gives the indicators; the opponent
and the previous round's type are added here; levels.py gives Y at three levels (type, family, plant site) and the
circular pairs; search.py counts each level. The page and its tracks are the report's (src/report/indicators.py)."""
from __future__ import annotations

import dataclasses
import json
import re
from datetime import datetime
from functools import partial
from pathlib import Path

from src import config
from src.layer3_reads.indicators import levels as lv
from src.layer3_reads.indicators.apart import splits
from src.layer3_reads.indicators.extract import demo_indicators
from src.layer3_reads.indicators.field import LABELS as FIELD_LABELS, compare
from src.layer3_reads.indicators.heldout import Fold, by_match, calibration, consistency, folds, match_ids, per_row
from src.layer3_reads.indicators.history import Past, history
from src.layer3_reads.indicators.model import FAMILIES, PRE_ROUND_T, family, other
from src.layer3_reads.indicators.search import OrderNull, Rounds, before_setup, search
from src.layer3_reads.indicators.sequence import is_sequence, shuffles
from src.layer3_reads.indicators.tree import ABSENT, absence_universe, absences, expand
from src.layer3_reads.indicators.trust import LEVELS as TRUST, factors, rule as trust_rule, score, stable, trust
from src.layer3_reads.indicators.words import level_label, name, play, say
from src.layer3_reads.playmatch.formation_result import base_setup, result as formation_result, type_at
from src.layer3_reads.playmatch.load import opponents as load_opponents
from src.layer3_reads.playmatch.result import Stages

_MATCH = re.compile(r"^(.+?)-vs-(.+)-(m\d+)\b")
HYPOTHESES = Path(__file__).with_name("hypotheses.json")   # the coach's own signs, each tested alone
COACH = Path(__file__).with_name("coach_verdicts.json")   # the coach's verdict per sign: it overrides the page's badge
VERDICTS = ("Wrong", "Weak", "Maybe", "Strong")          # a coach verdict, as the page shows it

NOTES = [
    "Only what the other side could really know counts: what its players saw, heard or read in the kill feed, and "
    "the scoreboard. Their money, the grenades they bought, spawn positions, weapon drops and anything nobody saw or "
    "heard are left out.",
    "A footstep never names the player: it tells where and how many different players were heard. Names come from "
    "a sighting or the kill feed only.",
    "A weapon counts when it is shown: in hand when seen, its shot heard, or a kill with it. The buy is read the same "
    "way: only pistols shown by the first fight is an eco; a rifle or an AWP shown is a buy. The loss bonus is not "
    "used to guess the buy (it guessed wrong too often).",
    "Timeouts come from the game's timeout flags during the freeze time.",
    "A first kill by them in a spot that is part of the play itself is never counted as a sign of that play (the "
    "play counts a player who died early at his spot, so the death would be read twice).",
    "Signs about earlier rounds (last round, two rounds ago, rounds since a play) are checked against the same rounds "
    "in a random order within each half, so a sign must beat chance ordering, not only chance. \"They have not run "
    "this play yet this half\" is not a sign: it holds in every round before the first time, so it said nothing.",
    "Eco rounds: the rounds where the other side saw only pistols by the first fight, shown under their plan when "
    "there are at least 3 (they are part of its count, not extra rounds); the buy signs are not used there (they "
    "define the eco rounds).",
]

LEVEL_WORDS = {"fine": "the formation type", "coarse": "the type's family", "site": "the plant site",
               "variant": "the setup variant within a type"}
ECO = "only pistols"                # perceived.py's "shown" variant: the eco the other side sees


def team(stems: list[str]) -> str:
    """The team in every demo's "a-vs-b-mN" (upper case when short: "FUT"), else "they"."""
    found = [_MATCH.match(s.split("_")[-1]) for s in stems]
    common = set.intersection(*[set(m.group(1, 2)) for m in found if m]) if any(found) else set()
    if len(common) != 1:
        return "they"
    t = common.pop()
    return t.upper() if len(t) <= 4 else " ".join(w.capitalize() for w in t.split("-"))


def opponents(stems: list[str]) -> dict[str, str]:
    """Demo stem -> the opponent: the team of "a-vs-b-mN" that is not in every demo (the stem when it cannot be told)."""
    found = {s: _MATCH.match(s.split("_")[-1]) for s in stems}
    teams = [set(m.group(1, 2)) for m in found.values() if m]
    ours = set.intersection(*teams) if len(teams) > 1 else set()
    out = {}
    for s, m in found.items():
        others = set(m.group(1, 2)) - ours if m else set()
        out[s] = others.pop() if len(others) == 1 else s
    return out


def type_names(plays: list[dict], types: list[dict]) -> list[str]:
    """Each type named by its medoid's setup ("3 Ramp, 1 Cave"); a name two types share gets " (2)", " (3)"."""
    out, seen = [], {}
    for t in types:
        base = plays[t["medoid"]]["setup_words"]
        seen[base] = seen.get(base, 0) + 1
        out.append(base if seen[base] == 1 else f"{base} ({seen[base]})")
    return out


def _added(rec: dict, opponent: str, setup_t: float, side: str) -> list[dict]:
    """The opponent, and on the T side "not set up by INDICATOR_FAST_SETUP_SEC" (the CTs know no fast hit came)."""
    out = [{"id": "opponent", "variant": opponent, "t": PRE_ROUND_T, "perceived_by": "public", "evidence": {}}]
    if side == "T" and setup_t > config.INDICATOR_FAST_SETUP_SEC:
        out.append({"id": "pace", "variant": "not set", "t": config.INDICATOR_FAST_SETUP_SEC,
                    "perceived_by": other(side), "evidence": {}})
    return out + rec["indicators"]


def result(demos: list[Path], roster: set[str], side: str, stages: Stages | None = None) -> dict:
    stages = stages or Stages()
    demos = [Path(d) for d in demos]
    fres = formation_result(demos, roster, side, stages)
    plays, types = fres["plays"], type_at(fres)
    names = type_names(plays, types)
    type_of = {plays[i]["key"]: ti for ti, t in enumerate(types) for i, _ in t["members"]}
    recs = {}
    for d in demos:
        recs |= {r["key"]: r for r in demo_indicators(d, roster)[side]}
    stages.done("indicators")
    opp = opponents([d.stem for d in demos])
    rows = _rounds(plays, recs, type_of, lambda key: opp.get(key.rsplit(":", 1)[0], ""), side)
    levels = _levels(fres, types, names, rows)
    past = _with_history(rows, levels, names, side)
    order = OrderNull(is_sequence, shuffles([x["key"] for x in rows], past, [x["facts"] for x in rows], names,
                                            levels[1].names))
    stages.done("order shuffles")
    levels += [lv.eco_split(level, [x["eco"] for x in rows]) for level in levels]
    levels.append(_variant(fres, names, rows))
    for x in rows:
        x["indicators"] = [i for i in expand(x["indicators"]) if i["t"] < x["setup_t"]]
    first = [before_setup(x["indicators"], x["setup_t"]) for x in rows]
    drop = _dedupe(rows, first, side)
    universe = absence_universe([x["indicators"] for x in rows])
    _absent(rows, first, universe, side)
    drop |= _dedupe(rows, first, side)
    out = _search(levels, rows, first, side, order)
    stages.done("search")
    frows, ffirst, fys = _field(fres, demos, roster, side, levels, names, drop, universe)
    pre = {k: all(f[k] < 0 for f in first if k in f) for k in {k for f in first for k in f}}
    for key, (_, s, r) in out.items():
        _scored(s["rows"], pre, r)
        compare(s["rows"], ffirst, fys[key], lambda w: shown_by_default(w, pre[w["x"]]))
    stages.done("field")
    ids = match_ids([x["key"].rsplit(":", 1)[0] for x in rows])
    held = _heldout(out, order, pre, ids)
    stages.done("held out")
    for level, s, r in out.values():
        s["apart"] = splits(s["rows"], r, len(level.names), s["parents"], s["blocked"],
                            lambda w: shown_by_default(w, pre[w["x"]]))
    stages.done("apart")
    res = _out(fres, side, demos, roster, rows, names, types, out, first) | {"heldout": held, "matches": list(ids)}
    res["coach"] = coach_verdicts(side, out, res["indicators"], drop)
    for c in res["indicators"]:      # the other teams' occurrences in the team's shape, with their evidence (the reviewer rings who)
        c["focc"] = [[i, round(f[c["x"]], 2), _evidence(frows[i], c["x"])] for i, f in enumerate(ffirst) if c["x"] in f]
    return res | {"field_rounds": [{k: x[k] for k in ("key", "type", "setup_t", "buy", "won", "plant", "eco", "fast")}
                                   for x in frows], "field_y": fys, "field_labels": list(FIELD_LABELS)}


def _scored(rows: list[dict], pre: dict[str, bool], r: Rounds) -> None:
    """Each row's held-up counts over the matches of `r` (heldout.consistency), its tell score, the score's parts
    and its badge (trust.py), in place (`pre`: a sign known before the round)."""
    consistency(rows, r)
    for w in rows:
        f, v = factors(w), score(w)
        w |= {"score": round(v, 4), "trust": trust(v, w["q"], w["p_yx"], f["points"], w["ho_up"], w["ho_m"]),
              "s_gain": round(f["gain"], 4), "s_pts": round(f["points"], 4), "s_hat": round(f["hat"], 4),
              "s_low": round(f["low"], 4), "pre": int(pre[w["x"]])}


def scored_with(pre: dict[str, bool], rows: list[dict], r: Rounds) -> None:
    """`_scored` as heldout.folds calls it (a module function: the folds may run in other processes)."""
    _scored(rows, pre, r)


def _heldout(out: dict, order: OrderNull, pre: dict[str, bool], ids: dict[str, int]) -> dict:
    """Leave one match out (heldout.py): every level searched again without each match and counted on it. Adds each
    row's `ho_keep`, `ho_k`, `ho_n`, its per-match outcomes `ho_by` (matches named by `ids`) and takes Strong from a row the folds do not find again (trust.stable); returns
    the badges' calibration: per level, over every level (`all`) and for the rows the page shows at first (`shown`).
    The folds' badges are the ones before that last gate (it would need folds within folds)."""
    every: list[Fold] = []
    levels = {}
    for key, (level, s, r) in out.items():
        fold_list = folds(r, len(level.names), s["blocked"], s["parents"], order,
                          partial(scored_with, pre))
        per_row(s["rows"], fold_list)
        by_match(s["rows"], r, fold_list, ids)
        for w in s["rows"]:
            if w["trust"] == 2 and not stable(w["ho_keep"], w["ho_m"]):
                w["trust"] = 1
        levels[key] = calibration(fold_list, TRUST)
        every += fold_list
    return {"matches": len({f.match for f in every}), "levels": levels, "all": calibration(every, TRUST),
            "shown": calibration(every, TRUST, lambda w: shown_by_default(w, bool(w["pre"])))}


def shown_by_default(w: dict, pre: bool) -> bool:
    """A row the page shows at first (its default filters): Strong or Maybe, INDICATOR_PAGE_MIN_K rounds, the warning
    (or known before the round), not in nearly every round, above the play's normal rate. The field test's family."""
    return (w["trust"] >= 1 and w["k"] >= config.INDICATOR_PAGE_MIN_K and w["px"] < config.INDICATOR_PAGE_MAX_PX
            and w["p_yx"] > w["base"] and (pre or w["lead"] >= config.INDICATOR_PAGE_MIN_LEAD_SEC))


def _rounds(plays: list[dict], recs: dict[str, dict], type_of: dict[str, int], opponent, side: str) -> list[dict]:
    """The rounds of `plays` (formation_result's) with their indicator records (extract.py), each as the search reads
    it; `opponent(key)` names the other team of the round's demo."""
    return [{"key": p["key"], "type": type_of.get(p["key"], -1), "setup_t": p["setup_t"], "rule": p["rule"],
             "buy": p["buy"], "won": p["won"], "plant": p["round_plant"], "setup": p["setup"],
             "facts": recs[p["key"]]["facts"],
             "prev": recs[p["key"]]["prev"], "fast": p["setup_t"] <= config.INDICATOR_FAST_SETUP_SEC,
             "eco": any(i["id"] == "shown" and i["variant"] == ECO for i in recs[p["key"]]["indicators"]),
             "indicators": _added(recs[p["key"]], opponent(p["key"]), p["setup_t"], side)}
            for p in plays if p["key"] in recs]


def _field(fres: dict, demos: list[Path], roster: set[str], side: str, levels: list[lv.Level], names: list[str],
           drop: dict[str, str], universe: list[str]) -> tuple[list[dict], list[dict], dict[str, list[int]]]:
    """The other teams' rounds on the side (field.py): their indicators (extract.py with their roster, perceived by
    the side that would scout them), their Ys at every level of the team's (levels.field_y; the exact setup is the
    type within lambda, approximate), their history from those Ys, the team's merged duplicates dropped. Returns
    (rounds, per round its indicator keys before the setup, level name -> Y per round)."""
    theirs = load_opponents(demos, roster)
    recs = {}
    for d in demos:
        recs |= {r["key"]: r for r in demo_indicators(d, set(theirs[d.stem]))[side]}
    plays = fres["field_plays"]
    kind = dict(zip([p["key"] for p in plays], fres["field_type"]))
    frows = _rounds(plays, recs, kind, lambda key: "", side)
    at = {p["key"]: p for p in plays}
    areas, groups = [a["name"] for a in fres["areas"]], lv.area_groups(fres["map"])
    words = [at[x["key"]]["setup_words"] for x in frows]
    read = [dataclasses.replace(level, y=lv.field_y(level, [x["type"] for x in frows],
                                                     [at[x["key"]]["setup"] for x in frows],
                                                     [x["plant"] for x in frows], areas, groups, words, names))
            for level in levels[:3] + [v for v in levels if v.name == "variant"]]
    base = read[:3]
    _with_history(frows, base, names, side)
    flevels = read + [lv.eco_split(level, [x["eco"] for x in frows]) for level in base]
    first = []
    for x in frows:
        x["indicators"] = [i for i in expand(x["indicators"]) if i["t"] < x["setup_t"]]
        x["indicators"] += absences(x["indicators"], x["setup_t"], universe, other(side))
        first.append({k: t for k, t in before_setup(x["indicators"], x["setup_t"]).items() if k not in drop})
    return frows, first, {level.name: level.y for level in flevels}


def _absent(rows: list[dict], first: list[dict], universe: list[str], side: str) -> None:
    """Each round's "does NOT happen" signs (tree.absences) added to its nodes and its first times, in place."""
    for x, f in zip(rows, first):
        made = absences(x["indicators"], x["setup_t"], universe, other(side))
        x["indicators"] += made
        f |= before_setup(made, x["setup_t"])


def _dedupe(rows: list[dict], first: list[dict], side: str) -> dict[str, str]:
    """Round-history signs with exactly the rounds of another say one thing twice: keep the plainest (the shallowest
    in the tree, then the shortest words), drop the others from every round and hand their children to it. Returns
    dropped key -> kept key."""
    sets: dict[str, set[int]] = {}
    for i, f in enumerate(first):
        for k in f:
            if is_sequence(k):
                sets.setdefault(k, set()).add(i)
    same: dict[frozenset, list[str]] = {}
    for k, s in sets.items():
        if len(s) >= config.INDICATOR_MIN_N:
            same.setdefault(frozenset(s), []).append(k)
    depth = {f"{x['id']}:{x['variant']}": x["depth"] for row in rows for x in row["indicators"]}
    drop = {}
    for ks in same.values():
        keep = min(ks, key=lambda k: (depth[k], len(say(*k.split(":", 1), side)), k))
        drop |= {k: keep for k in ks if k != keep}
    drop |= same_as_parent(rows, first, drop)
    for k, v in drop.items():           # a kept sign can be the same as its own parent: follow to what stays
        while v in drop:
            v = drop[v]
        drop[k] = v
    for f in first:
        for k in drop:
            f.pop(k, None)
    for row in rows:
        row["indicators"] = [x | {"parent": drop.get(x["parent"], x["parent"])} for x in row["indicators"]
                             if f"{x['id']}:{x['variant']}" not in drop]
    return drop


def same_as_parent(rows: list[dict], first: list[dict], drop: dict[str, str]) -> dict[str, str]:
    """A narrower sign in exactly its parent's rounds says the same thing ("a T HE grenade" in the rounds of "a T
    grenade"; "a T heard on Ramp" and "1 T heard on Ramp"): dropped key -> the kept ancestor, parents first (a chain
    of equal sets keeps its most general node); `drop`: the keys already dropped, resolved to what they kept."""
    sets: dict[str, set[int]] = {}
    for i, f in enumerate(first):
        for k in f:
            sets.setdefault(k, set()).add(i)
    node = {f"{x['id']}:{x['variant']}": (x["parent"], x["depth"]) for row in rows for x in row["indicators"]}
    out: dict[str, str] = {}
    for k in sorted(sets, key=lambda k: (node.get(k, (None, 0))[1], k)):
        p = node.get(k, (None, 0))[0]
        p = out.get(p, drop.get(p, p))
        if k not in drop and p in sets and sets[p] == sets[k]:
            out[k] = p
    return out


def hypotheses(side: str) -> list[dict]:
    """The coach's hypotheses for `side` (hypotheses.json: {side, level, x key, y: the start of the play's name})."""
    return [h for h in json.loads(HYPOTHESES.read_text(encoding="utf-8")) if h.get("side", side) == side]


def _hypotheses(side: str, levels: dict, cat: list[dict]) -> list[dict]:
    """Each hypothesis tested ON ITS OWN: its row with q = its own p (the within-match check's, or the order shuffle's for a
    round-history sign), no correction over the search; the score and badge from that q."""
    at = {c["x"]: i for i, c in enumerate(cat)}
    out = []
    for h in hypotheses(side):
        level, s = levels[h["level"]][0], levels[h["level"]][1]
        y = next((i for i, n in enumerate(level.names) if n.startswith(h["y"])), None)
        w = next((w for w in s["rows"] if w["x"] == h["x"] and w["y"] == y), None)
        rec = {"level": h["level"], "key": h["x"], "x": at.get(h["x"], -1), "y": y,
               "words": say(*h["x"].split(":", 1), side), "found": w is not None}
        if w is not None:
            rec |= {c: w[c] for c in COLS if c in w} | {
                "q": _sig(w["p"]), "trust": trust(w["score"], w["p"], w["p_yx"], w["s_pts"], w["ho_up"], w["ho_m"]),
                "x": at[h["x"]]}
        out.append(rec)
    return out


def coach_verdicts(side: str, levels: dict, cat: list[dict], drop: dict[str, str] | None = None) -> list[dict]:
    """The coach's verdicts for `side` (coach_verdicts.json: {side, level, x key, y: the start of the play's name,
    verdict: one of VERDICTS, note}), each placed on the page's row: its level, sign (an index into `cat`; a sign
    merged into another, `drop`, follows it) and play; a verdict naming no sign or play searched is kept, unplaced
    (x or y -1)."""
    at = {c["x"]: i for i, c in enumerate(cat)}
    out = []
    for h in json.loads(COACH.read_text(encoding="utf-8")):
        if h.get("side", side) != side or h.get("verdict") not in VERDICTS or h.get("level") not in levels:
            continue
        key = (drop or {}).get(h["x"], h["x"])
        y = next((i for i, n in enumerate(levels[h["level"]][0].names) if n.startswith(h["y"])), -1)
        out.append({"level": h["level"], "key": h["x"], "x": at.get(key, -1), "y": y, "verdict": h["verdict"],
                    "note": h.get("note", ""), "words": say(*h["x"].split(":", 1), side)})
    return out


def _search(levels: list[lv.Level], rows: list[dict], first: list[dict], side: str, order: OrderNull) -> dict:
    """Each level's search (search.py), the circular pairs left out: a scouted death in Y's setup (levels.py) and,
    on an eco split, the buy signs that define it."""
    deaths = {f"{x['id']}:{x['variant']}": a for row in rows for x in row["indicators"]
              if (a := lv.death_area(x["id"], x["variant"], side))}
    parents = {f"{x['id']}:{x['variant']}": x["parent"] for row in rows for x in row["indicators"]}
    out = {}
    for level in levels:
        r = Rounds([x["key"] for x in rows], first, level.y, [x["setup_t"] for x in rows],
                   [x["key"].rsplit(":", 1)[0] for x in rows])
        blocked = lv.blocked(level, deaths)
        if level.name.endswith("_eco"):
            for k, ys in lv.buy_blocked(level, list(parents)).items():
                blocked[k] = blocked.get(k, set()) | ys
        out[level.name] = (level, search(r, len(level.names), blocked, parents, order)
                           | {"blocked": blocked, "parents": parents}, r)
    return out


def _with_history(rows: list[dict], levels: list[lv.Level], names: list[str], side: str) -> Past:
    """Each round's history indicators (history.py) from the levels' Ys of the rounds before it; returns the Past
    they were read from (sequence.py shuffles its order). The setup speed only on the T side (the CTs are set early
    in nearly every round: "fast" would say nothing)."""
    fine, coarse, site = levels
    past = Past(prev={x["key"]: x["prev"] for x in rows},
                fine={x["key"]: names[x["type"]] if x["type"] >= 0 else None for x in rows},
                family={x["key"]: coarse.names[y] for x, y in zip(rows, coarse.y)},
                plant={x["key"]: site.names[y] for x, y in zip(rows, site.y)},
                won={x["key"]: x["won"] for x in rows},
                fast={x["key"]: x["fast"] for x in rows} if side == "T" else {})
    for x in rows:
        x["indicators"] = history(x["key"], past, names, coarse.names) + x["indicators"]
    return past


def _variant(fres: dict, names: list[str], rows: list[dict]) -> lv.Level:
    """The setup variants under the exact setup (levels.variant), from each round's own setup."""
    own = {p["key"]: p for p in fres["plays"]}
    return lv.variant([x["type"] for x in rows], names, [own[x["key"]]["setup_words"] for x in rows],
                      [own[x["key"]]["setup"] for x in rows], [a["name"] for a in fres["areas"]])


def _levels(fres: dict, types: list[dict], names: list[str], rows: list[dict]) -> list[lv.Level]:
    """The fine, coarse and site levels over the rows (levels.py)."""
    areas = [a["name"] for a in fres["areas"]]
    setups = [fres["plays"][t["medoid"]]["setup"] for t in types]
    own = {p["key"]: p["setup"] for p in fres["plays"]}
    type_of = [x["type"] for x in rows]
    fine = lv.fine(type_of, names, setups, areas)
    coarse = lv.coarse(type_of, setups, [own[x["key"]] for x in rows], areas, lv.area_groups(fres["map"]))
    family_of = {t: f for f, ts in enumerate(coarse.types) for t in ts}
    fine.parents = [family_of.get(t, -1) for t in range(len(names))]
    return [fine, coarse, lv.site([x["plant"] for x in rows])]


COLS = ("x", "y", "k", "nx", "ny", "p_yx", "p_xy", "base", "px", "lift", "matches", "lead", "p", "p_pool", "q",
        "chance_pred", "chance_sig", "sig_pruned", "order_null", "score", "s_gain", "s_pts", "s_hat", "s_low", "trust",
        "ho_m", "ho_up", "ho_keep", "ho_k", "ho_n", "ho_by",
        "parent", "depth", "f_n", "f_nx", "f_k", "f_ny", "f_px", "f_py", "f_pyx", "f_pxy", "f_q", "f_label")


def _sig(v: float) -> float:
    return float(f"{v:.3g}")


def level_rows(level: dict) -> list[dict]:
    """A level's table (columns COLS, x an index into the result's indicators) as one dict per row."""
    return [dict(zip(level["cols"], row)) for row in level["rows"]]


def _plays(level: lv.Level, side: str, fam: list[str | None], fast: list[bool]) -> list[dict[str, str]]:
    """Each Y in words (words.play): a type with its family (`fam` per type), an eco play marked fast when at least
    half its rounds set up fast."""
    out = []
    for i, n in enumerate(level.names):
        mine = [f for y, f in zip(level.y, fast) if y == i]
        quick = level.name.endswith("_eco") and bool(mine) and 2 * sum(mine) >= len(mine)
        if level.name == "variant":
            out.append(play("variant", n, side, fam[level.parents[i]]))
            continue
        out.append(play(level.name, n, side, fam[i] if level.name.startswith("fine") else None, quick))
    return out


def _level_out(level: lv.Level, s: dict, cat: list[dict], names: list[str], words: list[dict[str, str]],
               side: str) -> dict:
    """One level in the JSON: its Ys (with their words), each round's Y, the table as rows of COLS (floats rounded;
    x and parent index the result's indicators, parent -1 at the top of the tree; trust: trust.py's badge)."""
    sizes = [sum(y == i for y in level.y) for i in range(len(level.names))]
    at = {c["x"]: i for i, c in enumerate(cat)}
    for w in s["rows"]:
        c = cat[at[w["x"]]]
        w |= {"parent": at.get(c["parent"], -1), "depth": c["depth"]}
    rows = [[at[w["x"]] if c == "x" else _sig(w[c]) if c in ("p", "p_pool", "q") else w[c] for c in COLS] for w in s["rows"]]
    strong = [w for w in s["rows"] if w["k"] >= 10 and max(w["p_yx"], w["p_xy"]) >= config.INDICATOR_PAGE_MIN_RATIO]
    base = level.name.removesuffix("_eco")
    return {"what": LEVEL_WORDS[base] + (", eco rounds only" if base != level.name else ""),
            "label": level_label(level.name, side), "y": level.y,
            "ys": [{"name": n, "size": k, "areas": sorted(a), "types": [names[t] for t in level.types[i]]
                    if level.types else [], "parent": level.parents[i] if level.parents else -1} | wd
                   for i, (n, k, a, wd) in enumerate(zip(level.names, sizes, level.areas, words))],
            "cols": list(COLS), "rows": rows,
            "apart": [a | {"x": at[a["x"]], "z": at[a["z"]]} for a in s.get("apart", []) if a["z"] in at],
            "counts": {"ys": len(level.names), "typed": sum(y >= 0 for y in level.y), "rows": len(rows),
                       "excluded": s["excluded"], "strong": len(strong), "q05": sum(w["q"] <= 0.05 for w in s["rows"]),
                       "trust": {t: sum(w["trust"] == i for w in s["rows"]) for i, t in enumerate(TRUST)},
                       "field": {t: sum(w.get("f_label") == i for w in s["rows"]) for i, t in enumerate(FIELD_LABELS)},
                       "pruned_nodes": s["pruned"]["nodes"], "pruned_signature": s["pruned"]["signature"]}}


def _evidence(row: dict, k: str) -> dict:
    """The evidence of indicator `k` (id:variant) in one round: who perceived it and who gave it away."""
    return next((x.get("evidence") or {} for x in row["indicators"] if f"{x['id']}:{x['variant']}" == k), {})


def _catalogue(keys: list[str], n: dict[str, int], rows: list[dict], first: list[dict], side: str,
               nouns: dict[str, str]) -> list[dict]:
    """The indicators searched, each in words, with its parent key and depth in tree.py's tree and its occurrences:
    [round index, first time before the setup, evidence]."""
    tree = {f"{x['id']}:{x['variant']}": (x["parent"], x["depth"]) for row in rows for x in row["indicators"]}
    out = []
    for k in keys:
        ind_id, variant = k.split(":", 1)
        occ = [[i, round(f[k], 2), _evidence(rows[i], k)] for i, f in enumerate(first) if k in f]
        neg = ind_id == ABSENT
        out.append({"x": k, "id": ind_id, "variant": variant, "neg": int(neg),
                    "family": family(variant.split(":", 1)[0] if neg else ind_id), "name": name(ind_id),
                    "words": say(ind_id, variant, side, nouns), "n": n[k], "parent": tree[k][0],
                    "depth": tree[k][1], "occ": occ})
    return out


def _out(fres: dict, side: str, demos: list[Path], roster: set[str], rows: list[dict], names: list[str],
         types: list[dict], levels: dict, first: list[dict]) -> dict:
    s0 = levels["fine"][1]
    coarse = levels["coarse"][0]
    family_of = {t: f for f, ts in enumerate(coarse.types) for t in ts}
    fam = [coarse.names[family_of[t]] if t in family_of else None for t in range(len(names))]
    fast = [x["fast"] and side == "T" for x in rows]
    words = {k: _plays(level, side, fam, fast) for k, (level, _, _) in levels.items()}
    nouns = {n: w["noun"] for k in ("fine", "coarse") for n, w in zip(levels[k][0].names, words[k])}
    nouns |= {base_setup(n): play("fine", base_setup(n), side, fam[t])["noun"] for t, n in enumerate(names)
              if base_setup(n) not in nouns}
    catalogue = _catalogue(s0["indicators"], s0["n"], rows, first, side, nouns)
    keep = ("key", "type", "setup_t", "rule", "buy", "won", "plant", "prev", "facts", "fast", "eco", "setup")
    return {"side": side, "team": team([d.stem for d in demos]), "map": fres["map"],
            "built": datetime.now().isoformat(timespec="seconds"),
            "config": {k: getattr(config, k) for k in dir(config) if k.startswith("INDICATOR_")}
            | {"PLAYMATCH_SYNC_LEAD_SEC": config.PLAYMATCH_SYNC_LEAD_SEC,
               "FORMATION_SETUP_LEAD_SEC": config.FORMATION_SETUP_LEAD_SEC},
            "demos": [str(d) for d in demos], "roster": sorted(roster), "lambda": fres["lambda"],
            "areas": fres["areas"],     # with each round's "setup" (players per area): the page's mini-maps
            "families": FAMILIES, "notes": NOTES, "trust_rule": trust_rule(),
            "types": [{"name": nm, "medoid": fres["plays"][t["medoid"]]["key"], "size": len(t["members"]),
                       "family": family_of.get(ti, -1)} for ti, (nm, t) in enumerate(zip(names, types))],
            "rounds": [{k: x[k] for k in keep} for x in rows], "indicators": catalogue,
            "levels": {k: _level_out(level, s, catalogue, names, words[k], side) for k, (level, s, _) in levels.items()},
            "hypotheses": _hypotheses(side, levels, catalogue),
            "counts": {"rounds": len(rows), "instances": sum(len(x["indicators"]) for x in rows),
                       "variants": len({f"{x['id']}:{x['variant']}" for row in rows for x in row["indicators"]}),
                       "searched": len(catalogue), "typed": sum(x["type"] >= 0 for x in rows)}}
