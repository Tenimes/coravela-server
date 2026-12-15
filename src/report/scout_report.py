r"""The scouting report: one offline page per side, for a coach (the approved design: extra-wide caps, the map glowing
where the team stands, three numbers, the plan list, a card per plan with a replay):

    python -m src.report.scout_report data/*fut*.dem --roster roster.txt --side T --out dir
        [--indicators dir/indicators_T.json] [--plan-changes dir/plan_changes_T.json] [--comments comments_T.json ...]

It reads what the analysis pages already found and writes it short: the indicator search's result (its Plan level:
each plan's rounds, how they ended, the buys, and the signs its page lists at first, with their badges, the rate to
expect on a new match, the matches they showed in and the verdict against the other teams; `--indicators` reads the
JSON that src.report.indicators wrote, else the search runs here without the player levels), the founder's comments
on those signs (`--comments`, the indicator page's download: his verdict on a sign; a search run here is kept as
dir/scout_result_<side>.json for the next build's `--indicators`), the coach's verdicts (coach_verdicts.json in the
result, or a comment's: they replace a sign's badge as on the indicator page, the data's badge beside it), a sign
that is an absence marked, what tells a sign's rounds apart (apart.py) in a line under it, and a few lines beyond the
plans: their ecos, when they are set, the plan changes against the other teams (src/layer3_reads/rotations, the plan
changes page's verdicts; `--plan-changes` reads its JSON, else it runs here) and each player's usual spot (the
player cards: src/layer3_reads/players/ct_cards.py, t_cards.py). The replay reuses the existing players
unchanged: the round reviewer (review.js on the replay's renderer, the rounds packed per round as review_rounds.py
packs them; a sign's highlights, src/report/highlights.py, drawn on its rounds) and the overlay (overlay.js on play matching's round tracks, embedded compressed and unpacked when it is
first opened). Writes dir/scout_report_<side>.html; the page itself is scout_report_page.py.
"""
from __future__ import annotations

import argparse
import base64
import gzip
import json
import re
import statistics
from pathlib import Path

from src import config
from src.layer3_reads.indicators.heldout import unpack
from src.layer3_reads.indicators.result import shown_by_default
from src.layer3_reads.playmatch.load import SIDES
from src.layer3_reads.playmatch.result import Stages, read_roster
from src.report.glossary import verdicts
from src.report.indicators_page import moment, payload
from src.report.playmatch_page import round_labels

BADGE = ("Weak", "Maybe", "Strong")
HELD_WEAK = 0.15            # the indicator page's: a badge that beat a guess by less than this on a new match is a hint
MAP_MIN = 0.25              # an area with fewer players than this on average is left off a plan's map
SITE_NAME = {"A": "A plant", "B": "B plant", "none": "no plant"}
COACH_TRUST = {"Strong": 2, "Maybe": 1, "Weak": 0, "Wrong": 0}   # a coach's verdict as the badge it replaces


def plan_name(noun: str) -> tuple[str, str]:
    """A play's noun ("the B stack (Ramp and Cave)") as a plan's name and its areas: ("B stack", "Ramp and Cave")."""
    m = re.match(r"^(?:the|an?)\s+(.*?)\s*(?:\((.*)\))?$", noun)
    name, sub = (m.group(1), m.group(2) or "") if m else (noun, "")
    return name[:1].upper() + name[1:], sub


def _rank(r: dict) -> float:
    return r["trust"] + min(r["score"], 0.999)


def coach_of(D: dict, notes: dict) -> dict[tuple[str, int, int], dict]:
    """(level, sign index, play index) -> the coach's verdict {"verdict", "note", "from"}: the result's verdicts file
    (indicators/coach_verdicts.json), then a downloaded comment's `coach` (it wins, as on the indicator page)."""
    out = {(c["level"], c["x"], c["y"]): {"verdict": c["verdict"], "note": c.get("note", ""), "from": "file"}
           for c in D.get("coach") or [] if c["x"] >= 0 and c["y"] >= 0 and c["verdict"] in COACH_TRUST}
    xi = {x["k"]: i for i, x in enumerate(D["x"])}
    for key, e in notes.items():
        level, _, rest = key.partition("|")
        xk, _, yname = rest.rpartition("|")
        L = D["levels"].get(level)
        y = next((j for j, w in enumerate(L["ys"]) if w["name"] == yname), -1) if L else -1
        if e.get("coach") in COACH_TRUST and xk in xi and y >= 0:
            out[(level, xi[xk], y)] = {"verdict": e["coach"], "note": e.get("note", ""), "from": "comments"}
    return out


