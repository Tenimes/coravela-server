"""After the plant, both sides of a team (saves.py writes them into saves_<side>.json; thresholds APP_RETAKE_*,
APP_POSTPLANT_*):

CT, retake or save, every round the Ts planted against them:
  * at the plant: the CTs and Ts alive, the site, the time;
  * the decision: a retake when a CT who was off the site and its doors at the plant stepped onto the site after it
    (layer 2's ct_round retake), or a CT fought from the site or its doors after it (damage dealt there); else no
    retake (whether they then saved is saves.py's rule: no retake is not always a save, a CT can be hunted down);
  * the retake: won (the defuse or every T dead) or lost; how the CTs came (each one's region just before the site,
    layer 2's door, with the side of the map it is on), when the first one stepped on (seconds after the plant), and
    together (every one within APP_RETAKE_TOGETHER_SEC of the first), one by one, or alone (one CT came); the CT
    grenades thrown after the plant that landed on the site or its doors;
  * who saved: saves.py's save rule on the same round.
T, the post-plant: the Ts alive at the plant, and APP_POSTPLANT_LOOK_SEC after it each living T's region, sorted
  into on the site, at its doors (the site's entrances) and away; whether the CTs came (the same retake rule) and who
  won; the Ts' saves in the post-plants they lost.
Each for the team and the field (the opponents in the same demos, on the same side)."""
from __future__ import annotations

from collections import Counter

from src import config
from src.app.compute.data import rate, spread
from src.app.compute.saves import alive_at, dealt, split_key
from src.layer2_round.ct_round import read_ct
from src.layer2_round.geometry import Geometry
from src.layer2_round.model import TRound
from src.layer2_round.tactical_map import SITES

PLACES = ("site", "door", "away")
ODDS = (("up", "More CTs"), ("even", "Even numbers"), ("down1", "One CT less"), ("down2", "Two or more CTs less"))


def odds(ct: int, tt: int) -> str:
    """The CTs' numbers against the Ts' at the plant, in four bands (ODDS)."""
    gap = ct - tt
    return "up" if gap > 0 else "even" if gap == 0 else "down1" if gap == -1 else "down2"


def _plant(r: TRound) -> tuple[float, str] | None:
    return (float(r.plant[0]), r.plant[1]) if r.plant is not None and r.plant[1] in SITES else None


def _row(r: TRound, plant: tuple[float, str]) -> dict:
    demo, n = split_key(r.key)
    t = plant[0]
    ct, tt = len(alive_at(r, "CT", t)), len(alive_at(r, "T", t))
    return {"odds": odds(ct, tt), "key": r.key, "demo": demo, "round": n, "site": plant[1], "t": round(t, 1), "ct": ct, "tt": tt}


def door_side(region: str, site: str, geo: Geometry) -> str:
    """Where a CT came onto the site from: "CT" (a CT-side entrance or CT spawn), "T" (a T entrance or the T side)
    or "other" (mid, the other site's ground)."""
    z = geo.zones
    if region in z.ct_entry[site] or region in z.spawn_ct:
        return "CT"
    if region in z.entry[site] or region in z.t_side or region in z.spawn_t:
        return "T"
    return "other"


def retake(r: TRound, geo: Geometry, save: dict | None) -> dict | None:
    """One round the Ts planted against the CT side (module doc); `save` is saves.py's reading of it (None if won)."""
    plant = _plant(r)
    if plant is None or r.ct is None:
        return None
    t, site = plant
    rt = read_ct(r, geo, geo.zones).retake or {}
    near = geo.zones.site[site] | geo.zones.door[site]
    fought = _fought(r, geo, t, site)
    entered = dict(sorted((rt.get("entered") or {}).items(), key=lambda x: x[1]))
    out = _row(r, plant) | {"decision": "retake" if entered or fought else "no retake", "won": r.won is False,
                            "defused": r.end_reason == "bomb_defused", "fought": fought}
    times = list(entered.values())
    out["came"] = [{"id": p, "t": round(w - t, 1), "door": rt["doors"][p], "side": door_side(rt["doors"][p], site, geo)}
                   for p, w in entered.items()]
    out["delay"] = round(times[0] - t, 1) if times else None
    out["shape"] = None if not times else "alone" if len(times) == 1 else \
        "together" if times[-1] - times[0] <= config.APP_RETAKE_TOGETHER_SEC else "one by one"
    out["utility"] = dict(Counter(g.kind for g in r.ct_grenades if g.throw_t >= t and g.kind != "decoy"
                                  and geo.tmap.land_region(g) in near))
    out["saved"] = [x["id"] for x in (save or {}).get("savers", [])]
    out["t0"] = round(t, 1)
    return out


def _fought(r: TRound, geo: Geometry, t: float, site: str) -> list[str]:
    """The CTs who dealt damage from the site or its doors after the plant (half of the retake rule)."""
    if r.ct is None:
        return []
    near = geo.zones.site[site] | geo.zones.door[site]
    return sorted({p for p, hits in dealt(r, "CT").items() for h in hits
                   if h >= t and str(r.ct.regions[p][r.ct.sample(h)]) in near})


