"""P4: what came before the primary attempt (design section 4, P4).

Prior presence at the other site O, before the commit, graded (highest present wins):
    hit > utility > loud > contact > pressure > position
"loud" = running inside O's entrance AFTER arriving (never the approach run) and not then holding it,
shots from O's entrance hitting and seeing nobody, or a decoy. A position-only prior prints as
"<O> control", never as "<O> first" (being somewhere is not a change of plan).
Also: mid fights, the opening duel, men at the commit, and "after X" (the latest salient event before a
change; printed as "after", never "because").
"""
from __future__ import annotations

from dataclasses import dataclass, field

from src import config
from src.layer2_round.lineups import Throw, Token
from src.layer2_round.set_plays import Detection, SetPlay
from src.layer2_round.site_hits import Episode, Run, make_run
from src.layer2_round.round_timeline import Timeline

GRADES = ("hit", "utility", "loud", "contact", "pressure", "position")


@dataclass
class After:
    kind: str                     # death / kill / saw / damage / ct_utility / smokes_expired
    who: str | None = None
    other: str | None = None
    region: str | None = None
    opening: bool = False


@dataclass
class Prior:
    site: str
    grade: str                    # one of GRADES
    t0: float
    t1: float                     # when they left ("left <clock>")
    set_id: str | None = None     # utility grade
    on_site: int = 0              # pressure / hit grade: most players on the site
    stopped_at: str | None = None
    loud: bool = False
    contact_region: str | None = None
    regions: list[str] = field(default_factory=list)
    peak: int = 0
    after: After | None = None
    fake: str | None = None       # which fake (fake_kind): "team" (most of them worked it) or "lurker" (one or two did)


@dataclass
class MidFight:
    t0: float
    t1: float
    kills: int
    deaths: int


# ── prior presence at the other site ─────────────────────────────────────────

def prior_at_other(tl: Timeline, o: str, commit_t: float, eps_o: list[Episode], pressures: list[Run],
                   controls: list[Run], dets: list[Detection], sets: dict[str, SetPlay],
                   throws: list[Throw], tokens: dict[str, Token], staples: set[str]) -> Prior | None:
    """The highest-graded prior run at O that started before the commit; None when there is none."""
    candidates: list[Prior] = []
    for e in eps_o:
        if e.t_start < commit_t:
            candidates.append(Prior(o, "hit", e.t_start, min(e.t_end, commit_t), on_site=e.max_on,
                                    stopped_at=e.first.stopped_at))
    for run in pressures + controls + _staged(tl, o):
        if run.t0 >= commit_t:
            continue
        t1 = min(run.t1, commit_t)
        loud = is_loud(tl, o, run.i0, tl.index(t1))
        if run.kind == "staged" and t1 - run.t0 < (config.TACTICS_PRIOR_LOUD_MIN_SEC if loud
                                                    else config.TACTICS_PRIOR_MIN_SEC):
            continue
        contact = _contact_region(tl, o, run.t0, t1)
        grade = "loud" if loud else "contact" if contact else "pressure" if run.kind == "pressure" else "position"
        candidates.append(Prior(o, grade, run.t0, t1, on_site=run.peak if run.kind == "pressure" else 0,
                                loud=loud, contact_region=contact, regions=run.regions, peak=run.peak))
    candidates += _utility_priors(tl, o, commit_t, dets, sets, staples, candidates, throws, tokens)
    if not candidates:
        return None
    best = min(GRADES.index(c.grade) for c in candidates)
    chosen = max((c for c in candidates if GRADES.index(c.grade) == best), key=lambda c: c.t1)
    chosen.after = after_event(tl, chosen.t1, o)
    return chosen


def fake_kind(tl: Timeline, prior: Prior | None, site: str) -> str | None:
    """Aurelio's two fakes, for a prior that worked the other site (any grade but position), by how many players
    spent FAKE_MIN_SEC in the other site's staging, entrances or site during it:
      team     FAKE_TEAM_MIN or more: the team went there, then turned to the real site;
      lurker   one or two made the noise or threw the grenades while the rest waited elsewhere (on FUT's rounds
               the rest waited in Mid or spawn as often as at the real site, so where they waited is not read);
      utility  nobody went: grenades thrown onto it from afar.
    None for a position-only prior."""
    if prior is None or prior.grade == "position":
        return None
    a, b = tl.index(prior.t0), tl.index(prior.t1) + 1
    zone = tl.in_zone(tl.z.stage[prior.site] | tl.z.door[prior.site] | tl.z.site[prior.site])[:, a:b]
    at_other = int((zone.sum(axis=1) >= tl.samples(config.FAKE_MIN_SEC)).sum())
    if at_other >= config.FAKE_TEAM_MIN:
        return "team"
    return "lurker" if at_other else "utility"


