"""Kind D, the coach's hypotheses (designs/indicators_v2_design.md, sections 2 and 5): each tested ALONE, in its
stated direction, at its own p (the luck check exact within matches, one-sided: a hypothesis has a direction; the
order shuffle too when its context reads the round order), never corrected, shown first. Read from two files:

- the indicator search's `indicators/hypotheses.json` as it is ({side, level, x: an indicator key, y: the start of a
  plan's name}), translated: the plan "A stack" / "B stack" becomes the site hit (v2 asks the site, not the
  formation family: the T families ARE the hit, review cause 1), the key through `OLD_X`; a key v2 cannot read yet
  is a "checked" line saying so;
- `findings/hypotheses.json` (v2: {side, x, y, direction (+1 more often / -1 less often), by, words}), x one of
  `ctx:<context id>`, `buy:<class>`, `other_buy:<class>`, `prev_eco:yes`; y a situation Y (situations.behaviours).
  `by` says whose question it is: "coach" / "founder" (asked before looking), or "grid" (seen in the data first, then
  written down: result.py shows it as a Lead at most, "from the grid", until a new demo tests it).

A hypothesis with fewer than FINDINGS_MIN_ROUNDS_NAMED rounds is only a "checked" line; one not borne out at
FINDINGS_HYPOTHESIS_P is a card (the result's gate decides) and a "checked" line, so the coach sees the answer to his
question either way.

`hypotheses(frame, side)` -> (cards, checked); `python -m src.layer3_reads.findings.hypotheses <facts.json>`."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from src import config
from src.layer3_reads.findings import stats
from src.layer3_reads.findings.frame import CONTEXTS, SEQUENCE, Frame
from src.layer3_reads.findings.model import KIND_HYPOTHESIS, Card, Checked
from src.layer3_reads.findings.situations import action, behaviour_words, behaviours, order_p

OLD = Path(__file__).parents[1] / "indicators" / "hypotheses.json"
NEW = Path(__file__).with_name("hypotheses.json")
OLD_Y = {"A stack": ("hit_A", 1), "B stack": ("hit_B", 1)}        # the plan's name -> the site hit
OLD_X = {"prev_eco:yes": "prev_eco:yes"}


def load(side: str) -> tuple[list[dict], list[Checked]]:
    """The side's hypotheses in v2's form, and a line for each old one v2 cannot read."""
    out, skipped = [], []
    for h in json.loads(OLD.read_text(encoding="utf-8")):
        if h.get("side", side) != side:
            continue
        y = OLD_Y.get(h["y"])
        if y is None or h["x"] not in OLD_X:
            skipped.append(Checked(family=f"D:{side}:{h['x']}", n=0,
                                   words=f"Your hypothesis \"{h['x']} -> {h['y']}\" cannot be asked of v2's "
                                         "plays yet."))
            continue
        out.append({"side": side, "x": OLD_X[h["x"]], "y": y[0], "direction": y[1], "by": "coach",
                    "words": f"after losing to an eco, they go {h['y'][0]}", "old": h})
    out += [h for h in json.loads(NEW.read_text(encoding="utf-8")) if h.get("side", side) == side]
    return out, skipped


def _other_prev_buy(d: pd.DataFrame, rounds: pd.DataFrame) -> np.ndarray:
    """The OTHER team's buy in its previous round of the same half, per row of `d` (team or field)."""
    col = "opp_prev_buy" if d["who"].iloc[0] == "team" else "prev_buy"
    return d["key"].map(rounds.set_index("key")[col]).to_numpy(object)


def x_of(d: pd.DataFrame, x: str, rounds: pd.DataFrame) -> np.ndarray:
    """A hypothesis's X over the frame's rows (module doc)."""
    kind, _, v = x.partition(":")
    if kind == "ctx":
        return d[f"ctx_{v}"].to_numpy(bool)
    if kind in ("buy", "other_buy"):
        return (d[kind] == v).to_numpy()
    if kind == "prev_eco":
        lost = d["prev_won"].map(lambda w: w is False).to_numpy(bool)
        return lost & (_other_prev_buy(d, rounds) == "eco")
    raise ValueError(f"unknown hypothesis sign {x}")


def x_words(x: str) -> str:
    kind, _, v = x.partition(":")
    if kind == "ctx":
        return CONTEXTS[v]
    if kind == "buy":
        return f"they are on {'an' if v == 'eco' else 'a'} {v} buy"
    if kind == "other_buy":
        return f"the other team is on {'an' if v == 'eco' else 'a'} {v} buy"
    return "they lost the round before to an eco"


