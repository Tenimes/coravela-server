"""Reads (designs/indicators_v2_design.md, kind B): "by 0:20, if X, they are Y", as candidate cards for the findings
result (result.py gates, ranks and words them). X is a sign of signs.py by a checkpoint or its absence, Y a state of
laws.py, both over the rounds still open at the checkpoint.

Three sources, in this order of trust:
  the map's law, followed   a root of confirmed laws (laws.py): learned on the other teams, confirmed on the team.
                            Origin "map_follow"; its held-out test is the confirmation itself.
  the map's law, broken     a law the team departs from (the cell's rate against the pool's, BH over the laws).
                            Origin "map_break".
  the team's own read       the scan on the team alone (`team_scan`: every sign and absence with
                            FINDINGS_SCAN_MIN_ROUNDS rounds on each side x every state, one-sided Fisher). Only the
                            PICK of a state (its smallest p over the checkpoints, at FINDINGS_LAW_P with
                            FINDINGS_MIN_GAIN and FINDINGS_MIN_ROUNDS) can become a card, and it is a Lead
                            (`held.k` None) unless `selection` passes: the pick made again without each match, applied to the
                            match left out, picked in FINDINGS_PICK_SHARE of the folds and beating the state's base
                            rate by FINDINGS_MIN_GAIN, and the field does not point the other way.
A pick that is the same evidence as a law (laws.roots) joins the law's card and gives it its selection.

Every card carries both versions of a grenade sign (first known to the reader: the card's; at its landing:
`versions`), the reader's lead (the median T hit after the checkpoint in the rounds with the sign), the share of
rounds still open, and its rounds for the reviewer at the checkpoint. `checked` lists the families of states with
nothing to show, with what was asked.

    python -m src.layer3_reads.findings.reads data/*.dem --roster r.txt --facts facts.json --side CT --out dir
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.stats import hypergeom

from src import config
from src.clock import clock
from src.layer3_reads.findings import laws as lw
from src.layer3_reads.findings import signs as sg
from src.layer3_reads.findings import stats
from src.layer3_reads.findings.frame import Frame, from_facts
from src.layer3_reads.findings.model import KIND_READ
from src.layer3_reads.indicators.words import finding_y
from src.layer3_reads.playmatch.result import read_roster

FAMILIES = {"CT": {"defenders": "Their CT numbers per site"},
            "T": {"site": "The site they hit", "pace": "When they hit", "plan_change": "A change of plan"}}


def _matrix(t: lw.Table) -> tuple[list[tuple[str, bool]], np.ndarray]:
    keys = list(t.x)
    return keys, np.array([t.x[k] for k in keys], dtype=bool).reshape(len(keys), len(t.rows))


def _fisher(x: np.ndarray, y: np.ndarray, rounds: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per sign row of `x` over the `rounds` kept: one-sided Fisher p (1 under FINDINGS_SCAN_MIN_ROUNDS rounds with or
    without the sign), k and n."""
    xs, ys = x[:, rounds], y[rounds]
    n, k, total, n_y = xs.sum(axis=1), (xs & ys).sum(axis=1), int(rounds.sum()), int(ys.sum())
    p = hypergeom.sf(k - 1, total, n_y, n)
    need = config.FINDINGS_SCAN_MIN_ROUNDS
    p[(n < need) | (total - n < need)] = 1.0
    return p, k, n


def team_scan(sc: lw.Scan) -> list[dict]:
    """Every cell of the team's own scan (module doc): {w, sign, absent, state, team: the 2 x 2, p_fisher, q_scan
    (BH over the checkpoint's cells)}."""
    out = []
    for w, t in sc.team.items():
        keys, x = _matrix(t)
        cells = []
        for state, y in t.y.items():
            p, _, _ = _fisher(x, y, np.ones(len(t.rows), dtype=bool))
            cells += [{"w": w, "sign": s, "absent": a, "state": state, "team": lw.cell(x[i], y), "p_fisher": float(p[i])}
                      for i, (s, a) in enumerate(keys) if _enough(x[i]) and not lw.circular(s, state, sc.side, sc.groups)]
        for c, q in zip(cells, stats.bh(np.array([c["p_fisher"] for c in cells]))):
            c["q_scan"], c["family_n"] = float(q), len(cells)
        out += cells
    return out