def card_signs(D: dict, y: int, level: str = "coarse", coach: dict | None = None) -> list[dict]:
    """The signs of play `y` that the indicator page lists at first (its default filters: Strong and Maybe, its
    min rounds, warning and sign-to-play rate, not near-constant, above normal; a narrower sign only when it beats its
    parent by the tree gain), of a sign's times the best, best first. A coach's verdict (`coach_of`) replaces the
    row's badge for all of it (a Wrong one drops it); the data's badge stays as `data_trust`."""
    rows = [dict(zip(D["cols"], a)) | {"level": level} for a in D["levels"][level]["rows"]]
    rows = [r | {"data_trust": r["trust"]} | ({"trust": COACH_TRUST[c["verdict"]], "cv": c}
                                             if (c := (coach or {}).get((level, r["x"], r["y"]))) else {}) for r in rows]
    mine = {r["x"]: r for r in rows if r["y"] == y}
    pre = [all(o[1] < 0 for o in x["occ"]) for x in D["x"]]

    def ok(r: dict) -> bool:
        if not (shown_by_default(r, pre[r["x"]]) and r["p_yx"] >= D["min_pyx"] - 1e-9 and r["k"] >= D["min_k"]):
            return False
        parent = mine.get(r["parent"]) if r["parent"] >= 0 else None
        return parent is None or r["p_yx"] - parent["p_yx"] >= D["tree_gain"] - 1e-9

    best: dict[int, dict] = {}
    for r in (r for r in mine.values() if ok(r)):
        g = D["x"][r["x"]]["g"]
        if g not in best or _rank(r) > _rank(best[g]):
            best[g] = r | {"pre": pre[r["x"]]}
    return sorted(best.values(), key=lambda r: (-_rank(r), -(1e9 if r["pre"] else r["lead"])))


def record(r: dict, held: dict) -> str:
    """How signs with the row's badge did on a match the search had not seen (the indicator page's record): '' when
    they held, "hint" when they beat a guess by under HELD_WEAK, "unproven" when too few rounds could be checked."""
    c = ((held.get("shown") or held.get("all") or {}).get(BADGE[r.get("data_trust", r["trust"])]) or {})
    if not held:
        return ""
    if not c.get("rounds"):
        return "unproven"
    return "hint" if c["held"] - c["base"] < HELD_WEAK else ""


def _people(ev: dict | None) -> tuple[list[str], list[str]]:
    """Who perceived a sign and who gave it away, by name, from its evidence (the reviewer rings them)."""
    names = lambda v: [x for x in (v if isinstance(v, list) else [v]) if isinstance(x, str)]   # noqa: E731
    ev = ev or {}
    return ([n for k in ("heard_by", "seen_by") for n in names(ev.get(k))],
            [n for k in ("player", "players", "thrower", "attacker", "victim", "killer") for n in names(ev.get(k))])


def apart_of(r: dict, D: dict) -> dict | None:
    """What tells the sign's rounds apart (apart.py, the level's `apart`: read on the row's sign, else on another time
    of the same sign), as the card's one line: the second sign's words and both counts."""
    x = D["x"][r["x"]]
    rows = [a for a in D["levels"][r["level"]].get("apart") or [] if a["y"] == r["y"]]
    a = next((a for a in rows if a["x"] == r["x"]), None) or next((a for a in rows if D["x"][a["x"]]["g"] == x["g"]), None)
    return None if a is None else {"z": D["x"][a["z"]]["w"], "k1": a["k1"], "n1": a["n1"], "k2": a["k2"], "n2": a["n2"]}


