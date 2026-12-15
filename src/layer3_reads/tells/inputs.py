"""What the tell engine reads per round: the cues the CTs could perceive (with when each first happened) and the
events that followed (what the Ts did, with when and toward where).

Cues (the CT side's knowledge only):
  seen:<region>, seen:<group>      a T in sight of a living CT (area control `spots`), at the start of each sighting
  util:<kind>:<region|group>       a T grenade going off, when it does (everyone sees or hears it), by where
  flying:<kind>:<region|group>     a T grenade in the air over the CTs' ground (fog), when it is, by the region it crosses
  heard:<kind>:<group>             a T footstep, shot or grenade throw a living CT heard (fog's hearing)
  micro:<STATE>                    a T doing a layer-1 microstate (boosting, jiggle peek...) while a CT sees him
  t_down, ct_down                  the first kill of the round on each side (the killfeed)
  hold:<kind>                      a T seen with a grenade, the AWP or the bomb in hand
Context: the round clock, the T buy (meta round_type_T), men alive on each side, and the share of the Ts' likelihood
the fog puts in each group (`mass`: where the CTs think the Ts are).

Events (the truth): push = a T player's push (layer 2, src/layer2_round/pushes.py); fight / rotate / lurk = a T
player's CONTACT / ROTATING / LURKING segment (layer 1); each named by the group of the region it ends in (push, rotate:
timed when it first reaches that group) or starts in (fight, lurk: timed at its start); plant = the bomb planted
(A / B). Groups are the region editor's (A, B, Mid, T_spawn).

For the reads (reads.py) a round also keeps its details: every T grenade going off (who threw it, where, the site it
names), every kill (where the victim stood), every sighting (who, where, what in hand), every push and layer-1 segment (who),
the plant site and the result.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from src import config
from src.data.control import SIDES, demo_control, round_frames
from src.layer2_round.demo_rounds import match_tags
from src.layer2_round.fog import demo_fog, fog_map, heard_by, round_sounds
from src.layer2_round.pushes import round_pushes
from src.data.subregions import load_subregion_map
from src.layer2_round.tactical_map import load_tactical_map

_STATE_CLASS = {"CONTACT": "fight", "ROTATING": "rotate", "LURKING": "lurk"}      # pushes: layer 2 (_push_events)


@dataclass
class RoundInputs:
    key: str                    # "<demo stem>:<in-game round>"
    match: str                  # demo stem
    end: float                  # the round's last second the tells look at (the plant, else the round's end)
    buy: str                    # pistol / eco / force / full (the Ts')
    cues: dict[str, list[float]] = field(default_factory=dict)        # cue -> times it started
    events: list[tuple[float, str, str]] = field(default_factory=list)  # (t, class, direction), sorted
    mass: list[tuple[float, dict]] = field(default_factory=list)        # (t, group -> share of the Ts' likelihood, fog)
    alive: list[tuple[float, int, int]] = field(default_factory=list)   # (t, Ts alive, CTs alive) after each kill
    proof: dict = field(default_factory=dict)                            # for the page: names, the plant
    where: dict[str, str] = field(default_factory=dict)                 # cue -> the group it points at (a sighting, a
                                                                        # sound, a grenade's landing or flight)
    site: str | None = None                                              # the plant's group (None: no plant)
    won: bool | None = None                                              # the Ts won the round
    tags: tuple = ()                                                     # the match's tags (config.MATCH_INFO_FILE)
    after: str | None = None                                             # "win" / "loss": how the Ts' previous round
                                                                         # ended (None: first round of a half, or a gap)
    grenades: list[dict] = field(default_factory=list)   # T grenades going off: t, kind, region, group, who, flying
                                                         # (the region it flew over the CTs' ground), names (the site
                                                         # it lands on or in one of whose CT entrances, else None: the
                                                         # T-side approaches are default utility, not a site call)
    sightings: list[dict] = field(default_factory=list)  # a T coming into a living CT's sight: t, region, group, who,
                                                         # item (TELLS_HELD kind in hand or None)
    kills: list[dict] = field(default_factory=list)      # t, side (the victim's), victim, killer, region, group (victim's)
    moves: list[dict] = field(default_factory=list)      # pushes, layer-1 segments: t, cls, group, region, who, arrive (the
                                                         # first time a push or rotation is in the group it ends in)


def team_t_rounds(bundle, roster: set[str], side: str = "T") -> list[int]:
    """Rounds of the bundle in which at least TELLS_ROSTER_MIN of `roster` (steamids) play `side`. With side="CT" these
    are the opponent's T rounds: the field the scouted team is compared with."""
    mv = bundle.mv
    t = mv[mv["side"] == side].drop_duplicates(["round", "steamid"])
    hits = t[t["steamid"].astype(str).isin(roster)].groupby("round")["steamid"].nunique()
    return sorted(int(r) for r, n in hits.items() if n >= config.TELLS_ROSTER_MIN)


