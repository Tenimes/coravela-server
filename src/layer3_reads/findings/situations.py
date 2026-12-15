"""Kind A, situations (designs/indicators_v2_design.md, sections 2.A and 5): "when the score says S, they do Y", known
before the round. A fixed grid, the contexts of FINDINGS_CONTEXTS against the side's decisions (`behaviours`), every
cell a 2 x 2 row of stats.py (the luck check exact within matches, two-sided; the matches in the direction; the
pooled left-out count; the field's same cell and the origin).

- **Stories** (FINDINGS_STORIES): declared groups of cells that make one statement ("momentum sets their pace"). A
  story's p is its smallest member's in the declared direction times its members (stats.story_p); a card at
  FINDINGS_STORY_P, else its families are "checked" lines; its q comes from BH over the stories and the single cells
  outside them together, and a story whose q is over FINDINGS_GRID_Q is a Lead that needs a new demo (result.py):
  the stories were written after the prototype had seen the grid, so their own p alone cannot make them Strong. Each member also gets the order shuffle when its
  context reads the round order (frame.SEQUENCE): the rounds shuffled within each half, the contexts read again from
  the new order, every round keeping its own Y (one-sided, in the member's direction). The named control "on full
  buys only" (and "against the other side's full buys only"), the pace threshold's check (FINDINGS_MID_HIT_SEC), the order shuffle and what the rounds were (median
  hit time, the fast hits' sites, the plan changes' classes) ride along as `controls`, per member.
- **Single cells** outside the stories are cards only at q FINDINGS_GRID_Q over the grid.
- **Checked, and not there**: per family of Ys (the site, the pace, a plan change; on CT the numbers per group), the
  cells asked and the smallest p, when the family gave no card.

`situations(frame, side)` -> (cards, checked); `python -m src.layer3_reads.findings.situations <facts.json>` prints
both sides."""
from __future__ import annotations

import numpy as np
import pandas as pd

from src import config
from src.layer3_reads.findings import stats
from src.layer3_reads.findings.frame import CONTEXTS, SEQUENCE, Frame, sequence
from src.layer3_reads.findings.model import KIND_SITUATION, Card, Checked

# Y id -> its family on the "checked" lines
T_FAMILY = {"hit_A": "site", "hit_B": "site", "fast": "pace", "mid": "pace", "slow": "pace", "plan_change": "change"}
FAMILY_WORDS = {
    "site": "Their site from the score, the buy or the round before",
    "pace": "Their pace from the score, the buy or the round before",
    "change": "A plan change mid-round from the score, the buy or the round before",
    "numbers": "Their numbers per site from the score, the buy or the round before",
}
GROUP_WORDS = {"A": "on A", "B": "on B", "Mid": "in Mid"}


def stack_id(group: str, count: int, op: str) -> str:
    return f"stack_{group}{count}"


def behaviour_words(y: str) -> str:
    """The decision in a few words (the card's sentence; WP4's words.py may replace it)."""
    fixed = {"hit_A": "they hit A", "hit_B": "they hit B", "plan_change": "they change plan mid-round",
             "fast": f"they hit by 0:{config.FINDINGS_FAST_HIT_SEC:02.0f}",
             "mid": f"they hit by 0:{config.FINDINGS_MID_HIT_SEC:02.0f}",
             "slow": f"they do not hit before {config.FINDINGS_SLOW_HIT_SEC / 60:.0f}:00"}
    if y in fixed:
        return fixed[y]
    for g, c, op in config.FINDINGS_CT_STACKS:
        if stack_id(g, c, op) == y:
            return f"{c} or {'more' if op == '>=' else 'fewer'} of them stand {GROUP_WORDS[g]}"
    return y


def behaviours(d: pd.DataFrame, side: str) -> dict[str, np.ndarray]:
    """The side's decisions as boolean columns over the frame's rows (section 3)."""
    out = {"plan_change": d["plan_change"].notna().to_numpy()}
    if side == "T":
        hit_t = d["hit_t"].to_numpy(float)
        out |= {"hit_A": (d["hit_site"] == "A").to_numpy(), "hit_B": (d["hit_site"] == "B").to_numpy(),
                "fast": d["fast"].to_numpy(bool), "mid": hit_t <= config.FINDINGS_MID_HIT_SEC,
                "slow": d["slow"].to_numpy(bool)}
        return out
    for g, c, op in config.FINDINGS_CT_STACKS:
        n = d[f"n_{g}"].to_numpy(float)
        out[stack_id(g, c, op)] = (n >= c) if op == ">=" else (n <= c)
    return out


def family(y: str) -> str:
    return T_FAMILY.get(y, "change" if y == "plan_change" else "numbers")