def _enough(x: np.ndarray) -> bool:
    need = config.FINDINGS_SCAN_MIN_ROUNDS
    return bool(x.sum() >= need and (~x).sum() >= need)


def selection(t: lw.Table, state: str, sc: lw.Scan) -> dict:
    """The held-out selection of one state at one checkpoint: the sign with the smallest p picked on the other
    matches (never a circular one, laws.circular), applied to each match left out. {sign, absent: the pick on every
    match; k of n: the left-out rounds with the fold's pick that were in the state; base: the state's rate; folds of
    `of`: the folds that picked the full pick; picks}."""
    keys, x = _matrix(t)
    keys = [k for k in keys if not lw.circular(k[0], state, sc.side, sc.groups)]
    x = np.array([t.x[k] for k in keys], dtype=bool).reshape(len(keys), len(t.rows))
    y, match = t.y[state], t.rows["match"].to_numpy(object)
    p, _, _ = _fisher(x, y, np.ones(len(y), dtype=bool))
    full = int(np.argmin(p))
    k = n = same = 0
    picks: Counter = Counter()
    names = sorted(set(match))
    for m in names:
        train = match != m
        pick = int(np.argmin(_fisher(x, y, train)[0]))
        picks[lw.law_id(t.w, *keys[pick], state)] += 1
        same += pick == full
        k += int((x[pick] & y & ~train).sum())
        n += int((x[pick] & ~train).sum())
    return {"sign": keys[full][0], "absent": keys[full][1], "k": k, "n": n, "base": round(float(y.mean()), 3),
            "folds": same, "of": len(names), "picks": dict(picks.most_common())}


def passes(sel: dict) -> bool:
    return (sel["of"] > 0 and sel["folds"] >= config.FINDINGS_PICK_SHARE * sel["of"] and sel["n"] > 0
            and sel["k"] / sel["n"] - sel["base"] >= config.FINDINGS_MIN_GAIN - 1e-9)


def picks(sc: lw.Scan, cells: list[dict]) -> list[dict]:
    """The team scan's pick per state (module doc), best first: the state's smallest p over the checkpoints, kept
    when its selection passes or the scan's own correction lets it through (q at FINDINGS_READ_MAX_Q over the
    checkpoint's cells); anything else is chance's best and goes to `checked`."""
    out = []
    for state in lw.state_specs(sc.side):
        mine = [c for c in cells if c["state"] == state and c["team"]["n"] >= config.FINDINGS_MIN_ROUNDS
                and c["p_fisher"] <= config.FINDINGS_LAW_P and lw.gain(c["team"]) >= config.FINDINGS_MIN_GAIN - 1e-9]
        if not mine:
            continue
        best = min(mine, key=lambda c: c["p_fisher"])
        if passes(selection(sc.team[best["w"]], state, sc)) or best["q_scan"] <= config.FINDINGS_READ_MAX_Q:
            out.append(best)
    return sorted(out, key=lambda c: c["p_fisher"])


def _held(item: dict, sel: dict, team: str) -> dict:
    """The card's held-out count: the selection when the card's sign is its pick and it passes; else a law's
    confirmation (the team's rounds never chose the law); else none (a Lead)."""
    law, picked = "p_field" in item, (sel["sign"], sel["absent"]) == (item["sign"], item["absent"])
    if picked and passes(sel) and not item.get("field_against"):
        return {"k": sel["k"], "n": sel["n"], "what": "picked again without each match", "folds": sel["folds"],
                "of": sel["of"], "base": sel["base"]}
    if law:
        return {"k": item["team"]["k"], "n": item["team"]["n"],
                "what": f"learned on the other teams, then tested on {team}'s own rounds"}
    why = "the other teams point the other way" if item.get("field_against") else "not picked again without each match"
    return {"k": None, "n": None, "what": why}


