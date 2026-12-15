"""The plan changes' search from demos to the result, per side (designs/plan_changes_design.md): layer 2 finds each
round's plan and its change (extract.py); Y is the change as a timed event (the indicators' generic event outcome
search, indicators/events_y.py: X strictly before it; a round without one read up to the same times, never past its
window), on its tree: any plan change, from where to where, then how (T: failed attempt, possible fake, late change;
CT: before or after the Ts' first hit). Two lists per side, each one event search: what the other side could perceive
(the indicators' own extraction) and what the changing side knew (the triggers: the indicators' own knowledge of the
side, indicators/own.py, plus extract.py's cues and area control's flips). events_y does the table, the luck check, the
score, the badge and the matches left out; this module adds the field comparison and splits the tree by depth into
the indicators result's levels (indicators/result.py), so the indicators page renders it (src/report/plan_changes.py).
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from src import config
from src.layer3_reads.indicators.events_y import EventLevel, Occurrence, cuts, search_events, tree
from src.layer3_reads.indicators.extract import demo_indicators
from src.layer3_reads.indicators.field import LABELS as FIELD_LABELS, compare
from src.layer3_reads.indicators.model import FAMILIES as SIGN_FAMILIES, PRE_ROUND_T, family
from src.layer3_reads.indicators.own import OWN, demo_knowledge
from src.layer3_reads.indicators.public import round_class
from src.layer3_reads.indicators.result import COLS, opponents, team
from src.layer3_reads.indicators.search import before_setup, match_p
from src.layer3_reads.indicators.tree import expand
from src.layer3_reads.indicators.trust import LEVELS as TRUST, rule as trust_rule
from src.layer3_reads.playmatch.load import opponents as load_opponents
from src.layer3_reads.playmatch.result import Stages
from src.layer3_reads.rotations.extract import demo_plans
from src.layer3_reads.rotations.openers import Openers, map_openers
from src.layer3_reads.rotations.words import CUE_FAMILY, FAMILIES, play, route, say

SIDES = ("T", "CT")
OTHER = {"T": "CT", "CT": "T"}
# per side: the two lists (key -> name), the other side's first; the tree's depths
LISTS = {"T": {"ct": "What the CTs see", "t": "What the Ts knew"},
         "CT": {"t": "What the Ts see", "ct": "What the CTs knew"}}
DEPTHS = {"T": ("any plan change", "from where to where", "how"),
          "CT": ("any plan change", "from where to where", "before or after the T hit")}
KINDS = {"T": ("failed attempt", "possible fake", "late change"), "CT": ("before the T hit", "after the T hit")}
MOMENT = {"T": {"word": "the plan change", "def": "the first sustained move toward the other site: 3 of them leaving "
                                                  "together, or the bomb carrier"},
          "CT": {"word": "the plan change", "def": "the first of 2 or more CTs leaving the site they held for the "
                                                   "other one"}}
NOTES = {
    "T": ["The plan: the first site they committed to: a setup stacked on one site (3 or more in its approach, at "
          "most 1 in the other's), 3 of them set up there, or their first hit. A default or a split commits to "
          "nothing. A round where they showed one site and hit the other within seconds (a possible fake) always "
          "has the shown site as its plan.",
          "A plan change: the round ends (the plant, else their last hit) at the other site, or they leave the plan "
          "for the other site and never hit. Its moment is the first sustained move toward the other site: 3 of "
          "them leaving within seconds, or the bomb carrier. How: a failed attempt (they hit the first site or lost "
          "a player there first), a possible fake (they worked the first site, then hit the other quickly), a late "
          "change of site (anything else)."],
    "CT": ["The plan: the CTs' setup, each CT's first held spot and its side of the map (A, Mid, B).",
           "A plan change: 2 or more CTs who held one site leave it for the other site (its site or CT entrances), "
           "within seconds of each other, before the plant (after it is a retake). Its moment is the first of them "
           "leaving; before or after says whether the Ts had hit a site yet."],
}
NOTES_ALL = [
    "A sign counts only strictly before the plan change. In a round without one it counts up to the changes' own "
    "moments spread over those rounds, never past the plant or the end (a sign that only says it is later in the "
    "round predicts nothing).",
    "What the other side sees: only what its players saw, heard or read in the kill feed, and the scoreboard (the "
    "indicators' rules). What the side knew: the kill feed, the enemies its living players saw or heard, enemy "
    "grenades as they first knew of them, its own fog of war, the clock; and area control's flips (an area moving "
    "from one side's control to the other), which rest on where every player really stood.",
]


def _open_until(rec: dict) -> float:
    return min(t for t in (rec["plant"][0] if rec["plant"] else None, rec["end"], rec["alive_low"]) if t is not None)


def change_of(rec: dict, side: str) -> dict | None:
    """The round's plan change in one shape for both sides: t, t1 (the span's end), src, dst, kind (the third level),
    players."""
    c = rec["plan"]["change"]
    if c is None:
        return None
    if side == "T":
        end = c["hit_t"] if c["hit_t"] is not None and c["hit_t"] > c["t"] else c["t"]
        if rec["plant"] and rec["plant"][1] == c["dst"]:
            end = max(end, rec["plant"][0])
        return {"t": c["t"], "t1": end, "src": c["src"], "dst": c["dst"], "kind": c["cls"], "players": c["movers"]}
    return {"t": c["t"], "t1": c["t1"], "src": c["src"], "dst": c["dst"], "kind": c["when"], "players": c["players"]}


def path_of(change: dict | None) -> list[str]:
    """The round's Y at each level of the tree ([] without a plan change)."""
    if change is None:
        return []
    r = route(change["src"], change["dst"])
    return ["a plan change", r, f"{r}, {change['kind']}"]


