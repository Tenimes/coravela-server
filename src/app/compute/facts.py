r"""The Ask chat's facts store (designs/chat_design.md section 2): every round of the team's demos as three tables the
chat's query engine counts over, rounds, players and events, both teams ("us" = the scouted team: its regulars and
stand-ins, read by the side its players are on in the round; "them" = the other team).

    python -m src.app.compute.facts --team workspace/teams/<id>/team.json        # its demos, results beside it
    python -m src.app.compute.facts data/*.dem --roster roster.txt --out workspace/teams/<id>/results

writes results/general/facts.json: {"version", "team", "built", "maps", "tables": {<table>: {"columns": {<col>:
[values]}, "n"}}, "schema": {<table>: {doc, key, columns: {<col>: {type, doc, values, unit}}}}, "rounds_index":
{<key>: {match, round, map, label}}}; the events table also holds `px` and `opx` beside its columns (each event's
spot and its other spot in radar pixels, or null: facts_events.py; the chat board's positions only). Nothing is worked out here that another reader already works out: the rounds
come from layer 2's TRounds (src/app/compute/data.py, as every overview step reads them), the buys from the
economy's ledger, the hit site and timeout from the indicators' public facts, the formation, family and setup moment
from the team's results/<map>/formation_<side>.json (as the Formations tab names them), the tempo from the Pace
panel's rule (on CT rounds the opponents' T lane by the same rule: the Pace panel's "other teams"), the spots and T
roles from the player cards in the same result (the T entry's entrance from layer 2's round_roles by the
cards' rule: facts_rows.t_entry), each side's setup by group and the plan changes from the formation
and plan-change results (facts_results.py), the opponents by group at the team's own setup moment from the movement
table (facts_rows.opp_at_setup); the events from the extractors (facts_events.py); each map's regions
with their areas and groups go into the area columns' docs (facts_schema.place_note). Times are seconds since freeze
end. Run it after the formations (it reads their results); without them the formation columns stay null.

The file is replaced atomically (a question asked during a rebuild reads the old file or the new one, never half of
one) and carries VERSION, bumped whenever its tables or schema change, for readers to check."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from src.app.compute import economy_plays, facts_demo, facts_results, pace
from src.app.compute.data import (
    MapRounds,
    TeamRounds,
    demo_of,
    map_key,
    parser,
    plan_label,
    team_from_args,
)
from src.app.compute.facts_events import event_rows
from src.app.compute.facts_rows import chain, opp_at_setup, player_rows, round_ctx, round_row, t_entry
from src.app.compute.facts_schema import TABLES, columnize, group_note, place_note
from src.layer2_round.geometry import nav_geometry
from src.layer2_round.tactical_map import load_tactical_map
from src.layer3_reads.indicators.levels import area_groups
from src.layer3_reads.playmatch.formation import area_names
from src.report.playmatch_page import round_labels

VERSION = 4                    # v4: each team's first death area, opening_area, opener (v3: post-pistol, entrances)
POSITIONS = ("px", "opx")      # the events' radar spots: arrays beside the table's columns (facts_events.py)
NO_EXTRA = {"formation": None, "family": None, "setup_t": None, "tempo": None, "fast": None, "hit_t": None,
            "opp_tempo": None, "opp_hit_t": None} | facts_results.round_cols("", {}, {}, {}, {})


def _result(folder: Path, kind: str, side: str) -> dict | None:
    path = folder / f"{kind}_{side}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _type_names(res: dict) -> list[str]:
    """Each setup type as the Formations tab names it: its example round's setup in words, "(like <round>)" added
    when two types read alike."""
    names = economy_plays.setup_names(res)
    medoids = [res["plays"][x["medoid"]]["key"] for x in res["types"][economy_plays.setting(res)]]
    labels = round_labels([p["key"] for p in res["plays"]] + list(res.get("field_rounds") or {}))   # the tab's keys
    return [f"{n} (like {labels[k]})" if names.count(n) > 1 else n for n, k in zip(names, medoids)]


def formation_extra(res: dict | None, side: str) -> dict[str, dict]:
    """round key -> formation, family and setup moment of the team's round (none without the result)."""
    if not res:
        return {}
    plays, names = economy_plays.plays_of(res), _type_names(res)
    setup_t = {p["key"]: p.get("setup_t") for p in res["plays"]}
    return {k: {"formation": names[p["setup"]] if p["setup"] is not None else None,
                "family": plan_label(p["family"], side) if p["family"] else None,
                "setup_t": None if setup_t.get(k) is None else round(float(setup_t[k]), 2)}
            for k, p in plays.items() if p["team"]}


def card_spots(res: dict | None) -> dict[tuple[str, str], tuple[str | None, str | None]]:
    """(round key, steamid) -> (his spot's area, his T role: entry / lurk / None) from the result's player cards."""
    out = {}
    for c in ((res or {}).get("cards") or {}).get("cards", []):
        for x in c.get("rounds", []):
            role = "entry" if x.get("entry") else "lurk" if x.get("lurk") else None
            out[(x["key"], str(c["id"]))] = (x.get("area"), role)
    return out


