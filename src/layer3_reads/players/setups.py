"""Identity-aware setups (designs/formation_design.md section 12): who stands where at the team's setup moment.

Formation matching reads a setup with identity dropped (how many players in each area). Here the same moment is read
per player, by steamid: each player's spot (`Spot`: the formation area and its finer region) at the round's setup
moment (formation_setup: CT, the last CT holding his spot; T, 3 s before the first hit), exactly as formation
matching's setup row counts him: alive, where he stands; dead before the setup moment, at his role's spot
(`Moment.held`), else where he died. A stand-in (a player of the team not on the roster, FUT's lauNX in the two
Cologne demos) counts as himself, never as the player he replaced; `standin` and `replaced` say who and for whom.

Per player (`players`): his rounds, his areas by share (his usual spots, each with its regions), his main area and
how consistent he is (its share of his rounds), his variants (the other areas), and per round whether he was off
his usual spot: `off` against his main area, `off_type` against his own usual area in that round's formation type
(a role can differ by setup: an anchor in one type, a rotator in another). CT only: `forward`, the rounds he spent
PLAYER_SETUP_FORWARD_SEC or more up on the T side past its entrances (ct_scout.beyond) before the setup moment.
`roles` gives each formation type its player assignment ("dem0n at B Short in 9 of 11")."""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from src import config
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.tactical_map import load_tactical_map
from src.layer3_reads.ct_scout import beyond
from src.layer3_reads.playmatch import formation as fm
from src.layer3_reads.playmatch.formation_result import read_play
from src.layer3_reads.playmatch.formation_setup import moments
from src.layer3_reads.playmatch.load import load
from src.layer3_reads.playmatch.model import DEAD, Play


@dataclass(frozen=True)
class Spot:
    player: str          # steamid
    name: str
    area: str            # formation area (formation.area_names)
    region: str          # the region editor's region
    dead: bool           # dead before the setup moment (counted at his role's spot, else where he died)
    forward: bool        # CT: up on the T side before the setup moment (module doc)
    standin: bool        # not on the roster


def spots(play: Play, setup_k: int, held: dict[str, str], areas: fm.Areas, forward: frozenset[str],
          roster: set[str]) -> list[Spot]:
    """Each player's Spot in one round at sample `setup_k` of the play (`held`: steamid -> his role's region, for the
    dead; a player never alive by then, or in no area, is left out)."""
    need = int(np.ceil(config.PLAYER_SETUP_FORWARD_SEC * config.PLAYMATCH_HZ))
    out = []
    for x in play.paths[:config.TEAM_SIZE]:
        regs = x.regions[:setup_k + 1]
        alive = [r for r in regs if r != DEAD]
        if not alive:
            continue
        dead = len(regs) <= setup_k or regs[-1] == DEAD
        region = held.get(x.player, alive[-1]) if dead else regs[-1]
        if region not in areas.of:
            continue
        out.append(Spot(x.player, x.name, areas.names[areas.of[region]], region, dead,
                        sum(r in forward for r in alive) >= need, x.player not in roster))
    return out


def positions(demos: list[Path], roster: set[str], side: str) -> dict:
    """{"map", "side", "rounds": {round key: [Spot as a dict]}} for the team's rounds on `side`, read from play
    matching's cached plays and formation_setup's cached moments."""
    team, _, _, map_name = load(demos, roster, side)
    tmap = load_tactical_map(map_name)
    areas = fm.build_areas(tmap, nav_geometry(tmap).rn)
    fwd = beyond(tmap.site_zones()) if side == "CT" else frozenset()
    mom = moments(demos)
    out = {}
    for p in team:
        m = mom.get((p.key, side))
        k = read_play(p, m, areas).setup_k
        out[p.key] = [asdict(s) for s in spots(p, k, dict(m.held) if m else {}, areas, fwd, roster)]
    return {"map": map_name, "side": side, "rounds": out}


def _modal(c: Counter) -> str:
    """The most common key, ties by name (deterministic)."""
    return min(c.items(), key=lambda kv: (-kv[1], kv[0]))[0]


