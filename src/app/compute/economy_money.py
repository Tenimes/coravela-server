"""The money the other side can work out, player by player (economy_ledger.py's `est`).

Each player of a side is followed through a half. At its start he has the start money (APP_ECON_START_MONEY, or
APP_ECON_OT_START_MONEY in overtime) and the free pistol. Before each next round he has what he kept after his buy
(his money less the gear he was seen with, beyond what he brought in), plus what the round paid him, capped at
APP_ECON_MAX_MONEY, plus the gear he carries in:

  pay        the win reward by how the round ended, or the loss bonus (nothing for a T alive when the time ran out),
             a T's plant bonus on a lost round after the plant, his own kills by weapon (a teammate killed costs the
             default), the plant's and the defuse's reward shared by the side
  gear in    the survivors' armour still good (APP_ECON_ARMOUR_KEPT) and kits; their guns and grenades as far as the
             side still holds them once the buy is done (a swap for the enemy's rifle after the round, when the demo
             is not sampled, is read from what they hold), plus anything only the other side can buy (picked up);
             a player who died brings the free pistol (carried_in)

The side's estimate is the sum. Per player because the cap is per player (overtime starts each at 12,500: two wins
put a player over 16,000, and the rest is lost). Not the game's own equipment value at the round's end for the gear
carried: it keeps grenades thrown and damaged armour (FUT's T win by the bomb with four survivors vs MOUZ, IEM m1
round 2: it overstated the next round's gear by 3,650). A gun dropped to a teammate is seen on the teammate: what the
side keeps after a buy is worked out for the side and shared among the players who had money left (step)."""
from __future__ import annotations

from collections import Counter, defaultdict

import pandas as pd

from src import config

SIDES = ("T", "CT")


def kept_value(inventory, armour, helmet=False, kit=False) -> int:
    """What a survivor carries into the next round, at CS2 prices: his guns and grenades left (ECON_GUN_PRICE,
    APP_ECON_KEPT_PRICE; C4 and knife nothing), a defuse kit, his armour while it is APP_ECON_ARMOUR_KEPT or more (a
    damaged vest is bought again: its money is spent without the gear growing)."""
    items = [w for w in str(inventory or "").split("|") if w]
    value = sum(config.ECON_GUN_PRICE.get(w, config.APP_ECON_KEPT_PRICE.get(w, 0)) for w in items)
    a = pd.to_numeric(armour, errors="coerce")
    if pd.notna(a) and a >= config.APP_ECON_ARMOUR_KEPT:
        value += config.ECON_ARMOUR_PRICE["helmet" if bool(helmet) else "kevlar"]
    return int(value + (config.APP_ECON_KEPT_PRICE["kit"] if bool(kit) else 0))


def players(mv: pd.DataFrame) -> dict[tuple[int, str], dict[str, dict]]:
    """(round, side) -> steamid -> {name, alive, kept, items, armour, kit (at the round's last sample: kept is kept_value
    when alive, else the free pistol), held (his inventory once the buy is done, at ECON_KIT_SEC, else at his first
    sample), equip (his gear at
    freeze end: the game's snapshot, read from the round's last sample as the parser reads it; without one, his best
    value early on)}."""
    if mv.empty:
        return {}
    mv = mv.assign(steamid=mv["steamid"].astype(str))
    cols = ["side", "name", "is_alive", "inventory", "armor_value"] + \
        [c for c in ("has_helmet", "has_defuser", "freeze_equip") if c in mv.columns]
    ordered = mv.sort_values("second_in_round")
    last = ordered.groupby(["round", "steamid"], sort=False)[cols].last()
    first = ordered.groupby(["round", "steamid"], sort=False)["inventory"].first()
    kit_time = ordered[ordered["second_in_round"] <= config.ECON_KIT_SEC].groupby(["round", "steamid"])["inventory"].last()
    kit_time = kit_time.reindex(first.index).fillna(first)        # no sample by then: his first one
    early = mv[mv["second_in_round"] <= config.ECO_SNAPSHOT_FALLBACK_SEC].groupby(["round", "steamid"])["current_equip_value"].max()
    out: dict[tuple[int, str], dict[str, dict]] = {}
    for (rnd, sid), r in last.iterrows():
        alive = bool(r["is_alive"])
        snap = pd.to_numeric(r.get("freeze_equip", 0), errors="coerce")
        equip = snap if pd.notna(snap) and snap > 0 else pd.to_numeric(early.get((rnd, sid), 0), errors="coerce")
        armour = kept_value("", r["armor_value"], r.get("has_helmet", False))
        kit = bool(r.get("has_defuser", False))
        out.setdefault((int(rnd), str(r["side"])), {})[sid] = {
            "name": r["name"], "alive": alive, "equip": int(equip) if pd.notna(equip) else 0,
            "kept": kept_value(r["inventory"], r["armor_value"], r.get("has_helmet", False), kit) if alive else config.GAME_DEFAULT_PISTOL_VALUE,
            "items": _items(r["inventory"]), "armour": armour, "kit": kit, "held": _items(kit_time.get((rnd, sid), ""))}
    return out


def _items(inventory) -> list[str]:
    return [w for w in str(inventory or "").split("|") if w]


def _price(item: str) -> int:
    return config.ECON_GUN_PRICE.get(item, config.APP_ECON_KEPT_PRICE.get(item, 0))


