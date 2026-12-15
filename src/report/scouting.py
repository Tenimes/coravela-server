r"""The team's payload (`build_payload`), read by the coach viewer (src/viewer/build.py). It was the scouting report's;
the report itself (the coach brief and its command line) is in archive/ (archive/README.md).

Built around the team's strats (src/layer3_reads/strats.py): rounds grouped by what the five do (fakes, rushes, the
tempo of the hit and the lane they enter by), each described by who stands where, mid control, lurks, timings,
the execute grenades by thrower and the early tells, with every round behind it one click away. Then the early
grenades (which one is a default, which one calls the site), where they go by buy type, the players, habits
(stated, leaning, the rest folded away), the utility packages (set plays) and every T round. Readings are
leave-one-demo-out with 2+ demos, as in `python -m src.layer3_reads`. The engine's agreement with the hand labels of
this team's rounds is shown per field (the same scoring as `--score`); with none, the page says it is unvalidated.
"""
from __future__ import annotations

import math
import statistics
from collections import Counter
from datetime import date

from src import config
from src.pipeline import coord_transform
from src.replay.builder import radar_pixel
from src.report import match_names
from src.report.gameplan import ct_traits, entry_hold, game_plan, shape, usual_area
from src.layer2_round.demo_rounds import player_names, team_ct_rounds, team_t_rounds
from src.layer2_round.control_story import changes, key_areas
from src.layer2_round.pushes import round_pushes, story as push_story
from src.layer3_reads.control_scout import control_by_key, control_scout
from src.layer3_reads.gaps import gaps
from src.layer3_reads.setups import setups
from src.layer3_reads.ct_setups import ct_setups
from src.layer3_reads.ct_scout import ct_scout
from src.layer3_reads.economy import AFTER, buys, by_wealth, decisions, force_guns, save_after, saves, t_awps
from src.layer3_reads.pressure import after_loss, last_men, next_round, opening, situations, trades
from src.layer2_round.ct_round import read_ct
from src.layer3_reads.deductions import cause, counter, ct_style, dependency, detectable, judge, position_tells, sequence
from src.layer3_reads.playbook import Playbook, analyze_team
from src.layer2_round.geometry import Geometry, nav_geometry
from src.layer3_reads.habits import Habit, ct_habits, team_habits
from src.layer2_round.labels import engine_fields, load_labels
from src.layer2_round.model import ROUND_TYPES
from src.layer3_reads.player_cards import player_profiles
from src.layer3_reads import clutches as clutch_reads, player_habits
from src.layer3_reads import live_prediction, site_prediction
from src.layer3_reads.reactions import BUY_SITUATIONS, Reaction, site_tables, team_reactions
from src.layer3_reads.round_text import ct_text, round_lines, story_lines
from src.layer2_round.set_plays import MID, SetPlay
from src.layer3_reads.strats import (Attempt, Strat, attempt_from_reading, describe, early_grenades, families, group_strats,
                                 scramble, utility)
from src.layer2_round.tactical_map import load_tactical_map
from src.layer2_round.label_score import irr, pairs, references, shares, verdict


def build_payload(bundles: list, map_name: str, roster: set[str], lodo: bool = True, halves: bool = True,
                  cards: bool = True) -> dict | None:
    """Everything the page shows, as plain data (positions in radar pixels, times in seconds since freeze end). With
    enough demos, the plan is also built on each half of them (every other demo) and every line says in how many of the
    two it comes out again: a line one half of the matches does not show rests on a few of them."""
    geo = nav_geometry(load_tactical_map(map_name))
    rounds = [r for b in bundles for r in team_t_rounds(b, roster, geo, tag=b.demo_path.stem)]
    if not rounds:
        return None
    names = player_names(bundles)
    pb = analyze_team(rounds, geo, lodo=lodo)
    ct_rounds = [r for b in bundles for r in team_ct_rounds(b, roster, geo, tag=b.demo_path.stem)]
    zones = geo.tmap.site_zones()
    ct_reads = [read_ct(r, geo, zones) for r in ct_rounds]
    who = lambda p: names.get(p, p)                                     # noqa: E731
    habits = (team_habits(rounds, pb.readings, pb.throws, pb.staples, names, geo.tmap)
              + ct_habits(ct_rounds, ct_reads, who))
    ct = _ct_on_radar(ct_scout(ct_rounds, ct_reads, roster, geo, who), coord_transform(map_name))
    attempts = _attempts(rounds, pb, geo)
    pushes = _push_stories(bundles, {rd.key for rd in pb.readings}) if halves else None   # page decoration only (below)
    page = payload(rounds, pb, habits, names, roster, map_name, geo, pushes) | {
        "ct": ct, "economy": {"T": buys(rounds, "T"), "CT": buys(ct_rounds, "CT"), "money": _money(rounds, ct_rounds, who)},
        "t_awp": t_awps(rounds, who), "pressure": {"last_men": last_men(rounds, who), "after_loss": after_loss(rounds, ct_rounds, geo),
                                     "situations": situations(rounds, attempts), "opening": opening(rounds, attempts),
                                     "trades": {"T": trades(rounds, "T", who, geo), "CT": trades(ct_rounds, "CT", who, geo)},
                                     # the other teams' T rounds against them: the first screen's comparison
                                     "field": {"trades": trades(ct_rounds, "T", who, geo), "last_men": last_men(ct_rounds, who)},
                                     "next_round": next_round(rounds, who)},
        "control": control_scout(bundles, rounds, ct_rounds, attempts, map_name), "maps": _maps(bundles, roster),
        "gaps": gaps(bundles, rounds, ct_rounds, map_name) if halves else {},
        "setups": _setups(rounds, ct_rounds, geo, names)}
    if cards:       # the player cards' tendencies and clutches (the half-demo plans compare plan lines only)
        reads = _player_reads(bundles, rounds, pb, ct_rounds, ct_reads, geo, roster, names)
        for c in page["players"]:
            c.update(reads[c["player"]])
    page["field"] = _field(rounds, ct_rounds, page, geo.tmap, who)
    for f in page["families"]:
        line = shape(f)
        f["line"] = line[:1].upper() + line[1:] + "."
        f["hold"] = entry_hold(f, config.TACTICS_BRIEF_RULES)
    for p in (page.get("ct") or {}).get("players", []):
        p["usual"], p["traits"] = usual_area(p, config.TACTICS_BRIEF_RULES), ct_traits(p, config.TACTICS_BRIEF_RULES)
    if halves:      # the half-demo plans built below only compare plan lines: no page decoration for them
        _control_stories(page, bundles, map_name, pushes)
        _add_flights(page, pb, bundles)
    tried = _deductions(rounds, ct_rounds, pb, geo, who)
    page["plan"] = game_plan(page, judge(tried))
    page["checked"] = _checked(tried, detectable(rounds, len(tried)))
    if halves and len(bundles) >= config.TACTICS_BRIEF_RULES["halves_demos"]:
        ids = [{x["id"] for x in (build_payload(part, map_name, roster, lodo, halves=False, cards=False) or {}).get("plan", [])}
               for part in (bundles[0::2], bundles[1::2])]
        for x in page["plan"]:
            x["halves"] = sum(x["id"] in s for s in ids)
    return page


