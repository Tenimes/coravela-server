"""The coach's questions themselves (designs/coach_questions.md: the ids, the words and what each one counts are that
file's, fixed before the data was read). One line a question: its id, tab, short words and the Spec it counts on the
side's Data (questions.py; `{eco}`, `{B}`, `{awp}` in the words are symbols the page draws). The economy, plays and
findings lists are asked of both sides, a side's own form marked by `sides`."""
from __future__ import annotations

import numpy as np
import pandas as pd

from src import config
from src.layer3_reads.findings.questions import Question, Spec
from src.layer3_reads.findings.questions_data import SITES, Data

FORCE = ("force", "half")
NO_PUSHES = "the Pushing result is not computed"
NO_PLANS = "the plan-change result is not computed"


def _is(s: pd.Series, v: object) -> pd.Series:
    """A column equal to a value, a missing value False (True / False columns hold None at a half's start)."""
    return s.map(lambda a: a is not None and not (isinstance(a, float) and np.isnan(a)) and a == v)


def _share(d: Data, pop: pd.Series | None, y: pd.Series, **kw) -> Spec:
    return Spec(d.P, y, pop, **kw)


def _cond(d: Data, x: pd.Series, y: pd.Series, pop: pd.Series | None = None, **kw) -> Spec:
    return Spec(d.P, y, pop, x, **kw)


def _need_push(d: Data, s: Spec) -> Spec:
    return s if d.has_pushes else Spec(why=NO_PUSHES)


def _need_plan(d: Data, s: Spec) -> Spec:
    return s if d.has_plans else Spec(why=NO_PLANS)


def _top(df: pd.DataFrame, col: str) -> Spec:
    """The team's top value of a column as a share, against the other teams' share of that value."""
    team = df.loc[df["who"] == "team", col].dropna()
    if not len(team):
        return Spec(df, df[col].notna() & False)
    name = team.value_counts().index[0]
    return Spec(df, df[col] == name, name=str(name), cands=max(int(df[col].nunique()), 1))


def _per_site(d: Data, x_of, y_of) -> Spec:
    """A question asked of each site at once: one row per round and site, X and Y read for that site."""
    p = d.P[d.P["prev_hit_site"].isin(SITES)]
    parts = [p.assign(_x=x_of(p, s), _y=y_of(p, s)) for s in SITES]
    df = pd.concat(parts, ignore_index=True)
    return Spec(df, df["_y"], None, df["_x"])


