"""Event outcomes in the indicator search (designs/ct_pushes_design.md, section 2): Y is a timed EVENT of the round
("FUT's CTs push A Main", "a T rotation to B") instead of a play type. Generic: any reader that can say, per round,
when an event started and where it sits in a tree of Ys uses it (CT pushes, T rotations).

**Y**: a node of the event tree occurs in a round when an occurrence under it starts there; its time is the first
such start. Each occurrence names its path from the general to the specific (("any", "Middle", "group")); every
prefix is a node ("any", "any > Middle", "any > Middle > group"), its parent the shorter prefix.

**X counts before the event**: in a round with the event, strictly before the event's start (a pre-round X, t = -1,
always counts); in a round without it, strictly before the round's CUT for that Y, never past the round's window end
(the last moment the event could have started there, e.g. the T hit for a CT push). EVENTY_NO_EVENT_CUT says where:
"matched" (the default): the rounds without the event take the event's own start times, spread evenly over their
distribution (its quantiles, in a seeded order), so both kinds of round are read up to the same times and a sign
that only says "it is later in the round" (the clock, a lull) predicts nothing; "median": the event's median start;
"window": the window end (a late X then counts mostly in the rounds without the event).

**The table**: search.py per node, the same rules as the play types (k, n_X, n_Y, both ratios, base rates, lift,
matches, lead = the median seconds from X to the event's start over the k rounds, the luck check exact within
matches, the Ys shuffled within each match, the tree pruning); the round-history signs' order shuffle once over every
node (a pre-round X is the same for all of them; search.order_luck with every node as a column); then
Benjamini-Hochberg over every row of the event level, each row's held-up counts per node (heldout.consistency) and
the tell score and badge (trust.py). The shuffle moves the Ys and keeps each round's X as cut for its real Y (a round
with the event keeps the X it had before its start): information, as for the play types.

**Held out by match** (heldout.py, as for the play types): the whole event search again without each match (the
tree's nodes kept, the cuts and the luck check redone on the other matches), each row counted on the match left out
(at its cut of the full search); `ho_keep` / `ho_k` / `ho_n` per row, Strong only for a row found again
(trust.stable), and the badges' calibration.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from src import config
from src.layer3_reads.indicators.heldout import Fold, calibration, consistency, per_row
from src.layer3_reads.indicators.search import OrderNull, Rounds, before_setup, bh, order_luck, search
from src.layer3_reads.indicators.trust import LEVELS as TRUST, factors, score, stable, trust

SEP = " > "


@dataclass(frozen=True)
class Occurrence:
    """One event in one round: its start `t` (seconds since freeze end), its path in the Y tree from the general to
    the specific, its end `t1` (the page marks the span) and what the page shows of it (`info`)."""
    t: float
    path: tuple[str, ...]
    t1: float | None = None
    info: dict = field(default_factory=dict)


@dataclass
class EventLevel:
    """The Y tree over the rounds: per node its path, parent (-1 at the top), and per round its first start (None: not
    in the round) and the index of that occurrence in the round's list; per round the window end."""
    nodes: list[tuple[str, ...]]
    parent: list[int]
    first: list[list[float | None]]
    which: list[list[int]]
    window: list[float]

    @property
    def names(self) -> list[str]:
        return [SEP.join(p) for p in self.nodes]

    def size(self, j: int) -> int:
        return sum(t is not None for t in self.first[j])