def _flip(c: dict | None) -> dict | None:
    return None if c is None else {"k": c["n"] - c["k"], "n": c["n"], "k0": c["n0"] - c["k0"], "n0": c["n0"]}


def _versions(item: dict, sc: lw.Scan, s: sg.Signs, flip: bool) -> list[dict]:
    """A grenade sign read at the landing instead of the moment the reader first knew of it."""
    if not item["sign"].startswith("nade:"):
        return []
    w, out = item["w"], {}
    for who, tab in (("team", sc.team[w]), ("field", sc.field[w])):
        x = sg.has(s.of(who, landed=True), tab.rows, item["sign"], w) ^ item["absent"]
        y = tab.y[item["state"]]
        out[who] = (lw.cell(x, y), stats.row(None, x, y, tab.rows["match"].to_numpy(object), "greater")["p"])
    c, f = (out["team"][0], out["field"][0]) if not flip else (_flip(out["team"][0]), _flip(out["field"][0]))
    return [{"words": "counting a grenade only once it has gone off", **c, "field": f, "p": out["team"][1]}]


def _facts(item: dict, t: lw.Table, x: np.ndarray, side: str, firsts: dict[str, dict[str, float]]) -> list[str]:
    out = []
    at = [firsts.get(k, {}).get(item["sign"]) for k in t.rows["key"]]
    at = [v for v in at if v is not None and v <= item["w"]]
    if at:
        lo, mid, hi = np.percentile(at, [25, 50, 75])
        out.append(f"When it is there by then, it comes {mid:.0f} s in at the median ({lo:.0f} to {hi:.0f} s).")
    y = lw.state_specs(side)[item["state"]]["y"]
    if y["cls"] == "defenders":
        n = t.rows[f"n_{y['value']}"].to_numpy(float)
        place = "holding Mid" if y["value"] == "Mid" else f"on {y['value']}"
        out.append(f"With the sign they average {np.nanmean(n[x]):.1f} CTs {place}, without it {np.nanmean(n[~x]):.1f}.")
    return out


def card(item: dict, sc: lw.Scan, s: sg.Signs, team: str, origin: str | None, members: list[dict], n_rounds: int
         ) -> dict:
    """One candidate card (result.py's record) from a law or a pick `item`."""
    w, side = item["w"], sc.side
    t, f = sc.team[w], sc.field[w]
    spec = lw.state_specs(side)[item["state"]]
    x, y = t.x[(item["sign"], item["absent"])], t.y[item["state"]]
    fx, fy = f.x[(item["sign"], item["absent"])], f.y[item["state"]]
    r = stats.row(None, x, y, t.rows["match"].to_numpy(object), "greater")
    fr = stats.row(None, fx, fy, f.rows["match"].to_numpy(object), "greater")
    v = stats.versus(r, fr)
    item["field_against"] = bool(fr["n"] >= config.FINDINGS_PRIOR_FIELD_MIN and fr["gain"] <= -config.FINDINGS_MIN_GAIN)
    hit = t.rows["hit_t"].to_numpy(float)[x]
    lead = float(np.nanmedian(hit) - w) if np.isfinite(hit).any() else None
    keys, at = t.rows["key"].to_numpy(object), float(w)
    c, fc = lw.cell(x, y), lw.cell(fx, fy)
    if spec["negated"]:
        c, fc = _flip(c), _flip(fc)
    law, sel = "p_field" in item, selection(t, item["state"], sc)
    buy_p, buy_row = within_buy(t, x, y, spec["negated"])
    removal_p = beyond_removal(t, x, y, spec, s)
    return {"id": f"{side}-read-{lw.law_id(w, item['sign'], item['absent'], item['state'])}", "kind": KIND_READ,
            "side": side,
            "x": {"id": ("absent:" if item["absent"] else "") + item["sign"], "absent": item["absent"],
                  "words": sg.words(item["sign"], item["absent"], side, team), "how": sg.FAMILY[item["sign"].split(":")[0]]},
            "y": spec["y"], "negated": spec["negated"], "team_only": not law, **c, "field": fc,
            "origin": origin or v["origin"],
            "when": {"kind": "read", "t": at, "clock": clock(at), "open": {"k": int(len(t.rows)), "n": n_rounds}},
            "lead": None if lead is None else round(lead, 1), "p": r["p"], "q": item.get("q") if law else None,
            "family": f"{'laws' if law else 'reads'}_{side}", "family_n": item.get("family_n"),
            "matches": r["matches"], "up": r["up"], "held": _held(item, sel, team),
            "selection": sel | {"picked": (sel["sign"], sel["absent"]) == (item["sign"], item["absent"])}, "p_field": item.get("p_field", fr["p"]),
            "teams": item.get("teams"), "teams_up": item.get("teams_up"),
            "rounds": {name: [{"key": k, "t": at} for k in keys[m]] for name, m in _lists(x, y, spec["negated"])},
            "p_buy": buy_p, "p_removal": removal_p, "controls": [buy_row],
            "versions": [v for v in _versions(item, sc, s, spec["negated"]) if _differs(v, c)], "members": members,
            "facts": _facts(item, t, x, side, s.team) + _removal_fact(removal_p, spec), "story": None,
            "source": "producer"}