def carried_in(ends: dict[str, dict], now: dict[str, dict], side: str) -> dict[str, int]:
    """steamid -> the gear he brought into this round. The free pistol for a player who died; the survivors' armour
    still good and kits stay theirs. Their guns and grenades are matched against what the side holds once the buy is
    done (`held`): an item a survivor walked out with counts as brought for whoever holds it now (a rifle dropped to a
    dead teammate is not bought by him), an item no longer held does not count (a survivor who swapped his rifle for
    the enemy's after the round, when the demo is not sampled), and a gun or grenade only the other side can buy was
    picked up. Matched over the side, so the sum is the side's gear carried in."""
    pool = Counter(item for sid, e in ends.items() if e["alive"] for item in e["items"])
    out = {}
    for sid, p in now.items():
        e = ends.get(sid)
        alive = e is not None and e["alive"]
        value = (e["armour"] + (config.APP_ECON_KEPT_PRICE["kit"] if e["kit"] and side == "CT" else 0)) if alive \
            else config.GAME_DEFAULT_PISTOL_VALUE
        held = list(p["held"])
        if not alive:                      # his free pistol is the first pistol he holds
            held = _drop_first_pistol(held)
        for item in held:
            if pool[item] > 0:
                pool[item] -= 1
                value += _price(item)
            elif item in config.APP_ECON_SIDE_ONLY[other(side)]:
                value += _price(item)
        out[sid] = value
    return out


def _drop_first_pistol(items: list[str]) -> list[str]:
    for i, w in enumerate(items):
        if config.WEAPON_KIND.get(w) == "pistol":
            return items[:i] + items[i + 1:]
    return items


def other(side: str) -> str:
    return "CT" if side == "T" else "T"


def kill_pay(kills: list[dict], who: dict[tuple[int, str], dict[str, dict]]) -> dict[tuple[int, str], int]:
    """(round, steamid) -> his kill rewards (by weapon; a teammate killed costs the default), the killer found by his
    name among the round's players."""
    ids = {(rnd, p["name"]): sid for (rnd, _), ps in who.items() for sid, p in ps.items()}
    out: dict[tuple[int, str], int] = defaultdict(int)
    for k in kills:
        sid = ids.get((int(k["round"]), k.get("attacker_name")))
        if sid is None or k.get("attacker_side") not in SIDES:
            continue
        weapon = str(k.get("weapon") or "")
        rewards = config.APP_ECON_KILL_REWARD
        if k.get("victim_side") == k.get("attacker_side"):
            out[(int(k["round"]), sid)] -= config.APP_ECON_KILL_DEFAULT
        else:
            out[(int(k["round"]), sid)] += rewards["knife"] if weapon.startswith("knife") else rewards.get(weapon, config.APP_ECON_KILL_DEFAULT)
    return dict(out)


def round_pay(prev: dict, side: str, alive: bool) -> int:
    """One player's round-end pay for the round `prev` (its row: won, end, bonus, planted), his kills apart."""
    if prev["won"]:
        pay = config.APP_ECON_WIN_REWARD.get(prev["end"], config.APP_ECON_WIN_REWARD["ct_killed"])
    else:
        pay = 0 if side == "T" and alive and prev["end"] == "time_ran_out" else prev["bonus"]
        pay += config.APP_ECON_PLANT_LOSS if side == "T" and prev["planted"] else 0
    shared = (side == "T" and prev["planted"]) or (side == "CT" and prev["end"] == "bomb_defused")
    return pay + (config.APP_ECON_OBJECTIVE // config.TEAM_SIZE if shared else 0)


def start(sids: list[str], ot: bool) -> dict[str, int]:
    """Each player's money at a half's start."""
    money = config.APP_ECON_OT_START_MONEY if ot else config.APP_ECON_START_MONEY
    return {sid: money for sid in sids}


def step(cash: dict[str, int], before: dict[str, dict], now: list[str], prev: dict, side: str,
         pay: dict[tuple[int, str], int], prev_round: int) -> dict[str, int]:
    """Each player's money before this round's buy, from his money before the last buy (`cash`), the last round's
    players (`before`: gear at freeze end, brought in, alive) and its pay.

    What the side kept after the last buy is its money less the gear it gained, summed over the side: a gun dropped to
    a teammate shows as the teammate's gear, so one player's account can go below nothing while the buyer's stays too
    high. The side's total is kept and shared among the players who had money left, in proportion to it."""
    raw = {sid: cash[sid] - (p["equip"] - p.get("brought", config.GAME_DEFAULT_PISTOL_VALUE))
           for sid, p in before.items() if sid in cash}
    total, pos = max(0, sum(raw.values())), {sid: max(0, v) for sid, v in raw.items()}
    scale = total / sum(pos.values()) if sum(pos.values()) > 0 else 0.0
    out = {}
    for sid in now:
        p = before.get(sid)
        if p is None or sid not in raw:          # a player who was not there: the side's average
            out[sid] = int(sum(cash.values()) / len(cash)) if cash else 0
            continue
        income = round_pay(prev, side, p["alive"]) + pay.get((prev_round, sid), 0)
        out[sid] = int(min(config.APP_ECON_MAX_MONEY, pos[sid] * scale + income))
    return out
