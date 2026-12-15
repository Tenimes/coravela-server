r"""Build the coach viewer for one team on one map: a folder that opens in a browser from disk.

    python -m src.viewer data/*.dem --roster roster.txt [--tells tells.json] [--plays playmatch_T.json playmatch_CT.json]
        [--highlights hl.json ...] --out output/viewer_fut

The folder: `index.html` (the viewer), `data/manifest.js` (the team, the matches, every round's summary, a coarse
track of every round for the overlays, the plays and the reads) and `data/r/<round id>.js` (one round in full, loaded
when opened). Scripts, not JSON, so it works from file:// without a server. `--plays`: play matching's results
(src/layer3_reads/playmatch, one per side); their plays at the page's cut, numbered as the review page numbers them
(spans.numbered), become the Matched play filter and the shading on a round's seek bar. `--highlights`: what signs,
pushes and plan changes point at in their rounds (src/report/highlights.py, whose docstring is the format: a highlights
file, or an indicators_<side>.json / ct_pushes.json / plan_changes_<side>.json read the same way), drawn in Round mode with
the J toggle (Layers: Highlights) and listed in the round panel with jumps and Focus.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from src import config
from src.clock import clock
from src.data.control import demo_control
from src.data.subregions import load_subregion_map
from src.layer1_states.engine import compute_macrostates
from src.layer2_round.fog import demo_fog
from src.layer2_round.tactical_map import load_tactical_map
from src.layer3_reads.playmatch.spans import numbered
from src.layer3_reads.tells.wording import read_sentence
from src.pipeline import coord_transform, load_demo_bundle
from src.replay.builder import (fog_layers, icon_map, kill_icons, radar_data_uri, region_shapes, round_control,
                                weapon_icons)
from src.report import highlights as hl_items
from src.report.scouting import build_payload
from src.viewer.loadout import round_loadouts, with_throws
from src.viewer.pack import POS_SCALE, coarse_track, pack_round, weapons
from src.viewer.page import render


def _gone(u: dict) -> float:
    """When a grenade's effect ends: its expiry event, else the game's lifetime for its kind."""
    end = u.get("t_end")
    return float(end) if end is not None and end == end else float(u["t"]) + config.GAME_LIFE_SEC.get(u["type"], 0.0)


def _phases(row: dict | None, plant: float | None, end: float, contact: float | None) -> list[dict]:
    """The round story as timeline segments (label, start): the default, control steps, the commit, the plant."""
    from_spawn = row is not None and row.get("commit_t") is not None and row["commit_t"] < config.VIEWER_DEFAULT_MIN_SEC
    marks = [] if from_spawn or row is None else [("Default", 0.0)]   # no default from spawn, nor on CT rounds (no reading)
    if row:
        for ph in row.get("phases", []):
            marks.append((f"{ph['area']} control", ph["t"]))
        attempts = row.get("attempts") or []
        pr = row.get("prior")
        if pr and pr["site"] != row.get("hit") and pr["t"] <= end:
            # the other site worked first (a fake's first half): shown with what was done there
            marks.append((f"{pr['site']} first ({pr['grade']})", pr["t"]))
        if row.get("commit_t") is not None and (plant is None or row["commit_t"] <= plant):
            spawn = " from spawn" if row["commit_t"] < config.VIEWER_DEFAULT_MIN_SEC else ""
            marks.append((f"Commit {row.get('hit') or row.get('site') or ''}{spawn}".strip(), row["commit_t"]))
        last = row.get("hit")
        for a in attempts:                       # every hit, the other site's and re-hits too (a fake shows as two)
            if a["primary"] and not a["again"]:
                last = a["site"]
                continue
            t = a["t"]
            if plant is not None and abs(t - plant) <= config.VIEWER_PLANT_HIT_SEC:
                if a["site"] == last:            # the plant itself, read as one more hit: the plant mark says it
                    continue
                t = min(a.get("start", t), plant - 0.01)   # the hit that ends in the plant: from when it started
            marks.append((f"{'Re-hit' if a['again'] else 'Hit'} {a['site']}", t))
            last = a["site"]
    elif contact is not None:
        marks.append(("Contact", contact))
    if plant is not None:
        marks.append(("Post-plant", plant))
    marks = sorted((m for m in marks if m[1] <= end), key=lambda m: m[1])
    return [{"label": label, "t": round(float(t), 2)} for label, t in marks]


def _round_summary(bundle, rnd: int, rmv, meta, roster: set[str], row: dict | None, transform: tuple, site_of) -> dict:
    """What the round list, the filters and the overlays need, without opening the round."""
    mine = rmv[rmv["steamid"].astype(str).isin(roster)]
    side = str(mine["side"].mode().iat[0]) if len(mine) else None
    end = float(rmv["second_in_round"].max())
    plant = next((c for c in bundle.c4 if c.get("round") == rnd and c.get("type") == "planted"), None)
    kills = sorted((k for k in bundle.kills if k.get("round") == rnd), key=lambda k: k["t"])
    # first contact: gunfire or a kill; a grenade chip in mid at 8 s is not a fight (it was, in 76% of rounds)
    hurt = [h["t"] for h in bundle.events.get("hurt", []) if h.get("round") == rnd and h.get("enemy")
            and h.get("weapon") not in config.GAME_GRENADE_DAMAGE]
    contact = min([k["t"] for k in kills] + hurt) if (kills or hurt) else None
    return {"id": None, "demo": None, "round": rnd + 1, "side": side, "won": str(meta["winner_side"]) == side if side else None,
            "buy": {"T": str(meta.get("round_type_T", "")), "CT": str(meta.get("round_type_CT", ""))},
            "equip": {"T": int(meta.get("equip_T", 0) or 0), "CT": int(meta.get("equip_CT", 0) or 0)},
            "money": {"T": int(meta.get("money_T", 0) or 0), "CT": int(meta.get("money_CT", 0) or 0)},     # left after the buy
            "end": round(end, 2), "plant": None if plant is None else {"t": round(float(plant["t0"]), 2),
                                                                       "site": site_of(plant.get("world"))},
            "contact": None if contact is None else round(float(contact), 2),
            "kills": [[round(float(k["t"]), 2), k["attacker"], k["victim"]] for k in kills],
            "play": row.get("strat_name") if row else None,
            "phases": _phases(row, None if plant is None else float(plant["t0"]), end, contact),
            # every grenade where and when it went off: the utility view and the overlays' landing marks
            "nades": [[u["type"], round(float(u["t"]), 2), round(float(u["x"]), 1), round(float(u["y"]), 1), u.get("side"),
                       str(u.get("thrower")), round(float(_gone(u)), 2),
                       None if u.get("x0") is None else round(float(u["x0"]), 1), None if u.get("y0") is None else round(float(u["y0"]), 1)]
                      for u in bundle.utils if u.get("round") == rnd and u.get("x") is not None],
            "coarse": coarse_track(rmv, transform, end, config.VIEWER_COARSE_HZ)}


def _site_finder(map_name: str):
    """world position -> "A" / "B" / None, by the region editor's groups (the plant's site; never the game's bomb-zone
    id, whose numbering differs between maps)."""
    sr, tmap = load_subregion_map(map_name), load_tactical_map(map_name)

    def site(world) -> str | None:
        if not world:
            return None
        z = np.array([world[2]]) if len(world) > 2 else None
        region = str(sr.find_subregions_vectorized(np.array([world[0]]), np.array([world[1]]), z)[0])
        g = tmap.group_of(region) if region in tmap.index else None
        return g if g in ("A", "B") else None
    return site


def _demo_entry(bundle, payload_maps: dict, roster: set[str], names: dict[str, str]) -> dict:
    stem = bundle.demo_path.stem
    score = payload_maps.get(stem, {})
    players = sorted({str(s) for s in bundle.mv["steamid"].astype(str).unique()} & roster)
    return {"stem": stem, "won": score.get("won"), "lost": score.get("lost"),
            "roster": [names.get(p, p) for p in players]}


def build(demos: list[Path], roster: set[str], out: Path, tells: dict | None = None,
          plays: list[dict] | None = None, highlights: dict[str, list[dict]] | None = None) -> dict:
    """Write the viewer folder; returns the manifest. `plays`: play matching's results (--plays); `highlights`:
    round key -> items (--highlights, highlights.read)."""
    bundles = []
    for n, d in enumerate(demos, 1):
        print(f"[viewer] loading demo {n}/{len(demos)}: {d.stem}", flush=True)
        bundles.append(load_demo_bundle(d))
    maps = {b.map_name for b in bundles}
    if len(maps) != 1:
        raise SystemExit(f"demos are on different maps: {sorted(maps)}")
    map_name = maps.pop()
    transform = coord_transform(map_name)
    print(f"[viewer] reading the team across {len(bundles)} demos (layer 3)", flush=True)
    page = build_payload(bundles, map_name, roster, halves=False)
    rows = {r["key"]: r for r in (page or {}).get("rounds", [])}
    (out / "data" / "r").mkdir(parents=True, exist_ok=True)
    sr = load_subregion_map(map_name)
    site_of = _site_finder(map_name)
    manifest = {"team": (page or {}).get("team", {}), "map": map_name, "pos_scale": POS_SCALE, "scale": abs(transform[1]),
                "control_labels": config.CONTROL_LABELS, "control_colors": config.CONTROL_COLORS,
                "bomb_time": config.GAME_BOMB_SEC,
                # weapon name (as the demo writes it) -> kind, so the roster can tell a primary from a pistol
                "wkind": {w: config.WEAPON_KIND.get(short) for w, short in config.WEAPON_SHORT.items()},
                "wshort": config.WEAPON_SHORT,
                "kind": config.WEAPON_KIND,                    # short name (the team lists' items) -> kind
                # CS2's own icons (config.ICONS_DIR), as the replay draws them; without a file the page writes the name
                "icons": {"wep": weapon_icons(list(config.WEAPON_ICON_FILE)), "gear": icon_map(config.GEAR_ICON_FILE),
                          "util": icon_map(config.UTIL_ICON_FILE),
                          "kill": kill_icons([k for b in bundles for k in b.kills])},
                "view": {"read_min_n": config.VIEWER_READ_MIN_N, "read_lift": config.VIEWER_READ_LIFT,
                         "spot_share": config.VIEWER_SPOT_SHARE, "lineups_drawn": config.VIEWER_LINEUPS_DRAWN,
                         "play_min_n": config.VIEWER_PLAY_MIN_N, "where_min_share": config.VIEWER_WHERE_MIN_SHARE},
                "regions": region_shapes(sr, *transform), "states": config.STATE_LIST,
                "state_colors": config.STATE_COLORS,              # the replay's state chip colours
                "micro": config.MICROSTATE_LIST, "round_time": config.GAME_ROUND_TIME_SEC,
                "demos": [], "rounds": [], "plays": [], "reads": []}
    maps_score = {m["demo"]: m for m in (page or {}).get("maps", [])}
    names = {}
    for b in bundles:
        names.update({str(s): str(n) for s, n in zip(b.mv["steamid"].astype(str), b.mv["name"])})
    for d, bundle in enumerate(bundles):
        print(f"[viewer] demo {d + 1}/{len(bundles)} {bundle.demo_path.stem}: states, area control, fog, rounds", flush=True)
        manifest["demos"].append(_demo_entry(bundle, maps_score, roster, names))
        mv, _ = compute_macrostates(bundle)
        wep = weapons(mv)
        ctl = demo_control(bundle)
        fog = demo_fog(bundle)                                # cached per demo, after area control
        kits = with_throws(round_loadouts(bundle.demo_path, mv), bundle.utils)
        meta = bundle.meta.set_index("round")
        for rnd in sorted(int(r) for r in mv["round"].unique() if int(r) in meta.index):
            rid = f"{d}_{rnd + 1}"
            rmv = mv[mv["round"] == rnd]
            summary = _round_summary(bundle, rnd, rmv, meta.loc[rnd], roster, rows.get(f"{bundle.demo_path.stem}:{rnd + 1}"),
                                     transform, site_of)
            summary.update(id=rid, demo=d)
            manifest["rounds"].append(summary)
            full = pack_round(bundle, mv, rnd, transform, wep)
            control = round_control(ctl.get(rnd), sr)
            if control:                                       # the page draws the label runs only
                control = {"t": control["t"], "runs": control["runs"]}
            full.update(id=rid, weapons=wep, kit=kits.get(rnd, {}), control=control, fog=fog_layers(fog.get(rnd), sr))
            (out / "data" / "r" / f"{rid}.js").write_text(
                f"VIEWER.round({json.dumps(rid)},{json.dumps(full, separators=(',', ':'))});\n", encoding="utf-8")
        print(f"[viewer] {bundle.demo_path.stem}: {len(manifest['rounds'])} rounds so far", flush=True)
    by_key = {f"{bundles[r['demo']].demo_path.stem}:{r['round']}": r["id"] for r in manifest["rounds"]}
    manifest["plays"] = [{"name": s["name"], "site": s.get("site"), "kind": s.get("kind"), "n": s["n"],
                          "rounds": [by_key[k] for k in s.get("keys", []) if k in by_key]}
                         for s in (page or {}).get("strats", [])]
    manifest["reads"] = _reads(tells, by_key)
    manifest["pm"] = matched_plays(plays or [], by_key)
    manifest["hl"] = round_highlights(highlights, by_key)
    manifest["hl_cfg"] = hl_items.page_config(viewer=True)
    manifest["cards"] = _cards((page or {}).get("players", []), by_key)   # layer 3's player cards (the report's)
    manifest["ct"] = _ct((page or {}).get("ct"), by_key)
    manifest["definitions"] = _definitions()
    ids = sorted(roster & set(names)) + _standins(bundles, roster)
    manifest["team_ids"] = ids
    manifest["team_players"] = [{"steamid": i, "name": names[i]} for i in ids]
    (out / "data" / "manifest.js").write_text("VIEWER.manifest(" + json.dumps(manifest, separators=(",", ":")) + ");\n",
                                              encoding="utf-8")
    (out / "index.html").write_text(render(map_name, radar_data_uri(map_name)), encoding="utf-8")
    return manifest


def _cards(cards: list[dict], by_key: dict[str, str]) -> list[dict]:
    """The report's player cards with the round keys of his tendencies and clutches as the viewer's round ids (a
    clutch keeps its start, where the viewer opens it)."""
    out = []
    for c in cards:
        tend = [{**{k: v for k, v in x.items() if k != "keys"}, "rounds": [by_key[k] for k in x["keys"] if k in by_key]}
                for x in c.get("tendencies", [])]
        clutch = c.get("clutch")
        if clutch:
            clutch = {**clutch, "list": [{**{k: v for k, v in x.items() if k != "key"}, "id": by_key[x["key"]]}
                                         for x in clutch["list"] if x["key"] in by_key]}
        out.append({**c, "tendencies": tend, "clutch": clutch})
    return out


def _ct(ct: dict | None, by_key: dict[str, str]) -> dict | None:
    """Layer 3's read of their CT side (ct_scout), with its round keys turned into the viewer's round ids."""
    if not ct:
        return None
    ids = lambda keys: [[by_key[k], round(float(t), 2)] for k, t in keys if k in by_key]  # noqa: E731
    players = [{**{k: v for k, v in p.items() if k != "forward_at_keys"}, "forward_rounds": ids(p.get("forward_at_keys", []))}
               for p in ct.get("players", [])]
    triggers = [{**{k: v for k, v in x.items() if k != "keys"}, "rounds": ids(x.get("keys", []))} for x in ct.get("triggers", [])]
    return {**ct, "players": players, "triggers": triggers}


def _definitions() -> list[list[str]]:
    """What each label on the page means, in the engine's own numbers (config), so the words never drift from it."""
    c = config
    return [
        ["Fast", f"the main hit on the site within {c.TACTICS_STRAT_FAST_HIT_SEC:g} s of freeze end (by {clock(c.TACTICS_STRAT_FAST_HIT_SEC)})."],
        ["Default", f"the main hit between {clock(c.TACTICS_STRAT_FAST_HIT_SEC)} and {clock(c.TACTICS_STRAT_LATE_HIT_SEC)}."],
        ["Late", f"the main hit after {clock(c.TACTICS_STRAT_LATE_HIT_SEC)}."],
        ["Dry rush", f"the commit detector called it a rush (fast and together), or a fast hit with at most "
                     f"{c.TACTICS_STRAT_RUSH_MAX_EXEC} execute grenades and no known set: grenades thrown on the way can still be many."],
        ["X after Y first", "the other site was worked first (a hit, grenades or a fight there), then this one. "
                            "Players only standing there do not count. A swing after the main hit is not named so: "
                            "the round story shows it as a second hit."],
        ["Route (Ramp, Main, Cave...)", "the lane most of them came in through at the hit."],
        ["Commit", "when the group went for the site in the main attempt; 'from spawn' when that was from the start."],
        ["Hit / Re-hit", "bodies on the site (or the plant); a re-hit is the same site again within "
                         f"{c.TACTICS_HIT_REFORM_SEC:g} s."],
        ["First contact", "the first gunfire or kill between the teams (grenade damage does not count)."],
        ["Lurk", f"a T at least {c.TACTICS_LURK_SEP_NAV_U:g} units of walking from the pack and the other loners for "
                 f"{c.TACTICS_LURK_MIN_SEC:g} s in total while {c.TACTICS_LURK_MIN_ALIVE}+ Ts are alive (at most "
                 f"{c.TACTICS_LURK_MAX} per round)."],
        ["Entry", f"the first T onto the site, or into the first door duel within {c.TACTICS_ENTRY_PAD_SEC:g} s of it."],
        ["Anchor (CT)", f"a CT placed in one area in {round(100 * c.TACTICS_CTSCOUT_ANCHOR_SHARE)}% or more of his rounds."],
        ["Forward (CT)", f"a CT alive on the T side of the map before {clock(c.TACTICS_CTSCOUT_FORWARD_SEC)} "
                         "(past the T-side entrances; mid counts as forward only beyond them)."],
        ["Cue lift", "how much more often the read's answer happens after the cue than in their rounds overall."],
        ["Kit", f"read {c.VIEWER_LOADOUT_SEC:g} s after freeze end, topped up with the grenades he threw that round."],
    ]