def sign_view(r: dict, D: dict, ys: list[dict], notes: dict, team: str) -> dict:
    """One sign as the card shows it: its words, counts, the rate to expect, its matches, warning, verdicts (the
    founder's comment, the coach's), whether it is an absence, what tells its rounds apart, and its rounds ([round, t,
    who noticed, who gave it away, its highlight items]) for the replay."""
    x, y = D["x"][r["x"]], ys[r["y"]]
    tag = record(r, D.get("held") or {})
    proven = r["data_trust"] == 2 and not tag
    words = x["w"][:1].upper() + x["w"][1:]
    pct = lambda v: f"{round(v * 100)}%"   # noqa: E731
    warn = "Known before the round starts." if r["pre"] else f"About {round(r['lead'])} s before {D['moment']['word']}."
    said = (f"When {x['w']}, {team} {y['verb']} in {r['k']} of {r['nx']} rounds (normally {pct(r['base'])})"
            + ("." if proven else f": not proven, expect about {pct(r['s_hat'])} on a new match.") + f" {warn}")
    dots = [e[5] for e in unpack(r.get("ho_by") or "")][:12]
    occ = [[i, t, *_people(ev), hl[0] if hl else []] for i, t, ev, *hl in x["occ"]]
    note = notes.get(f"{r['level']}|{x['k']}|{y['name']}")
    return {"id": f"{r['level']}|{r['x']}|{r['y']}", "words": words, "badge": BADGE[r["trust"]], "trust": r["trust"],
            "tag": tag, "proven": proven, "k": r["k"], "nx": r["nx"], "expect": r["s_hat"], "base": r["base"],
            "up": r["ho_up"], "m": r["ho_m"], "keep": r["ho_keep"] if r["trust"] > 0 else None, "dots": dots,
            "lead": None if r["pre"] else round(r["lead"]), "verdict": r.get("f_label"),
            "verdict_words": None if r.get("f_label") is None else verdicts(team)[r["f_label"]],
            "f_k": r.get("f_k"), "f_nx": r.get("f_nx"), "said": said, "occ": occ,
            "coach": {"verdict": note.get("verdict", ""), "note": note.get("note", "")}
            if note and (note.get("verdict") or note.get("note")) else None,
            "cv": r.get("cv"), "data_badge": BADGE[r["data_trust"]], "neg": bool(x.get("ng")), "apart": apart_of(r, D)}


def _mean_setup(rounds: list[dict], ids: list[int], areas: list[dict]) -> list[tuple[str, float, list[float]]]:
    """The plan's average players per area once set, most first: (area, mean, radar px)."""
    sets = [rounds[i]["su"] for i in ids if rounds[i].get("su")]
    if not sets:
        return []
    out = [(a["name"], sum(s[j] for s in sets) / len(sets), a["px"]) for j, a in enumerate(areas)]
    return sorted((o for o in out if o[1] >= MAP_MIN), key=lambda o: -o[1])


def _ends(rounds: list[dict], ids: list[int]) -> list[dict]:
    """How the plan's rounds ended: per plant site (none: no plant) the rounds, won and lost, most first."""
    out: dict[str, dict] = {}
    for i in ids:
        r = rounds[i]
        e = out.setdefault(r["plant"] if r["plant"] in ("A", "B") else "none", {"n": 0, "won": 0, "lost": 0})
        e["n"] += 1
        e["won"] += r["won"] is True
        e["lost"] += r["won"] is False
    return [{"site": k, "name": SITE_NAME[k]} | v for k, v in sorted(out.items(), key=lambda kv: -kv[1]["n"])]


