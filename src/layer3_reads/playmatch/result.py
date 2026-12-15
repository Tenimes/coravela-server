"""One side's play matching from demos to the result (designs/play_match_design.md, section 4), v7: the team's rounds'
OPENINGS (freeze end to the plant, segment.opening), one anchored match per pair of rounds with its sentence, the
nodes (a round's opening), their matches as edges, the centre groups at every cut merged and tested against chance
(c(n), null.py), the tree of each cut's plays (tree.py) and its branch points, the field's badge per play (field.py).
The tracks for playback and the page are the report's (src/report/playmatch.py): layer 3 never imports the report."""
from __future__ import annotations

import dataclasses
import time
from datetime import datetime
from pathlib import Path

from src import config
from src.layer2_round.geometry import Geometry
from src.layer3_reads.playmatch.distance import pairwise
from src.layer3_reads.playmatch.field import FieldMatch, compare
from src.layer3_reads.playmatch.group import group, nearest_field
from src.layer3_reads.playmatch.label_set import excluded, label_set
from src.layer3_reads.playmatch.load import load
from src.layer3_reads.playmatch.model import Play
from src.layer3_reads.playmatch.null import Chance, chance, pseudo_rounds
from src.layer3_reads.playmatch.rules import RULES, failed, page_cut
from src.layer3_reads.playmatch.segment import opening
from src.layer3_reads.playmatch.spans import cut_index, play_order
from src.layer3_reads.playmatch.tree import branch_points, tree
from src.layer3_reads.playmatch.words import buy, dropped, grenades, sentence


class Stages:
    """Wall time per stage, printed as each ends and kept for the result."""

    def __init__(self) -> None:
        self.start = self.last = time.perf_counter()
        self.seconds: dict[str, float] = {}

    def done(self, name: str) -> None:
        now = time.perf_counter()
        self.seconds[name] = round(now - self.last, 2)
        self.last = now
        print(f"[playmatch] {name}: {self.seconds[name]:.1f} s", flush=True)

    def total(self) -> float:
        return round(time.perf_counter() - self.start, 2)


def read_roster(path: Path) -> set[str]:
    return {s.strip() for s in path.read_text().replace("\n", ",").split(",") if s.strip()}


def result(demos: list[Path], roster: set[str], side: str, stages: Stages | None = None,
           exclude_labels: list[Path] | None = None) -> dict:
    """The section 4 result without `tracks`: the team's rounds (`plays`, with nearest_field and theirs), the listed
    team matches best first (`matches`: S >= PLAYMATCH_PAIR_LIST_MIN_S and passing the rule, rules.py; `ruled_out`:
    how many such matches the rule left out; a and b the rounds, `seg` on each round's clock since freeze end, `na` /
    `nb` the two nodes, each with its `text`, `dropped_text` and `reported`: grenades and buy, never scored), `nodes`,
    `edges`, `groups` (group.py: per cut the plays above c(n), their stats, the groups below it, the merge counts;
    `groups.field`: per cut and play, theirs or the map's standard against the field, field.py, with `field_rounds`
    the field rounds its examples name; `groups.field_below`: the same per group under c(n); `groups.tree`: per cut
    the plays' branches, tree.py), `chance` (the c(n) table and the null it came from), `branch_points` at the page
    cut, the `label_set` the founder labels on the page (label_set.py; none of its pairs of rounds in the
    `exclude_labels` files) and the `demos` and `roster` it ran on."""
    stages = stages or Stages()
    team, field, _, map_name = load(demos, roster, side)
    print(f"[playmatch] {side}: {len(team)} team and {len(field)} field rounds", flush=True)
    stages.done("plays")
    sc = score(team, field, map_name, side)
    stages.done("alignment")
    ch = chance(sc["null"], len(team), max(len(team), 2))
    stages.done("chance")
    listed = sorted(sc["listed"], key=lambda q: -q["S"])
    g = group(listed, ch)
    for q, (na, nb) in zip(listed, g.pop("ends")):
        q |= {"na": na, "nb": nb}
    g["groups"]["tree"] = [tree(at, g["nodes"], sc["together"]) for at in g["groups"]["at"]]
    stages.done("grouping")
    rows = compare(g["nodes"], g["groups"], sc["against"], len(team), len(field), [p.key for p in field],
                   [p.key for p in team])
    g["groups"]["field"] = [r[:len(at)] for r, at in zip(rows, g["groups"]["at"])]
    g["groups"]["field_below"] = [r[len(at):] for r, at in zip(rows, g["groups"]["at"])]
    stages.done("field")
    plays = [dataclasses.asdict(p) | {"nearest_field": f, "theirs": t} for p, f, t in zip(team, *sc["near"])]
    out = {"side": side, "map": map_name, "built": datetime.now().isoformat(timespec="seconds"),
           "seconds": stages.total(), "stage_seconds": dict(stages.seconds),
           "config": {k: getattr(config, k) for k in dir(config) if k.startswith("PLAYMATCH_")},
           "demos": [str(d) for d in demos], "roster": sorted(roster),
           "plays": plays, "matches": listed,
           "field_rounds": _examples(g["groups"]["field"] + g["groups"]["field_below"], field),
           "ruled_out": {"n": len(sc["ruled"])} | {r: sum(r in q["failed"] for q in sc["ruled"]) for r in RULES},
           "chance": chance_info(ch, sc)} | g
    out["cut"] = best_cut(out["groups"], side)
    out["branch_points"] = page_branch_points(out)
    out["label_set"] = label_set(plays, listed, side, sc["ruled"], excluded(exclude_labels or []), bars(out),
                                 out["cut"])
    return out


