"""R: the reading of one T round (design section 4, R). Pure facts; src/layer3_reads/round_text.py words them.

1. Timeline; per site hits, pressures and controls; same-site hits grouped into episodes; the printed
   set play of each episode; the primary episode (most evidence).
2. No primary: save, mid fight or time out, with the controls and pressures that did happen.
3. Primary: commit, rush / fast, the prior presence at the other site, mid fight, earlier and later
   attempts, a split, roles, entry shape, opening duel, men at the commit, result and tags.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from src import config
from src.layer2_round.commit_time import commit, rush_or_fast, set_up
from src.layer2_round.ct_round import CTReading, read_ct
from src.layer2_round.geometry import Geometry
from src.layer2_round.lineups import Throw, Token
from src.layer2_round.model import Contact, TRound
from src.layer2_round.before_hit import MidFight, Prior, fake_kind, men_at, mid_fight, opening, prior_at_other
from src.layer2_round.round_roles import Roles, other, roles
from src.layer2_round.set_plays import Detection, SetPlay, detect
from src.layer2_round.shapes import Shape, entry_label, entry_shape, shape_at
from src.layer2_round.site_hits import Episode, Run, controls_at, episodes, hits_at, pressures_at, primary
from src.layer2_round.round_story import RoundStory, build_story
from src.layer2_round.tactical_map import SITES
from src.layer2_round.round_timeline import Timeline


@dataclass
class UtilityItem:
    name: str                     # token name, or "<kind> <landing region>"
    thrower: str | None
    in_set: bool
    prep: float | None = None     # seconds the thrower stood still at the throw spot before the release


@dataclass
class RoundReading:
    key: str
    kind: str                                  # "attempt" / "solo" / "split" / "no_hit"
    primary: Episode | None = None
    commit_t: float | None = None
    commit_source: str = ""
    setup: tuple[float, tuple[str, ...]] | None = None         # (time, regions): the group took up the site's approach
    rush: bool = False
    fast: bool = False
    prior: Prior | None = None
    mid: MidFight | None = None
    earlier: list[Episode] = field(default_factory=list)      # same-site attempts before the primary
    later: list[Episode] = field(default_factory=list)        # attempts after the primary (either site)
    split_with: Episode | Run | None = None
    roles: Roles = field(default_factory=Roles)
    shape: str = ""                                            # entry shape: "3 Ramp 2 via B Long"
    shape_slots: Shape = ()                                    # positions at the hit (set-play variants)
    opening: Contact | None = None
    men_after_opening: tuple[int, int] | None = None
    men_at_commit: tuple[int, int] | None = None
    solo_entry: str = ""                                       # solo attempt: the region he came in through
    solo_others: str = ""                                      # ... and where the rest were ("3 in Mid")
    saved_alive: int = 0                                       # no site hit: alive at the end
    utility: list[UtilityItem] = field(default_factory=list)
    planted: bool = False
    plant_t: float | None = None
    plant_site: str | None = None                              # where the bomb went down (c4 plant zone)
    won: bool | None = None
    saved: int = 0
    bomb_down: tuple[str, float] | None = None                # (region, since) when the bomb was left lying
    tags: list[str] = field(default_factory=list)
    no_hit_kind: str | None = None                             # save / mid fight / time out
    controls: list[Run] = field(default_factory=list)
    pressures: list[Run] = field(default_factory=list)
    set_id: str | None = None                                  # full printed set of the primary (playbook)
    pace: float | None = None                                  # filled by the engine
    ct: CTReading | None = None                                # the CT side of the round (ctside.py)
    variant: int | None = None
    position_type: int | None = None
    template: str | None = None                                # staging template of the primary site (engine)
    story: RoundStory | None = None                            # the round as phases with every grenade (story.py)
    play_id: str | None = None                                 # the recurring play this attempt runs (plays.py, engine)
    play: object | None = None                                 # ... that Play, from the fit that read this round
    play_d: float | None = None                                # ... and the attempt's distance to it

    @property
    def final_site(self) -> str | None:
        """Where the round went: the plant's site when they planted (an attempt read as A that ends with a B plant
        went B), else the primary attempt's."""
        if self.plant_site is not None:
            return self.plant_site
        return self.primary.site if self.primary else None


