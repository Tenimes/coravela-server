"""Strats: a team's plays as a coach reads them (the scouting report's main section).

A coach groups rounds by what the five DO, not by which grenades flew. The key, in order:
  fake    the other site was worked first: a hit, utility, noise or pressure there (priors.py grades outside
          TACTICS_PLAY_FIRST_IGNORE). Players merely standing there is a default, not a fake (the coach filed FUT's
          4-at-Ruins-then-A as a default; the simulator, which has no fakes, got 11 false ones from that rule), and an
          opening death there is not one either. "B after A first", whatever the route or tempo (the fake is the play)
  split   both sites hit at once (reading kind "split"): one play per site
  rush    a fast hit with at most TACTICS_STRAT_RUSH_MAX_EXEC execute grenades (or commit.rush_or_fast's rush):
          "Dry rush B" (few grenades, unlike a fast execute), whatever the lane
  else    tempo by the hit time (fast execute / default / late take, TACTICS_STRAT_*_HIT_SEC) and the lane most
          players ENTERED the site by at the hit (shapes.entry_label: "Ramp", "Cave", "A Main", "via CT Lane"):
          "Fast B Ramp", "Late A Main"
The commit snapshot is not the key: in late or scrappy rounds it catches players in spawn or Mid. Two coaches
grouped FUT's 54 rounds this way (route matters on A, tempo first on B; fakes and rushes are one play each).
A strat needs TACTICS_STRAT_MIN_ROUNDS rounds; the rest are one-offs. An attempt with TACTICS_STRAT_SCRAMBLE_MEN or
fewer Ts alive at the commit is a scramble (a 2v2 after a mid fight is no play), kept apart; one with a man gap of
TACTICS_STRAT_UNEVEN_GAP stays in its play but out of its win rate (a 4v2 after a won mid fight is no proof the play
works).

Everything else DESCRIBES a strat with counts instead of splitting it: other lanes used (a Cave pinch), who
stands where at the commit (per player), lurks, mid control, timings, the execute grenades by thrower, the set
plays its rounds ran, and tells (a grenade before the commit in most of its rounds and rarely in the team's
other attempts). A tell is keyed by the grenade alone, never by its thrower: a CT sees a smoke land, not who threw
it. Grenades are named by kind, throw region and landing region: the lineup numbers of setplays.py split one smoke
into "#2" and "#7".

Each strat also gets a counter block ("how to beat it", counts only): its results by the CT setup it met and by how
many CTs anchored the attacked site, how often its entry died and where (and was traded), whether the first CT
rotation into the site came before or after the hit, and how retakes after its plants ended.

The input is one plain Attempt per round, so a report can be built from any source of rounds;
attempt_from_reading builds it from the engine's readings.
"""
from __future__ import annotations

import statistics
from collections import Counter
from dataclasses import dataclass

from src import config
from src.layer2_round.stats import benjamini_hochberg, binomial_p
from src.layer2_round.round_story import MID_AREA
from src.layer2_round.tactical_map import TacticalMap

TEMPOS = ("rush", "fast", "default", "late")
TEMPO_WORD = {"rush": "Rush", "fast": "Fast", "default": "Default", "late": "Late"}
NOT_A_LANE = ("site", "spawn")
SPAWN_PLACES = ("T-Spawn", "T-Stairs")


@dataclass(frozen=True)
class Nade:
    kind: str
    thrower: str | None
    frm: str                                # throw region
    to: str                                 # landing region
    t: float                                # thrown, seconds since freeze end
    stage: str                              # story step: "control" / "first" / "execute" / "other"
    throw_xy: tuple[float, float] | None = None
    land_xy: tuple[float, float] | None = None
    blinded: tuple[str, ...] = ()           # a flash: where the CTs it blinded stood (TACTICS_UTIL_BLIND_SEC or more)

    @property
    def lineup(self) -> str:
        return f"{self.kind} {self.frm} > {self.to}"


@dataclass(frozen=True)
class Place:
    player: str
    place: str                              # region or story area at the commit
    how: str                                # "pack" / "from" (another entrance) / "lurk" / "elsewhere"
    xy: tuple[float, float] | None = None   # a point inside the region (game units, for the report's radar)
    lane: str = ""                          # the lane the place belongs to (lane_of): Lower T and Ruins are both Ramp