def _median(values: list[float]) -> float | None:
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def plan_view(D: dict, y: int, ids: list[int], medoid: str | None, notes: dict, coach: dict | None = None) -> dict:
    """One plan: its name, rounds, setup, endings, buys, set time and signs (`coach`: coach_of's verdicts)."""
    L, rounds, team = D["levels"]["coarse"], D["rounds"], D["team"]
    name, sub = plan_name(L["ys"][y]["noun"])
    buys = {b: sum(rounds[i]["buy"] == b for i in ids) for b in ("full", "force", "eco", "pistol")}
    signs = [sign_view(r, D, L["ys"], notes, team) for r in card_signs(D, y, coach=coach)]
    return {"y": y, "name": name, "sub": sub, "noun": L["ys"][y]["noun"], "ids": ids, "n": len(ids),
            "won": sum(rounds[i]["won"] is True for i in ids), "fast": sum(bool(rounds[i]["fast"]) for i in ids),
            "set": _median([rounds[i]["st"] for i in ids]), "buys": buys, "setup": _mean_setup(rounds, ids, D["areas"]),
            "ends": _ends(rounds, ids), "signs": signs, "medoid": medoid}


def _medoids(res: dict, keys: list[str]) -> dict[int, str]:
    """Each plan's example round: the most typical round of its biggest exact setup (formation matching's type)."""
    out: dict[int, tuple[int, str]] = {}
    for t in res.get("types", []):
        f = t.get("family")
        if f is not None and t.get("medoid") in keys and t["size"] > out.get(f, (0, ""))[0]:
            out[f] = (t["size"], t["medoid"])
    return {f: m for f, (_, m) in out.items()}


def report(res: dict, notes: dict | None = None, extra: list[dict] | None = None) -> dict:
    """The page's data from the indicator search's result (indicators_<side>.json): the plans biggest first, the
    record of the badges on a new match, the lines beyond the plans (`extra`)."""
    keys = [r["key"] for r in res["rounds"]]
    D = payload(res, round_labels(keys))
    D["moment"] = D.get("moment") or moment(res["side"])
    D["held"] = res.get("heldout") or {}
    L = D["levels"]["coarse"]
    medoid = _medoids(res, keys)
    coach = coach_of(D, notes or {})
    plans = [plan_view(D, y, [i for i, v in enumerate(L["y"]) if v == y], medoid.get(y), notes or {}, coach)
             for y in sorted(range(len(L["ys"])), key=lambda y: -L["ys"][y]["size"]) if L["ys"][y]["size"]]
    matches = len(res.get("matches") or []) or len({k.rsplit(":", 1)[0] for k in keys})
    return {"side": res["side"], "team": D["team"], "map": res["map"], "built": res.get("built"), "matches": matches,
            "moment": D["moment"], "hit": float(config.FORMATION_SETUP_LEAD_SEC) if res["side"] == "T" else None,
            "areas": D["areas"], "rounds": [{k: r.get(k) for k in ("key", "label", "st", "buy", "won", "plant", "fast",
                                                                     "eco", "su")} for r in D["rounds"]],
            "plans": plans, "held": D["held"], "min_k": D["min_k"], "card_max": D["card_max"],
            "fast_sec": D["fast_sec"], "notes": res.get("notes", []), "extra": extra or []}


# ── the lines beyond the plans ─────────────────────────────────────────────────────────────────────────────────────
def _line(n: str, unit: str, name: str, sub: str, tag: str, tag_kind: str = "count") -> dict:
    return {"n": n, "unit": unit, "name": name, "sub": sub, "tag": tag, "kind": tag_kind}


def eco_line(rep: dict) -> dict:
    """Their own ecos (the buy from their kit and spending): how many, the plans they ran, how many they won."""
    rounds, plan_of = rep["rounds"], {i: p["name"] for p in rep["plans"] for i in p["ids"]}
    ecos = [i for i, r in enumerate(rounds) if r["buy"] == "eco"]
    by: dict[str, int] = {}
    for i in ecos:
        by[plan_of.get(i, "no plan")] = by.get(plan_of.get(i, "no plan"), 0) + 1
    won = sum(rounds[i]["won"] is True for i in ecos)
    spread = ", ".join(f"{k} {v}" for k, v in sorted(by.items(), key=lambda kv: -kv[1]))
    return _line(str(len(ecos)), "", "Ecos", f"{spread or 'none'}; won {won} of {len(ecos)}" if ecos else
                 "no eco in these rounds", "a count, not tested")


