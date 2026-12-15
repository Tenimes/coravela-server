"""The plays as a tree of openings (v7, designs/play_match_design.md section 3d).

Every match starts at freeze end, so two rounds of a play share it from 0 to their split time t* (distance.prefix).
Within a play (a group above c(n), group.py) the rounds stay together for different lengths: a common start, then
branches that keep on together longer (the same opening into a B execute or an A split). Per play, the rounds are
joined by average linkage on t* (UPGMA; the similarity of two clusters is the mean t* of their pairs, every pair of
team rounds read, matched or not, 0 where the score shares nothing), so a merge height is "together until about t"
and a parent always splits no later than its children (UPGMA heights are monotone).

The dendrogram is read as branches (`_branch`): walking down from a cluster, a round that parts alone leaves the
branch at the merge's time (it is listed in `left`, an ending of the branch); where a cluster splits into two parts
of two rounds or more, the branch ends at a BRANCH POINT at that time and each part is a child branch; a last pair
parting ends the branch too. A node is {"id", "group" (the play's index at the cut), "parent", "t" (when the branch
splits or its last rounds part, s since freeze end), "rounds" (round indices), "children", "left": [[round, t]]}.
The roots are the plays themselves (the opening each play's rounds share)."""
from __future__ import annotations

from collections.abc import Callable

import numpy as np
from scipy.cluster.hierarchy import linkage
from scipy.spatial.distance import squareform


def tree(groups: list[list], nodes: list[dict], together: Callable[[int, int], float]) -> list[dict]:
    """The branches of the plays at one cut (`groups`: the result's [[centre, members], ...] in play order; `nodes`:
    the result's nodes; `together(a, b)`: the split time t* of two team rounds, 0 when they share nothing)."""
    out: list[dict] = []
    for g, (centre, members) in enumerate(groups):
        rounds = [nodes[i]["play"] for i in [centre, *(m[0] for m in members)]]
        t = np.array([[together(a, b) if a != b else 0.0 for b in rounds] for a in rounds])
        top = float(t.max(initial=0.0)) + 1.0
        dist = top - t
        np.fill_diagonal(dist, 0.0)
        z = linkage(squareform(dist, checks=False), method="average")
        _branch(len(rounds) * 2 - 2, z, rounds, top, g, None, out)
    return out


def _leaves(z: np.ndarray, n: int, k: int) -> list[int]:
    """The original indices under cluster k of linkage z over n points."""
    if k < n:
        return [k]
    a, b = int(z[k - n, 0]), int(z[k - n, 1])
    return _leaves(z, n, a) + _leaves(z, n, b)


def _branch(k: int, z: np.ndarray, rounds: list[int], top: float, g: int, parent: int | None, out: list[dict]) -> int:
    """Cluster k as a branch node appended to `out` (with its child branches after it); returns its id."""
    n = len(rounds)
    me = len(out)
    node = {"id": me, "group": g, "parent": parent, "t": 0.0,
            "rounds": sorted(rounds[i] for i in _leaves(z, n, k)), "children": [], "left": []}
    out.append(node)
    cur = k
    while cur >= n:
        a, b, h = int(z[cur - n, 0]), int(z[cur - n, 1]), float(z[cur - n, 2])
        when = round(top - h, 1)
        sa, sb = len(_leaves(z, n, a)), len(_leaves(z, n, b))
        if sa >= 2 and sb >= 2:
            node["t"] = when
            big, small = (a, b) if (sa, -a) >= (sb, -b) else (b, a)
            node["children"] = [_branch(big, z, rounds, top, g, me, out), _branch(small, z, rounds, top, g, me, out)]
            return me
        if sa == 1 and sb == 1:
            node["t"] = when
            node["left"] += [[rounds[a], when], [rounds[b], when]]
            return me
        alone, cur = (a, b) if sa == 1 else (b, a)
        node["left"].append([rounds[alone], when])
    return me


def branch_points(nodes_tree: list[dict], keys: list[str]) -> list[dict]:
    """The branch points (nodes with child branches) as the trigger step reads them: {"node", "group", "time",
    "children", "rounds": round keys}."""
    return [{"node": x["id"], "group": x["group"], "time": x["t"], "children": x["children"],
             "rounds": [keys[r] for r in x["rounds"]]} for x in nodes_tree if x["children"]]