def read_round(r: TRound, geo: Geometry, throws: list[Throw], sets: list[SetPlay], tokens: dict[str, Token],
               staples: set[str]) -> RoundReading:
    tl = Timeline(r, geo)
    by_id = {s.id: s for s in sets}
    dets = detect(r, throws, sets)
    hits = {s: hits_at(tl, s) for s in SITES}
    eps = {s: episodes(hits[s]) for s in SITES}
    for s in SITES:
        for e in eps[s]:
            _attach_set(e, dets, by_id)
    main = primary(eps["A"] + eps["B"])
    rd = RoundReading(r.key, "no_hit", main, planted=r.plant is not None,
                      plant_t=r.plant[0] if r.plant else None, won=r.won,
                      plant_site=r.plant[1] if r.plant and r.plant[1] in SITES else None)
    rd.pressures = [p for s in SITES for p in pressures_at(tl, s, hits[s])]
    rd.controls = [c for s in SITES for c in controls_at(tl, s, hits[s])]
    rd.opening = opening(tl)
    if rd.opening is not None:
        rd.men_after_opening = men_at(tl, rd.opening.t + tl.dt)
    if main is None:
        rd.no_hit_kind = _no_hit_kind(tl)
        rd.mid = mid_fight(tl, r.end_t)
        rd.saved_alive = int(tl.alive_n[-1])
    else:
        _read_attempt(rd, tl, main, eps, hits, dets, by_id, throws, tokens, staples)
    rd.tags = _tags(r, rd)
    rd.ct = read_ct(r, geo, tl.z)
    rd.story = build_story(tl, throws, tokens, main, rd.commit_t, rd.roles if main is not None else None, rd.prior)
    return rd


def _read_attempt(rd: RoundReading, tl: Timeline, main: Episode, eps: dict[str, list[Episode]],
                  hits: dict, dets: list[Detection], by_id: dict[str, SetPlay], throws: list[Throw],
                  tokens: dict[str, Token], staples: set[str]) -> None:
    r, s, o = tl.r, main.site, other(main.site)
    rd.kind = "solo" if main.solo else "attempt"
    rd.commit_t, rd.commit_source = commit(tl, main, throws, staples)
    rd.setup = None if main.solo else set_up(tl, main, rd.commit_t)
    cut = rd.commit_t if rd.commit_t is not None else main.door_t
    rd.rush, rd.fast = rush_or_fast(r, main, tl.geo.t_spawn_to_site[s])
    rd.prior = prior_at_other(tl, o, cut, [e for e in eps[o] if e.t_end < main.t_start],
                              pressures_at(tl, o, hits[o]), controls_at(tl, o, hits[o]), dets, by_id,
                              throws, tokens, staples)
    if rd.prior is not None:
        rd.prior.fake = fake_kind(tl, rd.prior, s)
    rd.mid = mid_fight(tl, cut)
    rd.earlier = [e for e in eps[s] if e.t_end < main.t_start]
    rd.later = sorted((e for e in eps["A"] + eps["B"] if e.t_start > main.t_end), key=lambda e: e.t_start)
    rd.split_with = _split(tl, main, eps[o], hits[o])
    if rd.split_with is not None:
        rd.kind = "split"
    rd.roles = roles(tl, main, cut)
    lurk = {lk.player for lk in rd.roles.lurkers}
    labels = [entry_label(tl, k, main, lurk) for k in range(len(tl.players))]
    rd.shape = entry_shape(labels)
    rd.shape_slots = shape_at(r, main.hit_t)
    if main.solo and rd.roles.lurkers:
        _solo_context(rd, tl, main, labels)
    rd.men_at_commit = men_at(tl, cut)
    rd.utility = _utility(r, main, throws, cut, tl)
    rd.saved = int(tl.alive_n[-1]) if r.won is False else 0
    rd.bomb_down = next(((reg, t0) for t0, t1, reg in r.drops if t1 >= r.end_t - tl.dt), None)
    if main.printed is not None and main.printed.full:
        rd.set_id = main.printed.set_id


# ── printed set play ─────────────────────────────────────────────────────────

def _attach_set(ep: Episode, dets: list[Detection], by_id: dict[str, SetPlay]) -> None:
    """The set play printed for this attempt: thrown at this site, >= SET_MIN_TOKENS present, its last
    grenade landing within the lag window before one of the attempt's hits. Best by score, then by
    tokens no other detected set has, then by count. Two equal sets with no own token print as shared."""
    life = config.GAME_LIFE_SEC["smoke"]
    fits = [d for d in dets if by_id[d.set_id].site == ep.site and len(d.present) >= config.TACTICS_SET_MIN_TOKENS
            and any(-config.TACTICS_LAG_SLACK_SEC <= h.hit_t - d.t_last_land <= life for h in ep.hits)]
    if not fits:
        return

    def own(d: Detection) -> int:
        others = {t for x in fits if x is not d for t in by_id[x.set_id].core}
        return len(set(d.present) - others)

    fits.sort(key=lambda d: (d.score, own(d), len(d.present)), reverse=True)
    ep.printed = fits[0]
    twin = next((d for d in fits[1:] if d.score == fits[0].score and own(d) == 0 and own(fits[0]) == 0), None)
    if twin is not None:
        ep.shared, ep.alternative = True, twin.set_id


# ── pieces of the reading ────────────────────────────────────────────────────

