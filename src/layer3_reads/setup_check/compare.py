"""The setup cross-check: method 2 (layer 2's setup_timeline, no hit detector) against formation matching's setup
and plan changes' plan, per T round, the scouted team and the field.

Per round (`compare_round`):
  first / plant      method 2's first setup site against the plant site: same, other, no plant (or no setup);
  formation          the formation's site: its family (indicators' levels.shape: the type's medoid setup at the page's
                     lambda, a round in no type by its own; field rounds by their own) when it is an A or B stack;
  earlier            method 2's first setup at the other site starting before the formation's setup moment;
  causes             why the first-hit detector did not see that setup (`audit`, in this order, the first is the main):
                     "setup moment capped before a late hit" (the formation's first hit WAS there, but after
                     FORMATION_SEQ_MAX_SEC, so the formation reads where they stood at the cap), "family is not the
                     hit site" (its first hit was there, uncapped), "one-man hit left out",
                     "peek under the hit's minimum" (a hit-mask burst shorter than TACTICS_HIT_MIN_SEC), "entry died"
                     (a T killed in its door or on it), "door fight, too few for a hit" (a firearm duel there),
                     "in the door, no hit" (TACTICS_CONTACT_MIN_PRES or more in its door, without the bodies on the
                     site or the fight with the bomb near that a hit needs), "never entered" (set and left: nothing a
                     hit detector could see);
  utility            T grenades at that site (on it or in its door) from SETUPCHECK_UTIL_LEAD_SEC before the setup to
                     the formation's setup moment, the opening utility (before PLAY_FAKE_MIN_START_SEC) left out;
  plan               plan changes' plan site (and, for the team, its moment and whether it changed).
"""
from __future__ import annotations

from collections import Counter

from src import config
from src.clock import clock
from src.data.site_geometry import SiteZones
from src.layer2_round.setup_timeline import t_side
from src.layer2_round.tactical_map import SITES, TacticalMap
from src.layer3_reads.indicators import levels as lv

CAUSES = ("setup moment capped before a late hit", "family is not the hit site", "one-man hit left out",
          "peek under the hit's minimum", "entry died", "door fight, too few for a hit", "in the door, no hit",
          "never entered")
WATCH = {"setup moment capped before a late hit": "the first hit only at {hit}: the formation reads {f} at {cap}, "
                                                  "where they stood then",
         "family is not the hit site": "the formation's first hit was at {x} at {hit}; its setup reads {f}",
         "one-man hit left out": "the one-man entry at {x} at {at}: a real try the formation ignores?",
         "peek under the hit's minimum": "the short push into {x} at {at} (under {min:g} s): a hit or a peek?",
         "entry died": "the {x} entry at {at}: {n} died there; was it the real hit?",
         "door fight, too few for a hit": "the fight in {x}'s door at {at}: an attempt with too few bodies?",
         "in the door, no hit": "{x}'s door at {at}: {most} went in, {on} reached the site; an entry or a look?",
         "never entered": "the {x} set {span}: they leave without entering; a fake, or a new call?"}


def formation_sites(fres: dict, tmap: TacticalMap) -> tuple[dict[str, str | None], dict[str, bool], dict[str, int]]:
    """({round key: its formation family's site (A / B) or None}, {team round key: in a type of 2 or more}, {round
    key: players its own setup counts on a site or past it, the CT side}) over the team's and the field's rounds
    (formation_<side>.json). Two or more past the door at "3 s before the first hit" means the hit fired late."""
    areas = [a["name"] for a in fres["areas"]]
    past = _past_areas(fres, tmap)
    groups = lv.area_groups(fres["map"])
    grid = fres["lambdas"]
    types = fres["types"][min(range(len(grid)), key=lambda k: abs(grid[k] - fres["lambda"]))]
    of = {i: t for t in types for i, _ in t["members"]}
    sites, typed, beyond = {}, {}, {}
    for i, p in enumerate(fres["plays"]):
        t = of.get(i)
        setup = fres["plays"][t["medoid"]]["setup"] if t is not None else p["setup"]
        sites[p["key"]] = _site(lv.shape(setup, areas, groups))
        typed[p["key"]] = t is not None and len(t["members"]) >= 2
    for p in fres.get("field_plays") or []:
        sites[p["key"]] = _site(lv.shape(p["setup"], areas, groups))
    for p in fres["plays"] + (fres.get("field_plays") or []):
        beyond[p["key"]] = sum(c for a, c in zip(areas, p["setup"]) if a in past)
    return sites, typed, beyond


