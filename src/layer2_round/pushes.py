"""Pushes: a player moving into ground the other side held (area control, src/data/control.py), too slow to be a rush.

Layer 1 used to label this as the PUSHING macrostate; it is read here, one round at a time, because its use is the
round's history (the scouting page's round reading, the replay's Tactics tab, the tell engine's "push" events), and
that reading never runs layer 1.

On the movement table (8 Hz, every player of both sides): a player takes ground when he enters a region whose last
area-control label other than his own side's, within PUSH_GROUND_MEMORY_SEC before, was the enemy's (held or ground)
or contested. Looking back past his own side's labels matters: as he walks up, his side reaches the region first, so
it turns his ground before he enters it. The push is the movement around such entries: from up to PUSH_APPROACH_SEC
before the first one, for as long as he keeps advancing: covering ground at PUSH_MOVING_SPEED (net, over the last
PUSH_PROGRESS_SEC: strafing on one spot is not moving; pauses up to PUSH_PAUSE_SEC bridged), each region he walks into
new enemy ground (one the enemy did not hold, or one he already took in this push, ends it). It is
a push when its speed is at least PUSH_MIN_AVG_SPEED and below the side's rush speed (RUSHING_MIN_AVG_SPEED_T / _CT)
and it lasts PUSH_MIN_DURATION_SECS. Walking through his own side's ground toward the enemy is not a push: nothing
is taken. A fight is not a push: samples layer 1 labels CONTACT (damage, a kill, seeing or being seen by a living
enemy) count as not free, so a push neither takes ground in a fight nor runs on through one (Aurelio, 3 Nov: "a
fight is a fight, either way contact"). It may overlap a rotation: walking into ground the other side held is a
push whatever layer 1 called the walk, except after the plant, where layer 1's ROTATING samples are not free either
(a post-plant move that is also a rotation is a rotation: Aurelio, 3 Nov). Enemy ground at the start of a round comes
from the region editor's affinities, which area control keeps for up to CONTROL_DEFAULT_SEC.

`story()` groups the round's pushes for people: one side's pushes into the same region starting within
PUSH_STORY_GROUP_SEC of each other are one line ("T push into B Short (dem0n, xfl0ud)").
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from src import config
from src.data.control import RoundControl, demo_control
from src.data.subregions import load_subregion_map
from src.layer1_states.macrostates.contact import Contact
from src.layer1_states.macrostates.rotating import Rotating
from src.layer2_round.demo_rounds import with_layer1
from src.parsing.tick_processor import is_spectator_slot


@dataclass(frozen=True)
class Push:
    round: int
    slot: str
    name: str
    side: str                                    # "T" / "CT"
    t0: float                                    # seconds since freeze end, first and last sample of the movement
    t1: float
    avg: float                                   # mean speed (u/s)
    takes: tuple[tuple[float, str, str], ...]    # (t, region entered, its last other holder before)
    track: tuple[tuple[float, str], ...]         # (t, region) at the start and at every region change
    checks: tuple[dict, ...]                     # the criteria, each {label, value, op, limit, ok}: the decision
    ok: bool                                     # all checks passed (a rejected candidate is kept for the why)

    @property
    def region0(self) -> str:
        return self.track[0][1]

    @property
    def region1(self) -> str:
        """Where the movement ends."""
        return self.track[-1][1]


def _check(label: str, value: float, op: str, limit: float) -> dict:
    ok = {">=": value >= limit, "<": value < limit}[op]
    return {"label": label, "value": round(float(value), 2), "op": op, "limit": limit, "ok": bool(ok)}


def _prior(rc: RoundControl, times: np.ndarray, col: np.ndarray, side: str, k: int) -> str | None:
    """The last label of the player's region at sample k other than his own side's, within PUSH_GROUND_MEMORY_SEC
    (None when there is none, or the region has no label)."""
    c = int(col[k])
    if c < 0:
        return None
    own = (side, f"{side} ground")
    j = int(np.searchsorted(rc.times, times[k], side="right")) - 1
    while j >= 0 and rc.times[j] >= times[k] - config.PUSH_GROUND_MEMORY_SEC:
        name = config.CONTROL_LABELS[rc.label[j, c]]
        if name not in own:
            return name
        j -= 1
    return None


def _progress(times: np.ndarray, xy: np.ndarray) -> np.ndarray:
    """Net speed (u/s) over the last PUSH_PROGRESS_SEC at every sample: strafing on one spot is fast but goes nowhere."""
    j = np.clip(np.searchsorted(times, times - config.PUSH_PROGRESS_SEC), 0, len(times) - 1)
    dt = times - times[j]
    dist = np.linalg.norm(xy - xy[j], axis=1)
    return np.where(dt > 0, np.nan_to_num(dist) / np.where(dt > 0, dt, 1.0), 0.0)


def _walk(times: np.ndarray, regions: np.ndarray, alive: np.ndarray, net: np.ndarray, takes: dict[int, str],
          k: int) -> tuple[int, int, list[int]]:
    """[start, end) of the advance through entry k and the entries it takes: back to PUSH_APPROACH_SEC while he moves;
    forward while he keeps moving (pauses up to PUSH_PAUSE_SEC) and every region he walks into is new enemy ground. A
    region the enemy did not hold, or one he already took in this push (back and forth is holding, not advancing),
    ends it."""
    moving = alive & (net >= config.PUSH_MOVING_SPEED)
    start = k
    while start > 0 and moving[start - 1] and times[k] - times[start - 1] <= config.PUSH_APPROACH_SEC:
        start -= 1
    end, last_moving, got, been = k + 1, k, [k], {regions[k]}
    while end < len(times) and alive[end] and times[end] - times[last_moving] <= config.PUSH_PAUSE_SEC:
        if regions[end] != regions[end - 1]:
            if end not in takes or regions[end] in been:
                break
            got.append(end)
            been.add(regions[end])
        if moving[end]:
            last_moving = end
        end += 1
    return start, last_moving + 1, [g for g in got if g <= last_moving]


def player_pushes(rc: RoundControl, times: np.ndarray, regions: np.ndarray, alive: np.ndarray, speeds: np.ndarray,
                  xy: np.ndarray, side: str, rnd: int = 0, slot: str = "", name: str = "") -> list[Push]:
    """Every candidate push of one player in one round (ok or not), by time. Per sample: `regions` his subregion name,
    `alive` the samples he can push in (alive and not fighting), `speeds` the game's speed (u/s), `xy` his position
    (n, 2); `rc`: the round's area control. An entry inside an earlier candidate belongs to it; the next one starts after it."""
    regions = np.asarray(regions, dtype=object)
    col_of = {r: i for i, r in enumerate(rc.regions)}
    col = np.array([col_of.get(str(r), -1) for r in regions], dtype=np.int32)
    enemy = "CT" if side == "T" else "T"
    taken = (enemy, f"{enemy} ground", "contested")
    entries = np.flatnonzero(np.r_[False, regions[1:] != regions[:-1]] & alive & (col >= 0))
    takes = {int(k): h for k in entries if (h := _prior(rc, times, col, side, int(k))) in taken}
    net = _progress(times, np.asarray(xy, dtype=float))
    out: list[Push] = []
    done = 0
    for k in takes:
        if k < done:
            continue
        a, b, got = _walk(times, regions, alive, net, takes, k)
        a = max(a, done)
        out.append(_judge(times, regions, speeds, side, a, b, [(float(times[g]), str(regions[g]), takes[g]) for g in got],
                          rnd, slot, name))
        done = b
    return out


