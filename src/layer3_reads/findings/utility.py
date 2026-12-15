"""The findings' utility family (designs/indicators_v2_design.md, "Special utility"): the rare, distinctive grenades
the reads and the habits filter out (the reads count grenades by area at a checkpoint, a habit needs
FINDINGS_HABIT_MIN_RATE of the rounds). One family of questions a side, BH over all of it.

  vocabulary   every grenade of the side as a LINEUP: the team's and the field's throws clustered together
               (lineups.group_throws: landing spot and down-weighted throw spot, per kind), so a lineup has the same
               id for both. A lineup is the team's from TACTICS_LINEUP_MIN_ROUNDS rounds; RARE under
               FINDINGS_HABIT_MIN_RATE of its rounds; the field's rounds are counted twice: in the lineup, and WIDE
               (every field grenade of the kind within FINDINGS_UTILITY_WIDE times the kind's tolerance of the
               lineup's centre, in the clustering's own distance: a lineup must not be "theirs" because the
               clustering split one spot in two).
  signature    "when the lineup is thrown, what follows": X = the other side NOTICED it (utility_throws.py: stricter
               than the fog's "known when it lands") FINDINGS_USEFUL_LEAD_SEC or more before the T hit (a grenade
               nearer the hit is the execute, not a sign); a rare lineup with FINDINGS_UTILITY_MIN_ROUNDS such rounds.
               Compared only with rounds as open as its own: no hit until the lineup's usual moment plus the lead
               (else a late grenade "predicts" a slow round by arithmetic). Y: the site, the pace (an early lineup
               only), a stack at the setup (the formation family), a plan change and a CT push (X before either). The
               luck check is exact within match x the side's buy, two-sided; a CT count never takes a lineup thrown
               from or into its own group, and is also checked with a man of theirs in the thrower's group either
               way (the removal model: the thrower is not elsewhere).
  packages     set_plays.mine_sets over the team's lineups: a fixed combination thrown together; asked the same way
               (X = thrown in full, at its last landing) and against the field.
  theirs       a lineup or a package the team throws and the field does not: Fisher, one-sided (the team more
               often), the team's rounds against the field's WIDE rounds. Shown without a Y: a count a coach
               wants, labelled Habit, never Strong.

The gate: a signature or a package's Y needs q at FINDINGS_READ_MAX_Q over the whole family and result.py's four
gates. "Theirs" is a Habit with FINDINGS_MIN_ROUNDS rounds in FINDINGS_MIN_MATCHES matches, the field at most
FINDINGS_UTILITY_THEIRS_SHARE of the team's rate and the same q. Nothing that passes alone but not over the family
is shown as a card (of this many questions, that many pass alone by chance); everything asked is counted in the
"checked" lines, the closest named with its counts, and the site packages that land at the hit as what they are:
the execute.

    python -m src.layer3_reads.findings.utility data/*.dem --roster r.txt --facts facts.json [--side T|CT]
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field as _default
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import fisher_exact

from src import config
from src.layer2_round import set_plays
from src.layer2_round.lineups import LoggedThrow, Throw, Token, group_throws, token_distance
from src.layer2_round.tactical_map import TacticalMap, load_tactical_map
from src.layer3_reads.findings import stats
from src.layer3_reads.findings.frame import Frame, from_facts, load_facts, map_of
from src.layer3_reads.findings.utility_throws import demo_throws
from src.layer3_reads.indicators.words import finding_y

WHO = ("team", "field")
NADE = {"smoke": "smoke", "molotov": "molotov", "flash": "flash", "he": "HE grenade"}
GROUPS = ("A", "B", "Mid")


@dataclass
class Lineup:
    """One lineup of a side: its throws (utility_throws' records) of the team and the field; `wide_field` the field's
    rounds with a grenade of the kind near it (module doc); `t` the team's median moment the other side notices it."""
    id: str
    kind: str
    throw_region: str
    land_region: str
    throws: list[dict]
    wide_field: int = 0
    t: float = 0.0
    keys: dict[str, set[str]] = _default(default_factory=dict)

    def k(self, who: str) -> int:
        return len(self.keys[who])

    @property
    def words(self) -> str:
        return f"the {NADE[self.kind]} from {_place(self.throw_region)} into {_place(self.land_region)}"


@dataclass
class Data:
    """One side's utility: the lineups, the team's and the field's frame rows, the round keys of each."""
    side: str
    map_name: str
    lineups: list[Lineup]
    rows: dict[str, pd.DataFrame]
    loose: int                              # the team's grenades in no lineup (one-offs)
    tmap: TacticalMap
    push_t: dict[str, float]

    def n(self, who: str) -> int:
        return len(self.rows[who])


def _place(region: str) -> str:
    return region.replace("-", " ")


# ── the vocabulary ───────────────────────────────────────────────────────────────────────────────────────────────
def _groups(records: list[dict], kind: str, eps: float | None = None) -> list[list[dict]]:
    """The side's throws of one kind as lineups.group_throws groups them (the records, not its log rows)."""
    mine = [t for t in records if t["kind"] == kind]
    log = [LoggedThrow(t["key"], t["thrower"], kind, t["throw_t"], t["land_t"], tuple(t["throw_xy"]),
                       tuple(t["land_xy"]), t["throw_region"], t["land_region"], t["throw_known"],
                       t.get("throw_z"), t.get("land_z")) for t in mine]
    back = {id(row): t for row, t in zip(log, mine)}
    return [[back[id(row)] for row in g] for g in group_throws(log, kind, eps)]


def _most(values: list[str]) -> str:
    return Counter(v for v in values if v).most_common(1)[0][0] if any(values) else ""


def _token(tid: str, kind: str, throws: list[dict], rounds: int = 1) -> Token:
    """The throws' centre as a lineups.Token (set_plays' and token_distance's record)."""
    spots = [t["throw_xy"] for t in throws if t["throw_known"]] or [t["land_xy"] for t in throws]
    return Token(tid, kind, _most([t["throw_region"] for t in throws]), _most([t["land_region"] for t in throws]),
                 tuple(np.mean([t["land_xy"] for t in throws], axis=0)), tuple(np.mean(spots, axis=0)), rounds,
                 _mean_z([t.get("land_z") for t in throws]))


def _mean_z(zs: list) -> float | None:
    zs = [z for z in zs if z is not None]
    return float(np.mean(zs)) if zs else None


def _wide_field(group: list[dict], kind: str, records: list[dict]) -> int:
    """The field's rounds with a grenade of the kind within the WIDE tolerance of the lineup's centre."""
    centre = _token("", kind, group)
    reach = config.FINDINGS_UTILITY_WIDE * config.TACTICS_LINEUP_LAND_EPS[kind]
    return len({t["key"] for t in records if t["who"] == "field" and t["kind"] == kind
                and token_distance(centre, _token("", kind, [t])) <= reach})


def vocabulary(records: list[dict], side: str) -> tuple[list[Lineup], int]:
    """(the team's lineups of the side, most rounds first; the team's grenades in none)."""
    records = [t for t in records if t["side"] == side]
    out, loose, names = [], 0, Counter()
    for kind in config.TACTICS_LINEUP_LAND_EPS:
        for g in _groups(records, kind):
            keys = {w: {t["key"] for t in g if t["who"] == w} for w in WHO}
            if len(keys["team"]) < config.TACTICS_LINEUP_MIN_ROUNDS:
                loose += sum(t["who"] == "team" for t in g)
                continue
            base = f"{kind} {_most([t['throw_region'] for t in g])} > {_most([t['land_region'] for t in g])}"
            names[base] += 1
            known = [t["t_known"] for t in g if t["who"] == "team" and t["t_known"] is not None]
            out.append(Lineup(base if names[base] == 1 else f"{base} #{names[base]}", kind,
                              _most([t["throw_region"] for t in g]), _most([t["land_region"] for t in g]), g,
                              max(_wide_field(g, kind, records), len(keys["field"])),
                              float(np.median(known)) if known else np.inf, keys))
    return sorted(out, key=lambda x: -x.k("team")), loose


def rare(x: Lineup, d: Data) -> bool:
    return x.k("team") < config.FINDINGS_HABIT_MIN_RATE * d.n("team")


def load(demos: list[Path], roster: set[str], side: str, frame: Frame) -> Data:
    """The side's utility over the demos: every throw (cached per demo), the vocabulary, the frame's rows."""
    records, map_name = [], ""
    for d in demos:
        got = demo_throws(Path(d), roster)
        records += got["throws"]
        map_name = got["map"]
    team, fld = frame(side)
    lineups, loose = vocabulary(records, side)
    ev = frame.events
    push = ev[(ev["kind"] == "push") & (ev["side"] == "CT")].groupby("key")["t"].min()
    return Data(side, map_name, lineups, {"team": team, "field": fld}, loose, load_tactical_map(map_name),
                {k: float(v) for k, v in push.items()})


# ── X: a lineup noticed in time ──────────────────────────────────────────────────────────────────────────────────
def noticed(throws: list[dict], who: str) -> dict[str, float]:
    """Round key -> the first moment the other side noticed one of `who`'s throws."""
    out: dict[str, float] = {}
    for t in throws:
        if t["who"] == who and t["t_known"] is not None:
            out[t["key"]] = min(out.get(t["key"], np.inf), float(t["t_known"]))
    return out


def in_time(rows: pd.DataFrame, first: dict[str, float], t_usual: float, before: dict[str, float] | None = None
            ) -> tuple[np.ndarray, np.ndarray]:
    """(x, keep) per frame row. x: the sign came FINDINGS_USEFUL_LEAD_SEC or more before the T hit (and before the
    round's event in `before`, a plan change or a push). keep: the rows of the comparison: those with x, and those
    without the sign that were as open, no hit until its usual moment plus the lead. A round whose sign came too
    late is the execute: in neither."""
    lead = config.FINDINGS_USEFUL_LEAD_SEC
    hit = rows["hit_t"].to_numpy(float)
    t = np.array([first.get(k, np.inf) for k in rows["key"]])
    ev = np.array([(before or {}).get(k, np.inf) for k in rows["key"]], dtype=float)
    ev = np.where(np.isnan(ev), np.inf, ev)
    x = np.isfinite(t) & (np.isnan(hit) | (t <= hit - lead)) & (t < ev)
    open_ = np.isnan(hit) | (hit >= t_usual + lead)
    return x, x | (~np.isfinite(t) & open_)


# ── Y: what follows ──────────────────────────────────────────────────────────────────────────────────────────────
def outcomes(d: Data, who: str, early: bool) -> dict[str, tuple[dict, np.ndarray, dict[str, float] | None]]:
    """Y id -> (the words' record, per row, the event's moment per round when the sign must come before it). The
    pace only for an `early` lineup (noticed by FINDINGS_EARLY_UTILITY_SEC at the median): later, it is known."""
    rows = d.rows[who]
    out: dict = {}
    if d.side == "T":
        for s in ("A", "B"):
            out[f"site {s}"] = ({"cls": "site", "value": s}, (rows["hit_site"] == s).to_numpy(), None)
        if early:
            out["fast"] = ({"cls": "pace", "value": "fast"}, rows["fast"].to_numpy(bool), None)
            out["slow"] = ({"cls": "pace", "value": "slow"}, rows["slow"].to_numpy(bool), None)
        stacks = tuple((g, config.INDICATOR_FAMILY_STACK_MIN, ">=") for g in GROUPS)
    else:
        stacks = config.FINDINGS_CT_STACKS
        pushed = np.array([k in d.push_t for k in rows["key"]]) & \
            ~(np.array([d.push_t.get(k, np.inf) for k in rows["key"]]) >= rows["hit_t"].fillna(np.inf).to_numpy())
        out["push"] = ({"cls": "push", "value": "forward", "player": "one of them"}, pushed, d.push_t)
    # the field is asked the team's outcomes: the repeat check below reads the rows, so its own could drop one
    asked = None if who == "team" else set(outcomes(d, "team", early))
    for g, c, op in stacks:
        n = rows[f"n_{g}"].to_numpy(float)
        y = n >= c if op == ">=" else n <= c
        if (f"{g}{op}{c}" in asked) if asked is not None else \
                not any((y == ~v[1]).all() for v in out.values()):  # "at most 1 on A" is "2 or more on A" again
            out[f"{g}{op}{c}"] = ({"cls": "defenders", "value": g, **({"min": c} if op == ">=" else {"max": c})},
                                  y, None)
    change = dict(zip(rows["key"], rows["plan_change_t"].astype(float)))
    out["plan change"] = ({"cls": "plan_change", "value": ""}, rows["plan_change"].notna().to_numpy(), change)
    return out


def on_own_ground(d: Data, regions: list[str], y: dict) -> bool:
    """A CT count asked of a grenade thrown from or into the counted group: it watches the Y (laws.circular)."""
    return d.side == "CT" and y["cls"] == "defenders" and any(d.tmap.group_of(r) == y["value"] for r in regions if r)


def removal(d: Data, rows: pd.DataFrame, x: np.ndarray, y: np.ndarray, throw_region: str, spec: dict) -> dict | None:
    """A CT count against the removal model (reads.beyond_removal's idea for a thrown grenade): the thrower stands in
    his group, so he is not in the counted one. {p: the luck check exact within match x "a man of theirs in the
    thrower's group at the setup", share: the part of the gain that stratum's rate alone gives}."""
    g = d.tmap.group_of(throw_region) if throw_region else None
    if d.side != "CT" or spec["cls"] != "defenders" or g not in GROUPS:
        return None
    there = rows[f"n_{g}"].to_numpy(float) >= 1
    strata = np.array([f"{m}|{v}" for m, v in zip(rows["match"], there)], dtype=object)
    p = stats.row(None, x, y, strata, "two-sided")["p"]
    rate = {v: y[there == v].mean() for v in np.unique(there)}
    model = np.array([rate[v] for v in there])
    gain = y[x].mean() - y[~x].mean()
    share = (model[x].mean() - model[~x].mean()) / gain if abs(gain) > 1e-9 else 1.0
    return {"p": float(p), "share": round(float(share), 3)}


# ── the signature cells ──────────────────────────────────────────────────────────────────────────────────────────
def _complement(spec: dict) -> dict:
    """A count the other way round: "three or more on B" <-> "at most two on B"."""
    rest = {k: v for k, v in spec.items() if k not in ("min", "max")}
    return rest | ({"max": spec["min"] - 1} if "min" in spec else {"min": spec["max"] + 1})


def _cell(d: Data, sign: dict, yid: str, flip: bool = False) -> dict | None:
    """One X -> Y of the family: the team's row within match x buy, the field's same cell, the lead to the hit. A
    count that comes LESS often with the sign is asked as its complement (`flip`: the same test, said as it is)."""
    out: dict = {}
    for who in WHO:
        spec, y, before = outcomes(d, who, sign["early"])[yid]
        if flip:
            spec, y = _complement(spec), ~y
        rows = d.rows[who]
        x, keep = in_time(rows, sign["first"][who], sign["t"], before)
        if who == "team" and x.sum() < config.FINDINGS_UTILITY_MIN_ROUNDS:
            return None
        r = rows[keep]
        strata = np.array([f"{m}|{b == 'full'}" for m, b in zip(r["match"], r["buy"])], dtype=object)
        out[who] = stats.row(None, x[keep], y[keep], r["match"].to_numpy(object)) | {
            "p_buy": stats.row(None, x[keep], y[keep], strata)["p"]}
        if who == "team" and not flip and spec["cls"] == "defenders" and out[who]["gain"] < 0:
            return _cell(d, sign, yid, True)
        if who == "team":
            hit = rows["hit_t"].to_numpy(float)[x]
            t = np.array([sign["first"]["team"][k] for k in rows["key"][x]])
            out |= {"y": spec, "rounds": stats.rounds(r, x[keep], y[keep]), "at": dict(zip(rows["key"][x], t)),
                    "lead": float(np.nanmedian(hit - t)) if np.isfinite(hit).any() else None,
                    "removal": removal(d, r, x[keep], y[keep], sign.get("throw_region", ""), spec)}
    return out | {"sign": sign, "yid": yid, "p": out["team"]["p_buy"]}


def lineup_signs(d: Data) -> list[dict]:
    """Each RARE lineup of the team as a sign: who throws it, when it is noticed, by whom of the team and the field."""
    out = []
    for x in d.lineups:
        if not rare(x, d):
            continue
        out.append({"id": x.id, "words": x.words, "kind": x.kind, "regions": [x.throw_region, x.land_region],
                    "throw_region": x.throw_region, "t": x.t, "early": x.t <= config.FINDINGS_EARLY_UTILITY_SEC,
                    "first": {w: noticed(x.throws, w) for w in WHO}, "k": x.k("team"), "field_k": x.k("field"),
                    "thrower": _most([t["name"] for t in x.throws if t["who"] == "team"])})
    return out


def cells(d: Data, signs: list[dict]) -> list[dict]:
    """Every sign x Y asked (no CT count on the grenade's own ground), with at least FINDINGS_UTILITY_MIN_ROUNDS
    rounds of the sign in time."""
    out = []
    for s in signs:
        for yid, (spec, _, _) in outcomes(d, "team", s["early"]).items():
            if on_own_ground(d, s["regions"], spec):
                continue
            c = _cell(d, s, yid)
            if c is not None:
                out.append(c)
    return out


# ── packages ─────────────────────────────────────────────────────────────────────────────────────────────────────
class _NoDeaths:
    """set_plays.detect excuses a grenade whose usual thrower died; here a package counts only when thrown."""

    def death_t(self, player: str | None) -> None:
        return None


def packages(d: Data) -> list[dict]:
    """The team's packages (set_plays.mine_sets over its lineups) as signs: thrown in full, noticed at its last
    landing when at least TACTICS_SET_MIN_TOKENS of its grenades were noticed; the field's rounds with the same."""
    tokens, throws, seen = {}, {w: {k: [] for k in d.rows[w]["key"]} for w in WHO}, {}
    for x in d.lineups:
        tokens[x.id] = _token(x.id, x.kind, x.throws, x.k("team"))
        for t in x.throws:
            if t["key"] in throws[t["who"]]:
                throws[t["who"]][t["key"]].append(Throw(x.id, t["thrower"], t["throw_t"], t["land_t"]))
                seen[(t["key"], x.id, t["throw_t"])] = t["t_known"] is not None
    for w in WHO:
        for v in throws[w].values():
            v.sort(key=lambda t: t.throw_t)
    sets, _ = set_plays.mine_sets(throws["team"], tokens, d.tmap)
    out = []
    for sp in sets:
        first: dict[str, dict[str, float]] = {w: {} for w in WHO}
        for w in WHO:
            for key, rt in throws[w].items():
                det = [x for x in set_plays.detect(_NoDeaths(), rt, [sp]) if x.full]
                inside = [t for t in rt if det and t.token in det[0].present
                          and det[0].t_start <= t.throw_t <= det[0].t_start + config.TACTICS_PAIR_WINDOW_SEC]
                if sum(seen[(key, t.token, t.throw_t)] for t in inside) >= config.TACTICS_SET_MIN_TOKENS:
                    first[w][key] = det[0].t_last_land
        t_usual = float(np.median(list(first["team"].values()))) if first["team"] else np.inf
        by = {x.id: x for x in d.lineups}
        out.append({"id": f"package {sp.id}", "core": list(sp.core), "site": sp.site, "t": t_usual, "first": first,
                    "words": "the package " + " + ".join(by[c].words.removeprefix("the ") for c in sp.core),
                    "regions": [r for c in sp.core for r in (by[c].throw_region, by[c].land_region)],
                    "early": t_usual <= config.FINDINGS_EARLY_UTILITY_SEC, "k": len(first["team"]),
                    "field_k": len(first["field"]), "thrower": ""})
    return out


# ── theirs ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _theirs_row(d: Data, sid: str, words: str, keys: set[str], at: dict[str, float], field_k: int, thrower: str
                ) -> dict:
    """A lineup's or a package's rounds of the team against the field's (Fisher, one-sided: the team more often)."""
    rows = d.rows["team"]
    k, n, fn = len(keys), d.n("team"), d.n("field")
    match = dict(zip(rows["key"], rows["match"]))
    return {"id": sid, "words": words, "k": k, "n": n, "field": {"k": field_k, "n": fn}, "thrower": thrower,
            "p": float(fisher_exact([[k, n - k], [field_k, fn - field_k]], alternative="greater")[1]),
            "matches": rows["match"].nunique(), "up": len({match[x] for x in keys if x in match}),
            "less": field_k / fn <= config.FINDINGS_UTILITY_THEIRS_SHARE * k / n,
            "rounds": {"both": sorted(keys), "x_only": [], "y_only": [], "at": at}}


