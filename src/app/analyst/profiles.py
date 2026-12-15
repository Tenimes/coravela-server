"""Team profiles and opponent search (designs/analyst_design.md section 5).

A profile is one team on one side: the features of profiles_features.py, each with its value and n (the rounds
behind it). The teams in the data are the scouted team, each of its opponents (the "them" side of the scouted team's
demos, one profile per opponent name over all its matches) and every workspace team marked as our team (team.json
"own": true; its own facts, its scouted side). Plain dicts and lists only.

    team_profile(team_id, which="scouted" | "<opponent name>" | "own" | "own:<team id>", side="T"|"CT", map_name=None)
    similar_teams(team_id, target=..., side=..., k=None, map_name=None, include_self=False, include_scouted=None)
    profiles(team_id, side, map_name=None)                 # every team in the data

Distance: each feature standardised across the teams in the data (z = (value - mean) / SD over the teams that have
it; a feature without spread is not compared), contribution_i = w_i |z_a - z_b| / sum(w), the sum over the features
both teams have, w_i the family weight shared by its features and scaled by m / (m + CHAT_PROFILE_PRIOR_N) with m
the fewer rounds behind the feature of the two. distance = sum of contributions (a weighted mean |z difference|, in
SDs between teams); closeness = exp(-distance / CHAT_PROFILE_CLOSENESS_SCALE), 1 for the same profile. Why alike:
the features where both are unusual in the same direction (min(|z_a|, |z_b|) when the signs agree) by more than they
differ (`both`: above or below the teams' mean); why different: the largest contributions; both lists only name
features read off CHAT_PROFILE_MIN_FEATURE_N rounds or more on each side.

An opponent's profile is how it played AGAINST the scouted team (its rounds are the other side of the scouted team's
demos), while the scouted team's covers every opponent: features that depend on the other side (where opening duels
happen, pushes into ground the other side gave up) carry the scouted team's own style into every opponent's.

similar_teams leaves the scouted team itself out of the matches unless the target is an own team ("teams like us":
the scouted team is then a fair answer) or `include_scouted=True`: asked who plays like one of its opponents, the
scouted team is no answer (sim4 Q6 listed FUT first for "teams like MOUZ")."""
from __future__ import annotations

import math
from functools import lru_cache

import pandas as pd

from src import config
from src.app import workspace
from src.app.analyst import profiles_data as pdata
from src.app.analyst import profiles_features as pf
from src.layer2_round.tactical_map import load_tactical_map

_ENEMY = {"T": "CT", "CT": "T"}


@lru_cache(maxsize=16)
def _scope(side: str, maps: tuple[str, ...]) -> pf.Scope:
    ground: set[str] = set()
    for m in maps:
        ground |= load_tactical_map(workspace.game_map(m)).territory(_ENEMY[side])
    return pf.Scope(side, frozenset(ground))


def _profile(team: str, pid: str, kind: str, tr: pd.DataFrame, ev: pd.DataFrame, tag: str, side: str,
             source: str) -> dict:
    maps = sorted(tr["map"].dropna().unique())
    values = pf.compute(tr, ev, tag, _scope(side, tuple(maps)))
    n = int(len(tr))
    feats = {}
    for f in pf.for_side(side):
        v, k = values[f.id]
        feats[f.id] = {"label": pf.label(f, side), "short": pf.short(f, side), "family": f.family, "unit": f.unit,
                       "value": None if v is None else round(v, 4), "n": k,
                       "thin": k < config.CHAT_PROFILE_MIN_FEATURE_N}
    return {"id": pid, "team": team, "kind": kind, "source": source, "side": side, "maps": maps,
            "matches": int(tr["match"].nunique()), "n_rounds": n,
            "n_style_rounds": int(tr["buy"].isin(config.CHAT_PROFILE_STYLE_BUYS).sum()),
            "thin": n < config.CHAT_PROFILE_MIN_ROUNDS, "features": feats}


def _from_facts(team_id: str, side: str, map_name: str | None, opponents: bool) -> list[dict]:
    loaded = pdata.load(team_id)
    if loaded is None:
        return []
    name, tr, ev = loaded
    tr = tr[(tr["side"] == side) & ((tr["map"] == map_name) if map_name else True)]
    out = []
    us = tr[tr["kind"] == pdata.SCOUTED]
    own = _is_own(team_id)
    if len(us):
        pid, kind = (f"{pdata.OWN}:{team_id}", pdata.OWN) if own else (pdata.SCOUTED, pdata.SCOUTED)
        out.append(_profile(name, pid, kind, us, ev, "us", side, team_id))
    if opponents:
        them = tr[tr["kind"] == pdata.OPPONENT]
        for opp in sorted(them["team"].dropna().unique()):
            out.append(_profile(opp, f"{pdata.OPPONENT}:{opp}", pdata.OPPONENT, them[them["team"] == opp], ev,
                                "them", side, team_id))
    return out