@dataclass(frozen=True)
class Attempt:
    key: str                                # "<demo>:<round>"
    round_type: str
    site: str | None                        # None: no site hit
    won: bool | None
    planted: bool
    tempo: str = ""                         # "rush" / "fast" / "default" / "late"
    route: str = ""                         # the lane most players entered the site by
    entries: tuple[tuple[str, int], ...] = ()   # (entry label, players) at the hit: "Ramp", "via B Long", "dead Heaven"
    first: str | None = None                # the other site worked first
    set_id: str | None = None               # the full set play the reading named (evidence, not the key)
    men: int | None = None                  # Ts alive at the commit ...
    ct_men: int | None = None               # ... and CTs
    split: bool = False                     # both sites hit at once
    commit_t: float | None = None
    hit_t: float | None = None
    places: tuple[Place, ...] = ()
    mid: tuple[str, ...] = ()               # players who held Mid before the commit
    entry: str | None = None
    bomb: str | None = None
    nades: tuple[Nade, ...] = ()
    ct_setup: str | None = None             # CTs at A-Mid-B once settled ("2-1-2", ctside.py)
    rotate_t: float | None = None           # the first CT rotation into the attacked site
    entry_died: bool = False                # the entry died going in ...
    entry_death: str | None = None          # ... in this region
    entry_death_t: float | None = None      # ... at this time
    ct_down: tuple[str, ...] = ()           # where the CTs who died before the hit stood (their death records)
    traded: bool = False                    # ... and was traded
    killed_from: str | None = None          # ... by a CT standing in this region
    retake: str | None = None               # after a plant: "defused" / "held" (retake failed) / None (no retake)
    first_left: str | None = None           # a fake: what made them leave the other site (priors.After kind)
    opening: str | None = None              # their first duel of the round: "won" / "lost" / None (no duel)
    opening_t: float | None = None
    plant_site: str | None = None           # where the bomb went down, and when
    plant_t: float | None = None

    @property
    def demo(self) -> str:
        return self.key.rsplit(":", 1)[0]

    def before_commit(self) -> dict[str, Nade]:
        """Grenades thrown before the commit, once per lineup (its first throw)."""
        end = self.commit_t if self.commit_t is not None else float("inf")
        out: dict[str, Nade] = {}
        for n in self.nades:
            if n.t < end:
                out.setdefault(n.lineup, n)
        return out


@dataclass
class Strat:
    id: str
    site: str
    kind: str                               # "fake" / "rush" / a tempo
    route: str                              # "" for fakes and rushes
    first: str | None
    rounds: list[Attempt]

    @property
    def name(self) -> str:
        if self.kind == "fake":
            return f"{self.site} after {self.first} first"
        if self.kind == "split":
            return f"Split {self.site} + {'B' if self.site == 'A' else 'A'}"
        if self.kind == "rush":
            return f"Dry rush {self.site}"
        # "Late A-Main", "Fast B Ramp": a lane already named after its site is not prefixed again (the editor's
        # names join words with a hyphen since the regions were renamed, older maps with a space)
        named = self.route.startswith((f"{self.site} ", f"{self.site}-"))
        where = self.route if named else f"{self.site} {self.route}"
        return f"{TEMPO_WORD[self.kind]} {where}"


# ── one attempt per round ────────────────────────────────────────────────────

def lane_of(tmap: TacticalMap, place: str) -> str:
    """The entrance lane a commit place belongs to: Lower T and Ruins feed Ramp, Heaven feeds Cave, the T-side
    Mid area is Mid; a site region is "site", T spawn "spawn"; a printed entrance name is its own lane."""
    if place == MID_AREA:
        return MID_AREA
    if place.endswith(" site"):
        return "site"
    f = tmap.flags.get(place)
    if f is None:
        return place
    if f.site:
        return "site"
    if f.feeds:
        return f.feeds
    if f.mid:
        return MID_AREA
    return "spawn" if f.spawn == "T" else place


def entry_lane(tmap: TacticalMap, label: str) -> str | None:
    """The lane of an entry label ("Ramp", "via B Long" -> B Short's lane); None for a player who did not enter
    (dead, lurking, staying somewhere, on the site all along)."""
    if label.startswith(("dead ", "lurk ", "at ")) or label == "site":
        return None
    return lane_of(tmap, label.removeprefix("via "))