# ── economy ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _economy() -> list[Question]:
    q = lambda i, ask, fn, sides=("T", "CT"): Question(i, "economy", ask, fn, sides)      # noqa: E731
    r2 = lambda p: p["half_round"] == 2                                                    # noqa: E731
    r3 = lambda p: p["half_round"] == 3                                                    # noqa: E731
    vs_cheap = lambda p: (p["buy"] == "full") & p["oth_cheap"] & ~r2(p)                    # noqa: E731
    last = lambda p: p["match_point"].astype(bool) | (p["half_round"] == config.QUESTIONS_LAST_HALF_ROUND)  # noqa: E731
    return [
        q("E1", "Lost pistol: buy round 2", lambda d: _share(d, r2(d.P) & (d.P["pistol_won"] == 0), d.P["buy"] != "eco")),
        q("E2", "Won pistol: win round 2", lambda d: _share(d, r2(d.P) & (d.P["pistol_won"] == 1), d.P["won"])),
        q("E3", "Won two: win round 3", lambda d: _share(d, r3(d.P) & _is(d.P["won_1"], True) & _is(d.P["won_2"], True),
                                                         d.P["won"])),
        q("E4", "Lost two: buy round 3", lambda d: _share(d, r3(d.P) & _is(d.P["won_1"], False) & _is(d.P["won_2"], False),
                                                          d.P["buy"].isin(("full", "force")))),
        q("E5", "Lost {full}: {force} next, not {eco}",
          lambda d: _share(d, d.P["prev_full_lost"] & d.P["cheap"], d.P["buy"].isin(FORCE))),
        q("E6", "Behind: {force}, not {eco}", lambda d: _cond(d, d.P["score_diff"] < 0, d.P["buy"].isin(FORCE), d.P["cheap"])),
        q("E7", "{force} rounds won", lambda d: _share(d, d.P["buy"].isin(FORCE), d.P["won"])),
        q("E8", "{eco}: 2 kills or more",
          lambda d: _share(d, d.P["buy"] == "eco", d.P["kills_own"] >= config.QUESTIONS_ECO_HURT_KILLS)),
        q("E9", "Lost {full}: a player saved", lambda d: _share(d, d.P["gun"] & ~d.P["won"], d.P["surv_own"] > 0)),
        q("E10", "{full} against a cheap buy: won", lambda d: _share(d, vs_cheap(d.P), d.P["won"])),
        q("E11", "{full} against {full}: won", lambda d: _share(d, d.P["gun"] & (d.P["other_buy"] == "full"), d.P["won"])),
        q("E12", "Cheap buy: a fast hit", lambda d: _share(d, d.P["cheap"], d.P["fast"]), ("T",)),
        q("E12", "Cheap buy: a stack", lambda d: _share(d, d.P["cheap"], d.P["stack"]), ("CT",)),
        q("E13", "{eco}: they go {B}", lambda d: _share(d, (d.P["buy"] == "eco") & d.P["has_hit"], d.P["hit_site"] == "B"),
          ("T",)),
        q("E13", "{eco}: they push", lambda d: _need_push(d, _share(d, d.P["buy"] == "eco", d.P["push"])), ("CT",)),
        q("E14", "Against a cheap buy: a fast hit", lambda d: _share(d, vs_cheap(d.P), d.P["fast"]), ("T",)),
        q("E14", "Against a cheap buy: they push", lambda d: _need_push(d, _share(d, vs_cheap(d.P), d.P["push"])), ("CT",)),
        q("E15", "{full}: an {awp}", lambda d: _share(d, d.P["gun"], d.P["awp"])),
        q("E16", "{full}: full {nades}", lambda d: _share(d, d.P["gun"], d.P["nades"] >= config.QUESTIONS_FULL_UTILITY)),
        q("E17", "Match point or last round: {force}", lambda d: _share(d, d.P["cheap"] & last(d.P), d.P["buy"].isin(FORCE))),
        q("E18", "Drops in the buy time", lambda d: Spec(why="the facts do not hold weapon drops")),
    ]


# ── pushing (CT) ──────────────────────────────────────────────────────────────────────────────────────────────────
def _pusher_rounds(d: Data) -> pd.DataFrame:
    u = d.pushes.explode("players").rename(columns={"players": "player"})
    return u.drop_duplicates(["key", "player"])