def _lists(x: np.ndarray, y: np.ndarray, negated: bool) -> tuple:
    """The reviewer's lists in the counts' direction: `both` the rounds counted in k. A negated state's counts are
    flipped (_flip), so are its lists; the page then plays a "they do not" card's x_only as the rounds it holds."""
    y = ~y if negated else y
    return ("both", x & y), ("x_only", x & ~y), ("y_only", ~x & y)


def _differs(v: dict, c: dict) -> bool:
    """A version of the sign counted another way that gives other counts (the same counts are one row, not two)."""
    return any(v[k] != c[k] for k in ("k", "n", "k0", "n0"))


def _full(rows) -> np.ndarray:
    return (rows["buy"] == "full").to_numpy()


def within_buy(t: lw.Table, x: np.ndarray, y: np.ndarray, negated: bool) -> tuple[float, dict]:
    """The read within the buy: its luck check exact within match x the scouted side's buy (full or not), and the
    read on full buys only as a control row. A read the buy explains (three CT reads "no Mid grenade -> 3+ on B"
    were FUT's own buy in disguise) fails here."""
    full = _full(t.rows)
    strata = np.array([f"{m}|{f}" for m, f in zip(t.rows["match"], full)], dtype=object)
    p = stats.row(None, x, y, strata, "greater")["p"]
    c = lw.cell(x[full], y[full])
    r = stats.row(None, x[full], y[full], t.rows["match"].to_numpy(object)[full], "greater")
    return p, {"words": "on full buys only", **(_flip(c) if negated else c), "p": r["p"]}


def away(s: sg.Signs, group: str) -> set[str]:
    """The map's areas outside `group`: a player heard there is not in it."""
    return {a for a, g in s.groups.items() if g != group}


def beyond_removal(t: lw.Table, x: np.ndarray, y: np.ndarray, spec: dict, s: sg.Signs) -> dict | None:
    """A read whose Y counts the scouted side's players in a group, against the removal model: the players the
    reader has heard away from that group by W cannot be in it, so a sign that only says "some of them are
    elsewhere" predicts the count by arithmetic. {p: the read's luck check exact within match x the number heard
    away (capped at FINDINGS_REMOVAL_CAP), share: the part of its gain the model alone gives (each round at its
    stratum's rate)}; None for any other Y. It beats the model with p at FINDINGS_CONFIRM_P and a share under
    FINDINGS_REMOVAL_MAX_SHARE, else it cannot pass (result.lucky): the counting card says it better."""
    if spec["y"]["cls"] != "defenders":
        return None
    r = np.minimum(s.heard_count("team", t.rows, t.w, away(s, spec["y"]["value"])), config.FINDINGS_REMOVAL_CAP)
    strata = np.array([f"{m}|{k}" for m, k in zip(t.rows["match"], r)], dtype=object)
    p = stats.row(None, x, y, strata, "greater")["p"]
    rate = {k: y[r == k].mean() for k in np.unique(r)}
    model = np.array([rate[k] for k in r])
    gain = y[x].mean() - y[~x].mean() if x.any() and (~x).any() else 0.0
    share = (model[x].mean() - model[~x].mean()) / gain if gain > 0 else 1.0
    return {"p": float(p), "share": round(float(share), 3)}


