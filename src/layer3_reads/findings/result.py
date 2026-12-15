"""Indicators v2's result (designs/indicators_v2_design.md, sections 1 and 6): the candidate cards of every kind
(A situations, B reads and the map's laws, C habits, D the coach's ideas) through one gate, ranked, capped at
FINDINGS_PAGE_MAX a side, worded, and written as findings_<side>.json for the app's Findings tab.

The gate, in the design's order. Two things must hold before anything else: the effect (the team's rate at least
FINDINGS_MIN_GAIN from its otherwise rate in the card's direction; a habit: FINDINGS_MIN_ROUNDS times) and the luck
check at its family's threshold (a story's p at FINDINGS_STORY_P, a single situation's q at FINDINGS_GRID_Q, a read's
or a law's confirmation at FINDINGS_CONFIRM_P, the coach's idea at FINDINGS_HYPOTHESIS_P; a habit has none). Then the
four: decision (its Y has an action), time to act (a T-side read: the median T hit FINDINGS_USEFUL_LEAD_SEC or more
after the checkpoint), gain (the rate to expect, stats.shrink towards the map's rate, past FINDINGS_MIN_RATE or under
FINDINGS_MAX_RATE_NOT; a habit: FINDINGS_HABIT_MIN_SHARE of its chances or FINDINGS_HABIT_TEAM_SHARE of the team's),
reliable (FINDINGS_MIN_ROUNDS rounds, FINDINGS_MIN_ROUNDS_NAMED for the coach's idea; the direction held in
FINDINGS_MIN_MATCH_SHARE of the matches with X and in FINDINGS_MIN_MATCHES; a team-only read picked again without
each match). All four: Strong; one missing: Lead; more: not shown, counted.

The cards come as model.Card (WP1) from the producers in `PRODUCERS` (situations, habits, hypotheses), read into the
page's record by `from_model`, and from `RECORD_PRODUCERS` (reads.candidates: the reads and the map's laws, which need
the demos) already in that record: {id, kind, side, x: {id, words, absent} | None, y: {cls, value, player?, min?,
max?, sec?}, negated, named?, team_only?, words?, action?, k, n, k0, n0, field, own?, origin, when: {kind: read | pre
| habit, t, open?}, lead, p, q, family, family_n, matches, up, held, rounds: {both, x_only, y_only} of {key, t},
controls, members, versions, story, facts}.

    python -m src.layer3_reads.findings data/*.dem --roster r.txt --side T|CT --out dir [--facts facts.json]
"""
from __future__ import annotations

import argparse
import importlib
import json
import re
from datetime import datetime
from pathlib import Path

from src import config
from src.clock import clock
from src.layer3_reads.findings import habits, stats
from src.layer3_reads.findings.frame import CONTEXTS, from_facts, load_facts, map_of
from src.layer3_reads.findings.model import HABIT, KINDS, LEVELS, Card
from src.layer3_reads.indicators.words import FINDING_Y, finding_class, finding_sentence, finding_y

# the producers of model.Card: (module, function(frame, side) -> (cards, checked), the kinds it gives)
PRODUCERS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("src.layer3_reads.findings.situations", "situations", ("A",)),
    ("src.layer3_reads.findings.hypotheses", "hypotheses", ("D",)),
    ("src.layer3_reads.findings.habits", "habits", ("C",)),
)
# the producers of the page's record from the demos (WP3: the checkpoint signs need the indicators' occurrences):
# (module, function(demos, roster, side, name, facts) -> {cards, checked, laws, pool, map}, the kinds it gives)
RECORD_PRODUCERS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("src.layer3_reads.findings.reads", "candidates", ("B",)),
    ("src.layer3_reads.findings.utility", "candidates", ("U",)),
)
GATES = ("decision", "time", "gain", "reliable")
WHEN = {"before": "pre", "checkpoint": "read", "habit": "habit"}