def _cell(team: pd.DataFrame, field: pd.DataFrame, yt: np.ndarray, yf: np.ndarray, c: str, y: str) -> dict | None:
    x = team[f"ctx_{c}"].to_numpy(bool)
    if min(x.sum(), (~x).sum()) < config.FINDINGS_GRID_MIN_ROUNDS:
        return None
    r = stats.row(team, x, yt)
    f = stats.row(field, f"ctx_{c}", yf)
    return {"id": f"A:{c}:{y}", "ctx": c, "y": y, "row": r, "field_row": f, "v": stats.versus(r, f)}


def grid(team: pd.DataFrame, field: pd.DataFrame, side: str) -> list[dict]:
    """Every cell asked: the contexts x the side's Ys, with the team's row, the field's and their comparison."""
    bt, bf = behaviours(team, side), behaviours(field, side)
    cells = []
    for c in config.FINDINGS_CONTEXTS:
        for y in bt:
            cell = _cell(team, field, bt[y], bf[y], c, y)
            if cell:
                cells.append(cell)
    return cells


def order_p(team: pd.DataFrame, side: str, members: list[tuple[str, str, int]]) -> list[float | None]:
    """The order shuffle of each member whose context reads the round order (module doc): one-sided, the share of
    shuffles whose rate with the context is at least as far in the member's direction as the real one."""
    ys = behaviours(team, side)
    todo = [i for i, (c, _, _) in enumerate(members) if c in SEQUENCE]
    if not todo:
        return [None] * len(members)
    d = team.copy()
    for y in {members[i][1] for i in todo}:
        d[f"_y_{y}"] = ys[y]

    def rates(s: pd.DataFrame) -> list[float]:
        out = []
        for i in todo:
            c, y, _ = members[i]
            x = s[f"ctx_{c}"].to_numpy(bool)
            out.append(s[f"_y_{y}"].to_numpy(bool)[x].mean() if x.any() else np.nan)
        return out

    real = rates(d)
    groups = list(d.groupby(["match", "half"], sort=False).indices.values())
    rng = np.random.default_rng(config.FINDINGS_ORDER_SEED)
    runs = int(config.FINDINGS_ORDER_RUNS)
    hits = np.zeros(len(todo))
    for _ in range(runs):
        perm = np.concatenate([g[rng.permutation(len(g))] for g in groups])
        got = rates(sequence(d.iloc[perm].reset_index(drop=True)))
        for j, i in enumerate(todo):
            hits[j] += (members[i][2] * (got[j] - real[j]) >= 0) if not np.isnan(got[j]) else 0
    out: list[float | None] = [None] * len(members)
    for j, i in enumerate(todo):
        out[i] = float((hits[j] + 1) / (runs + 1))
    return out


def _member(cell: dict, direction: int, op: float | None, team: pd.DataFrame, side: str) -> dict:
    r, v = cell["row"], cell["v"]
    return {"id": cell["id"], "x": cell["ctx"], "y": cell["y"], "direction": direction,
            "agrees": bool(np.sign(r["gain"]) == direction), "k": r["k"], "n": r["n"], "k0": r["k0"], "n0": r["n0"],
            "p": r["p"], "order_p": op, "matches": r["matches"], "up": r["up"], "held": r["held"],
            "field": v["field"], "p_cell": v["p_cell"], "origin": v["origin"], "expect": v["expect"],
            "words": f"when {CONTEXTS[cell['ctx']]}, {behaviour_words(cell['y'])} "
                     f"{'more' if direction > 0 else 'less'} often",
            "rounds": stats.rounds(team, f"ctx_{cell['ctx']}", behaviours(team, side)[cell["y"]]),
            "controls": controls(team, side, cell["ctx"], cell["y"], op)}


def controls(team: pd.DataFrame, side: str, c: str, y: str, op: float | None = None) -> list[dict]:
    """A cell's named controls (a row: k of n against k0 of n0, p) and what its rounds were (a sentence)."""
    out = [_full_buys(team, side, c, y), _full_buys(team, side, c, y, "other_buy"), *_describe(team, side, c, y)]
    if op is not None:
        out.append({"name": "the order shuffle", "p": op,
                    "words": f"With the rounds of each half shuffled {config.FINDINGS_ORDER_RUNS:,} times, as "
                             f"strong in {op:.1%} of the shuffles."})
    return out


def _full_buys(team: pd.DataFrame, side: str, c: str, y: str, col: str = "buy") -> dict:
    """A named control: the cell on the team's full buys only (so it is not their ecos), or with `col` "other_buy"
    against the other team's full buys only (so it is not the other side's ecos: a streak is often won against them)."""
    full = team[team[col] == "full"]
    r = stats.row(full, f"ctx_{c}", behaviours(full, side)[y])
    other = "CT" if side == "T" else "T"
    name = "on full buys only" if col == "buy" else f"against full {other} buys only"
    return {"name": name, "k": r["k"], "n": r["n"], "k0": r["k0"], "n0": r["n0"], "p": r["p"]}