def _pushing() -> list[Question]:
    q = lambda i, ask, fn: Question(i, "pushing", ask, lambda d: _need_push(d, fn(d)), ("CT",))    # noqa: E731
    u = lambda d, y: Spec(d.pushes, y)                                                              # noqa: E731
    opened = lambda p: _is(p["open_own"], True) & (p["hit_t"].isna() | (p["open_t"] < p["hit_t"]))  # noqa: E731
    return [
        q("P1", "A push into T ground", lambda d: _share(d, None, d.P["push"])),
        q("P2", "The pusher", lambda d: Spec(_pusher_rounds(d), col="player", cands=5)),
        q("P3", "The place", lambda d: _top(d.pushes, "to")),
        q("P4", "A push in the first 20 s", lambda d: _share(d, None, d.P["push_early"])),
        q("P5", "Round 2 after a won pistol: a push",
          lambda d: _cond(d, (d.P["half_round"] == 2) & (d.P["pistol_won"] == 1), d.P["push"])),
        q("P6", "Against a cheap buy: a push",
          lambda d: _cond(d, d.P["oth_cheap"], d.P["push"], (d.P["half_round"] != 2) & ~d.P["pistol"].astype(bool))),
        q("P7", "A kill up: they push on", lambda d: _share(d, opened(d.P), d.P["push_after_open"])),
        q("P8", "A push where the Ts hit last round",
          lambda d: _per_site(d, lambda p, s: p["prev_hit_site"] == s, lambda p, s: p[f"push_{s}"])),
        q("P9", "After a lost round: a push", lambda d: _cond(d, _is(d.P["won_1"], False), d.P["push"], d.P["won_1"].notna())),
        q("P10", "After their timeout: a push", lambda d: _cond(d, d.P["timeout_own"], d.P["push"])),
        q("P11", "The push gets a kill", lambda d: u(d, d.pushes["kill"])),
        q("P12", "The pusher dies for nothing", lambda d: u(d, d.pushes["died"] & ~d.pushes["kill"])),
        q("P13", "Rounds with a push: won", lambda d: _cond(d, d.P["push"], d.P["won"])),
        q("P14", "After a push with a kill: push again",
          lambda d: _cond(d, _is(d.P["push_kill_1"], True), d.P["push"], d.P["push_1"].notna())),
        q("P15", "Two or more together", lambda d: u(d, d.pushes["n"] >= 2)),
        q("P16", "On their own cheap buy: a push", lambda d: _cond(d, d.P["cheap"], d.P["push"], ~d.P["pistol"].astype(bool))),
        q("P17", "The {awp} pushes", lambda d: u(d, d.pushes["awp"])),
        q("P18", "They fall back after it", lambda d: u(d, d.pushes["retreated"])),
    ]


# ── change of plan (T) ────────────────────────────────────────────────────────────────────────────────────────────
def _plan() -> list[Question]:
    q = lambda i, ask, fn: Question(i, "plan-changes", ask, fn, ("T",))                            # noqa: E731
    chg = lambda d, x, pop=None: _cond(d, x, d.P["chg"], pop)                                      # noqa: E731
    cut = lambda p: p["plan_change_t"].fillna(p["hit_t"]).fillna(np.inf)                           # noqa: E731
    first = lambda p, won: _is(p["open_own"], won) & (p["open_t"] < cut(p))                        # noqa: E731
    at = lambda d: d.P.assign(t=d.P["plan_change_t"].fillna(0.0))                                  # noqa: E731
    return [
        q("C1", "A change of plan mid-round", lambda d: Spec(at(d), d.P["chg"])),
        q("C2", "Their changes: a failed first attempt", lambda d: Spec(at(d), d.P["plan_change"] == "failed attempt", d.P["chg"])),
        q("C3", "A fake", lambda d: Spec(at(d), d.P["plan_change"] == "possible fake")),
        q("C4", "First man lost: a change", lambda d: chg(d, first(d.P, False))),
        q("C5", "First kill theirs: a change", lambda d: chg(d, first(d.P, True))),
        q("C6", "Early CT {nades} on their side: a change",
          lambda d: _need_plan(d, chg(d, d.P["deny"] >= config.QUESTIONS_DENY_N, d.P["deny"].notna()))),
        q("C7", "A CT push: a change", lambda d: _need_push(d, chg(d, d.P["push"]))),
        q("C8", "A man down at 0:30: a change", lambda d: chg(d, d.P["down"])),
        q("C9", "Their changes: from {A} to {B}",
          lambda d: _need_plan(d, Spec(at(d), d.P["chg_src"] == "A", d.P["chg"] & d.P["chg_src"].notna()))),
        q("C10", "Their changes: after 1:00",
          lambda d: Spec(at(d), d.P["plan_change_t"] > config.QUESTIONS_LATE_CHANGE_SEC, d.P["chg"])),
        q("C11", "A change: the round won", lambda d: _cond(d, d.P["chg"], d.P["won"])),
        q("C12", "A change: the bomb still down", lambda d: _cond(d, d.P["chg"], d.P["plant"].notna())),
        q("C13", "On a streak: a change", lambda d: chg(d, d.P["ctx_won2"])),
        q("C14", "After a lost round: a change", lambda d: chg(d, _is(d.P["won_1"], False), d.P["won_1"].notna())),
        q("C15", "After their timeout: a change", lambda d: chg(d, d.P["timeout_own"])),
        q("C16", "{full}: a change", lambda d: chg(d, d.P["buy"] == "full", ~d.P["pistol"].astype(bool))),
        q("C17", "Second half: a change", lambda d: chg(d, d.P["ctx_second_half"])),
        q("C18", "Their changes: the bomb carrier turns",
          lambda d: _need_plan(d, Spec(at(d), d.P["chg_by"] == "bomb carrier", d.P["chg"] & d.P["chg_by"].notna(),
                                       field=False, note="the other teams' changes are not read this way"))),
    ]


