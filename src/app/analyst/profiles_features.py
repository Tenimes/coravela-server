"""The features of a team profile (designs/analyst_design.md section 5): one function per feature, each given the
team's rounds on one side and its own events in them, each returning (value, n) with n the rounds behind the value
(value None when n is 0). Every feature is computed the same way for the scouted team and for each opponent
(profiles_data.py turns the opponents' columns into the same ones), so every feature here is opponent-capable.

Style features (setup, site, pace, utility, aggression, movement, opening duels) read only the rounds where the team
bought CHAT_PROFILE_STYLE_BUYS (an eco's utility and pace say little about a team's game); economy features read
every round. Utility, pushes, lurks and rotations count before the plant only (after it, a round is a retake or a
post-plant whose shape the plant decided). Map control (layer3_reads/control_scout.py) is NOT a feature: it needs
the demos' bundles and area control, which a request must not build; the pushes into enemy territory (layer 2's
pushes, which are area control's ground changing hands) stand in for it."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from src import config
from src.app.compute.economy_ledger import SPENT
from src.layer3_reads.indicators.levels import OTHER, SPREAD, shape

GROUPS = ("A", "Mid", "B")
_GROUP_MAP = {g: g for g in GROUPS}
_FAMILY_LABELS = {"T": {"A": "A stack", "Mid": "Mid stack (split through Mid)", "B": "B stack",
                        SPREAD: "Default (a player in each of A, Mid, B)", OTHER: "Unusual setup"},
                  "CT": {"A": "A-heavy", "Mid": "Mid-heavy", "B": "B-heavy",
                         SPREAD: "Spread (a player in each of A, Mid, B)", OTHER: "Unusual setup"}}
_GRENADES = {"smoke": "smokes", "flash": "flashes", "he": "HE grenades", "molotov": "molotovs"}


@dataclass(frozen=True)
class Scope:
    side: str
    enemy_ground: frozenset[str]     # the regions the region editor gives the other side (its territory)


@dataclass(frozen=True)
class Data:
    """What a feature reads: the team's rounds on the side, its own events there, the rounds' opening duels."""
    tr: pd.DataFrame
    ev: pd.DataFrame
    openings: pd.DataFrame
    scope: Scope


Value = tuple[float | None, int]     # (value, n rounds behind it)
Rule = Callable[[Data], Value]


@dataclass(frozen=True)
class Feature:
    id: str
    label: str
    family: str                      # weight: config.CHAT_PROFILE_W_<FAMILY>
    sides: tuple[str, ...]
    fn: Rule
    unit: str = "share"              # share (0..1), per_round, s
    style: bool = True               # read only the style buys' rounds


def _share(mask: pd.Series) -> Value:
    n = int(len(mask))
    return (float(mask.mean()) if n else None), n


def _per_round(ev: pd.DataFrame, tr: pd.DataFrame) -> Value:
    n = int(len(tr))
    return (float(len(ev) / n) if n else None), n


# -- setup --------------------------------------------------------------------------------------------------------

def _families(tr: pd.DataFrame) -> pd.Series:
    """Each round's family by levels.shape over the team's living players per group at its setup moment (the
    scouted team's `family` column reads its type's example with the dead counted, which the opponents lack)."""
    ok = tr[list(GROUPS)].notna().all(axis=1)
    rows = tr.loc[ok, list(GROUPS)].astype(int).to_numpy()
    return pd.Series([shape(list(r), list(GROUPS), _GROUP_MAP) for r in rows], index=tr.index[ok], dtype=object)


def _family(key: str) -> Rule:
    def fn(d: Data) -> Value:
        return _share(_families(d.tr) == key)
    return fn


# -- site and pace (T) --------------------------------------------------------------------------------------------

def _hit_a(d: Data) -> Value:
    hs = d.tr["hit_site"].dropna()
    return _share(hs == "A")


def _hit_q(q: float) -> Rule:
    def fn(d: Data) -> Value:
        h = d.tr["hit_t"].dropna().to_numpy(dtype=float)
        return (float(np.quantile(h, q)) if len(h) else None), int(len(h))
    return fn


def _no_hit(d: Data) -> Value:
    return _share(d.tr["tempo"].dropna() == "no hit")


# -- utility ------------------------------------------------------------------------------------------------------

def _nades(ev: pd.DataFrame) -> pd.DataFrame:
    return ev[(ev["kind"] == "grenade") & (ev["after_plant"] != True)]  # noqa: E712 (null = no plant: kept)


def _nade_kind(kind: str) -> Rule:
    def fn(d: Data) -> Value:
        g = _nades(d.ev)
        return _per_round(g[g["detail"] == kind], d.tr)
    return fn


def _nade_group(group: str) -> Rule:
    def fn(d: Data) -> Value:
        g = _nades(d.ev)
        value, _ = _share(g["group"] == group)
        return value, int(g["key"].nunique())
    return fn


# -- aggression and movement --------------------------------------------------------------------------------------

def _before_hit(ev: pd.DataFrame) -> pd.DataFrame:
    return ev[(ev["before_hit"] != False) & (ev["after_plant"] != True)]  # noqa: E712 (null = no hit: kept)


def _pushes_deep(d: Data) -> Value:
    p = _before_hit(d.ev[d.ev["kind"] == "push"])
    return _per_round(p[p["region"].isin(d.scope.enemy_ground)], d.tr)


def _moves(kind: str) -> Rule:
    def fn(d: Data) -> Value:
        return _per_round(_before_hit(d.ev[d.ev["kind"] == kind]), d.tr)
    return fn


# -- opening duels ------------------------------------------------------------------------------------------------

def _openings(ev_all: pd.DataFrame, tag: str) -> pd.DataFrame:
    """The round's opening duel seen from the team: where ITS player stood (the killer when it won the duel, the
    victim when it lost) and when."""
    o = ev_all[(ev_all["kind"] == "kill") & (ev_all["opening"] == True)]  # noqa: E712
    won = o["team"] == tag
    return pd.DataFrame({"key": o["key"], "t": o["t"], "won": won,
                         "region": o["region"].where(won, o["other_region"]),
                         "group": o["group"].where(won, o["other_group"])})


def _open_group(group: str) -> Rule:
    def fn(d: Data) -> Value:
        return _share(d.openings["group"] == group)
    return fn


def _open_deep(d: Data) -> Value:
    return _share(d.openings["region"].isin(d.scope.enemy_ground))


def _open_t(d: Data) -> Value:
    t = d.openings["t"].dropna().to_numpy(dtype=float)
    return (float(np.median(t)) if len(t) else None), int(len(t))


# -- economy (every round) ----------------------------------------------------------------------------------------

def _force_after_pistol(d: Data) -> Value:
    tr = d.tr
    r = tr[(tr["half_round"] == 2) & (tr["prev_won"] == False)]  # noqa: E712 (null = no previous round)
    return _share(r["buy"].isin(SPENT))


def _force_after_loss(d: Data) -> Value:
    tr = d.tr
    r = tr[(tr["half_round"] >= 3) & (tr["prev_won"] == False) & tr["buy"].isin(("eco", "half", "force"))]  # noqa
    return _share(r["buy"].isin(("half", "force")))


def _features() -> list[Feature]:
    both = ("T", "CT")
    fs = [Feature(f"family_{k}", "", "SETUP", both, _family(k)) for k in (*GROUPS, SPREAD, OTHER)]
    fs += [Feature("hit_A", "share of their T hits that went to A", "SITE", ("T",), _hit_a),
           Feature("hit_t_q25", "early hits: 25th percentile of the hit time", "PACE", ("T",), _hit_q(0.25), "s"),
           Feature("hit_t_median", "median hit time", "PACE", ("T",), _hit_q(0.5), "s"),
           Feature("hit_t_q75", "late hits: 75th percentile of the hit time", "PACE", ("T",), _hit_q(0.75), "s"),
           Feature("no_hit", "share of rounds without a team hit", "PACE", ("T",), _no_hit)]
    fs += [Feature(f"util_{k}", f"{w} per round before the plant", "UTIL_KIND", both, _nade_kind(k), "per_round")
           for k, w in _GRENADES.items()]
    fs += [Feature(f"util_at_{g}", f"share of their grenades landing in {g}", "UTIL_GROUP", both, _nade_group(g))
           for g in GROUPS]
    fs += [Feature("pushes_deep", "pushes into the enemy's territory before the hit, per round", "AGGRESSION", both,
                   _pushes_deep, "per_round"),
           Feature("lurks", "lurks per round before the hit", "MOVEMENT", ("T",), _moves("lurk"), "per_round"),
           Feature("rotations", "rotations per round before the hit", "MOVEMENT", ("CT",), _moves("rotate"),
                   "per_round")]
    fs += [Feature(f"open_at_{g}", f"share of their opening duels fought in {g}", "OPENING", both, _open_group(g))
           for g in GROUPS]
    fs += [Feature("open_deep", "share of their opening duels fought in the enemy's territory", "OPENING", both,
                   _open_deep),
           Feature("open_t", "median time of the opening duel", "OPENING", both, _open_t, "s"),
           Feature("force_after_pistol", "bought (not an eco) after losing the pistol", "ECONOMY", both,
                   _force_after_pistol, style=False),
           Feature("force_after_loss", "forced rather than saved after a lost round, when not on a full buy",
                   "ECONOMY", both, _force_after_loss, style=False)]
    return fs


FEATURES: list[Feature] = _features()


def label(feature: Feature, side: str) -> str:
    if feature.id.startswith("family_"):
        return f"share of rounds set up as {_FAMILY_LABELS[side][feature.id[len('family_'):]]}"
    return feature.label


def short(feature: Feature, side: str) -> str:
    """The feature's name in a few words, for the values beside it ("B-heavy setups: MOUZ 34%, Legacy 33%")."""
    if feature.id.startswith("family_"):
        name = _FAMILY_LABELS[side][feature.id[len('family_'):]].split(" (")[0]
        return f"{name.removesuffix(' setup')} setups"
    return feature.label


def for_side(side: str) -> list[Feature]:
    return [f for f in FEATURES if side in f.sides]


def compute(tr: pd.DataFrame, ev_all: pd.DataFrame, tag: str, scope: Scope) -> dict[str, Value]:
    """Every feature of one side for one team: `tr` its rounds on that side, `ev_all` every event of those rounds
    (both teams), `tag` its team value in the events (us / them)."""
    style = tr[tr["buy"].isin(config.CHAT_PROFILE_STYLE_BUYS)]
    out = {}
    for rows in (style, tr):
        keys = set(rows["key"])
        ev_r = ev_all[ev_all["key"].isin(keys)]
        own = ev_r[(ev_r["team"] == tag) & (ev_r["side"] == scope.side)]
        data = Data(rows, own, _openings(ev_r, tag), scope)
        for f in for_side(scope.side):
            if f.style == (rows is style):
                out[f.id] = f.fn(data)
    return out
