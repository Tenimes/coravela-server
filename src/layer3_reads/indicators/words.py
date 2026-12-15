"""Plain English for a coach (designs/indicators_design.md, section 6): every sign (X) and every play (Y) as a phrase
that needs no explanation. No internal ids and no abbreviations; times as the pages' one clock prints them
(src/clock.py: "by 1:15 left (40 s in)"). The sides are named ("the CTs hear 3 or more Ts running on B"); "they" is the
scouted team, whose name the page's sentence carries ("When <sign>, FUT runs <play>"). The vocabulary is the pages'
(src/report/glossary.py): a family is a "plan", a type a "setup"; on CT the plans are named by weight ("the B-heavy
plan"), never "stack" (three CTs on the B side is the normal shape, not a stack), and `ct_words` drops the transit
areas (walked through, not held: the CT cards' reading) from a CT name.

`say` words a sign, `play` a play (its noun and the verb the sentence uses); `level_label` the three levels. A sign
naming a play (the round before's family or type) takes the play's noun from `nouns` (raw name -> noun)."""
from __future__ import annotations

import re

from src import config
from src.clock import clock
from src.layer3_reads.indicators.model import SPECS, other
from src.layer3_reads.indicators.tree import ANY

LEVEL_LABELS = {"site": "Site (A / B / no plant)", "coarse": "Plan (A stack, B stack, split, default)",
                "fine": "Setup (who stands where)", "variant": "Setup variant"}
CT_LEVEL_LABELS = {"coarse": "Plan (A-heavy, B-heavy, Mid-heavy, spread)",
                   "fine": "Where the five stood when set (not where they held)"}
GROUPS = {"A": "on A", "B": "on B", "Mid": "in Mid"}
WEAPONS = {"AWP": "AWP", "rifle": "rifle", "smg": "SMG", "sniper": "scout or auto-sniper", "shotgun": "shotgun",
           "mg": "machine gun", "pistol": "pistol"}
NADES = {"smoke": "smoke", "flash": "flash", "molotov": "molotov", "incendiary": "incendiary", "he": "HE grenade",
         "decoy": "decoy", "fire": "molotov or incendiary", ANY: "grenade (any kind)"}
ROUND = {"pistol": "it is the pistol round", "pistol after the half": "it is the second-half pistol round",
         "2nd of the half": "it is the 2nd round of the half", "3rd of the half": "it is the 3rd round of the half",
         "overtime": "it is an overtime round", "other": "it is round 4 or later of the half"}
HOW = {("won", "elimination"): "by killing all five", ("lost", "elimination"): "with all five of them killed",
       ("won", "the bomb"): "with the bomb exploding", ("lost", "the bomb"): "to the bomb exploding",
       ("won", "the defuse"): "with a defuse", ("lost", "the defuse"): "to a defuse",
       ("won", "time"): "on time", ("lost", "time"): "on time"}


class _Sides:
    """The scouted side `me` and the side that perceives it, worded."""

    def __init__(self, side: str):
        self.me, self.them = side, other(side)
        self.see = f"the {self.them}s"                # "the CTs"
        self.one = f"a {side}"                         # "a T"


def _parts(v: str) -> tuple[list[str], str]:
    """A tree.py variant: its parts and the cumulative time as words (" by 1:15 on the clock", or "")."""
    parts = [] if v in (ANY, "") else v.split(" @ ")
    by = next((p for p in parts if p.startswith("by ")), None)
    return [p for p in parts if not p.startswith("by ")], f" {on_clock(_secs(by))}" if by else ""


def _secs(text: str) -> float:
    return float(re.findall(r"[\d.]+", text)[0])


def on_clock(t: float) -> str:
    """Seconds since freeze end as the pages' clock prints a deadline: "by 1:15 left (40 s in)"."""
    return f"by {clock(t)} left ({int(t)} s in)"


