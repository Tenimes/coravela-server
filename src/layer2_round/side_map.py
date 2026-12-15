"""Each side's map: area control as one side knows it, from its own players (exact) and the fog (the enemies).

Area control (src/data/control.py) labels the map from where everybody really is. A side never sees that: it knows
its own players and what the fog of war (fog.py) allows for each enemy. Per side, fog sample and region, one label
(config.SIDE_MAP_LABELS):
  ours          one of its players is in it, or its fire holds it (CONTROL_HELD), and no enemy is known there
  enemy         an enemy is known in it (the fog gives SIDE_MAP_PIN of him to it) and the side does not hold it
  contested     both
  likely enemy  the enemies' likelihood over it reaches SIDE_MAP_LIKELY
  maybe enemy   an enemy could be in it
  safe          no enemy can be in it, and the side's nearest player is closer to it (walking) than any place an
                enemy could be: the side gets there first
  open          no enemy can be in it now, but one could arrive first
Read against the truth, a "surprise" is an enemy standing outside the side's guess for him: the regions it gave him
more likelihood than his real one already hold SIDE_MAP_EXPECT of it. Against the fog alone, the usual positions
surprise the other side every round: the fog has no habits and spreads each enemy over every floor he could reach
(by floor size). So the gap finder puts the usual game in place of the fog's prior: where the enemies stood at that
time in the OTHER rounds (with_habits). A surprise is then what neither the fog nor the usual game expected.
Counted per region and SIDE_MAP_BIN_SEC of round time, that is the first step of the gap finder. (A team-level
rule, fewer than 0.2 enemies expected in the region, called 65 % of enemy presence a surprise on one demo, 58 %
with the habit: the fog is too wide for an absolute floor. The per-player guess called 32 % for the Ts' map, 27 %
with the habit.)
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from src import config
from src.data.control import RoundControl, demo_control
from src.layer2_round.fog import RoundFog, demo_fog, region_floor, region_walk

SIDES = ("T", "CT")


@dataclass
class SideMap:
    round: int
    regions: list[str]
    times: np.ndarray          # (k,) the fog's samples
    label: np.ndarray          # (k, 2, R) int8 index into config.SIDE_MAP_LABELS, per side (0 = T, 1 = CT)
    mass: np.ndarray           # (k, 2, R) the enemies' likelihood over the region, capped at 1
    enemy: np.ndarray          # (k, 2, R) bool: a living enemy really is there (for scoring only)
    surprise: np.ndarray       # (k, 2, R) bool: ... and one of them is outside the side's guess (SIDE_MAP_EXPECT)
    count: np.ndarray          # (k, 2, R) int8: how many living enemies really are there
    key: str = ""              # "demo stem:round" (the TRound keys, rounds from 1) when read from a demo


def _sides(slots: list[str]) -> np.ndarray:
    return np.array([0 if s.startswith("T") else 1 for s in slots])


def labels(own_held: np.ndarray, pinned: np.ndarray, mass: np.ndarray, own_d: np.ndarray,
           enemy_d: np.ndarray) -> np.ndarray:
    """(R,) labels from per-region inputs (see the module doc); one function for every caller and the tests."""
    names = config.SIDE_MAP_LABELS
    cond = [own_held & pinned, pinned, own_held, mass >= config.SIDE_MAP_LIKELY, mass > 0, own_d < enemy_d]
    pick = ["contested", "enemy", "ours", "likely enemy", "maybe enemy", "safe"]
    return np.select(cond, [names.index(p) for p in pick], default=names.index("open")).astype(np.int8)


def _nearest(rd: np.ndarray, where: np.ndarray) -> np.ndarray:
    """(R,) walking distance from the nearest of the regions in `where` (bool (R,)); inf when there is none."""
    return rd[where].min(axis=0) if where.any() else np.full(rd.shape[1], np.inf, dtype=rd.dtype)


def guess(belief: np.ndarray, habit: np.ndarray | None = None, floor: np.ndarray | None = None) -> np.ndarray:
    """(R,) the side's guess for one enemy: the fog's likelihood `belief`, or, with `habit` (R,: the share of the
    enemies standing in each region then, from other rounds), the habit in place of the fog's prior, which is each
    region's floor (`floor`): likelihood / floor x (habit + SIDE_MAP_HABIT_FLOOR, which keeps a region nobody used
    possible), summing to one again. SIDE_MAP_HABIT_W tempers the swap (1 = full): the fog's likelihood already
    carries some of what the habit knows (its weighting by how long a spot has been reachable), so a full swap counts
    it twice."""
    if habit is None or not habit.sum() > 0:   # no other round had an enemy then: the fog alone
        return belief
    w = config.SIDE_MAP_HABIT_W
    g = belief * ((habit + config.SIDE_MAP_HABIT_FLOOR) / np.maximum(floor, 1.0)) ** w
    return g / g.sum() if g.sum() > 0 else g


def outside_guess(g: np.ndarray, region: int) -> bool:
    """True when `region` is outside the guess `g` (R,): the regions given more than it hold SIDE_MAP_EXPECT of
    the likelihood (a region given nothing is always outside)."""
    return g[region] <= 0 or float(g[g > g[region]].sum()) >= config.SIDE_MAP_EXPECT


def side_map(rf: RoundFog, rc: RoundControl, rd: np.ndarray) -> SideMap:
    """Both sides' maps for one round; `rd` = region walking distances in rf.regions order (fog.region_walk)."""
    k, P, R = rf.belief.shape
    side = _sides(rf.slots)
    ci = np.clip(np.searchsorted(rc.times, rf.times, side="right") - 1, 0, len(rc.times) - 1)
    lab = np.zeros((k, 2, R), dtype=np.int8)
    mass = np.zeros((k, 2, R), dtype=np.float32)
    enemy = np.zeros((k, 2, R), dtype=bool)
    surprise = np.zeros((k, 2, R), dtype=bool)
    count = np.zeros((k, 2, R), dtype=np.int8)
    for n in range(k):
        alive = rf.truth[n] >= 0
        for s in (0, 1):
            foes = np.flatnonzero(side != s)
            b = rf.belief[n, foes]                                       # (E, R) what side s gives each enemy
            mass[n, s] = np.clip(b.sum(axis=0), 0.0, 1.0)
            pinned = (b >= config.SIDE_MAP_PIN).any(axis=0)
            held = (rc.present[ci[n], s] > 0) | (rc.fire[ci[n], s] >= config.CONTROL_HELD)
            mine = np.zeros(R, dtype=bool)
            mine[rf.truth[n, (side == s) & alive]] = True
            could = (b > 0).any(axis=0)
            lab[n, s] = labels(held, pinned, mass[n, s], _nearest(rd, mine), _nearest(rd, could))
            np.add.at(count[n, s], rf.truth[n, foes[alive[foes]]], 1)
    enemy = count > 0
    m = SideMap(rf.round, rf.regions, rf.times, lab, mass, enemy, surprise, count)
    mark_surprises(m, rf)
    return m


