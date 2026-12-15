"""The Ask chat's saved conversations, one file each under the team (<team>/chats/<cid>.json), so a coach can go back
to an earlier one after the tab is closed.

    GET    /api/teams/<id>/chats         -> {chats: [{id, title, updated, questions}]}, newest first
    GET    /api/teams/<id>/chats/<cid>   -> {id, title, updated, turns}
    PUT    /api/teams/<id>/chats/<cid>   body {turns: [{role, content, ...}]}: the whole conversation, replacing the file
    DELETE /api/teams/<id>/chats/<cid>   -> {deleted: true}

The turns are the page's own (views/ask.js: each answer with its response, so a reopened answer draws its cards
again); the title is the first question."""
from __future__ import annotations

import json
import time
from pathlib import Path

from src.app import workspace

TURNS_MAX = 2000             # turns in one conversation: only stops a runaway request
TITLE_CHARS = 90             # the list shows the first question cut to this


def _dir(team: str) -> Path:
    if workspace.load_team(team) is None:
        raise FileNotFoundError(f"no team {team!r}")
    user = workspace.viewer_name()      # a logged-in user keeps his own chats; others never see them
    return workspace.team_dir(team) / "chats" / (f"user_{workspace.safe(user)}" if user else "")


def _path(team: str, cid: str) -> Path:
    return _dir(team) / f"{workspace.safe(cid)}.json"


def _title(turns: list[dict]) -> str:
    first = next((t.get("content") or "" for t in turns if t.get("role") == "user"), "")
    first = " ".join(str(first).split())
    return first if len(first) <= TITLE_CHARS else first[:TITLE_CHARS - 1].rstrip() + "…"


def list_chats(req):
    """GET /teams/<id>/chats: every saved conversation, newest first."""
    out = []
    folder = _dir(req.params["id"])
    for path in folder.glob("*.json") if folder.exists() else []:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        out.append({"id": path.stem, "title": doc.get("title") or "", "updated": doc.get("updated") or 0,
                    "questions": sum(1 for t in doc.get("turns") or [] if t.get("role") == "user")})
    out.sort(key=lambda c: c["updated"], reverse=True)
    return 200, {"chats": out}, None


def get_chat(req):
    """GET /teams/<id>/chats/<cid>: one conversation."""
    path = _path(req.params["id"], req.params["cid"])
    if not path.exists():
        raise FileNotFoundError("no such conversation")
    doc = json.loads(path.read_text(encoding="utf-8"))
    return 200, {"id": path.stem, **doc}, None


def put_chat(req):
    """PUT /teams/<id>/chats/<cid> with {turns}: saves the conversation (a new id makes a new one)."""
    body = req.json()
    turns = body.get("turns") if isinstance(body, dict) else None
    if not isinstance(turns, list) or not turns or len(turns) > TURNS_MAX or not all(
            isinstance(t, dict) and t.get("role") in ("user", "assistant") and isinstance(t.get("content"), str)
            for t in turns):
        raise ValueError("expected {turns: [{role: user|assistant, content}, ...]}")
    path = _path(req.params["id"], req.params["cid"])
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {"title": _title(turns), "updated": time.time(), "turns": turns}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc), encoding="utf-8")
    tmp.replace(path)
    return 200, {"id": path.stem, "title": doc["title"], "updated": doc["updated"]}, None


def delete_chat(req):
    """DELETE /teams/<id>/chats/<cid>."""
    path = _path(req.params["id"], req.params["cid"])
    if not path.exists():
        raise FileNotFoundError("no such conversation")
    path.unlink()
    return 200, {"deleted": True}, None


ROUTES = [("GET", "/teams/<id>/chats", list_chats), ("GET", "/teams/<id>/chats/<cid>", get_chat),
          ("PUT", "/teams/<id>/chats/<cid>", put_chat), ("DELETE", "/teams/<id>/chats/<cid>", delete_chat)]