def _side_facts(rs: list, defaults: list[dict], tmap) -> dict:
    """The counts the first screen compares, from T rounds (theirs, or their opponents' with them on CT): plants by
    site and what a plant wins, pistols, and the rounds each of their default grenades (kind and landing region) lands
    before the plant. One function for both sides, so the two counts mean the same thing."""
    planted = [r for r in rs if r.plant is not None]
    dry = [r for r in rs if r.plant is None and r.won is not None]
    pistols = [r for r in rs if r.round_type_t == "pistol"]

    def lands(r, kind: str, place: str) -> bool:
        cut = r.plant[0] if r.plant is not None else r.end_t
        return any(g.kind == kind and g.land_t <= cut and tmap.land_region(g) == place for g in r.grenades)
    return {"rounds": len(rs), "planted": len(planted), "plant_won": sum(bool(r.won) for r in planted),
            "A": sum(r.plant[1] == "A" for r in planted), "B": sum(r.plant[1] == "B" for r in planted),
            "dry": len(dry), "dry_won": sum(bool(r.won) for r in dry),
            "pistol": {"n": len(pistols), "planted": sum(r.plant is not None for r in pistols),
                       "won": sum(bool(r.won) for r in pistols)},
            "default": [{"kind": g["kind"], "place": g["place"], "k": sum(lands(r, g["kind"], g["place"]) for r in rs)}
                        for g in defaults]}


def _field(rounds: list, ct_rounds: list, page: dict, tmap, who) -> dict:
    """The field for the first screen: the other teams in the same demos, i.e. their opponents' T rounds (with this
    team on CT), counted the way this team's are. Against them, so a plant's worth there also measures their retakes."""
    defaults = (page.get("default_utility") or [])[:2]
    util = (page.get("ct") or {}).get("utility") or {}
    early = util.get("early", [])

    def ct_lands(kind: str, region: str) -> int:      # the other teams' CTs, against this team's T rounds
        return sum(any(g.kind == kind and g.land_t < config.TACTICS_CTSCOUT_EARLY_UTIL_SEC and tmap.land_region(g) == region
                       for g in r.ct_grenades) for r in rounds)
    return {"them": _side_facts(rounds, defaults, tmap), "others": _side_facts(ct_rounds, defaults, tmap),
            "awp": t_awps(ct_rounds, who), "saves": saves(ct_rounds, "T", who), "guns": force_guns(ct_rounds, "T"),
            "ct_early": [{"kind": x["kind"], "region": x["region"], "k": ct_lands(x["kind"], x["region"]), "n": len(rounds),
                          "them": x["rounds"], "them_n": util.get("rounds", 0)} for x in early]}


def _setups_met(rs: list[Attempt]) -> dict:
    """A play's lost and won rounds by the CT setup they met (CTs at A-Mid-B once settled): described, not tested."""
    out = {}
    for label, won in (("lost", False), ("won", True)):
        mine = [a for a in rs if a.won is won]
        out[label] = {"n": len(mine), "setups": Counter(a.ct_setup for a in mine if a.ct_setup).most_common(),
                      "keys": [a.key for a in mine]}
    return out


def _setups(rounds: list, ct_rounds: list, geo, names: dict[str, str]) -> dict:
    """Their setups. On T, where their five stand at each of SETUP_TIMES (layer3_reads/setups.py), most rounds first,
    each with who stood where (his most common region and how often) and the rounds. On CT, who holds which area once
    they have taken their spots, per attackers' buy (layer3_reads/ct_setups.py)."""
    out = {"T": []}
    for t in config.SETUP_TIMES:
        found, read = setups(rounds, geo.tmap, "T", t, names)
        out["T"].append({"t": t, "read": read, "setups": [
            {"shape": x.shape, "n": len(x.rounds), "won": x.won, "known": x.known, "keys": x.rounds,
             "players": sorted(({"player": p, "region": c.most_common(1)[0][0], "k": c.most_common(1)[0][1]}
                                for p, c in x.players.items()), key=lambda y: -y["k"])}
            for x in found[: config.SETUP_REPORT_TOP]]})
    out["CT"] = _ct_setups(ct_rounds, geo, names)
    return out


