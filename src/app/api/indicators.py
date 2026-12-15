"""The Indicators tabs' data (CONTRACT.md: views indicators_plays / indicators_pushing / indicators_plan_changes): one
result file (indicators, ct_pushes or plan_changes, the JSON its CLI writes) read into what the views draw, with the
existing pages' own payload code (src/report/indicators_page.payload, ct_pushes_page.data, plan_changes_page.data),
so the app and the HTML pages say the same thing.

    GET /api/indicators/<team>/<map>/<kind>?side=T    kind: findings | plays | pushing | plan-changes | questions
    GET /api/indicators-radar/<map>                   the radar image the plays' mini-maps draw on
    GET|PUT /api/indicators-comments/<team>/<map>/<kind>?side=T   the coach's comments and round labels on a view

On top of the page payload: each sign's type for the filter sidebar (TYPES: Utility, Player positions, Round history,
Seen and heard, Fights, Before the round), words.js with its words for the views (window.CV), the badge tips, the
result's notes, its tendencies (plays only: a plan-change result's "tendencies" are per-round flags), and, for the push
and plan-change results, their own section (every push or change, against the other teams, the lists' names).

The findings (indicators v2, src/layer3_reads/findings/result.py) are served as their result is, with each round's
label ("vs MOUZ m1 R5") added: the cards already carry their words. The coach's questions (findings/questions.py) the
same way: every tab's answered questions of the side in one result, each tab's view showing its own on top; and the
default "warning" filter of a view drops to 0 when no badge sign of its result can reach it (`min_lead`).
"""
from __future__ import annotations

import json
from pathlib import Path

from src import config
from src.app import workspace
from src.report import ct_pushes_page, plan_changes_page
from src.report.glossary import badge_tips, other_teams_line, verdict_rule, verdicts, words_js
from src.report.indicators_page import payload
from src.report.playmatch_page import round_labels

# the sidebar's sign types, in its order: (key, label, what it holds)
TYPES = (("utility", "Utility", "grenades: smokes, molotovs, flashes, HEs, where they land and who they blind"),
         ("positions", "Player positions", "a player seen or heard in an area, area control, what the fog of war says"),
         ("history", "Round history", "their earlier rounds: last round's plan, plant and result"),
         ("seen", "Seen and heard", "weapons and buys, shots, the first footstep, no contact yet"),
         ("fights", "Fights", "the first fight and kill, trades, men alive, the clock"),
         ("before", "Before the round", "the scoreboard: score, streak, loss bonus, timeouts, the opponent"))
_BY_ID = {**{i: "utility" for i in ("U1", "U2", "U3", "U4", "U5", "U6", "nade", "CT5", "first_util", "first_faded")},
          **{i: "positions" for i in ("seen", "seen_p", "I1", "I2", "B1", "CT4", "steps", "runners", "S1", "S2",
                                      "ctl_lost", "ctl_took", "fog_first", "fog_other", "first_seen", "first_heard")},
          **{i: "fights" for i in ("first_death", "mate_down", "mate_down_at", "men", "clock")}}
_BY_FAMILY = {"visible": "seen", "heard": "seen", "fights": "fights", "state": "fights", "own": "fights",
              "history": "history", "change_history": "history", "before": "before", "site": "positions",
              "fog": "positions", "control": "positions"}
# the views' kinds and the result each reads; pushing is CT only, plan changes per side
KINDS = {"findings": "findings", "plays": "indicators", "pushing": "ct_pushes", "plan-changes": "plan_changes",
         "questions": "questions"}
_CACHE: dict[tuple[str, float], dict] = {}


def sign_type(sign: dict) -> str:
    """A catalogue sign's type in the sidebar: its id's (an absence: the id of what did not happen), else its family's."""
    sid = sign.get("id") or sign["x"].split(":", 1)[0]
    if sid == "absent":
        sid = str(sign.get("variant") or "").split(":", 1)[0]
    return _BY_ID.get(sid) or _BY_FAMILY.get(sign.get("family", ""), "seen")


def findings(result: dict, names: dict[str, str] | None = None) -> dict:
    """The Findings tab's data: the result, and the label of every round its cards list (`names`: build's)."""
    lists = [c["rounds"] for c in result["cards"]] + [m["rounds"] for c in result["cards"]
                                                       for m in c.get("members") or [] if m.get("rounds")]
    keys = sorted({r["key"] for rl in lists for rs in rl.values() for r in rs})
    return result | {"labels": round_labels(keys, names)}


def questions(result: dict, names: dict[str, str] | None = None) -> dict:
    """The coach's questions: the result, and the label of every round its answers list (`names`: build's)."""
    keys = sorted({k for rows in result["tabs"].values() for a in rows for rs in a["rounds"].values() for k, _ in rs})
    return result | {"labels": round_labels(keys, names)}


def _badge_levels(result: dict, lead: float) -> list[str]:
    """The levels with a Strong or Maybe sign the default filters show (the page's rounds, `lead` s of warning)."""
    pre = {i for i, x in enumerate(result["indicators"]) if all(o[1] < 0 for o in x.get("occ") or [])}   # before the round
    min_k = result["config"].get("INDICATOR_PAGE_MIN_K", config.INDICATOR_PAGE_MIN_K)
    out = []
    for name, level in result["levels"].items():
        cols = {c: i for i, c in enumerate(level.get("cols") or [])}
        if {"trust", "lead", "x", "k"} <= set(cols) and any(
                r[cols["trust"]] >= 1 and r[cols["k"]] >= min_k and (r[cols["x"]] in pre or (r[cols["lead"]] or 0) >= lead)
                for r in level["rows"]):
            out.append(name)
    return out