def theirs(d: Data, packs: list[dict]) -> list[dict]:
    """Every lineup (rare or not) and package of the team against the field: the lineup's field rounds WIDE."""
    out = []
    for x in d.lineups:
        at = {}
        for t in x.throws:
            if t["who"] == "team":
                at[t["key"]] = min(at.get(t["key"], np.inf), t["throw_t"])
        own = Counter(t["name"] for t in x.throws if t["who"] == "team").most_common(1)[0]
        his = own[0] if own[1] >= config.FINDINGS_HABIT_TEAM_SHARE * sum(t["who"] == "team" for t in x.throws) else ""
        out.append(_theirs_row(d, x.id, x.words, x.keys["team"], at, x.wide_field, his) | {"rare": rare(x, d)})
    for p in packs:
        out.append(_theirs_row(d, p["id"], p["words"], set(p["first"]["team"]), p["first"]["team"], p["field_k"], "")
                   | {"rare": True, "package": True})
    return out


# ── the gate, the cards, the "checked" lines ─────────────────────────────────────────────────────────────────────
def _sentence(c: dict, team: str) -> str:
    y, neg = c["y"], c["team"]["gain"] < 0
    who = f"{c['sign']['thrower']}'s" if c["sign"].get("thrower") else f"{team}'s"
    sign = c["sign"]["words"].replace("the ", f"{who} ", 1)
    if y["cls"] == "push":
        return f"When {sign} is thrown, {'no CT of theirs pushes' if neg else 'a CT of theirs pushes'} after it."
    phrase = finding_y(y, neg)[0]
    return f"When {sign} is thrown, {'' if y['cls'] == 'defenders' else 'they '}{phrase}."


