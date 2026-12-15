"""The round story: one T round told as phases, with every grenade in it.

  control   a T HELD an area (Mid, a CT-side mid region such as Top Middle, an entrance such as Cave or Ramp,
            a site) for TACTICS_STORY_CONTROL_SEC: stood in it, moving less than TACTICS_STORY_HOLD_DISP_U over
            TACTICS_STORY_HOLD_WINDOW_SEC (walking through on the way out of spawn is not a hold). Who held it,
            the grenades thrown for it (from it, or landing in it or in what it looks onto), the enemies they
            blinded, the kills and deaths there, and who cleared it (below)
  first     the other site worked before the attempt (reading.prior: utility, pressure, contact or a hit there,
            not mere positions): who was there, and every grenade thrown onto that site meanwhile
  commit    where each player stood at the commit: lurkers, the pack, players coming from another entrance
  execute   the grenades thrown into the attacked site and its entrances around the commit
  other     grenades that fit no phase (post-plant, a lone smoke elsewhere) are still listed, never dropped

The two-line reading (report.py) summarises; the story is the order of events a coach checks against the
replay. Areas come from the map's zones (mid, T entrances by name, sites), so no map is hardcoded. Facts
only: "held", "went in", "cleared" and "blinded" are positions and events, never intent.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np

from src import config
from src.data.site_geometry import SiteZones
from src.layer2_round.lineups import Throw, Token
from src.layer2_round.model import Contact, Grenade, TRound
from src.layer2_round.round_roles import Roles
from src.layer2_round.site_hits import Episode
from src.layer2_round.tactical_map import FAR, SITES, TacticalMap
from src.layer2_round.round_timeline import Timeline

if TYPE_CHECKING:
    from src.layer2_round.before_hit import Prior

MID_AREA = "Mid"


@dataclass(frozen=True)
class StoryGrenade:
    kind: str
    number: int | None              # the team's lineup number for this kind (None: not a recurring lineup)
    thrower: str | None
    throw_region: str
    land_region: str
    throw_t: float
    land_t: float
    blinded: tuple[tuple[str, float], ...] = ()     # (enemy, seconds) blinded by this flash
    throw_xy: tuple[float, float] | None = None     # game units (drawing on the scouting radar)
    land_xy: tuple[float, float] | None = None


@dataclass
class Phase:
    kind: str                       # "control" / "first" (the other site worked before) / "execute"
    area: str
    t0: float
    t1: float
    players: list[str] = field(default_factory=list)       # who held the area, first in first
    grenades: list[StoryGrenade] = field(default_factory=list)
    kills: list[Contact] = field(default_factory=list)     # our kills in the area
    deaths: list[Contact] = field(default_factory=list)    # our deaths in the area
    cleared_by: str | None = None                          # the T who won the area from a CT (kill, or held it after one)
    supported_by: str | None = None                        # the teammate whose flash popped just before he went in
    contested: bool | None = None                          # a CT was there or fought for it; None: no CT data
    fake: str | None = None                                # a "first" step: which fake (before_hit.fake_kind)


@dataclass(frozen=True)
class Spot:
    players: tuple[str, ...]
    place: str                      # an area or region name
    how: str                        # "pack" / "from" (another entrance of the site) / "lurk" / "elsewhere"


@dataclass
class RoundStory:
    phases: list[Phase] = field(default_factory=list)       # control phases in time order
    commit_t: float | None = None
    site: str | None = None
    spots: list[Spot] = field(default_factory=list)         # positions at the commit
    slots: tuple[str, ...] = ()                              # each living player's region at the commit (plays.py)
    execute: Phase | None = None
    other: list[StoryGrenade] = field(default_factory=list)
    plant_t: float | None = None
    post_spots: list[Spot] = field(default_factory=list)    # positions TACTICS_STORY_POSTPLANT_SEC after the plant
    post_kills: list[Contact] = field(default_factory=list)  # our kills and deaths after the plant


# ── areas ────────────────────────────────────────────────────────────────────

def story_areas(z: SiteZones, hop: Callable[[str, str], int]) -> dict[str, frozenset[str]]:
    """Area name -> its regions: Mid (the mid regions at least as near T spawn as CT spawn), each CT-side mid
    region on its own (Top Middle, Connector: taking one is a different claim from standing in Middle), each T
    entrance (with the regions printed as it), each site. `hop(a, b)` = steps on the region graph."""
    def steps(region: str, zone: frozenset[str]) -> int:
        return min((hop(region, x) for x in zone), default=FAR)

    t_side = {r for r in z.mid if steps(r, z.spawn_t) <= steps(r, z.spawn_ct)}
    areas: dict[str, set[str]] = {MID_AREA: t_side, **{r: {r} for r in z.mid - t_side}}
    for s in SITES:
        for region in z.entry[s]:
            areas.setdefault(z.entry_name.get(region, region), set()).add(region)
        areas[f"{s} site"] = set(z.site[s])
    return {name: frozenset(regions) for name, regions in areas.items() if regions}


def area_of(areas: dict[str, frozenset[str]], region: str) -> str | None:
    return next((name for name, regions in areas.items() if region in regions), None)


def site_areas(areas: dict[str, frozenset[str]], z: SiteZones, site: str) -> set[str]:
    """The site's own area and its T entrances."""
    return {name for name, regions in areas.items() if regions <= z.door[site]}


