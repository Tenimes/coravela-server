"""FUT's CT pushes as indicator outcomes (designs/ct_pushes_design.md): which perceivable signs come before a CT push.

Y: the round's FIRST CT push (layer 2, src/layer2_round/ct_pushes.py: a CT entering T territory, the regions the
region editor labels T) as a timed event (events_y.py) on its tree: any CT push -> the area it went into (formation
matching's areas) -> the exact region. One Y per round (its first push), so each depth is a partition of the rounds
and the indicators page reads it as a level (as the T rotations do, src/layer3_reads/rotations/result.py). Window:
each round's cut (the T hit, else the plant, else the end): a push is only read before it.

X, two lists, each searched on its own with the same rules:
  ts   "What the Ts can see before it" (indicators): the indicator search's own signs for the scouted CT side
       (src/layer3_reads/indicators: the scoreboard and round history, what the Ts saw, heard and read in the kill
       feed, the layer-2 triggers they perceive), the round history read from formation matching's CT types;
  ct   "What the CTs knew right before" (triggers): the same pre-round signs, then the CTs' own knowledge
       (indicators/own.py: the Ts they saw, the T footsteps and grenades they noticed, the fights, the layer-2
       triggers they perceive, a teammate down, the men alive, the round clock).

The field: the other teams' CT rounds in the same demos, pushes found by the same rule. `versus` compares, per node of
the tree, the rounds with a push there (any push, not only the first) for the team and the field: k of n each and
the exact test within matches the indicators use (search.match_p).
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path

from src import config
from src.layer2_round.ct_pushes_demo import demo_ct_pushes
from src.layer2_round.tactical_map import load_tactical_map
from src.layer3_reads.indicators.events_y import EventLevel, Occurrence, search_events, tree
from src.layer3_reads.indicators.extract import demo_indicators
from src.layer3_reads.indicators.field import LABELS as FIELD_LABELS
from src.layer3_reads.indicators.model import FAMILIES, family
from src.layer3_reads.indicators.own import OWN, demo_knowledge, say_own
from src.layer3_reads.indicators.result import COLS, _dedupe, _levels, _rounds, _with_history, opponents, team, type_names
from src.layer3_reads.indicators.search import OrderNull, before_setup, match_p
from src.layer3_reads.indicators.sequence import is_sequence, shuffles
from src.layer3_reads.indicators.tree import expand
from src.layer3_reads.indicators.trust import LEVELS as TRUST, rule as trust_rule
from src.layer3_reads.indicators.words import say
from src.layer3_reads.playmatch.formation import area_names
from src.layer3_reads.playmatch.formation_result import result as formation_result, type_at
from src.layer3_reads.playmatch.load import opponents as load_opponents
from src.layer3_reads.playmatch.result import Stages
from src.layer3_reads.rotations.result import _level_y, depth_nodes

SIDE = "CT"
ANY = "a CT push"
LISTS = {"ts": "What the Ts can see before it", "ct": "What the CTs knew right before"}
DEPTHS = ("any CT push", "the area it went into", "the exact region")
MOMENT = {"word": "the push", "def": "the first CT of the round's first push stepping into T territory (a region the "
                                     "region editor labels T)"}
NOTES = [
    "A push: a CT enters T territory (a region the region editor labels T: the halls behind A Main, Split, Elbow, "
    "Heaven, Lower T, Ruins, Water and the T spawn side), walks there from his setup spot and stays 1 s or more, "
    "before the T hit (else the plant, else the round's end). Contested ground (Middle, A Main, Ramp, Lamp Room) and "
    "CT ground (Cave, Donut, the sites) never count, whoever holds it at the time.",
    "Each round is read by its first push: its area, then its exact region. A sign counts only strictly before that "
    "push starts; in a round without a push it counts up to the pushes' own start times spread over those rounds, "
    "never past the T hit, so a sign that only says it is later in the round predicts nothing.",
    "What the Ts can see: the indicator page's signs for their CT side. What the CTs knew: the same scoreboard and "
    "history, then what the CTs saw, heard and noticed of the Ts, the fights, a teammate down, the men alive and the "
    "round clock.",
]


def pushes_of(rec: dict, area_of: dict[str, str], names: dict[str, str]) -> list[dict]:
    """A round's pushes (ct_pushes_demo's record) for the page: players by name, from and to as area and region."""
    return [{"t0": float(p["t0"]), "t1": float(p["t1"]), "players": [names.get(x, x) for x in p["players"]],
             "from": area_of.get(p["from_region"], p["from_region"]), "to": area_of.get(p["to_region"], p["to_region"]),
             "from_region": p["from_region"], "to_region": p["to_region"], "kind": p["kind"], "outcome": p["outcome"],
             "retreated": p["retreated"], "depth": p["depth"]} for p in rec["pushes"]]


def path_of(push: dict) -> tuple[str, str, str]:
    """A push's place in the Y tree: any CT push -> its area -> its exact region."""
    return ANY, push["to"], push["to_region"]