def _action(c: dict, side: str) -> str:
    """The Y's own action, but for the two this family words itself: a T stack at the setup (the reader is the CT,
    the defenders' template speaks to a T) and a CT push after the grenade."""
    y, neg = c["y"], c["team"]["gain"] < 0
    if y["cls"] == "push":
        return "" if neg else "Expect a CT forward after it: check the close angles before you move."
    if y["cls"] == "defenders" and side == "T":
        return finding_y({"cls": "site", "value": y["value"]}, "max" in y)[1] if y["value"] in ("A", "B") else ""
    return finding_y(y, neg)[1]


def signature_card(c: dict, d: Data, team: str) -> dict:
    """A signature cell in the page's record (result.py's module doc), its gates worked out here (`own_gates`)."""
    r, f = c["team"], c["field"]
    v = stats.versus(r, f if f["n"] else None)
    neg = r["gain"] < 0
    m = c["removal"]
    luck = c["q"] <= config.FINDINGS_READ_MAX_Q and (
        m is None or (m["p"] <= config.FINDINGS_CONFIRM_P and m["share"] < config.FINDINGS_REMOVAL_MAX_SHARE))
    held = r["up"] >= config.FINDINGS_MIN_MATCHES and r["up"] >= config.FINDINGS_MIN_MATCH_SHARE * r["matches"] - 1e-9
    e = v["expect"]
    gates = {"effect": abs(r["gain"]) >= config.FINDINGS_MIN_GAIN - 1e-9, "luck": bool(luck), "decision": True,
             "time": c["lead"] is None or c["lead"] >= config.FINDINGS_USEFUL_LEAD_SEC,
             "gain": e <= config.FINDINGS_MAX_RATE_NOT if neg else e >= config.FINDINGS_MIN_RATE,
             "reliable": r["n"] >= config.FINDINGS_MIN_ROUNDS and held}
    facts = [f"Asked with {c['family_n']} other utility questions of the side; over all of them, q {c['q']:.2f}.",
             f"Compared only with rounds as open as these: no hit until {c['sign']['t'] + config.FINDINGS_USEFUL_LEAD_SEC:.0f} s in."]
    if m is not None:
        facts.append(f"With a man of theirs in the thrower's group either way: p {m['p']:.2f}; that alone gives "
                     f"{m['share']:.0%} of the gain.")
    t = c["sign"]["t"]
    at = c["at"]
    return {"id": f"U:{d.side}:{c['sign']['id']}|{c['yid']}", "kind": "B", "side": d.side, "family": "utility",
            "x": {"id": c["sign"]["id"], "words": f"{c['sign']['words']} is thrown", "absent": False, "how": "seen"},
            "y": c["y"], "negated": neg, "team_only": False, "words": _sentence(c, team),
            "action": _action(c, d.side),
            "k": r["k"], "n": r["n"], "k0": r["k0"], "n0": r["n0"], "field": v.get("field"), "origin": v["origin"],
            "expect": e, "when": {"kind": "read", "t": round(t, 1)}, "lead": c["lead"], "p": c["p"], "q": c["q"],
            "family_n": c["family_n"], "matches": r["matches"], "up": r["up"], "held": r["held"], "own_gates": gates,
            "rounds": {k: [{"key": x, "t": round(at.get(x, t), 1)} for x in c["rounds"][k]]
                       for k in ("both", "x_only", "y_only")},
            "controls": [], "facts": facts, "members": [], "versions": [], "story": None, "source": "producer"}