def _staged(tl: Timeline, o: str) -> list[Run]:
    mask = tl.stg[o] >= tl.need
    return [make_run(tl, o, "staged", a, b, tl.z.stage[o] | tl.z.door[o])
            for a, b in tl.runs(mask, config.TACTICS_PRIOR_LOUD_MIN_SEC)]


def _utility_priors(tl: Timeline, o: str, commit_t: float, dets: list[Detection], sets: dict[str, SetPlay],
                    staples: set[str], runs: list[Prior], throws: list[Throw], tokens: dict[str, Token]
                    ) -> list[Prior]:
    """A set thrown at O before the commit (>= SET_MIN_TOKENS present, one of them not a staple), or a
    single non-staple lineup landing at O during a loud run. Needs no body at O; staples never count."""
    out = []
    for d in dets:
        if sets[d.set_id].site == o and d.t_start < commit_t and len(d.present) >= config.TACTICS_SET_MIN_TOKENS \
                and any(t not in staples for t in d.present):
            out.append(Prior(o, "utility", d.t_start, min(d.t_land, commit_t), set_id=d.set_id))
    zone = tl.z.stage[o] | tl.z.door[o]
    for run in (p for p in runs if p.loud):
        if any(t.token not in staples and tokens[t.token].land_region in zone and run.t0 <= t.land_t <= run.t1
               for t in throws):
            out.append(Prior(o, "utility", run.t0, run.t1, loud=True, regions=run.regions, peak=run.peak))
    return out


def is_loud(tl: Timeline, o: str, a: int, b: int) -> bool:
    return _loud_movement(tl, o, a, b) or _loud_shots(tl, o, a, b) or _decoy(tl, o, a, b)


def _loud_movement(tl: Timeline, o: str, a: int, b: int) -> bool:
    """LOUD_MIN_PLAYERS running (not shift-walking, >= LOUD_SPEED_SHARE x run speed) inside door(O), each
    already there LOUD_ARRIVAL_SEC earlier, and not followed by a hold of the entrance (that is control)."""
    door = list(tl.z.door[o])
    back = tl.samples(config.TACTICS_LOUD_ARRIVAL_SEC)
    fast = config.TACTICS_LOUD_SPEED_SHARE * config.GAME_RUN_SPEED_U
    hold = tl.samples(config.TACTICS_CONTROL_MIN_SEC)
    for i in range(max(a, back), b + 1):
        running = 0
        for k, p in enumerate(tl.players):
            if (tl.counted[k, i] and tl.regions[k, i] in door and tl.regions[k, i - back] in door
                    and not tl.r.walking[p][i] and tl.r.speed[p][i] >= fast):
                running += 1
        if running >= config.TACTICS_LOUD_MIN_PLAYERS and not _held_after(tl, o, i, hold):
            return True
    return False


def _held_after(tl: Timeline, o: str, i: int, hold: int) -> bool:
    end = i
    while end < len(tl.times) and tl.pres[o][end] >= tl.need[end]:
        end += 1
    return end - i >= hold


def _loud_shots(tl: Timeline, o: str, a: int, b: int) -> bool:
    t0, t1 = tl.times[a], tl.times[b]
    shots = sorted((s for s in tl.r.shots if s.region in tl.z.door[o] and t0 <= s.t <= t1), key=lambda s: s.t)
    w = config.TACTICS_LOUD_SHOT_WINDOW_SEC
    for s in shots:
        burst = [x for x in shots if s.t <= x.t <= s.t + w]
        shooters = {x.player for x in burst}
        hit_someone = any(c.kind == "hurt_dealt" and c.player in shooters and s.t <= c.t <= s.t + w
                          for c in tl.r.contacts)
        saw = any(lo <= s.t + w and hi >= s.t for p in shooters for lo, hi in tl.r.sees.get(p, []))
        if len(burst) >= config.TACTICS_LOUD_MIN_SHOTS and not hit_someone and not saw:
            return True
    return False