def postplant(r: TRound, geo: Geometry, save: dict | None) -> dict | None:
    """One round the T side planted (module doc)."""
    plant = _plant(r)
    if plant is None:
        return None
    t, site = plant
    look = min(t + config.APP_POSTPLANT_LOOK_SEC, float(r.times[-1]))
    z = geo.zones
    spots = []
    for p in alive_at(r, "T", look):
        reg = str(r.regions[p][r.sample(look)])
        place = "site" if reg in z.site[site] else "door" if reg in z.door[site] else "away"
        spots.append({"id": p, "region": reg, "place": place})
    rt = read_ct(r, geo, z).retake or {}
    return _row(r, plant) | {"look": round(look, 1), "spots": spots, "held": [sum(x["place"] == k for x in spots) for k in PLACES],
                             # the retake rule of the CT side's rows (retake()): a CT stepped on, or fought from it
                             "retake": bool(rt.get("entered") or _fought(r, geo, t, site)), "won": r.won is True,
                             "saved": [x["id"] for x in (save or {}).get("savers", [])],
                             "caught": [x["id"] for x in (save or {}).get("caught", [])], "t0": round(look, 1)}


# ── the side's numbers ───────────────────────────────────────────────────────

def retake_block(rows: list[dict]) -> dict:
    """The CT side's retakes over its planted rounds: decisions, results, by the men alive, by site, entrances,
    timing and utility."""
    tried = [x for x in rows if x["decision"] == "retake"]
    men = Counter((x["ct"], x["tt"]) for x in rows)
    return {
        "planted": len(rows), "retake": rate(len(tried), len(rows)),
        "won": rate(sum(x["won"] for x in tried), len(tried)), "defused": sum(x["defused"] for x in tried),
        "saved_rounds": rate(sum(bool(x["saved"]) for x in rows), len(rows)),
        "by_men": [{"ct": c, "t": tt, "n": n, "retake": sum(x["decision"] == "retake" for x in rows if (x["ct"], x["tt"]) == (c, tt)),
                    "won": sum(x["won"] for x in tried if (x["ct"], x["tt"]) == (c, tt))}
                   for (c, tt), n in sorted(men.items(), key=lambda m: (m[0][1] - m[0][0], -m[0][0]))],
        "by_odds": [{"odds": k, "label": label, "n": sum(x["odds"] == k for x in rows),
                     "retake": sum(x["odds"] == k for x in tried), "won": sum(x["odds"] == k and x["won"] for x in tried)}
                    for k, label in ODDS],
        "by_site": {s: _retake_site([x for x in rows if x["site"] == s]) for s in SITES},
        "delay": spread([x["delay"] for x in tried]),
        "shape": dict(Counter(x["shape"] for x in tried if x["shape"])),
        "utility": {"rounds": rate(sum(bool(x["utility"]) for x in tried), len(tried)),
                    "kinds": dict(sum((Counter(x["utility"]) for x in tried), Counter())),
                    "per_retake": round(sum(sum(x["utility"].values()) for x in tried) / len(tried), 2) if tried else None},
    }


def _retake_site(rows: list[dict]) -> dict:
    tried = [x for x in rows if x["decision"] == "retake"]
    doors = Counter((c["door"], c["side"]) for x in tried for c in x["came"])
    return {"planted": len(rows), "retake": rate(len(tried), len(rows)), "won": rate(sum(x["won"] for x in tried), len(tried)),
            "doors": [{"region": d, "side": s, "n": n} for (d, s), n in doors.most_common()],
            "delay": spread([x["delay"] for x in tried])}


def postplant_block(rows: list[dict]) -> dict:
    lost = [x for x in rows if not x["won"]]
    return {"planted": len(rows), "won": rate(sum(x["won"] for x in rows), len(rows)),
            "faced_retake": rate(sum(x["retake"] for x in rows), len(rows)),
            "won_vs_retake": rate(sum(x["won"] for x in rows if x["retake"]), sum(x["retake"] for x in rows)),
            "lost_with_save": rate(sum(bool(x["saved"] or x["caught"]) for x in lost), len(lost)),
            "by_site": {s: _post_site([x for x in rows if x["site"] == s]) for s in SITES}}


def _post_site(rows: list[dict]) -> dict:
    spots = [s for x in rows for s in x["spots"]]
    held = Counter(tuple(x["held"]) for x in rows)
    return {"planted": len(rows), "won": rate(sum(x["won"] for x in rows), len(rows)),
            "alive": spread([x["tt"] for x in rows]),
            "places": {k: rate(sum(s["place"] == k for s in spots), len(spots)) for k in PLACES},
            "regions": [{"region": g, "n": n} for g, n in Counter(s["region"] for s in spots).most_common()],
            "held": [{"site": a, "door": b, "away": c, "n": n} for (a, b, c), n in held.most_common()],
            "players": len(spots)}