def where(area: str) -> str:
    """An area or a group with its preposition: "on B", "in Mid", "on Ramp", "in A Main", "at CT spawn" (a raw
    region id's underscores read as spaces: "T_spawn" -> "at T spawn")."""
    area = area.replace("_", " ")
    if area in GROUPS:
        return GROUPS[area]
    if area.endswith(" site") or area == "Ramp":
        return f"on {area}"
    return f"at {area}" if "spawn" in area else f"in {area}"


def _range(v: str) -> str:
    """A bin as words: "1-2" -> "1 or 2", "2-3" -> "2 or 3", "3+" -> "3 or more", "4+" -> "4 or more"."""
    if v.endswith("+"):
        return f"{v[:-1]} or more"
    lo, _, hi = v.partition("-")
    return f"{lo} or {hi}" if hi and int(hi) == int(lo) + 1 else f"{lo} to {hi}" if hi else v


def _team(v: str) -> str:
    return " ".join(w[:1].upper() + w[1:] for w in v.replace("-", " ").split())


# ── the signs ─────────────────────────────────────────────────────────────────────────────────────────────────────


def _seen(v, s, n):
    parts, when = _parts(v)
    if not parts:
        return f"{s.see} see {s.one}{when}"
    who = parts[1] if len(parts) > 1 else s.one
    return f"{s.see} see {who} {where(parts[0])}{when}"


def _weapon(v, s, n):
    parts, when = _parts(v)
    return f"{s.see} see or hear {s.one} {WEAPONS.get(parts[0], parts[0])}{when}"


def _shown(v, s, n):
    parts, when = _parts(v)
    what = "only pistols (an eco)" if parts[0] == "only pistols" else "a rifle or an AWP (a buy)"
    return f"{s.see} see {what}{when or ' by the first fight'}"


def _nade(v, s, n):
    parts, when = _parts(v)
    parts = parts or [ANY]
    kind = f"{s.one} {NADES.get(parts[0], parts[0])}"
    return f"{kind} lands {where(parts[1])}{when}" if len(parts) > 1 else f"{s.see} notice {kind}{when}"


def _steps(v, s, n):
    parts, when = _parts(v)
    if not parts:
        return f"{s.see} hear {s.one}{when}"
    count = parts[1] if len(parts) > 1 else "1"
    who = s.one if count == "1" else f"{_range(count if count.endswith('+') else count + '+')} {s.me}s"
    return f"{s.see} hear {who} {where(parts[0])}{when}"


def _runners(v, s, n):
    parts, when = _parts(v)
    return (f"{s.see} hear {config.TRIGGER_RUNNERS_MIN} or more {s.me}s running"
            f"{' ' + where(parts[0]) if parts else ''}{when}")


def _contact(v, s, n):
    parts, when = _parts(v)
    return f"the first fight of the round is {where(parts[0])}{when}" if parts else \
        f"the first fight of the round starts{when}"


def _first_kill(v, s, n):
    parts, when = _parts(v)
    if not parts:
        return f"the first kill happens{when}"
    place = f" {where(parts[1])}" if len(parts) > 1 else ""
    return f"the first kill is a {parts[0]}{place}{when}"


def _seen_p(v, s, n):
    parts, when = _parts(v)
    return f"{s.see} see {parts[0]}{' ' + where(parts[1]) if len(parts) > 1 else ''}{when}"


def _weapon_p(v, s, n):
    parts, when = _parts(v)
    return f"{s.see} see {parts[1]} with {_article(WEAPONS.get(parts[0], parts[0]))}{when}"


def _whose(side: str, player: str, s) -> str:
    """"dem0n" for one of the scouted side, "the Ts' Krabeni" for one of the other side."""
    return player if side == s.me else f"the {side}s' {player}"


def _first_death(v, s, n):
    parts, when = _parts(v)
    place = f" {where(parts[2])}" if len(parts) > 2 else ""
    return f"{_whose(parts[0], parts[1], s)} is the round's first kill{place}{when}"


def _first_kill_by(v, s, n):
    parts, when = _parts(v)
    return f"{_whose(parts[0], parts[1], s)} gets the round's first kill{when}"


def _prev_first_death(v, s, n):
    parts = v.split(" @ ")
    place = f" {where(parts[1])}" if len(parts) > 1 else ""
    res = f" and they {parts[2]} it" if len(parts) > 2 else ""
    return f"{parts[0]} died first last round{place}{res}"