def _removal_fact(m: dict | None, spec: dict) -> list[str]:
    if m is None:
        return []
    g = spec["y"]["value"]
    return [f"Against the removal model (a CT heard away from {g} is not on it): {m['share']:.0%} of the gain is that "
            f"arithmetic; with the same number heard away, p {m['p']:.2f}. A read must beat it (p "
            f"{config.FINDINGS_CONFIRM_P:g}, under {config.FINDINGS_REMOVAL_MAX_SHARE:.0%} of the gain)."]


def count_card(sc: lw.Scan, s: sg.Signs, side: str, team: str, n_rounds: int) -> list[dict]:
    """The removal model itself as one counting card (FINDINGS_COUNT_READ, per map): the reader counts the players he
    has heard in some areas by W; many means the group is light, none means it is stacked. Mostly arithmetic (a
    player heard there is not in the group), and its "none" half is an absence that holds only when the reader has
    a listener there: a Lead at most, never Strong."""
    spec = config.FINDINGS_COUNT_READ.get(s.map_name)
    if side != "CT" or spec is None or spec[1] not in sc.team:
        return []
    group, w, areas, where_words = spec
    t, f = sc.team[w], sc.field[w]
    r, fr = s.heard_count("team", t.rows, w, set(areas)), s.heard_count("field", f.rows, w, set(areas))
    n, fn = t.rows[f"n_{group}"].to_numpy(float), f.rows[f"n_{group}"].to_numpy(float)
    many, light = r >= config.FINDINGS_REMOVAL_CAP, n <= config.FINDINGS_REMOVAL_CAP - 1
    none, stacked = r == 0, n >= config.FINDINGS_REMOVAL_CAP
    row = stats.row(None, many, light, t.rows["match"].to_numpy(object), "greater")
    nrow = stats.row(None, none, stacked, t.rows["match"].to_numpy(object), "greater")
    c, fc = lw.cell(many, light), lw.cell(fr >= config.FINDINGS_REMOVAL_CAP, fn <= config.FINDINGS_REMOVAL_CAP - 1)
    nc, nfc = lw.cell(none, stacked), lw.cell(fr == 0, fn >= config.FINDINGS_REMOVAL_CAP)
    big = _COUNT_WORDS.get(config.FINDINGS_REMOVAL_CAP, str(config.FINDINGS_REMOVAL_CAP))
    less = _COUNT_WORDS.get(config.FINDINGS_REMOVAL_CAP - 1, str(config.FINDINGS_REMOVAL_CAP - 1))
    words = (f"Count the CTs you hear {where_words} by {w:g} s in: {big} or more means {less} at most on {group} "
             f"({c['k']} of {c['n']}); none means {big} or more on {group} ({nc['k']} of {nc['n']}).")
    keys = t.rows["key"].to_numpy(object)
    y = {"cls": "defenders", "value": group, "plan": True, "max": config.FINDINGS_REMOVAL_CAP - 1}
    return [{"id": f"{side}-count-{group}", "kind": KIND_READ, "side": side,
             "x": {"id": "count:heard", "absent": False, "how": sg.HEARD,
                   "words": f"{big} or more of them have been heard {where_words}"},
             "y": y, "negated": False, "team_only": False, **c, "field": fc, "origin": "map_follow",
             "words": words, "action": f"Listen {where_words} before you choose: many heard, hit {group}; none heard, "
                                       f"{group} is stacked.",
             "when": {"kind": "read", "t": float(w), "clock": clock(w), "open": {"k": int(len(t.rows)), "n": n_rounds}},
             "lead": None, "p": row["p"], "q": None, "family": f"count_{side}", "family_n": 1,
             "matches": row["matches"], "up": row["up"],
             "held": {"k": None, "n": None, "what": f"a count on {team}'s own rounds, not a re-selection"},
             "cap": {"level": "Lead", "why": f"a reader who knows it is mostly arithmetic (a CT heard there is not on "
                                             f"{group}), and a listener in Mid: the \"none\" half is an absence"},
             "controls": [{"words": f"none heard {where_words}: {big} or more on {group}", **nc, "p": nrow["p"]}],
             "facts": [f"The other teams: {big} or more heard, {less} at most on {group} in {fc['k']} of {fc['n']}; "
                       f"none heard, {big} or more on {group} in {nfc['k']} of {nfc['n']}."],
             "rounds": {name: [{"key": k, "t": float(w)} for k in keys[m]] for name, m in _lists(many, light, False)},
             "members": [], "versions": [], "story": None, "source": "producer"}]