def execute_regions(tl: Timeline, site: str) -> set[str]:
    """Where an execute's grenades land: the site and its T entrances, its CT-side entrances, and any region
    within TACTICS_STORY_EXEC_HOPS of the site that is not part of the other site's door (B Short, B Long)."""
    return site_target_regions(tl.z, tl.geo.tmap, site)


def site_target_regions(z: SiteZones, tmap: TacticalMap, site: str) -> set[str]:
    """execute_regions without a round: from the map's zones (plays.py uses it for a play's utility)."""
    other = z.door[SITES[1] if site == SITES[0] else SITES[0]]
    near = {n for n in tmap.names if tmap.site_hops(n, site) <= config.TACTICS_STORY_EXEC_HOPS and n not in other}
    return set(z.door[site]) | set(z.ct_entry[site]) | near


# ── the story ────────────────────────────────────────────────────────────────

def build_story(tl: Timeline, throws: list[Throw], tokens: dict[str, Token], main: Episode | None,
                commit_t: float | None, roles: Roles | None, prior: Prior | None = None) -> RoundStory:
    r, z = tl.r, tl.z
    areas = story_areas(z, tl.geo.tmap.hop)
    cut = (commit_t if commit_t is not None else main.door_t) if main is not None else r.end_t
    numbers = lineup_numbers(tokens)
    rest = [_story_grenade(r, g, tl, throws, numbers) for g in r.grenades]
    story = RoundStory()
    if main is not None:      # the execute first: a smoke into Ramp at the commit is the execute, not Ramp control
        story.commit_t, story.site = cut, main.site
        story.spots = commit_spots(tl, areas, main.site, cut, roles)
        i = tl.index(cut)
        story.slots = tuple(sorted(str(tl.regions[k, i]) for k, p in enumerate(tl.players)
                                   if tl.counted[k, i] and r.alive[p][i]))
        story.execute, rest = _execute(rest, tl, main, cut)
    first, rest = _first(tl, prior, rest)
    phases = _control_phases(tl, areas, cut)
    if main is not None:      # holds at the attacked site's entrances just before the commit are the execute's approach
        approach = site_areas(areas, z, main.site)
        phases = [ph for ph in phases
                  if not (ph.area in approach and ph.t0 >= cut - config.TACTICS_STORY_EXEC_LEAD_SEC)]
    if first is not None:     # holds at the other site's door during its "first" step are that step, not a line of their own
        door = tl.z.door[prior.site]
        lead = config.TACTICS_STORY_UTIL_LEAD_SEC
        phases = [ph for ph in phases if not (areas[ph.area] <= door and ph.t0 <= first.t1 and ph.t1 >= first.t0 - lead)]
    story.other = _assign(tl, phases, rest, areas, cut)
    for ph in phases:
        _events(tl, ph, areas[ph.area])
    story.phases = sorted([ph for ph in phases if _notable(ph)] + ([first] if first else []), key=lambda ph: ph.t0)
    if main is not None and r.plant is not None:
        _post_plant(tl, story, areas)
    return story


def _notable(ph: Phase) -> bool:
    """A hold worth a line: utility, a fight, two players, or a long stay (a walk through Mid is not)."""
    return bool(ph.grenades or ph.kills or ph.deaths or len(ph.players) >= 2
                or ph.t1 - ph.t0 >= config.TACTICS_STORY_HOLD_SEC)