def route_of(entries: tuple[tuple[str, int], ...], tmap: TacticalMap, pack_lane: str | None = None) -> str:
    """The lane most players entered by; a tie goes to the commit pack's lane, then by name."""
    lanes: Counter = Counter()
    for label, n in entries:
        lane = entry_lane(tmap, label)
        if lane is not None and lane not in NOT_A_LANE:
            lanes[lane] += n
    if not lanes:
        return pack_lane or "site"
    return min(lanes, key=lambda lane: (-lanes[lane], lane != pack_lane, lane))


def tempo_of(rush: bool, hit_t: float | None, execute: int, has_set: bool = False) -> str:
    """A rush: commit.rush_or_fast's rush, or a fast hit with almost no execute grenades and no set play (a pistol
    set with prepared smokes is a fast execute, not a rush)."""
    fast = hit_t is not None and hit_t <= config.TACTICS_STRAT_FAST_HIT_SEC
    if rush or (fast and not has_set and execute <= config.TACTICS_STRAT_RUSH_MAX_EXEC):
        return "rush"
    if fast:
        return "fast"
    return "late" if hit_t is not None and hit_t > config.TACTICS_STRAT_LATE_HIT_SEC else "default"


def first_of(site: str, grade: str) -> str | None:
    """The other site, when it was worked before the attempt (module doc, "fake")."""
    return None if grade in config.TACTICS_PLAY_FIRST_IGNORE else site


def parse_shape(shape: str) -> tuple[tuple[str, int], ...]:
    """shapes.entry_shape's text back to (label, players):
    "3 Ramp 1 dead Heaven" -> (("Ramp", 3), ("dead Heaven", 1))."""
    out, parts = [], shape.split()
    i = 0
    while i < len(parts):
        if parts[i].isdigit():
            j = i + 1
            while j < len(parts) and not parts[j].isdigit():
                j += 1
            out.append((" ".join(parts[i + 1:j]), int(parts[i])))
            i = j
        else:
            i += 1
    return tuple(out)


def attempt_from_reading(rd, round_type: str, tmap: TacticalMap, tr=None) -> Attempt:
    """The engine's reading of a round (reading.RoundReading) as an Attempt; with the round (model.TRound) the
    entry's death region too."""
    st, ep = rd.story, rd.primary
    op = rd.opening
    base = dict(key=rd.key, round_type=round_type, won=rd.won, planted=rd.planted, nades=_story_nades(st, tr),
                opening=None if op is None else "won" if op.kind == "kill" else "lost", opening_t=op.t if op else None,
                plant_site=rd.plant_site, plant_t=rd.plant_t)
    if st is None or ep is None:
        return Attempt(site=None, **base)
    places = tuple(Place(p, sp.place, sp.how, tmap.anchor_xy(sp.place) if sp.place in tmap.index else None,
                         lane_of(tmap, sp.place)) for sp in st.spots for p in sp.players)
    pack = next((lane_of(tmap, sp.place) for sp in st.spots if sp.how == "pack"), None)
    entries = parse_shape(rd.shape)
    pr = rd.prior
    first = first_of(pr.site, pr.grade) if pr is not None else None
    left = pr.after.kind if first and getattr(pr, "after", None) is not None else None
    commit_t = st.commit_t if st.commit_t is not None else rd.commit_t
    mid = tuple(dict.fromkeys(p for ph in st.phases if ph.kind == "control" and ph.area == MID_AREA
                              and (commit_t is None or ph.t0 < commit_t) for p in ph.players))
    execute = len(st.execute.grenades) if st.execute else 0
    return Attempt(**_counter_facts(rd, ep.site, tr),site=ep.site, tempo=tempo_of(rd.rush, ep.hit_t, execute), route=route_of(entries, tmap, pack),
                   entries=entries, first=first, first_left=left, set_id=rd.set_id, commit_t=commit_t, split=rd.kind == "split",
                   men=rd.men_at_commit[0] if rd.men_at_commit else None,
                   ct_men=rd.men_at_commit[1] if rd.men_at_commit else None,
                   hit_t=ep.hit_t, places=places, mid=mid, entry=rd.roles.entry, bomb=rd.roles.bomb, **base)


