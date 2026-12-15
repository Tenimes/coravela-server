"""The indicator search narrowed by player (designs/indicators_design.md section 9): a player's spot as the Y, the
same two-way table and the same rules as the team's levels (search.py: k >= INDICATOR_MIN_K, both ratios, the luck
check within matches with BH over the level's rows, the within-match shuffle, the round-history signs' order shuffle,
the refinement tree's pruning; the held-up counts, trust.py's score and badge, and the matches left out (heldout.py:
each player level searched again without each of his matches, Strong only when found again; the calibration over
every player level in `heldout`)).

Per player of the side read in PLAYER_SETUP_MIN_ROUNDS or more rounds (setups.py; a stand-in is his own player), over
HIS rounds only (a round he did not play is in no n):
  pl  where he stands at the setup moment: his formation area                       "dem0n in B Short"
  pg  the side of the map of that area (the region editor's group, levels.area_groups)  "dem0n on B"
  ps  the round's formation type with him at his area (the Y tree's leaf: family -> setup -> player at area); a
      round in no type has no Y here (it counts in n_X, never in k, as on the team's exact-setup level)
  pf  CT only: up on the T side before the setup moment (setups.Spot.forward), or not   "dem0n pushes up"
The signs (X) are the team page's own, every one of them (the refinement tree), so a named sign ("the Ts see dem0n
in Mid", "dem0n is the round's first kill", "dem0n died first last round on A and they lost it") sits beside the
unnamed ones. Circular pairs are left out: a sign that names the player at an area (seen there, killed there) never
predicts him in that area (pl, ps), on that side (pg) or forward when the area is up on the T side (pf); his own
death before the setup (the round's first kill, by name) predicts none of his Ys (his spot is then his role's spot
or where he fell); an unnamed death of one of theirs in an area neither predicts him there (it may be his); nor
does an unnamed sighting, footstep, run or fight in an area (or a trigger's group: "the Ts hear a CT in Cave", "the
first fight is in Cave", "the CTs see a T on B"): it may be him walking in (`_unnamed_presence`). Read from the indicator result (its rounds, signs and
occurrences) so the team's search is not run twice; the order shuffles are rebuilt with the same seed."""
from __future__ import annotations

from collections import Counter
from functools import partial

import numpy as np

from src import config
from src.layer2_round.tactical_map import load_tactical_map
from src.layer3_reads.ct_scout import beyond
from src.layer3_reads.indicators.history import Past
from src.layer3_reads.indicators.levels import area_groups
from src.layer3_reads.indicators.heldout import Fold, by_match, calibration, folds, match_ids, per_row
from src.layer3_reads.indicators.result import COLS, _scored, scored_with
from src.layer3_reads.indicators.search import OrderNull, Rounds, search
from src.layer3_reads.indicators.sequence import is_sequence, shuffles
from src.layer3_reads.indicators.trust import LEVELS as TRUST, stable
from src.layer3_reads.indicators.words import where
from src.layer3_reads.players.setups import players
from src.layer3_reads.playmatch.formation import area_names
from src.layer3_reads.playmatch.formation_result import dead_before
from src.workers import run_map, shared, step_workers

KINDS = {"pl": "Where he stands", "pg": "Which side of the map", "ps": "The setup with him in it",
         "pf": "Up on the T side early"}
NOT_HIS = -2                 # a level's y for a round the player did not play (no n, no k)


def named(key: str) -> tuple[str, str | None] | None:
    """(player, area in THIS round or None) a sign names (tree.py's named chains), else None."""
    ind_id, _, v = key.partition(":")
    p = [x for x in v.split(" @ ") if not x.startswith("by ")]
    if ind_id == "seen_p":
        return p[0], p[1] if len(p) > 1 else None
    if ind_id == "first_death" and len(p) >= 2:
        return p[1], p[2] if len(p) > 2 else None
    if ind_id in ("first_kill_by", "weapon_p") and len(p) >= 2:
        return p[1], None
    if ind_id == "prev_first_death":
        return p[0], None                    # the round before's area: not this round's spot
    return None


def _unnamed_death(key: str, side: str) -> str | None:
    """The area of an unnamed death of the scouted side (tree.py's first_kill: side @ area [@ by t])."""
    ind_id, _, v = key.partition(":")
    p = v.split(" @ ")
    return p[1] if ind_id == "first_kill" and len(p) >= 2 and p[0] == side else None


_PRESENCE = frozenset({"seen", "steps", "runners", "contact", "first_kill"})          # tree.py's ids with an area
_PRESENCE_GROUP = frozenset({"I1", "I2", "S1", "S2", "S3", "C1", "C4", "CT4"})   # triggers with a group variant


