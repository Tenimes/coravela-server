"""Every buy of one demo, both sides, with what the other side could know before it (the economy's rows).

One row per round and side, in the game's order: the buy class (the parser's pistol / eco / force / full, an eco that
still spent APP_ECON_HALF_SPEND of the team's cash read as a half buy), the score, the loss bonus, the money the side
really had (wealth: equipment + money at freeze end) and the money the other side could estimate from what it saw.

The estimate (`est`, economy_money.py) follows each player of a side through a half: the start money, then each
round's pay (the result, the plant, his kills), capped per player, less the gear he was seen with, plus the gear the
survivors carry in. `option_est` is what that estimate allows (round_info.econ_option: full, save, broken, last), the
situation the other side reads. A round whose chain is broken (a round missing before it, or the teams on the other
sides without a half's start) has no estimate."""
from __future__ import annotations

from collections import defaultdict

import pandas as pd

from src import config
from src.app.compute import economy_money as money
from src.parsing.round_info import econ_option

SIDES = ("T", "CT")
BUYS = ("pistol", "eco", "half", "force", "full")
SPENT = ("half", "force", "full")      # money spent on guns: everything but an eco (and the pistol round)
BANDS = ("poor", "part", "near", "full")    # under APP_ECON_BANDS[0], [1], [2] of a full buy, then a full buy or more
CONTEXTS = ("pistol", "after_pistol_loss", "after_pistol_win", "last", "match_point", "gun")


def other(side: str) -> str:
    return "CT" if side == "T" else "T"


def buy_class(row: pd.Series, side: str) -> str:
    """The parser's class, an eco that still spent APP_ECON_HALF_SPEND of the cash split off as a half buy."""
    kind = str(row.get(f"round_type_{side}", "") or "full")
    if kind != "eco":
        return kind
    spent, kept = float(row.get(f"spent_{side}", 0) or 0), float(row.get(f"money_{side}", 0) or 0)
    return "half" if spent + kept > 0 and spent >= config.APP_ECON_HALF_SPEND * (spent + kept) else "eco"


def team_sides(mv: pd.DataFrame, roster: set[str]) -> dict[int, str]:
    """round -> the side the roster plays (TACTICS_ROSTER_MIN_OVERLAP of its players on it), rounds without it left out."""
    mine = mv[mv["steamid"].astype(str).isin(roster)][["round", "side", "steamid"]].drop_duplicates()
    counts = mine.groupby(["round", "side"]).size()
    out = {}
    for (rnd, side), n in counts.items():
        if n >= config.TACTICS_ROSTER_MIN_OVERLAP and side in SIDES:
            out[int(rnd)] = str(side)
    return out


def kill_counts(kills: list[dict]) -> dict[tuple[int, str], int]:
    """(round, side) -> the enemies it killed."""
    out: dict[tuple[int, str], int] = defaultdict(int)
    for k in kills:
        if k.get("attacker_side") in SIDES and k.get("victim_side") != k.get("attacker_side"):
            out[(int(k["round"]), k["attacker_side"])] += 1
    return dict(out)


def planted_rounds(c4: list[dict]) -> set[int]:
    return {int(e["round"]) for e in c4 if e.get("type") == "planted"}


def demo_rows(bundle, roster: set[str], stem: str, opponent: str | None = None) -> list[dict]:
    """Every round and side of one demo (module doc). `team`: the roster's row; the other row is the other team's."""
    meta = bundle.meta
    if meta is None or meta.empty:
        return []
    if "knife_round" in meta.columns:
        meta = meta[~meta["knife_round"].astype(bool)]
    meta = meta.sort_values("rounds_played")
    sides = team_sides(bundle.mv, roster)
    who = money.players(bundle.mv)
    pay, kills, planted = money.kill_pay(bundle.kills, who), kill_counts(bundle.kills), planted_rounds(bundle.c4)
    ends = {k: (sum(p["alive"] for p in ps.values()), sum(p["kept"] for p in ps.values())) for k, ps in who.items()}
    rows, last = [], {}
    for _, r in meta.iterrows():
        rnd, played, half = int(r["round"]), int(r["rounds_played"]), int(r["half"])
        mine = sides.get(rnd)
        for side in SIDES:
            row = _row(r, side, stem, rnd, played, half, mine, ends, kills, planted)
            prev = last.get(side)
            chained = (prev is not None and prev["half"] == half and prev["played"] == played - 1
                       and prev["team"] == row["team"])          # the same team on this side, the round before
            _estimate(row, prev if chained else None, prev is None or prev["half"] != half, who, pay, side)
            _situation(row, prev if chained else None)
            row["opponent"] = opponent if row["team"] else None
            last[side] = row
            rows.append(row)
    return rows