def _round_row(rec: dict, side: str, ind: dict | None, own: list[dict], opponent: str) -> dict:
    ch = change_of(rec, side)
    extra = [{"id": "opponent", "variant": opponent, "t": PRE_ROUND_T, "perceived_by": "public", "evidence": {}}]
    seen = (ind or {}).get("indicators") or []
    knew = [x for x in seen if x["t"] < 0] + own + list(rec["cues"])
    lists = {OTHER[side].lower(): extra + seen, side.lower(): extra + knew}
    return {"key": rec["key"], "type": -1, "setup_t": ch["t"] if ch else None, "rule": "plan change",
            "buy": rec["buy"], "won": rec["won"], "plant": rec["plant"][1] if rec["plant"] else None,
            "prev": (ind or {}).get("prev"), "facts": (ind or {}).get("facts", {}), "fast": False, "eco": False,
            "sp": [ch["t"], ch["t1"]] if ch else None, "op": ch["t"] if ch else None, "change": ch,
            "plan": rec["plan"], "names": rec["names"], "open_until": _open_until(rec), "path": path_of(ch),
            **lists}


def occurrences(x: dict) -> list[Occurrence]:
    """A round's event for events_y: its plan change, from its moment, on its path down the tree."""
    return [Occurrence(x["sp"][0], tuple(x["path"]), x["sp"][1])] if x["path"] else []


def event_level(rows: list[dict]) -> EventLevel:
    """The plan change's tree over `rows` (rows_of), each round's window its `open_until`."""
    return tree([occurrences(x) for x in rows], [x["open_until"] for x in rows])


def _history(rows: list[dict], side: str) -> None:
    """The round before (same half) changed its plan (T: also, a possible fake): a public sign (the other side watched
    it)."""
    at = {x["key"]: x for x in rows}
    for x in rows:
        prev = at.get(x["prev"]) if x["prev"] else None
        if prev is None or prev["change"] is None:
            continue
        kinds = ["changed"] + (["faked"] if prev["change"]["kind"] == "possible fake" else [])
        for variant in kinds:
            sign = {"id": "prev_change", "variant": variant, "t": PRE_ROUND_T, "perceived_by": "public",
                    "evidence": {"round": prev["key"]}, "parent": "prev_change:changed" if variant != "changed" else None,
                    "depth": int(variant != "changed")}
            for lst in LISTS[side]:
                x[lst].append(sign)