def timing_line(rep: dict) -> dict:
    """When they are set (the setup moment; on T the hit follows a few seconds later), over every round and per plan."""
    st = sorted(r["st"] for r in rep["rounds"] if r["st"] is not None)
    if not st:
        return _line("?", "", "When they are set", "no setup moment in these rounds", "a count, not tested")
    q1, q3 = st[len(st) // 4], st[(3 * len(st)) // 4]
    per = ", ".join(f"{p['name']} {round(p['set'])} s" for p in rep["plans"] if p["set"] is not None and p["n"] >= rep["min_k"])
    fast = sum(t <= rep["fast_sec"] for t in st)
    hit = f"; the hit about {rep['hit']:g} s later" if rep["hit"] else ""
    return _line(f"{round(statistics.median(st))}", "s", "When they are set",
                 f"Half of the rounds between {round(q1)} and {round(q3)} s in{hit}; {fast} set within "
                 f"{rep['fast_sec']:g} s. By plan: {per}.", "a count, not tested")


def plan_change_lines(pc: dict, team: str) -> list[dict]:
    """The side's plan changes during the round (src/layer3_reads/rotations, the plan changes page's result): any
    change, then each kind (T: failed attempts, possible fakes, late changes; CT: before or after the T hit), each
    against the other teams with the plan changes page's verdict."""
    from src.layer3_reads.findings import questions
    from src.report.plan_changes_page import KIND_WORDS

    def has(w: dict, r: dict) -> bool:          # the plan changes page's own rule (plan_changes_page.versus_line)
        c = r.get("change")
        return c is not None and w["kind"] in ("any", c["kind"])
    rows = questions.versus_levels(pc.get("versus") or [], pc.get("rounds") or [], pc.get("field_rounds") or [], has)
    out = []
    for w in rows:
        # the glossary's three verdicts from the questions' level: their own (a finding above the other teams),
        # every team does it (as often or more, or the same), can't tell yet (too few rounds, a gap that could be chance)
        tone = "own" if w["own"] else "every" if w["level"] == questions.SAME or (
            w["level"] == questions.FINDING and w["gain"] <= 0) else "unsure"
        name = KIND_WORDS.get(w["kind"], w["kind"])
        out.append(_line(str(w["k"]), "", name[:1].upper() + name[1:],
                         f"{w['k']} of {w['n']} rounds; other teams {w['fk']} of {w['fn']}",
                         verdicts(team)[["unsure", "every", "own"].index(tone)], tone))
    return out


def spot_lines(cards: dict, team: str) -> list[dict]:
    """Each player's usual spot from his holds (the player cards: CT before the T hit, T before his first duel or the
    hit): where, in how many of his rounds, and how often someone of the team is there against the other teams, with
    the cards' verdict."""
    verb = "holds it" if cards.get("side", "CT") == "CT" else "stands there"
    out = []
    for c in cards["cards"]:
        if not c["main"]:
            continue
        vs = ((cards["team"]["areas"].get(c["main"]) or {}).get("vs") or {}).get("share") or {}
        tag = vs.get("tag", 0)
        held = (f"; someone {verb} in {round(vs['rate'] * 100)}% of their rounds, other teams {round(vs['f_rate'] * 100)}%"
                if vs.get("rate") is not None and vs.get("f_rate") is not None else "")
        out.append(_line(f"{round(c['main_share'] * 100)}", "%", f"{c['name']}: {c['main']}",
                         f"{c['main_k']} of his {c['n']} rounds{' (a stand-in)' if c['standin'] else ''}{held}",
                         verdicts(team)[tag], ["unsure", "every", "own"][tag]))
    return out


def read_notes(paths: list[Path]) -> dict:
    """The founder's verdicts on signs from the indicator page's downloaded comments: {level|sign|play: entry}."""
    out: dict = {}
    for p in paths:
        data = json.loads(p.read_text(encoding="utf-8"))
        for e in data.get("comments", data) if isinstance(data, dict) else data:
            if e.get("kind") == "sign" and (e.get("verdict") or e.get("note") or e.get("coach")):
                out[e["key"]] = e
    return out


# ── the rounds for the replay ──────────────────────────────────────────────────────────────────────────────────────
def media(demos: list[Path], keys: set[str], roster: set[str], labels: dict[str, str]) -> dict:
    """The reviewer's rounds (gzip + base64 each) with its config, and the overlay's round tracks as ONE gzip +
    base64 block (unpacked when the overlay first opens)."""
    from src.replay.builder import icon_map
    from src.report import playmatch_tracks, review_rounds
    from src.report.playmatch import with_tracks
    full, killed = review_rounds.rounds(demos, keys)
    tracks = with_tracks({"plays": [{"key": k} for k in sorted(keys)]}, demos, roster)["tracks"]
    block = playmatch_tracks.payload(tracks, labels, icon_map(config.UTIL_ICON_FILE))
    return {"rounds": full, "config": review_rounds.page_config(killed),
            "tracks": base64.b64encode(gzip.compress(block.encode("utf-8"), 9)).decode("ascii")}


def indicators(args: argparse.Namespace, roster: set[str], stages: Stages, cards: dict | None) -> dict:
    """The indicator search's result: the JSON given, else run here (no player levels: the report shows none)."""
    if args.indicators:
        return json.loads(args.indicators.read_text(encoding="utf-8"))
    from src.layer3_reads.indicators.result import result
    from src.report.ct_cards import hold_spots
    res = result(args.demos, roster, args.side, stages)
    if cards is not None:          # the CT cards' transit areas name the CT plans, as on the indicator page
        res["ct_holds"] = hold_spots(cards)
    return res


def main(argv: list[str] | None = None) -> int:
    from src.report.scout_report_page import render
    ap = argparse.ArgumentParser(prog="python -m src.report.scout_report", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("demos", nargs="+", type=Path)
    ap.add_argument("--roster", type=Path, required=True, help="the team's steamids, comma or newline separated")
    ap.add_argument("--side", choices=SIDES, default="T")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--indicators", type=Path, help="indicators_<side>.json from src.report.indicators (else run here)")
    ap.add_argument("--plan-changes", type=Path, help="plan_changes_<side>.json from src.report.plan_changes (else run here)")
    ap.add_argument("--comments", nargs="*", type=Path, default=[], help="the indicator page's downloaded comments")
    args = ap.parse_args(argv)
    roster, stages = read_roster(args.roster), Stages()
    from src.layer3_reads.players import ct_cards, t_cards
    cards = (ct_cards if args.side == "CT" else t_cards).result(args.demos, roster)
    res = indicators(args, roster, stages, cards if args.side == "CT" else None)
    stages.done("indicators")
    args.out.mkdir(parents=True, exist_ok=True)
    if not args.indicators:        # kept, so a new page of the same demos passes it back with --indicators
        (args.out / f"scout_result_{args.side}.json").write_text(json.dumps(res, separators=(",", ":")), encoding="utf-8")
    rep = report(res, read_notes(args.comments))
    if args.plan_changes:
        pc = json.loads(args.plan_changes.read_text(encoding="utf-8"))
    else:
        from src.layer3_reads.rotations.result import result as plan_changes
        pc = plan_changes(args.demos, roster, args.side, Stages())
    rep["extra"] = [eco_line(rep), timing_line(rep)] + plan_change_lines(pc, rep["team"]) + spot_lines(cards, rep["team"])
    stages.done("lines")
    keys = [r["key"] for r in rep["rounds"]]
    med = media(args.demos, set(keys), roster, {r["key"]: r["label"] for r in rep["rounds"]})
    stages.done("rounds")
    html = args.out / f"scout_report_{args.side}.html"
    html.write_text(render(rep, med), encoding="utf-8")
    print(f"[scout report] {args.side}: {len(rep['plans'])} plans, {sum(len(p['signs']) for p in rep['plans'])} signs, "
          f"{len(med['rounds'])} rounds; page {html.stat().st_size / 1e6:.1f} MB -> {html}")
    print(f"[scout report] total {stages.total():.1f} s ({', '.join(f'{k} {v:.1f}' for k, v in stages.seconds.items())})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