def _gap(v, s, n):
    what, _, since = v.partition(" @ ")
    ago = "last round" if since == "1" else f"{_range(since)} rounds ago"
    return f"they last ran {n(what)} {ago}"


def _family_result(v, s, n):
    what, _, res = v.rpartition(", ")
    return f"they ran {n(what)} last round and {res} it"


def _prev_result(v, s, n):
    res, _, how = v.partition(" by ")
    return f"they {res} last round {HOW.get((res, how), 'by ' + how.replace('_', ' '))}"


def _prev_site(v, s, n):
    who = "they" if s.me == "T" else "the Ts"
    return f"{who} went to neither site last round" if v == "none" else f"{who} went {v} last round"


def _plant(ago: str):
    def f(v, s, n):
        who = "they" if s.me == "T" else "the Ts"
        return f"there was no plant {ago}" if v == "no plant" else f"{who} planted {v} {ago}"
    return f


def _streak(v, s, n):
    res, _, k = v.partition(" ")
    return f"they have {res} {_range(k) if k.endswith('+') else 'exactly ' + k} round{'' if k == '1' else 's'} in a row"


def _not(ind_id: str, v: str, s, by: str) -> str | None:
    """The plain negation of a sign that has one ("the CTs have heard no T on Ramp"), else None."""
    parts, _ = _parts(v)
    at = f" {where(parts[-1])}" if parts and ind_id in ("seen", "steps", "contact") else ""
    if ind_id == "nade":
        kind = NADES.get(parts[0], parts[0]) if parts and parts[0] != ANY else "grenade"
        return (f"no {s.me} {kind} has landed {where(parts[1])} {by}" if len(parts) > 1 else
                f"{s.see} have noticed no {s.me} {kind} {by}")
    if ind_id == "seen":
        return f"{s.see} have seen no {s.me}{at} {by}"
    if ind_id == "steps":
        if len(parts) > 1 and parts[1] != "1":
            return f"{s.see} have not heard {_range(parts[1] + '+' if not parts[1].endswith('+') else parts[1])} " \
                   f"{s.me}s {where(parts[0])} {by}"
        return f"{s.see} have heard no {s.me}{f' {where(parts[0])}' if parts else ''} {by}"
    if ind_id == "runners":
        return f"{s.see} have not heard {config.TRIGGER_RUNNERS_MIN} or more {s.me}s running" \
               f"{' ' + where(parts[0]) if parts else ''} {by}"
    if ind_id == "contact":
        return f"the round's first fight has not been{at} {by} (none yet, or elsewhere)" if at else \
            f"there has been no fight {by}"
    if ind_id == "first_kill":
        if not parts:
            return f"nobody has died {by}"
        place = f" {where(parts[1])}" if len(parts) > 1 else ""
        return f"the round's first kill has not been a {parts[0]}{place} {by}"
    if ind_id == "weapon":
        return f"{s.see} have not seen or heard {_article(s.me + ' ' + WEAPONS.get(parts[0], parts[0]))} {by}"
    return None


def _absent(v, s, n):
    """A sign that did NOT happen by a time ("<key> @ by 30 s") or before they are set ("<key> @ before set")."""
    key, _, when = v.rpartition(" @ ")
    ind_id, _, inner = key.partition(":")
    by = "before they are set" if when == "before set" else on_clock(_secs(when))
    plain = _not(ind_id, inner, s, by)
    return plain or f"there is still no sign {by} that {say(ind_id, inner, s.me, None)}"


