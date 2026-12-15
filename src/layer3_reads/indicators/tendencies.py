"""Tendencies (designs/indicators_design.md, section 4b): general statements across behaviours, "When ahead, FUT
rotates more often: 5 of 76 vs 1 of 41 otherwise". A context (the score, a streak, the round before, the half, the
buy) against a behaviour (a plan, a plant site, a fast hit, an eco B hit, and from their own readers a plan change
(T: any, a possible fake; CT: any) and a CT push), every round of the side but the pistol rounds (their own thing).

**Honest as the signs** (search.match_p, heldout.py's logic): per (context, behaviour) the rounds in the context
against the others, k1 of n1 against k2 of n2; the luck check exact within matches, both directions (p doubled),
Benjamini-Hochberg over every pair; held out by match: the direction read on the other matches, checked on the match
left out and pooled ("on matches left out, 3 of 50 against 1 of 30"). A tendency "holds up" with q at most
INDICATOR_TEND_Q and, on the matches left out, its direction by INDICATOR_TEND_HELD_POINTS or more; "a lean" when the
left-out matches agree and its own p is at most INDICATOR_TEND_LEAN_P; else "could be chance". A behaviour a context
defines (an eco B hit on a full buy) is never tested (BLOCKED).

**Correlated contexts** ("won last round" and "ahead" go together): two contexts whose rounds overlap (|phi| at least
INDICATOR_TEND_CORR) are one group on the page. For a behaviour both seem to move, each is checked again within the
other's levels (the strata: match x the other context): when one loses its effect there and the other keeps it, the
note says the second explains the first ("mostly they won last round: with that held fixed, being ahead no longer
matters")."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np

from src import config
from src.layer3_reads.indicators.search import bh, match_p

# id -> (when, the others, rule over a round's facts and the round before's): None = not defined in that round
CONTEXTS: dict[str, tuple[str, str, Callable[[dict, dict | None], bool | None]]] = {
    "ahead": ("they are ahead on the score", "level or behind", lambda f, p: _score(f, "ahead")),
    "level": ("the score is level", "ahead or behind", lambda f, p: _score(f, "level")),
    "behind": ("they are behind on the score", "ahead or level", lambda f, p: _score(f, "behind")),
    "won_last": ("they won last round", "after a loss", lambda f, p: None if p is None or p["won"] is None
                 else bool(p["won"])),
    "won2": ("they have won 2 or more rounds in a row", "otherwise", lambda f, p: _streak(f, 1)),
    "lost2": ("they have lost 2 or more rounds in a row", "otherwise", lambda f, p: _streak(f, -1)),
    "second_half": ("it is the second half", "in the first half", lambda f, p: None if f.get("ot") else
                    f.get("half") == 2),
    "full_buy": ("they are on a full buy", "on an eco or a force buy", lambda f, p: f.get("buy") == "full"),
}
BLOCKED = {("full_buy", "eco_b")}     # the buy defines the behaviour: no tendency, a definition
VARIABLE = {"ahead": "score", "level": "score", "behind": "score", "won2": "streak", "lost2": "streak"}


def _score(f: dict, v: str) -> bool | None:
    return None if f.get("score") is None else f["score"] == v


def _streak(f: dict, sign: int) -> bool | None:
    s = f.get("streak")
    return None if not s else s * sign >= 2


def contexts(rounds: list[dict]) -> dict[str, list[bool | None]]:
    """Per context, per round its value (None: not defined there, and every pistol round)."""
    at = {r["key"]: r for r in rounds}
    out = {}
    for c, (_, _, rule) in CONTEXTS.items():
        out[c] = [None if r["buy"] == "pistol" else rule(r.get("facts") or {}, at.get(r.get("prev")))
                  for r in rounds]
    return out


def behaviours(res: dict, extra: dict[str, tuple[str, list[bool]]] | None = None) -> dict[str, tuple[str, list[bool]]]:
    """Per behaviour (verb, per round): the plans (play families) and plant sites the result read, a fast setup
    (T), an eco B hit, and `extra` (a plan change, a possible fake, a CT push: `readers`)."""
    rounds, side = res["rounds"], res["side"]
    out: dict[str, tuple[str, list[bool]]] = {}
    for lv in ("coarse", "site"):
        L = res["levels"].get(lv)
        for i, y in enumerate((L or {}).get("ys", [])):
            out[f"{lv}:{y['name']}"] = (y["verb"], [v == i for v in L["y"]])
    if side == "T":
        out["fast"] = (f"sets up fast (by {config.INDICATOR_FAST_SETUP_SEC:g} s in)", [bool(r["fast"]) for r in rounds])
    out["eco_b"] = ("goes B on an eco (only pistols shown)" if side == "T" else "faces a B plant on an eco",
                    [bool(r["eco"]) and r["plant"] == "B" for r in rounds])
    return out | (extra or {})


def plan_flags(demos: list[Path], roster: set[str], side: str) -> dict[str, dict]:
    """Per round key the plan-change flags (the plan changes' `tendencies` rows: change, kind, ...), read from each
    demo's cached plans as src/layer3_reads/rotations/result.py reads them (the same openers)."""
    from src.layer3_reads.playmatch.load import opponents
    from src.layer3_reads.rotations.extract import demo_plans
    from src.layer3_reads.rotations.openers import map_openers
    from src.layer3_reads.rotations.result import change_of
    openers = map_openers(demos, roster, opponents(demos, roster))
    out = {}
    for d in demos:
        for rec in demo_plans(d, roster, openers.get(d.stem))[side]:
            c = change_of(rec, side)
            out[rec["key"]] = {"key": rec["key"], "change": c is not None, "kind": c["kind"] if c else None}
    return out


def readers(demos: list[Path], roster: set[str], side: str, keys: list[str],
            plan_changes: dict | None = None) -> dict[str, tuple[str, list[bool]]]:
    """The behaviours other readers flag per round: the plan changes' flags (`plan_changes`: the side's
    plan_changes_<side>.json, its `tendencies`; else read here, `plan_flags`), on T any change and a possible fake,
    on CT any change and a push (layer 2's ct_pushes_demo)."""
    if plan_changes is not None and plan_changes.get("side") == side:
        flags = {t["key"]: t for t in plan_changes.get("tendencies") or []}
    else:
        flags = plan_flags(demos, roster, side)
    change = [bool((flags.get(k) or {}).get("change")) for k in keys]
    if side == "T":
        return {"change": ("changes plan (the first site it committed to, then the other)", change),
                "fake": ("shows one site and hits the other (a possible fake)",
                         [(flags.get(k) or {}).get("kind") == "possible fake" for k in keys])}
    from src.layer2_round.ct_pushes_demo import demo_ct_pushes
    rec = {r["key"]: r for d in demos for r in demo_ct_pushes(d, roster)["rounds"]}
    return {"change": ("changes plan (2 or more CTs leave their site for the other)", change),
            "push": ("pushes (a CT moves into ground the Ts held)", [bool((rec.get(k) or {}).get("pushes"))
                                                                     for k in keys])}


def _strata(groups: list[np.ndarray], c: np.ndarray, b: np.ndarray) -> list[tuple[int, int, int]]:
    return [(int(g.sum()), int((b & g).sum()), int((c & g).sum())) for g in groups]


def _p(c: np.ndarray, b: np.ndarray, groups: list[np.ndarray]) -> tuple[float, float]:
    """(p that the context rounds are the behaviour more often, p that they are less often): exact within
    `groups` (the matches, or the matches x another context)."""
    s = _strata(groups, c, b)
    return (match_p(int((c & b).sum()), s), match_p(int((~c & b).sum()), [(n, y, n - x) for n, y, x in s]))


def _held(c: np.ndarray, b: np.ndarray, match: np.ndarray) -> dict:
    """The direction read on the other matches, checked on each match left out and pooled: the rounds of the side
    the other matches said was higher (`hk_hi` of `hn_hi`) and of the other side; `agree`: folds with the full data's
    direction."""
    hk, hn, folds, dirs = [0, 0], [0, 0], 0, []
    for m in sorted(set(match)):
        tr, te = match != m, match == m
        n1, n2 = int((c & tr).sum()), int((~c & tr).sum())
        if not n1 or not n2 or not te.any():
            continue
        d = (c & tr & b).sum() / n1 - (~c & tr & b).sum() / n2
        if d == 0:
            continue
        folds += 1
        dirs.append(d > 0)
        hi = c if d > 0 else ~c
        for side, sel in ((0, hi & te), (1, ~hi & te)):
            hn[side] += int(sel.sum())
            hk[side] += int((sel & b).sum())
    return {"hk_hi": hk[0], "hn_hi": hn[0], "hk_lo": hk[1], "hn_lo": hn[1], "folds": folds, "dirs": dirs}


def _row(c_id: str, b_id: str, cv: list, bv: list, match: list[str]) -> dict | None:
    on = np.array([v is not None for v in cv])
    if not on.any():
        return None
    c, b = np.array([bool(v) for v, o in zip(cv, on) if o]), np.array(bv, dtype=bool)[on]
    mt = np.array(match)[on]
    n1, n2, k1, k2 = int(c.sum()), int((~c).sum()), int((c & b).sum()), int((~c & b).sum())
    if min(n1, n2) < config.INDICATOR_TEND_MIN_SIDE or k1 + k2 < config.INDICATOR_TEND_MIN_K:
        return None
    groups = [mt == m for m in sorted(set(mt))]
    up, down = _p(c, b, groups)
    more = k1 / n1 > k2 / n2
    h = _held(c, b, mt)
    agree = int(sum(bool(d) == more for d in h.pop("dirs")))
    return {"c": c_id, "b": b_id, "k1": k1, "n1": n1, "k2": k2, "n2": n2, "more": int(more),
            "p": float(min(1.0, 2 * min(up, down))), "m1": len(set(mt[c & b])), "m": len(groups), "agree": agree} | h


def _label(w: dict) -> int:
    """2 holds up, 1 a lean, 0 could be chance (module doc)."""
    if not (w["hn_hi"] and w["hn_lo"]):
        return 0
    gap = w["hk_hi"] / w["hn_hi"] - w["hk_lo"] / w["hn_lo"]
    if w["q"] <= config.INDICATOR_TEND_Q and gap >= config.INDICATOR_TEND_HELD_POINTS - 1e-9:
        return 2
    return 1 if w["p"] <= config.INDICATOR_TEND_LEAN_P and gap > 0 and w["agree"] * 2 >= w["folds"] else 0


LABELS = ("could be chance", "a lean", "holds up")


def _phi(a: list, b: list) -> tuple[float, int]:
    """The correlation of two contexts over the rounds both are defined in, and how many rounds."""
    on = [i for i, (x, y) in enumerate(zip(a, b)) if x is not None and y is not None]
    if len(on) < 3:
        return 0.0, len(on)
    x, y = np.array([bool(a[i]) for i in on], float), np.array([bool(b[i]) for i in on], float)
    if x.std() == 0 or y.std() == 0:
        return 0.0, len(on)
    return float(np.corrcoef(x, y)[0, 1]), len(on)


def groups(ctx: dict[str, list]) -> tuple[list[list[str]], list[dict]]:
    """The contexts in groups of correlated ones (|phi| >= INDICATOR_TEND_CORR, two of one variable never: they
    exclude each other) and the pairs found."""
    ids, pairs = list(ctx), []
    parent = {c: c for c in ids}

    def root(c: str) -> str:
        while parent[c] != c:
            c = parent[c]
        return c

    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if VARIABLE.get(a, a) == VARIABLE.get(b, b):
                continue
            phi, n = _phi(ctx[a], ctx[b])
            if abs(phi) >= config.INDICATOR_TEND_CORR:
                pairs.append({"a": a, "b": b, "phi": round(phi, 3), "n": n})
                parent[root(b)] = root(a)
    out: dict[str, list[str]] = {}
    for c in ids:
        out.setdefault(root(c), []).append(c)
    return list(out.values()), pairs


def _explains(rows: list[dict], ctx: dict[str, list], beh: dict, match: list[str], pairs: list[dict]) -> None:
    """Per behaviour and correlated pair both seeming to move it (p at most INDICATOR_TEND_LEAN_P): each again
    within the other's levels; a note on the one that loses its effect there (p over INDICATOR_TEND_STRAT_P) while
    the other keeps it (p at most that), in place."""
    at = {(w["c"], w["b"]): w for w in rows}
    lim, seem = config.INDICATOR_TEND_STRAT_P, config.INDICATOR_TEND_LEAN_P
    for pr in pairs:
        for b in beh:
            wa, wb = at.get((pr["a"], b)), at.get((pr["b"], b))
            if not wa or not wb or wa["p"] > seem or wb["p"] > seem:
                continue
            pa, pb = _within(ctx, pr["a"], pr["b"], beh[b][1], match, wa["more"]), \
                _within(ctx, pr["b"], pr["a"], beh[b][1], match, wb["more"])
            for w, mine, theirs, other in ((wa, pa, pb, pr["b"]), (wb, pb, pa, pr["a"])):
                if mine > lim and theirs <= lim:
                    w |= {"by": other, "p_within": round(mine, 3)}


def _within(ctx: dict[str, list], c: str, given: str, bv: list[bool], match: list[str], more: int) -> float:
    """The p of context `c` for the behaviour within the levels of `given` (strata match x `given`), in its own
    direction."""
    on = [i for i in range(len(bv)) if ctx[c][i] is not None and ctx[given][i] is not None]
    cc = np.array([bool(ctx[c][i]) for i in on])
    bb = np.array([bool(bv[i]) for i in on])
    keys = [(match[i], bool(ctx[given][i])) for i in on]
    groups = [np.array([k == g for k in keys]) for g in sorted(set(keys))]
    up, down = _p(cc, bb, groups)
    return float(up if more else down)


def tendencies(res: dict, extra: dict[str, tuple[str, list[bool]]] | None = None) -> dict:
    """{"contexts": [{id, when, others, n}], "behaviours": [{id, verb, n}], "groups": context ids per group, "pairs",
    "rows": per (context, behaviour) with enough rounds the counts, p and BH q, the held-out counts and `label`
    (LABELS), "by" / "p_within" when another context of its group explains it, and `words`}; the rows most sure first."""
    rounds, team = res["rounds"], res.get("team") or "they"
    match = [r["key"].rsplit(":", 1)[0] for r in rounds]
    ctx, beh = contexts(rounds), behaviours(res, extra)
    rows = [w for c in ctx for b in beh if (c, b) not in BLOCKED and (w := _row(c, b, ctx[c], beh[b][1], match))]
    for w, q in zip(rows, bh(np.array([w["p"] for w in rows], dtype=float))):
        w["q"] = float(f"{q:.3g}")
        w["label"] = _label(w)
    grp, pairs = groups(ctx)
    _explains(rows, ctx, beh, match, pairs)
    for w in rows:
        w["words"] = sentence(w, team, beh[w["b"]][0])
        w["p"] = float(f"{w['p']:.3g}")
    rows.sort(key=lambda w: (-w["label"], w["q"], -abs(w["k1"] / w["n1"] - w["k2"] / w["n2"]), w["c"], w["b"]))
    _companions(rows, pairs)
    return {"contexts": [{"id": c, "when": CONTEXTS[c][0], "others": CONTEXTS[c][1],
                          "n": sum(v is True for v in ctx[c])} for c in ctx],
            "behaviours": [{"id": b, "verb": v, "n": sum(bv)} for b, (v, bv) in beh.items()],
            "groups": grp, "pairs": pairs, "rows": rows, "labels": list(LABELS)}


def _companions(rows: list[dict], pairs: list[dict]) -> None:
    """Each row's `with`: the rows (indices in `rows`) of the same behaviour whose context goes with its own (a
    correlated pair) and the pair's phi: the page shows them together."""
    near: dict[str, dict[str, float]] = {}
    for pr in pairs:
        near.setdefault(pr["a"], {})[pr["b"]] = pr["phi"]
        near.setdefault(pr["b"], {})[pr["a"]] = pr["phi"]
    for w in rows:
        w["with"] = [[j, near[w["c"]][v["c"]]] for j, v in enumerate(rows)
                     if v["b"] == w["b"] and v["c"] in near.get(w["c"], {})]


def sentence(w: dict, team: str, verb: str) -> str:
    """"When they are ahead on the score, FUT rotates more often: 5 of 76 vs 1 of 41 otherwise (level or behind).\""""
    when, others = CONTEXTS[w["c"]][:2]
    other = others if others.startswith(("after", "on", "in")) else f"when {others}" if others != "otherwise" \
        else "otherwise"
    return (f"When {when}, {team} {verb} {'more' if w['more'] else 'less'} often: {w['k1']} of {w['n1']} rounds vs "
            f"{w['k2']} of {w['n2']} {other}.")