def _counter_facts(rd, site: str, tr) -> dict:
    """The CT side and the entry's fate (the counter block's facts)."""
    ct, roles = rd.ct, rd.roles
    rotate = min((r.t for r in (ct.rotations if ct else []) if r.dst == site), default=None)
    dead = next((d for d in (tr.deaths if tr is not None else []) if d.player == roles.entry), None)
    death = dead.region if dead is not None else None
    killed_from = _killer_region(tr, roles.entry) if roles.entry_died and tr is not None else None
    retake = None
    if ct is not None and ct.retake is not None and ct.retake["n"]:
        retake = "defused" if ct.retake["defused"] else "held"
    hit_t = rd.primary.hit_t if rd.primary is not None else None
    down = tuple(sorted({d.region for d in (tr.ct.deaths if tr is not None and tr.ct is not None else [])
                         if hit_t is not None and d.t < hit_t}))
    return {"ct_setup": ct.setup if ct else None, "rotate_t": rotate, "entry_died": roles.entry_died, "ct_down": down,
            "entry_death": death if roles.entry_died else None, "traded": roles.traded_by is not None,
            "entry_death_t": dead.t if roles.entry_died and dead is not None else None,
            "killed_from": killed_from,
            "retake": retake}


def _killer_region(tr, entry: str) -> str | None:
    """Where the CT who killed the entry stood (his CT track at the kill)."""
    kill = next((c for c in tr.contacts if c.kind == "death" and c.player == entry and c.other), None)
    ct = tr.ct
    if kill is None or ct is None or kill.other not in ct.regions:
        return None
    return str(ct.regions[kill.other][ct.sample(kill.t)])


def _story_nades(st, tr=None) -> tuple[Nade, ...]:
    if st is None:
        return ()
    staged = [(g, ph.kind) for ph in st.phases for g in ph.grenades]
    staged += [(g, "execute") for g in (st.execute.grenades if st.execute else [])]
    staged += [(g, "other") for g in st.other]
    return tuple(sorted((Nade(g.kind, g.thrower, g.throw_region, g.land_region, g.throw_t, stage, g.throw_xy, g.land_xy,
                              _blinded_at(g, tr)) for g, stage in staged), key=lambda n: n.t))


def _blinded_at(g, tr) -> tuple[str, ...]:
    """Where the CTs a flash blinded stood when it popped (the CT tracks); a short blind is a flash that missed."""
    ct = tr.ct if tr is not None else None
    if ct is None or not g.blinded:
        return ()
    i = ct.sample(g.land_t)
    return tuple(sorted({str(ct.regions[v][i]) for v, dur in g.blinded
                         if dur >= config.TACTICS_UTIL_BLIND_SEC and v in ct.regions}))


# ── grouping ─────────────────────────────────────────────────────────────────

def scramble(a: Attempt) -> bool:
    """Too few alive at the commit to be a play."""
    return a.men is not None and a.men <= config.TACTICS_STRAT_SCRAMBLE_MEN


def uneven(a: Attempt) -> bool:
    """A man gap at the commit big enough that the result says little about the play."""
    return a.men is not None and a.ct_men is not None and abs(a.men - a.ct_men) >= config.TACTICS_STRAT_UNEVEN_GAP


def strat_key(a: Attempt) -> tuple[str, str, str, str]:
    if a.split:
        return a.site, "split", "", ""
    if a.first:
        return a.site, "fake", "", a.first
    if a.tempo == "rush":
        return a.site, "rush", "", ""
    return a.site, a.tempo, a.route, ""


def group_strats(attempts: list[Attempt]) -> tuple[list[Strat], list[Attempt]]:
    """Strats (per site most rounds first, ids A1, A2, B1, ...) and the attempts in none (one-offs; scrambles
    are never grouped). Rounds with no site hit are left out."""
    groups: dict[tuple, list[Attempt]] = {}
    for a in sorted((a for a in attempts if a.site and not scramble(a)), key=lambda a: a.key):
        groups.setdefault(strat_key(a), []).append(a)
    minimum = config.TACTICS_STRAT_MIN_ROUNDS
    kept = sorted(((k, r) for k, r in groups.items() if len(r) >= minimum),
                  key=lambda kr: (kr[0][0], -len(kr[1]), kr[0]))
    out, per_site = [], Counter()
    for (site, kind, route, first), rounds in kept:
        per_site[site] += 1
        out.append(Strat(f"{site}{per_site[site]}", site, kind, route, first or None, rounds))
    loose = [a for r in groups.values() if len(r) < minimum for a in r]
    loose += [a for a in attempts if a.site and scramble(a)]
    return out, sorted(loose, key=lambda a: a.key)


