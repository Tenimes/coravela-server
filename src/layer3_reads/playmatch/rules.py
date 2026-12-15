"""Which scored openings are matches (v7, designs/play_match_design.md section 2d), from the founder's 120 labels,
2026-11-17. v6 had three gates on an unanchored stretch; with every match anchored at freeze end two are gone or moved:

  alive (rule A): now inside the score (distance._rule_a): the opening ends at the first second either round has
         fewer than PLAYMATCH_MIN_ALIVE_START alive, so no match runs on with three alive.
  post:  gone: the post-plant is no longer matched (the opening ends at the plant).
  short (rule C, here): on the side's minimum length (PLAYMATCH_MIN_STRETCH_SEC_T / _CT): the split time t* on the
         shorter clock; T matches under 12 s were chaotic, CT's short holds are real.

The rule decides whether a match counts at all and never changes its S. The side's page cut (PLAYMATCH_PAGE_MIN_S_T /
_CT) is here too."""
from __future__ import annotations

from src import config

RULES = ("short",)
EPS = 1e-9                   # the opening's ends are rounded to 0.1 s: a bound met exactly passes


def stretch_sec(seg: list[float]) -> float:
    """The match's length on the shorter of the two clocks (s)."""
    return min(seg[1] - seg[0], seg[3] - seg[2])


def min_stretch_sec(side: str) -> float:
    return config.PLAYMATCH_MIN_STRETCH_SEC_T if side == "T" else config.PLAYMATCH_MIN_STRETCH_SEC_CT


def page_cut(side: str, cfg: dict | None = None) -> float:
    """Where the side's page slider starts: from a result's `config` when it carries one (a result from before v6
    carries the one PLAYMATCH_PAGE_MIN_S), else the current config."""
    cfg = cfg or {}
    name = f"PLAYMATCH_PAGE_MIN_S_{side}"
    if name in cfg:
        return float(cfg[name])
    if "PLAYMATCH_PAGE_MIN_S" in cfg:
        return float(cfg["PLAYMATCH_PAGE_MIN_S"])
    return float(getattr(config, name))


def failed(side: str, seg: list[float]) -> list[str]:
    """The rules (RULES' names) a match breaks, [] when it counts. `seg`: a0, a1, b0, b1 on each round's clock (s
    since freeze end)."""
    return ["short"] if stretch_sec(seg) < min_stretch_sec(side) - EPS else []