def _describe(team: pd.DataFrame, side: str, c: str, y: str) -> list[dict]:
    """What the rounds of a pace / plan-change cell were: the hit times, the sites, the plan changes' classes."""
    x = team[f"ctx_{c}"].to_numpy(bool)
    out = []
    if side == "T" and y in ("fast", "mid", "slow"):
        a, b = _median(team["hit_t"][x]), _median(team["hit_t"][~x])
        out.append({"name": "median hit time", "with": a, "otherwise": b,
                    "words": f"Their median hit {a:g} s in, otherwise {b:g} s." if a and b else ""})
        sites = _counts(team["hit_site"][x & behaviours(team, side)[y]])
        out.append({"name": "their sites", "counts": sites,
                    "words": "Those rounds by site: " + ", ".join(f"{k} {v}" for k, v in sites.items()) + "."})
        if y == "fast":
            out.append(_threshold(team, side, c))
    if y == "plan_change":
        cls = _counts(team["plan_change"][x].dropna())
        out.append({"name": "the plan changes' classes", "counts": cls,
                    "words": "The plan changes: " + ", ".join(f"{k} {v}" for k, v in cls.items()) + "."})
    return out


def _threshold(team: pd.DataFrame, side: str, c: str) -> dict:
    """The pace threshold's check: the same context against a hit by FINDINGS_MID_HIT_SEC."""
    r = stats.row(team, f"ctx_{c}", behaviours(team, side)["mid"])
    return {"name": f"a hit by {config.FINDINGS_MID_HIT_SEC:g} s instead", "k": r["k"], "n": r["n"],
            "k0": r["k0"], "n0": r["n0"], "p": r["p"]}


def _median(s: pd.Series) -> float | None:
    s = s.dropna()
    return float(s.median()) if len(s) else None


def _counts(s: pd.Series) -> dict:
    return {str(k): int(v) for k, v in s.fillna("none").value_counts().items()}


def _story_card(sid: str, members: list[dict], cells: dict[str, dict], team: pd.DataFrame, side: str) -> Card:
    """One card for a declared story: its headline the smallest-p member in the declared direction; every member
    (the headline too) in `members` with its rows, rounds and controls."""
    words = config.FINDINGS_STORIES[sid][1]
    agree = [m for m in members if m["agrees"]]
    lead = min(agree or members, key=lambda m: m["p"])
    cell = cells[lead["id"]]
    card = Card.from_row(f"A:story:{sid}", KIND_SITUATION, x=lead["x"], y=lead["y"], r=cell["row"], v=cell["v"],
                         story=sid, members=members, when="before",
                         words=f"Before the round: {words}.", action=action(lead["y"], lead["direction"]))
    card.p = stats.story_p([m["p"] for m in agree]) if agree else 1.0
    card.rounds = lead["rounds"]
    card.controls = lead["controls"]
    return card


def action(y: str, direction: int) -> str:
    """The reader's move for the Y class (section 3; WP4's words.py may replace it)."""
    if y in ("fast", "mid"):
        return ("hold angles, no early pushes, utility ready by 0:15" if direction > 0
                else "push for information early and keep the utility for after 1:00")
    if y == "slow":
        return "push for information, keep utility for after 1:00" if direction > 0 else "expect contact early"
    if y == "plan_change":
        return "do not over-rotate on the first contact"
    if y.startswith("hit_"):
        return f"stack or rotate early to {y[-1]}" if direction > 0 else f"{y[-1]} can be played lighter"
    return "hit the other site" if direction > 0 else "expect the site to be held normally"


def _cell_card(cell: dict, team: pd.DataFrame, side: str) -> Card:
    r = cell["row"]
    d = 1 if r["gain"] >= 0 else -1
    card = Card.from_row(cell["id"], KIND_SITUATION, x=cell["ctx"], y=cell["y"], r=r, v=cell["v"], when="before",
                         words=f"When {CONTEXTS[cell['ctx']]}, {behaviour_words(cell['y'])}"
                               f"{'' if d > 0 else ' less often'}.", action=action(cell["y"], d))
    card.rounds = stats.rounds(team, f"ctx_{cell['ctx']}", behaviours(team, side)[cell["y"]])
    card.controls = controls(team, side, cell["ctx"], cell["y"], order_p(team, side, [(cell["ctx"], cell["y"], d)])[0])
    return card