def tree(occurrences: list[list[Occurrence]], window: list[float]) -> EventLevel:
    """The event tree of `occurrences` (per round, any order) with each round's window end. Nodes in tree order: a
    parent before its children, siblings by how many rounds hold them (most first), then by name."""
    count: dict[tuple[str, ...], set[int]] = {}
    for i, occ in enumerate(occurrences):
        for o in occ:
            for d in range(1, len(o.path) + 1):
                count.setdefault(o.path[:d], set()).add(i)
    order: list[tuple[str, ...]] = []

    def visit(prefix: tuple[str, ...]) -> None:
        kids = sorted((p for p in count if len(p) == len(prefix) + 1 and p[:len(prefix)] == prefix),
                      key=lambda p: (-len(count[p]), p))
        for p in kids:
            order.append(p)
            visit(p)

    visit(())
    at = {p: j for j, p in enumerate(order)}
    first = [[None] * len(occurrences) for _ in order]
    which = [[-1] * len(occurrences) for _ in order]
    for i, occ in enumerate(occurrences):
        for k, o in enumerate(occ):
            for d in range(1, len(o.path) + 1):
                j = at[o.path[:d]]
                if first[j][i] is None or o.t < first[j][i]:
                    first[j][i], which[j][i] = float(o.t), k
    return EventLevel(order, [at.get(p[:-1], -1) for p in order], first, which, [float(w) for w in window])


def cuts(level: EventLevel, j: int) -> list[float]:
    """Node j's cut in every round (module doc): the event's start where it happened; else, capped by the window
    end, the event's start times spread over the rounds without it ("matched"), its median ("median") or nothing
    ("window")."""
    starts = np.array([t for t in level.first[j] if t is not None], dtype=float)
    empty = [i for i, t in enumerate(level.first[j]) if t is None]
    other = np.full(len(empty), np.inf)
    if len(starts) and config.EVENTY_NO_EVENT_CUT == "median":
        other[:] = float(np.median(starts))
    elif len(starts) and config.EVENTY_NO_EVENT_CUT == "matched":
        q = np.quantile(starts, (np.arange(len(empty)) + 0.5) / max(len(empty), 1))
        other = q[np.random.default_rng([config.INDICATOR_NULL_SEED, j]).permutation(len(empty))]
    out = [float(t) if t is not None else float(w) for t, w in zip(level.first[j], level.window)]
    for i, c in zip(empty, other):
        out[i] = min(out[i], float(c))
    return out


def not_as_parent(rows: list[dict], first: list[dict[str, float]], parents: dict[str, str | None] | None
                  ) -> list[dict]:
    """The rows less those whose sign has exactly its parent's rounds (before this Y's cut): a narrower sign that
    says the same thing ("a CT HE grenade on the first site" in every round of "a CT grenade on the first site")."""
    if not parents:
        return rows
    sets: dict[str, frozenset[int]] = {}
    has = lambda k: sets.setdefault(k, frozenset(i for i, f in enumerate(first) if k in f))   # noqa: E731
    return [w for w in rows if not ((p := parents.get(w["x"])) and has(p) == has(w["x"]))]


def _scored(rows: list[dict]) -> None:
    """The tell score, its parts and the badge of every row (trust.py, after heldout.consistency), in place."""
    for w in rows:
        f, v = factors(w), score(w)
        w |= {"score": round(v, 4), "trust": trust(v, w["q"], w["p_yx"], f["points"], w["ho_up"], w["ho_m"]),
              "s_gain": round(f["gain"], 4), "s_pts": round(f["points"], 4), "s_hat": round(f["hat"], 4),
              "s_low": round(f["low"], 4)}


def _subset(level: EventLevel, keep: list[int]) -> EventLevel:
    """The tree over the rounds `keep` only: the same nodes (a node's index stays), their times in those rounds."""
    return EventLevel(level.nodes, level.parent, [[f[i] for i in keep] for f in level.first],
                      [[w[i] for i in keep] for w in level.which], [level.window[i] for i in keep])