_COUNT_WORDS = {1: "one", 2: "two", 3: "three", 4: "four"}


def fold_into_count(cards: list[dict], count: list[dict], s: sg.Signs) -> list[dict]:
    """The reads that are the counting card's one sign (its group's count as Y, a sign of the side in the card's
    areas or their groups: "steps in Middle", "a flash in Mid", "steps in Donut") join it as lines of its fold
    instead of standing as cards of their own."""
    if not count:
        return cards
    c = count[0]
    group, _, areas, _ = config.FINDINGS_COUNT_READ[s.map_name]
    places = set(areas) | {s.groups.get(a) for a in areas}
    keep = []
    for x in cards:
        sign = x["x"]["id"].removeprefix("absent:")
        if x["y"]["cls"] == "defenders" and x["y"]["value"] == group and sg.place(sign) in places:
            c["members"].append({"id": x["id"], "t": x["when"]["t"], "x": x["x"]["words"], "y": x["y"],
                                 "negated": x["negated"], **{k: x[k] for k in ("k", "n", "k0", "n0", "field", "p")},
                                 "law": True, "facts": [f for f in x["facts"] if "removal" in f]})
        else:
            keep.append(x)
    return keep


def buy_laws(frame: Frame, side: str, team: str) -> list[dict]:
    """The states the scouted side's own buy moves on this map (config's note on the reads): a law of the buy, learned
    on the field (one-sided Fisher at FINDINGS_LAW_P with FINDINGS_MIN_GAIN, both sides of the split from
    FINDINGS_LAW_MIN_ROUNDS rounds), confirmed on the team within its matches at FINDINGS_CONFIRM_P, as a card known
    once their buy is seen (their weapons at the first sighting). Only plan states (defenders, the site): a pace is
    relative to a checkpoint. A Lead at most (`cap`): it was asked after the reads were reviewed, so a new demo is
    its real test."""
    rows, pool = frame(side)
    if rows.empty or pool.empty:
        return []
    x, xf = ~_full(rows), ~_full(pool)
    ys, yf = lw.states(side, rows, 0.0), lw.states(side, pool, 0.0)
    out = []
    for state, spec in lw.state_specs(side).items():
        if spec["y"]["cls"] not in ("defenders", "site") or state not in ys:
            continue
        fc = lw.cell(xf, yf[state])
        if min(fc["n"], fc["n0"]) < config.FINDINGS_LAW_MIN_ROUNDS or lw.fisher_greater(fc) > config.FINDINGS_LAW_P \
                or lw.gain(fc) < config.FINDINGS_MIN_GAIN - 1e-9:
            continue
        r = stats.row(rows, x, ys[state], alternative="greater")
        if r["p"] > config.FINDINGS_CONFIRM_P or r["gain"] <= 0:
            continue
        out.append(_buy_card(state, spec, r, stats.row(pool, xf, yf[state], alternative="greater"), rows, x, ys[state],
                             side, team))
    for c, q in zip(out, stats.bh(np.array([c["p"] for c in out]))):
        c["q"], c["family_n"] = float(q), len(out)
    return out