def _stories(side: str) -> dict[str, tuple]:
    return {sid: s for sid, s in config.FINDINGS_STORIES.items() if s[0] == side}


def situations(frame: Frame, side: str) -> tuple[list[Card], list[Checked]]:
    """The side's situation cards (stories first) and the "checked, and not there" lines (module doc)."""
    team, field = frame(side)
    cells = grid(team, field, side)
    by_id = {c["id"]: c for c in cells}
    for c in cells:
        c["p"] = c["row"]["p"]
    stats.qvalues(cells)
    cards, story_cells, failed = [], set(), []
    for sid, (_, _, decl) in _stories(side).items():
        decl = [m for m in decl if f"A:{m[0]}:{m[1]}" in by_id]
        if not decl:
            continue
        ops = order_p(team, side, list(decl))
        members = [_member(by_id[f"A:{c}:{y}"], d, op, team, side) for (c, y, d), op in zip(decl, ops)]
        card = _story_card(sid, members, by_id, team, side)
        if card.p <= config.FINDINGS_STORY_P:       # a story the data does not bear out is a "checked" line
            cards.append(card)
            story_cells |= {m["id"] for m in members}
        else:
            failed.append(Checked(family=f"A:story:{sid}", n=len(members), best_p=round(card.p, 4),
                                  words=f"The story \"{config.FINDINGS_STORIES[sid][1]}\": {len(members)} questions, "
                                        f"not borne out."))
    # q: BH over the stories and the single cells outside them together (section 5)
    family_ = [{"p": c.p, "card": c} for c in cards] + [{"p": c["p"], "cell": c} for c in cells
                                                         if c["id"] not in story_cells]
    stats.qvalues(family_)
    for f in family_:
        if "card" in f:
            f["card"].q, f["card"].family_n = f["q"], f["family_n"]
    singles = [c for c in cells if c["id"] not in story_cells and c["q"] <= config.FINDINGS_GRID_Q]
    for c in singles:
        card = _cell_card(c, team, side)
        card.q, card.family_n = c["q"], c["family_n"]
        cards.append(card)
    return cards, failed + checked(cells, side, story_cells, {c["id"] for c in singles}, _story_shown(cards))


def _story_shown(cards: list[Card]) -> set[str]:
    """The Y families a story card speaks for (its agreeing members)."""
    return {family(m["y"]) for c in cards if c.story for m in c.members if m["agrees"]}


def checked(cells: list[dict], side: str, story_cells: set[str], single_ids: set[str],
            covered: set[str]) -> list[Checked]:
    """One line per family of Ys with no card: the cells asked and the smallest p."""
    out = []
    fams: dict[str, list[dict]] = {}
    for c in cells:
        fams.setdefault(family(c["y"]), []).append(c)
    for fam, cs in fams.items():
        if fam in covered or any(c["id"] in single_ids for c in cs):
            continue
        best = min(cs, key=lambda c: c["p"])
        words = (f"{FAMILY_WORDS[fam]}: {len(cs)} questions, nothing past chance (the closest: "
                 f"{CONTEXTS[best['ctx']]}, {behaviour_words(best['y'])} in {best['row']['k']} of "
                 f"{best['row']['n']} rounds, otherwise {best['row']['k0']} of {best['row']['n0']}).")
        out.append(Checked(family=f"A:{side}:{fam}", n=len(cs), words=words, best_p=round(best["p"], 4)))
    return out


def _print(frame: Frame) -> None:
    for side in ("T", "CT"):
        cards, chk = situations(frame, side)
        print(f"===== {side}: {len(cards)} cards")
        for c in cards:
            print(f"[{c.id}] {c.words}  {c.k} of {c.n} against {c.k0} of {c.n0}; p {c.p:.4f} q {c.q:.3f} "
                  f"(family {c.family_n}); {c.up} of {c.matches} matches; field {c.field}; origin {c.origin}; "
                  f"expect {c.expect:.0%}")
            for m in c.members:
                print(f"  {m['id']}: {m['k']}/{m['n']} vs {m['k0']}/{m['n0']} p {m['p']:.4f} order "
                      f"{m['order_p']} agrees {m['agrees']} matches {m['up']}/{m['matches']} field {m['field']} "
                      f"p_cell {m['p_cell']:.3f} held {m['held']}")
                for ctl in m["controls"]:
                    print("      ", {k: v for k, v in ctl.items() if k != "counts"})
            for ctl in [] if c.members else c.controls:
                print("      ", {k: v for k, v in ctl.items() if k != "counts"})
        for line in chk:
            print(f"  checked: {line.words} (n {line.n}, best p {line.best_p})")


if __name__ == "__main__":
    import sys

    from src.layer3_reads.findings.frame import from_facts
    _print(from_facts(sys.argv[1]))
