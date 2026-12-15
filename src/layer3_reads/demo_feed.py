"""One demo's reading per round as plain data (two lines, timeline marks, roles), for the replay and the label score.

Both teams are read (each plays T in one half), always on the WHOLE demo, so set plays are learned from all
of a team's T rounds even when the replay shows a --rounds subset. Everything is in-sample on one demo
(README, known gaps). Times are seconds since freeze end, the replay's round clock. Players are steamids;
the replay maps them to its slots per round.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from src.layer2_round.demo_rounds import player_names, rosters, team_t_rounds
from src.layer3_reads.playbook import analyze_team
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.labels import engine_fields
from src.layer2_round.pushes import demo_pushes, story as push_story
from src.layer2_round.lineups import Token
from src.layer2_round.round_reading import RoundReading
from src.layer2_round.set_plays import SetPlay
from src.layer3_reads.round_text import ct_text, round_lines, story_lines
from src.layer2_round.round_roles import other
from src.layer2_round.tactical_map import load_tactical_map

if TYPE_CHECKING:
    from src.pipeline import DemoBundle


def demo_feed(bundle: DemoBundle, others: list[DemoBundle] | tuple = ()) -> dict[int, dict]:
    """{round (0-based, as in the movement table): {team, lines, marks, roles, set, fields}} for every T round
    read; `fields` are the engine's values of the labelled fields (labels.py). With `others` (more demos on the
    same map), a team that also plays in them is read leave-one-demo-out: this demo with a fit on the others."""
    geo = nav_geometry(load_tactical_map(bundle.map_name))
    names = player_names([bundle, *others])
    stem = bundle.demo_path.stem
    pushes = demo_pushes(bundle)
    out: dict[int, dict] = {}
    for roster in rosters(bundle).values():
        rounds = team_t_rounds(bundle, set(roster), geo, tag=stem)
        if not rounds:
            continue
        extra = [r for b in others for r in team_t_rounds(b, set(roster), geo, tag=b.demo_path.stem)]
        pb = analyze_team(rounds + extra, geo, lodo=bool(extra))
        sets = {s.id: s for s in pb.sets} | pb.fold_sets
        team = ", ".join(sorted(names.get(p, p) for p in roster))
        for rd in (rd for rd in pb.readings if rd.key.rsplit(":", 1)[0] == stem):
            rnd = int(rd.key.rsplit(":", 1)[1]) - 1
            one, two = round_lines(rd, names, sets, push_story(pushes.get(rnd, [])))
            three = ct_text(rd, names)
            marks = sorted(_marks(rd) + _push_marks(pushes.get(rnd, [])), key=lambda m: m["t"])
            out[rnd] = {
                "team": team, "lines": [one, two, three], "story": story_lines(rd, names), "marks": marks, "roles": _roles(rd), "set": rd.set_id, "play": rd.play_id,
                "fields": engine_fields(rd, sets), "lineups": _lineups(rd, sets, pb.tokens)}
    return out


def _lineups(rd: RoundReading, sets: dict[str, SetPlay], tokens: dict[str, Token]) -> list[dict]:
    """The round's set play as lineups for the map (game units): where each core grenade is usually thrown
    from and where it lands. A fold-only spot the full fit does not know ("(other spot)") has no position."""
    sp = sets.get(rd.set_id)
    if sp is None:
        return []
    return [{"id": t.id, "kind": t.kind, "throw": list(t.throw_xy), "land": list(t.land_xy),
             "throw_region": t.throw_region, "land_region": t.land_region}
            for t in (tokens.get(tid) for tid in sp.core) if t is not None]


def _marks(rd: RoundReading) -> list[dict]:
    """Moments worth a tick on the seek bar, in time order; t1 marks a stretch."""
    marks = []
    if rd.prior is not None:
        marks.append({"t": rd.prior.t0, "t1": rd.prior.t1, "kind": "prior", "label": f"{rd.prior.site} {rd.prior.grade}"})
    if rd.mid is not None:
        marks.append({"t": rd.mid.t0, "t1": rd.mid.t1, "kind": "mid", "label": "Mid fight"})
    marks += [{"t": e.hit_t, "kind": "hit", "label": f"{e.site} hit"} for e in rd.earlier]
    if rd.setup is not None:
        marks.append({"t": rd.setup[0], "kind": "setup", "label": f"{rd.primary.site} set up ({', '.join(rd.setup[1][:2])})"})
    if rd.commit_t is not None:
        marks.append({"t": rd.commit_t, "kind": "commit", "label": "Commit"})
    if rd.primary is not None:
        marks.append({"t": rd.primary.hit_t, "kind": "hit", "label": f"{rd.primary.site} hit"})
    if rd.plant_t is not None:
        marks.append({"t": rd.plant_t, "kind": "plant", "label": "Plant"})
    marks += [{"t": e.hit_t, "kind": "hit", "label": f"{e.site} hit"} for e in rd.later]
    if rd.ct is not None:
        marks += [{"t": x.t, "kind": "ct", "label": f"CT rotates {x.src} to {x.dst}"} for x in rd.ct.rotations]
    return sorted(marks, key=lambda m: m["t"])


def _push_marks(pushes: list) -> list[dict]:
    """Layer 2's pushes as seek-bar stretches (one per story line: a side's pushes into one region together)."""
    return [{"t": ln["t"], "t1": ln["t1"], "kind": "push", "label": ln["text"]} for ln in push_story(pushes)]


def _roles(rd: RoundReading) -> dict[str, list[str]]:
    """steamid -> role tags for the map (ENTRY, BOMB, LURK, AWP, and the other-site players as "B SIDE")."""
    r, out = rd.roles, {}

    def tag(player: str | None, label: str) -> None:
        if player:
            out.setdefault(player, []).append(label)

    tag(r.entry, "ENTRY")
    tag(r.bomb, "BOMB")
    for lurk in r.lurkers:
        tag(lurk.player, "LURK")
    for player, weapon, _ in r.snipers:
        tag(player, weapon.upper())
    if rd.primary is not None:
        for player in r.o_players:
            tag(player, f"{other(rd.primary.site)} SIDE")
    return out
