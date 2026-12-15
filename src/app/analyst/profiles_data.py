"""The rounds and events behind team profiles (designs/analyst_design.md section 5), read from a team's facts
(results/general/facts.json) and turned so that every team in it, the scouted one and each opponent, has rows of its
own with the same columns: `side`, `buy`, `won`, `A` / `Mid` / `B` (its living players per group at its own setup
moment), `hit_t`, `tempo`, `hit_site` (its own T hit; null on its CT rounds) and `prev_won` / `prev_buy` (its previous
round of the same half). An opponent's rows are the "them" side of the scouted team's rounds (opp_buy, opp_A, ...,
opp_hit_t, opp_tempo), so a profile is computed the same way for both. Events keep the facts' columns plus `who`,
the team name of the row's player."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import pandas as pd

from src.app import workspace

SCOUTED, OPPONENT, OWN = "scouted", "opponent", "own"

# the scouted team's column -> the other team's column, per profile column
_US = {"buy": "buy", "A": "us_A", "Mid": "us_Mid", "B": "us_B"}
_THEM = {"buy": "opp_buy", "A": "opp_A", "Mid": "opp_Mid", "B": "opp_B"}
_ROUND_COLS = ("key", "match", "map", "round", "opponent", "half", "half_round", "ot", "pistol")


def facts_path(team_id: str) -> Path:
    return workspace.result_path(team_id, workspace.GENERAL, "facts")


def load(team_id: str) -> tuple[str, pd.DataFrame, pd.DataFrame] | None:
    """(scouted team's name, team rounds, events) from the team's facts; None when it has no facts yet."""
    path = facts_path(team_id)
    if not path.exists():
        return None
    return _load(str(path), path.stat().st_mtime_ns)


@lru_cache(maxsize=8)
def _load(path: str, mtime_ns: int) -> tuple[str, pd.DataFrame, pd.DataFrame]:
    facts = json.loads(Path(path).read_text(encoding="utf-8"))
    rounds = pd.DataFrame(facts["tables"]["rounds"]["columns"])
    events = pd.DataFrame(facts["tables"]["events"]["columns"])
    name = facts.get("team") or "scouted"
    team_rounds = pd.concat([_us(rounds, name), _them(rounds)], ignore_index=True)
    team_rounds = _with_previous(team_rounds)
    who = dict(zip(rounds["key"], rounds["opponent"]))
    events = events.assign(who=[name if tm == "us" else who.get(k) for k, tm in zip(events["key"], events["team"])])
    return name, team_rounds, events


def _base(rounds: pd.DataFrame, cols: dict) -> pd.DataFrame:
    out = rounds[list(_ROUND_COLS)].copy()
    for col, src in cols.items():
        out[col] = rounds[src]
    return out


def _us(rounds: pd.DataFrame, name: str) -> pd.DataFrame:
    out = _base(rounds, _US)
    t = rounds["side"] == "T"
    out["team"], out["kind"], out["tag"] = name, SCOUTED, "us"
    out["side"], out["won"] = rounds["side"], rounds["won"].astype(bool)
    out["hit_t"] = rounds["hit_t"].where(t)
    out["tempo"] = rounds["tempo"].where(t)
    out["hit_site"] = rounds["hit_site"].where(t)
    return out


def _them(rounds: pd.DataFrame) -> pd.DataFrame:
    out = _base(rounds, _THEM)
    t = rounds["side"] == "CT"          # the opponents are T when the scouted team is CT
    out["team"], out["kind"], out["tag"] = rounds["opponent"], OPPONENT, "them"
    out["side"] = rounds["side"].map({"T": "CT", "CT": "T"})
    out["won"] = ~rounds["won"].astype(bool)
    out["hit_t"] = rounds["opp_hit_t"].where(t)
    out["tempo"] = rounds["opp_tempo"].where(t)
    out["hit_site"] = rounds["hit_site"].where(t)
    return out


def _with_previous(tr: pd.DataFrame) -> pd.DataFrame:
    """Each team's previous round of the same match and half (null at a half's first round)."""
    prev = tr[["match", "tag", "half", "round", "won", "buy"]].copy()
    prev["round"] = prev["round"] + 1
    prev = prev.rename(columns={"won": "prev_won", "buy": "prev_buy"})
    return tr.merge(prev, on=["match", "tag", "half", "round"], how="left")