def _segments(rows, state_col: str) -> list[tuple[float, str, float, str]]:
    """(start t, state, end t, region at start / end) runs of one player's lane."""
    st = rows[state_col].to_numpy()
    t = rows["second_in_round"].to_numpy(dtype=float)
    reg = rows["subregion"].to_numpy()
    out, a = [], 0
    for i in range(1, len(st) + 1):
        if i == len(st) or st[i] != st[a]:
            out.append((float(t[a]), str(st[a]), float(t[i - 1]), str(reg[a]), str(reg[i - 1])))
            a = i
    return out


def _events(mv_round, bundle, rnd: int, group, end: float, sr, rc, moves: list[dict] | None = None) -> list[tuple[float, str, str]]:
    """What the Ts did, from layer 2 (pushes), layer 1 (state starts) and the bundle (the plant). `moves` gets each
    push and layer-1 segment with its player and, for a push or rotation, when it first reaches the group it ends in."""
    out = _push_events(bundle, rc, group, end, moves)
    for _, rows in mv_round[mv_round["side"] == "T"].groupby("slot"):
        rows = rows.sort_values("second_in_round")
        rows = rows[rows["is_alive"]]
        t, reg = rows["second_in_round"].to_numpy(dtype=float), rows["subregion"].to_numpy()
        for t0, state, t1, r0, r1 in _segments(rows, "macrostate"):
            cls = _STATE_CLASS.get(state)
            if cls and t0 < end:
                g = group(r1 if cls in ("push", "rotate") else r0)
                inside = [x for x, r in zip(t, reg) if t0 <= x <= t1 and group(str(r)) == g]
                arrive = float(inside[0]) if inside else t0
                # a push or rotation counts when it reaches the group it ends in: what the CTs have to answer
                out.append((arrive if cls in ("push", "rotate") else t0, cls, g))
                if moves is not None and g is not None:
                    moves.append({"t": t0, "cls": cls, "group": g, "region": r1 if cls in ("push", "rotate") else r0,
                                  "who": str(rows["name"].iloc[0]), "arrive": arrive})
    plant = next((c for c in bundle.c4 if c.get("round") == rnd and c.get("type") == "planted" and c.get("world")), None)
    if plant:
        out.append((float(plant["t0"]), "plant", group(_region(sr, plant["world"]))))
    return sorted(e for e in out if e[2] is not None)      # a place outside the map's groups tells no direction


def _push_events(bundle, rc, group, end: float, moves: list[dict] | None) -> list[tuple[float, str, str]]:
    """The Ts' pushes (layer 2), each named by the group of the region it ends in and timed when it first reaches
    that group: what the CTs have to answer."""
    out = []
    for p in round_pushes(bundle, rc):
        if p.side != "T" or p.t0 >= end:
            continue
        g = group(p.region1)
        arrive = next((t for t, r in p.track if group(r) == g), p.t0)
        out.append((arrive, "push", g))
        if moves is not None and g is not None:
            moves.append({"t": p.t0, "cls": "push", "group": g, "region": p.region1, "who": p.name, "arrive": arrive})
    return out


def _after(meta, rnd: int) -> str | None:
    """How the Ts' previous round ended ("win" / "loss"): the game's round before this one in the same half (sides
    swap between halves, overtime's included, so a round of the other half was played by the other team); None at a
    half's first round or when that round is missing from the demo."""
    rows = meta.set_index("round")
    if rnd not in rows.index:
        return None
    cur = rows.loc[rnd]
    played = cur.get("rounds_played")
    prev = rows[(rows["rounds_played"] == played - 1) & (rows["half"] == cur.get("half"))] if played is not None else rows.iloc[0:0]
    if prev.empty:
        return None
    return "win" if str(prev.iloc[0]["winner_side"]) == "T" else "loss"


def _region(sr, world) -> str:
    z = np.array([world[2]]) if len(world) > 2 else None
    return str(sr.find_subregions_vectorized(np.array([world[0]]), np.array([world[1]]), z)[0])