def _ct_setups(ct_rounds: list, geo, names: dict[str, str]) -> dict:
    """Their CT setups per attackers' buy, most rounds first: who holds each area, the exact rounds against what their
    usual areas alone would give, who was the one off and where, each player's exact spots, and the rounds."""
    who = lambda p: names.get(p, p)                                     # noqa: E731
    found, read = ct_setups(ct_rounds, geo)
    shown = {b: [s for s in found if s.buy == b][: config.CT_SETUP_REPORT_TOP] for b in config.CT_SETUP_BUYS}
    return {"read": read, "covered": sum(len(s.rounds) for s in found), "exact": sum(s.exact for s in found),
            "off": config.CT_SETUP_OFF, "min": config.SETUP_MIN_ROUNDS, "buys": {b: list(kinds) for b, kinds in config.CT_SETUP_BUYS.items()},
            "setups": [{"buy": s.buy, "n": len(s.rounds), "exact": s.exact, "expected": s.expected, "settled": s.settled,
                        "won": s.won, "known": s.known, "keys": s.rounds,
                        "areas": {a: sorted(who(p) for p, x in s.core.items() if x == a) for a in ("A", "Mid", "B")},
                        "off": [{"player": who(p), "area": a, "k": k} for (p, a), k in s.off.most_common()],
                        "players": sorted(({"player": who(p), "area": s.core[p], "up": s.up[p],
                                            "spots": [{"region": r, "k": k} for r, k in s.spots.get(p, Counter()).most_common(2)]}
                                           for p in s.core), key=lambda y: ("A", "Mid", "B").index(y["area"]))}
                       for b in config.CT_SETUP_BUYS for s in shown[b]]}


def _maps(bundles: list, roster: set[str]) -> list[dict]:
    """Each match's score from the team's side: rounds won and lost (every round the roster played, both halves)."""
    out = []
    for b in bundles:
        mine = b.mv[b.mv["steamid"].astype(str).isin(roster)].drop_duplicates(["round", "steamid"])
        side = mine.groupby("round")["side"].agg(lambda s: s.mode().iat[0])
        meta = b.meta[~b.meta["knife_round"].astype(bool)].set_index("round")
        played = [(r, sd) for r, sd in side.items() if r in meta.index]
        won = sum(str(meta.loc[r, "winner_side"]) == sd for r, sd in played)
        out.append({"demo": b.demo_path.stem, "won": int(won), "lost": len(played) - int(won)})
    return out


def _push_stories(bundles: list, keys: set[str]) -> dict[str, list[dict]]:
    """'demo stem:round' -> the round's pushes as layer 2 tells them (pushes.story), for the rounds `keys` (the read
    ones: their two lines and the page)."""
    by_stem = {b.demo_path.stem: b for b in bundles}
    return {key: push_story(round_pushes(by_stem[key.rsplit(":", 1)[0]], rc))
            for key, rc in control_by_key(bundles).items() if key in keys}


def _control_stories(page: dict, bundles: list, map_name: str, pushes: dict[str, list[dict]]) -> None:
    """Each round's control story (control.changes over the key areas) and its pushes (layer 2's pushes.story) for
    the round's reading on the page."""
    by_stem = {b.demo_path.stem: b for b in bundles}
    ctl, areas = control_by_key(bundles), key_areas(map_name)
    for r in page.get("rounds", []):
        rc, bundle = ctl.get(r["key"]), by_stem[r["key"].rsplit(":", 1)[0]]
        r["control"] = changes(bundle, rc, areas) if rc is not None else []
        r["pushes"] = pushes.get(r["key"], [])


def _add_flights(page: dict, pb: Playbook, bundles: list) -> None:
    """Every lineup drawn on a map gets `path`: the real flight of its most typical throw (None when no throw of it
    was tracked), so the page animates the grenade along it. The groups' `members` are only for this choice."""
    flights = {}
    for b in bundles:
        for u in b.utils:
            if u.get("x") is not None and u.get("t0") is not None:
                # the round key of team_t_rounds (tag = demo stem); the throw time as demo_rounds._grenade reads it
                when = round(float((u.get("throw") or {}).get("t", u["t"])), 3)
                flights[(f"{b.demo_path.stem}:{int(u['round']) + 1}", u["type"], when)] = u
    by_token: dict[str, list] = {}
    for key, throws in pb.throws.items():
        for th in throws:
            by_token.setdefault(th.token, []).append((key, th.throw_t))
    for p in page["players"]:
        for u in p["lineups"]:
            u["path"] = _typical_flight(flights, u, by_token.get(u["id"], []))
    ct = (page.get("ct") or {}).get("utility") or {}
    groups = (page["default_utility"] + [g for c in page["strats"] + page["families"] for g in c["utility"]["groups"]]
              + ct.get("early", []) + [g for r in ct.get("retake", []) for g in r["nades"]])
    for g in groups:
        g["path"] = _typical_flight(flights, g, g.pop("members", []))


def _typical_flight(flights: dict, lineup: dict, members: list) -> list[list[float]] | None:
    """The flight of the member throw whose throw and landing spots (radar pixels) lie nearest the lineup's drawn
    ones, as [seconds since the throw, x, y] from the throw to the detonation (the replay's flight points)."""
    if not lineup.get("throw") or not lineup.get("land"):
        return None
    found = [u for u in (flights.get((key, lineup["kind"], round(float(t), 3))) for key, t in members) if u is not None]
    if not found:
        return None
    (tx, ty), (lx, ly) = lineup["throw"], lineup["land"]
    u = min(found, key=lambda u: math.hypot(u["x"] - lx, u["y"] - ly) + math.hypot(u["x0"] - tx, u["y0"] - ty))
    pts = [{"t": u["t0"], "x": u["x0"], "y": u["y0"]}, *(u.get("bounces") or []), {"t": u["t"], "x": u["x"], "y": u["y"]}]
    return [[round(p["t"] - u["t0"], 2), round(p["x"], 1), round(p["y"], 1)] for p in pts]