def _solo_context(rd: RoundReading, tl: Timeline, main: Episode, labels: list[str]) -> None:
    """Solo attempt: the entrance the actor used and where the others were ("3 in Mid")."""
    actor = rd.roles.lurkers[0].player
    k = tl.players.index(actor)
    rd.solo_entry = labels[k].removeprefix("via ")
    i = tl.index(main.hit_t)
    groups = Counter(tl.geo.tmap.group_of(str(tl.regions[j, i])) for j, p in enumerate(tl.players)
                     if p != actor and tl.r.alive[p][i])
    if groups:
        group, n = groups.most_common(1)[0]
        rd.solo_others = f"{n} in {group}"


def _split(tl: Timeline, main: Episode, eps_o: list[Episode], hits_o) -> Episode | Run | None:
    """An attempt or a pressure at the other site overlapping the primary's [door arrival, end]."""
    lo, hi = main.door_t, main.t_end
    for e in eps_o:
        if e.t_start <= hi and e.t_end >= lo:
            return e
    return next((p for p in pressures_at(tl, other(main.site), hits_o) if p.t0 <= hi and p.t1 >= lo), None)


def _no_hit_kind(tl: Timeline) -> str:
    """save / mid fight / eliminated / time out. ("eliminated" is not in the design's list: without it a
    round where every T died away from the sites would print "time out", which is false.)"""
    r = tl.r
    quiet = not any(c.t >= r.end_t - config.TACTICS_SAVE_QUIET_SEC for c in r.contacts)
    if tl.alive_n[-1] >= config.TACTICS_SAVE_MIN_ALIVE and r.plant is None and quiet:
        return "save"
    if mid_fight(tl, r.end_t) is not None:
        return "mid fight"
    return "eliminated" if r.end_reason == "t_killed" else "time out"


def _utility(r: TRound, main: Episode, throws: list[Throw], cut: float, tl: Timeline) -> list[UtilityItem]:
    """The printed set's grenades (actual throwers), then up to UTIL_PRINT_EXTRA other smokes / molotovs
    thrown before the commit, in time order."""
    out, used = [], set()
    if main.printed is not None:
        window_end = main.printed.t_start + config.TACTICS_PAIR_WINDOW_SEC
        for t in throws:
            if t.token in main.printed.present and main.printed.t_start <= t.throw_t <= window_end and t.token not in used:
                out.append(UtilityItem(t.token, t.thrower, True, prep_seconds(r, t.thrower, t.throw_t)))
                used.add(t.token)
    set_times = {(t.thrower, t.throw_t) for t in throws if t.token in used}
    extra = [g for g in r.grenades if g.kind in ("smoke", "molotov") and g.throw_t <= cut
             and (g.thrower, g.throw_t) not in set_times]
    token_of = {(t.thrower, t.throw_t): t.token for t in throws}
    for g in extra[: config.TACTICS_UTIL_PRINT_EXTRA]:
        name = token_of.get((g.thrower, g.throw_t)) or f"{g.kind} {tl.geo.tmap.land_region(g)}"
        out.append(UtilityItem(name, g.thrower, False, prep_seconds(r, g.thrower, g.throw_t)))
    return out


def prep_seconds(r: TRound, player: str | None, t: float) -> float | None:
    """How long the thrower had stood still before the release: the still stretch (moved at most
    STILL_DISP_U over STILL_WINDOW_SEC, the data check's rule) that ends at the throw. None without a track."""
    if player not in r.pos:
        return None
    xy = r.pos[player][:, :2]
    w = max(1, int(round(config.TACTICS_STILL_WINDOW_SEC * config.TACTICS_SAMPLE_HZ)))
    i = r.sample(t)
    j = i
    while j - w >= 0 and np.hypot(*(xy[j] - xy[j - w])) <= config.TACTICS_STILL_DISP_U and r.alive[player][j - w]:
        j -= 1
    return float(r.times[i] - r.times[j])


def _tags(r: TRound, rd: RoundReading) -> list[str]:
    tags = []
    if r.round_type_t in ("eco", "force", "pistol"):
        tags.append(r.round_type_t)
    elif r.round_type_t == "full" and r.round_type_ct == "eco":
        tags.append("anti-eco")
    if r.is_ot:
        tags.append("ot")
    if rd.primary is not None and _contact_play(r, rd.primary):
        tags.append("contact play")
    if rd.kind == "split":
        tags.append("split")
    return tags


def _contact_play(r: TRound, ep: Episode) -> bool:
    """The first smoke / molotov landed after the first firefight, or just before the hit with at most
    one smoke before it."""
    util = sorted(g.land_t for g in r.grenades if g.kind in ("smoke", "molotov") and g.land_t <= ep.hit_t)
    first_contact = min((c.t for c in r.contacts if c.firearm), default=None)
    if not util:
        return False
    if first_contact is not None and util[0] > first_contact:
        return True
    smokes_before = sum(1 for g in r.grenades if g.kind == "smoke"
                        and g.land_t < ep.hit_t - config.TACTICS_CONTACT_PLAY_SEC)
    return ep.hit_t - util[0] <= config.TACTICS_CONTACT_PLAY_SEC and smokes_before <= 1