def _past_areas(fres: dict, tmap: TacticalMap) -> set[str]:
    """The formation areas every region of which is on a site or on the CT side (setup_timeline's T side rule)."""
    zones = tmap.site_zones()
    sites = set().union(*(zones.site[s] for s in SITES))
    return {a["name"] for a in fres["areas"]
            if all(g in sites or not t_side(tmap, zones, g) for g in a["regions"])}


def _site(family: str) -> str | None:
    return family if family in SITES else None


def compare_round(r: dict, f_site: str | None, zones: SiteZones, plan: dict | None, names: dict[str, str]) -> dict:
    """One round's cross-check record (module doc)."""
    sets, mom = r["sets"], r["moment"]
    first = sets[0]["site"] if sets else None
    later = next((s["site"] for s in sets if s["t1"] >= config.TROT_SETUP_FROM_SEC), None)
    other = next((s for s in sets if f_site and s["site"] != f_site and s["t0"] < mom["setup_t"]), None)
    out = {"key": r["key"], "buy": r["buy"], "won": r["won"], "plant": r["plant"], "plant_t": r["plant_t"],
           "first": first, "first_vs_plant": _vs(first, r["plant"], "no setup", "no plant"),
           "first_from": later, "first_from_vs_plant": _vs(later, r["plant"], "no setup", "no plant"),
           "sites": [s["site"] for s in sets], "formation": f_site, "setup_t": mom["setup_t"], "rule": mom["rule"],
           "hit_site": mom["hit_site"], "hit_t": mom["hit_t"], "capped": capped(mom),
           "first_vs_formation": _vs(first, f_site, "no setup", "formation no stack"),
           "earlier": other is not None, "causes": [], "utility": {}, "watch": "",
           "plan": (plan or {}).get("plan"), "plan_t": (plan or {}).get("plan_t"),
           "plan_change": (plan or {}).get("change") is not None if plan and "change" in plan else None,
           "first_vs_plan": _vs(first, (plan or {}).get("plan"), "no setup", "no plan"),
           "sets": [s | {"names": [names.get(p, p) for p in s["players"]]} for s in sets]}
    if other is not None:
        out["causes"], facts = audit(r, other, zones)
        out["utility"] = utility(r, other, zones)
        out["watch"] = _watch(out["causes"][0], other, facts, r, f_site)
    out["timeline"] = timeline(r, out)
    return out


def _vs(a: str | None, b: str | None, none_a: str, none_b: str) -> str:
    if a is None:
        return none_a
    if b is None:
        return none_b
    return "same" if a == b else "other"


def _door(zones: SiteZones, s: str) -> frozenset[str]:
    return frozenset(zones.door[s]) | frozenset(zones.site[s])


def audit(r: dict, setup: dict, zones: SiteZones) -> tuple[list[str], dict]:
    """The causes (module doc) that apply between the setup's start and the formation's setup moment, in CAUSES'
    order, never empty ("never entered" when nothing else does), and the facts the watch line names."""
    x, t0, t1 = setup["site"], setup["t0"], r["moment"]["setup_t"]
    inside = lambda t: t0 <= t <= t1
    door = _door(zones, x)
    dt = 1.0 / config.TACTICS_SAMPLE_HZ
    solo = [h for h in r["hits"] if h["site"] == x and h["solo"] and inside(h["t0"])]
    peeks = [b for b in r["bursts"] if b["site"] == x and inside(b["t0"])
             and b["t1"] - b["t0"] + dt < config.TACTICS_HIT_MIN_SEC]
    died = [d for d in r["deaths"] if d["region"] in door and inside(d["t"])]
    fights = [c for c in r["contacts"] if c["region"] in door and inside(c["t"])]
    short = [d for d in r["doors"] if d["site"] == x and d["t0"] <= t1 and d["t1"] >= t0]
    at_x, cap = r["moment"]["hit_site"] == x, capped(r["moment"])
    found = {"setup moment capped before a late hit": at_x and cap, "family is not the hit site": at_x and not cap, "one-man hit left out": bool(solo),
             "peek under the hit's minimum": bool(peeks), "entry died": bool(died),
             "door fight, too few for a hit": bool(fights), "in the door, no hit": bool(short)}
    causes = [c for c in CAUSES if found.get(c)] or ["never entered"]
    when = [e["t0"] for e in solo + peeks + short] + [e["t"] for e in died + fights]
    facts = {"at": clock(min(when)) if when else clock(t0), "n": len(died),
             "most": max((d["most"] for d in short), default=0), "on": max((d["on"] for d in short), default=0)}
    return causes, facts


