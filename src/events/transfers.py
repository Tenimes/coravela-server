"""Weapon and grenade transfers: who dropped what for whom, and what was taken off the dead.

The demo has no drop event. It has item_pickup (which also fires for every purchase) and each player's
inventory, so a pickup is a transfer when, in the TRANSFER_BEFORE_TICKS before it, another player within
TRANSFER_MAX_DIST_U of the picker lost that item without throwing it:
  team        a living teammate dropped it for him (buy drops, a rifle for an eco player, grenades)
  team_dead   taken from a dead teammate
  enemy_dead  taken from a dead enemy
Pickups that no one lost are purchases (or a weapon lying on the ground since earlier) and are not kept.
Guards against what looks like a drop but is not: a grenade the other player threw in the window, an empty
inventory (a pawn being replaced reads as empty for a moment), and a window that crosses a round start
(inventories reset). On fut-vs-mouz m2 this leaves 81 team drops and 15 pickups from the dead in 18 rounds.
"""
from __future__ import annotations

import bisect
from collections import Counter

import pandas as pd

from src import config
from src.events._common import slot_lookup

TRANSFER_SKIP_ITEMS = ("knife", "c4", "vest", "vesthelm", "defuser")


def transfer_ticks(pickups: pd.DataFrame) -> list[int]:
    """The ticks `process_transfers` needs every player's inventory at."""
    if pickups.empty:
        return []
    t = pickups["tick"].astype(int)
    return sorted(set((t - config.TRANSFER_BEFORE_TICKS).tolist()) | set((t + config.TRANSFER_AFTER_TICKS).tolist()))


def _names(rows: list[tuple], inv: dict) -> dict[str, str]:
    """item (pickup name) -> inventory name, learned from what each picker gained (e.g. hkp2000 -> USP-S)."""
    seen: dict[str, Counter] = {}
    for tick, sid, item in rows:
        before = Counter(inv.get((tick - config.TRANSFER_BEFORE_TICKS, sid), ([],))[0])
        after = Counter(inv.get((tick + config.TRANSFER_AFTER_TICKS, sid), ([],))[0])
        gained = list((after - before).elements())
        if len(gained) == 1:
            seen.setdefault(item, Counter())[gained[0]] += 1
    return {k: v.most_common(1)[0][0] for k, v in seen.items()}


def _giver(tick: int, sid: str, name: str, inv: dict, thrown: dict, players: list[str]) -> tuple[str, bool] | None:
    """(steamid, alive afterwards) of the player who lost `name` near the picker, or None."""
    b_t, a_t = tick - config.TRANSFER_BEFORE_TICKS, tick + config.TRANSFER_AFTER_TICKS
    me = inv.get((a_t, sid))
    if me is None:
        return None
    for o in players:
        b, a = inv.get((b_t, o)), inv.get((a_t, o))
        if o == sid or not b or not a or not b[0] or (a[1] and not a[0]):     # empty while alive: a pawn swap
            continue
        lost = Counter(b[0])[name] > Counter(a[0])[name] or (not a[1] and name in b[0])
        if not lost:
            continue
        dist = ((a[2][0] - me[2][0]) ** 2 + (a[2][1] - me[2][1]) ** 2) ** 0.5
        threw = any(b_t <= t <= a_t and w == name for t, w in thrown.get(o, ()))
        if dist <= config.TRANSFER_MAX_DIST_U and not threw:
            return o, bool(a[1])
    return None


def _round_of(meta: pd.DataFrame):
    """tick -> (round, seconds since freeze end), from the round's restart: buy-time drops get a negative t."""
    m = meta.sort_values("restart_tick")
    rows = list(zip(m["restart_tick"].astype(int), m["start_tick"].astype(int), m["end_tick"].astype(int), m["round"]))
    starts = [r[0] for r in rows]

    def find(tick: int) -> tuple[int, float] | None:
        k = bisect.bisect_right(starts, tick) - 1
        if k < 0 or tick > rows[k][2]:
            return None
        return int(rows[k][3]), (tick - rows[k][1]) / config.TICKS_PER_SEC
    return find, starts


def process_transfers(pickups: pd.DataFrame, inventory: pd.DataFrame, thrown: pd.DataFrame,
                      meta: pd.DataFrame, mv: pd.DataFrame) -> list[dict]:
    """One record per transfer: {round, t, item, to, from, kind}; kind is team, team_dead or enemy_dead; t is
    seconds since freeze end (negative: dropped in freeze time).
    `inventory`: tick, steamid (str), inventory (list of names), is_alive, X, Y at transfer_ticks();
    `thrown`: grenade_thrown rows (tick, user_steamid, weapon)."""
    if pickups.empty or inventory.empty:
        return []
    inv = {(int(t), str(s)): (list(v) if v is not None else [], bool(al), (float(x), float(y)))
           for t, s, v, al, x, y in zip(inventory["tick"], inventory["steamid"], inventory["inventory"],
                                        inventory["is_alive"], inventory["X"], inventory["Y"])}
    rows = [(int(t), str(s), str(i)) for t, s, i in zip(pickups["tick"], pickups["user_steamid"], pickups["item"])
            if str(i) not in TRANSFER_SKIP_ITEMS]
    names = _names(rows, inv)
    thr: dict[str, list] = {}                   # grenade_thrown names its weapon like item_pickup does
    for t, s, w in zip(thrown.get("tick", []), thrown.get("user_steamid", []), thrown.get("weapon", [])):
        w = str(w).replace("weapon_", "")
        thr.setdefault(str(s), []).append((int(t), names.get(w, w)))
    players = sorted({str(s) for s in inventory["steamid"]})
    when, starts = _round_of(meta)
    slot_of = slot_lookup(mv)
    out: list[dict] = []
    for tick, sid, item in rows:
        k = bisect.bisect_right(starts, tick + config.TRANSFER_AFTER_TICKS)
        if k and starts[k - 1] > tick - config.TRANSFER_BEFORE_TICKS:      # a round start inside the window
            continue
        name = names.get(item)
        rs = when(tick)
        found = _giver(tick, sid, name, inv, thr, players) if name else None
        if found is None or rs is None:
            continue
        rnd, sec = rs
        to, frm = slot_of(rnd, sid), slot_of(rnd, found[0])
        if to is None or frm is None:
            continue
        same = to.split("_")[0] == frm.split("_")[0]
        if not same and found[1]:
            continue                                            # a living enemy never hands over a weapon
        kind = ("team" if found[1] else "team_dead") if same else "enemy_dead"
        out.append({"round": rnd, "t": round(float(sec), 3), "item": name, "to": to, "from": frm, "kind": kind})
    return out
