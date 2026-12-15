"""Background jobs (CONTRACT.md, API): the page polls a job's state each second."""
from __future__ import annotations

from src.app.pipeline import jobs


def get_job(req):
    return 200, jobs.runner().get(req.params["job_id"]), None


ROUTES = [("GET", "/jobs/<job_id>", get_job)]