# ── a WP1 card into the page's record ─────────────────────────────────────────────────────────────────────────────
def y_of(y: str) -> dict:
    """A situation's Y id (situations.behaviours) as the words' record."""
    if y.startswith("hit_"):
        return {"cls": "site", "value": y[-1]}
    if y in ("fast", "mid", "slow"):
        return {"cls": "pace", "value": y}
    for g, c, op in config.FINDINGS_CT_STACKS:
        if y == f"stack_{g}{c}":
            return {"cls": "defenders", "value": g, **({"min": c} if op == ">=" else {"max": c})}
    return {"cls": y, "value": ""}


def habit_y(card: dict) -> dict:
    """A habit's Y: habits.y_of's {cls, value, player?}, a grenade's kind split off its area ("smoke Middle"), a
    round play's buy off the play ("eco hit A")."""
    y = {"player": ""} | habits.y_of(Card(**card))
    if y["cls"] == "utility":
        y["nade"], _, y["value"] = y["value"].partition(" ")
    elif y["cls"] == "round_play":
        y["value"], _, y["play"] = y["value"].partition(" ")
    return y


def x_of(x: str) -> dict:
    """A situation's context id, or a hypothesis' `kind:value`, as {id, words}."""
    kind, _, v = x.partition(":")
    if kind == "ctx" or (not v and x in CONTEXTS):
        return {"id": x, "words": CONTEXTS[v or x], "absent": False}
    if kind in ("buy", "other_buy"):
        who = "they are" if kind == "buy" else "the other team is"
        return {"id": x, "words": f"{who} on {'an' if v == 'eco' else 'a'} {v} buy", "absent": False}
    return {"id": x, "words": x, "absent": False}


def _controls(raw: list[dict], words_first: bool = False) -> tuple[list[dict], list[str]]:
    """A cell's controls (situations.controls, habits'): the ones with counts against otherwise as rows ("on full
    buys only"), the producer's sentence for the rest (the order shuffle, the median hit, the sites), else a sentence
    of its numbers. `words_first` (a habit: its table is the player's own count) keeps every worded one a sentence."""
    rows, facts = [], []
    for c in raw:
        name = c.get("name", "")
        if words_first and c.get("words"):
            facts.append(c["words"])
        elif all(k in c for k in ("k", "n", "k0", "n0")):
            rows.append({"words": name, **{k: c[k] for k in ("k", "n", "k0", "n0", "p") if k in c}})
        elif c.get("words"):
            facts.append(c["words"])
        elif "kills" in c:
            facts.append(f"{name[:1].upper()}{name[1:]}: {c['kills']} kills and {c['deaths']} deaths.")
        elif "k" in c and "n" in c:
            facts.append(f"{name[:1].upper()}{name[1:]}: {c['k']} of {c['n']}.")
        elif c.get("counts"):
            facts.append(f"{name[:1].upper()}{name[1:]}: " + ", ".join(f"{k} {v}" for k, v in c["counts"].items()) + ".")
    return rows, facts


def _rounds(r: dict, t: float) -> dict:
    """Round keys (or {key, t}) with the moment the reviewer opens at: a habit's own (`at`), else `t`."""
    at = r.get("at") or {}
    return {k: [x if isinstance(x, dict) else {"key": x, "t": round(at.get(x, t), 1)} for x in r.get(k, [])]
            for k in ("both", "x_only", "y_only")}