_SIDE = {"us": "them", "them": "their opponent", "both": "both teams"}
_SIGNS = {
    "seen": _seen, "weapon": _weapon, "shown": _shown, "nade": _nade, "steps": _steps, "runners": _runners,
    "contact": _contact, "first_kill": _first_kill, "family_gap": _gap, "seen_p": _seen_p, "weapon_p": _weapon_p,
    "absent": _absent, "first_death": _first_death, "first_kill_by": _first_kill_by, "prev_first_death": _prev_first_death, "type_gap": _gap,
    "prev_family_result": _family_result, "prev_type_result": _family_result, "prev_result": _prev_result, "prev_site": _prev_site,
    "prev_plant": _plant("last round"), "prev2_plant": _plant("two rounds ago"), "streak": _streak,
    "first_step": lambda v, s, n: f"{s.see} hear the first {s.me} footstep {on_clock(_secs(v))}",
    "quiet": lambda v, s, n: f"{s.see} have heard no {s.me} footstep {on_clock(_secs(v))}",
    "pace": lambda v, s, n: f"they are not set up {on_clock(config.INDICATOR_FAST_SETUP_SEC)} (no fast hit)",
    "prev_pace": lambda v, s, n: (f"they set up fast last round ({on_clock(config.INDICATOR_FAST_SETUP_SEC)})"
                                  if v == "fast" else "they did not set up fast last round"),
    "round": lambda v, s, n: ROUND.get(v, f"it is the {v} round"),
    "score": lambda v, s, n: "the score is level" if v == "level" else f"they are {v} on the score",
    "match_point": lambda v, s, n: f"it is match point for {_SIDE.get(v, v)}",
    "opponent": lambda v, s, n: f"they play {_team(v)}",
    "timeout": lambda v, s, n: f"{'they' if v == 'us' else _SIDE.get(v, v)} called a timeout before the round",
    "prev_outcome": lambda v, s, n: f"they {v} last round",
    "prev_eco": lambda v, s, n: "they lost last round to an eco",
    "prev_fight": lambda v, s, n: (f"they {v.split()[0]} last round's fights by {config.INDICATOR_BIG_FIGHT_KILLS} "
                                   f"or more kills"),
    "prev_saved": lambda v, s, n: ("none of them survived last round" if v == "0" else
                                   f"{_range(v)} of them survived last round"),
    "loss_level": lambda v, s, n: f"their loss bonus is at level {v}",
    "prev_type": lambda v, s, n: f"they ran {n(v)} last round",
    "prev_family": lambda v, s, n: f"they ran {n(v)} last round",
    "prev2_type": lambda v, s, n: f"they ran {n(v)} two rounds ago",
    "prev2_family": lambda v, s, n: f"they ran {n(v)} two rounds ago",
    "family_repeat": lambda v, s, n: ("they ran the same play family in each of the last two rounds" if v == "same"
                                      else "they changed play family between the last two rounds"),
    "plant_repeat": lambda v, s, n: (f"the last two rounds ended with {'the same plant' if v == 'same' else 'different plants'}"
                                     " (A, B or none)"),
}


def _g(v: str) -> str:
    return f" {GROUPS.get(v, 'on ' + v)}" if v and v != ANY else ""