def _judge(times, regions, speeds, side: str, a: int, b: int, takes: list, rnd: int, slot: str, name: str) -> Push:
    t0, t1 = float(times[a]), float(times[b - 1])
    avg = float(np.mean(speeds[a:b]))
    rush = config.RUSHING_MIN_AVG_SPEED_T if side == "T" else config.RUSHING_MIN_AVG_SPEED_CT
    checks = (_check("Regions entered that the enemy held", len(takes), ">=", 1),
              _check("Average speed", avg, ">=", config.PUSH_MIN_AVG_SPEED),
              _check("Average speed (slower than a rush)", avg, "<", rush),
              _check("Duration", t1 - t0, ">=", config.PUSH_MIN_DURATION_SECS))
    track = [(t0, str(regions[a]))]
    for i in range(a + 1, b):
        if regions[i] != regions[i - 1]:
            track.append((float(times[i]), str(regions[i])))
    return Push(rnd, slot, name, side, t0, t1, avg, tuple(takes), tuple(track), checks, all(c["ok"] for c in checks))


def round_pushes(bundle, rc: RoundControl, ok_only: bool = True) -> list[Push]:
    """Every player's pushes in the round `rc` covers, from the bundle's movement table, by start time. Runs layer 1
    on the bundle once (with_layer1) for its fights."""
    mv = with_layer1(bundle).mv
    mv = mv[mv["round"] == rc.round]
    sr = load_subregion_map(bundle.map_name)
    if sr is None or mv.empty:
        return []
    plant = next((float(c["t0"]) for c in bundle.c4 if c.get("round") == rc.round and c.get("type") == "planted"),
                 float("inf"))
    out: list[Push] = []
    for slot, pmv in mv.groupby("slot", sort=True):
        if is_spectator_slot(slot):          # spectators (as layer 1 skips them)
            continue
        pmv = pmv.sort_values("second_in_round")
        alive = pmv["is_alive"].to_numpy(dtype=bool)
        state, t = pmv["macrostate"].to_numpy(), pmv["second_in_round"].to_numpy(dtype=float)
        # in a fight he is not pushing; after the plant, a rotation is a rotation
        free = alive & (state != Contact.NAME) & ~((t >= plant) & (state == Rotating.NAME))
        if not alive.any():
            continue
        regions = sr.find_subregions_vectorized(pmv["X"].to_numpy(dtype=float), pmv["Y"].to_numpy(dtype=float),
                                                pmv["Z"].to_numpy(dtype=float) if "Z" in pmv else None)
        name = str(pmv["name"].iloc[0]) if "name" in pmv else str(slot)
        out += player_pushes(rc, pmv["second_in_round"].to_numpy(dtype=float), regions, free,
                             pmv["speed"].to_numpy(dtype=float), pmv[["X", "Y"]].to_numpy(dtype=float),
                             str(pmv["side"].iloc[0]), rc.round, str(slot), name)
    return sorted((p for p in out if p.ok or not ok_only), key=lambda p: (p.t0, p.slot))