def families(groups: list[Strat]) -> list[tuple[str, list[Strat]]]:
    """Strats of one site and lane side by side ("B Ramp": its fast execute, default and late take), for the
    report: a coach sees one route with its tempos; fakes and rushes stand alone. In group_strats' order."""
    out: dict[tuple, list[Strat]] = {}
    for s in groups:
        key = (s.site, s.route) if s.kind in ("fast", "default", "late") else (s.site, s.kind, s.first or "")
        out.setdefault(key, []).append(s)
    named = []
    for key, mine in out.items():
        s = mine[0]
        where = s.route if s.route.startswith(f"{s.site} ") else f"{s.site} {s.route}"
        named.append((where if len(key) == 2 else s.name, mine))
    return sorted(named, key=lambda nm: (nm[1][0].site, -sum(len(s.rounds) for s in nm[1]), nm[0]))


# ── description ──────────────────────────────────────────────────────────────

def describe(rounds: list[Attempt], others: list[Attempt]) -> dict:
    """A strat (or any group of attempts) for the report: outcomes (won / decided at even numbers; rounds with a
    TACTICS_STRAT_UNEVEN_GAP man gap counted apart), who stands where, lurks, mid, timings, execute, tells.
    `others` = the team's other attempts with a site hit (the tells' comparison)."""
    decided = [a.won for a in rounds if a.won is not None and not uneven(a)]
    gap = [a.won for a in rounds if a.won is not None and uneven(a)]
    return {
        "n": len(rounds), "demos": len({a.demo for a in rounds}), "won": sum(decided), "decided": len(decided),
        "uneven": len(gap), "uneven_won": sum(gap),
        "planted": sum(a.planted for a in rounds), "types": dict(Counter(a.round_type for a in rounds)),
        "players": _players(rounds), "mid": sum(bool(a.mid) for a in rounds),
        "commit": _spread([a.commit_t for a in rounds]), "hit": _spread([a.hit_t for a in rounds]),
        "lanes": _lanes(rounds), "sets": dict(Counter(a.set_id for a in rounds if a.set_id)),
        "execute": _execute(rounds), "tells": _tells(rounds, others), "keys": [a.key for a in rounds],
        "counter": counter(rounds),
        "left_after": dict(Counter(a.first_left for a in rounds if a.first and a.first_left)),
        "after_first": after_first(rounds), "utility": utility(rounds),
    }


def _stage(a: Attempt, t: float) -> str:
    """When a grenade flew in its round: before the commit (setup), from the commit to the plant (execute), after the
    plant, or, in a round with no plant, TACTICS_UTIL_LATE_SEC after the hit (a retake fight, not the execute)."""
    if a.plant_t is not None and t >= a.plant_t:
        return "post-plant"
    if a.plant_t is None and a.hit_t is not None and t >= a.hit_t + config.TACTICS_UTIL_LATE_SEC:
        return "post-plant"
    return "setup" if a.commit_t is not None and t < a.commit_t else "execute"


def utility(rounds: list[Attempt]) -> dict:
    """Every grenade of a play, grouped as a coach reads them: a smoke, molotov or HE by where it lands and when
    (setup / execute / post-plant), its throw spots listed under it; a flash by the CT spot it blinded (where it
    landed when it blinded nobody), whatever the throw spot. Each group counts the rounds it appeared in, so
    alternative setups show next to the usual one; a group seen in only one round is counted, not listed. `default`
    groups (the team's map control, thrown before the commit in most of its rounds whatever the play) are marked:
    the page lists them once, not under every play."""
    per: dict[tuple[str, str, str, str], list[tuple[Attempt, Nade]]] = {}
    for a in rounds:
        seen = set()
        for nd in a.nades:
            if nd.kind == "decoy":
                continue
            stage = _stage(a, nd.t)
            # a flash is for the CT spot it blinded (where it landed when it blinded nobody): one row either way
            key = (nd.kind, "for", nd.blinded[0] if nd.blinded else nd.to, stage) if nd.kind == "flash" \
                else (nd.kind, "lands", nd.to, stage)
            if key not in seen:
                seen.add(key)
                per.setdefault(key, []).append((a, nd))
    rows, once = [], 0
    for (kind, how, place, stage), hits in per.items():
        if len(hits) < 2:
            once += 1
            continue
        nds = [nd for _, nd in hits]
        who = [w for w in Counter(nd.thrower for nd in nds if nd.thrower).most_common(1) if 2 * w[1] > len(nds)]
        hit = [nd.t - a.hit_t for a, nd in hits if a.hit_t is not None]
        top_from = Counter(nd.frm for nd in nds).most_common(1)[0][0]
        drawn = [nd for nd in nds if nd.frm == top_from and nd.throw_xy and nd.land_xy]
        rows.append({"kind": kind, "how": how, "place": place, "stage": stage, "k": len(hits), "n": len(rounds),
                     "from": [{"region": r, "k": k} for r, k in Counter(nd.frm for nd in nds).most_common(3)],
                     "blinded": sum(bool(nd.blinded) for nd in nds),
                     "thrower": who[0][0] if who else None,
                     "vs_hit": round(statistics.median(hit), 1) if hit else None,
                     "throw_xy": _median_xy([nd.throw_xy for nd in drawn]), "land_xy": _median_xy([nd.land_xy for nd in drawn]),
                     # the drawn throws as (round key, throw time): the report animates one of them along its real flight
                     "members": [(a.key, nd.t) for a, nd in hits if nd in drawn]})
    order = {"setup": 0, "execute": 1, "post-plant": 2}
    rows.sort(key=lambda r: (order[r["stage"]], -r["k"], r["kind"], r["place"]))
    return {"groups": rows, "once": once}