# the layer-2 triggers, in plain words (src/layer2_round/triggers/model.py SPECS; the sides are absolute there)
_TRIGGERS = {
    "U1": lambda v: (f"a T smoke or molotov lands on the {v} site or an entrance to it" if v and v != ANY else
                     "a T smoke or molotov lands on a site or an entrance to it"),
    "U2": lambda v: f"{config.TRIGGER_BURST_MIN} T grenades go off{_g(v)} within {config.TRIGGER_BURST_SEC:g} s",
    "U3": lambda v: f"a T flash blinds a CT{_g(v)}",
    "U4": lambda v: f"the Ts throw no grenade for {config.TRIGGER_LULL_SEC:g} s after one",
    "U5": lambda v: (f"a T smoke or molotov lands on the other site{f' ({v})' if v and v != ANY else ''} after "
                     f"their first site take"),
    "U6": lambda v: "a T smoke lands in Mid",
    "C1": lambda v: f"the first exchange of damage is{_g(v)}" if v and v != ANY else
    "the first exchange of damage happens",
    "C2": lambda v: f"the opening kill is a {v}" if v in ("T", "CT") else "the opening kill happens",
    "C3": lambda v: f"a T dies and is not traded within {config.TACTICS_TRADE_SEC:g} s",
    "C4": lambda v: f"2 players die{_g(v)} within {config.TRIGGER_FIGHT_SEC:g} s",
    "C5": lambda v: "a T kills a CT he has just flashed",
    "C6": lambda v: "a CT kills a T with the AWP",
    "M1": lambda v: {"up": "the Ts go 2 players up", "down": "the Ts go 2 players down"}.get(
        v, "one side goes 2 players up"),
    "I1": lambda v: f"the CTs see a T{_g(v)}",
    "I2": lambda v: f"the CTs see 2 Ts together{_g(v)}",
    "I3": lambda v: "the CTs see or hear a T AWP",
    "I4": lambda v: f"the CTs have seen no T and had no fight {on_clock(config.TRIGGER_QUIET_SEC)}",
    "S1": lambda v: f"the CTs hear {config.TRIGGER_RUNNERS_MIN} or more Ts running{_g(v)}",
    "S2": lambda v: f"the CTs hear Ts{_g(v)} before seeing any there",
    "S3": lambda v: f"the CTs hear T shots{_g(v)}",
    "K1": lambda v: (f"with {clock(config.TELLS_READ_LATE_SEC)} left there is no plant and the Ts have been "
                     f"working {f'the {v} site' if v and v != ANY else 'a site'}"),
    "CT4": lambda v: f"the Ts see a CT{_g(v)}",
    "CT5": lambda v: f"the Ts notice a CT grenade{_g(v)}",
    "B1": lambda v: f"the CTs see the T bomb carrier{_g(v)}",
}


def say(ind_id: str, variant: str, side: str, nouns: dict[str, str] | None = None) -> str:
    """A sign in plain words, lower case first (it follows "When"): `side` is the scouted side, `nouns` the plays'
    nouns by raw name (a sign naming the round before's family or type)."""
    s = _Sides(side)
    n = (lambda raw: (nouns or {}).get(raw) or play("coarse" if _kind(raw) else "fine", raw, side)["noun"])
    if ind_id in _SIGNS:
        return _SIGNS[ind_id](variant, s, n)
    if ind_id in _TRIGGERS:
        return _TRIGGERS[ind_id](variant)
    raise KeyError(f"no words for the sign {ind_id!r}")


# ── the plays ─────────────────────────────────────────────────────────────────────────────────────────────────────

_KIND = (("A stack", "A stack"), ("B stack", "B stack"), ("Mid/split", "split through Mid"),
         ("default spread", "default"), ("other", "unusual setup"))
_CT_KIND = {"A stack": "A-heavy", "B stack": "B-heavy", "split through Mid": "Mid-heavy", "default": "spread"}


def _kind(family: str | None, side: str = "T") -> str | None:
    kind = next((w for k, w in _KIND if family and family.startswith(k)), None)
    return _CT_KIND.get(kind, kind) if side == "CT" else kind


def _article(noun: str) -> str:
    return f"an {noun}" if noun[:1].lower() in "aeiou" else f"a {noun}"


def _areas(text: str) -> str:
    """"Ramp/Cave" -> "Ramp and Cave", "Donut/CT spawn/A site" -> "Donut, CT spawn and A site"."""
    a = text.split("/")
    return a[0] if len(a) == 1 else f"{', '.join(a[:-1])} and {a[-1]}"


def _setup(name: str) -> str:
    """A formation type's name as its setup: "4 Ramp, 1 Cave (1 dead before the hit) (2)" -> "4 Ramp + 1 Cave, with
    one player dead before the hit (another round shape)" (a death is never "lost"; a name two types share is told
    apart by the page's own example rounds, never by a number)."""
    m = re.match(r"^(.*?)(?: \((\d+) dead before ([^)]*)\))?(?: \((\d+)\))?$", name)
    body, dead, when, version = m.group(1), m.group(2), m.group(3), m.group(4)
    out = body.replace(", ", " + ")
    if dead:
        who = "one player" if dead == "1" else f"{dead} players"
        out += f", with {who} dead before {when}"
    return out + (" (a second group with the same name)" if version else "")