def _unnamed_presence(key: str, groups: dict[str, str]) -> set[str]:
    """The areas an unnamed sighting, footstep, run or fight puts someone in (a trigger's group: all its areas);
    empty for any other sign. A first kill in an area either way: his death, or his fight there."""
    ind_id, _, v = key.partition(":")
    p = [x for x in v.split(" @ ") if not x.startswith("by ")]
    if ind_id in _PRESENCE:
        area = p[1] if ind_id == "first_kill" and len(p) >= 2 else p[0] if ind_id != "first_kill" and p else None
        if ind_id == "seen" and len(p) > 1:
            return set()                       # names the player: `named`
        return {area} if area and area != "any" else set()
    if ind_id in _PRESENCE_GROUP and p and p[0] in set(groups.values()):
        return {a for a, g in groups.items() if g == p[0]}
    return set()


def player_levels(ind: dict, pos: dict, side: str, kinds: tuple[str, ...] | None = None,
                  cut: dict[tuple[str, str], float] | None = None) -> dict:
    """{"players": [{"j", "id", "name", "standin", "n", "summary": setups.players' record}], "kinds": [[kind, its
    title]], "levels": {"<kind>:<j>": level as result._level_out builds it (rows of COLS, f_* None: the field has
    other players), plus "kind", "player", "n" and y NOT_HIS for rounds he did not play}, "xp": {indicator index:
    [player j, ...]} for the signs that name a player, "heldout": the badges' calibration over every player level}.
    `kinds`: the levels to search (default kind_list(side)); `cut`: (round key, steamid) -> the moment his spot is
    taken (the player cards' spots, card_signs): only signs before it count and his lead is to it, not to the setup."""
    rows = ind["rounds"]
    keys = [r["key"] for r in rows]
    cat = ind["indicators"]
    first = [dict() for _ in keys]
    for c in cat:
        if c.get("neg"):          # the "does NOT happen" signs stay with the team's plays (their cost, few players' reads)
            continue
        for i, t, *_ in c["occ"]:
            first[i][c["x"]] = t
    parents = {c["x"]: c["parent"] for c in cat}
    runs = _order_runs(ind, keys)
    groups = area_groups(ind["map"])
    tmap = load_tactical_map(ind["map"])
    up = beyond(tmap.site_zones())
    fwd_areas = {a for r, a in area_names(tmap).items() if r in up} if side == "CT" else set()
    spots = {k: {s["player"]: s for s in pos["rounds"].get(k, [])} for k in keys}
    people = _people(spots, keys)
    summary = {p["id"]: p for p in players(pos["rounds"], keys, {r["key"]: r["type"] for r in rows if r["type"] >= 0})}
    pre = {c["x"]: all(o[1] < 0 for o in c["occ"]) for c in cat}
    out_players, levels, every = [], {}, []
    ids = match_ids([k.rsplit(":", 1)[0] for k in keys])          # the team's matches, as the result's `matches`: a player's rows name them alike
    for j, (pid, name, standin, idx) in enumerate(people):
        sm = {k: v for k, v in summary[pid].items() if k != "rounds"}
        out_players.append({"j": j, "id": pid, "name": name, "standin": standin, "n": len(idx), "summary": sm})
    ctx = {"ind": ind, "side": side, "kinds": kinds or kind_list(side), "keys": keys, "rows": rows, "first": first,
           "cut": cut, "spots": spots, "runs": runs, "groups": groups, "fwd_areas": fwd_areas, "parents": parents,
           "cat": cat, "pre": pre, "ids": ids}
    jobs = [(j, pid, name, idx, kind) for j, (pid, name, _, idx) in enumerate(people) for kind in ctx["kinds"]]
    for key, level, folds_j in run_map(_level, jobs, step_workers(len(jobs)), ctx):   # each apart: in parallel
        levels[key] = level
        every += folds_j
    xp = {}
    by_name = {p["name"]: p["j"] for p in out_players}
    for i, c in enumerate(cat):
        n = named(c["x"])
        if n and n[0] in by_name:
            xp[i] = [by_name[n[0]]]
    return {"players": out_players, "kinds": [[k, KINDS[k]] for k in kinds or kind_list(side)], "levels": levels, "xp": xp,
            "heldout": {"matches": len({f.match for f in every}), "all": calibration(every, TRUST)}}


