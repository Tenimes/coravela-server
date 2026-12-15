"""How a team buys after what happened the round before, on each side: after a won or lost pistol, after losing a
full buy or a force. The buy class is the parser's (each player's kit and the share of the cash spent: pistol / eco / force / full); the
previous round is the team's round numbered one lower in the same demo on the same side (none at a half's start).
Also: on their T full buys, how often they used an AWP and who (t_awps).

With the money parsed (team equipment plus money left at freeze end = what they could have spent):
  save_after the lost buy that makes them save: per kind of lost buy (pistol, full, force, eco), how often the next round
             is an eco against after their other lost buys (deductions' stratified test, Benjamini-Hochberg over the
             kinds). Read from the buys, not from a loss count: in CS2 a win does not reset the loss bonus (it takes two
             levels off right after a loss, one otherwise: round_info.add_loss_bonus), so "losses in a row" is not
             the bonus. FUT T: no line (only 4 lost forces, an eco after all 4: under
             TACTICS_DEDUCE_MIN_ROUNDS since three rifles make a T full buy); CT 6 of 7 (7 of 47)
  force guns the best gun each player had on their forces (before he died, by TACTICS_ECON_GUN_SEC): FUT T Galil 9,
             Tec-9 8, 18 of 35 rifles; CT Five-Seven 19, MP9 14, 12 of 59 rifles
  wealth     the buy in each band of what they had (TACTICS_ECON_WEALTH_BANDS)
  saves      who is alive when a round is lost: T rounds lost without a plant (a T alive saved), CT rounds the
             bomb exploded in (a CT alive saved his gun)
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable

from src import config
from src.layer3_reads.deductions import Deduction, compare
from src.layer2_round.model import TRound
from src.layer2_round.stats import benjamini_hochberg

BUYS = ("eco", "force", "full")
AFTER = (("pistol", False, "after losing the pistol"), ("pistol", True, "after winning the pistol"),
         ("full", False, "after losing a full buy"), ("force", False, "after losing a force buy"),
         ("eco", False, "after losing an eco"))


def buys(rounds: list[TRound], side: str) -> list[dict]:
    """side "T": the team's T rounds (won = r.won, buy = round_type_t); "CT": its CT rounds, where the T side of
    the round is the opponent (won = not r.won, buy = round_type_ct)."""
    pairs = _pairs(rounds)
    rows = []
    for prev_buy, prev_won, label in AFTER:
        mine = [r for prev, r in pairs if _buy(prev, side) == prev_buy and _won(prev, side) is prev_won]
        if mine:
            kinds = Counter(_buy(r, side) for r in mine)
            rows.append({"after": label, "n": len(mine), "buys": {k: kinds.get(k, 0) for k in BUYS},
                         "won": {k: sum(_won(r, side) is True for r in mine if _buy(r, side) == k) for k in BUYS}})
    return rows


def t_awps(rounds: list[TRound], who) -> dict:
    """On their T full buys, the rounds someone used an AWP before the plant (it was his active weapon at any sample),
    and who: the role reading counts a sniper only when it is the weapon a player held MOST before the commit, which
    missed 7 of FUT's 30 AWP rounds. A player who first holds one after an earlier AWP holder died picked it up: he
    is not counted (dem0n and dziugss once each on FUT)."""
    full = [r for r in rounds if r.round_type_t == "full"]
    holders: Counter = Counter()
    used = 0
    for r in full:
        cut = r.sample(r.plant[0] if r.plant is not None else r.end_t)
        first = {}
        for p in r.players:
            hits = [i for i, w in enumerate(r.weapon.get(p, [])[: cut + 1]) if str(w) == "AWP"]
            if hits:
                first[p] = float(r.times[hits[0]])
        mine = set()
        for p, t in sorted(first.items(), key=lambda x: x[1]):
            if not any((r.death_t(q) or float("inf")) <= t for q in mine):
                mine.add(p)
        used += bool(mine)
        holders.update(mine)
    return {"full": len(full), "rounds": used, "holders": [{"player": who(p), "k": k} for p, k in holders.most_common(3)]}


def _buy(r: TRound, side: str) -> str:
    return r.round_type_t if side == "T" else r.round_type_ct


def _won(r: TRound, side: str) -> bool | None:
    return r.won if side == "T" or r.won is None else not r.won


def _pairs(rounds: list[TRound]) -> list[tuple[TRound, TRound]]:
    """(the round before, the round) on the same side and in the same half of one demo: money resets at every half
    and overtime half, so a half's first round follows nothing."""
    by_key = {r.key: r for r in rounds}
    out = []
    for r in rounds:
        demo, num = r.key.rsplit(":", 1)
        prev = by_key.get(f"{demo}:{int(num) - 1}")
        if prev is not None and prev.half == r.half:
            out.append((prev, r))
    return out


