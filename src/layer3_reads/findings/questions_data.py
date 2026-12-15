"""What the coach's questions count on (designs/coach_questions.md): for one side, the scouted team's rounds and the
other teams' rounds on that side as ONE table (`Data.P`, the findings frame's two halves stacked, `who` team / field),
with everything a question needs as a column, each read from the row's own point of view: `own` is "us" on a team row
and "them" on a field row, so "they got the opening kill" is the same column for both.

    D = load(facts.json, "CT", pushes=ct_pushes_CT.json, plans=plan_changes_T.json, map_name="ancient")
    D.P        one row per round and perspective: the frame's columns plus
               pistol_won r2_won r3 seq columns (the half's earlier rounds), kills_own surv_own surv_oth, open_own
               open_t open_group (the opening duel: who won it, when, the victim's part of the map), awp nades flashed
               (the five's kit and blinds), lurk (a player alone before the hit), util_early (own grenades by
               QUESTIONS_EARLY_UTILITY_SEC), deny_A deny_B (the other side's grenades on a site's side by
               QUESTIONS_DENY_SEC), down (fewer alive than the other side at QUESTIONS_MAN_DOWN_SEC), traded (the
               own first death was traded), push push_t push_early push_kill (the round's CT pushes, whoever is CT),
               plan chg_src chg_dst chg_by (the T plan and its change, T side only)
    D.pushes   one row per CT push (who, match, key, t, players, to, group, n, kill, died, retreated, awp)
    D.kills    the facts' kill events with `own` (the killer's team from the row's view) and `who`
    D.players  the facts' players with `who`: whose player he is on this side's frame

The pushes come from the Pushing tab's result (its rounds and field rounds), the plans from the plan-change result's
tendencies: one detection, the tab's own."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from src import config
from src.layer3_reads.findings.frame import CHEAP, Frame, from_facts

SITES = ("A", "B")


@dataclass
class Data:
    side: str
    team: str
    P: pd.DataFrame
    pushes: pd.DataFrame
    kills: pd.DataFrame
    players: pd.DataFrame
    events: pd.DataFrame
    has_pushes: bool
    has_plans: bool


def _read(path: Path | str | None) -> dict | None:
    return json.loads(Path(path).read_text(encoding="utf-8")) if path and Path(path).exists() else None


def _pooled(frame: Frame, side: str) -> pd.DataFrame:
    team, field = frame(side)
    p = pd.concat([team, field], ignore_index=True)
    p["own"] = np.where(p["who"] == "team", "us", "them")
    p["oth"] = np.where(p["who"] == "team", "them", "us")
    raw = frame.rounds.set_index("key")
    us = (p["who"] == "team").to_numpy()
    for col, (a, b) in {"kills_own": ("kills_us", "kills_them"), "surv_own": ("survivors", "opp_survivors"),
                        "surv_oth": ("opp_survivors", "survivors")}.items():
        p[col] = np.where(us, p["key"].map(raw[a]), p["key"].map(raw[b]))
    p["clutch_own"] = (p["key"].map(raw["clutch_team"]) == p["own"]).to_numpy()
    p["clutch_won"] = p["key"].map(raw["clutch_won"])
    p["cheap"] = p["buy"].isin(CHEAP)
    p["oth_cheap"] = p["other_buy"].isin(CHEAP)
    p["gun"] = (p["buy"] == "full") & (p["half_round"] != 2)
    p["has_hit"] = p["hit_site"].isin(SITES)
    p["stack"] = p[["n_A", "n_Mid", "n_B"]].max(axis=1) >= config.QUESTIONS_STACK_MIN
    p["t"] = 0.0
    return _sequence(p)


def _sequence(p: pd.DataFrame) -> pd.DataFrame:
    """The half's earlier rounds on each row: the pistol's result, the two rounds before, last round's buy result."""
    p = p.sort_values(["who", "match", "round"]).reset_index(drop=True)
    g = p.groupby(["who", "match", "half"], sort=False)
    won = p["won"].astype(float)
    p["won_1"], p["won_2"] = g["won"].shift(1), g["won"].shift(2)
    p["pistol_won"] = won.where(p["pistol"].astype(bool)).groupby([p["who"], p["match"], p["half"]]).transform("max")
    p["prev_full_lost"] = (g["buy"].shift(1) == "full") & (p["won_1"] == False)      # noqa: E712
    p["prev_hit_won"] = g["has_hit"].shift(1).fillna(False).astype(bool) & (p["won_1"] == True)   # noqa: E712
    p["prev_hit_lost"] = g["has_hit"].shift(1).fillna(False).astype(bool) & (p["won_1"] == False)  # noqa: E712
    return p


