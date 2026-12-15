"""A team's results, exactly the JSON each analysis wrote (src/app/workspace.py says where):

    GET /api/teams/<id>/results/<map>/<kind>?side=T|CT     results/<map>/<kind>_<side>.json
    GET /api/teams/<id>/results/general/<kind>             results/general/<kind>.json
    GET /api/teams/<id>/results                            what is computed: {maps: {map: {kind_side: bytes}}, general: {kind: bytes}}

A result not computed yet answers 404 with `missing: true`, so a view can say so instead of failing."""
from __future__ import annotations

from src.app import workspace


def _send(path):
    if not path.exists():
        return 404, {"error": f"{path.name} is not computed yet", "missing": True}, None
    return 200, path, "application/json"


def general(req):
    return _send(workspace.result_path(req.params["id"], workspace.GENERAL, req.params["kind"]))


def by_map(req):
    side = req.query.get("side")
    if side not in workspace.SIDES:
        raise ValueError("add ?side=T or ?side=CT")
    return _send(workspace.result_path(req.params["id"], req.params["map"], req.params["kind"], side))


def listing(req):
    """Which results exist, so a view can tell "not computed yet" without asking for a file that is not there."""
    base = workspace.team_dir(req.params["id"]) / "results"
    if workspace.load_team(req.params["id"]) is None:
        raise FileNotFoundError(f"no team {req.params['id']!r}")
    out = {"maps": {}, "general": {}}
    for path in sorted(base.glob("*/*.json")) if base.exists() else []:
        kinds = out["general"] if path.parent.name == workspace.GENERAL else out["maps"].setdefault(path.parent.name, {})
        kinds[path.stem] = path.stat().st_size
    return 200, out, None


ROUTES = [("GET", "/teams/<id>/results", listing),
          ("GET", "/teams/<id>/results/general/<kind>", general),
          ("GET", "/teams/<id>/results/<map>/<kind>", by_map)]
