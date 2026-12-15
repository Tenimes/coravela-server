"""One vocabulary for every analysis page (formation, indicators, CT pushes, T rotations, play matching, the index):
the words a coach reads, defined once. The pages' scripts get the same words from `words_js` (src/report/words.js).

  other teams        the opponents' rounds on the same side in the same matches (never "the field" or "the map")
  verdict            against the other teams: "<team>'s own" / "every team does it" / "can't tell yet"
  plan               the broad shape of a round (A stack, B stack, split, default; CT: A-heavy, B-heavy, ...)
  setup              who stands where once the team is set
  opening            the first stretch of a round, matched round to round (play matching)
  example round      the most typical round of a setup or an opening
  sign               something the other side can see, hear or know first
  set / hit          set: the last player in position; hit: the first player goes onto the site
  checked on a new match   a match the search did not see (each match left out in turn)
  could be chance    the luck checks, never q, p, BH or a null by name

`BANNED` lists the words that must not reach a page's visible text (src/tests/test_glossary.py)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from src import config

HERE = Path(__file__).parent
WORDS_JS = HERE / "words.js"

OWN, EVERY, UNSURE = 2, 1, 0                # a verdict's index, as the indicators' f_label and the CT cards' tag
OLD_VERDICT = {"theirs": OWN, "standard": EVERY, "shared": UNSURE, "unclear": UNSURE}   # play matching, formation


def verdicts(team: str) -> list[str]:
    """The three verdicts, indexed UNSURE, EVERY, OWN."""
    return ["can't tell yet", "every team does it", f"{team}'s own"]


def verdict_rule(team: str) -> str:
    """The rule behind the verdicts, in one sentence (every page's "?" states it once)."""
    return (f"Against the other teams (their opponents in the same matches, same side): {team}'s own when {team} does "
            f"it clearly more often than the other teams did in the same matches and that is unlikely to be chance; "
            f"every team does it when the other teams do it about as often or more; can't tell yet otherwise (too "
            f"few rounds, or a gap that could be chance).")


def other_teams_line(team: str, rounds: int, field_rounds: int, matches: int) -> str:
    """Who "other teams" are, for a page header."""
    return (f"{matches} matches, {rounds} rounds of {team}; other teams = their opponents in the same matches "
            f"({field_rounds} rounds on the same side).")


UNIT_M = 0.0254             # a game unit is an inch: walking distances read in metres for a coach


def metres(units: float) -> str:
    """A distance in game units as a coach reads it: "about 14 m"."""
    return f"about {units * UNIT_M:.0f} m"


def badge_tips() -> dict[str, str]:
    """Strong / Maybe / Weak in plain words (the score, q and the formula stay in "the rule")."""
    pyx = f"{config.INDICATOR_MIN_PYX * 100:g}%"
    pts = f"{config.INDICATOR_MIN_POINTS * 100:g} points"
    return {"Strong": (f"Strong: followed by the play at least {pyx} of the time, {pts} or more above normal, seen in "
                       f"{config.INDICATOR_HELD_STRONG_MATCHES}+ matches, and still found when any one match is "
                       f"removed."),
            "Maybe": (f"Maybe: followed by the play at least {pyx} of the time and {pts} or more above normal, seen in "
                      f"{config.INDICATOR_HELD_MAYBE_MATCHES}+ matches, but not yet checked well enough to trust."),
            "Weak": "Weak: below Maybe. A hint at most."}


# visible jargon the pages must not print (identifiers in code are fine; this is about text a coach reads)
BANNED = (r"\bq\b", r"\bp_hat\b", r"\bBH\b", r"Benjamini", r"Hochberg", r"\bFisher", r"\bmedoids?\b", "λ", r"\blambda\b",
          r"\bLAMBDA\b", r"\bnull\b", r"pseudo-rounds?", r"\bc\(n\)", r"tell score", r"\btheirs\b", r"FUT-specific",
          r"map standard", r"like other teams", r"\bthe field\b", r"\bheld up\b", r"\bheld-out\b", r"\bunseen\b",
          r"on the clock", r"[+-]\d+:\d\d from the start", r"X -> Y", r"X → Y", r"Y has X", r"\bversion \d",
          r"\bT_spawn\b", r"\bMIN S\b", r"luck check", r"(?<![Pp]ossible )\bfakes?\b", r"late calls?\b")


def banned_in(text: str) -> list[str]:
    """The banned words found in `text` (visible text of a page or a wording function's output)."""
    return [b for b in BANNED if re.search(b, text)]


def words_js(team: str, side: str = "") -> str:
    """The script the pages inline before their own: window.CV (words.js) with the verdicts, the badge tips and the
    clock's constants."""
    conf = {"team": team, "side": side, "verdicts": verdicts(team), "rule": verdict_rule(team), "badges": badge_tips(),
            "unit_m": UNIT_M,
            "round_time": config.GAME_ROUND_TIME_SEC, "plant_tol": 1.0 / config.TACTICS_SAMPLE_HZ}
    return (f"window.CV_CONF = {json.dumps(conf, separators=(',', ':'))};\n"
            f"{WORDS_JS.read_text(encoding='utf-8')}")