def _median_xy(pts: list) -> tuple[float, float] | None:
    return (float(statistics.median(p[0] for p in pts)), float(statistics.median(p[1] for p in pts))) if pts else None


def after_first(rounds: list[Attempt]) -> dict:
    """When the call goes wrong, against the play's usual outcome: rounds whose entry died before any plant (the
    coach's "if their entry dies"), and rounds whose first duel was lost before the commit (an early pick); for
    each, how many still planted the play's site, how many never planted, the wins, and the median seconds from that
    death to the plant. A switch to the other site cannot be read here: a round is in a play by the site it hit."""
    def outcome(mine: list[Attempt], at) -> dict:
        same = [a for a in mine if a.plant_site == a.site]
        return {"n": len(mine), "planted": len(same), "none": sum(a.plant_site is None for a in mine),
                "won": sum(a.won is True for a in mine),
                "to_plant": round(statistics.median(a.plant_t - at(a) for a in same), 1) if same else None}
    entry = [a for a in rounds if a.entry_died and a.entry_death_t is not None
             and (a.plant_t is None or a.entry_death_t < a.plant_t)]
    early = [a for a in rounds if a.opening == "lost" and a.opening_t is not None and a.commit_t is not None
             and a.opening_t < a.commit_t]
    return {"entry": outcome(entry, lambda a: a.entry_death_t), "early": outcome(early, lambda a: a.opening_t),
            "base": {"n": len(rounds), "planted": sum(a.plant_site == a.site for a in rounds),
                     "won": sum(a.won is True for a in rounds)}}


def counter(rounds: list[Attempt]) -> dict:
    """How to beat it, in counts (module doc): results per CT setup met and per CTs anchoring the site (full buys
    only, rounds with a big man gap left out), the entry's fate and where his killer stood, the first rotation against
    the hit, retakes."""
    # full buys only: against an eco or a force the setup and the result are both the money
    fair = [a for a in rounds if a.won is not None and not uneven(a) and a.round_type == "full"]
    setups = _results(fair, lambda a: a.ct_setup)
    anchors = _results(fair, lambda a: on_site(a))
    died = [a for a in rounds if a.entry_died]
    where = Counter(a.entry_death for a in died if a.entry_death).most_common(3)
    killers = Counter(a.killed_from for a in died if a.killed_from).most_common(3)
    timed = [a.rotate_t - a.hit_t for a in rounds if a.rotate_t is not None and a.hit_t is not None]
    retakes = Counter(a.retake for a in rounds if a.retake)
    return {"setups": setups, "anchors": anchors,
            "entry": {"died": len(died), "of": sum(a.entry is not None for a in rounds),
                      "traded": sum(a.traded for a in died), "where": [{"region": r, "k": k} for r, k in where],
                      "killed_from": [{"region": r, "k": k} for r, k in killers]},
            "full_rounds": len(fair),
            "rotation": {"n": len(timed), "before_hit": sum(d < 0 for d in timed),
                         "median": round(statistics.median(timed), 1) if timed else None},
            "retake": {"tried": sum(retakes.values()), "defused": retakes.get("defused", 0)}}