def is_theirs(t: dict) -> bool:
    """A lineup or package that is the team's own: enough rounds and matches, the field far less, and past chance
    over the whole family."""
    return (t["less"] and t["k"] >= config.FINDINGS_MIN_ROUNDS and t["up"] >= config.FINDINGS_MIN_MATCHES
            and t["q"] <= config.FINDINGS_READ_MAX_Q)


def theirs_card(rows: list[dict], d: Data, team: str) -> dict | None:
    """The team's own lineups and packages as one Habit card, a line each (most rounds first)."""
    rows = sorted((t for t in rows if is_theirs(t)), key=lambda t: -t["k"])
    if not rows:
        return None
    members = []
    for t in rows:
        words = t["words"].removeprefix("the ") + (f", {t['thrower']}'s" if t["thrower"] else "")
        members.append({"words": words[:1].upper() + words[1:], "k": t["k"], "n": t["n"], "up": t["up"],
                        "matches": t["matches"], "field": t["field"], "origin": "theirs", "own": None,
                        "player": t["thrower"] or None, "facts": [f"Against the other teams p {t['p']:.3f}; over the "
                                                                  f"{t['family_n']} utility questions q {t['q']:.2f}."],
                        "rounds": {k: [{"key": x, "t": round(t["rounds"]["at"].get(x, 0.0), 1)} for x in v]
                                   for k, v in t["rounds"].items() if k != "at"}})
    head = members[0]
    ok = {"effect": True, "luck": True, "decision": True, "time": True, "gain": True, "reliable": True}
    listed = "; ".join(m["words"].split(",")[0][:1].lower() + m["words"].split(",")[0][1:] for m in members)
    at = sorted(v["t"] for v in head["rounds"]["both"])
    return {"id": f"U:{d.side}:theirs", "kind": "C", "side": d.side, "family": "utility", "x": None,
            "y": {"cls": "utility", "value": "", "nade": "", "player": ""}, "negated": False, "named": False,
            "words": f"Utility that is {team}'s own: {listed}.",
            "action": "Other teams do not throw it: expect it from them and plan the first contact around it.",
            "k": head["k"], "n": head["n"], "k0": None, "n0": None, "field": None, "origin": "theirs", "own": None,
            "expect": head["k"] / head["n"], "lead": None, "p": None, "q": None, "family_n": rows[0]["family_n"],
            "matches": head["matches"], "up": min(m["up"] for m in members), "held": {"own": None},
            "when": {"kind": "habit", "t": at[len(at) // 2] if at else None}, "own_gates": ok,
            "rounds": head["rounds"], "controls": [], "facts": [], "story": None, "members": members,
            "source": "producer"}


def _closest(cs: list[dict], team: str) -> str:
    c = min(cs, key=lambda c: c["p"])
    r = c["team"]
    return (f"the closest: {_sentence(c, team).rstrip('.')}, {r['k']} of {r['n']} rounds, otherwise {r['k0']} of "
            f"{r['n0']}; alone p {c['p']:.3f}, over the family q {c['q']:.2f}")


def executes(d: Data, packs: list[dict]) -> str:
    """The site packages as what they are, for the "checked" line: how often each goes with its site and how long
    before the hit its last grenade lands."""
    rows = d.rows["team"].set_index("key")
    k = n = 0
    leads = []
    for p in packs:
        for key, t in p["first"]["team"].items():
            if p["site"] in ("A", "B") and key in rows.index:
                n += 1
                k += int(rows.at[key, "hit_site"] == p["site"])
                if np.isfinite(rows.at[key, "hit_t"]):
                    leads.append(rows.at[key, "hit_t"] - t)
    if not n:
        return ""
    return (f" Their {sum(p['site'] in ('A', 'B') for p in packs)} site packages go with their site in {k} of {n} "
            f"rounds, but the last grenade lands {np.median(leads):.0f} s before the hit at the median: that is the "
            f"execute itself, not a sign (the All signs tab).")


def checked(d: Data, fam: dict, shown: set[str], team: str) -> list[dict]:
    """The family's "checked, and not there" lines: what was asked, how many, the closest."""
    n_rare, lead = sum(rare(x, d) for x in d.lineups), config.FINDINGS_USEFUL_LEAD_SEC
    asked = sum(len(fam[k]) for k in ("signature", "package", "theirs"))
    out = []
    for name, what, note in (
            ("signature", "What follows a special lineup",
             f" over the {n_rare} rare lineups of their {len(d.lineups)} (noticed {lead:g} s or more before the hit)"),
            ("package", "What follows a fixed package of lineups", f" over their {len(fam['packs'])} packages")):
        cs = fam[name]
        if any(f"U:{d.side}:{c['sign']['id']}|{c['yid']}" in shown for c in cs):
            continue
        tail = executes(d, fam["packs"]) if name == "package" else ""
        out.append({"family": f"U:{d.side}:{name}", "n": len(cs),
                    "best_p": round(min(c["p"] for c in cs), 4) if cs else None,
                    "words": f"{what}: {len(cs)} questions{note}, nothing past chance over the {asked} utility "
                             f"questions of the side" + (f" ({_closest(cs, team)})." if cs else ".") + tail})
    th = fam["theirs"]
    if th and f"U:{d.side}:theirs" not in shown:
        near = sorted((t for t in th if t["less"]), key=lambda t: t["p"])[:3]
        listed = "; ".join(f"{t['words']}, {t['k']} rounds in {t['up']} matches against {t['field']['k']} by the "
                           f"other teams" for t in near)
        out.append({"family": f"U:{d.side}:theirs", "n": len(th), "best_p": round(min(t["p"] for t in th), 4),
                    "words": f"Lineups and packages only they throw: {len(th)} compared with the other teams, none "
                             f"past chance over the {asked} utility questions of the side"
                             + (f" (the closest, each a count to watch for in a new demo: {listed})." if near else ".")})
    return out


def family(d: Data) -> dict:
    """The side's whole utility family, BH over all of it: {signature, package (cells), theirs (rows)}."""
    packs = packages(d)
    sig, pk, th = cells(d, lineup_signs(d)), cells(d, packs), theirs(d, packs)
    stats.qvalues(sig + pk + th)
    return {"signature": sig, "package": pk, "theirs": th, "packs": packs}


def summary(d: Data, fam: dict) -> dict:
    """The vocabulary in numbers (the result's `utility` block and the CLI's first lines)."""
    th = [t for t in fam["theirs"] if not t.get("package")]
    throws = [t for x in d.lineups for t in x.throws if t["who"] == "team"]
    return {"lineups": len(d.lineups), "rare": sum(rare(x, d) for x in d.lineups), "one_offs": d.loose,
            "noticed": {"k": sum(t["t_known"] is not None for t in throws), "n": len(throws)},
            "alone": {k: sum(c["p"] <= config.FINDINGS_CONFIRM_P for c in fam[k])
                      for k in ("signature", "package", "theirs")},
            "field_never": sum(t["field"]["k"] == 0 for t in th), "packages": len(fam["packs"]),
            "asked": {k: len(fam[k]) for k in ("signature", "package", "theirs")}}


def candidates(demos: list[Path], roster: set[str] | Path, side: str, name: str | None, facts: Frame | Path) -> dict:
    """result.py's record producer: the family's cards (none when nothing passes) and its "checked" lines."""
    if isinstance(roster, Path):
        roster = set(roster.read_text(encoding="utf-8").replace(",", "\n").split())
    frame = facts if isinstance(facts, Frame) else from_facts(f := load_facts(facts), map_of(f, demos))
    d = load([Path(x) for x in demos], set(roster), side, frame)
    fam = family(d)
    team = name or frame.team
    cards = [signature_card(c, d, team) for c in fam["signature"] + fam["package"]
             if c["q"] <= config.FINDINGS_READ_MAX_Q]
    cards += [c for c in (theirs_card(fam["theirs"], d, team),) if c]
    return {"cards": cards, "utility": summary(d, fam), "checked": checked(d, fam, {c["id"] for c in cards}, team)}


def _print(d: Data, fam: dict, top: int) -> None:
    s = summary(d, fam)
    print(f"{d.side}: {s['lineups']} lineups of the team ({s['rare']} rare, {s['field_never']} the field never "
          f"throws, {s['one_offs']} grenades in none; noticed {s['noticed']['k']} of {s['noticed']['n']} throws), "
          f"{s['packages']} packages; asked {s['asked']}, at p {config.FINDINGS_CONFIRM_P:g} alone {s['alone']}")
    for line in checked(d, fam, set(), "their team"):
        print(f"  checked: {line['words']}")
    for kind in ("signature", "package"):
        for c in sorted(fam[kind], key=lambda c: c["p"])[:top]:
            r, f, m = c["team"], c["field"], c["removal"]
            print(f"  {kind[:3]} {c['sign']['id']:<34} -> {c['yid']:<11} {r['k']:>2} of {r['n']:<2} | {r['k0']:>2} of "
                  f"{r['n0']:<3} p {c['p']:.4f} q {c['q']:.2f} matches {r['up']}/{r['matches']} lead "
                  f"{c['lead'] if c['lead'] is None else round(c['lead'], 1)} at {c['sign']['t']:.0f} s field "
                  f"{f['k']} of {f['n']} | {f['k0']} of {f['n0']}" + (f" removal p {m['p']:.3f}" if m else ""))
    for t in sorted(fam["theirs"], key=lambda t: t["p"])[:top]:
        print(f"  the {t['id']:<34} {t['k']:>2} of {t['n']} in {t['up']} matches, field {t['field']['k']} of "
              f"{t['field']['n']} p {t['p']:.4f} q {t['q']:.2f} {'theirs' if is_theirs(t) else ''} {t['thrower']}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.layer3_reads.findings.utility", description=__doc__.split("\n\n")[0])
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True)
    ap.add_argument("--facts", type=Path, required=True)
    ap.add_argument("--side", choices=("T", "CT"))
    ap.add_argument("--top", type=int, default=12, help="how many of each kind to print, the smallest p first")
    a = ap.parse_args(argv)
    f = load_facts(a.facts)
    frame = from_facts(f, map_of(f, a.demos))
    roster = set(a.roster.read_text(encoding="utf-8").replace(",", "\n").split())
    for side in ((a.side,) if a.side else ("T", "CT")):
        d = load(a.demos, roster, side, frame)
        _print(d, family(d), a.top)
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