# ── plays (T) and setups (CT) ─────────────────────────────────────────────────────────────────────────────────────
def _plays_t() -> list[Question]:
    q = lambda i, ask, fn: Question(i, "plays", ask, fn, ("T",))                                   # noqa: E731
    prev = lambda p: p["has_hit"] & p["prev_hit_site"].isin(SITES)                                 # noqa: E731
    pick = lambda p: _is(p["open_own"], True) & p["open_group"].isin(SITES) & p["has_hit"] & (p["open_t"] < p["hit_t"])  # noqa: E731
    return [
        q("S1", "They go {B}", lambda d: _share(d, d.P["has_hit"], d.P["hit_site"] == "B")),
        q("S2", "A fast hit (by 0:25)", lambda d: _share(d, None, d.P["fast"])),
        q("S3", "A slow round (no hit before 1:00)", lambda d: _share(d, None, d.P["slow"])),
        q("S4", "The hit is a stack of 4", lambda d: _share(d, d.P["has_hit"], d.P["stack"])),
        q("S5", "A hit won: the same site again",
          lambda d: _share(d, prev(d.P) & d.P["prev_hit_won"], d.P["hit_site"] == d.P["prev_hit_site"])),
        q("S6", "A hit lost: the other site",
          lambda d: _share(d, prev(d.P) & d.P["prev_hit_lost"], d.P["hit_site"] != d.P["prev_hit_site"])),
        q("S7", "A lurker", lambda d: _share(d, None, d.P["lurk"])),
        q("S8", "A man Mid at the hit", lambda d: _share(d, None, d.P["n_Mid"] >= 1)),
        q("S9", "After their timeout: a fast hit", lambda d: _cond(d, d.P["timeout_own"], d.P["fast"])),
        q("S10", "Match point: a slow round", lambda d: _cond(d, d.P["match_point"].astype(bool), d.P["slow"])),
        q("S11", "Pistol: they go {B}", lambda d: _share(d, d.P["pistol"].astype(bool) & d.P["has_hit"], d.P["hit_site"] == "B")),
        q("S12", "Pistol: a fast hit", lambda d: _share(d, d.P["pistol"].astype(bool), d.P["fast"])),
        q("S13", "They get the first kill", lambda d: _share(d, d.P["open_own"].notna(), _is(d.P["open_own"], True))),
        q("S14", "First kill on a site's side: they hit there",
          lambda d: _share(d, pick(d.P), d.P["hit_site"] == d.P["open_group"])),
        q("S15", "The bomb goes down", lambda d: _share(d, None, d.P["plant"].notna())),
        q("S16", "Second half: they go {B}", lambda d: _cond(d, d.P["ctx_second_half"], d.P["hit_site"] == "B", d.P["has_hit"])),
        q("S17", "Behind by 3: a fast hit", lambda d: _cond(d, d.P["ctx_behind3"], d.P["fast"])),
        q("S18", "After a lost round: a fast hit", lambda d: _cond(d, _is(d.P["won_1"], False), d.P["fast"], d.P["won_1"].notna())),
    ]