def capped(mom: dict) -> bool:
    """The setup moment is the cap, FORMATION_SEQ_MAX_SEC, not 3 s before the first hit (which came later)."""
    return (mom["rule"] == "hit" and mom["hit_t"] is not None
            and mom["hit_t"] - config.FORMATION_SETUP_LEAD_SEC > mom["setup_t"] + 1e-6)


def utility(r: dict, setup: dict, zones: SiteZones) -> dict[str, int]:
    """Kind -> T grenades landing on the setup's site or in its door in the module doc's window."""
    door = _door(zones, setup["site"])
    lo = max(setup["t0"] - config.SETUPCHECK_UTIL_LEAD_SEC, config.PLAY_FAKE_MIN_START_SEC)
    hi = r["moment"]["setup_t"]
    return dict(Counter(g["kind"] for g in r["grenades"] if g["region"] in door and lo <= g["throw_t"] <= hi))


def _watch(cause: str, setup: dict, facts: dict, r: dict, f_site: str | None) -> str:
    span = f"{clock(setup['t0'])}-{clock(setup['t1'])}"
    hit = clock(r["moment"]["hit_t"]) if r["moment"]["hit_t"] is not None else "?"
    return WATCH[cause].format(x=setup["site"], span=span, hit=hit, f=f_site, min=config.TACTICS_HIT_MIN_SEC,
                               cap=clock(r["moment"]["setup_t"]), **facts)


def timeline(r: dict, c: dict) -> str:
    """"set B 1:20-1:12 (Ramp, Cave), formation A 0:51 (hit), hit A 0:48, planted A 0:31" on the round clock."""
    ev = [(s["t0"], f"set {s['site']} {clock(s['t0'])}-{clock(s['t1'])} ({', '.join(s['regions'][:3])})")
          for s in r["sets"]]
    if c["formation"] or r["moment"]["rule"]:
        ev.append((r["moment"]["setup_t"], f"formation {c['formation'] or 'no stack'} {clock(r['moment']['setup_t'])}"
                                           f" ({r['moment']['rule']})"))
    ev += [(h["t0"], f"{'one-man hit' if h['solo'] else 'hit'} {h['site']} {clock(h['t0'])}") for h in r["hits"]
           if r["plant_t"] is None or h["t0"] <= r["plant_t"]]
    if r["plant"]:
        ev.append((r["plant_t"], f"planted {r['plant']} {clock(r['plant_t'])}"))
    return ", ".join(w for _, w in sorted(ev, key=lambda e: e[0]))


def counts(rows: list[dict]) -> dict:
    """The cross-check's numbers over one list of rounds (team or field)."""
    early = [x for x in rows if x["earlier"]]
    util = Counter()
    for x in early:
        util.update({k: 1 for k in x["utility"]})
    return {"rounds": len(rows), "first_vs_plant": dict(Counter(x["first_vs_plant"] for x in rows)),
            "first_from_vs_plant": dict(Counter(x["first_from_vs_plant"] for x in rows)),
            "hit_late": sum(x.get("past", 0) >= config.TACTICS_CONTACT_MIN_PRES for x in rows),
            "earlier_hit_late": sum(x.get("past", 0) >= config.TACTICS_CONTACT_MIN_PRES for x in early),
            "capped": sum(x["capped"] for x in rows),
            "first_vs_formation": dict(Counter(x["first_vs_formation"] for x in rows)),
            "formation_vs_plant": dict(Counter(_vs(x["formation"], x["plant"], "formation no stack", "no plant")
                                               for x in rows)),
            "changed": sum(x["first_vs_plant"] == "other" for x in rows),
            "earlier": len(early), "earlier_planted_other": sum(x["plant"] not in (None, x["formation"]) for x in early),
            "main_cause": dict(Counter(x["causes"][0] for x in early)),
            "any_cause": dict(Counter(c for x in early for c in x["causes"])),
            "utility_rounds": dict(util), "utility_any": sum(bool(x["utility"]) for x in early),
            "utility_smoke_or_molotov": sum(bool({"smoke", "molotov"} & set(x["utility"])) for x in early),
            "first_vs_plan": dict(Counter(x["first_vs_plan"] for x in rows)),
            "change_vs_plan_change": dict(Counter(f"{x['first_vs_plant'] == 'other'}/{x['plan_change']}"
                                                  for x in rows if x["plan_change"] is not None))}


def disagrees(x: dict) -> bool:
    """Method 2 and the formation disagree: an earlier setup at the other site, or another first site."""
    return x["earlier"] or x["first_vs_formation"] == "other"