def _players(frame: Frame, p: pd.DataFrame) -> pd.DataFrame:
    """The facts' players, each with the pooled row he belongs to (`who`) and the round's match."""
    pl = frame.players.merge(p[["key", "own", "who", "match"]].rename(columns={"own": "team"}), on=["key", "team"],
                             suffixes=("", "_p"))
    pl["awp"] = pl["primary"] == "AWP"
    pl["n_nades"] = pl["grenades_bought"].map(lambda v: len(v) if isinstance(v, (list, tuple)) else 0)
    return pl


def _kit(p: pd.DataFrame, pl: pd.DataFrame) -> None:
    by = pl.groupby(["key", "who"])
    at = pd.MultiIndex.from_frame(p[["key", "who"]])
    p["awp"] = by["awp"].any().reindex(at).fillna(False).to_numpy(bool)
    p["nades"] = by["n_nades"].sum().reindex(at).fillna(0).to_numpy()
    p["flashed"] = by["enemies_flashed"].sum().reindex(at).fillna(0).to_numpy()
    at30 = pl[pl["death_t"].notna() & (pl["death_t"] <= config.QUESTIONS_MAN_DOWN_SEC)].groupby(["key", "team"]).size()
    lost = lambda col: pd.MultiIndex.from_arrays([p["key"], p[col]]).map(at30).fillna(0).to_numpy()   # noqa: E731
    p["down"] = lost("own") > lost("oth")


def _events(frame: Frame, p: pd.DataFrame) -> pd.DataFrame:
    return frame.events.merge(p[["key", "own", "who", "hit_t"]], on="key")


def _fights(p: pd.DataFrame, ev: pd.DataFrame) -> pd.DataFrame:
    """The opening duel, the own first death and its trade, per pooled row; returns the kill rows."""
    kills = ev[ev["kind"] == "kill"].copy()
    kills["by_own"] = kills["team"] == kills["own"]
    op = kills[kills["opening"] == True].drop_duplicates("key").set_index("key")       # noqa: E712
    p["open_own"] = p["key"].map(op["by_own"])
    p["open_t"] = p["key"].map(op["t"])
    p["open_group"] = p["key"].map(op["other_group"])
    p["open_killer"], p["open_victim"] = p["key"].map(op["player"]), p["key"].map(op["other_player"])
    first = kills[~kills["by_own"]].sort_values("t").drop_duplicates("key").set_index("key")
    p["fd_player"], p["fd_t"] = p["key"].map(first["other_player"]), p["key"].map(first["t"])
    p["fd_area"] = p["key"].map(first["other_area"])
    p["traded"] = p["key"].map(first["traded"])
    return kills


def _moves(p: pd.DataFrame, ev: pd.DataFrame) -> None:
    """Lurks before the hit, own early grenades, the other side's grenades on each site's side."""
    early = ev["hit_t"].isna() | (ev["t"] < ev["hit_t"])
    own = ev["team"] == ev["own"]
    lurk = ev[(ev["kind"] == "lurk") & own & early]
    p["lurk"] = p["key"].isin(set(lurk["key"]))
    nade = ev[ev["kind"] == "grenade"]
    mine = nade[(nade["team"] == nade["own"]) & (nade["t"] <= config.QUESTIONS_EARLY_UTILITY_SEC)].groupby("key").size()
    p["util_early"] = p["key"].map(mine).fillna(0).to_numpy()
    theirs = nade[(nade["team"] != nade["own"]) & (nade["t"] <= config.QUESTIONS_DENY_SEC)]
    for s in SITES:
        p[f"deny_{s}"] = p["key"].map(theirs[theirs["group"] == s].groupby("key").size()).fillna(0).to_numpy()