def round_inputs(bundle, mv, rnd: int, rc, rf, tmap, sr) -> RoundInputs:
    """One T round: cues, events, context. `mv`: the bundle's table with layer 1's lanes (compute_macrostates)."""
    group = lambda region: tmap.group_of(region) if region in tmap.index else None     # noqa: E731
    stem = bundle.demo_path.stem
    meta = bundle.meta.set_index("round").loc[rnd]
    plant = next((c["t0"] for c in bundle.c4 if c.get("round") == rnd and c.get("type") == "planted"), None)
    mvr = mv[mv["round"] == rnd]
    end = float(plant) if plant is not None else float(mvr["second_in_round"].max())
    ri = RoundInputs(f"{stem}:{rnd + 1}", stem, end, str(meta.get("round_type_T", "full")))
    ri.events = _events(mvr, bundle, rnd, group, end + 1e-6, sr, rc, ri.moves)
    ri.moves.sort(key=lambda m: m["t"])
    ri.won = str(meta.get("winner_side")) == "T"
    ri.after = _after(bundle.meta, rnd)
    pc = next((c for c in bundle.c4 if c.get("round") == rnd and c.get("type") == "planted" and c.get("world")), None)
    ri.site = group(_region(sr, pc["world"])) if pc else None
    _sight_cues(ri, rc, rf, mvr, group, end)
    ri.sightings.sort(key=lambda x: x["t"])
    names = {str(sl): str(rows["name"].iloc[0]) for sl, rows in mvr.groupby("slot")}
    _grenade_cues(ri, bundle, rnd, rf, group, end, sr, names)
    ri.grenades.sort(key=lambda g: g["t"])
    zones = tmap.site_zones()
    for g in ri.grenades:
        g["names"] = next((s for s in zones.site if g["region"] in zones.site[s] | zones.ct_entry[s]), None)
    _sound_cues(ri, bundle, rnd, group, end, rf)
    _kill_cues(ri, bundle, rnd, mvr, end, group)
    _mass(ri, rf, tmap, end)
    ri.proof = {"plant": plant}
    return ri


def _add(ri: RoundInputs, cue: str, t: float, where: str | None = None) -> None:
    ri.cues.setdefault(cue, []).append(round(float(t), 2))
    if where is not None:
        ri.where[cue] = where


def _sight_cues(ri: RoundInputs, rc, rf, mvr, group, end: float) -> None:
    """A T coming into sight of a living CT: seen:<region>, seen:<group>, micro:<STATE> when he is doing one,
    hold:<kind> when he has a grenade, the AWP or the bomb in hand (TELLS_HELD)."""
    ct = SIDES.index("CT")
    regions = rf.regions
    micro = {sl: rows.sort_values("second_in_round") for sl, rows in mvr.groupby("slot")} if "microstate" in mvr else {}
    for q, slot in enumerate(rc.slots):
        if not slot.startswith("T") or slot not in rf.slots:
            continue
        p = rf.slots.index(slot)
        seen = rc.spots[:, ct, q] & (rc.times < end)
        starts = np.flatnonzero(seen & ~np.r_[False, seen[:-1]])
        for j in starts:
            t = float(rc.times[j])
            n = int(np.clip(np.searchsorted(rf.times, t, side="right") - 1, 0, len(rf.times) - 1))
            r = rf.truth[n, p]
            if r < 0 or group(regions[r]) is None:
                continue
            _add(ri, f"seen:{regions[r]}", t, group(regions[r]))
            _add(ri, f"seen:{group(regions[r])}", t, group(regions[r]))
            rows = micro.get(slot)
            held = None
            if rows is not None:
                k = min(int(np.searchsorted(rows["second_in_round"].to_numpy(), t)), len(rows) - 1)
                st = str(rows["microstate"].iloc[k])
                if st != "NONE":
                    _add(ri, f"micro:{st}", t)
                held = config.TELLS_HELD.get(str(rows["active_weapon_name"].iloc[k]))
                if held:
                    _add(ri, f"hold:{held}", t)
            ri.sightings.append({"t": round(t, 2), "region": regions[r], "group": group(regions[r]), "item": held,
                                 "who": str(rows["name"].iloc[0]) if rows is not None else slot})


def _grenade_cues(ri: RoundInputs, bundle, rnd: int, rf, group, end: float, sr, names: dict[str, str]) -> None:
    """T grenades as the CTs learn of them: util:<kind>:<where it lands> when it goes off (everyone sees or hears that),
    flying:<kind>:<region> before that when it flies over the CTs' ground (fog). A heard throw is a sound cue."""
    landing = {(u.get("slot"), round(float(u["throw"]["t"]), 3)): u.get("world") for u in bundle.utils
               if u.get("round") == rnd and u.get("throw")}
    for g in rf.utility:
        if g["side"] != "T":
            continue
        over = g.get("over")
        if over is not None and over[0] < min(end, g["t_land"]) and group(over[1]) is not None:
            _add(ri, f"flying:{g['type']}:{over[1]}", over[0], group(over[1]))
            _add(ri, f"flying:{g['type']}:{group(over[1])}", over[0], group(over[1]))
        world = landing.get((g["slot"], round(g["t_throw"], 3)))
        if world is None or g["t_land"] >= end:
            continue
        region = _region(sr, world)
        if group(region) is None:
            continue
        _add(ri, f"util:{g['type']}:{region}", g["t_land"], group(region))
        _add(ri, f"util:{g['type']}:{group(region)}", g["t_land"], group(region))
        ri.grenades.append({"t": round(float(g["t_land"]), 2), "kind": g["type"], "region": region, "group": group(region),
                            "who": names.get(g["slot"], g["slot"]), "flying": None if over is None else over[1]})


