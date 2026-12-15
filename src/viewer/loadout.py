"""Each player's kit when a round goes live: gun, pistol, grenades, armour, kit and money, read from the demo at
VIEWER_LOADOUT_SEC after freeze end (one tick per round, so the build stays fast; the cached tick table has no
inventory)."""
from __future__ import annotations

import pandas as pd

from src import config
from src.parsing.demo_parser import extract_loadout, get_parser


def _kit(items) -> dict:
    """Item names -> gun (best firearm, WEAPON_SHORT name), pistol, grenades (utility record types)."""
    short = [config.WEAPON_SHORT.get(str(i), str(i)) for i in (items if items is not None else [])]
    kinds = {w: config.WEAPON_KIND.get(w) for w in short}
    rank = ("sniper", "rifle", "mg", "smg", "shotgun")
    guns = sorted((w for w in short if kinds[w] in rank), key=lambda w: rank.index(kinds[w]))
    pistols = [w for w in short if kinds[w] == "pistol"]
    return {"gun": guns[0] if guns else None, "pistol": pistols[0] if pistols else None,
            "nades": [config.GRENADE_HELD_KIND[w] for w in short if w in config.GRENADE_HELD_KIND],
            "bomb": any(kinds[w] == "c4" for w in short), "zeus": any(kinds[w] == "zeus" for w in short)}


def with_throws(kits: dict[int, dict[str, dict]], utils: list[dict]) -> dict[int, dict[str, dict]]:
    """The inventory read misses items (442 of 5389 throws were of a kind it never listed): per player and kind, the
    grenades are the larger of the inventory's count and the grenades he threw that round."""
    thrown: dict[tuple[int, str], list[str]] = {}
    for u in utils:
        if u.get("slot") and u.get("type") in config.GRENADE_HELD_KIND.values():
            thrown.setdefault((int(u["round"]), str(u["slot"])), []).append(u["type"])
    for (rnd, slot), kinds in thrown.items():
        kit = kits.setdefault(rnd, {}).get(slot)
        if kit is None:
            continue
        have = list(kit["nades"])
        for kind in set(kinds):
            have += [kind] * max(0, kinds.count(kind) - have.count(kind))
        kit["nades"] = have
    return kits


def round_loadouts(demo_path, mv: pd.DataFrame) -> dict[int, dict[str, dict]]:
    """round -> slot -> kit."""
    live = mv[mv["second_in_round"] >= config.VIEWER_LOADOUT_SEC]
    first = live.sort_values("second_in_round").groupby("round", sort=True)["tick"].first()
    raw = extract_loadout(get_parser(str(demo_path)), [int(t) for t in first])
    slots = mv.drop_duplicates(["round", "steamid"]).assign(steamid=lambda d: d["steamid"].astype(str))
    slot_of = {(int(r), s): str(sl) for r, s, sl in zip(slots["round"], slots["steamid"], slots["slot"])}
    out: dict[int, dict[str, dict]] = {}
    for rnd, tick in first.items():
        for row in raw[raw["tick"] == tick].itertuples(index=False):
            slot = slot_of.get((int(rnd), row.steamid))
            if slot is None:
                continue
            out.setdefault(int(rnd), {})[slot] = {**_kit(row.inventory), "armor": int(row.armor_value or 0) > 0,
                                                  "helmet": bool(row.has_helmet), "kit": bool(row.has_defuser),
                                                  "money": int(row.balance or 0)}
    return out