def _estimate(row: dict, prev: dict | None, half_start: bool, who: dict, pay: dict, side: str) -> None:
    """`est`: the money the other side can work out (economy_money.py), None when the chain is broken (a round
    missing, or the teams swapped sides without a half's start) or the half starts on a round the demo lacks."""
    now = who.get((row["round"] - 1, side), {})
    if half_start and (row["pistol"] or row["ot"]):
        cash = money.start(list(now), row["ot"])
        ends = {}
    elif prev is not None and prev.get("_cash") is not None:
        ends = who.get((prev["round"] - 1, side), {})
        cash = money.step(prev["_cash"], ends, list(now), prev, side, pay, prev["round"] - 1)
    else:
        row["_cash"], row["est"] = None, None
        return
    brought = money.carried_in(ends, now, side)
    for sid, p in now.items():
        p["brought"] = brought[sid]
    carry = sum(brought.values())
    row["_cash"], row["est"] = cash, int(sum(cash.values()) + carry)


def _row(r: pd.Series, side: str, stem: str, rnd: int, played: int, half: int, mine: str | None,
         ends: dict, kills: dict, planted: set[int]) -> dict:
    winner = str(r.get("winner_side", "") or "")
    own, opp = int(r.get(f"score_{side}", 0) or 0), int(r.get(f"score_{other(side)}", 0) or 0)
    survivors, carried = ends.get((rnd, side), (0, 0))
    k = kills.get((rnd, side), 0)
    equip, money = int(r.get(f"equip_{side}", 0) or 0), int(r.get(f"money_{side}", 0) or 0)
    return {"key": f"{stem}:{rnd + 1}", "demo": stem, "round": rnd + 1, "played": played, "half": half,
            "ot": bool(r.get("is_ot", False)), "side": side, "team": mine == side, "has_team": mine is not None,
            "buy": buy_class(r, side), "won": winner == side if winner in SIDES else None,
            "end": str(r.get("end_reason", "") or ""), "planted": rnd in planted, "score": [own, opp],
            "level": int(r.get(f"loss_level_{side}", 0) or 0), "bonus": int(r.get(f"bonus_if_lost_{side}", 0) or 0),
            "wealth": equip + money, "equip": equip, "money": money, "option": str(r.get(f"econ_{side}", "") or ""),
            "last": str(r.get(f"econ_{side}", "")) == "last", "pistol": bool(r.get("is_pistol", False)),
            "survivors": survivors, "carried": carried, "kills": k}


def _situation(row: dict, prev: dict | None) -> None:
    """What the other side knows before this buy: last round (its result, buy, kills, survivors and their gear), the
    estimated money and what it allows, the moment of the half and the match."""
    row["option_est"] = econ_option(row["est"], row["bonus"], row["side"], row["last"]) if row["est"] is not None else None
    row["band"] = band(row["est"], row["side"], row["last"])
    row["prev"] = None if prev is None else {"won": prev["won"], "buy": prev["buy"], "end": prev["end"],
                                             "kills": prev["kills"], "survivors": prev["survivors"],
                                             "carried": prev["carried"], "planted": prev["planted"]}
    row["match_point"] = match_point(row["score"], row["played"])
    row["context"] = context(row)


def band(est: float | None, side: str, last: bool) -> str | None:
    """The estimated money as a share of a full buy (APP_ECON_BANDS): poor, part, near, full; last on the half's last
    round (nothing is worth saving)."""
    if est is None:
        return None
    if last:
        return "last"
    share = est / config.ECON_FULL_BUY[side]
    return next((name for name, cut in zip(BANDS, config.APP_ECON_BANDS) if share < cut), BANDS[-1])


def match_point(score: list[int], played: int) -> bool:
    """Either side one round from winning the match (13 in regulation, 3 more per overtime: 16, 19, ...)."""
    reg = config.GAME_REG_ROUNDS
    target = reg // 2 + 1
    if played >= reg:
        target += 3 * ((played - reg) // (2 * config.GAME_OT_HALF_ROUNDS) + 1)
    return max(score) == target - 1


def context(row: dict) -> str:
    """The moment of the half, first that applies: pistol, last round of the half, match point, right after the
    pistol (lost or won), else a gun round."""
    prev = row["prev"]
    if row["pistol"]:
        return "pistol"
    if row["last"]:
        return "last"
    if row["match_point"]:
        return "match_point"
    if prev is not None and prev["buy"] == "pistol":
        return "after_pistol_win" if prev["won"] else "after_pistol_loss"
    return "gun"
