"""The round frame (designs/indicators_v2_design.md, section 8 WP1): per side, the scouted team's rounds and the
field's rounds (its opponents playing that side in the same matches) in ONE schema, so every test reads both the same
way. Built from the facts store (`results/general/facts.json`, src/app/compute/facts.py) for now: `from_facts` is the
only constructor, so layer 3 does not import src/app.

Usage (WP2-4):

    from src.layer3_reads.findings.frame import from_facts
    frame = from_facts("workspace/teams/fut/results/general/facts.json")
    team, field = frame("T")            # two DataFrames, the same columns; the side the TEAM of each row plays
    team["ctx_won2"], team["fast"], team["hit_site"], team["n_B"] ...
    frame.players, frame.events        # the facts' players and events tables as they are (for habits and signs)

One row per round. Columns (a field row is the opponent's view of the same round, mirrored):
  key match round half half_round ot pistol match_point   the round, as the facts store names it
  who ("team" | "field"), team (the name of the row's team), opponent (the other one), side (the row's team's side)
  buy other_buy prev_buy           buy classes (pistol, eco, half, force, full) of the row's team, the other team, and
                                   the row's team in its previous round of the same half (None at a half's start)
  prev_won (True / False / None)   the row's team won its previous round of the same half
  score_diff streak won            the row's team's score lead and run before the round (streak over both halves:
                                   +2 won the last two), and whether it won this round
  timeout_own timeout_other        a timeout in this round's freeze time by the row's team / the other team
  hit_site hit_t tempo             the round's T hit (A, B or None; seconds since freeze end; the Pace panel's class),
                                   whoever the T side is: on a CT frame it is the OTHER team's hit (the reader's)
  prev_hit_site plant plant_t end_t
  death_ts                         every death of the round (both teams), seconds since freeze end, sorted
  fast slow                        hit by FINDINGS_FAST_HIT_SEC; no hit before FINDINGS_SLOW_HIT_SEC
  setup_t n_A n_Mid n_B            the row's team's setup moment and its living players per group then
  plan_change plan_change_t        the row's team's plan change class and moment (None without one)
  half_streak_in                   the streak at the first round of the row's half (the order shuffle's start)
  ctx_<id>                         the situations of section 2.A, one bool column per id of CONTEXTS

`sequence(df)` recomputes the round-order columns (prev_won, prev_hit_site, streak and the SEQUENCE contexts) from
the rows' order within each (match, half): the order shuffle permutes the rows and calls it."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from src import config

# id -> the context in short words (the "checked" lines; the cards' sentences are words.py's)
CONTEXTS: dict[str, str] = {
    "pistol": "a pistol round", "round2": "the second round of a half",
    "won_last": "they won the round before", "lost_last": "they lost the round before",
    "won2": "they won 2 or more in a row", "lost2": "they lost 2 or more in a row",
    "ahead": "they are ahead", "behind": "they are behind",
    "ahead3": "they are ahead by 3 or more", "behind3": "they are behind by 3 or more",
    "own_timeout": "they called a timeout", "their_timeout": "the other team called a timeout",
    "other_cheap": "the other team is on an eco, half or force buy", "own_not_full": "their own buy is not full",
    "second_half": "the second half", "match_point": "a match point",
    "prev_A": "the round before was an A hit", "prev_B": "the round before was a B hit",
    "prev_A_t_won": "the round before, the Ts hit A and won", "prev_A_t_lost": "the round before, the Ts hit A and lost",
    "prev_B_t_won": "the round before, the Ts hit B and won", "prev_B_t_lost": "the round before, the Ts hit B and lost",
}
# the contexts read from the order of the rounds (section 5: also checked by the order shuffle)
SEQUENCE: frozenset = frozenset({"won_last", "lost_last", "won2", "lost2", "prev_A", "prev_B", "prev_A_t_won",
                                 "prev_A_t_lost", "prev_B_t_won", "prev_B_t_lost"})
CHEAP = ("eco", "half", "force")
_KEEP = ("key", "match", "round", "half", "half_round", "ot", "pistol", "match_point", "hit_site", "prev_hit_site",
         "plant", "plant_t", "end_t", "death_ts")
# column of the frame -> (the facts column for a team row, the facts column for a field row)
_MIRROR = {"buy": ("buy", "opp_buy"), "other_buy": ("opp_buy", "buy"), "setup_t": ("setup_t", "opp_setup_t"),
           "n_A": ("us_A", "opp_A"), "n_Mid": ("us_Mid", "opp_Mid"), "n_B": ("us_B", "opp_B"),
           "plan_change": ("plan_change", "opp_plan_change"), "plan_change_t": ("plan_change_t", "opp_plan_change_t")}


@dataclass
class Frame:
    """The facts store's tables; call with a side for (team, field)."""
    team_name: str
    rounds: pd.DataFrame
    players: pd.DataFrame
    events: pd.DataFrame

    def __call__(self, side: str) -> tuple[pd.DataFrame, pd.DataFrame]:
        return _side(self.rounds, self.team_name, side, field=False), _side(self.rounds, self.team_name, side, True)