def _standins(bundles: list, roster: set[str]) -> list[str]:
    """Players outside the roster who played VIEWER_STANDIN_ROUNDS+ rounds on the roster's side (a stand-in)."""
    count: dict[str, int] = {}
    for b in bundles:
        rows = b.mv.drop_duplicates(["round", "steamid"]).assign(steamid=lambda d: d["steamid"].astype(str))
        ours = rows[rows["steamid"].isin(roster)].groupby("round")["side"].agg(lambda s: s.mode().iat[0])
        side = rows["round"].map(ours)
        for sid in rows.loc[(rows["side"] == side) & ~rows["steamid"].isin(roster), "steamid"]:
            count[sid] = count.get(sid, 0) + 1
    return sorted(s for s, n in count.items() if n >= config.VIEWER_STANDIN_ROUNDS)


def _reads(tells: dict | None, by_key: dict[str, str]) -> list[dict]:
    """The tell engine's reads with their rounds and the cue's time in each (the overlay aligns on it)."""
    out = []
    for x in (tells or {}).get("reads", []):
        rounds = [{"id": by_key[r["round"]], "t": r["t"], "answer": r["answer"]} for r in x["rounds"] if r["round"] in by_key]
        out.append({"sentence": read_sentence(x), "family": x["family"], "variant": x["variant"], "answer": x["answer"],
                    "k": x["k"], "n": x["n"], "planted": x.get("planted"), "shrunk": x.get("shrunk"), "base": x.get("base"), "delay": x.get("delay"), "counts": x.get("counts", {}),
                    "field": {k: (x.get("field") or {}).get(k) for k in ("k", "n", "planted", "differs", "counts")}, "rounds": rounds})
    return out