def bars(res: dict) -> list[tuple[bool, float, list[tuple[int, int]]]]:
    """The groups at the result's cut as the label set's c(n) stratum reads them: above c(n) or not, how far the
    statistic is from it, the (centre, member) pairs of rounds."""
    g = res["groups"]
    k = cut_index(g["cuts"], res["cut"])
    if k is None:
        return []
    play = lambda i: res["nodes"][i]["play"]
    rows = [(True, st, c, m) for (c, m), st in zip(g["at"][k], g["stats"][k])] + \
           [(False, st, c, m) for c, m, st in g["below"][k]]
    return [(up, abs(st["stat"] - st["c"]), [(play(c), play(y)) for y, *_ in m]) for up, st, c, m in rows]


def best_cut(groups: dict, side: str) -> float:
    """Where the page opens (the result's `cut`): v7, the cut whose plays above chance cover the most rounds (of
    equal cover, the higher cut: the tighter plays); the side's PLAYMATCH_PAGE_MIN_S_<side> when no cut has one."""
    cover = [(sum(1 + len(m) for _, m in at), c) for c, at in zip(groups["cuts"], groups["at"])]
    best = max(cover, default=(0, 0.0))
    return best[1] if best[0] else page_cut(side)


def chance_info(ch: Chance, sc: dict) -> dict:
    """The c(n) table as the result carries it: per size n its threshold, the run's team rounds (centres), the null
    pool per centre (field rounds and pseudo-rounds) and the expected chance groups a play may hold."""
    return {"c": ch.table(), "team_rounds": ch.team_rounds, "kinds": list(config.PLAYMATCH_NULL_KINDS),
            "field": sc["n_field"] if "field" in config.PLAYMATCH_NULL_KINDS else 0, "pseudo": sc["n_pseudo"],
            "groups": config.PLAYMATCH_CHANCE_GROUPS, "draws": config.PLAYMATCH_NULL_DRAWS}


def page_branch_points(res: dict) -> list[dict]:
    """The branch points of the plays at the result's cut (the trigger step reads them), each with its play's number."""
    g = res["groups"]
    k = cut_index(g["cuts"], res["cut"])
    if k is None:
        return []
    order = play_order(res)[k]
    out = branch_points(g["tree"][k], [p["key"] for p in res["plays"]])
    for b in out:
        b["play"] = order.index(b["group"]) + 1
    return out