def rows_of(demos: list[Path], roster: set[str], side: str, opponent=lambda stem: "",
            openers: dict[str, Openers] | None = None) -> list[dict]:
    """The roster's rounds on `side` of `demos` (module doc), each with both lists' sign occurrences expanded on the
    tree; `openers`: demo stem -> its map's opening utility (openers.py)."""
    rows = []
    for d in demos:
        ind = {r["key"]: r for r in demo_indicators(d, roster)[side]}
        own = {r["key"]: r["indicators"] for r in demo_knowledge(d, roster)[side]}
        recs = demo_plans(d, roster, (openers or {}).get(d.stem))[side]
        rows += [_round_row(rec, side, ind.get(rec["key"]), own.get(rec["key"], []), opponent(d.stem))
                 for rec in recs]
    _history(rows, side)
    for x in rows:
        for lst in LISTS[side]:
            x[lst] = expand(x[lst])
    return rows


def result(demos: list[Path], roster: set[str], side: str = "T", stages: Stages | None = None) -> dict:
    stages = stages or Stages()
    demos = [Path(d) for d in demos]
    opp = opponents([d.stem for d in demos])
    theirs = load_opponents(demos, roster)
    openers = map_openers(demos, roster, theirs)
    rows = rows_of(demos, roster, side, lambda stem: opp.get(stem, ""), openers)
    stages.done(f"{side} rounds")
    level = event_level(rows)
    match = [x["key"].rsplit(":", 1)[0] for x in rows]
    found = {}
    for lst in LISTS[side]:
        parents = {f"{i['id']}:{i['variant']}": i.get("parent") for x in rows for i in x[lst]}
        found[lst] = search_events(level, [x[lst] for x in rows], match, parents)
    stages.done(f"{side} search")
    frows = _field(demos, theirs, side, rows, level, found, openers)
    stages.done(f"{side} field")
    return _out(demos, roster, side, rows, level, found, frows, openers)


def depth_nodes(level: EventLevel, d: int) -> list[int]:
    """The tree's nodes at depth d (0: any plan change), in tree order: a level's Ys."""
    return [j for j, p in enumerate(level.nodes) if len(p) == d + 1]


def _level_y(paths: list[list[str]], level: EventLevel, d: int) -> list[int]:
    """Per round its Y at depth d: the index of its path's node among depth_nodes (-1: no change, or not there)."""
    at = {level.nodes[j]: n for n, j in enumerate(depth_nodes(level, d))}
    return [at.get(tuple(p[:d + 1]), -1) if len(p) > d else -1 for p in paths]


def _field(demos: list[Path], theirs: dict[str, frozenset[str]], side: str, rows: list[dict], level: EventLevel,
           found: dict, openers: dict[str, Openers]) -> list[dict]:
    """The other teams' rounds on the side in the same demos, read the same way; each row gets the field's numbers
    (indicators/field.py) at its depth (a field round's Y by its path; a route the team never took is no Y). A field
    round is cut as events_y cuts the field's own "any plan change" node."""
    frows = []
    for d in demos:
        frows += rows_of([d], set(theirs[d.stem]), side, openers=openers)
    flevel = event_level(frows)
    fcut = cuts(flevel, 0) if flevel.nodes else [x["open_until"] for x in frows]
    fpaths = [x["path"] for x in frows]
    fys = {d: _level_y(fpaths, level, d) for d in range(len(DEPTHS[side]))}
    for lst, s in found.items():
        ffirst = [before_setup(x[lst], c) for x, c in zip(frows, fcut)]
        s["ffirst"] = ffirst
        for d in range(len(DEPTHS[side])):
            local = {j: n for n, j in enumerate(depth_nodes(level, d))}
            mine = [w for w in s["rows"] if w["y"] in local]
            for w in mine:                     # compare reads the row's y at the level: the local index, then back
                w["y"] = local[w["y"]]
            compare(mine, ffirst, fys[d])
            back = {n: j for j, n in local.items()}
            for w in mine:
                w["y"] = back[w["y"]]
    return frows