def matched_plays(results: list[dict], by_key: dict[str, str]) -> list[dict]:
    """Play matching's plays at each result's page cut, numbered as its review page numbers them: [{"side", "n",
    "phase", "label", "occ": [[round id, t0, t1], ...]}]; a round the viewer has not is dropped, a play left with
    none too."""
    out = []
    for res in results:
        for play in numbered(res):
            occ = [[by_key[o["key"]], o["t0"], o["t1"]] for o in play["occ"] if o["key"] in by_key]
            if occ:
                out.append({"side": play["side"], "n": play["number"], "phase": play["phase"], "label": play["label"],
                            "occ": occ})
    return out


def round_highlights(highlights: dict[str, list[dict]] | None, by_key: dict[str, str]) -> dict[str, list[dict]]:
    """--highlights by the viewer's round ids (round key -> items, highlights.read); a round it has not is dropped."""
    return {by_key[k]: v for k, v in (highlights or {}).items() if k in by_key and v}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True)
    ap.add_argument("--tells", type=Path)
    ap.add_argument("--plays", type=Path, nargs="+", default=[], metavar="PLAYMATCH_JSON",
                    help="play matching's playmatch_<side>.json (one per side): the Matched play filter")
    ap.add_argument("--highlights", type=Path, nargs="+", default=[], metavar="JSON",
                    help="highlights (python -m src.report.highlights), or an indicators / CT pushes / plan changes "
                         "result: drawn in Round mode (J)")
    ap.add_argument("--out", type=Path, default=config.OUTPUT_DIR / "viewer")
    args = ap.parse_args()
    roster = {s.strip() for s in args.roster.read_text().replace("\n", ",").split(",") if s.strip()}
    tells = json.loads(args.tells.read_text(encoding="utf-8")) if args.tells else None
    plays = [json.loads(p.read_text(encoding="utf-8")) for p in args.plays]
    m = build(args.demos, roster, args.out, tells, plays, hl_items.read(args.highlights) if args.highlights else None)
    n, lit = sum(len(v) for v in m["hl"].values()), len(m["hl"])
    shown = f", {n} highlights in {lit} of them" if n else ""
    print(f"[done] {len(m['rounds'])} rounds{shown}: {args.out / 'index.html'}")


if __name__ == "__main__":
    main()