def _attempts(rounds: list, pb: Playbook, geo: Geometry) -> list:
    by_key = {r.key: r for r in rounds}
    return [attempt_from_reading(rd, by_key[rd.key].round_type_t, geo.tmap, by_key[rd.key]) for rd in pb.readings]


def _deductions(rounds: list, ct_rounds: list, pb: Playbook, geo, who) -> list:
    """Every tested deduction tried (layer3_reads/deductions.py): dependency on both sides, the causes of each play's wins,
    their CT players' styles."""
    attempts = _attempts(rounds, pb, geo)
    strats, _ = group_strats(attempts)
    plays = [(name, [a for s in mine for a in s.rounds]) for name, mine in families(strats)]
    return (dependency(rounds, "T", who) + dependency(ct_rounds, "CT", who) + cause(plays)
            + ct_style(ct_rounds, geo, who) + sequence(attempts) + position_tells(rounds, pb.readings, who) + counter(plays))


SAVE_LABEL = {kind: label for kind, won, label in AFTER if not won}     # the buys() row a save trigger belongs to


def _money(rounds: list, ct_rounds: list, who) -> dict:
    """Per side: the lost buy they save after (a tested line or None) and what follows any lost eco, the buy by what they
    had, and who saves when a round is lost (economy.py)."""
    out = {}
    for side, rs in (("T", rounds), ("CT", ct_rounds)):
        d, after_eco = save_after(rs, side)
        out[side] = {"wealth": by_wealth(rs, side), "saves": saves(rs, side, who), "after_eco": after_eco, "guns": force_guns(rs, side),
                     "decisions": decisions(rs, side),
                     "save": None if d is None else {"after": d.subject, "label": SAVE_LABEL[d.subject], "k1": d.k1, "n1": d.n1, "k0": d.k0, "n0": d.n0,
                                                     "level": d.level, "keys": d.keys}}
    return out


def _checked(tried: list, gaps: tuple[float, float]) -> dict:
    """What the tested deductions looked at, and how big a difference these rounds can show, so a silent plan says
    whether it found nothing or could not have."""
    return {"tried": len(tried), "templates": sorted({d.template for d in tried}),
            "q": config.TACTICS_DEDUCE_Q,
            "gap": round(gaps[0], 2), "gap_more": round(gaps[1], 2), "more": config.TACTICS_DEDUCE_POWER_MORE}


def _ct_on_radar(ct: dict, transform) -> dict:
    """The CT section's game-unit positions in radar pixels (players' usual spots, grenade throw and land points)."""
    for p in ct.get("players", []):
        p["xy"] = radar_pixel(transform, *p["xy"]) if p.get("xy") else None
    for x in ct.get("utility", {}).get("early", []):
        x["throw"], x["land"] = radar_pixel(transform, *x.pop("throw_xy")), radar_pixel(transform, *x.pop("land_xy"))
    return ct


def payload(rounds: list, pb: Playbook, habits: list[Habit], names: dict[str, str], roster: set[str], map_name: str,
            geo, pushes: dict[str, list[dict]] | None = None) -> dict:
    """The page's data from the team's rounds, playbook and habits (build_payload loads them from demos); `pushes`:
    each round's push story by round key, for its lines (None: lines without pushes)."""
    transform = coord_transform(map_name)

    def who(p: str | None) -> str:
        return names.get(p, p) if p else "unknown"

    types = {r.key: r.round_type_t for r in rounds}
    demos = sorted({r.key.rsplit(":", 1)[0] for r in rounds})     # only the demos this roster played in
    players = sorted(who(p) for p in roster)
    like = _fold_matches(pb)
    by_key = {r.key: r for r in rounds}
    attempts = [attempt_from_reading(rd, types.get(rd.key, "full"), geo.tmap, by_key.get(rd.key)) for rd in pb.readings]
    strats, one_offs = group_strats(attempts)
    strat_of = {a.key: s for s in strats for a in s.rounds}
    return {
        "team": {"players": players, "standins": _standins(rounds, roster, who), "short": _team_name(demos, map_name) or ", ".join(players), "map": map_name,
                 "lineups": _lineups(rounds, who, _team_name(demos, map_name)),
                 "demos": demos, "rounds": len(pb.readings), "lodo": pb.lodo, "generated": date.today().isoformat()},
        "validation": _validation(pb),
        "strats": [_strat_card(s, attempts, transform, who) for s in strats],
        "families": [{"name": name, "site": mine[0].site, "strats": [s.id for s in mine],
                      "met": _setups_met([a for s in mine for a in s.rounds]),
                      **_card([a for s in mine for a in s.rounds], attempts, transform, who)}
                     for name, mine in families(strats)],
        "one_offs": [_attempt_row(a) for a in one_offs],
        "default_utility": _default_utility([a for a in attempts if a.site], transform, who),
        "early": [{**g, "thrower": who(g["thrower"]) if g["thrower"] else None} for g in early_grenades(attempts)],
        "reactions": [_reaction(r) for r in team_reactions([by_key[rd.key] for rd in pb.readings], pb.readings,
                                                           attempts, geo.tmap, names)],
        "site_tables": site_tables(rounds, attempts),
        "predict": site_prediction.score(site_prediction.known(rounds, attempts)),
        "live": live_prediction.score(live_prediction.snapshots(rounds, attempts, geo.tmap), geo.tmap),
        "sites": _site_table(pb, types),
        "sets": [_set_card(sp, pb, transform, who, types, like) for sp in pb.sets if sp.site != MID],
        "controls": [_control_card(sp, pb, transform, who) for sp in pb.sets if sp.site == MID],
        "staples": {"decided": pb.staples_decided,
                    "lineups": [_lineup(pb.tokens[t], transform, None, pb.tokens[t].rounds, len(pb.readings))
                                for t in sorted(pb.staples) if t in pb.tokens]},
        "players": _player_cards(rounds, pb, roster, who, transform),
        "habits": [_habit(h) for h in habits],
        "rounds": _round_rows(pb, names, types, like, strat_of, pushes),
        "bar": {"q": config.TACTICS_HABIT_FDR_Q, "lean_p": config.TACTICS_HABIT_LEAN_P,
                "level": 1 - 2 * config.TACTICS_HABIT_FDR_Q, "lift": config.TACTICS_HABIT_MIN_LIFT,
                "rounds": config.TACTICS_HABIT_MIN_ROUNDS,
                "demos": config.TACTICS_HABIT_MIN_DEMOS, "valid_n": config.TACTICS_VALID_MIN_N},
        "round_time": config.GAME_ROUND_TIME_SEC,
        "strat_rules": {"util_draw": config.TACTICS_UTIL_DRAW, "util_show": config.TACTICS_UTIL_SHOW_SHARE, "fast": config.TACTICS_STRAT_FAST_HIT_SEC, "late": config.TACTICS_STRAT_LATE_HIT_SEC,
                        "min_rounds": config.TACTICS_STRAT_MIN_ROUNDS, "show": config.TACTICS_STRAT_SHOW_SHARE,
                        "tell_min": config.TACTICS_STRAT_SITE_TELL_MIN,
                        "tell_share": config.TACTICS_STRAT_SITE_TELL_SHARE,
                        "scramble_men": config.TACTICS_STRAT_SCRAMBLE_MEN},
        "brief_rules": config.TACTICS_BRIEF_RULES,
        "react_rules": {"q": config.TACTICS_REACT_Q, "lean_q": config.TACTICS_REACT_LEAN_Q,
                        "lift": config.TACTICS_REACT_MIN_LIFT, "min": config.TACTICS_REACT_MIN_ROUNDS},
    }


