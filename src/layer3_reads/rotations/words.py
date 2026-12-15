"""Plain English for the plan changes page (designs/plan_changes_design.md): the Ts' cues about their plan's site
(t_rotation_cues), area control's flips, the round history sign, the side's own facts (indicators/own.py) and the plan
change as a play (a Y) at each level of its tree. Every other sign is worded by the indicators' own words
(src/layer3_reads/indicators/words.py)."""
from __future__ import annotations

from src import config
from src.clock import clock
from src.layer3_reads.indicators.model import family
from src.layer3_reads.indicators.own import OWN, say_own
from src.layer3_reads.indicators.words import say as indicator_say

FIRST = "the site of their plan"
_NADES = {"smoke": "smoke", "flash": "flash", "molotov": "molotov", "incendiary": "incendiary", "he": "HE grenade",
          "decoy": "decoy"}
OTHER = {"T": "CT", "CT": "T"}

# family -> the page's filter label (the indicators' families keep theirs)
FAMILIES = {"site": "Their plan's site: Ts dead, CT grenades, CTs seen or heard there, own smokes faded",
            "fog": "What their fog of war says", "state": "Men alive and the clock",
            "control": "Area control: an area changing hands",
            "change_history": "Their earlier rounds: a plan change or a possible fake"}
CUE_FAMILY = {"first_death": "site", "first_util": "site", "first_seen": "site", "first_heard": "site",
              "first_faded": "site", "fog_first": "fog", "fog_other": "fog", "men": "state", "time_left": "state",
              "ctl_lost": "control", "ctl_took": "control", "prev_change": "change_history"}


def _count(v: str, one: str, many: str) -> str:
    n = v.rstrip("+")
    return one if n == "1" else f"{n} or more {many}"


_CUES = {
    "first_death": lambda v: f"a T dies on {FIRST}" if v == "1+" else f"2 or more Ts die on {FIRST}",
    "first_util": lambda v: (f"the Ts notice a CT grenade on {FIRST}" if v == "any" else
                             f"the Ts notice a CT {_NADES.get(v, v)} on {FIRST}"),
    "first_seen": lambda v: (f"the Ts see a CT on {FIRST}" if v == "1+" else
                             f"the Ts see {_count(v, 'a CT', 'different CTs')} on {FIRST}"
                             + (" (a stack)" if v == "3+" else "")),
    "first_heard": lambda v: (f"the Ts hear a CT on {FIRST}" if v == "1+" else
                              f"the Ts hear {_count(v, 'a CT', 'different CTs')} on {FIRST}"),
    "first_faded": lambda v: f"their own smokes on {FIRST} have all faded",
    "fog_first": lambda v: f"what the Ts know puts {v.rstrip('+')} or more CTs on {FIRST}",
    "fog_other": lambda v: ("what the Ts know puts at most one CT on the other site" if v == "1 or fewer" else
                            "what the Ts know puts no CT on the other site"),
    "men": lambda v: {"up": "the Ts are a player up", "up 2+": "the Ts are 2 or more players up",
                      "down": "the Ts are a player down", "down 2+": "the Ts are 2 or more players down"}.get(v, v),
    "time_left": lambda v: f"the round clock reaches {clock(config.GAME_ROUND_TIME_SEC - float(v))}",
}


def _control(ind_id: str, variant: str, side: str) -> str:
    """An area changing hands from `side`'s view: "the Ts lose control of Middle", "the CTs take an area"."""
    verb = "lose control of" if ind_id == "ctl_lost" else "take control of"
    what = "an area" if variant == "any" else variant
    return f"the {side}s {verb} {what}"


def _history(variant: str) -> str:
    return {"changed": "they changed their plan last round",
            "faked": "they showed one site and hit the other last round (a possible fake)"}.get(variant, variant)


def say(ind_id: str, variant: str, side: str = "T", lst: str | None = None) -> str:
    """A sign in plain words, lower case first; `side` the scouted side, `lst` the list it is in ("t" / "ct": the
    changing side's own list words its perception of the other side as the indicators word that side's signs)."""
    if ind_id in _CUES:
        return _CUES[ind_id](variant)
    if ind_id in ("ctl_lost", "ctl_took"):
        return _control(ind_id, variant, side)
    if ind_id == "prev_change":
        return _history(variant)
    if ind_id in OWN:
        return say_own(ind_id, variant, side)
    own_list = lst == side.lower()
    if own_list and family(ind_id) not in ("before", "history"):
        return indicator_say(ind_id, variant, OTHER[side])
    return indicator_say(ind_id, variant, side)


def route(src: str, dst: str) -> str:
    return f"{src} to {dst}"


def play(level: int, name: str, side: str = "T") -> dict[str, str]:
    """The plan change as a Y in words: level 0 "a plan change", 1 "from B to A", 2 "from B to A, a failed attempt"
    (T) or "from B to A before the T hit" (CT)."""
    if level == 0:
        return {"noun": "a change of plan", "verb": "changes its plan"}
    what, _, how = name.partition(", ")
    src, _, dst = what.partition(" to ")
    tail = "" if not how else (f" ({how})" if side == "T" else f" {how}")
    return {"noun": f"a change of plan from {src} to {dst}{tail}",
            "verb": f"changes its plan from {src} to {dst}{tail}"}