def _family_noun(name: str, side: str = "T") -> str:
    kind = _kind(name, side)
    if kind in ("default", "unusual setup", "spread"):
        return {"default": "the default (spread over the map)", "spread": "the spread plan (no side favoured)",
                "unusual setup": "an unusual setup (fits no plan)"}[kind]
    m = re.match(r"^.*? \((.*)\)$", name)
    noun = f"the {kind} plan" if side == "CT" else f"the {kind}"
    return noun + (f" ({_areas(m.group(1))})" if m else "")


def ct_raw(name: str, transit) -> str:
    """A CT play's raw name without its transit areas (walked through, not held: the CT cards' reading), before
    `play` words it: a setup's "1 B Short, 1 CT spawn, 1 Cave (1 dead before they are set)" -> "1 B Short, 1 Cave,
    1 arriving (1 dead before they are set)", a plan's "A stack (Donut/CT spawn/A site)" -> "A stack (Donut/A site)"."""
    transit = set(transit or ())
    if not re.match(r"^\d+ ", name):
        m = re.match(r"^(.*? \()([^()]*)(\).*)$", name)
        kept = [a for a in m.group(2).split("/") if a not in transit] if m else []
        return f"{m.group(1)}{'/'.join(kept)}{m.group(3)}" if kept else name
    body, tail = re.match(r"^([^()]*?)((?: \(.*)?)$", name).groups()
    parts = [x.strip() for x in body.split(",") if x.strip()]
    moving = sum(int(x.split(" ", 1)[0]) for x in parts if x.split(" ", 1)[1] in transit)
    kept = [x for x in parts if x.split(" ", 1)[1] not in transit] + ([f"{moving} arriving"] if moving else [])
    return ", ".join(kept) + tail


def _decorate(noun: str, eco: bool, fast: bool) -> str:
    """"the B stack (Ramp and Cave)" -> "an eco B stack (Ramp and Cave, fast)"."""
    if not (eco or fast):
        return noun
    bare = re.sub(r"^(the|an?) ", "", noun)
    if fast:
        bare = f"{bare[:-1]}, fast)" if bare.endswith(")") else f"{bare} (fast)"
    return _article(f"eco {bare}" if eco else bare)


def play(level: str, name: str, side: str, family: str | None = None, fast: bool = False) -> dict[str, str]:
    """A play (a Y) in words: {"noun": "the B stack (Ramp and Cave)", "verb": "runs the B stack (Ramp and Cave)"}.
    `level` is levels.py's ("site", "coarse", "fine", or one of them + "_eco": the eco rounds only), `family` a type's
    family (fine), `fast` adds that the play sets up fast."""
    base, eco = level.removesuffix("_eco"), level.endswith("_eco")
    if base == "variant":                 # "<type> | <own setup>": the type, set up a little differently
        kind_name, _, own = name.partition(" | ")
        places = lambda text: [a.strip() for a in re.findall(r"\d+ ([^,(]+)", re.sub(r" \(.*$", "", text))]
        empty = [a for a in places(kind_name) if a not in places(own)]
        same = re.sub(r" \(\d+\)$", "", kind_name) == own
        noun = f"{play('fine', kind_name, side, family)['noun']}, " + ("set up exactly so" if same else
                                                                        f"set up as {_setup(own)}") + \
            (f", {' and '.join(empty)} empty" if empty else "")
        return {"noun": noun, "verb": f"{'runs' if side == 'T' else 'plays'} {noun}"}
    if base == "site":
        noun = "a round with no plant" if name == "no plant" else _article(f"{name} plant")
        if side == "T":
            verb = "does not plant" if name == "no plant" else f"plants {name}"
        else:
            verb = "faces no plant" if name == "no plant" else f"faces a plant on {name}"
        return {"noun": _decorate(noun, eco, False), "verb": verb + (" on an eco" if eco else "")}
    noun = _family_noun(name, side) if base == "coarse" else _fine_noun(name, side, family)
    noun = _decorate(noun, eco, fast)
    return {"noun": noun, "verb": f"{'runs' if side == 'T' else 'plays'} {noun}"}