def _lineup(t, transform, thrower: str | None, used: int, of: int) -> dict:
    """One lineup on the map; `used` of `of` rounds threw it (this set's runs, or every round for staples)."""
    return {"id": t.id, "kind": t.kind, "throw": radar_pixel(transform, *t.throw_xy),
            "land": radar_pixel(transform, *t.land_xy), "from": t.throw_region, "to": t.land_region,
            "used": used, "of": of, "thrower": thrower}


def _thrown_in(pb: Playbook, keys: list[str], token: str) -> int:
    return sum(any(t.token == token for t in pb.throws.get(k, [])) for k in keys)


def _fold_matches(pb: Playbook) -> dict[str, str]:
    """Set ids only a held-out fit found -> the full fit's set on the same site whose core overlaps it most
    (None when nothing overlaps): the report says "like S1" instead of inventing a new play."""
    out = {}
    for fid, fs in pb.fold_sets.items():
        best = max((sp for sp in pb.sets if sp.site == fs.site), default=None,
                   key=lambda sp: len(set(sp.core) & set(fs.core)) / len(set(sp.core) | set(fs.core)))
        out[fid] = best.id if best is not None and set(best.core) & set(fs.core) else None
    return out


def _set_card(sp: SetPlay, pb: Playbook, transform, who, types: dict[str, str], like: dict[str, str]) -> dict:
    """A site set play: its lineups, how often it was run and how it went, when, the variants and its rounds."""
    mine = [r for r in pb.readings if r.set_id == sp.id]
    keys = [r.key for r in mine]
    won = [r.won for r in mine if r.won is not None]
    return {
        "id": sp.id, "site": sp.site,
        "lineups": [_lineup(pb.tokens[t], transform, who(sp.usual_thrower.get(t)), _thrown_in(pb, keys, t), len(mine))
                    for t in sp.core if t in pb.tokens],
        "run": len(mine), "planted": sum(r.planted for r in mine), "won": sum(won), "decided": len(won),
        "by_type": dict(Counter(types.get(r.key, "full") for r in mine)),
        "timing": _timing(mine, pb, sp.core),
        "variants": [{"index": v.index, "rounds": len(v.rounds), "typical": v.typical}
                     for v in pb.variants if v.set_id == sp.id],
        "examples": keys,
        "similar": [r.key for r in pb.readings if like.get(r.set_id) == sp.id],
    }


def _timing(mine: list, pb: Playbook, core: tuple[str, ...]) -> dict | None:
    """Median (and the middle half) of when the first core grenade flew and when the site was hit, in seconds
    since freeze end: when a CT should expect this execute."""
    first = [min(t.throw_t for t in pb.throws.get(r.key, []) if t.token in core) for r in mine
             if any(t.token in core for t in pb.throws.get(r.key, []))]
    hits = [r.primary.hit_t for r in mine if r.primary is not None]

    def spread(xs: list[float]) -> dict | None:
        if not xs:
            return None
        # inclusive: the quartiles stay inside the observed times (the default extrapolates on small samples)
        q = statistics.quantiles(xs, n=4, method="inclusive") if len(xs) >= 2 else [xs[0], xs[0], xs[0]]
        return {"median": round(statistics.median(xs), 1), "q1": round(q[0], 1), "q3": round(q[2], 1), "n": len(xs)}

    return {"first_grenade": spread(first), "hit": spread(hits)} if first or hits else None