def load_facts(path: Path | str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def table(facts: dict, name: str) -> pd.DataFrame:
    """One table of the facts store as a DataFrame (its stored column lists)."""
    return pd.DataFrame(dict(facts["tables"][name]["columns"]))


def map_of(facts: dict, demos: list[Path | str]) -> str:
    """The one map of the demos' matches in the facts store ("ancient"); an error when they are on several or none."""
    stems = {Path(d).stem for d in demos}
    r = table(facts, "rounds")
    maps = sorted(set(r.loc[r["match"].isin(stems), "map"]))
    if len(maps) != 1:
        raise ValueError(f"the demos' matches are on {maps or 'no map'} in the facts store; a result is one map's")
    return maps[0]


def from_facts(facts: dict | Path | str, map_name: str | None = None) -> Frame:
    """The frame of a team from its facts store (the dict, or the path of facts.json); with `map_name` ("ancient" or
    "de_ancient") only that map's rounds: the facts store holds every map of the team, a result is one map's."""
    f = facts if isinstance(facts, dict) else load_facts(facts)
    tabs = {name: table(f, name) for name in ("rounds", "players", "events")}
    if map_name is not None:
        tabs = {name: t[t["map"] == map_name.removeprefix("de_")] for name, t in tabs.items()}
    r = tabs["rounds"].sort_values(["match", "round"]).reset_index(drop=True)
    # every death of the round, both teams, by time: whether a round is still open at a checkpoint (signs.open_at)
    p = tabs["players"]
    deaths = p[p["death_t"].notna()].groupby("key")["death_t"].apply(lambda s: tuple(sorted(s)))
    r["death_ts"] = r["key"].map(deaths).map(lambda v: v if isinstance(v, tuple) else ())
    # the other team's buy in its previous round of the same half: the facts store keeps only the team's
    r["opp_prev_buy"] = r.groupby(["match", "half"])["opp_buy"].shift(1)
    return Frame(f["team"], r, tabs["players"].reset_index(drop=True), tabs["events"].reset_index(drop=True))


def _flip(v: object) -> object:
    return None if v is None or (isinstance(v, float) and np.isnan(v)) else not bool(v)


def _side(r: pd.DataFrame, team_name: str, side: str, field: bool) -> pd.DataFrame:
    """The rows of one perspective: the team's rounds on `side`, or the field's (the opponents on `side`)."""
    s = r[(r["side"] != side) if field else (r["side"] == side)]
    d = s[list(_KEEP)].copy()
    i = int(field)
    d["who"] = "field" if field else "team"
    d["team"] = s["opponent"] if field else team_name
    d["opponent"] = team_name if field else s["opponent"]
    d["side"] = side
    for col, src in _MIRROR.items():
        d[col] = s[src[i]]
    d["prev_buy"] = s["opp_prev_buy" if field else "prev_buy"]
    d["prev_won"] = s["prev_won"].map(_flip) if field else s["prev_won"].map(lambda v: None if _flip(v) is None
                                                                             else bool(v))
    sign = -1 if field else 1
    d["score_diff"] = sign * s["score_diff"]
    d["streak"] = sign * s["streak"]
    d["won"] = ~s["won"].astype(bool) if field else s["won"].astype(bool)
    own, other = ("them", "us") if field else ("us", "them")
    d["timeout_own"] = s["timeout"].isin([own, "both"])
    d["timeout_other"] = s["timeout"].isin([other, "both"])
    # the T hit of the round, whoever is T: the team's own on its T rows, the other's on its CT rows
    t_own = (side == "T") != field
    d["hit_t"] = s["hit_t" if t_own else "opp_hit_t"].astype(float)
    d["tempo"] = s["tempo" if t_own else "opp_tempo"]
    d["fast"] = (d["hit_t"] <= config.FINDINGS_FAST_HIT_SEC).to_numpy()
    d["slow"] = ~(d["hit_t"] < config.FINDINGS_SLOW_HIT_SEC).to_numpy()
    d["half_streak_in"] = d.groupby(["match", "half"])["streak"].transform("first")
    d = d.reset_index(drop=True)
    _contexts(d)
    return d


def _prev_result(d: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    won = d["prev_won"].map(lambda v: v is True).to_numpy(bool)
    lost = d["prev_won"].map(lambda v: v is False).to_numpy(bool)
    return won, lost


def _sequence_contexts(d: pd.DataFrame) -> None:
    won, lost = _prev_result(d)
    # "the Ts won it": the row's team is the T side on a T frame (a side with no rounds has nothing to flip)
    t_won, t_lost = (won, lost) if not len(d) or d["side"].iloc[0] == "T" else (lost, won)
    prev = d["prev_hit_site"].to_numpy(object)
    for site in ("A", "B"):
        at = prev == site
        d[f"ctx_prev_{site}"] = at
        d[f"ctx_prev_{site}_t_won"] = at & t_won
        d[f"ctx_prev_{site}_t_lost"] = at & t_lost
    d["ctx_won_last"], d["ctx_lost_last"] = won, lost
    d["ctx_won2"] = (d["streak"] >= 2).to_numpy()
    d["ctx_lost2"] = (d["streak"] <= -2).to_numpy()


def _contexts(d: pd.DataFrame) -> None:
    """The ctx_<id> columns of CONTEXTS, in place."""
    pistol = d["pistol"].astype(bool).to_numpy()
    diff = d["score_diff"].to_numpy()
    d["ctx_pistol"] = pistol
    d["ctx_round2"] = (d["half_round"] == 2).to_numpy()
    d["ctx_ahead"], d["ctx_behind"] = diff > 0, diff < 0
    d["ctx_ahead3"], d["ctx_behind3"] = diff >= 3, diff <= -3
    d["ctx_own_timeout"] = d["timeout_own"].to_numpy(bool)
    d["ctx_their_timeout"] = d["timeout_other"].to_numpy(bool)
    d["ctx_other_cheap"] = d["other_buy"].isin(CHEAP).to_numpy() & ~pistol
    d["ctx_own_not_full"] = d["buy"].isin(CHEAP).to_numpy()
    d["ctx_second_half"] = (d["half"] == 2).to_numpy()
    d["ctx_match_point"] = d["match_point"].astype(bool).to_numpy()
    _sequence_contexts(d)


def sequence(d: pd.DataFrame) -> pd.DataFrame:
    """A copy of `d` with the round-order columns read again from its row order within each (match, half): each
    half starts from its real `half_streak_in`, prev_won / prev_hit_site are the row before in the same half (None
    at a half's first row). On the real order it gives the facts store's values back."""
    out = d.copy()
    prev_won, prev_hit, streak = [None] * len(d), [None] * len(d), np.zeros(len(d), dtype=int)
    won, hit = d["won"].to_numpy(bool), d["hit_site"].to_numpy(object)
    for _, idx in d.groupby(["match", "half"], sort=False).indices.items():
        s = int(d["half_streak_in"].iloc[idx[0]])
        for j, i in enumerate(idx):
            streak[i] = s
            if j:
                prev_won[i], prev_hit[i] = bool(won[idx[j - 1]]), hit[idx[j - 1]]
            s = (max(s, 0) + 1) if won[i] else (min(s, 0) - 1)
    out["prev_won"], out["prev_hit_site"], out["streak"] = prev_won, prev_hit, streak
    _sequence_contexts(out)
    return out