def occurrences(pushes: list[dict]) -> list[Occurrence]:
    """A round's Y for events_y: its first push (pushes_of's, by start), from its start, on its path down the tree."""
    first = min(pushes, key=lambda p: p["t0"], default=None)
    return [Occurrence(first["t0"], path_of(first), first["t1"], first)] if first else []


def play(depth: int, name: str) -> dict[str, str]:
    """A node of the push tree in words: 0 "a CT push", 1 "a CT push into the Middle area", 2 "a CT push into Elbow"."""
    if depth == 0:
        return {"noun": ANY, "verb": "pushes"}
    where = f"the {name} area" if depth == 1 else name
    return {"noun": f"{ANY} into {where}", "verb": f"pushes into {where}"}


def y_words(path: tuple[str, ...]) -> str:
    return play(len(path) - 1, path[-1])["noun"]


def _prepared(demos: list[Path], roster: set[str], stages: Stages) -> tuple[dict, list[dict], OrderNull]:
    """The indicator search's CT rounds (formation matching's types, the round history, the order shuffle), each
    round's indicators expanded into tree.py's nodes and NOT cut (events_y cuts per Y)."""
    fres = formation_result(demos, roster, SIDE, stages)
    plays, types = fres["plays"], type_at(fres)
    names = type_names(plays, types)
    type_of = {plays[i]["key"]: ti for ti, t in enumerate(types) for i, _ in t["members"]}
    recs = {}
    for d in demos:
        recs |= {r["key"]: r for r in demo_indicators(d, roster)[SIDE]}
    opp = opponents([d.stem for d in demos])
    rows = _rounds(plays, recs, type_of, lambda key: opp.get(key.rsplit(":", 1)[0], ""), SIDE)
    levels = _levels(fres, types, names, rows)
    past = _with_history(rows, levels, names, SIDE)
    order = OrderNull(is_sequence, shuffles([x["key"] for x in rows], past, [x["facts"] for x in rows], names,
                                            levels[1].names))
    for x in rows:
        x["indicators"] = expand(x["indicators"])
    _dedupe(rows, [before_setup(x["indicators"], float("inf")) for x in rows], SIDE)
    stages.done("indicators")
    return fres, rows, order


def _own(rows: list[dict], demos: list[Path], roster: set[str]) -> list[list[dict]]:
    """Per round: the pre-round signs of the indicators list, then the CTs' own knowledge (own.py), expanded."""
    known = {}
    for d in demos:
        known |= {r["key"]: r["indicators"] for r in demo_knowledge(d, roster)[SIDE]}
    return [[x for x in row["indicators"] if x["t"] < 0] + expand(known.get(row["key"], [])) for row in rows]


def _words(ind_id: str, variant: str, kind: str) -> str:
    if ind_id in OWN:
        return say_own(ind_id, variant, SIDE)
    # the CTs' own perception of the Ts reads as the T side's signs do ("the CTs see a T in Middle")
    return say(ind_id, variant, "T" if kind == "ct" and family(ind_id) not in ("before", "history") else SIDE)


def _catalogue(instances: list[list[dict]], kind: str, keys: set[str]) -> list[dict]:
    """The signs of list `kind` that have a row (`keys`), in the indicators result's catalogue shape: key (the list's
    name first: the two lists word one id differently), words, family, tree place, per round its first time and
    evidence (uncut: each level's `cuts` says which count)."""
    seen: dict[str, dict] = {}
    for i, inst in enumerate(instances):
        for x in inst:
            k = f"{x['id']}:{x['variant']}"
            if k not in keys:
                continue
            c = seen.setdefault(k, {"key": k, "x": f"{kind}|{k}", "id": x["id"], "variant": x["variant"],
                                    "parent": x.get("parent"), "depth": x.get("depth", 0), "list": kind, "first": {}})
            if i not in c["first"] or x["t"] < c["first"][i][0]:
                c["first"][i] = (round(float(x["t"]), 2), x.get("evidence") or {})
    out = sorted(seen.values(), key=lambda c: c["x"])
    for c in out:
        c |= {"family": "own" if c["id"] in OWN else family(c["id"]), "name": c["id"],
              "words": _words(c["id"], c["variant"], kind), "n": len(c["first"]),
              "occ": [[i, t, ev] for i, (t, ev) in sorted(c.pop("first").items())], "focc": []}
    return out