def _sound_cues(ri: RoundInputs, bundle, rnd: int, group, end: float, rf) -> None:
    m = fog_map(bundle.map_name)
    times, slots, c = round_frames(bundle.mv[bundle.mv["round"] == rnd])
    pos = np.stack([c["X"], c["Y"], c["Z"]], axis=-1).astype(float)
    alive = np.nan_to_num(c["is_alive"].astype(float)) > 0
    is_ct = np.array([s.startswith("CT") for s in slots])
    for t, p, kind in round_sounds(bundle, rnd, times, slots, c):
        if t >= end or not slots[p].startswith("T"):
            continue
        i = int(np.searchsorted(times, t, side="right") - 1)
        ears = pos[i][alive[i] & is_ct & np.isfinite(pos[i]).all(axis=1)]
        if heard_by(kind, pos[i, p], ears, np.zeros(len(ears), dtype=bool)) <= 0:
            continue
        area = int(m.table.tree.query(np.nan_to_num(pos[i, p]))[1])
        r = m.area_region[area]
        if r >= 0 and group(m.regions[r]) is not None:
            _add(ri, f"heard:{kind}:{group(m.regions[r])}", t, group(m.regions[r]))


def _kill_cues(ri: RoundInputs, bundle, rnd: int, mvr, end: float, group) -> None:
    """t_down / ct_down (the first kill on each side), men alive after each kill, and every kill with where the victim
    stood (his last place before it)."""
    lanes = {sl: rows.sort_values("second_in_round") for sl, rows in mvr.groupby("slot")}
    t_alive = mvr[mvr["side"] == "T"]["slot"].nunique()
    ct_alive = mvr[mvr["side"] == "CT"]["slot"].nunique()
    ri.alive.append((0.0, t_alive, ct_alive))
    for k in sorted((k for k in bundle.kills if k.get("round") == rnd and k["t"] < end), key=lambda k: k["t"]):
        if k["victim_side"] == "T":
            if t_alive == ri.alive[0][1]:
                _add(ri, "t_down", k["t"])
            t_alive -= 1
        else:
            if ct_alive == ri.alive[0][2]:
                _add(ri, "ct_down", k["t"])
            ct_alive -= 1
        ri.alive.append((float(k["t"]), t_alive, ct_alive))
        rows = lanes.get(k.get("victim"))
        region = None
        if rows is not None:
            before = rows[rows["second_in_round"] <= k["t"]]
            region = str(before["subregion"].iloc[-1]) if len(before) else None
        ri.kills.append({"t": round(float(k["t"]), 2), "side": k["victim_side"], "victim": k.get("victim_name"),
                         "killer": k.get("attacker_name"), "region": region,
                         "group": group(region) if region is not None else None})


def _mass(ri: RoundInputs, rf, tmap, end: float) -> None:
    """At every fog step: the share of the living Ts' likelihood (the CTs' fog) in each group: where the CTs think the
    Ts are."""
    ts = [p for p, sl in enumerate(rf.slots) if sl.startswith("T")]
    groups = [tmap.group_of(r) if r in tmap.index else None for r in rf.regions]      # outside the groups: left out
    names = sorted({g for g in groups if g is not None})
    member = np.array([[g == n for g in groups] for n in names], dtype=float)       # (G, R)
    for n, t in enumerate(rf.times):
        if t > end:
            break
        mass = member @ rf.belief[n, ts].sum(axis=0)
        total = mass.sum()
        ri.mass.append((float(t), {g: float(v / total) if total > 0 else 0.0 for g, v in zip(names, mass)}))


def demo_inputs(bundle, mv, roster: set[str], field: bool = False) -> list[RoundInputs]:
    """Every T round of the roster in one demo; with `field`, every T round of their opponent instead."""
    rounds = team_t_rounds(bundle, roster, "CT" if field else "T")
    ctl, fog = demo_control(bundle), demo_fog(bundle)
    tmap, sr = load_tactical_map(bundle.map_name), load_subregion_map(bundle.map_name)
    tags = match_tags(bundle.demo_path.stem)
    out = [round_inputs(bundle, mv, r, ctl[r], fog[r], tmap, sr) for r in rounds if r in ctl and r in fog]
    for ri in out:
        ri.tags = tags
    return out