def _buy_card(state: str, spec: dict, r: dict, f: dict, rows, x: np.ndarray, y: np.ndarray, side: str,
              team: str) -> dict:
    phrase = finding_y(spec["y"])[0]
    keys = stats.rounds(rows, x, y)
    v = stats.versus(r, f)
    return {"id": f"{side}-buy-not-full-{state}", "kind": "A", "side": side,
            "x": {"id": "buy:not_full", "absent": False, "words": "their own buy is not full"}, "y": spec["y"],
            "negated": False, "team_only": False, **{k: r[k] for k in ("k", "n", "k0", "n0")},
            "field": {k: f[k] for k in ("k", "n", "k0", "n0")}, "origin": v["origin"], "expect": v["expect"],
            "words": f"When {team}'s buy is not full (a pistol, eco, half or force buy), {phrase}.",
            "action": f"Plan for it: {phrase}.",
            "when": {"kind": "pre", "t": 0.0, "words": "Once their buy is seen: their weapons at the first sighting."},
            "lead": None, "p": r["p"], "q": None, "family": f"buy_{side}",
            "family_n": None, "matches": r["matches"], "up": r["up"],
            "held": {"k": r["k"], "n": r["n"], "what": f"learned on the other teams, then tested on {team}'s own rounds"},
            "rounds": {name: [{"key": k, "t": 0.0} for k in ks] for name, ks in keys.items()},
            "cap": {"level": "Lead", "why": "a new demo: it was asked after the reads were reviewed"},
            "controls": [], "facts": [f"The other teams: {f['k']} of {f['n']} on a buy that is not full, otherwise "
                                      f"{f['k0']} of {f['n0']}: the map's, and {team} follow it."],
            "members": [], "story": None, "source": "producer"}


def _member(item: dict, side: str, team: str) -> dict:
    spec = lw.state_specs(side)[item["state"]]
    c, f = item["team"], item.get("field")
    if spec["negated"]:
        c, f = _flip(c), _flip(f)
    return {"id": lw.law_id(item["w"], item["sign"], item["absent"], item["state"]), "t": item["w"],
            "x": sg.words(item["sign"], item["absent"], side, team), "y": spec["y"], "negated": spec["negated"], **c,
            "field": f, "p": item.get("p", item.get("p_fisher")), "law": "p_field" in item,
            "confirmed": item.get("confirmed")}


def _cell_key(item: dict) -> tuple:
    return item["w"], item["sign"], item["absent"], item["state"]


def checked(side: str, cells: list[dict], cards: list[dict]) -> list[dict]:
    """One line per family of states where the team's own rounds gave no read: no card of the team's own and
    nothing in its scan past the correction. What was asked, and the best it gave."""
    own = {c["y"]["cls"] for c in cards if c["team_only"]}
    ws = [f"{w:g}" for w in config.FINDINGS_CHECKPOINTS_SEC]
    marks = ", ".join(ws[:-1]) + f" or {ws[-1]} s in" if len(ws) > 1 else f"{ws[0]} s in"
    who = "the CTs" if side == "T" else "the Ts"
    out = []
    for fam, label in FAMILIES[side].items():
        mine = [c for c in cells if lw.state_specs(side)[c["state"]]["y"]["cls"] == fam]
        if fam in own or not mine or min(c["q_scan"] for c in mine) <= config.FINDINGS_READ_MAX_Q:
            continue
        best = min(mine, key=lambda c: c["p_fisher"])
        out.append({"family": f"reads_{side}_{fam}", "n": len(mine), "best_p": round(best["p_fisher"], 4),
                    "best_q": round(min(c["q_scan"] for c in mine), 3),
                    "best": lw.law_id(best["w"], best["sign"], best["absent"], best["state"]),
                    "words": f"{label} from anything {who} see or hear by {marks}: {len(mine)} "
                             f"questions on their own rounds, nothing past chance."})
    return out