def _habit(rec: dict, card: dict) -> dict:
    """A habit's own parts: its Y from the id, its share of the team's rounds with it, the moment it usually comes,
    the producer's words without the counts the card shows (and its clock as seconds in)."""
    at = sorted((card.get("rounds") or {}).get("at", {}).values())
    members = card.get("members") or []
    words = rec["words"] if members else rec["words"].split(": ")[0]     # a single habit's words end in its counts
    words = re.sub(r"by (\d+):(\d\d)", lambda m: f"by {int(m[1]) * 60 + int(m[2])} s in", words.rstrip("."))
    y = habit_y(card)
    own = (card.get("held") or {}).get("own")
    words = f"T{words[1:]}" if words.startswith("they ") else words
    return rec | {"y": y, "x": None, "own": own, "k0": None, "n0": None, "words": f"{words}.",
                  "action": card.get("action") or "", "members": [_habit_member(m) for m in members],
                  "when": {"kind": "habit", "t": at[len(at) // 2] if at else None}}


def _habit_member(m: dict) -> dict:
    """A merged habit card's line with its rounds for the reviewer (each at its own moment, else freeze end)."""
    named = m.get("player") and m["words"].startswith(m["player"])        # a player's name keeps its case
    return m | {"words": m["words"] if named else m["words"][:1].upper() + m["words"][1:],
                "rounds": _rounds(m["rounds"], 0.0)}


def _member(m: dict, t: float) -> dict:
    words = finding_y(y_of(m["y"]), m["direction"] < 0)[0]
    rows, facts = _controls(m.get("controls") or [])
    return {"id": m["id"], "words": f"When {CONTEXTS.get(m['x'], m['x'])}, they {words}", "k": m["k"], "n": m["n"],
            "k0": m["k0"], "n0": m["n0"], "field": m.get("field"), "p": m.get("p"), "order_p": m.get("order_p"),
            "matches": m.get("matches"), "up": m.get("up"), "controls": rows, "facts": facts,
            "rounds": _rounds(m["rounds"], t) if m.get("rounds") else None}


def from_model(card: dict, side: str) -> dict:
    """A model.Card's dict (WP1) in the page's record (module doc)."""
    when = WHEN.get(card.get("when"), "pre")
    t = card.get("checkpoint") or 0.0
    rows, facts = _controls(card.get("controls") or [], card["kind"] == "C")
    by = next((c.get("value") for c in card.get("controls") or [] if c.get("name") == "by"), None)
    words = (card.get("words") or "").removeprefix("Your hypothesis: ").removeprefix("From the grid: ") \
        if card["kind"] in ("C", "D") else ""
    rec = {k: card.get(k) for k in ("id", "kind", "k", "n", "k0", "n0", "field", "origin", "lead", "p", "q",
                                    "family_n", "matches", "up", "held", "expect")}
    rec |= {"side": side, "x": x_of(card["x"]), "y": y_of(card["y"]), "named": card["kind"] == "D" and by != "grid",
            "by": by,
            "negated": card["k"] * card["n0"] < card["k0"] * card["n"],
            "words": words[:1].upper() + words[1:] if card["kind"] == "D" else words,
            "family": card["kind"], "when": {"kind": when, "t": t}, "rounds": _rounds(card.get("rounds") or {}, t),
            "controls": rows, "facts": facts, "story": None, "members": [], "source": "producer"}
    if card["kind"] == "C":
        return _habit(rec, card)
    if by == "grid":        # seen in the data, then written down: not the coach's question asked in advance
        rec["cap"] = {"level": "Lead", "why": "a new demo: it was seen in the grid first, not asked in advance"}
    if card["x"].startswith("buy:"):    # their own buy shows when their weapons are first seen, not in freeze time
        rec["when"]["words"] = f"Once their {card['x'].partition(':')[2]} is seen: their weapons at the first sighting."
    if card.get("story"):
        sid = card["story"]
        rec["story"] = {"id": sid, "words": config.FINDINGS_STORIES[sid][1], "p": card["p"],
                        "size": len(card.get("members") or [])}
        lead = f"{card['kind']}:{card['x']}:{card['y']}"
        rec["members"] = [_member(m, t) for m in card.get("members") or [] if m["id"] != lead and m.get("agrees")]
        q = card.get("q")
        if q is None or q > config.FINDINGS_GRID_Q:      # alone it passes; over the grid it does not
            rec["cap"] = {"level": "Lead", "why": f"a new demo: it passes alone, but not over the "
                                                  f"{card.get('family_n') or 'many'} questions of its grid "
                                                  f"(written after the grid was seen)"}
    return rec


# ── the gate ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _rate(k: int | None, n: int | None) -> float | None:
    return k / n if k is not None and n else None


def expect(card: dict) -> float | None:
    """The rate to expect: the producer's, else stats.shrink of k of n towards the map's rate (a habit: the field's
    share from FINDINGS_PRIOR_FIELD_MIN rounds, else its own)."""
    if card.get("expect") is not None:
        return card["expect"]
    if not card.get("n"):
        return None
    if card.get("k0") is None:
        f = card.get("field") or {}
        p0 = f["k"] / f["n"] if (f.get("n") or 0) >= config.FINDINGS_PRIOR_FIELD_MIN else card["k"] / card["n"]
    else:
        p0 = stats.pool_rate(card, card.get("field"))
    return stats.shrink(card["k"], card["n"], p0)


def _gain(card: dict) -> float | None:
    """The points from the otherwise rate in the card's direction (a "they do not" card: how much lower)."""
    r, r0 = _rate(card["k"], card["n"]), _rate(card.get("k0"), card.get("n0"))
    if r is None or r0 is None:
        return None
    return r0 - r if card.get("negated") else r - r0


def lucky(card: dict) -> bool:
    """The luck check at its family's threshold (module doc)."""
    if card.get("story"):
        return card["story"]["p"] <= config.FINDINGS_STORY_P
    if card["kind"] == "A":
        return card.get("q") is not None and card["q"] <= config.FINDINGS_GRID_Q
    limit = config.FINDINGS_HYPOTHESIS_P if card["kind"] == "D" else config.FINDINGS_CONFIRM_P
    # a read counts only within the buy (reads.within_buy): else it may be the side's own buy in disguise
    in_buy = card.get("p_buy") is None or card["p_buy"] <= config.FINDINGS_CONFIRM_P
    # a count of the side's players must beat the removal model (reads.beyond_removal): else it is arithmetic
    m = card.get("p_removal")
    beyond = m is None or (m["p"] <= config.FINDINGS_CONFIRM_P and m["share"] < config.FINDINGS_REMOVAL_MAX_SHARE)
    return card.get("p") is not None and card["p"] <= limit and in_buy and beyond


def _held_up(card: dict) -> bool:
    m, up = card.get("matches") or 0, card.get("up") or 0
    return up >= config.FINDINGS_MIN_MATCHES and up >= config.FINDINGS_MIN_MATCH_SHARE * m - 1e-9


def _habit_gates(card: dict) -> dict[str, bool]:
    """A habit's gates (habits.py's): rounds, a rate to plan on and his; a merged card's every line at a rate to plan
    on in enough matches."""
    rows = card.get("members") or [card]
    rate = min(_rate(r["k"], r["n"]) or 0.0 for r in rows)
    own = card.get("own") or {}
    his = card.get("members") or (_rate(card["k"], card["n"]) or 0.0) >= config.FINDINGS_HABIT_MIN_SHARE \
        or (_rate(own.get("k"), own.get("n")) or 0.0) >= config.FINDINGS_HABIT_TEAM_SHARE
    return {"effect": min(r["k"] for r in rows) >= config.FINDINGS_MIN_ROUNDS, "luck": True,
            "decision": finding_class(card["y"]) in FINDING_Y, "time": True,
            "gain": rate >= config.FINDINGS_HABIT_MIN_RATE - 1e-9 and bool(his),
            "reliable": min(r.get("up") or 0 for r in rows) >= config.FINDINGS_MIN_MATCHES}


def gates(card: dict) -> dict[str, bool]:
    """Section 1's gates of one candidate (module doc); a producer that works its own out (the utility family: its
    luck check is over its whole family) hands them over as `own_gates`."""
    if card.get("own_gates"):
        return card["own_gates"]
    if card["kind"] == "C":
        return _habit_gates(card)
    gain, e = _gain(card), expect(card)
    read_t = card["kind"] == "B" and card["side"] == "T"
    lead = card.get("lead") if card.get("lead") is not None else card["y"].get("sec")
    min_n = config.FINDINGS_MIN_ROUNDS_NAMED if card.get("named") else config.FINDINGS_MIN_ROUNDS
    picked = not card.get("team_only") or (card.get("held") or {}).get("k") is not None
    return {"effect": gain is not None and gain >= config.FINDINGS_MIN_GAIN - 1e-9, "luck": lucky(card),
            "decision": finding_class(card["y"]) in FINDING_Y or card["y"]["cls"] == "defenders",
            "time": not read_t or (lead is not None and lead >= config.FINDINGS_USEFUL_LEAD_SEC),
            "gain": e is not None and (e <= config.FINDINGS_MAX_RATE_NOT if card.get("negated")
                                       else e >= config.FINDINGS_MIN_RATE),
            "reliable": card["n"] >= min_n and _held_up(card) and picked}


def level(g: dict[str, bool]) -> str | None:
    """Strong when every gate holds, Lead when the effect and the luck hold and one of the four does not, else None."""
    if not (g["effect"] and g["luck"]):
        return None
    missing = sum(not g[k] for k in GATES)
    return LEVELS[missing] if missing < len(LEVELS) else None


def score(card: dict) -> float:
    """The ranking inside a level and kind: stats.score (trust.py's careful low estimate as a share of the possible
    gain) against the team's OTHERWISE rate, in the card's direction. Not against the shrunk prior: for a law the
    team follows, the map's rate with the sign is the team's own, and every such card would score 0. A card without
    an otherwise rate (a habit): how often a reader meets it (its share of the rounds, as habits.py ranks it)."""
    k, n, k0, n0 = card["k"], card["n"], card.get("k0"), card.get("n0")
    if not n:
        return 0.0
    if card["kind"] == "C" or not n0:
        return round(k / n, 4)
    base = k0 / n0
    if card.get("negated"):
        k, base = n - k, 1.0 - base
    return round(stats.score(k, n, min(max(base, 1e-3), 1 - 1e-3)), 4)


def finish(card: dict, team: str) -> dict:
    """A card for the page: its gates, level, sentence and action, the rate to expect, the clock of its moment."""
    g = gates(card)
    lvl, cap = level(g), card.get("cap")
    if lvl and cap and LEVELS.index(lvl) < LEVELS.index(cap["level"]):    # a card asked after the fact: a Lead at most
        lvl = cap["level"]
    if card["kind"] == "C" and lvl == LEVELS[0]:     # a habit is a count, not a test: never "Strong"
        lvl = HABIT
    phrase, action = finding_y(card["y"], card.get("negated", False))
    e = expect(card)
    w = dict(card.get("when") or {})
    if w.get("t"):
        w["clock"] = clock(w["t"])
    return {**card, "gates": g, "level": lvl, "needs": cap["why"] if cap and lvl == cap["level"] else None,
            "words": finding_sentence(card, team),
            "action": card.get("action") or action, "phrase": phrase, "counted": finding_y(card["y"])[0],
            "expect": None if e is None else round(e, 3), "score": score(card), "when": w}


def _order(card: dict) -> tuple:
    """By usefulness: the findings (Strong and Habit) before the Leads; then the Y class in FINDINGS_USEFUL_ORDER
    (what changes the reader's plan most directly first: a named player's early push, who stands where, the
    defenders per site, ...); then the kinds' order and the score."""
    lead = card["level"] == LEVELS[1]
    order = config.FINDINGS_USEFUL_ORDER
    cls = card["y"]["cls"]
    kind = KINDS.index(card["kind"]) if card["kind"] in KINDS else len(KINDS)
    return lead, order.index(cls) if cls in order else len(order), kind, -card["score"]


def build(found: dict, side: str, meta: dict) -> dict:
    """findings_<side>.json from the candidates `found` {cards, checked, laws} (section 6's JSON)."""
    cards = [finish(c, meta["team"]) for c in found.get("cards", []) if c["side"] == side]
    shown = sorted((c for c in cards if c["level"]), key=_order)
    failed, over = [c for c in cards if not c["level"]], shown[config.FINDINGS_PAGE_MAX:]
    hidden = failed + over
    shown = shown[:config.FINDINGS_PAGE_MAX]
    by_kind: dict[str, int] = {}
    for c in hidden:
        by_kind[c["kind"]] = by_kind.get(c["kind"], 0) + 1
    findings = sum(c["level"] != LEVELS[1] for c in shown)
    return {"side": side, "team": meta["team"], "map": meta.get("map"),
            "built": datetime.now().isoformat(timespec="seconds"),
            "config": {k: getattr(config, k) for k in dir(config) if k.startswith("FINDINGS_")},
            "demos": meta.get("demos", []), "matches": len(meta.get("demos", [])), "pool": meta.get("pool") or {}, "utility": meta.get("utility") or {},
            "sources": meta.get("sources", {}), "cards": shown, "checked": found.get("checked", []),
            "counts": {"findings": findings, "leads": len(shown) - findings},
            "hidden": {"n": len(hidden), "failed": len(failed), "over_limit": len(over), "limit": config.FINDINGS_PAGE_MAX,
                       "by_kind": by_kind, "ids": [c["id"] for c in hidden]},
            "laws": found.get("laws", [])}


# ── where the candidates come from ───────────────────────────────────────────────────────────────────────────────
def _import(module: str):
    try:
        return importlib.import_module(module)
    except ModuleNotFoundError:
        return None


def _produce(demos: list[Path], roster: Path, name: str | None, facts: Path, side: str, found: dict,
             sources: dict, meta: dict) -> None:
    """Every producer's candidates and "checked" lines into `found`; the kinds each gave into `sources`; the pool and
    the map from the reads. The frame holds only the demos' map: the facts store holds every map of the team."""
    f = load_facts(facts)
    frame = from_facts(f, map_of(f, demos))
    for module, fn, kinds in PRODUCERS:
        if (mod := _import(module)) is None:
            continue
        cards, checked = getattr(mod, fn)(frame, side)
        found["cards"] += [from_model(c.to_dict(), side) for c in cards]
        found["checked"] += [c.to_dict() for c in checked]
        sources.update({k: module.rsplit(".", 1)[-1] for k in kinds})
    for module, fn, kinds in RECORD_PRODUCERS:
        if (mod := _import(module)) is None:
            continue
        part = getattr(mod, fn)(demos, roster, side, name, frame)
        found["cards"] += [c | {"members": [_read_member(m) for m in c.get("members") or []]} for c in part["cards"]]
        found["checked"] += part.get("checked", [])
        found["laws"] += part.get("laws", [])
        meta.update({k: part[k] for k in ("pool", "map", "utility") if part.get(k)})
        sources.update({k: module.rsplit(".", 1)[-1] for k in kinds})


def _read_member(m: dict) -> dict:
    """A read's other law of the same root, in words ("15 s in, if ..., three or more of them are on B")."""
    if m.get("words"):
        return m
    return m | {"words": f"By {int(m['t'])} s in, if {m['x']}, {finding_y(m['y'], m.get('negated', False))[0]}"}


def candidates(demos: list[Path], roster: Path, side: str, name: str | None, facts: Path | None) -> tuple[dict, dict]:
    """The candidates of every producer and the result's meta; none without the team's facts store."""
    found: dict = {"cards": [], "checked": [], "laws": []}
    sources: dict[str, str] = {}
    meta = {"team": name or "", "demos": sorted(Path(d).stem for d in demos), "sources": sources}
    if facts and facts.exists():
        _produce(demos, roster, name, facts, side, found, sources, meta)
    return found, meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.layer3_reads.findings", description=__doc__.split("\n\n")[0])
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True, help="the team's steamids, comma or newline separated")
    ap.add_argument("--side", choices=("T", "CT"), required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--name", help="the team's name in the result")
    ap.add_argument("--facts", type=Path, help="the team's facts store (results/general/facts.json): the producers' input")
    a = ap.parse_args(argv)
    found, meta = candidates(a.demos, a.roster, a.side, a.name, a.facts)
    result = build(found, a.side, meta)
    a.out.mkdir(parents=True, exist_ok=True)
    path = a.out / f"findings_{a.side}.json"
    path.write_text(json.dumps(result, indent=1, default=float), encoding="utf-8")
    for c in result["cards"]:
        print(f"{c['level']:6} {c['kind']} {c['k']:>3} of {c['n']:<3} {c['words']}")
    print(f"{len(result['cards'])} cards, {result['hidden']['n']} not shown; kinds from {meta['sources']} -> {path}")
    return 0