def _is_own(team_id: str) -> bool:
    return workspace.is_own(workspace.load_team(team_id))


def profiles(team_id: str, side: str, map_name: str | None = None) -> list[dict]:
    """Every team in the data on `side`: the scouted team (id "scouted", or "own:<id>" when it is our team), its
    opponents ("opponent:<name>"), then each other workspace team marked as ours ("own:<id>")."""
    if side not in workspace.SIDES:
        raise ValueError("side must be T or CT")
    out = _from_facts(team_id, side, map_name, opponents=True)
    for own_id in workspace.own_teams():
        if own_id != team_id:
            out += _from_facts(own_id, side, map_name, opponents=False)
    return out


def _find(pop: list[dict], which: str, team_id: str) -> dict:
    w = (which or pdata.SCOUTED).strip()
    for p in pop:
        if (w == p["id"] or (w == pdata.SCOUTED and p["source"] == team_id and p["kind"] != pdata.OPPONENT)
                or (w == pdata.OWN and p["kind"] == pdata.OWN)):
            return p
    for p in pop:
        if w.casefold() == p["team"].casefold():
            return p
    names = ", ".join(p["team"] for p in pop) or "none"
    raise KeyError(f"no team {which!r} on this side in the data (teams: {names})")


def _is_scouted(p: dict, team_id: str) -> bool:
    """The profile is the scouted team's own (id "scouted", or "own:<id>" when the scouted team is ours)."""
    return p["source"] == team_id and p["kind"] != pdata.OPPONENT


def team_profile(team_id: str, which: str = pdata.SCOUTED, side: str = "T", map_name: str | None = None) -> dict:
    """One team's profile on one side (see the module doc)."""
    return _find(profiles(team_id, side, map_name), which, team_id)


def _weights(side: str) -> dict[str, float]:
    feats = pf.for_side(side)
    per_family = {f.family: sum(1 for g in feats if g.family == f.family) for f in feats}
    return {f.id: getattr(config, f"CHAT_PROFILE_W_{f.family}") / per_family[f.family] for f in feats}


def _stats(pop: list[dict], side: str) -> dict[str, tuple[float, float]]:
    """Mean and SD (population) of each feature over the teams that have it; features without spread left out."""
    out = {}
    for f in pf.for_side(side):
        vals = [p["features"][f.id]["value"] for p in pop if p["features"][f.id]["value"] is not None]
        if len(vals) >= 2:
            mean = sum(vals) / len(vals)
            sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / len(vals))
            if sd > 0:
                out[f.id] = (mean, sd)
    return out


def compare(a: dict, b: dict, stats: dict[str, tuple[float, float]]) -> dict:
    """Distance, closeness and every feature's contribution between two profiles of one side."""
    weights, parts = _weights(a["side"]), []
    for fid, w in weights.items():
        fa, fb = a["features"][fid], b["features"][fid]
        if fid not in stats or fa["value"] is None or fb["value"] is None:
            continue
        mean, sd = stats[fid]
        za, zb = (fa["value"] - mean) / sd, (fb["value"] - mean) / sd
        m = min(fa["n"], fb["n"])
        parts.append((fid, w * m / (m + config.CHAT_PROFILE_PRIOR_N), za, zb))
    total = sum(p[1] for p in parts)
    rows = [_part(fid, a, b, w / total, za, zb) for fid, w, za, zb in parts] if total > 0 else []
    distance = sum(r["contribution"] for r in rows) if rows else None
    return {"distance": None if distance is None else round(distance, 4),
            "closeness": None if distance is None else round(math.exp(-distance / config.CHAT_PROFILE_CLOSENESS_SCALE),
                                                             4),
            "contributions": rows,
            "not_compared": [fid for fid in weights if fid not in {p[0] for p in parts}]}


def _part(fid: str, a: dict, b: dict, weight: float, za: float, zb: float) -> dict:
    shared = min(abs(za), abs(zb)) if za * zb > 0 else 0.0
    fa, fb = a["features"][fid], b["features"][fid]
    text = (f"{fa['short']}: {a['team']} {_shown(fa['value'], fa['unit'])}, "
            f"{b['team']} {_shown(fb['value'], fb['unit'])}")
    return {"feature": fid, "label": fa["label"], "text": text, "family": fa["family"], "weight": round(weight, 4),
            "target_value": fa["value"], "other_value": fb["value"], "target_n": fa["n"], "other_n": fb["n"],
            "target_z": round(za, 3), "other_z": round(zb, 3), "contribution": weight * abs(za - zb),
            "both": "above" if za > 0 and zb > 0 else "below" if za < 0 and zb < 0 else None,
            "alike": weight * (shared - abs(za - zb))}


