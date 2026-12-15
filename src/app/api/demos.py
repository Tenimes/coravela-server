"""A team's demos (CONTRACT.md, API): add (upload, or local paths) and delete; each starts a job that rebuilds the
results of the maps concerned."""
from __future__ import annotations

from pathlib import Path

from src.app import workspace
from src.app.pipeline import jobs, teams, upload


def add_demos(req):
    """POST /teams/<id>/demos: multipart demos or archives, or JSON {"paths": [...]} -> {job_id}."""
    team_id = req.params["id"]
    teams.get(team_id)
    job_id = jobs.new_job_id()
    with upload.admitted(req, team_id):
        payload = upload.receive_or_clean(req, jobs.uploads_dir(job_id))
    return 202, {"job_id": jobs.runner().submit("add", team_id, payload, job_id=job_id)["id"]}, None


def delete_demo(req):
    """DELETE /teams/<id>/demos/<file>: out of team.json at once; the job removes the file and rebuilds -> {job_id}."""
    team_id, name = req.params["id"], workspace.safe(req.params["file"])
    stem = Path(name).stem if name.lower().endswith(".dem") else name
    removed = []

    def change(t: dict) -> None:
        keep = [d for d in t.get("demos", []) if Path(d["file"]).stem != stem]
        removed.extend(d for d in t.get("demos", []) if Path(d["file"]).stem == stem)
        t["demos"] = keep
    teams.update(team_id, change)
    if not removed:
        raise FileNotFoundError(f"no demo {name!r} in team {team_id!r}")
    demo = removed[0]
    job = jobs.runner().submit("delete", team_id, {"file": demo["file"], "map": demo.get("map")})
    return 202, {"job_id": job["id"]}, None


ROUTES = [("POST", "/teams/<id>/demos", add_demos), ("DELETE", "/teams/<id>/demos/<file>", delete_demo)]