def lineup_numbers(tokens: dict[str, Token]) -> dict[str, int]:
    """token id -> its number among the team's lineups of that kind (most thrown first, then by name), so the
    same lineup keeps its number across rounds: "flash #1" is the team's most thrown flash lineup."""
    out: dict[str, int] = {}
    for kind in sorted({t.kind for t in tokens.values()}):
        ranked = sorted((t for t in tokens.values() if t.kind == kind), key=lambda t: (-t.rounds, t.id))
        out |= {t.id: i + 1 for i, t in enumerate(ranked)}
    return out


def _story_grenade(r: TRound, g: Grenade, tl: Timeline, throws: list[Throw], numbers: dict[str, int]) -> StoryGrenade:
    token = next((t.token for t in throws if t.thrower == g.thrower and abs(t.throw_t - g.throw_t) < 1e-6), None)
    tmap = tl.geo.tmap
    thrown_at = tmap.throw_region(g) if g.throw_known else "?"
    window = config.TACTICS_STORY_BLIND_MATCH_SEC
    blinded = tuple((b.victim, b.dur) for b in r.blinds
                    if g.kind == "flash" and b.thrower == g.thrower and abs(b.t - g.land_t) <= window)
    return StoryGrenade(g.kind, numbers.get(token) if token else None, g.thrower, thrown_at,
                        tmap.land_region(g), g.throw_t, g.land_t, blinded,
                        g.throw_xy if g.throw_known else None, g.land_xy)