def _folds(level: EventLevel, instances: list[list[dict]], match: list[str], parents: dict[str, str | None] | None,
           order: OrderNull | None, firsts: list[list[dict[str, float]] | None]) -> list[Fold]:
    """Leave one match out (module doc): per match, the event search on the other matches, each row with `t_n` /
    `t_k` (the left-out match's rounds with X before the full search's cut / with X and the event); `firsts` per node
    the full search's X per round (None: a node not searched)."""
    out = []
    runs = max(1, int(config.INDICATOR_HELDOUT_ORDER_RUNS))
    for m in sorted(set(match)):
        keep = [i for i, v in enumerate(match) if v != m]
        test = [i for i, v in enumerate(match) if v == m]
        if not keep:
            continue
        sub_order = order and OrderNull(order.is_seq, [[run[i] for i in keep] for run in order.runs[:runs]])
        rows = search_events(_subset(level, keep), [instances[i] for i in keep], [match[i] for i in keep], parents,
                             sub_order, held=False)["rows"]
        for w in rows:
            hit = [i for i in test if w["x"] in firsts[w["y"]][i]]
            w |= {"t_n": len(hit), "t_k": sum(level.first[w["y"]][i] is not None for i in hit)}
        out.append(Fold(m, {(w["x"], w["y"]): w for w in rows}))
    return out


def _held_out(rows: list[dict], fold_list: list[Fold]) -> dict:
    """Each row's held-out counts (heldout.per_row), Strong taken from a row not found again (trust.stable); the
    badges' calibration over the folds."""
    per_row(rows, fold_list)
    for w in rows:
        if w["trust"] == 2 and not stable(w["ho_keep"], w["ho_m"]):
            w["trust"] = 1
    return {"matches": len(fold_list), "all": calibration(fold_list, TRUST)}


def search_events(level: EventLevel, instances: list[list[dict]], match: list[str],
                  parents: dict[str, str | None] | None = None, order: OrderNull | None = None,
                  held: bool = True) -> dict:
    """The two-way table of every node with INDICATOR_MIN_K or more rounds: `instances` per round (tree.py's nodes,
    each {id, variant, t, ...}, uncut), `match` per round its demo, `parents` tree.py's (None: brute force), `order`
    the round-history signs' order shuffle. {"rows": each search.py row with y = the node and `rx` (the rounds with X
    without the event), q by BH over every row, the score and badge; largest k first; "ny": per node its rounds;
    "cuts": per node per round its cut; "pruned": tree nodes never visited and pruned signature columns, summed;
    "heldout": the badges' calibration on the matches left out (`held`; False: a fold's own search, none)}."""
    keys = [str(i) for i in range(len(instances))]
    rows, all_cuts, pruned = [], [], {"nodes": 0, "signature": 0}
    firsts: list[list[dict[str, float]] | None] = [None] * len(level.nodes)
    for j in range(len(level.nodes)):
        cut = cuts(level, j)
        all_cuts.append([round(c, 2) for c in cut])
        if level.size(j) < config.INDICATOR_MIN_K:
            continue
        first = firsts[j] = [before_setup(inst, c) for inst, c in zip(instances, cut)]
        y = [0 if t is not None else -1 for t in level.first[j]]
        r = Rounds(keys, first, y, cut, match)
        s = search(r, 1, None, parents, chance_runs=held)
        s["rows"] = not_as_parent(s["rows"], first, parents)
        consistency(s["rows"], r)
        pruned = {k: pruned[k] + s["pruned"][k] for k in pruned}
        for w in s["rows"]:
            both = set(w["rounds"])
            w |= {"y": j, "rx": [i for i, f in enumerate(first) if w["x"] in f and i not in both],
                  "order_null": int(bool(order and order.is_seq(w["x"])))}
            rows.append(w)
    if order:      # a round-history sign is pre-round, the same X for every node: one order shuffle over the level
        ys = np.array([[t is not None for t in level.first[j]] for j in range(len(level.nodes))], dtype=bool).T
        order_luck(Rounds(keys, [], [], [], match), ys, rows, order)
    for w, q in zip(rows, bh(np.array([w["p"] for w in rows], dtype=float))):
        w["q"] = float(q)
    _scored(rows)
    heldout = _held_out(rows, _folds(level, instances, match, parents, order, firsts)) if held else None
    rows.sort(key=lambda w: (-w["k"], -w["p_yx"], -w["p_xy"], w["x"], w["y"]))
    return {"rows": rows, "ny": [level.size(j) for j in range(len(level.nodes))], "cuts": all_cuts,
            "pruned": pruned, "heldout": heldout}
