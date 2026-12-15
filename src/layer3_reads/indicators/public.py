"""Family A, before the round (designs/indicators_design.md): what both teams know when the round starts. The round
of the half, the score and streak, match point, the previous round of the same half (result and how, the site the
Ts hit as the CTs perceived it, the fight, a loss to an eco, who lived), the loss bonus level, a timeout in the freeze
time. No buy is inferred from the loss bonus (it read 12 of FUT's 27 "eco or force" rounds as such when they were full
buys, and never an eco right): the buy the other side sees is perceived.py's "shown" sign. The opponent and the previous round's
formation type are added by result.py (they need every demo, and the types)."""
from __future__ import annotations

from src import config
from src.layer2_round.tactical_map import SITES
from src.layer2_round.triggers.view import RoundView
from src.layer3_reads.indicators.model import PRE_ROUND_T, Indicator

HOW = {"t_killed": "elimination", "ct_killed": "elimination", "bomb_exploded": "the bomb", "bomb_defused": "the defuse",
       "target_saved": "time", "time_ran_out": "time"}


def hit_site(v: RoundView, side: str, area_of: dict[str, str]) -> str | None:
    """The site the Ts hit as the other team knows it: the plant's site, else the site of the first T the CTs saw
    standing on a site (scouting the Ts), or the first T on a site (scouting the CTs: the Ts know their own moves)."""
    if v.r.plant is not None and v.r.plant[1] in SITES:
        return v.r.plant[1]
    on_site = {f"{s} site": s for s in SITES}
    if side == "T":
        for t0, _, p in v.sightings("T"):
            s = on_site.get(area_of.get(v.region(p, t0) or "", ""))
            if s:
                return s
        return None
    best = None
    for p in v.r.players:
        for i, reg in enumerate(v.r.regions[p]):
            s = on_site.get(area_of.get(str(reg), ""))
            if s and v.r.alive[p][i]:
                if best is None or v.r.times[i] < best[0]:
                    best = (float(v.r.times[i]), s)
                break
    return best[1] if best else None


def round_facts(v: RoundView, side: str, cond: dict, meta_row: dict, timeouts: set[str], area_of: dict[str, str],
                names: dict[str, str] | None = None) -> dict:
    """The public facts of one round of the scouted `side` (cond: the layer-2 triggers' conditions; `names`
    steamid -> name, for the first death)."""
    r = v.r
    lane = r if side == "T" else v.ct
    won = None if r.won is None else (r.won if side == "T" else not r.won)
    kills = v.x.kills
    called = ["us" if s == side else "them" for s in sorted(timeouts)]
    return {"n": int(r.key.rsplit(":", 1)[1]), "half": int(r.half), "ot": bool(r.is_ot),
            "score": cond.get("X4"), "match_point": cond.get("X4mp"), "streak": int(r.streak), "won": won,
            "end_reason": r.end_reason, "plant": r.plant[1] if r.plant else None, "hit_site": hit_site(v, side, area_of),
            "kills_for": sum(1 for k in kills if k.killer_side == side and k.victim_side != side),
            "kills_against": sum(1 for k in kills if k.victim_side == side and k.killer_side not in (None, side)),
            "buy": r.round_type_t if side == "T" else r.round_type_ct,
            "opp_buy": r.round_type_ct if side == "T" else r.round_type_t,
            "survivors": int(sum(bool(lane.alive[p][-1]) for p in lane.players)),
            "loss_level": int(meta_row.get(f"loss_level_{side}", 0) or 0),
            "timeout": "both" if len(called) == 2 else (called[0] if called else None),
            "first_death": first_death(v, side, area_of, names or {})}


def first_death(v: RoundView, side: str, area_of: dict[str, str], names: dict[str, str]) -> dict | None:
    """The round's first kill when its victim is one of the scouted side ({"name", "area"}: the kill feed names him,
    his killer saw where), else None."""
    kills = sorted(v.x.kills, key=lambda k: k.t)
    if not kills or kills[0].victim_side != side:
        return None
    k = kills[0]
    return {"name": names.get(k.victim, k.victim),
            "area": area_of.get(v.region(k.victim, k.t - 1.0 / config.SAMPLE_HZ) or "")}