def versus_field(rows: list[dict], frows: list[dict], side: str) -> list[dict]:
    """Any plan change and each kind, the team against the field (the other teams' rounds on the side in the same
    matches): k of n each, and the exact test within matches the indicators use (search.match_p: each match deals its
    rounds of the kind at random between its two teams; p_more P(team >= k), p_less P(team <= k))."""
    match = lambda x: x["key"].rsplit(":", 1)[0]
    out = []
    for kind in ("any",) + KINDS[side]:
        has = lambda x: x["change"] is not None and kind in ("any", x["change"]["kind"])
        strata = []
        for m in sorted({match(x) for x in rows + frows}):
            a = [has(x) for x in rows if match(x) == m]
            b = [has(x) for x in frows if match(x) == m]
            strata.append((len(a) + len(b), sum(a) + sum(b), len(a)))
        k = sum(has(x) for x in rows)
        out.append({"kind": kind, "k": k, "n": len(rows), "fk": sum(has(x) for x in frows), "fn": len(frows),
                    "p_more": _sig(match_p(k, strata)), "p_less": _sig(1.0 - match_p(k + 1, strata))})
    return out


def _sig(v: float) -> float:
    return float(f"{v:.3g}")


def tendencies(rows: list[dict], side: str) -> list[dict]:
    """Per round the context the tendencies read (score state, streak, economy, the round of the half) and its plan
    change flags, for the indicators' Tendencies section."""
    out = []
    for x in rows:
        f, c = x["facts"] or {}, x["change"]
        out.append({"key": x["key"], "side": side, "change": c is not None, "kind": c["kind"] if c else None,
                    "src": c["src"] if c else None, "dst": c["dst"] if c else None, "t": c["t"] if c else None,
                    "plan": x["plan"].get("plan") if side == "T" else None,
                    "score": f.get("score"), "match_point": f.get("match_point"), "streak": f.get("streak"),
                    "buy": f.get("buy", x["buy"]), "opp_buy": f.get("opp_buy"), "loss_level": f.get("loss_level"),
                    "round": round_class(f) if f else None, "half": f.get("half"), "won": x["won"]})
    return out


def _first_seen(rows: list[dict], lst: str) -> list[dict[str, tuple[float, dict]]]:
    """Per round, each sign key of the list -> its first time and that occurrence's evidence (uncut)."""
    out = []
    for x in rows:
        f: dict[str, tuple[float, dict]] = {}
        for i in x[lst]:
            k = f"{i['id']}:{i['variant']}"
            if k not in f or i["t"] < f[k][0]:
                f[k] = (float(i["t"]), i.get("evidence") or {})
        out.append(f)
    return out


def _family(ind_id: str) -> str:
    return CUE_FAMILY.get(ind_id) or ("own" if ind_id in OWN else family(ind_id))


def _catalogue(rows: list[dict], found: dict, side: str) -> list[dict]:
    """Every sign of a row, per list (one key can mean two things: "steps:A site" is the Ts heard on A in what the
    CTs knew, the CTs heard there in what the Ts see), in words, with its tree place and its occurrences (round, first
    time, evidence; NOT cut: each level's `cuts` says which count) and the field's (round, time before the field's
    cut)."""
    out = []
    for lst, s in found.items():
        tree_of = {f"{i['id']}:{i['variant']}": i for x in rows for i in x[lst]}
        first = _first_seen(rows, lst)
        for k in sorted({w["x"] for w in s["rows"]}):
            node, (ind_id, variant) = tree_of[k], k.split(":", 1)
            occ = [[i, round(f[k][0], 2), f[k][1]] for i, f in enumerate(first) if k in f]
            out.append({"x": k, "id": ind_id, "variant": variant, "family": _family(ind_id),
                        "name": ind_id, "words": say(ind_id, variant, side, lst), "n": len(occ),
                        "parent": node.get("parent"), "depth": node.get("depth", 0), "list": lst, "occ": occ,
                        "focc": [[i, round(f[k], 2)] for i, f in enumerate(s["ffirst"]) if k in f]})
    return out