def _shown(v: float | None, unit: str) -> str:
    """A feature's value as the page prints it: a share as every percent (render.percent), seconds whole, a count
    per round with one decimal (its label says "per round")."""
    from src.app.chat import render
    if v is None:
        return "no data"
    if unit == "share":
        return render.percent(v)
    return f"{v:.0f} s" if unit == "s" else f"{v:.1f}"


def _why(contribs: list[dict]) -> tuple[list[dict], list[dict]]:
    """Only features read off enough rounds on both sides are named (a 1-of-1 is no reason)."""
    n, least = config.CHAT_PROFILE_WHY_N, config.CHAT_PROFILE_MIN_FEATURE_N
    solid = [c for c in contribs if min(c["target_n"], c["other_n"]) >= least]
    alike = sorted((c for c in solid if c["alike"] > 0), key=lambda c: (-c["alike"], c["feature"]))[:n]
    different = sorted((c for c in solid if c["contribution"] > 0), key=lambda c: (-c["contribution"], c["feature"]))
    return alike, different[:n]


def _row(target: dict, other: dict, stats: dict) -> dict:
    cmp = compare(target, other, stats)
    alike, different = _why(cmp["contributions"])
    for c in cmp["contributions"]:
        c["contribution"], c["alike"] = round(c["contribution"], 4), round(c["alike"], 4)
    return {"team": other["team"], "id": other["id"], "kind": other["kind"], "distance": cmp["distance"],
            "closeness": cmp["closeness"], "n_rounds": other["n_rounds"], "matches": other["matches"],
            "thin": other["thin"], "why_alike": alike, "why_different": different,
            "contributions": cmp["contributions"], "not_compared": cmp["not_compared"]}


def similar_teams(team_id: str, target: str = pdata.SCOUTED, side: str = "T", k: int | None = None,
                  map_name: str | None = None, include_self: bool = False, include_scouted: bool | None = None) -> dict:
    """The teams in the data closest to `target` on `side`, closest first: {target, side, teams_in_data, rows,
    notes}; each row {team, id, kind, distance, closeness, n_rounds, matches, thin, why_alike, why_different,
    contributions, not_compared} (see the module doc). The scouted team is a row only when the target is an own team
    or `include_scouted` (None: that default); the target itself only with `include_self`; `k` None:
    config.CHAT_SIMILAR_TEAMS_K."""
    pop = profiles(team_id, side, map_name)
    tgt = _find(pop, target, team_id)
    stats = _stats(pop, side)
    keep_scouted = tgt["kind"] == pdata.OWN if include_scouted is None else include_scouted
    others = [p for p in pop if (include_self or p["id"] != tgt["id"])
              and (keep_scouted or p["id"] == tgt["id"] or not _is_scouted(p, team_id))]
    rows = [_row(tgt, p, stats) for p in others]
    rows.sort(key=lambda r: (r["distance"] is None, r["distance"] if r["distance"] is not None else 0.0,
                             r["id"] != tgt["id"], r["id"]))
    rows = rows[:max(0, int(config.CHAT_SIMILAR_TEAMS_K if k is None else k))]
    return {"target": {key: tgt[key] for key in ("team", "id", "kind", "side", "n_rounds", "matches", "thin")},
            "side": side, "teams_in_data": len(pop), "rows": rows,
            "notes": _verdict(tgt, rows, side) + _notes(tgt, pop)}


def _verdict(tgt: dict, rows: list[dict], side: str) -> list[str]:
    """What the narrator leads with when the closest teams are no match: every one thin, or none as close as
    CHAT_PROFILE_ALIKE_MIN."""
    others = [r for r in rows if r["id"] != tgt["id"]]
    if not others:
        return []
    least = config.CHAT_PROFILE_ALIKE_MIN
    far = all(r["closeness"] is None or r["closeness"] < least for r in others)
    thin = all(r["thin"] for r in others)
    if not (far or thin):
        return []
    why = " and ".join(w for w, on in (
        (f"none is as close as {least} (closeness under it is not playing alike)", far),
        (f"every one is read off fewer than {config.CHAT_PROFILE_MIN_ROUNDS} rounds on this side", thin)) if on)
    return [f"Lead with this: no team in the data plays like {tgt['team']} on {side}: {why}. Name the closest as "
            f"the nearest there is, not as a team that plays like {tgt['team']}."]


def _notes(tgt: dict, pop: list[dict]) -> list[str]:
    thin = [p["team"] for p in pop if p["thin"]]
    notes = [f"{len(pop)} teams in the data; distances are in standard deviations between those teams, so with so "
             "few teams each standardisation is itself rough."]
    if thin:
        notes.append(f"Thin profiles (fewer than {config.CHAT_PROFILE_MIN_ROUNDS} rounds on this side): "
                     + ", ".join(thin) + ". Their differences can be chance.")
    if tgt["thin"]:
        notes.append(f"The target itself is thin ({tgt['n_rounds']} rounds).")
    return notes