def on_site(a: Attempt) -> str | None:
    """CTs anchoring the attacked site at the setup ("0", "1", "2+")."""
    if not a.ct_setup or a.site not in ("A", "B"):
        return None
    n = int(a.ct_setup.split("-")[0 if a.site == "A" else 2])
    return "2+" if n >= 2 else str(n)


def _results(rounds: list[Attempt], key) -> list[dict]:
    per: dict[str, list[bool]] = {}
    for a in rounds:
        k = key(a)
        if k is not None:
            per.setdefault(k, []).append(bool(a.won))
    return sorted(({"against": k, "n": len(v), "won": sum(v)} for k, v in per.items()), key=lambda r: (-r["n"], r["against"]))


def _lanes(rounds: list[Attempt]) -> list[dict]:
    """Every entry label at the hit over the strat's rounds: in how many rounds, how many players on average."""
    per: dict[str, list[int]] = {}
    for a in rounds:
        for label, n in a.entries:
            if not label.startswith(("dead ", "at ")):
                per.setdefault(label, []).append(n)
    return sorted(({"label": lb, "rounds": len(v), "players": round(sum(v) / len(v), 1)} for lb, v in per.items()),
                  key=lambda r: (-r["rounds"], r["label"]))


def _players(rounds: list[Attempt]) -> list[dict]:
    """Per player: his usual side of the attack at the commit (the lane: Lower T and Ruins are both Ramp, so a player
    who varies his exact spot still reads as the Ramp player), the regions he uses there, lurks, entries, bomb."""
    n = len(rounds)
    lanes: dict[str, Counter] = {}
    spots: dict[tuple[str, str], Counter] = {}
    xy: dict[str, tuple[float, float]] = {}
    for a in rounds:
        for pl in a.places:
            if pl.place in SPAWN_PLACES:      # a commit from spawn says nothing about where he plays
                continue
            lane = "lurk" if pl.how == "lurk" else (pl.lane or pl.place)
            lanes.setdefault(pl.player, Counter())[lane] += 1
            spots.setdefault((pl.player, lane), Counter())[pl.place] += 1
            if pl.xy is not None:
                xy.setdefault(f"{pl.player} {lane}", pl.xy)
    rows = []
    for player, c in lanes.items():
        if sum(c.values()) < n / 2:       # a stand-in or a player who died before most commits: no usual spot
            continue
        lane, k = min(c.items(), key=lambda x: (-x[1], x[0]))
        where = [r for r, _ in spots[(player, lane)].most_common(3)]
        rows.append({"player": player, "spot": lane, "where": where, "xy": xy.get(f"{player} {lane}"), "k": k, "n": n,
                     "alive": sum(c.values()), "entry": sum(a.entry == player for a in rounds),
                     "bomb": sum(a.bomb == player for a in rounds),
                     "others": [{"spot": p, "k": m} for p, m in c.most_common() if p != lane][:3]})
    return sorted(rows, key=lambda r: (-r["entry"], -r["k"], r["player"]))


def _execute(rounds: list[Attempt]) -> list[dict]:
    """Execute grenades (story step "execute") thrown in TACTICS_STRAT_SHOW_SHARE of the rounds: lineup,
    its usual thrower (when one player threw most of them) and a drawing position."""
    per: dict[str, list] = {}
    for a in rounds:
        seen = {}
        for nd in a.nades:
            if nd.stage == "execute":
                seen.setdefault(nd.lineup, nd)
        for lineup, nd in seen.items():
            per.setdefault(lineup, []).append(nd)
    need = config.TACTICS_STRAT_SHOW_SHARE * len(rounds)
    rows = []
    for lineup, nds in per.items():
        if len(nds) >= max(need, 2):
            who = [w for w in Counter(nd.thrower for nd in nds if nd.thrower).most_common(1) if 2 * w[1] > len(nds)]
            drawn = next((nd for nd in nds if nd.throw_xy and nd.land_xy), None)
            rows.append({"lineup": lineup, "kind": nds[0].kind, "frm": nds[0].frm, "to": nds[0].to, "k": len(nds),
                         "n": len(rounds), "thrower": who[0][0] if who else None, "thrower_k": who[0][1] if who else 0,
                         "throw_xy": drawn.throw_xy if drawn else None, "land_xy": drawn.land_xy if drawn else None})
    return sorted(rows, key=lambda r: (-r["k"], r["lineup"]))