def holding(tl: Timeline) -> np.ndarray:
    """(k, n) a living player is holding still: he moved at most STORY_HOLD_DISP_U between half a
    STORY_HOLD_WINDOW_SEC before and after the sample (a jiggle peek stays inside it, running through does not)."""
    h = max(1, tl.samples(config.TACTICS_STORY_HOLD_WINDOW_SEC) // 2)
    n = len(tl.times)
    out = np.zeros((len(tl.players), n), dtype=bool)
    lo, hi = np.clip(np.arange(n) - h, 0, n - 1), np.clip(np.arange(n) + h, 0, n - 1)
    for k, p in enumerate(tl.players):
        xy = tl.r.pos[p][:, :2] if p in tl.r.pos else None
        if xy is None:
            continue
        live = tl.r.alive[p] & tl.r.present.get(p, tl.r.alive[p])
        out[k] = live & (np.hypot(*(xy[hi] - xy[lo]).T) <= config.TACTICS_STORY_HOLD_DISP_U)
    return out


def _control_phases(tl: Timeline, areas: dict[str, frozenset[str]], cut: float) -> list[Phase]:
    """Every hold of every area that started before the cut (the commit, or the round end), in time order."""
    out = []
    last = tl.index(cut)
    still = holding(tl)
    for name, regions in areas.items():
        inside = tl.in_zone(regions) & still
        mask = inside.any(axis=0)
        mask[last + 1:] = False
        for a, b in tl.runs(mask, config.TACTICS_STORY_CONTROL_SEC, config.TACTICS_STORY_MERGE_SEC):
            first_in = [int(np.argmax(inside[k, a:b + 1])) for k in range(len(tl.players))]
            held = sorted((k for k in range(len(tl.players)) if inside[k, a:b + 1].any()), key=lambda k: first_in[k])
            out.append(Phase("control", name, float(tl.times[a]), float(tl.times[b]), [tl.players[k] for k in held]))
    return sorted(out, key=lambda ph: (ph.t0, ph.area))


def _assign(tl: Timeline, phases: list[Phase], grenades: list[StoryGrenade], areas: dict[str, frozenset[str]],
            cut: float) -> list[StoryGrenade]:
    """Each grenade thrown before the cut joins one hold, by the move it served, in this order:
      1. landing in a held area, up to STORY_UTIL_LEAD_SEC before the hold or during it (Krabeni's flash into
         Cave belongs to Cave control even when he threw it from Mid)
      2. thrown by a player of a hold, from that area, during it (Ramp players smoking B Short work Ramp)
      3. landing where a hold looks onto: the regions next to it, and for an entrance its site's execute
         regions (a T-spawn smoke onto Top Middle blinds the CTs looking at Middle)
    The rest are returned in time order (they are still printed)."""
    lead = config.TACTICS_STORY_UTIL_LEAD_SEC
    looks = {ph.area: _looks_onto(tl, areas[ph.area]) for ph in phases}
    rest = []
    for g in grenades:
        live = [ph for ph in phases if g.throw_t <= cut and ph.t0 - lead <= g.land_t and g.throw_t <= ph.t1]
        home = (next((ph for ph in live if g.land_region in areas[ph.area]), None)
                or next((ph for ph in live if g.thrower in ph.players and g.throw_region in areas[ph.area]
                         and g.throw_t >= ph.t0), None)
                or next((ph for ph in live if g.land_region in looks[ph.area]), None))
        if home is None:
            rest.append(g)
        else:
            home.grenades.append(g)
    return rest


def _neighbours(tl: Timeline, regions: frozenset[str]) -> set[str]:
    tmap = tl.geo.tmap
    return {n for n in tmap.names if n not in regions and any(tmap.hop(n, r) <= 1 for r in regions)}


def _looks_onto(tl: Timeline, regions: frozenset[str]) -> set[str]:
    """Regions one step from the area, plus the execute regions of a site whose entrance it is."""
    near = _neighbours(tl, regions)
    for s in SITES:
        if regions <= tl.z.entry[s]:
            near |= execute_regions(tl, s)
    return near


def _first(tl: Timeline, prior: Prior | None, rest: list[StoryGrenade]) -> tuple[Phase | None, list[StoryGrenade]]:
    """The other site worked before the attempt (a prior graded above mere positions): who stood in its
    execute regions meanwhile and every grenade landing there from STORY_UTIL_LEAD_SEC before it until they
    left. A fake and a plan change read the same here: the story says what happened, not why."""
    # a "contact" prior (one opening death in that site's staging) still prints: it is what happened there.
    # plays (TACTICS_PLAY_FIRST_IGNORE) do not let it make a different play: it is not working the site
    if prior is None or prior.grade == "position":
        return None, rest
    zone = execute_regions(tl, prior.site)
    i0, i1 = tl.index(prior.t0), tl.index(prior.t1) + 1
    there = tl.in_zone(frozenset(zone))[:, i0:i1].any(axis=1)
    players = [p for k, p in enumerate(tl.players) if there[k]]
    lo = prior.t0 - config.TACTICS_STORY_UTIL_LEAD_SEC
    picked = [g for g in rest if lo <= g.land_t <= prior.t1 and g.land_region in zone]
    return (Phase("first", f"{prior.site} site", prior.t0, prior.t1, players, picked, fake=prior.fake),
            [g for g in rest if g not in picked])


def _execute(rest: list[StoryGrenade], tl: Timeline, main: Episode, cut: float
             ) -> tuple[Phase | None, list[StoryGrenade]]:
    """The grenades landing at the attacked site (execute_regions), thrown from STORY_EXEC_LEAD_SEC before the
    commit until the attempt ended (or the plant: post-plant grenades are not the execute)."""
    targets = execute_regions(tl, main.site)
    lo = cut - config.TACTICS_STORY_EXEC_LEAD_SEC
    hi = min(main.t_end, tl.r.plant[0]) if tl.r.plant is not None else main.t_end
    picked = [g for g in rest if lo <= g.throw_t <= hi and g.land_region in targets]
    if not picked:
        return None, rest
    left = [g for g in rest if g not in picked]
    return Phase("execute", f"{main.site} site", picked[0].throw_t, main.t_end, grenades=picked), left


def _events(tl: Timeline, ph: Phase, regions: frozenset[str]) -> None:
    """Kills and deaths in the area during the hold, whether a CT contested it, and who cleared it.

    Cleared = the CT holding the area is gone and the T is still there: the T who killed a CT standing in the
    area or in what it watches (watch_regions: Top Middle for Mid), alive STORY_CLEAR_SEC after the kill, with
    (given CT tracks) no living CT left in the area or its watch regions by then; else, with CT tracks, the first
    holder still alive after the last CT inside left or died. An area no CT was in is never "cleared"."""
    r = tl.r
    span = [c for c in r.contacts if ph.t0 <= c.t <= ph.t1 + config.TACTICS_STORY_CONTROL_SEC and c.region in regions]
    ph.kills = [c for c in span if c.kind == "kill"]
    ph.deaths = [c for c in span if c.kind == "death"]
    watch = regions | watch_regions(tl, regions)
    ph.contested = _ct_evidence(tl, ph, regions, watch)
    if not ph.players:
        return
    won = [c for c in ph.kills if _victim_region(tl, c) in watch and _held_after(tl, c.player, c.t, watch)]
    gone = _ct_left(tl, ph, regions)
    if won:
        ph.cleared_by = won[0].player
    elif gone is not None:
        ph.cleared_by = next((p for p in ph.players if (r.death_t(p) or float("inf")) > gone), None)
    if ph.cleared_by is not None:
        support = [g for g in ph.grenades if g.kind == "flash" and g.thrower not in (None, ph.cleared_by)
                   and ph.t0 - config.TACTICS_STORY_SUPPORT_SEC <= g.land_t <= ph.t0 + config.TACTICS_STORY_CLEAR_SEC]
        ph.supported_by = support[-1].thrower if support else None


def watch_regions(tl: Timeline, regions: frozenset[str]) -> set[str]:
    """The CT-side regions next to the area that are neither a site nor a T entrance: where the CT who holds the
    area stands (Top Middle for Mid). Ramp, Cave or A Main watch nothing beyond themselves: killing a CT on
    B Frontside from Ramp is a fight for the site, not Ramp cleared."""
    z, tmap = tl.z, tl.geo.tmap

    def steps(region: str, zone: frozenset[str]) -> int:
        return min((tmap.hop(region, x) for x in zone), default=FAR)

    t_entries = z.entry[SITES[0]] | z.entry[SITES[1]]
    return {n for n in _neighbours(tl, regions) if n not in t_entries and tmap.site_of_region(n) is None
            and steps(n, z.spawn_ct) < steps(n, z.spawn_t)}


def _held_after(tl: Timeline, player: str, t: float, watch: set[str]) -> bool:
    """The killer was alive STORY_CLEAR_SEC after the kill and (with CT tracks) no living CT stood in the area or
    its watch regions by then: one kill of two CTs, then dying to the second, cleared nothing."""
    later = t + config.TACTICS_STORY_CLEAR_SEC
    died = tl.r.death_t(player)
    if died is not None and died <= later:
        return False
    ct = tl.r.ct
    if ct is None or not ct.players:
        return True
    i = tl.index(min(later, tl.r.end_t))
    return not any(ct.alive[p][i] and str(ct.regions[p][i]) in watch for p in ct.players)


def _victim_region(tl: Timeline, kill: Contact) -> str:
    """Where the killed CT stood (his death record in the CT tracks); the killer's region without CT tracks. A T
    in Middle who kills a CT on Top Middle did not clear Middle of anyone."""
    ct = tl.r.ct
    if ct is not None:
        death = next((d for d in ct.deaths if d.player == kill.other
                      and abs(d.t - kill.t) <= config.TACTICS_STORY_KILL_MATCH_SEC), None)
        if death is not None:
            return death.region
    return kill.region


def _ct_left(tl: Timeline, ph: Phase, regions: frozenset[str]) -> float | None:
    """When the last CT inside the area (CT tracks, STORY_CT_PAD_SEC before the hold included) left it or
    died, if that happened during the hold; None without CT tracks or with no CT inside."""
    ct = tl.r.ct
    if ct is None or not ct.players:
        return None
    i0, i1 = tl.index(ph.t0 - config.TACTICS_STORY_CT_PAD_SEC), tl.index(ph.t1) + 1
    inside = np.zeros(i1 - i0, dtype=bool)
    for p in ct.players:
        inside |= ct.alive[p][i0:i1] & np.isin(ct.regions[p][i0:i1], list(regions))
    if not inside.any() or inside[-1]:
        return None
    t = float(tl.times[i0 + int(np.flatnonzero(inside)[-1]) + 1])
    return t if t >= ph.t0 else None


def _ct_evidence(tl: Timeline, ph: Phase, regions: frozenset[str], watch: set[str]) -> bool | None:
    """A CT was in, or watched, the area during the hold (STORY_CT_PAD_SEC before it included): a firearm contact
    of ours there, a CT our flash there blinded, one of ours there seeing a CT or seen by one, CT utility
    landing there, or a CT track in the area or its watch regions (an AWP on Top Middle contests Middle).
    False only when the round has CT tracks to say so; None when nothing tells either way."""
    r, t0, t1 = tl.r, ph.t0 - config.TACTICS_STORY_CT_PAD_SEC, ph.t1
    if any(c.firearm and c.region in regions and t0 <= c.t <= t1 for c in r.contacts):
        return True
    if any(g.blinded and g.land_region in regions for g in ph.grenades):
        return True
    if any(t0 <= t <= t1 and region in regions for t, _, region in r.ct_utility):
        return True
    for p, spans in list(r.sees.items()) + list(r.seen.items()):
        if p in tl.players and any(a <= t1 and b >= t0 and tl.player_region(p, tl.index(max(a, t0))) in regions
                                   for a, b in spans):
            return True
    ct = r.ct
    if ct is None or not ct.players:
        return None
    i0, i1 = tl.index(t0), tl.index(t1) + 1
    return any(np.any(ct.alive[p][i0:i1] & np.isin(ct.regions[p][i0:i1], list(watch))) for p in ct.players)


def _post_plant(tl: Timeline, story: RoundStory, areas: dict[str, frozenset[str]]) -> None:
    """Where the living Ts stood STORY_POSTPLANT_SEC after the plant, and the kills and deaths after it."""
    r = tl.r
    story.plant_t = r.plant[0]
    i = tl.index(min(story.plant_t + config.TACTICS_STORY_POSTPLANT_SEC, r.end_t))
    place: dict[str, str] = {}
    for k, p in enumerate(tl.players):
        if r.alive[p][i]:
            region = str(tl.regions[k, i])
            place[p] = area_of(areas, region) or region
    groups = sorted(set(place.values()), key=lambda pl: (-list(place.values()).count(pl), pl))
    story.post_spots = [Spot(tuple(sorted(p for p, pl in place.items() if pl == where)), where, "post") for where in groups]
    story.post_kills = [c for c in r.contacts if c.t >= story.plant_t and c.kind in ("kill", "death")]


# ── positions at the commit ──────────────────────────────────────────────────

def commit_spots(tl: Timeline, areas: dict[str, frozenset[str]], site: str, t: float, roles: Roles | None) -> list[Spot]:
    """Where each living player stood at the commit, grouped: the pack (the place most of them stood), players
    coming from another of the site's entrances, lurkers (roles.py), everyone else."""
    i = tl.index(t)
    lurk = {lk.player: lk.region for lk in (roles.lurkers if roles else [])}
    targets = site_areas(areas, tl.z, site)
    place: dict[str, str] = {}
    for k, p in enumerate(tl.players):
        if tl.counted[k, i] and tl.r.alive[p][i] and p not in lurk:
            region = str(tl.regions[k, i])
            place[p] = area_of(areas, region) or region
    pack = _pack(tl, site, i, place, targets)
    spots = []
    for where in sorted(set(place.values()), key=lambda pl: (pl != pack, pl)):
        who = tuple(sorted(p for p, pl in place.items() if pl == where))
        how = "pack" if where == pack else "from" if where in targets else "elsewhere"
        spots.append(Spot(who, where, how))
    spots += [Spot((p,), region, "lurk") for p, region in sorted(lurk.items()) if tl.r.alive[p][i]]
    return spots


def _pack(tl: Timeline, site: str, i: int, place: dict[str, str], targets: set[str]) -> str | None:
    """The biggest group on the way into the site: at its entrances or the site itself, or in a staging region
    feeding one (three waiting in Lower T, which feeds Ramp, outnumber two in Cave); when nobody is on the way
    in, the biggest group outside T spawn (three still in spawn are never the pack). A tie goes to the group
    nearer the site (median travel distance), then by name, so a reading never depends on set order."""
    flags, spawn = tl.geo.tmap.flags, tl.z.spawn_t
    on_way = [pl for pl in place.values() if pl in targets or (pl in flags and flags[pl].feeds in targets)]
    pool = on_way or [pl for pl in place.values() if pl not in spawn]
    if not pool:
        return None

    def nearness(pl: str) -> float:
        rows = [tl.players.index(p) for p, where in place.items() if where == pl]
        d = tl.navd[site][rows, i]
        d = d[np.isfinite(d)]
        return float(np.median(d)) if len(d) else float("inf")

    return min(set(pool), key=lambda pl: (-pool.count(pl), nearness(pl), pl))