def _fine_noun(name: str, side: str, family: str | None) -> str:
    kind = _kind(family, side)
    if side == "CT":
        return f"{_article(kind + ' plan') if kind and kind != 'unusual setup' else 'an unusual setup'}: {_setup(name)}"
    return _article(f"{kind or 'setup'} ({_setup(name)})")


def level_label(level: str, side: str = "T") -> str:
    base = level.removesuffix("_eco")
    label = (CT_LEVEL_LABELS if side == "CT" else {}).get(base, LEVEL_LABELS[base])
    return label + (", eco rounds" if level.endswith("_eco") else "")


def name(ind_id: str) -> str:
    """The sign's kind in plain words (the page's filter by kind)."""
    if ind_id in SPECS:
        return SPECS[ind_id][1]
    return _TRIGGERS[ind_id]("") if ind_id in _TRIGGERS else ind_id


# ── indicators v2's findings (designs/indicators_v2_design.md, section 3): each Y class once, as the card's verb
# phrase (does, does not) and the action the reader takes. A team is plural, as on the app's pages ("FUT do not hit
# by 25 s in"); {player} a player, {value} the site, area or group; a read says "they" once its sign named the team.
_COUNT = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}
_OTHER_SITE = {"A": "B", "B": "A"}
FINDING_Y = {
    "site": ("go {value}", "never go {value}"),
    "pace_fast": ("hit by {fast}", "do not hit by {fast}"),
    "pace_mid": ("hit by {mid}", "do not hit by {mid}"),
    "pace_slow": ("do not hit before {slow}", "hit before {slow}"),
    "no_hit_for": ("do not hit for the next {sec} s", "hit within {sec} s"),
    "plan_change": ("change plan mid-round", "keep to their first site"),
    "push": ("{player} pushes {value} early", "{player} does not push {value} early"),
    "spot": ("{player} holds {value}", "{player} is not at {value}"),
    "entry": ("{player} is the first man in on {value}", "{player} is not the first man in on {value}"),
    "lurk": ("{player} lurks {value}", "{player} does not lurk {value}"),
    "opening_death": ("{player} dies first in {value}", "{player} does not die first in {value}"),
    "opening_duel": ("{player} takes the opening duel in {value}", "{player} does not take the opening duel in {value}"),
    "utility": ("{puts} {nade} in {value} early", "{puts} {nade} in {value} early only seldom"),
    "round_play": ("{play} on their {value} rounds", "not {play} on their {value} rounds"),
    "spot_repeat": ("{player} holds the spot of his previous round", "{player} seldom holds the spot of his previous round"),
    "spots": ("they stand at their usual spots", "they leave their usual spots"),
}
FINDING_ACTION = {
    "site": ("Stack or rotate early to {value}.", "Play {value} light."),
    "pace_fast": ("Hold angles, no early pushes, utility ready by {early}.",
                  "Push for information early and keep the utility until {slow}."),
    "pace_mid": ("Hold angles, no early pushes, utility ready by {early}.",
                 "Push for information early and keep the utility until {slow}."),
    "pace_slow": ("Push for information early and keep the utility until {slow}.",
                  "Hold angles, no early pushes, utility ready by {early}."),
    "no_hit_for": ("There is time to rotate: do not over-commit to the first contact.",
                   "Expect the hit within {sec} s: stay on your sites."),
    "plan_change": ("Do not over-rotate on the first contact.", "Rotate on the first contact: they commit."),
    "push": ("Hold {value} with a second player for the trade until {trade}.", ""),
    "spot": ("Flash or avoid {value}.", ""),
    "entry": ("Expect {player} first through {value}.", ""),
    "lurk": ("Watch the flank from {value}.", ""),
    "opening_death": ("Hold {value} for the opening pick.", ""),
    "opening_duel": ("Expect him first in {value}: trade the opening duel.", ""),
    "utility": ("Expect {nade} in {value} by {early}: time your contact around it.", ""),
    "round_play": ("Expect it on their {value} rounds.", ""),
    "spot_repeat": ("Check his last round's spot first.", "Do not expect him where he was last round."),
    "spots": ("Plan the utility and the first contact against these spots.", ""),
}