def _bins(times: np.ndarray) -> np.ndarray:
    return np.clip((times // config.SIDE_MAP_BIN_SEC).astype(int), 0, config.SIDE_MAP_BINS - 1)


def spawn_walk(rf: RoundFog, rd: np.ndarray) -> np.ndarray:
    """(k, P) bool: the player stands on his walk from spawn: in a region he entered for the first time this round no
    later than a walk (FOG_SILENT_SPEED_U) from his spawn region takes, still in that first stay, and that walk ends
    by the end of the sample's SIDE_MAP_BIN_SEC bin. The fog cannot know whose spot is where, so this is no surprise."""
    out = np.zeros(rf.truth.shape, dtype=bool)
    end = (_bins(rf.times) + 1) * config.SIDE_MAP_BIN_SEC
    for p in range(rf.truth.shape[1]):
        ok = np.flatnonzero(rf.truth[:, p] >= 0)
        if not len(ok):
            continue
        walk = rd[rf.truth[ok[0], p]] / config.FOG_SILENT_SPEED_U         # (R,) seconds from his spawn region
        entered, cur, direct = set(), -1, False
        for n in ok:
            r = rf.truth[n, p]
            if r != cur:
                cur, direct = r, r not in entered and rf.times[n] <= walk[r]
                entered.add(r)
            out[n, p] = direct and walk[r] <= end[n]
    return out


def mark_surprises(m: SideMap, rf: RoundFog, habit: np.ndarray | None = None, floor: np.ndarray | None = None,
                   skip: np.ndarray | None = None) -> None:
    """Set m.surprise: a living enemy outside the side's guess for him (`guess`, `outside_guess`), from the fog alone
    or, with `habit` ((2, SIDE_MAP_BINS, R), from OTHER rounds) and `floor`, from the fog and the usual game. Players
    marked in `skip` ((k, P) bool, e.g. spawn_walk) are never a surprise."""
    side, bins = _sides(rf.slots), _bins(rf.times)
    m.surprise[:] = False
    for n in range(len(rf.times)):
        for p in np.flatnonzero(rf.truth[n] >= 0):
            if skip is not None and skip[n, p]:
                continue
            s, r = 1 - side[p], rf.truth[n, p]
            g = guess(rf.belief[n, p], None if habit is None else habit[s, bins[n]], floor)
            m.surprise[n, s, r] |= outside_guess(g, r)


def habit_counts(m: SideMap) -> tuple[np.ndarray, np.ndarray]:
    """(enemies counted in each region (2, B, R), living enemies counted (2, B)) over one round's samples, per time
    bin: their ratio is where an enemy usually stands."""
    B, R = config.SIDE_MAP_BINS, len(m.regions)
    cnt, tot = np.zeros((2, B, R)), np.zeros((2, B))
    b = _bins(m.times)
    for s in (0, 1):
        np.add.at(cnt[s], b, m.count[:, s].astype(float))
        np.add.at(tot[s], b, m.count[:, s].sum(axis=1).astype(float))
    return cnt, tot


def with_habits(pairs: list[tuple[SideMap, RoundFog]], map_name: str, skip_walk: bool = False) -> None:
    """Re-mark every round's surprises against the fog weighted by the usual game: where the enemies stood at that
    time in the OTHER rounds of `pairs` (leave one round out); `skip_walk`: an enemy on his walk from spawn
    (spawn_walk) is no surprise."""
    floor, walk = region_floor(map_name), region_walk(map_name)
    if floor is None or walk is None:
        return
    counts = [habit_counts(m) for m, _ in pairs]
    cnt = sum(c for c, _ in counts)
    tot = sum(t for _, t in counts)
    for (m, rf), (c, t) in zip(pairs, counts):
        rest = np.maximum(tot - t, 1.0)[:, :, None]
        mark_surprises(m, rf, (cnt - c) / rest, floor, spawn_walk(rf, walk[1]) if skip_walk else None)


def side_maps(control: dict[int, RoundControl], fog: dict[int, RoundFog], map_name: str,
              keep_fog: bool = False) -> dict[int, SideMap]:
    """Every round's side maps from its area control and fog (the fog alone marks the surprises); `keep_fog`
    gives (map, fog) pairs instead, for with_habits across demos."""
    walk = region_walk(map_name)
    if walk is None:
        return {}
    regions, rd = walk
    out = {}
    for rnd, rf in fog.items():
        if rnd in control and rf.regions == regions:
            m = side_map(rf, control[rnd], rd)
            out[rnd] = (m, rf) if keep_fog else m
    return out


def demo_side_maps(bundle, rounds: list[int] | None = None, keep_fog: bool = False) -> dict[int, SideMap]:
    """`side_maps` of one demo (from its cached area control and fog), keyed "demo stem:round" like the TRounds."""
    out = side_maps(demo_control(bundle, rounds), demo_fog(bundle, rounds), bundle.map_name, keep_fog)
    for rnd, x in out.items():
        (x[0] if keep_fog else x).key = f"{bundle.demo_path.stem}:{rnd + 1}"
    return out


def score(maps: list[SideMap]) -> dict:
    """Against the truth, per side: per label, its samples and how often a real enemy was in the region; the share
    of real enemy presence that was a surprise."""
    out = {}
    for s, name in enumerate(SIDES):
        lab = np.concatenate([m.label[:, s].ravel() for m in maps])
        enemy = np.concatenate([m.enemy[:, s].ravel() for m in maps])
        hit = np.concatenate([m.surprise[:, s].ravel() for m in maps])
        per = {}
        for i, label in enumerate(config.SIDE_MAP_LABELS):
            sel = lab == i
            per[label] = {"samples": int(sel.sum()), "enemy_there": float(enemy[sel].mean()) if sel.any() else None}
        present = int(enemy.sum())
        surprise = int(hit.sum())
        out[name] = {"labels": per, "enemy_samples": present, "surprises": surprise,
                     "surprise_share": surprise / present if present else None}
    return out


def surprises(maps: list[SideMap], side: str, min_samples: int = 40, min_rounds: int = 3) -> list[dict]:
    """Where `side` was surprised: per region and SIDE_MAP_BIN_SEC of round time with a real enemy in it for
    `min_samples` fog samples or more, in `min_rounds` rounds or more, the share of those samples that were
    surprises, the rounds ("keys": SideMap.key, else the round number) with one and when it first came in each
    ("first": round -> seconds). Most surprising first."""
    s = SIDES.index(side)
    seen, hit, rounds, rounds_in = defaultdict(int), defaultdict(int), defaultdict(set), defaultdict(set)
    first: dict[tuple, dict] = defaultdict(dict)
    for m in maps:
        bins, rid = _bins(m.times), m.key or m.round
        n, r = np.nonzero(m.enemy[:, s])
        for ni, ri in zip(n, r):
            key = (m.regions[ri], int(bins[ni]))
            seen[key] += 1
            rounds_in[key].add(rid)
            if m.surprise[ni, s, ri]:
                hit[key] += 1
                rounds[key].add(rid)
                first[key].setdefault(rid, float(m.times[ni]))
    rows = [{"region": reg, "from": b * config.SIDE_MAP_BIN_SEC, "to": (b + 1) * config.SIDE_MAP_BIN_SEC,
             "enemy_samples": seen[(reg, b)], "surprise_share": hit[(reg, b)] / seen[(reg, b)],
             "rounds": len(rounds[(reg, b)]), "rounds_in": len(rounds_in[(reg, b)]),
             "keys": sorted(rounds[(reg, b)], key=str), "first": first[(reg, b)]}
            for reg, b in seen if seen[(reg, b)] >= min_samples and len(rounds_in[(reg, b)]) >= min_rounds]
    return sorted(rows, key=lambda x: -x["surprise_share"])


def main(argv: list[str] | None = None) -> int:
    import argparse
    import glob
    from src.pipeline import load_demo_bundle
    ap = argparse.ArgumentParser(description="Each side's map against the truth, and where each side was surprised.")
    ap.add_argument("demos", nargs="+")
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--fog-only", action="store_true", help="surprises against the fog alone, without the usual game")
    a = ap.parse_args(argv)
    pairs, maps_of = [], set()
    for pattern in a.demos:
        for path in sorted(glob.glob(pattern)) or [pattern]:
            bundle = load_demo_bundle(path)
            maps_of.add(bundle.map_name)
            pairs += list(demo_side_maps(bundle, keep_fog=True).values())
    if not a.fog_only and len(maps_of) == 1:
        with_habits(pairs, maps_of.pop())
    maps = [m for m, _ in pairs]
    for side, sc in score(maps).items():
        print(f"\n{side}'s map over {len(maps)} rounds: a real enemy in the region, per label")
        for label, v in sc["labels"].items():
            there = "-" if v["enemy_there"] is None else f"{100 * v['enemy_there']:.1f} %"
            print(f"  {label:<13} {v['samples']:>9}  {there}")
        print(f"  surprises: {sc['surprises']} of {sc['enemy_samples']} enemy samples "
              f"({100 * (sc['surprise_share'] or 0):.1f} %)")
        for row in surprises(maps, side)[: a.top]:
            print(f"    {row['region']:<18} {row['from']:>4.0f}-{row['to']:<4.0f}s  "
                  f"{100 * row['surprise_share']:5.1f} % of {row['enemy_samples']} samples; surprised in {row['rounds']} "
                  f"of {row['rounds_in']} rounds")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
