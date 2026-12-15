"""The app's login: named, temporary users set from the command line, no sign-up, each with a display name and the
teams he may see. When the workspace (or a served bundle) holds at least one user in `users.json`, every request
needs one (src/app/server.py): the page's login form gives a session cookie (`sessions.json`, the token's hash
only), HTTP Basic is still taken for tools. An expired user is refused. A user's `teams` (None: every team the
workspace shows) bound what he sees: server.py sets them per request (workspace.set_viewer), so a team outside them
answers 404 on every route, as a team outside a bundle's client does. The files hold salted PBKDF2 hashes and expiry
days, never a password; a bundle never carries them (src/app/publish.py writes only its own files), so a new upload
keeps the server's users and their sessions.

    python -m src.app.users add NAME [--days 30] [--password PW] [--name "Full name"] [--teams ic,heroic] [--workspace DIR]
    python -m src.app.users teams NAME ic,heroic | all [--workspace DIR]
    python -m src.app.users remove NAME [--workspace DIR]
    python -m src.app.users list [--workspace DIR]

Changes apply on the next request, no restart: the server re-reads the file when it changes and remembers a header it
already checked (PBKDF2 is slow on purpose; the page loads dozens of files)."""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from datetime import date, timedelta
from pathlib import Path

from src import config
from src.app import workspace

_LOCK = threading.Lock()
_GUESS = threading.Lock()       # failed logins wait one at a time: guessing is capped server-wide, however many connections
_SEEN: dict = {"mtime": None, "users": {}, "ok": {}}
COOKIE = "coravela_session"


def path() -> Path:
    return workspace.root() / config.APP_USERS_FILE


def _sessions_path() -> Path:
    return workspace.root() / config.APP_SESSIONS_FILE


def _hash(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, config.APP_USERS_PBKDF2_ROUNDS).hex()