def map_extras(mr: MapRounds, folder: Path, groups: dict[str, str]) -> tuple[dict[tuple[str, str], dict], dict]:
    """((round key, side) -> the rounds table's result columns, (round key, steamid) -> (spot, role)) for one map;
    `groups`: its levels.area_groups."""
    extra: dict[tuple[str, str], dict] = {}
    cards: dict = {}
    spawn = nav_geometry(load_tactical_map(mr.map_name)).zones.spawn_t
    forms = {s: _result(folder, "formation", s) for s in ("T", "CT")}
    plans = {s: _result(folder, "plan_changes", s) for s in ("T", "CT")}
    for side, rounds in (("T", mr.t), ("CT", mr.ct)):
        res, opp = forms[side], "CT" if side == "T" else "T"
        form = formation_extra(res, side)
        cards |= card_spots(res)
        us, them = facts_results.setups(res, False, groups), facts_results.setups(forms[opp], True, groups)
        mine, theirs = facts_results.plan_marks(plans[side], False), facts_results.plan_marks(plans[opp], True)
        for tr in rounds:
            x = NO_EXTRA | form.get(tr.key, {}) | facts_results.round_cols(tr.key, us, them, mine, theirs)
            p = pace.t_row(mr, tr, spawn)          # the round's T lane: ours on T, the opponents' on CT
            hit = None if p["hit"] is None else round(float(p["hit"]), 2)
            if side == "T":
                x |= {"tempo": p["tempo"], "fast": p["tempo"] == "fast", "hit_t": hit}
            else:
                x |= {"opp_tempo": p["tempo"], "opp_hit_t": hit}
            extra[(tr.key, side)] = x
    return extra, cards


def build(team: TeamRounds, results: Path, info: dict[str, dict]) -> dict:
    """The facts store of the team's rounds (module doc); `info`: demo stem -> {opponent, event, date}."""
    rows: dict[str, list[dict]] = {t: [] for t in TABLES}
    index: dict[str, dict] = {}
    opponents: dict[str, str | None] = {}
    places: dict[str, dict[str, tuple[str | None, str | None]]] = {}
    groups: dict[str, dict[str, str]] = {}
    for map_full, mr in team.maps.items():
        mk = map_key(map_full)
        tmap = load_tactical_map(map_full)
        geo = nav_geometry(tmap)
        areas = area_names(tmap)
        places[mk] = {reg: (areas.get(reg), tmap.group_of(reg)) for reg in tmap.index}
        groups[mk] = area_groups(map_full)
        extra, cards = map_extras(mr, results / mk, groups[mk])
        for path in mr.paths:
            d = facts_demo.load(path, set(team.roster))
            meta = info.get(path.stem, {}) | ({} if info.get(path.stem, {}).get("opponent")
                                              else {"opponent": mr.opponents.get(path.stem)})
            opponents[path.stem] = meta["opponent"]
            mine = sorted([(tr, "T") for tr in mr.t if demo_of(tr.key) == path.stem]
                          + [(tr, "CT") for tr in mr.ct if demo_of(tr.key) == path.stem],
                          key=lambda x: int(x[0].key.rsplit(":", 1)[1]))
            for tr, side in mine:
                r = round_ctx(d, tr, side)
                x = extra.get((r.key, side), NO_EXTRA)
                x = x | opp_at_setup(d, r, x["setup_t"], groups[mk])
                r.hit_t = x["hit_t"] if side == "T" else x["opp_hit_t"]
                r.entry = t_entry(tr, geo)
                rows["rounds"].append(round_row(d, r, meta, x, mk))
                rows["players"] += player_rows(d, r, set(team.roster), cards, mk)
                rows["events"] += event_rows(d, r, mk)
                index[r.key] = {"match": d.stem, "round": r.n, "map": mk}
            print(f"[facts] {path.stem}: {len(mine)} rounds", flush=True)
    chain(rows["rounds"])
    for k, label in round_labels(list(index), opponents).items():      # the app's round names ("vs MOUZ m1 R7"), as api/rounds.py
        index[k]["label"] = label
    out = {"version": VERSION, "team": team.name, "built": datetime.now().isoformat(timespec="seconds"),
           "maps": sorted({map_key(m) for m in team.maps}), "tables": {}, "schema": {}, "rounds_index": index}
    notes = place_note(places) | group_note(groups)
    spots = {k: [e.pop(k) for e in rows["events"]] for k in POSITIONS}
    for t in TABLES:
        out["tables"][t], out["schema"][t] = columnize(t, rows[t], notes)
    out["tables"]["events"].update(spots)
    return out


def demo_info(team_json: Path | None) -> dict[str, dict]:
    if team_json is None:
        return {}
    tj = json.loads(team_json.read_text(encoding="utf-8"))
    return {Path(d["file"]).stem: {k: d.get(k) for k in ("opponent", "event", "date")} for d in tj.get("demos", [])}


def write(path: Path, res: dict) -> None:
    """Write the store through a temporary file in the same folder, then replace: readers never see half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(res, fh, separators=(",", ":"), allow_nan=False)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    args = parser("python -m src.app.compute.facts", __doc__).parse_args(argv)
    team = team_from_args(args)
    res = build(team, args.out, demo_info(args.team))
    path = args.out / "general" / "facts.json"
    write(path, res)
    print(f"[facts] -> {path} ({path.stat().st_size / 1e6:.1f} MB)")
    print("  " + ", ".join(f"{t} {res['tables'][t]['n']} rows" for t in TABLES))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