def _control_card(sp: SetPlay, pb: Playbook, transform, who) -> dict:
    thrown = sorted(key for key, th in pb.throws.items()
                    if len({t.token for t in th} & set(sp.core)) >= config.TACTICS_SET_MIN_TOKENS)
    return {"id": sp.id, "thrown": len(thrown), "examples": thrown,
            "lineups": [_lineup(pb.tokens[t], transform, who(sp.usual_thrower.get(t)), _thrown_in(pb, thrown, t),
                                len(thrown)) for t in sp.core if t in pb.tokens]}


def _strat_card(s: Strat, attempts: list[Attempt], transform, who) -> dict:
    return {"id": s.id, "name": s.name, "site": s.site, "kind": s.kind, "route": s.route, "first": s.first,
            **_card(s.rounds, attempts, transform, who)}


def _card(rounds: list[Attempt], attempts: list[Attempt], transform, who) -> dict:
    """strats.describe of these rounds for the page: player names, positions and execute grenades in radar pixels,
    the team's other attempts as the tells' comparison."""
    others = [a for a in attempts if a.site and a not in rounds]
    d = describe(rounds, others)
    for row in d["players"]:
        row["player"] = who(row["player"])
        row["xy"] = radar_pixel(transform, *row["xy"]) if row["xy"] else None
    for t in d["tells"]:
        t["thrower"] = who(t["thrower"]) if t["thrower"] else None
    for e in d["execute"]:
        throw_xy, land_xy = e.pop("throw_xy"), e.pop("land_xy")
        e["thrower"] = who(e["thrower"]) if e["thrower"] else None
        e["throw"] = radar_pixel(transform, *throw_xy) if throw_xy else None
        e["land"] = radar_pixel(transform, *land_xy) if land_xy else None
    for g in d["utility"]["groups"]:
        throw_xy, land_xy = g.pop("throw_xy"), g.pop("land_xy")
        g["thrower"] = who(g["thrower"]) if g["thrower"] else None
        g["throw"] = radar_pixel(transform, *throw_xy) if throw_xy else None
        g["land"] = radar_pixel(transform, *land_xy) if land_xy else None
    d["mid_players"] = [who(p) for p, _ in Counter(p for a in rounds for p in a.mid).most_common(3)]
    return d


def _default_utility(attempts: list[Attempt], transform, who) -> list[dict]:
    """Their map control: the setup grenades thrown in TACTICS_UTIL_DEFAULT_SHARE of all their site hits, whatever
    the play (the page lists them once instead of under every play), in radar pixels."""
    rows = [g for g in utility(attempts)["groups"]
            if g["stage"] == "setup" and g["k"] >= config.TACTICS_UTIL_DEFAULT_SHARE * g["n"]]
    for g in rows:
        throw_xy, land_xy = g.pop("throw_xy"), g.pop("land_xy")
        g["thrower"] = who(g["thrower"]) if g["thrower"] else None
        g["throw"] = radar_pixel(transform, *throw_xy) if throw_xy else None
        g["land"] = radar_pixel(transform, *land_xy) if land_xy else None
    return rows


def _reaction(r: Reaction) -> dict:
    return {"text": r.text, "situation": r.situation, "choice": r.choice, "k1": r.k1, "n1": r.n1, "k0": r.k0,
            "n0": r.n0, "p": round(r.p, 4), "level": r.level, "keys": r.keys, "buy_situation": r.situation in BUY_SITUATIONS,
            "details": [{"choice": d.choice, "k1": d.k1, "n1": d.n1, "k0": d.k0, "n0": d.n0} for d in r.details]}


def _attempt_row(a: Attempt) -> dict:
    return {"key": a.key, "site": a.site, "tempo": a.tempo, "route": a.route, "first": a.first, "won": a.won,
            "type": a.round_type, "entries": [f"{n} {label}" for label, n in a.entries], "scramble": scramble(a),
            "men": a.men}


def _site_table(pb: Playbook, types: dict[str, str]) -> list[dict]:
    """Per T round type: rounds, where they went (A / B / no site hit), plants and wins (of rounds decided)."""
    rows = []
    for kind in (*ROUND_TYPES, "all"):
        mine = [r for r in pb.readings if kind == "all" or types.get(r.key, "full") == kind]
        if not mine:
            continue
        sites = Counter(r.final_site or "none" for r in mine)
        rows.append({"type": kind, "n": len(mine), "A": sites.get("A", 0), "B": sites.get("B", 0),
                     "none": sites.get("none", 0), "planted": sum(r.planted for r in mine),
                     "won": sum(r.won is True for r in mine), "decided": sum(r.won is not None for r in mine)})
    return rows


def _player_cards(rounds: list, pb: Playbook, roster: set[str], who, transform) -> list[dict]:
    """tactics.players profiles with names, map positions in radar pixels and each top lineup drawn."""
    cards = []
    for prof in player_profiles(rounds, pb.readings, pb.throws, roster):
        spots = [{**s, "xy": radar_pixel(transform, *s["xy"])} for s in prof["spots"]]
        lineups = [_lineup(pb.tokens[u["id"]], transform, None, u["rounds"], prof["rounds"])
                   for u in prof["lineups"] if u["id"] in pb.tokens]
        cards.append({**prof, "name": who(prof["player"]), "spots": spots, "lineups": lineups})
    return cards


# clutches.py's flags in words for the card ("won" is the card's own count; plans are already words)
CLUTCH_WORDS = {"waited": "waited", "hunted": "hunted", "rotated": "went between the sites", "utility": "used grenades",
                "one_at_a_time": "took the fights one at a time", "caught": "was caught", "survived": "came out alive"}