def _defenders(y: dict) -> tuple[str, str]:
    """A CT count at the setup: "three or more of them are on B" and what the T does about it."""
    g, lo, hi = y["value"], y.get("min"), y.get("max")
    place = "hold Mid" if g == "Mid" else f"are on {g}"
    if lo is not None:
        words = f"{_COUNT.get(lo, lo)} or more of them {place}"
        act = (f"{_OTHER_SITE[g]} is the lighter site: hit {_OTHER_SITE[g]}." if g in _OTHER_SITE
               else "Mid is held: take the sites by their own entrances.")
    else:
        one = "is" if hi <= 1 else "are"
        words = f"{_COUNT.get(hi, hi)} or none of them {one} on {g}" if hi <= 1 else f"at most {_COUNT.get(hi, hi)} of them {one} on {g}"
        act = f"{g} is light: hit {g}." if g in _OTHER_SITE else "Mid is open: take it for the split."
    return words, act


def _nade(kind: str | None) -> str:
    """A grenade with its article, as said aloud: "an HE grenade", "a smoke"."""
    if not kind:
        return ""
    noun = NADES.get(kind, kind)
    return f"an {noun}" if noun.startswith("HE") else _article(noun)


def finding_class(y: dict) -> str:
    """The template a finding's Y reads with: its class, a pace by its value ("fast", "slow", "no_hit_for")."""
    if y["cls"] == "pace":
        return f"pace_{y['value']}" if y["value"] in ("fast", "mid", "slow") else y["value"]
    return y["cls"]


def finding_y(y: dict, negated: bool = False) -> tuple[str, str]:
    """A finding's Y as (the phrase, the action); `y` {cls, value, player?, min?, max?}. The phrase follows the team's
    name ("FUT do not hit by 25 s in") or stands as a clause ("three or more of them are on B")."""
    if y["cls"] == "defenders":
        return _defenders(y)
    i = 1 if negated else 0
    fill = {"value": y.get("value", ""), "player": y.get("player", ""), "fast": f"{int(config.FINDINGS_FAST_HIT_SEC)} s in",
            "mid": f"{int(config.FINDINGS_MID_HIT_SEC)} s in",
            "slow": f"{int(config.FINDINGS_SLOW_HIT_SEC)} s in", "early": f"{int(config.FINDINGS_UTILITY_READY_SEC)} s in",
            "trade": f"{int(config.FINDINGS_TRADE_UNTIL_SEC)} s in", "sec": f"{y.get('sec', '')}",
            "nade": _nade(y.get("nade")), "puts": f"{y['player']} puts" if y.get("player") else "they have",
            "play": y.get("play", "")}
    cls = finding_class(y)
    return FINDING_Y[cls][i].format(**fill), FINDING_ACTION[cls][i].format(**fill)


def finding_sentence(card: dict, team: str) -> str:
    """A card's one sentence: a read "By 20 s in, if <sign>, <state>."; a situation or the coach's idea "When <team> won
    2 or more in a row, they <do Y>." (a context about the other team: "When <context>, <team> <do Y>."); a habit its
    producer's own words, else "<player does Y>"."""
    if card.get("words"):
        return card["words"]
    y, _ = finding_y(card["y"], card.get("negated", False))
    x = card.get("x") or {}
    if card["kind"] == "B":
        who = "" if card["y"]["cls"] == "defenders" else "they " if team in x["words"] else f"{team} "
        return f"By {int(card['when']['t'])} s in, if {x['words']}, {who}{y}."
    if card["kind"] == "C" or card["y"]["cls"] in ("push", "spot", "entry", "lurk", "opening_death", "opening_duel",
                                                     "utility", "round_play", "spot_repeat"):
        return f"{x['words']}, {y}." if x.get("words") else f"{y[0].upper()}{y[1:]}."
    xw = x["words"]
    if xw.startswith("they "):
        return f"When {team} {xw[5:]}, they {y}."
    return f"When {xw}, {team} {y}." if xw[:1].islower() else f"{xw}, {team} {y}."