def candidates(demos: list[Path], roster: set[str] | Path, side: str, name: str | None, facts: Frame | Path) -> dict:
    """{cards, checked, laws, pool, map, ...}: the reads of one side (module doc), the cards already in result.py's
    record; `roster` the steamids or their file, `facts` the round frame or the path of the team's facts.json."""
    roster = read_roster(roster) if isinstance(roster, Path) else set(roster)
    team = name or "the team"
    frame = facts if isinstance(facts, Frame) else from_facts(facts)
    sc, s = lw.build([Path(d) for d in demos], roster, side, frame)
    cells = team_scan(sc)
    mine = picks(sc, cells)
    known = [x for x in sc.laws if x["confirmed"] or x["breaks"]]
    n_rounds = int(len(frame(side)[0]))
    cards = []
    for group in lw.roots(known + mine, s):
        laws = [x for x in group if "p_field" in x]
        ok = [x for x in laws if x["confirmed"]]
        picked = {_cell_key(x) for x in group if "p_field" not in x}
        head = next((x for x in ok if _cell_key(x) in picked), (ok or laws or group)[0])
        at = _cell_key(head)
        origin = None if not laws else "map_follow" if ok and not head["breaks"] else "map_break"
        rest = [_member(x, side, team) for x in group if _cell_key(x) != at]
        cards.append(card(head, sc, s, team, origin, rest, n_rounds))
    pool = lw.payload(sc, team)
    count = count_card(sc, s, side, team, n_rounds)
    cards = fold_into_count(cards, count, s) + buy_laws(frame, side, team) + count
    return {"cards": cards, "checked": checked(side, cells, cards), "laws": pool["laws"], "map": pool["map"],
            "pool": pool["pool"], "team": team, "side": side, "scan": pool["checkpoints"],
            "roots": {"laws": pool["roots"], "confirmed": pool["confirmed_roots"]}, "maplaws": pool}


def _line(c: dict) -> str:
    f, h = c["field"], c["held"]
    held = f"{h['k']} of {h['n']} ({h['what']})" if h["k"] is not None else h["what"]
    q = "" if c["q"] is None else f" q {c['q']:.3f}"
    y = json.dumps({k: v for k, v in c["y"].items() if k != "plan"})
    return (f"[{c['origin']}{' team-only' if c['team_only'] else ''}] {clock(c['when']['t'])}: if {c['x']['words']} -> "
            f"{'NOT ' if c['negated'] else ''}{y}\n    {c['k']} of {c['n']}, otherwise {c['k0']} of {c['n0']}; field "
            f"{f['k']} of {f['n']}, otherwise {f['k0']} of {f['n0']}; p {c['p']:.4f}{q}; {c['up']} of {c['matches']} "
            f"matches; lead {c['lead']} s; open {(c['when'].get('open') or {}).get('k')} of "
            f"{(c['when'].get('open') or {}).get('n')}; within the buy p {c.get('p_buy')}; held: {held}; "
            f"{len(c['members'])} members")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.layer3_reads.findings.reads", description=__doc__.split("\n\n")[0])
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True)
    ap.add_argument("--facts", type=Path, required=True, help="the team's results/general/facts.json (the frame)")
    ap.add_argument("--side", choices=("T", "CT"), required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--name", default=None)
    a = ap.parse_args(argv)
    found = candidates(a.demos, a.roster, a.side, a.name, a.facts)
    a.out.mkdir(parents=True, exist_ok=True)
    laws_path = a.out / f"maplaws_{found['map'].removeprefix('de_')}_{a.side}.json"
    laws_path.write_text(json.dumps(found.pop("maplaws"), indent=1), encoding="utf-8")
    path = a.out / f"reads_{a.side}.json"
    path.write_text(json.dumps(found, indent=1), encoding="utf-8")
    for w, c in found["scan"].items():
        print(f"{a.side} at {w} s: {c['tested']} pairs on the pool, {c['laws']} laws ({c['by_chance']} by chance), "
              f"{c['confirmed']} confirmed")
    print(f"roots: {found['roots']['laws']}, confirmed {found['roots']['confirmed']}")
    for c in found["cards"]:
        print(_line(c))
    for c in found["checked"]:
        print(f"checked: {c['words']} (smallest p {c['best_p']}, q {c['best_q']})")
    print(f"{len(found['cards'])} cards -> {path}; laws -> {laws_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