def scoreboard(meta: dict[int, dict], rnd: int, side: str) -> dict:
    """What the scoreboard showed before round `rnd` (0-based) to the scouted team on `side`: the score (for, against)
    and the last INDICATOR_REVIEW_LAST_ROUNDS results, most recent last, each [won, how it ended]; read by team name,
    so a half's side switch does not flip them (won None when the demo names no teams)."""
    row, opp = meta.get(rnd, {}), "CT" if side == "T" else "T"
    team, last = str(row.get(f"team_{side}", "") or ""), []
    for k in range(max(0, rnd - config.INDICATOR_REVIEW_LAST_ROUNDS), rnd):
        m = meta.get(k)
        if m is None:
            continue
        w = str(m.get("winner_side", ""))
        won = str(m.get(f"team_{w}", "") or "") == team if team and w in ("T", "CT") else None
        reason = str(m.get("end_reason", ""))
        last.append([won, HOW.get(reason, reason.replace("_", " "))])
    return {"for": int(row.get(f"score_{side}", 0) or 0), "against": int(row.get(f"score_{opp}", 0) or 0), "last": last}


def in_half(f: dict) -> int | None:
    """The round's number within its regulation half (1 = the pistol); None in overtime."""
    if f["ot"]:
        return None
    return f["n"] if f["half"] == 1 else f["n"] - config.HALFTIME_ROUND


def round_class(f: dict) -> str:
    k = in_half(f)
    if k is None:
        return "overtime"
    if k == 1:
        return "pistol" if f["half"] == 1 else "pistol after the half"
    return {2: "2nd of the half", 3: "3rd of the half"}.get(k, "other")


def saved_bin(n: int) -> str:
    lo, hi = config.INDICATOR_SAVED_BINS
    return "0" if n < lo else f"{lo}-{hi - 1}" if n < hi else f"{hi}+"


def _streak(n: int) -> str | None:
    if n == 0:
        return None
    word = "won" if n > 0 else "lost"
    return f"{word} {min(abs(n), 3)}{'+' if abs(n) >= 3 else ''}"


def pre_round(f: dict, prev: dict | None) -> list[Indicator]:
    """Family A of one round (`prev`: the facts of the round before in the same half, or None)."""
    vals = [("round", round_class(f)), ("score", f["score"]), ("streak", _streak(f["streak"])),
            ("match_point", f["match_point"]), ("timeout", f["timeout"]),
            ("loss_level", str(min(f["loss_level"], 5)) if in_half(f) not in (None, 1) else None)]
    return [Indicator(i, str(val), PRE_ROUND_T, "public", {}) for i, val in vals if val is not None] + previous(prev)


def _first_death(prev: dict) -> str | None:
    """"dem0n @ B Short @ lost": the round before's first death when he was one of theirs, where, and its result
    (only his name when where is not known)."""
    fd = prev.get("first_death")
    if not fd:
        return None
    return f"{fd['name']} @ {fd['area']} @ {'won' if prev['won'] else 'lost'}" if fd.get("area") else fd["name"]


def previous(prev: dict | None) -> list[Indicator]:
    """What the round before (its facts, or None) tells of the next one: its result and how, the site hit, the fight,
    a loss to an eco, who lived, which of them died first. sequence.py's luck check hands each round to a shuffled successor through this."""
    if prev is None or prev["won"] is None:
        return []
    diff = prev["kills_for"] - prev["kills_against"]
    big = config.INDICATOR_BIG_FIGHT_KILLS
    vals = [("prev_result", f"{'won' if prev['won'] else 'lost'} by {HOW.get(prev['end_reason'], prev['end_reason'])}"),
            ("prev_site", prev["hit_site"] or "none"),
            ("prev_fight", "won big" if diff >= big else "lost big" if diff <= -big else None),
            ("prev_eco", "yes" if not prev["won"] and prev["opp_buy"] == "eco" else None),
            ("prev_saved", saved_bin(prev["survivors"])),
            ("prev_first_death", _first_death(prev))]
    return [Indicator(i, str(val), PRE_ROUND_T, "public", {}) for i, val in vals if val is not None]