def reachable(result: dict, default: float, order: list[str]) -> tuple[float, str | None]:
    """The view's default "warning" filter and the level it opens on: the page's warning, or 0 when no Strong or Maybe
    sign of the result gives that much (a CT side is set 12-17 s in and a push is its own moment, so their signs all
    come within seconds of it: the default hid every one of them and the tab read "0 signs"); the first level in the
    page's order with such a sign (None: the page's first)."""
    for lead in (default, 0.0):
        levels = _badge_levels(result, lead)
        if levels:
            return lead, next((k for k in order if k in levels), None)
    return default, None


def build(result: dict, kind: str, names: dict[str, str] | None = None) -> dict:
    """What a view reads for one result (`kind` one of KINDS); `names`: demo stem -> opponent, the app's
    (workspace.opponents), for the round labels."""
    if kind == "findings":
        return findings(result, names)
    if kind == "questions":
        return questions(result, names)
    labels = round_labels([r["key"] for r in result["rounds"]], names)
    page = {k: v for k, v in result.items() if not (kind == "plan-changes" and k == "tendencies")}
    data = payload(page, labels)
    for x, sign in zip(data["x"], result["indicators"]):
        x["ty"] = sign_type(sign)
    team = data["team"]
    c = result["counts"]
    matches = len(result.get("matches") or []) or len({r["key"].rsplit(":", 1)[0] for r in result["rounds"]})
    data["min_lead"], data["start_level"] = reachable(result, data["min_lead"], data["base_levels"])
    data |= {"kind": kind, "map": result.get("map"), "types": [{"key": k, "label": n, "tip": t} for k, n, t in TYPES],
             "words": words_js(team, result["side"]), "badge_tips": badge_tips(), "notes": result.get("notes", []),
             "weak_grades": list(config.INDICATOR_WEAK_GRADES),
             "verdicts": verdicts(team), "verdict_rule": verdict_rule(team), "counts": c,
             "others": other_teams_line(team, c["rounds"], len(result.get("field_rounds") or []), matches),
             "lists": result.get("lists") or {}, "heldout_lists": result.get("heldout_lists") or {},
             "tendencies": result.get("tendencies") if kind == "plays" else None}
    if kind == "pushing":
        data["section"] = ct_pushes_page.data(result) | {"lede": ct_pushes_page.lede(result)}
    elif kind == "plan-changes":
        data["section"] = plan_changes_page.data(result) | {
            "lede": plan_changes_page._lede(result),
            "versus": plan_changes_page.versus_line(result)}
    return data


def load(path: Path, kind: str, names: dict[str, str] | None = None) -> dict:
    """build() of one result file, kept while the file is unchanged (a recompute writes a new one)."""
    key = (str(path), path.stat().st_mtime)
    if key not in _CACHE:
        _CACHE.clear()
        _CACHE[key] = build(json.loads(path.read_text(encoding="utf-8")), kind, names)
    return _CACHE[key]


def get(req):
    """GET /indicators/<team>/<map>/<kind>?side=T: 404 with `missing` while the result is not computed."""
    p = req.params
    if p["kind"] not in KINDS:
        raise FileNotFoundError(f"no indicators view {p['kind']!r}")
    side = "CT" if p["kind"] == "pushing" else req.query.get("side") or "T"
    path = workspace.result_path(p["team"], p["map"], KINDS[p["kind"]], side)
    if not path.exists():
        return 404, {"error": "not computed yet", "missing": f"{KINDS[p['kind']]}_{side}"}, None
    return 200, load(path, p["kind"], workspace.opponents(workspace.load_team(p["team"]))), None


def radar(req):
    """GET /indicators-radar/<map>: the awpy radar of a map (the mini-maps' background)."""
    from awpy.data import MAPS_DIR
    img = MAPS_DIR / f"{workspace.game_map(req.params['map'])}.png"
    return 200, img, "image/png"


COMMENTS_MAX = 5000          # entries in one comments file: a coach's whole review fits many times over


def comments_path(team: str, map_name: str, kind: str, side: str) -> Path:
    """The coach's comments and round labels on one view: <team>/comments/<map>/<result kind>_<side>.json; a
    logged-in user's own under comments/user_<name>/ (others never see them)."""
    if kind not in KINDS or side not in workspace.SIDES:
        raise ValueError("unknown view or side")
    user = workspace.viewer_name()
    base = workspace.team_dir(team) / "comments" / (f"user_{workspace.safe(user)}" if user else "")
    return base / workspace.map_key(map_name) / f"{KINDS[kind]}_{side}.json"


def get_comments(req):
    """GET /indicators-comments/<team>/<map>/<kind>?side=T -> {comments: [...]}, [] before the first."""
    p = req.params
    path = comments_path(p["team"], p["map"], p["kind"], req.query.get("side") or "T")
    return 200, json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"comments": []}, None


def put_comments(req):
    """PUT the same path with {comments: [{key, ...}, ...]}: the view's whole store, replacing the file."""
    p, body = req.params, req.json()
    entries = body.get("comments") if isinstance(body, dict) else None
    if not isinstance(entries, list) or len(entries) > COMMENTS_MAX or not all(
            isinstance(e, dict) and isinstance(e.get("key"), str) for e in entries):
        raise ValueError("expected {comments: [{key, ...}]}")
    path = comments_path(p["team"], p["map"], p["kind"], req.query.get("side") or "T")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"build": body.get("build"), "comments": entries}, indent=1), encoding="utf-8")
    tmp.replace(path)
    return 200, {"saved": len(entries)}, None


ROUTES = [("GET", "/indicators/<team>/<map>/<kind>", get), ("GET", "/indicators-radar/<map>", radar),
          ("GET", "/indicators-comments/<team>/<map>/<kind>", get_comments),
          ("PUT", "/indicators-comments/<team>/<map>/<kind>", put_comments)]