def _player_reads(bundles: list, rounds: list, pb: Playbook, ct_rounds: list, ct_reads: list, geo, roster: set[str],
                  names: dict[str, str]) -> dict[str, dict]:
    """Per roster player: his tested tendencies (player_habits), what his rounds could detect, and his clutches
    (clutches.py, both sides; the fog is not read: the card shows none of it)."""
    judged = player_habits.judge_players(player_habits.t_specs(rounds, pb.readings)
                                         + player_habits.ct_specs(ct_rounds, ct_reads, geo), roster, names)
    power = player_habits.detectable(judged, rounds, ct_rounds)
    found = [c for b in bundles for c in clutch_reads.demo_clutches(b, geo, fog=False)]
    clutch = clutch_reads.player_clutches(found, roster)
    return {p: card_reads(judged.get(p, []), power.get(p), clutch.get(p)) for p in roster}


def card_reads(tried: list[dict], power: dict | None, clutch: dict | None) -> dict:
    """A player card's tendencies (stated and leaning only, counts without p or q), the gap his rounds can find, and
    his clutch block (wins by situation, the plans seen as counts, every clutch with its round)."""
    tendencies = [{"side": x["side"], "text": x["tendency"], "level": x["level"], "k": int(x["k"]), "n": int(x["n"]),
                   "others_k": int(x["others_k"]), "others_n": int(x["others_n"]), "keys": list(x["keys"])}
                  for x in tried if x["level"]]
    detect = None if power is None else {
        "rounds": power["rounds"], "share": config.TACTICS_PLAYER_HABIT_POWER_SHARE,
        "gap": {s: (None if g is None or not math.isfinite(g) else round(float(g), 2)) for s, g in power["gap"].items()}}
    return {"tendencies": tendencies, "detect": detect, "clutch": None if clutch is None else _clutch_block(clutch)}


def _clutch_block(x: dict) -> dict:
    by = Counter((c["side"], c["odds"]) for c in x["clutches"])
    won = Counter((c["side"], c["odds"]) for c in x["clutches"] if c["won"])
    seen = [{"situation": _situation(t["situation"]), "text": t["behaviour"] if t["behaviour"] not in clutch_reads.FLAGS
             else CLUTCH_WORDS.get(t["behaviour"]), "k": t["k"], "n": t["n"]}
            for t in x["tendencies"]]
    return {"n": x["n"], "won": x["won"],
            "by": [{"side": s, "odds": o, "n": k, "won": won[(s, o)]} for (s, o), k in sorted(by.items())],
            "seen": [s for s in seen if s["text"]],
            "list": [{"key": c["key"], "side": c["side"], "odds": c["odds"], "t0": c["t0"], "plan": c["plan"],
                      "won": bool(c["won"]), "alive": bool(c["end"]["alive"]), "kills": int(c["kills"])}
                     for c in x["clutches"]]}


def _situation(s: str) -> str:
    """clutches.py's "T, bomb not down[, 1v2]" as the card says it: "on T, before the plant[, 1v2]"."""
    side, bomb, *odds = s.split(", ")
    return ", ".join([f"on {side}", "after the plant" if bomb == "bomb down" else "before the plant", *odds])


def _habit(h: Habit) -> dict:
    """A habit for the page; "leaning" = not stated, but its own test alone (before the correction for testing
    many habits at once) is below TACTICS_HABIT_LEAN_P with the lift: a lead to check in the replay."""
    lift = h.p0 is not None and h.n and h.k / h.n - h.p0 >= config.TACTICS_HABIT_MIN_LIFT
    leaning = h.kind == "habit" and not h.stated and bool(lift) and h.p_value <= config.TACTICS_HABIT_LEAN_P
    return {"leaning": leaning, "section": h.section, "text": h.text, "k": h.k, "n": h.n, "demos": h.demos,
            "lo": round(h.lo, 3),
            "hi": round(h.hi, 3), "stated": h.stated, "kind": h.kind,
            "p0": None if h.p0 is None else round(h.p0, 3), "vs": h.vs, "p": round(h.p_value, 4), "family": h.family,
            "k0": h.k0, "n0": h.n0}


def _round_rows(pb: Playbook, names: dict[str, str], types: dict[str, str], like: dict[str, str],
                strat_of: dict[str, Strat], pushes: dict[str, list[dict]] | None = None) -> list[dict]:
    sets = {s.id: s for s in pb.sets} | pb.fold_sets
    rows = []
    for rd in pb.readings:
        one, two = round_lines(rd, names, sets, (pushes or {}).get(rd.key))
        demo, rnd = rd.key.rsplit(":", 1)
        # the replay's round number (0-based, its round list); the reading key carries it + 1
        rows.append({"key": rd.key, "demo": demo, "round": int(rnd) - 1, "type": types.get(rd.key, "full"),
                     "site": rd.final_site, "hit": rd.primary.site if rd.primary is not None else None, "set": rd.set_id, "like": like.get(rd.set_id), "won": rd.won,
                     "strat": strat_of[rd.key].id if rd.key in strat_of else None,
                     "commit_t": rd.story.commit_t if rd.story is not None else rd.commit_t,
                     "strat_name": strat_of[rd.key].name if rd.key in strat_of else None,
                     "planted": rd.planted, "lines": [one, two, ct_text(rd, names)], "attempts": _round_hits(rd),
                     "prior": None if rd.prior is None else {"site": rd.prior.site, "grade": rd.prior.grade,
                                                              "t": round(float(rd.prior.t0), 2)},
                     "story": story_lines(rd, names), **_steps(rd, names)})
    return rows


def _round_hits(rd) -> list[dict]:
    """Every site hit in the round in time order, re-hits included (layer 2's episodes): a fake is a hit on one
    site and then the other, which one commit time cannot show."""
    eps = [*rd.earlier, *([rd.primary] if rd.primary is not None else []), *rd.later]
    out = [{"site": ep.site, "t": round(float(h.hit_t), 2), "start": round(float(h.t_start), 2), "primary": ep is rd.primary,
            "again": k > 0, "plant": h.plant}
           for ep in eps for k, h in enumerate(ep.hits)]
    return sorted(out, key=lambda a: a["t"])