def _level_out(side: str, lst: str, d: int, level: EventLevel, s: dict, cat: list[dict], paths: list[list[str]]
               ) -> dict:
    """Depth d of one list as the indicators page reads a level (indicators/result.py's level shape and COLS), with
    `cuts`: per Y per round the time up to which a sign counts (events_y's cut of its node)."""
    at = {c["x"]: i for i, c in enumerate(cat) if c["list"] == lst}
    nodes = depth_nodes(level, d)
    local = {j: n for n, j in enumerate(nodes)}
    mine = [w | {"y": local[w["y"]], "x": at[w["x"]], "parent": at.get(cat[at[w["x"]]]["parent"], -1),
                 "depth": cat[at[w["x"]]]["depth"]} for w in s["rows"] if w["y"] in local]
    y = _level_y(paths, level, d)
    names = [level.nodes[j][-1] for j in nodes]
    name = LISTS[side][lst]
    return {"what": f"{name.lower()}, Y: {DEPTHS[side][d]}", "label": f"{name}: {DEPTHS[side][d]}", "y": y,
            "ys": [{"name": n, "size": level.size(j), "areas": [], "types": []} | play(d, n, side)
                   for n, j in zip(names, nodes)],
            "cuts": [s["cuts"][j] for j in nodes], "cols": list(COLS),
            "rows": [[_sig(w[c]) if c in ("p", "p_pool", "q") and w.get(c) is not None else w.get(c) for c in COLS]
                     for w in mine],
            "counts": {"ys": len(nodes), "typed": sum(v >= 0 for v in y), "rows": len(mine), "excluded": 0,
                       "q05": sum(w["q"] <= 0.05 for w in mine),
                       "trust": {t: sum(w["trust"] == i for w in mine) for i, t in enumerate(TRUST)},
                       "field": {t: sum(w.get("f_label") == i for w in mine) for i, t in enumerate(FIELD_LABELS)},
                       "pruned_nodes": s["pruned"]["nodes"], "pruned_signature": s["pruned"]["signature"]}}


def _out(demos: list[Path], roster: set[str], side: str, rows: list[dict], level: EventLevel, found: dict,
         frows: list[dict], openers: dict[str, Openers]) -> dict:
    cat = _catalogue(rows, found, side)
    keep = ("key", "type", "setup_t", "rule", "buy", "won", "plant", "prev", "facts", "fast", "eco", "sp", "op",
            "change", "plan", "names")
    paths, fpaths = [x["path"] for x in rows], [x["path"] for x in frows]
    levels = {f"{lst}_d{d}": _level_out(side, lst, d, level, s, cat, paths) for lst, s in found.items()
              for d in range(len(DEPTHS[side]))}
    changed = [x["change"] for x in rows if x["change"] is not None]
    return {"side": side, "team": team([d.stem for d in demos]),
            "map": demo_plans(demos[0], roster, openers.get(demos[0].stem))["map"],
            "built": datetime.now().isoformat(timespec="seconds"),
            "config": {k: getattr(config, k) for k in dir(config)
                       if k.startswith(("INDICATOR_", "TROT_", "EVENTY_", "PLAY_FAKE_", "PLAN_"))},
            "demos": [str(d) for d in demos], "roster": sorted(roster), "lambda": 0.0,
            "families": SIGN_FAMILIES | FAMILIES | {"own": "Their own side"}, "notes": NOTES[side] + NOTES_ALL,
            "trust_rule": trust_rule(), "types": [], "moment": MOMENT[side], "level_order": list(levels),
            "lists": LISTS[side], "heldout_lists": {lst: s["heldout"] for lst, s in found.items()},
            "rounds": [{k: x[k] for k in keep} for x in rows], "indicators": cat, "levels": levels,
            "hypotheses": [], "field_labels": list(FIELD_LABELS),
            "field_rounds": [{k: x[k] for k in ("key", "type", "setup_t", "buy", "won", "plant", "eco", "fast", "sp",
                                                 "op", "change")} for x in frows],
            "field_y": {k: _level_y(fpaths, level, int(k.rsplit("_d", 1)[1])) for k in levels},
            "openers": sorted({i for o in openers.values() for i in o.ids}),
            "versus": versus_field(rows, frows, side),
            "tendencies": tendencies(rows, side), "field_tendencies": tendencies(frows, side),
            "counts": {"rounds": len(rows), "changed": len(changed),
                       "kinds": {k: sum(c["kind"] == k for c in changed) for k in KINDS[side]},
                       "field_rounds": len(frows), "field_changed": sum(x["change"] is not None for x in frows),
                       "field_kinds": {k: sum(x["change"] is not None and x["change"]["kind"] == k for x in frows)
                                       for k in KINDS[side]},
                       "no_plan": sum(x["plan"].get("plan") is None for x in rows) if side == "T" else None,
                       "instances": sum(len(x[lst]) for x in rows for lst in LISTS[side]), "searched": len(cat),
                       "typed": 0}}