def _awp_spots(d: Data) -> pd.DataFrame:
    pl = d.players
    return pl[pl["awp"] & pl["spot"].notna()].assign(t=0.0)


def _plays_ct() -> list[Question]:
    q = lambda i, ask, fn: Question(i, "plays", ask, fn, ("CT",))                                  # noqa: E731
    b3 = lambda p: p["n_B"] >= config.QUESTIONS_THREE_B                                            # noqa: E731
    read = lambda p: p["plan_change"].astype(str).str.contains("before")                           # noqa: E731
    on = lambda p, s: p[f"n_{s}"] >= config.QUESTIONS_THREE_B                                      # noqa: E731
    return [
        q("K1", "Three or more on {B}", lambda d: _share(d, None, b3(d.P))),
        q("K2", "Two or more Mid", lambda d: _share(d, None, d.P["n_Mid"] >= config.QUESTIONS_TWO_MID)),
        q("K3", "A stack of 4", lambda d: _share(d, None, d.P["stack"])),
        q("K4", "Three on the site hit last round", lambda d: _per_site(d, lambda p, s: p["prev_hit_site"] == s, on)),
        q("K5", "Three on the site they just lost",
          lambda d: _per_site(d, lambda p, s: (p["prev_hit_site"] == s) & _is(p["won_1"], False), on)),
        q("K6", "Pistol: three or more on {B}", lambda d: _share(d, d.P["pistol"].astype(bool), b3(d.P))),
        q("K7", "A rotation before the hit", lambda d: Spec(d.P.assign(t=d.P["plan_change_t"].fillna(0.0)), read(d.P))),
        q("K8", "An early rotation: the round won", lambda d: _cond(d, read(d.P), d.P["won"])),
        q("K9", "Retakes won", lambda d: _share(d, d.P["plant"].notna(), d.P["won"])),
        q("K10", "Bomb down and lost: a CT saved", lambda d: _share(d, d.P["plant"].notna() & ~d.P["won"], d.P["surv_own"] > 0)),
        q("K11", "They get the first kill", lambda d: _share(d, d.P["open_own"].notna(), _is(d.P["open_own"], True))),
        q("K12", "A fast hit on them: won", lambda d: _cond(d, d.P["fast"], d.P["won"])),
        q("K13", "Three {nades} by 0:15", lambda d: _share(d, None, d.P["util_early"] >= config.QUESTIONS_EARLY_UTILITY_N)),
        q("K14", "After their timeout: a stack", lambda d: _cond(d, d.P["timeout_own"], d.P["stack"])),
        q("K15", "Match point: a stack", lambda d: _cond(d, d.P["match_point"].astype(bool), d.P["stack"])),
        q("K16", "Second half: three or more on {B}", lambda d: _cond(d, d.P["ctx_second_half"], b3(d.P))),
        q("K17", "The {awp}'s spot", lambda d: Spec(_awp_spots(d), col="spot")),
        q("K18", "After a lost round: three or more on {B}", lambda d: _cond(d, _is(d.P["won_1"], False), b3(d.P), d.P["won_1"].notna())),
    ]


# ── findings: the players and the fights ──────────────────────────────────────────────────────────────────────────
def _duels(d: Data) -> pd.DataFrame:
    """The opening duels as rows: the row's team's man in it, and whether he won it."""
    p = d.P[d.P["open_own"].notna()]
    won = _is(p["open_own"], True)
    return p.assign(player=np.where(won, p["open_killer"], p["open_victim"]), duel_won=won, t=p["open_t"])


def _first_after_hit(d: Data) -> pd.DataFrame:
    k = d.kills[~d.kills["by_own"] & d.kills["hit_t"].notna() & (d.kills["t"] >= d.kills["hit_t"])]
    return k.sort_values("t").drop_duplicates("key").assign(player=lambda f: f["other_player"])


