"""Gaps: where a team does not see the other side coming (the gap finder's first step, from layer2_round/side_map.py).

Each round, each side has its map: its own players exact, the enemies as the fog of war allows. A surprise is an enemy
standing where that side's guess for him (the fog, weighted by where enemies usually stand at that time in the other
rounds of every demo given) did not put him. Per region and SIDE_MAP_BIN_SEC of round time, in the team's rounds:
  their CT side   where the attackers stood unexpected by them: a way in to try against them
  their T side    where the defenders stood unexpected by them: a CT play that catches them
Second kind, on their CT side: what they do not watch. Per key area (control_story.key_areas) and SIDE_MAP_BIN_SEC
of round time, each round's share of samples in which their CTs had seen CONTROL_KNOWN_SHARE of the area within
CONTROL_SEEN_SEC, against the other teams' CTs in the same matches (Mann-Whitney over rounds, Benjamini-Hochberg over
every area and time tried): kept when they watch it GAPS_WATCH_GAP less and the test passes GAPS_WATCH_Q.
Each surprise row: the share of the enemy's time there that was a surprise, in how many rounds, and how many of those rounds
the surprised team lost (against its losses on that side overall), and in how many the surprising side killed
within GAPS_KILL_SEC of the first surprise there. Not a tested habit: a lead to check in the rounds.
The walk to spots is left out: the fog cannot know whose spot is where, so the usual spots read as surprises in every
round (the CTs on A at 0:06, in 75 of 75 rounds). Two cuts: the first GAPS_FROM_SEC of a round, and, at any time, an
enemy on his walk from spawn (side_map.spawn_walk: in his first stay in a region he reached no slower than a walk from
his spawn region, a walk that ends by the end of the bin). Measured on the 10 FUT demos (3 Nov 2026), the share of
surprises that are such a walk, per 15 s bin from 0:00: their CT side 72, 51, 22, 15, 7 %; their T side 76, 58, 35,
20, 18 %. So the walk is most of the surprises up to 0:30 (GAPS_FROM_SEC, was 15: the tables led with "Boost 0:15-0:30,
99 % in 10 of 10 rounds", Ts walking down A main to long), and a fifth to a third after it, which the second cut takes
out (it alone left that Boost row at 86 %: Ts who stop in A main arrive slower than a walk). Starting at 0:30 without
it kept five Boost rows from 0:30 to 1:30 on their T side: CTs who walked to boost and stayed there.
"""
from __future__ import annotations

import numpy as np
from scipy.stats import mannwhitneyu

from src import config
from src.data.control import SIDES, RoundControl
from src.layer2_round.control_story import key_areas
from src.layer2_round.model import TRound
from src.layer2_round.side_map import demo_side_maps, surprises, with_habits
from src.layer2_round.stats import benjamini_hochberg
from src.layer3_reads.control_scout import control_by_key


def gaps(bundles: list, t_rounds: list[TRound], ct_rounds: list[TRound], map_name: str) -> dict:
    """{"ct": rows for their CT rounds, "t": rows for their T rounds, ...} (see the module doc); empty without the map."""
    pairs = [x for b in bundles for x in demo_side_maps(b, keep_fog=True).values()]
    if not pairs:
        return {}
    with_habits(pairs, map_name, skip_walk=True)
    by_key = {m.key: m for m, _ in pairs}
    kills = {f"{b.demo_path.stem}:{int(k['round']) + 1}": [] for b in bundles for k in b.kills}
    for b in bundles:
        for k in b.kills:
            kills[f"{b.demo_path.stem}:{int(k['round']) + 1}"].append((float(k["t"]), str(k.get("attacker_side"))))
    out = {"bin": config.SIDE_MAP_BIN_SEC, "min_rounds": config.GAPS_MIN_ROUNDS, "from": config.GAPS_FROM_SEC,
           "kill_sec": config.GAPS_KILL_SEC}
    for name, rounds, side in (("ct", ct_rounds, "CT"), ("t", t_rounds, "T")):
        lost = {r.key: (r.won if side == "CT" else not r.won) for r in rounds if r.won is not None}
        maps = [by_key[r.key] for r in rounds if r.key in by_key]
        rows = [x for x in surprises(maps, side, config.GAPS_MIN_SAMPLES, config.GAPS_MIN_ROUNDS)
                if x["surprise_share"] >= config.GAPS_MIN_SHARE and x["rounds"] >= config.GAPS_MIN_ROUNDS
                and x["from"] >= config.GAPS_FROM_SEC]
        enemy = "T" if side == "CT" else "CT"
        for x in rows:
            x["lost"] = sum(bool(lost.get(k)) for k in x["keys"])
            x["killed"] = sum(any(t0 <= t <= t0 + config.GAPS_KILL_SEC and who == enemy for t, who in kills.get(k, []))
                              for k, t0 in x["first"].items())
            x.pop("first")
        out[name] = rows[: config.GAPS_TOP]
        out[f"{name}_rounds"] = len(maps)
        out[f"{name}_lost"] = sum(bool(lost.get(m.key)) for m in maps)
    out["unwatched"] = unwatched(bundles, t_rounds, ct_rounds, map_name)
    return out


def _watched(rc: RoundControl, area: str) -> dict[int, float]:
    """Time bin -> the share of the round's samples in it in which the CTs had seen enough of `area`."""
    col = rc.regions.index(area)
    seen = rc.known[:, SIDES.index("CT"), col] >= config.CONTROL_KNOWN_SHARE
    bins = (rc.times // config.SIDE_MAP_BIN_SEC).astype(int)
    return {int(b): float(seen[bins == b].mean()) for b in np.unique(bins)}


def unwatched(bundles: list, t_rounds: list[TRound], ct_rounds: list[TRound], map_name: str) -> list[dict]:
    """Key areas and times their CTs watch less than the other teams' CTs in the same matches (see the module doc)."""
    ctl = control_by_key(bundles)
    areas = [a for a in key_areas(map_name)]
    cells = []
    for area in areas:
        mine: dict[int, list[float]] = {}
        field: dict[int, list[float]] = {}
        for rounds, into in ((ct_rounds, mine), (t_rounds, field)):     # their T rounds: the other team defends
            for r in rounds:
                rc = ctl.get(r.key)
                if rc is None or area not in rc.regions:
                    continue
                for b, w in _watched(rc, area).items():
                    into.setdefault(b, []).append(w)
        for b in sorted(set(mine) & set(field)):
            if b * config.SIDE_MAP_BIN_SEC < config.GAPS_FROM_SEC:
                continue
            a, f = mine[b], field[b]
            if min(len(a), len(f)) < config.GAPS_WATCH_MIN_ROUNDS:
                continue
            p = float(mannwhitneyu(a, f, alternative="less").pvalue)
            cells.append({"area": area, "from": b * config.SIDE_MAP_BIN_SEC, "to": (b + 1) * config.SIDE_MAP_BIN_SEC,
                          "them": float(np.mean(a)), "others": float(np.mean(f)), "n": len(a), "n_others": len(f), "p": p})
    passed = benjamini_hochberg([c["p"] for c in cells], config.GAPS_WATCH_Q)
    rows = [c for i, c in enumerate(cells) if i in passed and c["others"] - c["them"] >= config.GAPS_WATCH_GAP]
    return sorted(rows, key=lambda c: c["them"] - c["others"])[: config.GAPS_TOP]