def _read(p: Path) -> dict:
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(p: Path, data: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def load() -> dict[str, dict]:
    """name -> {salt, hash, expires (ISO day or None), name (display), teams (ids or None: all)}."""
    return _read(path())


def _active(u: dict) -> bool:
    return not u.get("expires") or date.fromisoformat(u["expires"]) >= date.today()


def _refresh() -> None:
    try:
        mtime = path().stat().st_mtime
    except OSError:
        mtime = None
    with _LOCK:
        if mtime != _SEEN["mtime"]:
            _SEEN.update(mtime=mtime, users=load() if mtime is not None else {}, ok={})


def required() -> bool:
    """True when the workspace has users, so every request needs a login."""
    _refresh()
    return bool(_SEEN["users"])


def profile(name: str | None) -> dict | None:
    """An active user's public profile {username, name, teams}, None for an unknown or expired one."""
    _refresh()
    u = _SEEN["users"].get(name) if name else None
    if not u or not _active(u):
        return None
    return {"username": name, "name": u.get("name") or name, "teams": u.get("teams"), "expires": u.get("expires")}


def verify(name: str, password: str) -> bool:
    """`password` is `name`'s and he is active."""
    _refresh()
    u = _SEEN["users"].get(name)
    return bool(u) and _active(u) and hmac.compare_digest(_hash(password, bytes.fromhex(u["salt"])), u["hash"])


def check(authorization: str | None) -> str | None:
    """The user an `Authorization: Basic` header logs in as, or None (no header, unknown, wrong password, expired)."""
    if not authorization or not authorization.startswith("Basic "):
        return None
    _refresh()
    key = hashlib.sha256(authorization.encode("utf-8")).hexdigest()
    name = _SEEN["ok"].get(key)
    if name is None:
        try:
            name, _, given = base64.b64decode(authorization[6:], validate=True).decode("utf-8").partition(":")
        except (ValueError, UnicodeDecodeError):
            return None
        if not verify(name, given):
            return None
        with _LOCK:
            _SEEN["ok"][key] = name
    return name if profile(name) else None


def refuse() -> None:
    """A failed login's pause (config.APP_LOGIN_FAIL_PAUSE_SEC), taken one at a time across the server, whether the
    password came through the login form or an Authorization header."""
    with _GUESS:
        time.sleep(config.APP_LOGIN_FAIL_PAUSE_SEC)


def _token_key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def login(name: str, password: str) -> str | None:
    """A new session token for `name` when the password is his, else None. Expired sessions are dropped here."""
    if not verify(name, password):
        return None
    token, now = secrets.token_urlsafe(32), time.time()
    with _LOCK:
        sessions = {k: s for k, s in _read(_sessions_path()).items() if s.get("until", 0) > now}
        sessions[_token_key(token)] = {"user": name, "until": now + config.APP_SESSION_DAYS * 86400}
        _write(_sessions_path(), sessions)
    return token


def session_user(token: str | None) -> str | None:
    """The active user a session token belongs to, or None."""
    if not token:
        return None
    s = _read(_sessions_path()).get(_token_key(token))
    if not s or s.get("until", 0) <= time.time():
        return None
    return s["user"] if profile(s.get("user")) else None


def logout(token: str | None) -> None:
    if not token:
        return
    with _LOCK:
        sessions = _read(_sessions_path())
        if sessions.pop(_token_key(token), None) is not None:
            _write(_sessions_path(), sessions)


def _teams(arg: str | None) -> list[str] | None:
    """'ic,heroic' -> ['ic', 'heroic']; 'all' or empty -> None (every team)."""
    if not arg or arg.strip().lower() == "all":
        return None
    return [workspace.safe(t.strip()) for t in arg.split(",") if t.strip()]


def add(name: str, days: int | None, password: str | None, display: str | None = None,
        teams: list[str] | None = None) -> str:
    """Set `name`'s password (a new random one when None), valid `days` days from today (None: no expiry), his
    display name and teams (None: all); returns the password."""
    try:
        workspace.safe(name)        # a plain name: it also names his chat files
    except ValueError:
        raise SystemExit("a user name is letters, digits, _ . - (no spaces)") from None
    pw = password or secrets.token_urlsafe(9)
    salt = secrets.token_bytes(16)
    users = load()
    users[name] = {"salt": salt.hex(), "hash": _hash(pw, salt), "name": display or name, "teams": teams,
                   "expires": (date.today() + timedelta(days=days)).isoformat() if days is not None else None}
    _write(path(), users)
    return pw


def main(argv: list[str] | None = None) -> int:
    ws = argparse.ArgumentParser(add_help=False)
    ws.add_argument("--workspace", default=str(workspace.DEFAULT_ROOT), help="the workspace or served bundle folder")
    ap = argparse.ArgumentParser(prog="python -m src.app.users", description="The app's temporary users.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", parents=[ws], help="add a user or set a new password")
    a.add_argument("name")
    a.add_argument("--days", type=int, default=config.APP_USERS_DAYS, help="days the login works (0: no expiry)")
    a.add_argument("--password", help="this password instead of a random one")
    a.add_argument("--name", dest="display", help="the name the page shows (default: the user name)")
    a.add_argument("--teams", help="the team ids he sees, comma separated (default: all)")
    t = sub.add_parser("teams", parents=[ws], help="set the teams a user sees")
    t.add_argument("name")
    t.add_argument("teams", help="team ids, comma separated, or all")
    sub.add_parser("remove", parents=[ws], help="remove a user").add_argument("name")
    sub.add_parser("list", parents=[ws], help="the users, their teams and expiry")
    args = ap.parse_args(argv)
    workspace.set_root(args.workspace)
    users = load()
    if args.cmd == "add":
        teams = _teams(args.teams)
        pw = add(args.name, args.days or None, args.password, args.display, teams)
        print(f"{args.name}: password {pw} ({'no expiry' if not args.days else f'{args.days} days'}; "
              f"teams {', '.join(teams) if teams else 'all'}), in {path()}")
    elif args.cmd == "teams":
        if args.name not in users:
            raise SystemExit(f"no user {args.name}")
        users[args.name]["teams"] = _teams(args.teams)
        _write(path(), users)
        print(f"{args.name}: teams {args.teams}")
    elif args.cmd == "remove":
        if users.pop(args.name, None) is None:
            raise SystemExit(f"no user {args.name}")
        _write(path(), users)
        print(f"removed {args.name}" + ("" if users else ": no users left, the app needs no login"))
    else:
        for name, u in sorted(users.items()):
            when = "expired " if not _active(u) else ""
            print(f"{name} ({u.get('name') or name}): {when}{'until ' + u['expires'] if u.get('expires') else 'no expiry'}"
                  f"; teams {', '.join(u['teams']) if u.get('teams') else 'all'}")
        if not users:
            print(f"no users in {path()}: the app needs no login")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