def _level(job: tuple[int, str, str, list[int], str]) -> tuple[str, dict, list[Fold]]:
    """One player level (his rounds, one kind: searched, scored, held out by match) and its folds, from
    player_levels' context (workers.shared()); no level depends on another."""
    j, pid, name, idx, kind = job
    c = shared()
    keys, rows, first, cut, ind, side = c["keys"], c["rows"], c["first"], c["cut"], c["ind"], c["side"]
    mine = [c["spots"][keys[i]][pid] for i in idx]
    at = [rows[i]["setup_t"] if cut is None else min(rows[i]["setup_t"], cut.get((keys[i], pid), np.inf))
          for i in range(len(keys))]
    mine_first = first if cut is None else [{x: t for x, t in f.items() if t < a} for f, a in zip(first, at)]
    lv = _ys((kind,), mine, rows, idx, ind, c["groups"])[kind]
    blocked = _blocked(mine_first, idx, name, side, kind, lv, c["fwd_areas"], c["groups"])
    r = Rounds([keys[i] for i in idx], [mine_first[i] for i in idx], lv["y"], [at[i] for i in idx],
               [keys[i].rsplit(":", 1)[0] for i in idx])
    order = OrderNull(is_sequence, [[run[i] for i in idx] for run in c["runs"]])
    s = search(r, len(lv["names"]), blocked, c["parents"], order)
    every = _held(s["rows"], r, len(lv["names"]), blocked, c["parents"], order, c["pre"], c["ids"])
    return f"{kind}:{j}", _level_out(kind, j, name, lv, s, c["cat"], idx, len(keys), side, ind), every


def _held(rows: list[dict], r: Rounds, n_ys: int, blocked: dict[str, set[int]], parents: dict[str, str | None],
          order: OrderNull, pre: dict[str, bool], ids: dict[str, int]) -> list[Fold]:
    """A player level's rows scored as the team's (result._scored: held-up counts, tell score, badge), then held out
    by match (heldout.folds over his rounds): each row's held-out counts and per-match outcomes, Strong taken from a row not found again
    (trust.stable), as result._heldout does for the team's levels. Returns the folds for the calibration."""
    _scored(rows, pre, r)
    fold_list = folds(r, n_ys, blocked, parents, order, partial(scored_with, pre))
    per_row(rows, fold_list)
    by_match(rows, r, fold_list, ids)
    for w in rows:
        if w["trust"] == 2 and not stable(w["ho_keep"], w["ho_m"]):
            w["trust"] = 1
    return fold_list


def kind_list(side: str) -> tuple[str, ...]:
    return ("pl", "pg", "ps", "pf") if side == "CT" else ("pl", "pg", "ps")


def _people(spots: dict[str, dict[str, dict]], keys: list[str]) -> list[tuple[str, str, bool, list[int]]]:
    """(steamid, name, stand-in, his round indices) for every player in PLAYER_SETUP_MIN_ROUNDS or more rounds,
    regulars first, by name."""
    seen: dict[str, list[int]] = {}
    info = {}
    for i, k in enumerate(keys):
        for pid, s in spots[k].items():
            seen.setdefault(pid, []).append(i)
            info[pid] = (s["name"], s["standin"])
    out = [(pid, *info[pid], idx) for pid, idx in seen.items() if len(idx) >= config.PLAYER_SETUP_MIN_ROUNDS]
    return sorted(out, key=lambda x: (x[2], x[1].lower()))


def _order_runs(ind: dict, keys: list[str]) -> list[list[set[str]]]:
    """The round-history signs' order shuffles, rebuilt from the result exactly as result.py builds them (the same
    Past, facts, names and seed)."""
    rows, lv = ind["rounds"], ind["levels"]
    names = [t["name"] for t in ind["types"]]
    fams = [y["name"] for y in lv["coarse"]["ys"]]
    plants = [y["name"] for y in lv["site"]["ys"]]
    past = Past(prev={r["key"]: r["prev"] for r in rows},
                fine={r["key"]: names[r["type"]] if r["type"] >= 0 else None for r in rows},
                family={r["key"]: fams[y] for r, y in zip(rows, lv["coarse"]["y"])},
                plant={r["key"]: plants[y] for r, y in zip(rows, lv["site"]["y"])},
                won={r["key"]: r["won"] for r in rows},
                fast={r["key"]: r["fast"] for r in rows} if ind["side"] == "T" else {})
    return shuffles(keys, past, [r["facts"] for r in rows], names, fams)


def _ys(kinds: tuple[str, ...], mine: list[dict], rows: list[dict], idx: list[int], ind: dict,
        groups: dict[str, str]) -> dict[str, dict]:
    """Per kind its Ys over his rounds: {"names", "y", "areas" (per Y, the areas it puts him in), "type" (ps)}."""
    labels = {"pl": [s["area"] for s in mine], "pg": [groups.get(s["area"], s["area"]) for s in mine],
              "ps": [f"{rows[i]['type']}|{s['area']}" if rows[i]["type"] >= 0 else None for i, s in zip(idx, mine)],
              "pf": ["forward" if s["forward"] else "back" for s in mine]}
    out = {}
    for kind in kinds:
        lab = labels[kind]
        c = Counter(x for x in lab if x is not None)
        names = sorted(c, key=lambda x: (-c[x], x))
        if kind == "pf":
            names = [n for n in ("forward", "back") if n in c]
        at = {n: i for i, n in enumerate(names)}
        out[kind] = {"names": names, "y": [at[x] if x is not None else -1 for x in lab],
                     "areas": [_areas_of(kind, n, groups) for n in names]}
    return out


