"""Area control read for people: the areas a coach reads it by (`key_areas`) and each round's control story
(`changes`: who took which area from whom, and what caused it). The engine itself (labels per sample and area) is
src/data/control.py, below every layer that reads it."""
from __future__ import annotations

from collections.abc import Callable

import numpy as np

from src import config
from src.data.control import SIDES, RoundControl, control_tools
from src.data.subregions import load_subregion_map
from src.layer2_round.tactical_map import load_tactical_map


def key_areas(map_name: str) -> list[str]:
    """The areas a coach reads control by: the T entrances to each site, mid, and each site's largest region
    (spawns and back corridors left out)."""
    tools = control_tools(map_name)
    if tools is None:
        return []
    g, tmap = tools.g, load_tactical_map(map_name)
    floor = {name: float(g.weight[g.region == i].sum()) for i, name in enumerate(g.regions)}
    sites = [max(regs, key=lambda n: floor.get(n, 0.0)) for regs in tmap.site_regions.values() if regs]
    key = {*(n for regs in tmap.entries.values() for n in regs), *(n for n in tmap.names if tmap.flags[n].mid), *sites}
    return [n for n in g.regions if n in key]


# ── changes of hands: the round's control story ──────────────────────────────

# fire denies an area to both sides for a few seconds: a gap in its story, not a holder ("fire from CT" read oddly)
_OWNER = {"T": "T", "T ground": "T", "CT": "CT", "CT ground": "CT", "contested": "contested", "fire": "none", "none": "none"}


def _holders(lab: np.ndarray, times: np.ndarray) -> list[dict]:
    """One area's labels as holders over the round: runs merged by holder (T and T ground are both T), 'none' kept as
    a gap, holders lasting less than CONTROL_CHANGE_MIN_SEC dropped. `take`: the holder starts by holding it (not only
    as ground)."""
    names = [config.CONTROL_LABELS[c] for c in lab]
    held: list[dict] = []
    for i, n in enumerate(names):
        owner = _OWNER[n]
        if held and held[-1]["owner"] == owner:
            held[-1]["b"] = i
        else:
            held.append({"owner": owner, "a": i, "b": i, "take": n == owner})
    return [h for h in held if h["owner"] == "none" or times[h["b"]] - times[h["a"]] >= config.CONTROL_CHANGE_MIN_SEC]


def _where(bundle, rnd: int, regions: dict, area: str) -> Callable[[str, float], bool]:
    """slot, t -> the player stood in `area` then (the region polygon, game units)."""
    mv = bundle.mv[bundle.mv["round"] == rnd]
    poly = regions[area]

    def inside(slot: str, t: float) -> bool:
        rows = mv[(mv["slot"] == slot) & (mv["second_in_round"] <= t)]
        return bool(len(rows)) and bool(poly.contains_point((rows["X"].iloc[-1], rows["Y"].iloc[-1])))
    return inside


def _cause(bundle, rnd: int, area: str, t: float, loser: str | None, gainer: str | None,
           regions: dict) -> tuple[str, float | None]:
    """(what made the area change hands, when): the plant in it, or a kill there by the side that gained it of a
    player of the side that lost it (the latest from CONTROL_CHANGE_MIN_SEC before to CONTROL_CAUSE_AFTER_SEC after),
    else a smoke or molotov going off in it; ('', None) when none."""
    near = lambda x: t - config.CONTROL_CHANGE_MIN_SEC <= x <= t + config.CONTROL_CAUSE_AFTER_SEC     # noqa: E731
    poly = regions[area]
    for c in bundle.c4:
        if c.get("round") == rnd and c.get("type") == "planted" and c.get("world") and near(c["t0"]) \
                and poly.contains_point(c["world"][:2]):
            return "the plant", c["t0"]
    inside = _where(bundle, rnd, regions, area)
    kills = sorted((k for k in bundle.kills if k.get("round") == rnd and near(k["t"])
                    and (loser is None or k["victim_side"] == loser) and (gainer is None or k["attacker_side"] == gainer)
                    and (inside(k["victim"], k["t"] - 0.1) or inside(k["attacker"], k["t"] - 0.1))), key=lambda k: -k["t"])
    if kills:
        return f"{kills[0]['victim_name']} killed by {kills[0]['attacker_name']}", kills[0]["t"]
    for u in bundle.utils:
        if u.get("round") == rnd and u["type"] in ("smoke", "molotov") and u.get("world") and near(u["t"]) \
                and poly.contains_point(u["world"][:2]):
            return f"{u['type']} landed", u["t"]
    return "", None


def _area_changes(bundle, rc: RoundControl, area: str, regions: dict) -> list[dict]:
    """One area's changes of hands: a holder lasting CONTROL_CHANGE_MIN_SEC after another, or after the area sat
    empty that long (a take), with its cause."""
    out, prev = [], None
    for h in _holders(rc.label[:, rc.regions.index(area)], rc.times):
        if h["owner"] == "none":
            if rc.times[h["b"]] - rc.times[h["a"]] >= config.CONTROL_CHANGE_MIN_SEC:
                prev = None             # it sat empty: the next holder takes it, from nobody
            continue
        if (prev is not None and h["owner"] != prev) or (prev is None and h["take"] and h["a"] > 0):
            t, frm = float(rc.times[h["a"]]), prev or "nobody"
            side = lambda o: o if o in SIDES else None                       # noqa: E731
            loser = side(frm) or {"T": "CT", "CT": "T"}.get(h["owner"])
            cause, cause_t = _cause(bundle, rc.round, area, t, loser, side(h["owner"]), regions)
            out.append({"t": round(t, 2), "to": h["owner"], "from": frm, "area": area, "cause": cause, "cause_t": cause_t})
        prev = h["owner"]
    return out


def _say(to: str, frm: str) -> str:
    return "contested" if to == "contested" else f"{to} take" if frm == "nobody" else f"{to} from {frm}"


def changes(bundle, rc: RoundControl, areas: list[str]) -> list[dict]:
    """The round's control story over the key areas: each change of hands (or take) with its likely cause, and changes
    to one holder within CONTROL_CHANGE_MIN_SEC grouped into one move: [{t, text, areas, cause}]. A grouped move keeps
    a cause only from at or before its own time."""
    sr = load_subregion_map(bundle.map_name)
    regions = {r.name: r.mpl_path for r in sr.all_regions} if sr else {}
    found = [c for a in areas if a in regions and a in rc.regions for c in _area_changes(bundle, rc, a, regions)]
    moves: list[dict] = []
    for c in sorted(found, key=lambda c: c["t"]):
        m = moves[-1] if moves else None
        if m is not None and m["to"] == c["to"] and c["t"] - m["t"] <= config.CONTROL_CHANGE_MIN_SEC:
            m["areas"].append(c["area"])
            if not m["cause"] and c["cause"] and c["cause_t"] <= m["t"] + config.CONTROL_CAUSE_AFTER_SEC:
                m["cause"] = c["cause"]
        else:
            moves.append({"t": c["t"], "to": c["to"], "text": _say(c["to"], c["from"]), "areas": [c["area"]],
                          "cause": c["cause"]})
    return [{k: v for k, v in m.items() if k != "to"} for m in moves]


# ── a whole demo, cached ─────────────────────────────────────────────────────
