"""The three levels of Y (designs/indicators_design.md, section 3), each searched on its own with the same rules:

  fine    the round's formation type at the formation page's lambda (formation_types.py);
  coarse  the type's FAMILY, from its medoid's setup formation (every counted player, the dead at their role's spot):
          a stack when INDICATOR_FAMILY_STACK_MIN or more of them stand in one editor group's areas ("A stack",
          "B stack", "Mid/split"), else "default spread" when each of A, B and Mid holds one, else "other" (players
          left in spawn, two groups only). A stack's name adds its group's areas holding INDICATOR_FAMILY_AREA_SHARE
          of the family's players there ("B stack (Ramp/Cave)"). A round in no type (a one-off) gets the family of
          its own setup formation by the same rule, so every round has a family;
  site    the round's outcome: its plant site, else no plant.
Each level has its eco split (`eco_split`, "<level>_eco"): the same Ys for the rounds where the other side saw only
pistols by the first duel (perceived.py's "shown"), every other round in no Y (it counts in n_X, never in k). The
buy signs ("shown", "weapon") are left out there: they define the split.

Circular indicators are left out per (X, Y): a death of a scouted player in an area that writes Y cannot predict Y,
since formation_setup counts the dead at their role's spot. Fine: the areas of the type's medoid setup; coarse: the
areas the family's rule counts (a stack: its editor group's areas; default spread: every A, B and Mid area; other:
none). The site level keeps them."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from src import config
from src.layer2_round.tactical_map import load_tactical_map
from src.layer3_reads.playmatch.formation import area_names

LEVELS = ("fine", "coarse", "site")
STACKS = {"A": "A stack", "B": "B stack", "Mid": "Mid/split"}
SPREAD, OTHER = "default spread", "other"
NO_PLANT = "no plant"
SITE_YS = ("A", "B", NO_PLANT)


@dataclass
class Level:
    """One level's Ys: `names`, per round its Y index (`y`, -1: none), per Y the areas of its setup formation
    (`areas`, for the circularity rule; empty at the site level) and, for the coarse level, its types (`types`)."""
    name: str
    names: list[str]
    y: list[int]
    areas: list[frozenset[str]]
    types: list[list[int]] = field(default_factory=list)
    keys: list[str] = field(default_factory=list)            # the coarse level: each Y's family key (STACKS, ...)
    parents: list[int] = field(default_factory=list)         # each Y's Y one level up (fine: its family; variant: its type)


def area_groups(map_name: str) -> dict[str, str]:
    """Formation area -> the editor group (A / B / Mid / spawn) most of its regions are in."""
    tmap = load_tactical_map(map_name)
    votes: dict[str, Counter] = {}
    for region, area in area_names(tmap).items():
        votes.setdefault(area, Counter())[tmap.group_of(region)] += 1
    return {a: c.most_common(1)[0][0] for a, c in votes.items()}


def shape(counts: list[int], areas: list[str], groups: dict[str, str]) -> str:
    """A setup formation's family key: a STACKS group, SPREAD or OTHER (the module doc's rule)."""
    by = Counter()
    for a, c in zip(areas, counts):
        by[groups.get(a, "")] += c
    g = max(STACKS, key=lambda k: by[k])
    if by[g] >= config.INDICATOR_FAMILY_STACK_MIN:
        return g
    return SPREAD if all(by[k] for k in STACKS) else OTHER


def _setup_areas(counts: list[int], areas: list[str]) -> frozenset[str]:
    return frozenset(a for a, c in zip(areas, counts) if c)


def fine(type_of: list[int], names: list[str], setups: list[list[int]], areas: list[str]) -> Level:
    """`type_of` per round, `names` and `setups` (the medoid's counts per area) per type."""
    return Level("fine", list(names), list(type_of), [_setup_areas(s, areas) for s in setups])


def coarse(type_of: list[int], setups: list[list[int]], own: list[list[int]], areas: list[str],
           groups: dict[str, str]) -> Level:
    """The types merged into families by `shape`, in the order A, B, Mid, spread, other (empty families dropped). A
    round is read by its type's medoid setup (`setups` per type); a round in no type by its own (`own` per round)."""
    read = [setups[t] if t >= 0 else own[i] for i, t in enumerate(type_of)]
    keys = [shape(s, areas, groups) for s in read]
    order = [k for k in (*STACKS, SPREAD, OTHER) if k in keys]
    y = [order.index(k) for k in keys]
    names = [_family_name(f, [s for s, k in zip(read, keys) if k == f], areas, groups) for f in order]
    types = [[t for t, s in enumerate(setups) if shape(s, areas, groups) == f] for f in order]
    return Level("coarse", names, y, [_counted(f, areas, groups) for f in order], types, list(order))


def _counted(key: str, areas: list[str], groups: dict[str, str]) -> frozenset[str]:
    """The areas a family's rule counts: a stack's group, every stack group for the spread, none for other."""
    use = (key,) if key in STACKS else tuple(STACKS) if key == SPREAD else ()
    return frozenset(a for a in areas if groups.get(a) in use)


def _family_name(key: str, setups: list[list[int]], areas: list[str], groups: dict[str, str]) -> str:
    """A stack named with its group's areas holding INDICATOR_FAMILY_AREA_SHARE of the family's players there
    (over its rounds' setups), most first."""
    if key not in STACKS:
        return key
    held = Counter()
    for s in setups:
        held.update({a: c for a, c in zip(areas, s) if c and groups.get(a) == key})
    total = sum(held.values()) or 1
    top = [a for a, c in held.most_common() if c / total >= config.INDICATOR_FAMILY_AREA_SHARE]
    return f"{STACKS[key]} ({'/'.join(top)})" if top else STACKS[key]


VARIANT = " | "        # a variant's name: "<its type's name> | <the rounds' own setup>"


def variant(type_of: list[int], names: list[str], own_words: list[str], own_counts: list[list[int]],
            areas: list[str]) -> Level:
    """The finest level, under the exact setup (the Y tree: family -> exact setup -> setup variant): the rounds of a
    type grouped by their OWN setup (a type is the rounds within lambda of its medoid, so its members can stand a
    little differently: "4 A Main + 1 Split" holds rounds set up as "4 A Main, 1 Outside A"). A variant is kept when
    it has 2 or more rounds and is not the whole type; a round in no kept variant has none (-1). Routes are not split
    (a variant whose setup is the type's own is the type)."""
    groups: dict[tuple[int, str], list[int]] = {}
    for i, (t, w) in enumerate(zip(type_of, own_words)):
        if t >= 0:
            groups.setdefault((t, w), []).append(i)
    size = {t: sum(1 for x in type_of if x == t) for t in set(type_of) if t >= 0}
    kept = sorted((k for k, ids in groups.items() if 2 <= len(ids) < size[k[0]]), key=lambda k: (k[0], k[1]))
    y = [-1] * len(type_of)
    for v, k in enumerate(kept):
        for i in groups[k]:
            y[i] = v
    shapes = [frozenset(a for a, c in zip(areas, own_counts[groups[k][0]]) if c) for k in kept]
    return Level("variant", [f"{names[t]}{VARIANT}{w}" for t, w in kept], y, shapes, parents=[t for t, _ in kept])


def eco_split(level: Level, eco: list[bool]) -> Level:
    """The level's Ys for the eco rounds only (module doc)."""
    return Level(f"{level.name}_eco", list(level.names), [y if e else -1 for y, e in zip(level.y, eco)],
                 list(level.areas), [list(t) for t in level.types], list(level.keys))


def field_y(level: Level, field_type: list[int], setups: list[list[int]], plants: list[str | None], areas: list[str],
            groups: dict[str, str], words: list[str] | None = None, type_names: list[str] | None = None) -> list[int]:
    """The other teams' rounds read at a level of the scouted team's Ys: the exact setup, the type whose medoid the
    round is within lambda of (formation_result.field_types; approximate); its variant, that type with the round's own
    setup (`words`) when the team has that variant; the family, its own setup by the same rule (`shape`), -1 when the
    team has no such family; the site, its plant."""
    if level.name == "fine":
        return list(field_type)
    if level.name == "variant":
        at = {n: i for i, n in enumerate(level.names)}
        return [at.get(f"{type_names[t]}{VARIANT}{w}", -1) if t >= 0 else -1 for t, w in zip(field_type, words or [])]
    if level.name == "coarse":
        return [level.keys.index(k) if (k := shape(s, areas, groups)) in level.keys else -1 for s in setups]
    return site(plants).y


def buy_blocked(level: Level, keys: list[str]) -> dict[str, set[int]]:
    """An eco split's circular pairs: every buy sign (keys of "shown" and "weapon", and their absences) against
    every Y."""
    ys = set(range(len(level.names)))
    return {k: ys for k in keys if k.removeprefix("absent:").split(":", 1)[0] in ("shown", "weapon")}


def site(plants: list[str | None]) -> Level:
    """The round's plant site, else no plant."""
    return Level("site", list(SITE_YS), [SITE_YS.index(p) if p in SITE_YS else SITE_YS.index(NO_PLANT)
                                         for p in plants], [frozenset()] * len(SITE_YS))


def death_area(ind_id: str, variant: str, side: str) -> str | None:
    """The area of a scouted player's death the indicator names (tree.py's first kill: side @ area [@ by t]; by name,
    first_death: side @ player @ area [@ by t]), else None."""
    parts = variant.split(" @ ")
    if ind_id == "first_death":
        return parts[2] if len(parts) >= 3 and parts[0] == side else None
    return parts[1] if ind_id == "first_kill" and len(parts) >= 2 and parts[0] == side else None


def blocked(level: Level, deaths: dict[str, str]) -> dict[str, set[int]]:
    """Indicator key -> the Ys of this level it may not predict: its death's area is in their setup formation."""
    out = {}
    for key, area in deaths.items():
        ys = {i for i, a in enumerate(level.areas) if area in a}
        if ys:
            out[key] = ys
    return out
