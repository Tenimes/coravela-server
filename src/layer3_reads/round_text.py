"""Plain-language output (design section 8): two lines per round and a playbook summary.

Line 1 = the tactic attempted: <opening><prefix><main>; <result>[; <pace>].
Line 2 = utility, pushes (layer 2's pushes.story, passed in by the caller) and roles.
Clock = in-game M:SS remaining up to the plant, "M:SS after plant" afterwards.
Wording rule: the engine sees positions, utility and fights, never intent or comms. It says what
happened and in what order ("after", never "because"); forbidden words: because, fake, intended,
decided, wanted, read, baited, mistake.
"""
from __future__ import annotations

from collections import Counter

from src import config
from src.clock import clock
from src.layer3_reads.playbook import Playbook
from src.layer2_round.before_hit import After, Prior
from src.layer2_round.round_reading import RoundReading
from src.layer2_round.round_roles import other
from src.layer2_round.ct_round import ct_line
from src.layer2_round.set_plays import MID, SetPlay
from src.layer2_round.site_hits import Episode, Run
from src.layer2_round.round_story import Phase, Spot, StoryGrenade

FORBIDDEN = ("because", "fake", "intended", "decided", "wanted", "read", "baited", "mistake")

FAKE_WORDS = {"team": ", 3+ men", "lurker": ", 1-2 men", "utility": ", nades only"}   # before_hit.fake_kind; never "fake" (intent)