def _tells(rounds: list[Attempt], others: list[Attempt]) -> list[dict]:
    """A grenade before the commit in TACTICS_STRAT_TELL_SHARE of these rounds (at least TACTICS_STRAT_TELL_MIN)
    and at least TACTICS_STRAT_TELL_LIFT more often than in the other attempts: what a CT sees early."""
    inside = Counter(x for a in rounds for x in a.before_commit())
    outside = Counter(x for a in others for x in a.before_commit())
    n, m = len(rounds), max(len(others), 1)
    rows = []
    for lineup, k in inside.items():
        k0 = outside.get(lineup, 0)
        if k >= config.TACTICS_STRAT_TELL_MIN and k / n >= config.TACTICS_STRAT_TELL_SHARE \
                and k / n - k0 / m >= config.TACTICS_STRAT_TELL_LIFT:
            rows.append({"lineup": lineup, "k": k, "n": n, "k0": k0, "n0": len(others),
                         "thrower": _usual_thrower(rounds, lineup)})
    return sorted(rows, key=lambda r: (-(r["k"] / r["n"] - r["k0"] / max(r["n0"], 1)), r["lineup"]))


def _usual_thrower(rounds: list[Attempt], lineup: str) -> str | None:
    """The player who threw most of them; None when it is spread over several (it is the lineup, not one player's
    habit)."""
    who = Counter(nd.thrower for a in rounds for ln, nd in a.before_commit().items() if ln == lineup and nd.thrower)
    top = who.most_common(1)
    return top[0][0] if top and 2 * top[0][1] > sum(who.values()) else None


def early_grenades(attempts: list[Attempt]) -> list[dict]:
    """Every grenade (whoever threw it: a CT sees the grenade, not the thrower) thrown before the commit in
    TACTICS_STRAT_SITE_TELL_MIN attempts, with when it usually flies and the sites those attempts went to. It calls a
    site when TACTICS_STRAT_SITE_TELL_SHARE of its attempts went there AND that beats the team's own split (one-sided
    exact binomial against the team's share of that site, two sites to pick from), Benjamini-Hochberg over every
    lineup listed at TACTICS_HABIT_FDR_Q; otherwise it is a default: thrown whatever the site, it tells a CT nothing."""
    hits = [a for a in attempts if a.site]
    base = Counter(a.site for a in hits)
    by: dict[str, Counter] = {}
    when: dict[str, list[float]] = {}
    lead: dict[str, list[float]] = {}
    for a in hits:
        for lineup, nd in a.before_commit().items():
            by.setdefault(lineup, Counter())[a.site] += 1
            when.setdefault(lineup, []).append(nd.t)
            if a.commit_t is not None:
                lead.setdefault(lineup, []).append(a.commit_t - nd.t)
    rows = []
    for lineup, c in by.items():
        n = sum(c.values())
        if n < config.TACTICS_STRAT_SITE_TELL_MIN:
            continue
        site, k = min(c.items(), key=lambda x: (-x[1], x[0]))
        p = binomial_p(k, n, base[site] / len(hits), 1.0, 2)
        rows.append({"lineup": lineup, "n": n, "sites": dict(c), "tell": site if k / n >= config.TACTICS_STRAT_SITE_TELL_SHARE else None,
                     "p": round(p, 4),
                     "t": round(statistics.median(when[lineup]), 1), "thrower": _usual_thrower(hits, lineup),
                     "lead": round(statistics.median(lead[lineup]), 1) if lead.get(lineup) else None})
    # every lineup listed is a test: a call must survive Benjamini-Hochberg over all of them, as the habits do
    passed = benjamini_hochberg([r["p"] for r in rows], config.TACTICS_HABIT_FDR_Q)
    for i, r in enumerate(rows):
        # a lopsided grenade that misses the false-discovery bar still leans (as a habit does), shown as such
        r["lean"] = r["tell"] if i not in passed and r["tell"] and r["p"] < config.TACTICS_HABIT_LEAN_P else None
        if i not in passed:
            r["tell"] = None
    return sorted(rows, key=lambda r: (r["tell"] is None, -r["n"], r["lineup"]))


def _spread(xs: list[float | None]) -> dict | None:
    v = sorted(x for x in xs if x is not None)
    if not v:
        return None
    return {"median": round(statistics.median(v), 1), "lo": round(v[0], 1), "hi": round(v[-1], 1), "n": len(v)}