def score(team: list[Play], field: list[Play], map_name: str, side: str, geo: Geometry | None = None) -> dict:
    """Every team opening scored against the team's others, the field's and the null's pseudo-rounds: `listed` (team
    matches at or above the list floor passing the rule, rounds as indices into `team`, the words read on the
    openings), `ruled` (team matches at or above the floor the rule rules out, each with what it `failed`),
    `against` (team-field matches at or above the floor passing the rule, field.py), `null` (per team round its S with
    every field round and pseudo-round, 0 under the floor or ruled out: null.py), `together(a, b)` (the split time t*
    of two team rounds, 0 when they share nothing: tree.py), `near` (nearest field S and theirs per team round) and
    the null's sizes. `geo`: another geometry than the map's (the tests' flat one; its scores are not cached)."""
    own = [opening(p) for p in team]
    theirs = [opening(p) for p in field]
    pseudo = pseudo_rounds(own, config.PLAYMATCH_NULL_PSEUDO if "pseudo" in config.PLAYMATCH_NULL_KINDS else 0,
                           config.PLAYMATCH_NULL_SEED)
    plays = own + theirs + pseudo
    kind = [p.team for p in plays]
    index = list(range(len(own))) + list(range(len(theirs))) + list(range(len(pseudo)))
    pairs = pairwise(plays, map_name, geo, cache=None if geo else config.OUTPUT_DIR / ".cache",
                     n_occ=len(own) + len(theirs))
    out = {"listed": [], "ruled": [], "against": [], "null": [[] for _ in own], "times": {},
           "n_field": len(theirs), "n_pseudo": len(pseudo)}
    for p in pairs:
        a, b = plays[p["a"]], plays[p["b"]]
        why = failed(side, p["seg"])
        ka, kb = kind[p["a"]], kind[p["b"]]
        if ka == kb == "team":
            out["times"][(index[p["a"]], index[p["b"]])] = (p["seg"][1] + p["seg"][3]) / 2 if p["S"] > 0 else 0.0
        elif "team" in (ka, kb) and ({ka, kb} - {"team"}) <= set(config.PLAYMATCH_NULL_KINDS):
            t = index[p["a"] if ka == "team" else p["b"]]
            out["null"][t].append(p["S"] if not why and p["S"] >= config.PLAYMATCH_PAIR_LIST_MIN_S else 0.0)
        if p["S"] < config.PLAYMATCH_PAIR_LIST_MIN_S:
            continue
        if {ka, kb} == {"team", "field"}:
            if not why:
                out["against"].append(_against(p, index, ka == "team"))
            continue
        if ka != kb:
            continue
        q = p | {"a": index[p["a"]], "b": index[p["b"]], "phase": "pre", "text": sentence(p, a, b),
                 "dropped_text": dropped(p, a, b), "reported": f"{grenades(a, b, p['grenades'], p['seg'])}; {buy(a, b)}"}
        (out["ruled"] if why else out["listed"]).append(q | ({"failed": why} if why else {}))
    times = out.pop("times")
    out["together"] = lambda x, y: times.get((min(x, y), max(x, y)), 0.0)
    out["near"] = nearest_field(pairs, kind, len(own), index)
    return out


def _against(p: dict, index: list[int], team_is_a: bool) -> FieldMatch:
    """A team-field match as field.py reads it: the team's round and opening first, the field's offset against it."""
    seg = p["seg"]
    ta, tb = (seg[0], seg[1]), (seg[2], seg[3])
    return FieldMatch(index[p["a"] if team_is_a else p["b"]], index[p["b"] if team_is_a else p["a"]], p["S"],
                      p["shift"] if team_is_a else -p["shift"], ta if team_is_a else tb, tb if team_is_a else ta)


def _examples(per_cut: list[list[dict]], field: list[Play]) -> dict[str, dict]:
    """The field rounds shown as a group's examples at some cut, as the page names and plays them: buy, how the
    round ended (for the field's side), its plant and span."""
    keys = {e["key"] for rows in per_cut for r in rows for e in r["examples"]}
    return {p.key: {"buy": p.buy, "round_plant": p.round_plant, "won": p.won, "plant_t": p.plant_t, "t0": p.t0,
                    "t1": p.t1} for p in field if p.key in keys}