def _decoy(tl: Timeline, o: str, a: int, b: int) -> bool:
    zone = tl.z.stage[o] | tl.z.door[o]
    return any(g.kind == "decoy" and tl.times[a] <= g.land_t <= tl.times[b]
               and tl.geo.tmap.land_region(g) in zone for g in tl.r.grenades)


def _contact_region(tl: Timeline, o: str, t0: float, t1: float) -> str | None:
    zone = tl.z.stage[o] | tl.z.door[o]
    hit = next((c for c in tl.r.contacts if c.firearm and c.region in zone and t0 <= c.t <= t1), None)
    return hit.region if hit else None


# ── mid, opening, men at commit ──────────────────────────────────────────────

def mid_fight(tl: Timeline, until: float) -> MidFight | None:
    """Kills and deaths of our players in mid before `until`, chained by gaps <= MID_FIGHT_GAP_SEC; the
    chain with the most events, kept when it has >= MID_FIGHT_MIN_EVENTS."""
    events = sorted((c for c in tl.r.contacts if c.kind in ("kill", "death") and c.region in tl.z.mid
                     and c.t < until), key=lambda c: c.t)
    chains, cur = [], []
    for c in events:
        if cur and c.t - cur[-1].t > config.TACTICS_MID_FIGHT_GAP_SEC:
            chains.append(cur)
            cur = []
        cur.append(c)
    if cur:
        chains.append(cur)
    best = max(chains, key=len, default=[])
    if len(best) < config.TACTICS_MID_FIGHT_MIN_EVENTS:
        return None
    return MidFight(best[0].t, best[-1].t, sum(c.kind == "kill" for c in best), sum(c.kind == "death" for c in best))


def opening(tl: Timeline):
    """The first kill or death of the round with one of our players (a Contact), or None."""
    return next((c for c in sorted(tl.r.contacts, key=lambda c: c.t) if c.kind in ("kill", "death")), None)


def men_at(tl: Timeline, t: float) -> tuple[int, int]:
    """(living Ts, living CTs) at t. CTs alive = team size minus our kills so far (the round's only CT
    deaths we see are the ones our players caused, plus none for bomb or fall deaths)."""
    i = tl.index(t)
    kills = sum(1 for c in tl.r.contacts if c.kind == "kill" and c.t <= t)
    return int(tl.alive_n[i]), max(0, config.TEAM_SIZE - kills)


# ── "after X" ────────────────────────────────────────────────────────────────

def after_event(tl: Timeline, t: float, site: str | None = None) -> After | None:
    """The most salient event in the CAUSE_WINDOW_SEC before t, by rank: our death > our kill > we saw a
    CT > damage taken >= CAUSE_MIN_DAMAGE > CT utility landing where we were > our smokes there expired.
    The latest within the best rank. None when nothing qualifies."""
    lo = t - config.TACTICS_CAUSE_WINDOW_SEC
    near = [c for c in tl.r.contacts if lo <= c.t <= t]
    first = opening(tl)
    for kind in ("death", "kill"):
        hits = [c for c in near if c.kind == kind]
        if hits:
            c = hits[-1]
            return After(kind, c.player, c.other, c.region, opening=first is not None and c == first)
    saw = [(t0, p) for p, ivs in tl.r.sees.items() for t0, _ in ivs if lo <= t0 <= t]
    if saw:
        t0, p = max(saw)
        return After("saw", p, region=tl.player_region(p, tl.index(t0)) if p in tl.players else None)
    dmg = [c for c in near if c.kind == "hurt_taken" and c.damage >= config.TACTICS_CAUSE_MIN_DAMAGE]
    if dmg:
        return After("damage", dmg[-1].player, region=dmg[-1].region)
    return _after_utility(tl, lo, t, site)


def _after_utility(tl: Timeline, lo: float, t: float, site: str | None) -> After | None:
    if site is None:
        return None
    zone = tl.z.stage[site] | tl.z.door[site]
    ct = [u for u in tl.r.ct_utility if lo <= u[0] <= t and u[2] in zone]
    if ct:
        return After("ct_utility", other=ct[-1][1], region=ct[-1][2])
    expired = [g for g in tl.r.grenades if g.kind == "smoke" and g.t_end is not None and lo <= g.t_end <= t
               and tl.geo.tmap.land_region(g) in zone]
    return After("smokes_expired", region=site) if expired else None