def _controls(d: pd.DataFrame, x: np.ndarray, side: str) -> list[dict]:
    """What the rounds with X were: the sites, the hit times, the fast hits by site."""
    if side != "T":
        return []
    fast = d["fast"].to_numpy(bool) & x
    return [{"name": "their sites", "counts": {str(k): int(v) for k, v in
                                               d["hit_site"][x].fillna("none").value_counts().items()}},
            {"name": "median hit time", "with": _median(d["hit_t"][x]), "otherwise": _median(d["hit_t"][~x])},
            {"name": f"a hit by {config.FINDINGS_FAST_HIT_SEC:g} s, by site",
             "counts": {str(k): int(v) for k, v in d["hit_site"][fast].fillna("none").value_counts().items()}}]


def _median(s: pd.Series) -> float | None:
    s = s.dropna()
    return float(s.median()) if len(s) else None


def test(h: dict, team: pd.DataFrame, field: pd.DataFrame, rounds: pd.DataFrame, side: str) -> Card:
    """One hypothesis, alone: its row one-sided in its direction, the field's same cell."""
    alt = "greater" if h["direction"] > 0 else "less"
    xt, xf = x_of(team, h["x"], rounds), x_of(field, h["x"], rounds)
    yt, yf = behaviours(team, side)[h["y"]], behaviours(field, side)[h["y"]]
    r = stats.row(team, xt, yt, alternative=alt)
    f = stats.row(field, xf, yf, alternative=alt)
    v = stats.versus(r, f)
    words = h.get("words") or f"When {x_words(h['x'])}, {behaviour_words(h['y'])}"
    said = "From the grid" if h.get("by") == "grid" else "Your hypothesis"
    card = Card.from_row(f"D:{h['x']}:{h['y']}", KIND_HYPOTHESIS, x=h["x"], y=h["y"], r=r, v=v, when="before",
                         words=f"{said}: {words[:1].lower()}{words[1:]}.",
                         action=action(h["y"], h["direction"]))
    card.q, card.family_n = r["p"], 1
    card.rounds = stats.rounds(team, xt, yt)
    card.controls = [{"name": "two-sided p", "p": stats.row(team, xt, yt)["p"]},
                     {"name": "by", "value": h.get("by", "coach")}, *_controls(team, xt, side)]
    kind, _, ctx = h["x"].partition(":")
    if kind == "ctx" and ctx in SEQUENCE:
        op = order_p(team, side, [(ctx, h["y"], h["direction"])])[0]
        card.controls.append({"name": "the order shuffle", "p": op})
    return card


def hypotheses(frame: Frame, side: str) -> tuple[list[Card], list[Checked]]:
    """The side's hypotheses as cards (each, shown or not, is the coach's answer) and the "checked" lines of those
    too thin or not borne out (module doc)."""
    team, field = frame(side)
    hs, checked = load(side)
    cards = []
    for h in hs:
        card = test(h, team, field, frame.rounds, side)
        thin = card.n < config.FINDINGS_MIN_ROUNDS_NAMED
        if not thin:
            cards.append(card)
        if thin or card.p > config.FINDINGS_HYPOTHESIS_P:
            why = (f"only {card.n} round{'s' if card.n != 1 else ''} to judge it by" if thin
                   else "not borne out (could be chance)")
            checked.append(Checked(family=card.id, n=1, best_p=round(card.p, 4),
                                   words=f"{card.words} {card.k} of {card.n} rounds, otherwise {card.k0} of "
                                         f"{card.n0}: {why}."))
    return cards, checked


def _print(frame: Frame) -> None:
    for side in ("T", "CT"):
        cards, chk = hypotheses(frame, side)
        for c in cards:
            print(f"[{c.id}] {c.words} {c.k} of {c.n} against {c.k0} of {c.n0}; p {c.p:.4f}; {c.up} of {c.matches} "
                  f"matches; field {c.field}; origin {c.origin}; expect {c.expect:.0%}; held {c.held}")
            for ctl in c.controls:
                print("    ", ctl)
        for line in chk:
            print(f"  checked: {line.words} (p {line.best_p})")


if __name__ == "__main__":
    import sys

    from src.layer3_reads.findings.frame import from_facts
    _print(from_facts(sys.argv[1]))