def _level_out(lst: str, d: int, level: EventLevel, s: dict, at: dict[str, int], cat: list[dict],
               paths: list[list[str]]) -> dict:
    """Depth d of one list as the indicators page reads a level (indicators/result.py's level shape and COLS), with
    `cuts`: per Y per round the time up to which a sign counts (events_y's cut of its node)."""
    nodes = depth_nodes(level, d)
    local = {j: n for n, j in enumerate(nodes)}
    mine = []
    for w in s["rows"]:
        if w["y"] in local:
            xi = at[w["x"]]
            mine.append(w | {"y": local[w["y"]], "x": xi, "parent": at.get(cat[xi]["parent"], -1),
                             "depth": cat[xi]["depth"]})
    y = _level_y(paths, level, d)
    return {"what": f"{LISTS[lst].lower()}, Y: {DEPTHS[d]}", "label": f"{LISTS[lst]}: {DEPTHS[d]}", "y": y,
            "ys": [{"name": level.nodes[j][-1], "size": level.size(j), "areas": [], "types": []}
                   | play(d, level.nodes[j][-1]) for j in nodes],
            "cuts": [s["cuts"][j] for j in nodes], "cols": list(COLS),
            "rows": [[_sig(w[c]) if c in ("p", "p_pool", "q") and w.get(c) is not None else w.get(c) for c in COLS]
                     for w in mine],
            "counts": {"ys": len(nodes), "typed": sum(v >= 0 for v in y), "rows": len(mine), "excluded": 0,
                       "q05": sum(w["q"] <= 0.05 for w in mine),
                       "trust": {t: sum(w["trust"] == i for w in mine) for i, t in enumerate(TRUST)},
                       "field": {t: 0 for t in FIELD_LABELS},
                       "pruned_nodes": s["pruned"]["nodes"], "pruned_signature": s["pruned"]["signature"]}}


def _sig(v: float) -> float:
    return float(f"{v:.3g}")


def _field(demos: list[Path], roster: set[str], fres: dict, area_of: dict[str, str]) -> list[dict]:
    """The other teams' CT rounds in the same demos (formation matching's field plays), each with its pushes found by
    the same rule."""
    theirs = load_opponents(demos, roster)
    recs, names = {}, {}
    for d in demos:
        rec = demo_ct_pushes(d, set(theirs[d.stem]))
        recs |= {r["key"]: r for r in rec["rounds"]}
        names |= rec["names"]
    out = []
    for p in fres["field_plays"]:
        if p["key"] in recs:
            pushes = pushes_of(recs[p["key"]], area_of, names)
            first = min(pushes, key=lambda q: q["t0"], default=None)
            out.append({"key": p["key"], "type": -1, "setup_t": first["t0"] if first else None, "buy": p["buy"],
                        "won": p["won"], "plant": p["round_plant"], "eco": False, "fast": False,
                        "sp": [first["t0"], first["t1"]] if first else None, "op": first["t0"] if first else None,
                        "cut": recs[p["key"]]["cut"], "pushes": pushes})
    return out


def counts(rounds: list[dict]) -> dict:
    """Rounds, rounds with a push (with a solo / a group push), pushes (solo, group), pushes by area and by region."""
    every = [p for r in rounds for p in r["pushes"]]
    kind = lambda r, k: any(p["kind"] == k for p in r["pushes"])       # noqa: E731
    return {"rounds": len(rounds), "with_push": sum(bool(r["pushes"]) for r in rounds),
            "with_solo": sum(kind(r, "solo") for r in rounds), "with_group": sum(kind(r, "group") for r in rounds),
            "pushes": len(every), "solo": sum(p["kind"] == "solo" for p in every),
            "group": sum(p["kind"] == "group" for p in every),
            "by_area": dict(Counter(p["to"] for p in every).most_common()),
            "by_region": dict(Counter(p["to_region"] for p in every).most_common())}


def versus(rounds: list[dict], field: list[dict]) -> list[dict]:
    """Per node of the push tree (any push, each area, each region) that either side pushed into: the rounds with a
    push there, team and field, and the exact test within matches (search.match_p: each match deals its rounds with
    such a push at random between its two teams; p_more P(team >= k), p_less P(team <= k))."""
    def has(r: dict, path: tuple[str, ...]) -> bool:
        return any(path_of(p)[:len(path)] == path for p in r["pushes"])

    match = lambda r: r["key"].rsplit(":", 1)[0]       # noqa: E731
    paths = sorted({path_of(p)[:d] for r in rounds + field for p in r["pushes"] for d in (1, 2, 3)},
                   key=lambda p: (p[1:2], len(p), p))
    out = []
    for path in paths:
        mine = [has(r, path) for r in rounds]
        theirs = [has(r, path) for r in field]
        strata = []
        for m in sorted({match(r) for r in rounds + field}):
            a = [y for r, y in zip(rounds, mine) if match(r) == m]
            b = [y for r, y in zip(field, theirs) if match(r) == m]
            strata.append((len(a) + len(b), sum(a) + sum(b), len(a)))
        k = sum(mine)
        out.append({"path": list(path), "words": y_words(path), "k": k, "n": len(rounds), "fk": sum(theirs),
                    "fn": len(field), "p_more": _sig(match_p(k, strata)), "p_less": _sig(1.0 - match_p(k + 1, strata))})
    return out


