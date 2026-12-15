"""The round clock as people read it: the one formatter every page and text uses.

Times are seconds since freeze end. The clock shows the time LEFT (it counts down from GAME_ROUND_TIME_SEC) and
truncates to the second, as the replay and the viewer always did. Once the bomb is down the round timer is gone,
so a reader that passes the plant gets the time since the plant instead.

`moment` is the one way the analysis pages print a moment of a round: "1:42 left (13 s in)", and after the plant
"12 s after the plant" (src/report/words.js is its twin in the pages' scripts).
"""
from __future__ import annotations

from src import config


def mmss(sec: float) -> str:
    """M:SS of a non-negative duration, truncated to the second."""
    sec = int(max(sec, 0.0))
    return f"{sec // 60}:{sec % 60:02d}"


def after_plant(t: float, plant_t: float | None) -> bool:
    """Is `t` after the plant? More than one sample after it: a time within one sample of the plant is the plant
    itself (the one rule of clock, seconds_left, moment and the chat's facts)."""
    return plant_t is not None and t - plant_t > 1.0 / config.TACTICS_SAMPLE_HZ


def clock(t: float, plant_t: float | None = None) -> str:
    """M:SS remaining at `t`; after the plant, M:SS since the plant. A time within one sample of the plant
    prints as the plant itself."""
    if after_plant(t, plant_t):
        return f"{mmss(t - plant_t)} after plant"
    return mmss(config.GAME_ROUND_TIME_SEC - t)


def seconds_left(t: float, plant_t: float | None = None) -> float:
    """The seconds `clock` counts down at `t`: the round timer's, after the plant the bomb timer's; never below 0."""
    if after_plant(t, plant_t):
        return max(0.0, config.GAME_BOMB_SEC - (t - plant_t))
    return max(0.0, config.GAME_ROUND_TIME_SEC - t)


def since(sec: float) -> str:
    """A duration as people say it: "12 s" under a minute, else "1:05"."""
    sec = int(max(sec, 0.0))
    return f"{sec} s" if sec < 60 else mmss(sec)


def moment(t: float, plant_t: float | None = None) -> str:
    """A moment of the round in words: "1:42 left (13 s in)"; after the plant "12 s after the plant"; before the
    round (t < 0) "before the round"."""
    if t < 0:
        return "before the round"
    if after_plant(t, plant_t):
        return f"{since(t - plant_t)} after the plant"
    return f"{mmss(config.GAME_ROUND_TIME_SEC - t)} left ({int(t)} s in)"