def _his_duels(d: Data) -> Spec:
    df = _duels(d)
    team = df[df["who"] == "team"]
    if not len(team):
        return Spec(df, df["duel_won"], field=False)
    name = team["player"].value_counts().index[0]
    return Spec(df, df["duel_won"], None, df["player"] == name, name=str(name), field=False)


def _findings() -> list[Question]:
    q = lambda i, ask, fn, sides=("T", "CT"): Question(i, "findings", ask, fn, sides)      # noqa: E731
    own = lambda d, kind: d.events[(d.events["kind"] == kind) & (d.events["team"] == d.events["own"])]   # noqa: E731
    # a T lurks before the hit; a CT alone is asked of the whole round (before the hit the CTs all stand apart)
    lurks = lambda d: own(d, "lurk").pipe(lambda e: e[(d.side == "CT") | e["hit_t"].isna() | (e["t"] < e["hit_t"])]  # noqa: E731
                                          ).drop_duplicates(["key", "player"])
    awps = lambda d: d.players[d.players["awp"]].assign(t=0.0)                              # noqa: E731
    entries = lambda d: d.players[d.players["entry_site"].notna()].assign(t=0.0) if "entry_site" in d.players else None  # noqa: E731
    return [
        q("F1", "Rounds won", lambda d: _share(d, None, d.P["won"])),
        q("F2", "Pistols won", lambda d: _share(d, d.P["pistol"].astype(bool), d.P["won"])),
        q("F3", "A man up: the round won", lambda d: _share(d, _is(d.P["open_own"], True), d.P["won"])),
        q("F4", "A man down: the round won", lambda d: _share(d, _is(d.P["open_own"], False), d.P["won"])),
        q("F5", "Takes the first fight", lambda d: Spec(_duels(d), col="player", cands=5)),
        q("F6", "He wins it", _his_duels),
        q("F7", "Dies first", lambda d: Spec(d.P.assign(t=d.P["fd_t"].fillna(0.0)), col="fd_player", cands=5)),
        q("F8", "Their first death is traded", lambda d: _share(d, d.P["fd_player"].notna(), _is(d.P["traded"], True))),
        q("F9", "The {awp} gets the first kill", lambda d: Spec(awps(d), awps(d)["first_kill"].astype(bool))),
        q("F10", "Clutches won", lambda d: _share(d, d.P["clutch_own"], _is(d.P["clutch_won"], True), field=False,
                                                  note="the other teams' clutches are undercounted in the facts")),
        q("F11", "After the plant: won", lambda d: _share(d, d.P["plant"].notna(), d.P["won"])),
        q("F12", "First onto the site", lambda d: Spec(entries(d), col="player", cands=5) if entries(d) is not None
          else Spec(why="the facts do not hold the entry"), ("T",)),
        q("F12", "First CT to fall at the hit", lambda d: Spec(_first_after_hit(d), col="player", cands=5), ("CT",)),
        q("F13", "Two or more enemies blinded", lambda d: _share(d, None, d.P["flashed"] >= config.QUESTIONS_FLASHED_MIN)),
        q("F14", "Top fragger's share of the kills", lambda d: Spec(d.kills[d.kills["by_own"]], col="player", cands=5)),
        q("F15", "Rounds still going at 1:20: won",
          lambda d: _share(d, d.P["end_t"] >= config.QUESTIONS_LATE_ROUND_SEC, d.P["won"])),
        q("F16", "The lurker", lambda d: Spec(lurks(d), col="player", cands=5), ("T",)),
        q("F16", "Plays alone", lambda d: Spec(lurks(d), col="player", cands=5), ("CT",)),
    ]


QUESTIONS: list[Question] = [*_findings(), *_plays_t(), *_plays_ct(), *_economy(), *_pushing(), *_plan()]