def _n(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


class _Words:
    """Wording of one reading (holds the names and the plant time every clock needs)."""

    def __init__(self, rd: RoundReading, names: dict[str, str], sets: dict[str, SetPlay],
                 pushes: list[dict] | None = None):
        self.rd, self.names, self.sets, self.pushes = rd, names, sets, pushes or []

    def who(self, player: str | None) -> str:
        return self.names.get(player, player) if player else "?"

    def c(self, t: float) -> str:
        return clock(t, self.rd.plant_t)

    def mid(self, m) -> str:
        return f"Mid fight {self.c(m.t0)}-{self.c(m.t1)} ({_n(m.kills, 'kill')}, {_n(m.deaths, 'death')})"

    # ── line 1 ───────────────────────────────────────────────────────────────

    def line1(self, drop_pace: bool = False, drop_opening: bool = False) -> str:
        rd = self.rd
        main = self.no_hit() if rd.primary is None else self.main()
        text = f"{'' if drop_opening else self.opening()}{self.prefix()}{main}; {self.result()}"
        if rd.pace is not None and abs(rd.pace) >= config.TACTICS_PACE_PRINT_SEC and not drop_pace:
            text += f"; {'early' if rd.pace < 0 else 'late'} by {abs(rd.pace):.0f} s"
        return text + "."

    def opening(self) -> str:
        o = self.rd.opening
        if o is None or self.rd.men_after_opening is None:
            return ""
        t, ct = self.rd.men_after_opening
        if o.kind == "kill":
            return f"{self.who(o.player)} killed {self.who(o.other)} at {o.region} {self.c(o.t)}, {t}v{ct}; "
        return f"{self.who(o.player)} died at {o.region} {self.c(o.t)}, {t}v{ct}; "

    def prefix(self) -> str:
        rd, items = self.rd, []                     # (rank, time, text)
        if rd.prior is not None and rd.prior.grade != "position":
            items.append((0, rd.prior.t0, self.prior(rd.prior)))
        if rd.mid is not None and rd.primary is not None:
            m = rd.mid
            items.append((1, m.t0, self.mid(m)))
        for e in rd.earlier:
            items.append((2, e.t_start, f"{e.site} hit {self.c(e.hit_t)}{self.stop(e)}"))
        if rd.prior is not None and rd.prior.grade == "position":
            items.append((3, rd.prior.t0, self.prior(rd.prior)))
        chosen = sorted(sorted(items)[: config.TACTICS_PREFIX_MAX], key=lambda x: x[1])
        return "".join(f"{text}, then " for _, _, text in chosen)

    def prior(self, p: Prior) -> str:
        left = f"left {self.c(p.t1)}{self.after(p.after)}"
        if p.grade == "hit":
            where = f"stopped at {p.stopped_at}" if not p.on_site and p.stopped_at else f"on site {p.on_site}"
            return f"{p.site} hit {self.c(p.t0)} ({where}), {left}"
        if p.grade == "position":
            return f"{p.site} control ({p.peak} at {', '.join(p.regions[:2])} {self.c(p.t0)}-{self.c(p.t1)})"
        contact = f", contact at {p.contact_region}" if p.contact_region else ""
        if p.grade == "utility":
            what = (f"utility {p.set_id} {self.c(p.t0)}" if p.set_id else "utility") + (", loud" if p.loud else "") + contact
        elif p.grade == "loud":
            what = "loud" + contact
        elif p.grade == "contact":
            what = f"contact at {p.contact_region}"
        else:
            what = f"{p.on_site} on site" + contact
        return f"{p.site} first ({what}, {left})"

    def after(self, a: After | None) -> str:
        if a is None:
            return ""
        if a.opening and a.kind in ("kill", "death"):
            return f" after the opening {a.kind}"
        return {"death": f" after {self.who(a.who)} died at {a.region}",
                "kill": f" after {self.who(a.who)} killed {self.who(a.other)} at {a.region}",
                "saw": f" after {self.who(a.who)} saw a CT at {a.region}",
                "damage": f" after {self.who(a.who)} took damage at {a.region}",
                "ct_utility": f" after CT {a.other} landed at {a.region}",
                "smokes_expired": f" after smokes at {a.region} expired"}.get(a.kind, "")

    def main(self) -> str:
        rd, ep = self.rd, self.rd.primary
        if rd.kind == "split" and rd.split_with is not None:
            return self.split(ep, rd.split_with)
        if rd.kind == "solo":
            lurk = rd.roles.lurkers[0] if rd.roles.lurkers else None
            what = "plant" if ep.plant else "hit"
            who = self.who(lurk.player) if lurk else "?"
            others = f", {rd.solo_others}" if rd.solo_others else ""
            return f"{ep.site} solo {what} by {who} via {rd.solo_entry} {self.c(ep.hit_t)}{others}"
        commit = self.commit()
        if ep.printed is not None:
            head = "Fast " if rd.fast else ""
            name = self.setname(ep)
            where = "" if f" on {ep.site}" in name else f" on {ep.site}"     # a fold set's name already says the site
            return (f"{head}{name}{where} ({self.tokens(ep)}): {rd.shape}; {self.setup()}{commit}, "
                    f"hit {self.c(ep.hit_t)}{self.stop(ep)}")
        if rd.rush:
            return f"Rush {ep.site}: {rd.shape}; hit {self.c(ep.hit_t)}{self.stop(ep)}"
        return f"{ep.site} hit {self.c(ep.hit_t)}{self.stop(ep)}, no known set: {rd.shape}; {self.setup()}{commit}"

    def setname(self, ep: Episode) -> str:
        if ep.shared and ep.alternative and ep.alternative != ep.printed.set_id:
            return f"{ep.printed.set_id} or {ep.alternative} (shared tokens)"
        return ep.printed.set_id

    def tokens(self, ep: Episode) -> str:
        d = ep.printed
        # a fold set named after the full one can hold more tokens than the full set's core: never "3 of 2"
        core = max(len(self.sets[d.set_id].core), len(d.present)) if d.set_id in self.sets else len(d.present)
        excused = f", {len(d.excused)} excused" if d.excused else ""
        return f"{len(d.present)} of {core} tokens{excused}"

    def setup(self) -> str:
        s = self.rd.setup
        return (f"set up {self.c(s[0])} ({', '.join(s[1][:2])}), " if s else "") + self.ct_confirm()

    def ct_confirm(self) -> str:
        """CTs rotating to the attacked site before the hit: the defence reading the attempt early."""
        rd = self.rd
        if rd.ct is None or rd.primary is None:
            return ""
        rots = [x for x in rd.ct.rotations if x.dst == rd.primary.site and x.t < rd.primary.hit_t]
        return f"CTs to {rd.primary.site} {self.c(rots[0].t)} ({len(rots)}), " if rots else ""

    def ct(self) -> str:
        return ct_line(self.rd.ct, self.who, self.c) if self.rd.ct is not None else ""

    def commit(self) -> str:
        rd = self.rd
        if rd.commit_source == "spawn":
            return "committed from spawn"
        if rd.commit_t is None or rd.commit_source in ("solo", "unknown"):
            return "commit unclear"
        return f"committed {self.c(rd.commit_t)} ({rd.commit_source})"

    def stop(self, ep: Episode) -> str:
        h = ep.first
        if h.max_on or not h.stopped_at:
            return ""
        died = f", {h.deaths_in} died" if h.deaths_in else ""
        return f" (stopped at {h.stopped_at}{died})"

    def split(self, ep: Episode, other_side: Episode | Run) -> str:
        first = f"{ep.site} ({ep.max_on}{', planted' if ep.plant else ''})"
        if isinstance(other_side, Episode):
            where = "on site" if other_side.max_on else f"stopped at {other_side.first.stopped_at}"
            died = f", {other_side.deaths_in} died" if other_side.deaths_in else ""
            second = f"{other_side.site} ({other_side.peak_pres}, {where}{died})"
        else:
            second = f"{other_side.site} ({other_side.peak}, on site)"
        return f"Split: {first} and {second} hit {self.c(ep.hit_t)}"

    def no_hit(self) -> str:
        rd = self.rd
        kind = f"save {rd.saved_alive} alive" if rd.no_hit_kind == "save" else rd.no_hit_kind
        parts = [f"No site hit ({kind})"]
        if rd.mid is not None:
            m = rd.mid
            parts.append(self.mid(m))
        for c in rd.controls[:1]:
            parts.append(f"{c.site} control ({c.peak} at {', '.join(c.regions[:2])} {self.c(c.t0)}-{self.c(c.t1)})")
        for p in rd.pressures[:1]:
            parts.append(f"{p.site} pressure ({p.peak} on site)")
        pushed = self.push_list(None)
        if pushed:
            parts.append("pushes: " + pushed)
        return "; ".join(parts)

    def push_list(self, before: float | None, most: int | None = None) -> str:
        """The T side's pushes starting before `before` (None: the whole round). A round can hold many small pushes:
        only the `most` (default TACTICS_PUSH_PRINT_MAX) with the most players, then the earliest, are named, in
        time order."""
        mine = [p for p in self.pushes if p["side"] == "T" and (before is None or p["t"] < before)]
        most = config.TACTICS_PUSH_PRINT_MAX if most is None else most
        top = sorted(mine, key=lambda p: (-len(p["players"]), p["t"]))[:most]
        return ", ".join(f"{p['area']} {self.c(p['t'])} ({', '.join(p['players'])})"
                         for p in sorted(top, key=lambda p: p["t"]))

    def result(self) -> str:
        rd = self.rd
        text = "planted" if rd.planted else "no plant"
        ep = rd.primary
        if ep is not None:
            text += f", on site ({ep.max_on})" if ep.max_on else (f", stopped at {ep.first.stopped_at}"
                                                                  if ep.first.stopped_at else "")
        text += {True: ", round won", False: ", round lost", None: ""}[rd.won]
        if ep is not None:
            text += "".join(f"; re-hit {self.c(t)}" for t in ep.rehits)
            for e in rd.later:
                text += f"; then {e.site} hit {self.c(e.hit_t)} ({e.max_on}){', planted' if e.plant else ''}"
        if rd.bomb_down is not None:
            # dropped during the freeze time (before the round clock runs): "since the start", never "since 2:13"
            since = self.c(rd.bomb_down[1]) if rd.bomb_down[1] >= 0 else "the start"
            text += f"; bomb down at {rd.bomb_down[0]} since {since}"
        if rd.saved:
            text += f"; saved {rd.saved}"
        if rd.tags:
            text += f" ({', '.join(rd.tags)})"
        return text

    # ── line 2 ───────────────────────────────────────────────────────────────

    def line2(self, extra: bool = True, prep: bool = True, snipers: bool = True, o_players: bool = True,
              detail: bool = True, full_utility: bool = True, pushes: int | None = None) -> str:
        rd = self.rd
        if rd.primary is None:
            return ""
        util = [u for u in rd.utility if u.in_set or extra]
        if not util:
            listed = "none"
        elif full_utility:
            listed = "; ".join(f"{u.name} ({self.who(u.thrower)}{self.prep(u) if prep else ''})" for u in util)
        else:
            listed = f"{_n(len(util), 'grenade')} by {', '.join(sorted({self.who(u.thrower) for u in util}))}"
        parts = ["Utility before the commit: " + listed]
        # pushes after the commit are the hit itself (line 1); without a commit time, the hit bounds them. The label
        # stays short: the line is the state before the commit, and room under TACTICS_LINE_MAX_CHARS is scarce
        pushed = self.push_list(rd.commit_t if rd.commit_t is not None else rd.primary.hit_t, pushes)
        if pushed:
            parts.append(f"pushes: {pushed}")
        parts.append("roles: " + self.roles(snipers, o_players, detail))
        if rd.men_at_commit is not None:
            parts.append(f"{rd.men_at_commit[0]}v{rd.men_at_commit[1]} at commit")
        return "; ".join(parts) + "."

    @staticmethod
    def prep(u) -> str:
        if u.prep is None:
            return ""
        return f", {u.prep:.1f}s prep" if u.prep >= config.TACTICS_PREP_MIN_SEC else ", quick throw"

    def roles(self, snipers: bool, o_players: bool, detail: bool) -> str:
        ro, site = self.rd.roles, self.rd.primary.site
        bits = []
        if ro.entry:
            died = (", died" + (f", traded by {self.who(ro.traded_by)}" if ro.traded_by else "")) if ro.entry_died else ""
            bits.append(f"entry {self.who(ro.entry)} ({ro.entry_region}){died}")
        bits.append(f"bomb {self.who(ro.bomb)}")
        for lk in ro.lurkers:
            if lk.post in ("planted", "hit"):
                bits.append(f"lurk {self.who(lk.player)} ({self.rd.solo_entry}, {lk.post})")
            else:
                contact = f", contact at {lk.contact_region}" if lk.contact_region and detail else ""
                bits.append(f"lurk {self.who(lk.player)} ({lk.region}, {lk.pre} then {lk.post}{contact})")
        o = other(site)
        named = [p for p in ro.o_players if p not in {lk.player for lk in ro.lurkers}]
        if o_players and named:
            if len(named) > config.TACTICS_OTHER_SITE_MAX_NAMED:
                bits.append(f"{len(named)} staged {o} side")
            else:
                label = f"{o} player" if len(named) == 1 else f"{o} players"
                bits.append(f"{label} {', '.join(self.who(p) for p in named)}")
        if snipers:
            bits += [f"{kind} {self.who(p)} ({region})" for p, kind, region in ro.snipers]
        return ", ".join(bits)


def round_lines(rd: RoundReading, names: dict[str, str] | None = None,
                sets: dict[str, SetPlay] | None = None, pushes: list[dict] | None = None) -> tuple[str, str]:
    """(line 1, line 2). `pushes`: the round's pushes as layer 2 tells them (pushes.story), passed in so the wording
    never computes area control; None leaves them out. Over-long lines drop details in a fixed order (design R step 4,
    extended where the design's list was not enough on simulated rounds): line 2 drops extra grenades, prep texts,
    snipers, other-site players, lurker contact details, then lists the grenades as a count; the pushes then fill
    the room left (_add_pushes). Line 1 drops pace, then the opening duel. Everything dropped is still in the
    reading."""
    w = _Words(rd, names or {}, sets or {}, pushes)
    limit = config.TACTICS_LINE_MAX_CHARS
    drops: dict = {"pushes": 0}
    two = w.line2(**drops)
    for key in ("extra", "prep", "snipers", "o_players", "detail", "full_utility"):
        if len(two) <= limit:
            break
        drops[key] = False
        two = w.line2(**drops)
    two = _add_pushes(w, limit, two, drops)
    one = w.line1()
    if len(one) > limit:
        one = w.line1(drop_pace=True)
    if len(one) > limit:
        one = w.line1(drop_pace=True, drop_opening=True)
    return one, two


def _add_pushes(w: _Words, limit: int, two: str, drops: dict) -> str:
    """Line 2 (`two`, made with `drops`) with as many pushes as fit in the room it leaves. Only the prep texts give
    way to them (a push says more than "quick throw"): pushes never cost a grenade, a sniper or a role the line
    shows without them; when none fits, the line stays as it is."""
    for most in range(config.TACTICS_PUSH_PRINT_MAX, 0, -1):
        for prep in ({}, {"prep": False}):
            line = w.line2(**{**drops, **prep, "pushes": most})
            if len(line) <= limit:
                return line
    return two


def ct_text(rd: RoundReading, names: dict[str, str] | None = None) -> str:
    """A third line: the CT side of the round (setup, peeks, rotations, retake); empty when nothing was read."""
    return _Words(rd, names or {}, {}).ct()


def story_lines(rd: RoundReading, names: dict[str, str] | None = None) -> list[str]:
    """The round story (story.py), one line per step in time order:
        1:45 Mid control (Krabeni, dziugss): flash #4 T Spawn > Middle (cmtry, blinded sFade8 2.1 s); ...
        1:30 Cave control (xfl0ud): ...; xfl0ud cleared after Krabeni's flash
        1:28 commit on B (play P2): Krabeni, cmtry, dziugss Ramp; xfl0ud from Cave; dem0n lurking B Long
        Execute: smoke #1 Ruins > B Short (cmtry), molotov Ruins > Bombsite B (dziugss)
        Hit 1:20: planted, on site (4), round won
    Every grenade of the round is in one of the lines (the last one lists those that fit no step)."""
    st = rd.story
    if st is None:
        return []
    w = _Words(rd, names or {}, {})
    lines = [_phase_line(w, ph) for ph in st.phases]
    if st.commit_t is not None:
        play = f" (play {rd.play_id})" if rd.play_id else ""
        lines.append(f"{w.c(st.commit_t)} commit on {st.site}{play}: " + "; ".join(_spot_text(w, s) for s in st.spots))
    if st.execute is not None:
        lines.append("Execute: " + ", ".join(_grenade_text(w, g) for g in st.execute.grenades))
    lines.append(f"Hit {w.c(rd.primary.hit_t)}: {w.result()}" if rd.primary is not None else w.no_hit())
    if st.post_spots:
        kills = [f"{w.who(c.player)} {'killed ' + w.who(c.other) if c.kind == 'kill' else 'died'} {w.c(c.t)}"
                 for c in st.post_kills]
        lines.append("Post-plant: " + "; ".join(f"{', '.join(w.who(p) for p in s.players)} {s.place}" for s in st.post_spots)
                     + (" - " + ", ".join(kills) if kills else ""))
    post = [g for g in st.other if rd.plant_t is not None and g.throw_t >= rd.plant_t]
    pre = [g for g in st.other if g not in post]
    for label, group in (("Post-plant utility", post), ("Other utility", pre)):
        if group:
            lines.append(f"{label}: " + ", ".join(f"{_grenade_text(w, g)} {w.c(g.throw_t)}" for g in group))
    return lines


def _phase_line(w: _Words, ph: Phase) -> str:
    if ph.kind == "first":
        who = f" ({', '.join(w.who(p) for p in ph.players)})" if ph.players else ""
        util = ": " + ", ".join(_grenade_text(w, g) for g in ph.grenades) if ph.grenades else ""
        kind = FAKE_WORDS.get(ph.fake or "", "")
        return f"{w.c(ph.t0)} {ph.area[0]} first{kind}{who}{util}; left {w.c(ph.t1)}"
    text = f"{w.c(ph.t0)} {ph.area} control ({', '.join(w.who(p) for p in ph.players)}"
    text += ", uncontested)" if ph.contested is False else ")"
    timed = [(c.t, f"{w.who(c.player)} killed {w.who(c.other)}") for c in ph.kills]
    timed += [(c.t, f"{w.who(c.player)} died") for c in ph.deaths]
    if ph.cleared_by is not None:
        # in time order: right after the clearing kill, else at the end ("xfl0ud died; xfl0ud cleared" read as a ghost)
        by_kill = [c.t for c in ph.kills if c.player == ph.cleared_by]
        timed.append((by_kill[0] if by_kill else float("inf"), f"{w.who(ph.cleared_by)} cleared" +
                      (f" after {w.who(ph.supported_by)}'s flash" if ph.supported_by else "")))
    events = [e for _, e in sorted(timed, key=lambda x: x[0])]
    if ph.grenades:
        text += ": " + ", ".join(_grenade_text(w, g) for g in ph.grenades)
    return text + ("; " + "; ".join(events) if events else "")


def _grenade_text(w: _Words, g: StoryGrenade) -> str:
    name = g.kind + (f" #{g.number}" if g.number is not None else "")
    path = f"{g.throw_region} > {g.land_region}" if g.throw_region != "?" else f"> {g.land_region}"
    who = [w.who(g.thrower)] if g.thrower else []
    who += [f"blinded {w.who(v)} {dur:.1f} s" for v, dur in g.blinded]
    return f"{name} {path}" + (f" ({', '.join(who)})" if who else "")


def _spot_text(w: _Words, s: Spot) -> str:
    who = ", ".join(w.who(p) for p in s.players)
    return {"pack": f"{who} {s.place}", "from": f"{who} from {s.place}", "lurk": f"{who} lurking {s.place}"}.get(
        s.how, f"{who} {s.place}")


def play_text(p, pb: Playbook) -> str:
    """One play of the playbook (plays.py): where, how often, what it looks like, how it went."""
    mine = [r for r in pb.readings if r.play_id == p.id]
    won = [r.won for r in mine if r.won is not None]
    record = f", won {sum(won)} of {len(won)}" if won else ""
    phases = " > ".join(p.phases) if p.phases else "straight to the site"
    utility = "; ".join(p.core) if p.core else "no recurring lineup"
    return (f"\n{p.id} on {p.site} (play): {len(p.rounds)} rounds from {p.demos} demos, read in {len(mine)}, "
            f"planted {sum(r.planted for r in mine)}{record}.\n  taken before: {phases}\n"
            f"  at the commit: {p.positions}\n  utility: {utility}")


def playbook_summary(pb: Playbook) -> str:
    kinds = Counter(r.kind for r in pb.readings)
    sites = Counter(r.final_site for r in pb.readings if r.final_site)
    lines = [f"Rounds: {len(pb.readings)}. " + ", ".join(f"{k} {n}" for k, n in kinds.most_common())
             + ("; primary site " + ", ".join(f"{s} {n}" for s, n in sorted(sites.items())) if sites else "")]
    lines.append("Readings: leave-one-demo-out (each demo read with a fit on the team's other demos)." if pb.lodo
                 else "Readings: in-sample (fitted on the same rounds they describe).")
    if pb.staples:
        rule = "no site preference, shown" if pb.staples_decided else "provisional: thrown in most buy rounds"
        lines.append(f"Staples ({rule}; never a site tell): " + "; ".join(sorted(pb.staples)))
    for sp in (sp for sp in pb.sets if sp.site == MID):
        thrown = [key for key, th in pb.throws.items()
                  if len({t.token for t in th} & set(sp.core)) >= config.TACTICS_SET_MIN_TOKENS]
        lines.append(f"\n{sp.id} (control set, mid utility): thrown in {len(thrown)} rounds.")
        lines.extend(f"  - {t}" for t in sp.core)
    for sp in (sp for sp in pb.sets if sp.site != MID):
        mine = [r for r in pb.readings if r.set_id == sp.id]
        won = [r.won for r in mine if r.won is not None]
        record = f", won {sum(won)} of {len(won)}" if won else ""
        lines.append(f"\n{sp.id} on {sp.site}: run in {len(mine)} rounds, planted {sum(r.planted for r in mine)}{record}.")
        lines.extend(f"  - {t}" for t in sp.core)
        for v in [v for v in pb.variants if v.set_id == sp.id]:
            lines.append(f"  variant {v.index} ({len(v.rounds)} rounds): {v.typical}")
    lines += [play_text(p, pb) for p in pb.plays]
    for tp in pb.templates:
        demos = len({k.rsplit(":", 1)[0] for k in tp.rounds})
        lines.append(f"\nStaging template {tp.id} (before the commit on {tp.site}): {len(tp.rounds)} rounds, "
                     f"{demos} demos; {tp.typical}.")
    if pb.position_types:
        sizes = ", ".join(str(len(t)) for t in pb.position_types)
        lines.append(f"\nRounds without a set play fall into {len(pb.position_types)} position types (sizes {sizes}).")
    return "\n".join(lines)