def result(demos: list[Path], roster: set[str], stages: Stages | None = None) -> dict:
    stages = stages or Stages()
    demos = [Path(d) for d in demos]
    fres, rows, order = _prepared(demos, roster, stages)
    area_of = area_names(load_tactical_map(fres["map"]))
    recs, names = {}, {}
    for d in demos:
        rec = demo_ct_pushes(d, roster)
        recs |= {r["key"]: r for r in rec["rounds"]}
        names |= rec["names"]
    rows = [x for x in rows if x["key"] in recs]
    for x in rows:
        x["pushes"] = pushes_of(recs[x["key"]], area_of, names)
        x["cut"] = recs[x["key"]]["cut"]
    occ = [occurrences(x["pushes"]) for x in rows]
    level = tree(occ, [x["cut"] for x in rows])
    stages.done("pushes")
    match = [x["key"].rsplit(":", 1)[0] for x in rows]
    instances = {"ts": [x["indicators"] for x in rows], "ct": _own(rows, demos, roster)}
    found = {k: search_events(level, inst, match, {f"{x['id']}:{x['variant']}": x.get("parent") for i in inst for x in i},
                              order) for k, inst in instances.items()}
    stages.done("search")
    field = _field(demos, roster, fres, area_of)
    stages.done("field")
    return _out(fres, demos, roster, rows, occ, level, found, instances, field)


def _out(fres: dict, demos: list[Path], roster: set[str], rows: list[dict], occ: list[list[Occurrence]],
         level: EventLevel, found: dict, instances: dict, field: list[dict]) -> dict:
    cat: list[dict] = []
    for lst, s in found.items():
        cat += _catalogue(instances[lst], lst, {w["x"] for w in s["rows"]})
    at = {c["x"]: i for i, c in enumerate(cat)}
    paths = [list(o[0].path) if o else [] for o in occ]
    levels = {f"{lst}_d{d}": _level_out(lst, d, level, s, {k[len(lst) + 1:]: i for k, i in at.items()
                                                           if k.startswith(f"{lst}|")}, cat, paths)
              for lst, s in found.items() for d in range(len(DEPTHS))}
    keep = ("key", "type", "buy", "won", "plant", "prev", "facts", "eco", "cut", "pushes")
    rounds = [{k: x[k] for k in keep} | {"setup_t": o[0].t if o else None, "fast": False, "rule": "push",
                                         "sp": [o[0].t, o[0].t1] if o else None, "op": o[0].t if o else None}
              for x, o in zip(rows, occ)]
    fpaths = [list(occurrences(x["pushes"])[0].path) if x["pushes"] else [] for x in field]
    return {"side": SIDE, "team": team([d.stem for d in demos]), "map": fres["map"],
            "built": datetime.now().isoformat(timespec="seconds"),
            "config": {k: getattr(config, k) for k in dir(config) if k.startswith(("CT_PUSH_", "EVENTY_", "INDICATOR_"))},
            "demos": [str(d) for d in demos], "roster": sorted(roster), "lambda": 0.0,
            "families": FAMILIES | {"own": "Their own side"}, "notes": NOTES, "trust_rule": trust_rule(), "types": [],
            "moment": MOMENT, "level_order": list(levels), "lists": LISTS,
            "heldout_lists": {lst: s["heldout"] for lst, s in found.items()},
            "rounds": rounds, "indicators": cat, "levels": levels, "hypotheses": [], "field_labels": list(FIELD_LABELS),
            "field_rounds": [{k: x[k] for k in ("key", "type", "setup_t", "buy", "won", "plant", "eco", "fast", "sp",
                                                 "op", "cut", "pushes")} for x in field],
            "field_y": {k: _level_y(fpaths, level, int(k.rsplit("_d", 1)[1])) for k in levels},
            "ys": [{"name": n, "path": list(p), "words": y_words(p), "parent": par, "size": level.size(j)}
                   for j, (n, p, par) in enumerate(zip(level.names, level.nodes, level.parent))],
            "versus": versus(rounds, field), "counts": counts(rounds) | {"field": counts(field)}}