def _steps(rd, names: dict[str, str]) -> dict:
    """The round story's execute grenades and control steps ("phases": "control" is the area-control story) as data."""
    st = rd.story
    if st is None:
        return {"execute": [], "phases": []}
    who = lambda p: names.get(p, p) if p else None      # noqa: E731
    execute = [{"kind": g.kind, "frm": g.throw_region, "to": g.land_region, "who": who(g.thrower)}
               for g in (st.execute.grenades if st.execute is not None else [])]
    control = [{"area": ph.area, "t": round(float(ph.t0), 1), "players": [who(p) for p in ph.players]}
               for ph in st.phases if ph.kind != "first"]
    return {"execute": execute, "phases": control}


def _validation(pb: Playbook) -> dict:
    """The engine against the hand labels of THIS team's rounds (the opponent's are not this report's claims),
    scored like `--score`: per field the agreement, its 95 % interval and the design's verdict."""
    sets = {s.id: s for s in pb.sets} | pb.fold_sets
    merged: dict[str, list] = {}
    files, labelled = [], 0
    for demo in sorted({rd.key.rsplit(":", 1)[0] for rd in pb.readings}):
        # a label file is keyed by the replay's 0-based round; a reading's key carries the 1-based one
        engine = {int(rd.key.rsplit(":", 1)[1]) - 1: engine_fields(rd, sets) for rd in pb.readings
                  if rd.key.rsplit(":", 1)[0] == demo}
        label_file = load_labels(demo)
        refs = {rnd: fields for rnd, fields in references(label_file).items() if rnd in engine and fields}
        if not refs:
            continue
        # labeller agreement over the same rounds only
        files.append({**label_file, "rounds": {k: v for k, v in label_file["rounds"].items() if int(k) in refs}})
        labelled += len(refs)
        for key, rows in pairs(engine, refs).items():
            merged.setdefault(key, []).extend(rows)
    if not labelled:
        return {"labelled": 0, "scores": []}
    agreement = irr(files)
    scores = [{"name": s.name, "k": s.k, "n": s.n, "lo": round(s.bounds[0], 3), "hi": round(s.bounds[1], 3),
               "verdict": verdict(s, agreement), "note": s.note} for s in shares(merged) if s.n]
    return {"labelled": labelled, "scores": scores}


def _standins(rounds: list, roster: set[str], who) -> list[dict]:
    """Players who played T rounds for the team without being on the roster given (a stand-in), with their rounds and
    the matches they played."""
    count = Counter(p for r in rounds for p in r.players if p not in roster)
    return [{"name": who(p), "rounds": n,
             "demos": sorted({r.key.rsplit(":", 1)[0] for r in rounds if p in r.players})} for p, n in count.most_common()]


def _opponent(demo: str, team: str | None) -> str | None:
    """The other team in a demo named "[<event>_]<team>-vs-<team>-m<N>-<map>" (None when the name says otherwise)."""
    return match_names.opponents([demo], team)[demo]


def _lineups(rounds: list, who, team: str | None) -> dict:
    """Per demo, in date order (config.EVENT_DATES by the file name's event): the event, the opponent and the five who
    played their T rounds; the usual five (the most common five) and in how many T rounds they played together; the
    latest dated demo's five. Facts only: the page does not decide who plays next."""
    by_demo: dict[str, list] = {}
    for r in rounds:
        by_demo.setdefault(r.key.rsplit(":", 1)[0], []).append(r)
    rows = []
    for demo, rs in by_demo.items():
        event = demo.split("_", 1)[0] if "_" in demo else ""
        count = Counter(p for r in rs for p in r.players)
        rows.append({"demo": demo, "event": event.replace("-", " "), "date": config.EVENT_DATES.get(event),
                     "opponent": _opponent(demo, team), "rounds": len(rs),
                     "players": sorted((who(p) for p, _ in count.most_common(config.TEAM_SIZE)), key=str.lower)})
    rows.sort(key=lambda x: (x["date"] is None, x["date"] or "", x["demo"]))
    fives = Counter(frozenset(r.players) for r in rounds if len(r.players) == config.TEAM_SIZE)
    usual, k = fives.most_common(1)[0] if fives else (frozenset(), 0)
    dated = [x for x in rows if x["date"]]
    return {"demos": rows, "usual": sorted((who(p) for p in usual), key=str.lower), "usual_rounds": k, "rounds": len(rounds),
            "usual_demos": sum(set(x["players"]) == {who(p) for p in usual} for x in rows),
            "latest": dated[-1]["players"] if dated else None, "latest_demo": dated[-1]["demo"] if dated else None}


def _team_name(demos: list[str], map_name: str) -> str | None:
    """The team's name when the demo files are named "[<event>_]<team>-vs-<team>-m<N>-<map>" and exactly one team
    is in all of them (several demos of one team); None otherwise (one demo names two teams)."""
    if len(demos) < 2:
        return None
    short_map = map_name.removeprefix("de_")
    teams = []
    for stem in demos:
        parts = stem.lower().rsplit("_", 1)[-1].split("-vs-")     # "ewc-2026_fut-vs-mouz-m1-ancient": event prefix
        if len(parts) != 2:
            return None
        tail = parts[1].split("-")
        while tail and (tail[-1] in (short_map, map_name) or (tail[-1][:1] == "m" and tail[-1][1:].isdigit())):
            tail.pop()
        teams.append({parts[0], "-".join(tail)})
    common = set.intersection(*teams)
    return next(iter(common)).replace("-", " ").upper() if len(common) == 1 else None