def demo_pushes(bundle, rounds: list[int] | None = None) -> dict[int, list[Push]]:
    """The pushes of every round with area control (round -> pushes, by start time)."""
    return {rnd: round_pushes(bundle, rc) for rnd, rc in demo_control(bundle, rounds).items()}


def story(pushes: list[Push]) -> list[dict]:
    """The round's pushes for people: per side and region first taken, pushes starting within PUSH_STORY_GROUP_SEC of
    the group's first are one line. [{t, t1, side, area, players, text}] by time."""
    lines: list[dict] = []
    for p in sorted((p for p in pushes if p.ok), key=lambda p: p.t0):
        area = p.takes[0][1]
        same = next((ln for ln in reversed(lines) if ln["side"] == p.side and ln["area"] == area
                     and p.t0 - ln["t"] <= config.PUSH_STORY_GROUP_SEC), None)
        if same is None:
            lines.append({"t": round(p.t0, 2), "t1": round(p.t1, 2), "side": p.side, "area": area, "players": [p.name]})
            continue
        same["t1"] = max(same["t1"], round(p.t1, 2))
        if p.name not in same["players"]:
            same["players"].append(p.name)
    for ln in lines:
        ln["text"] = f"{ln['side']} push into {ln['area']} ({', '.join(ln['players'])})"
    return lines