def players(rounds: dict[str, list[dict]], keys: list[str], type_of: dict[str, int] | None = None) -> list[dict]:
    """Per player (module doc), regulars first then stand-ins, each by name; `keys` the rounds in page order (a
    round's index is its place there), `type_of` round key -> its formation type (absent: in no type)."""
    type_of = type_of or {}
    mine: dict[str, list[tuple[int, dict]]] = {}
    for i, k in enumerate(keys):
        for s in rounds.get(k, []):
            mine.setdefault(s["player"], []).append((i, s))
    regulars = {s["player"] for ss in rounds.values() for s in ss if not s["standin"]}
    out = [_player(pid, rows, keys, rounds, regulars, type_of) for pid, rows in mine.items()]
    out.sort(key=lambda p: (p["standin"], p["name"].lower()))
    return out


def _player(pid: str, rows: list[tuple[int, dict]], keys: list[str], rounds: dict[str, list[dict]],
            regulars: set[str], type_of: dict[str, int]) -> dict:
    n = len(rows)
    by_area = Counter(s["area"] for _, s in rows)
    regions: dict[str, Counter] = {}
    for _, s in rows:
        regions.setdefault(s["area"], Counter())[s["region"]] += 1
    main = _modal(by_area)
    usual = _usual_by_type(rows, keys, type_of)
    first = rows[0][1]
    replaced = Counter()
    if first["standin"]:
        for i, _ in rows:
            here = {s["player"] for s in rounds[keys[i]]}
            replaced.update(next((s["name"] for ss in rounds.values() for s in ss if s["player"] == r), r)
                            for r in regulars - here)
    return {"id": pid, "name": first["name"], "standin": first["standin"],
            "replaced": [[nm, c] for nm, c in replaced.most_common()], "n": n, "main": main,
            "share": round(by_area[main] / n, 3),
            "areas": [{"area": a, "k": c, "share": round(c / n, 3),
                       "regions": [[r, k] for r, k in regions[a].most_common()]} for a, c in
                      sorted(by_area.items(), key=lambda kv: (-kv[1], kv[0]))],
            "forward": sum(s["forward"] for _, s in rows), "dead": sum(s["dead"] for _, s in rows),
            "rounds": [{"i": i, "area": s["area"], "region": s["region"], "dead": s["dead"], "forward": s["forward"],
                        "type": type_of.get(keys[i], -1), "off": s["area"] != main,
                        "off_type": keys[i] in type_of and type_of[keys[i]] in usual and
                        s["area"] != usual[type_of[keys[i]]]} for i, s in rows]}


def _usual_by_type(rows: list[tuple[int, dict]], keys: list[str], type_of: dict[str, int]) -> dict[int, str]:
    """Formation type -> the player's own usual area in it, for the types with SETUP_MIN_ROUNDS or more of his
    rounds (fewer: no usual to be off from)."""
    c: dict[int, Counter] = {}
    for i, s in rows:
        if keys[i] in type_of:
            c.setdefault(type_of[keys[i]], Counter())[s["area"]] += 1
    return {t: _modal(x) for t, x in c.items() if sum(x.values()) >= config.SETUP_MIN_ROUNDS}


def roles(rounds: dict[str, list[dict]], keys: list[str], types: list[dict]) -> list[list[dict]]:
    """Per formation type (formation_result's types at one lambda: members [[round index, d], ...]) its player
    assignment: each player of its rounds with his usual area there, in how many of the rounds he played in it."""
    out = []
    for t in types:
        c: dict[str, Counter] = {}
        names = {}
        for i, _ in t["members"]:
            for s in rounds.get(keys[i], []):
                c.setdefault(s["player"], Counter())[s["area"]] += 1
                names[s["player"]] = s["name"]
        out.append(sorted(({"id": p, "name": names[p], "area": _modal(x), "k": x[_modal(x)], "n": sum(x.values())}
                           for p, x in c.items()), key=lambda r: (r["area"], r["name"].lower())))
    return out