def _push_rows(p: pd.DataFrame, res: dict | None, kills: pd.DataFrame, pl: pd.DataFrame, groups: dict) -> pd.DataFrame:
    """One row per CT push of the pooled rounds' keys, with what it got (module doc)."""
    cols = ["who", "match", "key", "t", "t1", "players", "to", "group", "n", "kill", "died", "retreated", "awp"]
    if res is None:
        return pd.DataFrame(columns=cols)
    row_of = p.set_index("key")
    awp = {(k, n) for k, n in zip(pl.loc[pl["awp"], "key"], pl.loc[pl["awp"], "player"])}
    by_key = {k: g for k, g in kills.groupby("key")}
    out = []
    for r in [*res["rounds"], *res.get("field_rounds", [])]:
        if r["key"] not in row_of.index:
            continue
        me, k = row_of.loc[r["key"]], by_key.get(r["key"])
        for u in r.get("pushes") or []:
            who = set(u["players"])
            near = k[(k["t"] >= u["t0"]) & (k["t"] <= u["t1"] + config.QUESTIONS_PUSH_KILL_SEC)] if k is not None else None
            got = bool(near is not None and near["player"].isin(who).any())
            died = bool(near is not None and near["other_player"].isin(who).any())
            out.append([me["who"], me["match"], r["key"], u["t0"], u["t1"], u["players"], u["to"], groups.get(u["to"]),
                        len(who), got, died, bool(u.get("retreated")), any((r["key"], n) in awp for n in who)])
    return pd.DataFrame(out, columns=cols)


def _pushes(p: pd.DataFrame, u: pd.DataFrame) -> None:
    """The round's CT pushes on the pooled rows (on a T frame they are the other side's)."""
    by = u.groupby("key")
    p["push"] = p["key"].isin(set(u["key"]))
    p["push_t"] = p["key"].map(by["t"].min())
    p["push_early"] = p["push_t"] <= config.QUESTIONS_EARLY_SEC
    p["push_kill"] = p["key"].map(by["kill"].any()).fillna(False).astype(bool)
    p["push_after_open"] = p["key"].map(by["t"].max()) > p["open_t"]
    for s in SITES:
        p[f"push_{s}"] = p["key"].isin(set(u.loc[u["group"] == s, "key"]))
    g = p.groupby(["who", "match", "half"], sort=False)
    p["push_1"], p["push_kill_1"] = g["push"].shift(1), g["push_kill"].shift(1)


def _plans(p: pd.DataFrame, res: dict | None) -> None:
    """The T plan and its change (the plan-change result's tendencies, team and field; `by` the team's only)."""
    rows = {r["key"]: r for r in [*(res or {}).get("tendencies", []), *(res or {}).get("field_tendencies", [])]}
    by = {r["key"]: ((r.get("plan") or {}).get("change") or {}).get("by") for r in (res or {}).get("rounds", [])}
    for col, name in (("plan", "plan"), ("chg_src", "src"), ("chg_dst", "dst")):
        p[col] = p["key"].map(lambda k, n=name: (rows.get(k) or {}).get(n))
    p["chg_by"] = p["key"].map(by)
    p["chg"] = p["plan_change"].notna()
    p["deny"] = np.where(p["plan"] == "A", p["deny_A"], np.where(p["plan"] == "B", p["deny_B"], np.nan))


def load(facts: dict | Path | str, side: str, pushes: Path | str | None = None, plans: Path | str | None = None,
         map_name: str | None = None) -> Data:
    """The side's Data from the facts store and the two tab results (module doc); a result not there leaves its
    columns empty and the questions on it "not measured"."""
    frame = from_facts(facts, map_name)
    p = _pooled(frame, side)
    pl = _players(frame, p)
    _kit(p, pl)
    ev = _events(frame, p)
    kills = _fights(p, ev)
    _moves(p, ev)
    groups = dict(zip(frame.events["area"], frame.events["group"]))
    push_res, plan_res = _read(pushes), _read(plans)
    u = _push_rows(p, push_res, kills, pl, groups)
    _pushes(p, u)
    _plans(p, plan_res)
    return Data(side, frame.team_name, p, u, kills, pl, ev, push_res is not None, plan_res is not None)
