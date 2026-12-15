"""Teams (CONTRACT.md, API): list, create from demos (a job proposes the roster), read, confirm or edit the roster."""
from __future__ import annotations

import re

from src.app import workspace
from src.app.pipeline import jobs, teams, upload
from src.app.pipeline import roster as rosters


def list_teams(req):
    if not workspace.served():          # a published bundle runs no job
        jobs.runner()                   # the page's first call: the runner starts and picks up jobs left from a restart
    return 200, teams.listing(), None


def create_team(req):
    """POST /teams: multipart demos or archives (src/app/pipeline/upload.py), or JSON {"paths": [...]} for demos
    already on this machine -> {job_id}."""
    job_id = jobs.new_job_id()
    with upload.admitted(req, None):
        payload = upload.receive_or_clean(req, jobs.uploads_dir(job_id))
    job = jobs.runner().submit("create", None, payload, job_id=job_id)
    return 202, {"job_id": job["id"]}, None


def get_team(req):
    team = teams.get(req.params["id"])
    return 200, team | {"played": teams.played(req.params["id"], team)}, None


def put_roster(req):
    """PUT /teams/<id>/roster {roster: [{steamid, name, stand_in?, replaces?, shown?}], name?, tag?}: the founder's roster.
    The results are rebuilt (a job) only when the players the builders take as the team change -> {team, job_id}."""
    body = req.json()
    if not isinstance(body, dict) or not isinstance(body.get("roster"), list) or not body["roster"]:
        raise ValueError("give {roster: [{steamid, name, stand_in?}], name?, tag?}")
    roster = [_player(p) for p in body["roster"]]
    if len({p["steamid"] for p in roster}) != len(roster):
        raise ValueError("a player is listed twice")
    if not rosters.regulars(roster):
        raise ValueError("the roster needs at least one regular (not a stand-in)")
    team_id = req.params["id"]
    before = set(rosters.regulars(teams.get(team_id)["roster"]))

    def change(t: dict) -> None:
        t["roster"], t["roster_confirmed"] = roster, True
        for key in ("name", "tag"):
            if isinstance(body.get(key), str) and body[key].strip():
                t[key] = body[key].strip()[:64]
    team = teams.update(team_id, change)
    job_id = None
    if set(rosters.regulars(roster)) != before and team.get("demos"):
        job_id = jobs.runner().submit("roster", team_id, {"maps": None})["id"]
        team = teams.get(team_id)
    return 200, {"team": team, "job_id": job_id}, None


def rebuild(req):
    """POST /teams/<id>/rebuild: read every map of the team again with this version of the app (results built before
    an update, e.g. a map's regions renamed, or the Ask chat's facts out of date) -> 202 {job_id}."""
    team_id = req.params["id"]
    if not teams.get(team_id).get("demos"):
        raise ValueError("this team has no demos to read")
    return 202, {"job_id": jobs.runner().submit("rebuild", team_id, {"maps": None})["id"]}, None


def put_own(req):
    """PUT /teams/<id>/own {own: bool}: mark the team as the coach's own team (or not) -> {team}. Nothing is
    rebuilt: the profiles read the facts the team's job already built (designs/analyst_design.md 5)."""
    body = req.json()
    if not isinstance(body, dict) or not isinstance(body.get("own"), bool):
        raise ValueError("give {own: true|false}")

    def change(t: dict) -> None:
        t["own"] = body["own"]
    return 200, {"team": teams.update(req.params["id"], change)}, None


def _player(p) -> dict:
    if not isinstance(p, dict) or not re.fullmatch(r"\d{5,20}", str(p.get("steamid", ""))):
        raise ValueError("each player needs a steamid (digits)")
    out = {"steamid": str(p["steamid"]), "name": str(p.get("name") or p["steamid"])[:64]}
    if p.get("stand_in"):
        out["stand_in"] = True
        if p.get("replaces") and re.fullmatch(r"\d{5,20}", str(p["replaces"])):
            out["replaces"] = str(p["replaces"])
    # shown in the report (the views only; nothing is rebuilt): kept only when it differs from the default, the
    # regulars shown and the stand-ins hidden
    if isinstance(p.get("shown"), bool) and p["shown"] != (not out.get("stand_in")):
        out["shown"] = p["shown"]
    return out


ROUTES = [("GET", "/teams", list_teams), ("POST", "/teams", create_team), ("GET", "/teams/<id>", get_team),
          ("PUT", "/teams/<id>/roster", put_roster), ("PUT", "/teams/<id>/own", put_own),
          ("POST", "/teams/<id>/rebuild", rebuild)]