def _areas_of(kind: str, name: str, groups: dict[str, str]) -> set[str]:
    if kind == "pl":
        return {name}
    if kind == "ps":
        return {name.split("|", 1)[1]}
    if kind == "pg":
        return {a for a, g in groups.items() if g == name}
    return set()


def _blocked(first: list[dict], idx: list[int], name: str, side: str, kind: str, lv: dict,
             fwd_areas: set[str], groups: dict[str, str] | None = None) -> dict[str, set[int]]:
    """Sign key -> the Ys it may not predict (module doc)."""
    out: dict[str, set[int]] = {}
    every = set(range(len(lv["names"])))
    for key in {k for i in idx for k in first[i]}:
        n = named(key)
        if n and n[0] == name and key.startswith("first_death:"):
            out[key] = every              # he died before the setup: his spot is his role's or where he fell
            continue
        area = n[1] if n and n[0] == name else None if n else _unnamed_death(key, side)
        places = ({area} if area else set()) | (set() if n else _unnamed_presence(key, groups or {}))
        if not places:
            continue
        ys = ({y for y, a in enumerate(lv["areas"]) if places & a} if kind != "pf" else
              every if places & fwd_areas else set())
        if ys:
            out[key] = ys
    return out


def _level_out(kind: str, j: int, name: str, lv: dict, s: dict, cat: list[dict], idx: list[int], n_all: int,
               side: str, ind: dict) -> dict:
    """One player level for the page (the team levels' shape, result._level_out): rows of COLS, x and parent indexing
    the result's signs."""
    at = {c["x"]: i for i, c in enumerate(cat)}
    for w in s["rows"]:
        c = cat[at[w["x"]]]
        w |= {"parent": at.get(c["parent"], -1), "depth": c["depth"]}
    full = [NOT_HIS] * n_all
    for i, y in zip(idx, lv["y"]):
        full[i] = y
    sizes = [sum(y == t for y in lv["y"]) for t in range(len(lv["names"]))]
    return {"kind": kind, "player": j, "label": f"{name}: {KINDS[kind].lower()}", "n": len(idx), "y": full,
            "ys": [_y_words(kind, name, nm, side, ind) | {"name": nm, "size": k} for nm, k in zip(lv["names"], sizes)],
            "cols": list(COLS),
            "rows": [[at[w["x"]] if c == "x" else float(f"{w[c]:.3g}") if c in ("p", "p_pool", "q") else w.get(c)
                      for c in COLS]
                     for w in shown(s["rows"], {c["x"]: c["parent"] for c in cat})],
            "counts": {"ys": len(lv["names"]), "rows": len(s["rows"]), "excluded": s["excluded"],
                       "q05": sum(w["q"] <= 0.05 for w in s["rows"]),
                       "trust": [sum(w["trust"] == t for w in s["rows"]) for t in range(3)]}}


def shown(rows: list[dict], parents: dict[str, str | None]) -> list[dict]:
    """The rows a page can show: those raising the play over normal (the page shows no other), with every more
    general sign above them for the same play (the row's tree, from the general to the specific). Every row is
    still counted (`counts`); `parents`: sign key -> its parent's key (tree.py)."""
    by = {(w["x"], w["y"]): w for w in rows}
    keep = set()
    for w in rows:
        if w["p_yx"] > w["base"]:
            x = w["x"]
            while x is not None and (x, w["y"]) in by and (x, w["y"]) not in keep:
                keep.add((x, w["y"]))
                x = parents.get(x)
    return [w for w in rows if (w["x"], w["y"]) in keep]


def _y_words(kind: str, name: str, y: str, side: str, ind: dict) -> dict:
    """A player Y's noun and verb for the page's sentence ("When <sign>, FUT <verb> in k of n rounds"); a setup
    with him (ps) also names its type and the type's family (the Y tree: family -> setup -> player at area)."""
    if kind == "pf":
        noun = (f"{name} up on the T side before {dead_before(side)}" if y == "forward" else
                f"{name} staying back until {dead_before(side)}")
        return {"noun": noun, "verb": f"has {noun}"}
    if kind == "ps":
        t, area = y.split("|", 1)
        ty = ind["types"][int(t)]
        setup = ind["levels"]["fine"]["ys"][int(t)]["noun"]
        fam = ind["levels"]["coarse"]["ys"][ty["family"]]["noun"] if ty.get("family", -1) >= 0 else None
        return {"noun": f"{setup} with {name} {where(area)}", "verb": f"runs {setup} with {name} {where(area)}",
                "type": int(t), "family": fam, "setup": setup}
    return {"noun": f"{name} {where(y)}", "verb": f"puts {name} {where(y)}"}