def save_after(rounds: list[TRound], side: str) -> tuple[Deduction | None, dict | None]:
    """(the lost buy after which they eco, tested; what they buy the round after any lost eco)."""
    lost = [(prev, r) for prev, r in _pairs(rounds) if _won(prev, side) is False and _buy(r, side) != "pistol"]
    # every kind is tried and corrected for, whichever way it points: picking the positive ones first would shrink
    # the family and let BH pass a weak one
    tried = [d for kind in ("pistol", "full", "force", "eco")
             for d in [compare("save", side, kind, f"after losing {kind}", [(r.key, _buy(prev, side) == kind, _buy(r, side) == "eco")
                                                                              for prev, r in lost], "eco")]
             if d is not None]
    ps = [d.p for d in tried]
    read, lean = benjamini_hochberg(ps, config.TACTICS_DEDUCE_Q), benjamini_hochberg(ps, config.TACTICS_DEDUCE_LEAN_Q)
    for i, d in enumerate(tried):
        d.level = "read" if i in read else "lean" if i in lean else ""
    kept = [d for d in tried if d.level and d.gap > 0]
    best = max(kept, key=lambda d: d.gap) if kept else None
    after_eco = [r for prev, r in lost if _buy(prev, side) == "eco"]
    kinds = Counter(_buy(r, side) for r in after_eco)
    return best, ({"n": len(after_eco), "buys": {k: kinds.get(k, 0) for k in BUYS}} if after_eco else None)


def by_wealth(rounds: list[TRound], side: str) -> list[dict]:
    """Their buy in each band of what they had at freeze end (equipment plus money); pistols left out."""
    bands = config.TACTICS_ECON_WEALTH_BANDS
    rows = []
    for lo, hi in zip((0,) + bands, bands + (None,)):
        mine = [r for r in rounds if _buy(r, side) != "pistol" and lo <= _wealth(r, side) < (hi or float("inf"))]
        if mine:
            kinds = Counter(_buy(r, side) for r in mine)
            rows.append({"lo": lo, "hi": hi, "n": len(mine), "buys": {k: kinds.get(k, 0) for k in BUYS},
                         "won": {k: sum(_won(r, side) is True for r in mine if _buy(r, side) == k) for k in BUYS}})
    return rows


def decisions(rounds: list[TRound], side: str) -> list[dict]:
    """Their buys judged against what they could do (round_info.add_loss_bonus: a full buy affordable, saving would give
    one, or neither), with the rounds won: e.g. "force, though saving would have given a full buy". Pistols and full
    buys left out (nothing to judge), most rounds first."""
    rows: dict[str, list[TRound]] = {}
    for r in rounds:
        d = r.decision_t if side == "T" else r.decision_ct
        if d and d not in ("pistol", "full", "unknown"):
            rows.setdefault(d, []).append(r)
    return [{"decision": d, "words": config.ECON_DECISIONS.get(d, d), "n": len(rs),
             "won": sum(_won(r, side) is True for r in rs)} for d, rs in sorted(rows.items(), key=lambda kv: -len(kv[1]))]


def _wealth(r: TRound, side: str) -> int:
    return r.money_t + r.equip_t if side == "T" else r.money_ct + r.equip_ct


def saves(rounds: list[TRound], side: str, who: Callable[[str], str]) -> dict:
    """T: rounds lost without a plant, and in how many a T was alive at the end. CT: rounds the bomb exploded in, and
    per player how often he was alive at the end (saved his gun)."""
    if side == "T":
        lost = [r for r in rounds if r.won is False and r.plant is None]
        return {"n": len(lost), "saved": sum(any(r.death_t(p) is None for p in r.players) for r in lost)}
    # someone is always alive when the bomb goes off (else the round ends on the kills): only who it is says anything
    boom = [r for r in rounds if r.ct is not None and r.end_reason == "bomb_exploded"]
    alive = Counter(p for r in boom for p in r.ct.players if r.ct.death_t(p) is None)
    return {"n": len(boom), "players": [{"player": who(p), "k": k} for p, k in alive.most_common()]}


GUN_RANK = {"sniper": 6, "rifle": 5, "mg": 4, "smg": 4, "shotgun": 4, "pistol": 2}


def force_guns(rounds: list[TRound], side: str) -> dict:
    """On their force buys (not the round after a won pistol): per player-round the best gun he held before he died (or
    by TACTICS_ECON_GUN_SEC), counted by name, with the share that were rifles or snipers."""
    guns: Counter = Counter()
    n = 0
    # the round after a won pistol is a buy with the pistol's money and picked-up guns, not a force: left out
    bonus = {r.key for prev, r in _pairs(rounds) if _buy(prev, side) == "pistol" and _won(prev, side)}
    for r in rounds:
        if _buy(r, side) != "force" or r.key in bonus:
            continue
        tr = r if side == "T" else r.ct
        if tr is None:
            continue
        n += 1
        for p in tr.players:
            gun = _best_gun(tr, p)
            if gun:                 # no weapon track: not counted (it would read as "no rifle")
                guns[gun] += 1
    total = sum(guns.values())
    long = sum(k for g, k in guns.items() if config.WEAPON_KIND.get(g) in ("rifle", "sniper"))
    return {"rounds": n, "players": total, "rifles": long, "guns": [{"gun": g, "k": k} for g, k in guns.most_common() if g]}


def _best_gun(tr: TRound, p: str) -> str:
    w = tr.weapon.get(p)
    if w is None or not len(w):
        return ""
    end = min(tr.death_t(p) or config.TACTICS_ECON_GUN_SEC, config.TACTICS_ECON_GUN_SEC)
    held = [str(x) for x in w[: tr.sample(end) + 1] if config.WEAPON_KIND.get(str(x)) in GUN_RANK]
    return max(held, key=lambda g: GUN_RANK[config.WEAPON_KIND[g]]) if held else ""
