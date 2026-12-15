"""Grouping (designs/play_match_design.md, section 3): matched openings into recurring plays.

v7: every match is anchored at freeze end and a pair of rounds has one, so a round's opening is one node (the round,
its span 0 to the median split time of its matches) and the edge between two nodes is their match, carrying its
alignment (S, the timing offset, the reported utility and each round's split time), so the page plays a pair from
the scored alignment, never from a node's median span.

Groups around a centre (v5; `centres`) at every cut the page offers (`cuts`): among the nodes left, the node with the
most neighbours (S >= c) is a centre, its group the neighbours that also match at least PLAYMATCH_GROUP_MIN_SHARE of
the other members; the group leaves the pool and the next centre is picked. v7 then:
  merge  (`merge`): a smaller group joins a larger one when every node of it matches the larger group's centre at
         S >= c x PLAYMATCH_MERGE_RELAX and at least PLAYMATCH_GROUP_MIN_SHARE of its members at that S (the greedy
         pick had split one play around two centres); repeated until nothing merges, smallest groups first.
  chance (null.py): a group of n is a play only when its members' mean S to the centre is above c(n); the others are
         kept apart (`below`), with their statistic, for the page to show.
Deterministic (no randomness, every tie broken by index). One node a round per group."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from src import config
from src.layer3_reads.playmatch.null import Chance

EPS = 1e-9
Group = tuple[int, list[tuple[int, float, float]]]       # (centre, [(member, S to the centre, share), ...])


@dataclass
class Node:
    play: int                                # the round (index into the team's rounds)
    phase: str                               # "pre": the opening
    occ: list[tuple[float, float]] = field(default_factory=list)

    def span(self) -> tuple[float, float]:
        """0 and the median split time of its matches (s since freeze end)."""
        return float(np.median([o[0] for o in self.occ])), float(np.median([o[1] for o in self.occ]))


def nodes(matches: list[dict]) -> tuple[list[Node], list[tuple[int, int]]]:
    """(the nodes: one per round with a match, in order of first appearance best match first; per match the node of
    its `a` and of its `b`). `matches`: team matches with a, b (rounds), phase, S and seg."""
    out: list[Node] = []
    of: dict[int, int] = {}
    ends = [(-1, -1)] * len(matches)
    for m in sorted(range(len(matches)), key=lambda k: -matches[k]["S"]):
        q = matches[m]
        pair = []
        for play, span in ((q["a"], tuple(q["seg"][:2])), (q["b"], tuple(q["seg"][2:]))):
            if play not in of:
                of[play] = len(out)
                out.append(Node(play, q["phase"]))
            out[of[play]].occ.append(span)
            pair.append(of[play])
        ends[m] = (pair[0], pair[1])
    return out, ends


def centres(ns: list[Node], best_s: dict[tuple[int, int], float], c: float) -> list[Group]:
    """v5's groups at a cut c (section 3), in the order found. Greedy and deterministic: among the nodes left, the
    centre is the one with the most neighbours (matched with S >= c; ties: the higher sum of those S, then the lower
    index); its members those neighbours that also match at least PLAYMATCH_GROUP_MIN_SHARE of the group's other
    members (its share; centre not counted: every member matches it): while some do not, the weakest (lowest share,
    then lowest S to the centre, then the higher index) is dropped and the shares recomputed, to a fixed point. The
    group (2 or more) leaves the pool; repeat until no node left has a neighbour."""
    adj = _adjacency(best_s, c)
    pool, out = set(adj), []
    while pool:
        near = {x: {y: v for y, v in adj[x].items() if y in pool} for x in pool}
        x = min(pool, key=lambda i: (-len(near[i]), -sum(near[i].values()), i))
        if not near[x]:
            break
        members = sorted(near[x], key=lambda i: (-near[x][i], i))
        while True:
            share = _shares(members, adj)
            weak = min(members, key=lambda i: (share[i], near[x][i], -i))
            if share[weak] >= config.PLAYMATCH_GROUP_MIN_SHARE - EPS:
                break
            members.remove(weak)
        out.append((x, [(y, near[x][y], share[y]) for y in members]))
        pool -= {x, *members}
    return out


def _adjacency(best_s: dict[tuple[int, int], float], c: float) -> dict[int, dict[int, float]]:
    adj: dict[int, dict[int, float]] = {}
    for (p, q), sc in best_s.items():
        if sc >= c - EPS:
            adj.setdefault(p, {})[q] = sc
            adj.setdefault(q, {})[p] = sc
    return adj


def _shares(members: list[int], adj: dict[int, dict[int, float]]) -> dict[int, float]:
    """Each member's share of the group's other members (centre not counted) it is matched with (`adj` holds only
    edges at or above the cut); 1 when it is the only member."""
    n = len(members) - 1
    return {i: 1.0 if not n else sum(j in adj.get(i, {}) for j in members if j != i) / n for i in members}


def merge(groups: list[Group], best_s: dict[tuple[int, int], float], c: float) -> tuple[list[Group], list[int]]:
    """(the groups after merging, per group how many smaller groups it absorbed). A group g joins a strictly larger
    group G when each of g's nodes matches G's centre at S >= c x PLAYMATCH_MERGE_RELAX and at least
    PLAYMATCH_GROUP_MIN_SHARE of G's members at that S; it joins the largest such G (then the lower centre index).
    The smallest groups are tried first (then the lower centre index), and the pass repeats until nothing merges.
    A merged node keeps its S to G's centre and its share of G's members as they stood."""
    relaxed = _adjacency(best_s, c * config.PLAYMATCH_MERGE_RELAX)
    gs = [(x, list(m)) for x, m in groups]
    absorbed = [0] * len(gs)
    while True:
        done = False
        for k in sorted(range(len(gs)), key=lambda i: (len(gs[i][1]), gs[i][0])):
            into = _host(gs, k, relaxed)
            if into is not None:
                x, mem = gs[into]
                old = [y for y, _, _ in mem]
                for y in [gs[k][0], *(y for y, _, _ in gs[k][1])]:
                    share = sum(z in relaxed.get(y, {}) for z in old) / len(old)
                    mem.append((y, relaxed[x][y], share))
                mem.sort(key=lambda r: (-r[1], r[0]))
                absorbed[into] += 1 + absorbed[k]
                del gs[k], absorbed[k]
                done = True
                break
        if not done:
            return gs, absorbed


def _host(gs: list[Group], k: int, relaxed: dict[int, dict[int, float]]) -> int | None:
    """The group group k merges into (None: none takes it): the largest strictly larger group whose centre every node
    of k matches at the relaxed cut, each matching PLAYMATCH_GROUP_MIN_SHARE of its members there."""
    own = [gs[k][0], *(y for y, _, _ in gs[k][1])]
    hosts = sorted((i for i in range(len(gs)) if len(gs[i][1]) > len(gs[k][1])), key=lambda i: (-len(gs[i][1]), gs[i][0]))
    for i in hosts:
        x, mem = gs[i]
        old = [y for y, _, _ in mem]
        if all(x in relaxed.get(y, {}) and sum(z in relaxed.get(y, {}) for z in old) / len(old)
               >= config.PLAYMATCH_GROUP_MIN_SHARE - EPS for y in own):
            return i
    return None


def statistic(group: Group) -> float:
    """A group's statistic for the chance test: its members' mean S to the centre."""
    return float(np.mean([s for _, s, _ in group[1]])) if group[1] else 0.0


def cuts(best_s: dict[tuple[int, int], float]) -> list[float]:
    """The cuts the page offers: from PLAYMATCH_PAIR_LIST_MIN_S (no match is listed under it) every
    PLAYMATCH_GROUP_CUT_STEP up to the best edge (above it nothing groups)."""
    top = max(best_s.values(), default=0.0)
    step, lo = config.PLAYMATCH_GROUP_CUT_STEP, config.PLAYMATCH_PAIR_LIST_MIN_S
    return [round(lo + k * step, 2) for k in range(int(np.floor((top - lo) / step + EPS)) + 1)] if top >= lo else []


def group(matches: list[dict], ch: Chance) -> dict:
    """From the listed team matches: nodes (play, phase, t0, t1, n: matches), per match its two nodes (`ends`), edges
    [[p, q, S, offset of q against p, utility, p's split time, q's split time]] and the groups at every cut:
    {"cuts", "at": per cut the plays [[centre, [[member, S to the centre, share], ...]], ...] (merged, above c(n)),
    "stats": per cut per play {"n", "stat", "c", "expected", "merged"}, "below": per cut the groups at or under c(n)
    [[centre, members, stats]], "made": per cut {"centre": groups before merging, "merged": after, "absorbed",
    "plays": above c(n)}}."""
    ns, ends = nodes(matches)
    best: dict[tuple[int, int], int] = {}
    for m, (p, q) in enumerate(ends):
        best[(min(p, q), max(p, q))] = m
    out_edges = []
    for (p, q), m in sorted(best.items()):
        x = matches[m]
        p_is_a = ends[m][0] == p
        tp, tq = (x["seg"][1], x["seg"][3]) if p_is_a else (x["seg"][3], x["seg"][1])
        out_edges.append([p, q, x["S"], round((1.0 if p_is_a else -1.0) * x["shift"], 1), x.get("utility"), tp, tq])
    best_s = {key: matches[m]["S"] for key, m in best.items()}
    grid = cuts(best_s)
    groups = {"cuts": grid, "at": [], "stats": [], "below": [], "made": []}
    for c in grid:
        first = centres(ns, best_s, c)
        merged, absorbed = merge(first, best_s, c)
        plays, stats, below = [], [], []
        for g, k in zip(merged, absorbed):
            n, stat = 1 + len(g[1]), statistic(g)
            info = {"n": n, "stat": round(stat, 3), "c": round(ch.threshold(n), 3),
                    "expected": round(ch.expected(stat, n), 3), "merged": k}
            entry = [g[0], [[y, s, round(sh, 3)] for y, s, sh in g[1]]]
            if ch.passes(stat, n):
                plays.append(entry)
                stats.append(info)
            else:
                below.append(entry + [info])
        groups["at"].append(plays)
        groups["stats"].append(stats)
        groups["below"].append(below)
        groups["made"].append({"centre": len(first), "merged": len(merged), "absorbed": sum(absorbed),
                               "plays": len(plays)})
    return {"nodes": [{"play": n.play, "phase": n.phase, "t0": round(n.span()[0], 1), "t1": round(n.span()[1], 1),
                       "n": len(n.occ)} for n in ns],
            "ends": ends, "edges": out_edges, "groups": groups}


def nearest_field(pairs: list[dict], kind: list[str], n_team: int, index: list[int]) -> tuple[list, list[bool]]:
    """Per team round, its best field S and whether that beats its best team S ("theirs"); `kind` names each play's
    side of the comparison ("team", "field", "pseudo": the null's, left out here), `index` maps a play to its round."""
    fld, own = [None] * n_team, [0.0] * n_team
    for p in pairs:
        ka, kb = kind[p["a"]], kind[p["b"]]
        if ka == kb == "team":
            for k in (p["a"], p["b"]):
                own[index[k]] = max(own[index[k]], p["S"])
        elif {ka, kb} == {"team", "field"}:
            k = index[p["a"] if ka == "team" else p["b"]]
            fld[k] = p["S"] if fld[k] is None else max(fld[k], p["S"])
    return fld, [f is not None and f > t for f, t in zip(fld, own)]
