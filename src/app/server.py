"""The Coravela app's local server: the page (src/app/static), the shared page code it reuses (radar, reviewer,
overlay, the theme) and the JSON API under /api, which it assembles from every module in src/app/api.

    python -m src.app [--port 8790] [--workspace workspace] [--open]
    python -m src.app --serve <bundle> [--share https://<public address>]     read-only, from a published bundle

An API module exposes `ROUTES = [(method, pattern, handler)]`. A pattern is a path under /api ("/teams/<id>"; a
leading "/api" is allowed and ignored); `<name>` matches one segment, `<path:name>` the rest of the path. A handler
takes a `Request` and returns (status, body, content type): a dict or list is sent as JSON (content type None), bytes
or str as they are, a Path as that file. Raising ValueError answers 400, FileNotFoundError 404. Of two patterns that
fit one path, the one with fewer placeholders wins ("/teams/<id>/results/general/<kind>" before ".../<map>/<kind>").

Only this machine may call it (src/server/safety.py): the Host must be a local name, and anything but a GET must come
from the app's own page (or from a client that sends no Origin). `--share` adds one https address (a tunnel's, or the
reverse proxy's in front of a server), every request then needing the password.

`--serve` serves a bundle that src/app/publish.py wrote (src/app/DEPLOY.md): read only (every write but the Ask
chat's own and the indicator comments answers 403, so no upload, job, roster or demo change), only the teams its
client.json lists (any other answers 404 on every route), and no demo is ever read (src/parsing/demo_parser.py
forbid_demo_reads: a read raises). Its answers carry an ETag; a round asked with the bundle's version (`v`) is
cached for good."""
from __future__ import annotations

import argparse
import base64
import hashlib
import os
import gzip
import importlib
import json
import mimetypes
import pkgutil
import re
import sys
import traceback
import webbrowser
from dataclasses import dataclass, field
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, unquote, urlparse

from src import config, theme
from src.app import users, workspace
from src.app.errors import HttpError
from src.parsing.demo_parser import forbid_demo_reads
from src.server.safety import is_local_host, is_same_origin, is_shared_host, password_ok, share_origin

HERE = Path(__file__).parent
STATIC = HERE / "static"
# answered without a login when the app has users: the login page, its form's POST, the tab icon (and /lib/theme/)
LOGIN_OPEN = ("/login", "/api/login", "/favicon.ico", "/lib/theme.css")
# the existing page code the app reuses, served read-only under /lib/<name>/ (never forked: one renderer)
LIB = {"replay": config.BASE_DIR / "src" / "replay", "report": config.BASE_DIR / "src" / "report",
       "viewer": config.BASE_DIR / "src" / "viewer" / "static", "theme": config.BASE_DIR / "src" / "theme",
       "icons": config.ICONS_DIR}
LIB_TYPES = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png",
             ".woff2": "font/woff2", ".json": "application/json"}
ARCHIVO = config.BASE_DIR / "src" / "theme" / "fonts" / "archivo-latin-standard-normal.woff2"
GZIP_MIN = 64 * 1024
JSON_MAX = 16 * 1024 * 1024
# the writes a read-only server (--serve) still takes: the Ask chat's questions, boards and saved chats, and the
# coach's comments on the indicators
SERVE_WRITES = {("POST", "/teams/<id>/chat"), ("POST", "/teams/<id>/chat/board"), ("PUT", "/teams/<id>/chats/<cid>"),
                ("DELETE", "/teams/<id>/chats/<cid>"), ("PUT", "/indicators-comments/<team>/<map>/<kind>")}

Handler = Callable[["Request"], tuple]


@dataclass
class Request:
    """One API call: method, path, the pattern's placeholders (`params`), the query (first value of each key), the
    headers and the body (`stream` and `length` for an upload too big to hold; `body()` and `json()` read it)."""
    method: str
    path: str
    params: dict
    query: dict
    headers: object
    stream: object
    length: int
    workspace: Path
    _body: bytes | None = field(default=None, repr=False)

    def body(self) -> bytes:
        if self._body is None:
            self._body = self.stream.read(self.length) if self.length > 0 else b""
        return self._body

    def json(self):
        if self.length > JSON_MAX:
            raise ValueError("the body is too large")
        try:
            return json.loads(self.body() or b"null")
        except json.JSONDecodeError as exc:
            raise ValueError(f"the body is not JSON: {exc}") from exc


@dataclass(frozen=True)
class Route:
    method: str
    pattern: str
    regex: re.Pattern
    handler: Handler
    holes: int
    module: str


def compile_route(method: str, pattern: str, handler: Handler, module: str = "") -> Route:
    path = pattern[4:] if pattern.startswith("/api/") else pattern
    regex, holes = "", 0
    for part in re.split(r"(<(?:path:)?\w+>)", path):
        m = re.fullmatch(r"<(path:)?(\w+)>", part)
        if m:
            regex += f"(?P<{m.group(2)}>{'.+' if m.group(1) else '[^/]+'})"
            holes += 1
        else:
            regex += re.escape(part)
    return Route(method.upper(), path, re.compile(regex + "/?"), handler, holes, module)


def discover(package: str = "src.app.api") -> tuple[list[Route], list[str]]:
    """Every API module's routes, the most literal first; a module that fails to import is reported, not fatal."""
    pkg = importlib.import_module(package)
    routes, errors = [], []
    for info in sorted(pkgutil.iter_modules(pkg.__path__), key=lambda i: i.name):
        if info.name.startswith("_"):
            continue
        try:
            mod = importlib.import_module(f"{package}.{info.name}")
            routes += [compile_route(m, p, h, info.name) for m, p, h in getattr(mod, "ROUTES", [])]
        except Exception:                      # one broken module must not take the whole app down
            errors.append(f"{info.name}: {traceback.format_exc(limit=3)}")
    return sorted(routes, key=lambda r: r.holes), errors


def match(routes: list[Route], method: str, path: str) -> tuple[Route | None, dict, bool]:
    """(route, params, path_known): path_known says some route has this path under another method (405, not 404)."""
    known = False
    for r in routes:
        m = r.regex.fullmatch(path)
        if m:
            if r.method == method or (method == "HEAD" and r.method == "GET"):
                return r, {k: unquote(v) for k, v in m.groupdict().items()}, True
            known = True
    return None, {}, known


# ─── the app's own routes ─────────────────────────────────────────────────────

def _teams_fallback(req: Request):
    """GET /teams read straight from the workspace, for as long as no API module serves it (teams.py does)."""
    out = []
    base = workspace.teams_dir()
    for path in sorted(base.glob("*/team.json")) if base.exists() else []:
        team = workspace.load_team(path.parent.name)
        if team:
            demos = team.get("demos", [])
            out.append({"id": team.get("id", path.parent.name), "name": team.get("name", path.parent.name),
                        "tag": team.get("tag", ""), "demos": len(demos),
                        "maps": sorted({d.get("map") for d in demos if d.get("map")}), "updated": team.get("updated")})
    return 200, out, None


def _team_fallback(req: Request):
    team = workspace.load_team(req.params["id"])
    if team is None:
        raise FileNotFoundError(f"no team {req.params['id']!r}")
    return 200, team, None


FALLBACK = [compile_route("GET", "/teams", _teams_fallback, "server"),
            compile_route("GET", "/teams/<id>", _team_fallback, "server")]


def manifest(routes: list[Route], errors: list[str]) -> dict:
    """What the page needs to boot: the maps, which view and component modules exist (so it never asks for a file
    that is not there), the side colours, the game's icons and the API modules that failed to load."""
    names = lambda d: sorted(p.stem for p in (STATIC / d).glob("*.js"))       # noqa: E731
    return {"maps": workspace.maps(), "views": names("views"), "components": names("components"),
            "sides": config.SIDE_COLORS, "icons": icons(), "api_errors": [e.splitlines()[0] for e in errors],
            "routes": sorted({f"{r.method} /api{r.pattern}" for r in routes})}


def icons() -> dict:
    """The game's icons the pages draw as symbols (components/symbol.js), by the replay's keys (weapons by short name,
    gear, utility types) plus the app's own (config.SYMBOL_ICON_FILE): key -> its URL under /lib/icons/, only the files
    config.ICONS_DIR holds (a missing one: the page writes the word)."""
    have = lambda files: {k: f"/lib/icons/{stem}.svg" for k, stem in files.items()       # noqa: E731
                          if (config.ICONS_DIR / f"{stem}.svg").is_file()}
    return {"wep": have(config.WEAPON_ICON_FILE), "gear": have(config.GEAR_ICON_FILE), "util": have(config.UTIL_ICON_FILE),
            "app": have(config.SYMBOL_ICON_FILE)}


def theme_css() -> str:
    """The shared theme (Inter, Space Grotesk, the side colours as custom properties, theme.css) plus Archivo, the
    prototype's display face, all embedded: the app works offline."""
    font = base64.b64encode(ARCHIVO.read_bytes()).decode("ascii")
    face = (f'@font-face {{ font-family: "Archivo"; font-style: normal; font-weight: 100 900; font-stretch: 62% 125%; '
            f'font-display: swap; src: url(data:font/woff2;base64,{font}) format("woff2-variations"); }}')
    return theme.css() + "\n" + face


def static_file(root: Path, rel: str, types: dict | None = None) -> Path:
    """`rel` inside `root` (never outside it), of an allowed type."""
    target = (root / rel).resolve()
    if root.resolve() not in target.parents or not target.is_file():
        raise FileNotFoundError(rel)
    if types is not None and target.suffix not in types:
        raise FileNotFoundError(rel)
    return target


# ─── HTTP ─────────────────────────────────────────────────────────────────────

class AppHandler(BaseHTTPRequestHandler):
    routes: list[Route] = []
    errors: list[str] = []
    quiet = True
    share: str | None = None        # the tunnel's https origin when shared (--share), else local only
    password: str = ""              # when set, required on every request of a shared app
    serve: bool = False             # read only, from a published bundle (--serve)
    protocol_version = "HTTP/1.1"
    timeout = config.APP_UPLOAD_IDLE_SEC        # a connection silent this long is dropped (a stalled upload, a slow client)

    def log_message(self, fmt, *args):
        if not self.quiet:
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def do_GET(self): self._dispatch("GET")
    def do_HEAD(self): self._dispatch("HEAD")
    def do_POST(self): self._dispatch("POST")
    def do_PUT(self): self._dispatch("PUT")
    def do_DELETE(self): self._dispatch("DELETE")

    def _dispatch(self, method: str) -> None:
        url = urlparse(self.path)
        host, origin = self.headers.get("Host"), self.headers.get("Origin")
        if not (is_local_host(host) or (self.share and is_shared_host(host, self.share))):
            return self._send(403, {"error": "only local requests are allowed"})
        # shared: the tunnel's page is our own page too (its Origin is the tunnel's, its Host may be rewritten to ours)
        if method not in ("GET", "HEAD") and not (is_same_origin(origin, host) or (self.share and origin == self.share)):
            return self._send(403, {"error": "cross-origin request refused"})
        self.user = None
        # with users (src/app/users.py) every request logs in as one, local ones too; else a shared app's password
        if users.required():
            if url.path in LOGIN_OPEN or url.path.startswith("/lib/theme/"):
                return self._login_route(method, url.path)
            self.user = users.session_user(self._cookie()) or users.check(self.headers.get("Authorization"))
            if self.user is None and self.headers.get("Authorization"):
                users.refuse()          # a wrong password in a header waits as the form's does
            if self.user is None:
                if url.path in ("/", "/index.html"):
                    return self._redirect("/login")
                return self._send(401, {"error": "login required", "login": True})
        elif self.share and self.password and not password_ok(self.headers.get("Authorization"), self.password):
            return self._ask_password()
        workspace.set_viewer((users.profile(self.user) or {}).get("teams") if self.user else None, self.user)
        try:
            if url.path == "/api/me" and method in ("GET", "HEAD"):
                return self._send(200, self._me())
            if url.path == "/api/logout" and method == "POST":
                users.logout(self._cookie())
                return self._send(200, {"ok": True}, headers=[("Set-Cookie", self._session_cookie("", 0))])
            if url.path.startswith("/api/") or url.path == "/api":
                return self._send(*self._api(method, url), cache=self._cache(method, url))
            if method not in ("GET", "HEAD"):
                return self._send(405, {"error": "method not allowed"})
            return self._send(*self._static(url.path), cache=self._cache(method, url))
        except HttpError as exc:
            return self._send(exc.status, {"error": str(exc)})
        except FileNotFoundError as exc:
            return self._send(404, {"error": f"not found: {exc}"})
        except ValueError as exc:
            return self._send(400, {"error": str(exc)})
        except Exception:
            traceback.print_exc()
            return self._send(500, {"error": "the server failed on this request (see its console)"})
        finally:
            workspace.set_viewer(None)      # a thread serves the next connection: never carry a user's teams over

    def _cookie(self) -> str | None:
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie") or "")
        except CookieError:
            return None
        return jar[users.COOKIE].value if users.COOKIE in jar else None

    def _session_cookie(self, token: str, max_age: int) -> str:
        secure = "; Secure" if self.share and self.share.startswith("https://") else ""
        return f"{users.COOKIE}={token}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Lax{secure}"

    def _me(self) -> dict:
        """The logged-in user's profile for the page (no user: the app needs no login)."""
        p = users.profile(self.user) if self.user else None
        return {"login": users.required(), "user": p and {**p, "basic": self._cookie() is None}}

    def _redirect(self, where: str) -> None:
        self.send_response(302)
        self.send_header("Location", where)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _login_route(self, method: str, path: str) -> None:
        """What answers without a login: the login page, its theme files, and POST /api/login (name, password) ->
        the session cookie, or 401 after a pause (a guessed password costs time)."""
        if path != "/api/login":
            if method not in ("GET", "HEAD"):
                return self._send(405, {"error": "method not allowed"})
            if path == "/login":
                return self._send(200, STATIC / "login.html", "text/html; charset=utf-8")
            return self._send(*self._static(path))
        if method != "POST":
            return self._send(405, {"error": "method not allowed"})
        size = int(self.headers.get("Content-Length") or 0)
        if size > 4096:
            return self._send(413, {"error": "too large"})
        try:
            body = json.loads(self.rfile.read(size) or b"{}")
        except ValueError:
            return self._send(400, {"error": "not JSON"})
        name, password = str(body.get("username") or "").strip(), str(body.get("password") or "")
        token = users.login(name, password) if name and password else None
        if token is None:
            users.refuse()
            return self._send(401, {"error": "Wrong username or password, or the login has expired."})
        return self._send(200, {"ok": True}, headers=[
            ("Set-Cookie", self._session_cookie(token, config.APP_SESSION_DAYS * 86400))])

    def _api(self, method: str, url) -> tuple:
        path = url.path[4:] or "/"
        if path == "/app" and method in ("GET", "HEAD"):
            return 200, {**manifest(self.routes, self.errors), "read_only": self.serve}, None
        route, params, known = match(self.routes, method, path)
        if route is None:
            route, params, known2 = match(FALLBACK, method, path)
            known = known or known2
        if route is None:
            return (405, {"error": "method not allowed"}, None) if known else (404, {"error": f"no API at {url.path}"}, None)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        team = params.get("id", params.get("team", query.get("team")))
        if team is not None and not workspace.visible(team):
            return 404, {"error": f"no team {team!r}"}, None
        if self.serve and method not in ("GET", "HEAD") and (route.method, route.pattern) not in SERVE_WRITES:
            return 403, {"error": "this app is read only"}, None
        req = Request(method, path, params, query, self.headers,
                      self.rfile, int(self.headers.get("Content-Length") or 0), workspace.root())
        return route.handler(req)

    def _cache(self, method: str, url) -> str | None:
        """A read-only server's Cache-Control for a GET (each answer also gets an ETag, so a browser asks again only
        whether it changed): a round asked with the bundle's version `v` never changes (a new publish makes a new
        version); None: no-store, as the local app answers everything."""
        if not self.serve or method not in ("GET", "HEAD"):
            return None
        if url.path.startswith("/api/rounds/") and url.path != "/api/rounds/config":
            v = parse_qs(url.query).get("v", [""])[0]
            if v and v == workspace.version():
                return f"private, max-age={config.APP_SERVE_ROUND_MAX_AGE_SEC}, immutable"
        return "private, no-cache"

    def _static(self, path: str) -> tuple:
        if path in ("/", "/index.html"):
            return 200, STATIC / "index.html", "text/html; charset=utf-8"
        if path == "/lib/theme.css":
            return 200, theme_css(), "text/css; charset=utf-8"
        if path.startswith("/static/"):
            return 200, static_file(STATIC, unquote(path[len("/static/"):])), None
        parts = path.split("/", 3)
        if len(parts) == 4 and parts[1] == "lib" and parts[2] in LIB:
            return 200, static_file(LIB[parts[2]], unquote(parts[3]), LIB_TYPES), None
        if path == "/favicon.ico":
            return 200, LIB["theme"] / "mark.svg", "image/svg+xml"     # the tab icon: the mark alone, no wordmark
        raise FileNotFoundError(path)

    def _ask_password(self) -> None:
        """401 with the browser's own password prompt (HTTP Basic); the body is never read."""
        body = b'{"error":"password required"}'
        self.close_connection = self.command not in ("GET", "HEAD")
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Coravela", charset="UTF-8"')
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _not_modified(self, etag: str, cache: str) -> None:
        self.send_response(304)
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", cache)
        self.send_header("Vary", "Accept-Encoding")
        self.end_headers()

    def _send(self, status: int, body, ctype: str | None = None, cache: str | None = None,
              headers: list[tuple[str, str]] | None = None) -> None:
        if isinstance(body, Path):
            ctype = ctype or LIB_TYPES.get(body.suffix) or mimetypes.guess_type(body.name)[0] or "application/octet-stream"
            body = body.read_bytes()
        elif isinstance(body, (dict, list)) or body is None:
            body, ctype = json.dumps(body, separators=(",", ":")).encode("utf-8"), ctype or "application/json"
        elif isinstance(body, str):
            body = body.encode("utf-8")
        ctype = ctype or "application/octet-stream"
        if ctype.startswith(("text/", "application/json")) and "charset" not in ctype:
            ctype += "; charset=utf-8"
        if status >= 400 and self.command not in ("GET", "HEAD"):
            self.close_connection = True       # a refused upload's body may be unread: never parse it as a request
        etag = f'"{hashlib.sha1(body).hexdigest()[:20]}"' if cache and status == 200 else None
        if etag and etag in (self.headers.get("If-None-Match") or ""):
            return self._not_modified(etag, cache)
        self.send_response(status)
        if len(body) >= GZIP_MIN and "gzip" in (self.headers.get("Accept-Encoding") or "") and not ctype.startswith(("image/png", "font/")):
            body = gzip.compress(body, compresslevel=1)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache if etag else "no-store")
        if etag:
            self.send_header("ETag", etag)
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in headers or ():
            self.send_header(k, v)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


def make_server(port: int, root: Path | str | None = None, quiet: bool = True, share: str | None = None,
                password: str = "", serve: bool = False) -> ThreadingHTTPServer:
    """The server, bound to this machine only (port 0: any free port); `serve_forever()` runs it. `share`: one tunnel's
    (or reverse proxy's) https origin it also answers, every request then needing `password` (HTTP Basic). `serve`:
    `root` is a published bundle, served read only (module doc); shared, it needs the password."""
    if share and password and len(password) < config.APP_SHARE_PASSWORD_MIN:
        raise SystemExit(f"a shared app's password ({config.APP_SHARE_PASSWORD_ENV}) needs "
                         f"{config.APP_SHARE_PASSWORD_MIN}+ characters; leave it unset for no password")
    workspace.set_root(root or workspace.DEFAULT_ROOT)
    if share and not password and not users.required():
        if serve:
            raise SystemExit(f"a served bundle on {share} needs users (python -m src.app.users add NAME) or a "
                             f"password: set {config.APP_SHARE_PASSWORD_ENV}")
        sys.stderr.write(f"Shared at {share} WITHOUT a password: anyone with the link can use the app\n")
    if serve != workspace.served():
        raise SystemExit(f"{workspace.root()} is not a published bundle (no {workspace.CLIENT_FILE}): see src/app/DEPLOY.md"
                         if serve else f"{workspace.root()} is a published bundle: serve it with --serve")
    if serve:
        forbid_demo_reads("the app serves a published bundle and reads no demo")
    routes, errors = discover()
    for e in errors:
        sys.stderr.write(f"API module failed to load: {e}\n")
    handler = type("BoundAppHandler", (AppHandler,), {"routes": routes, "errors": errors, "quiet": quiet, "serve": serve,
                                                       "share": share_origin(share) if share else None, "password": password})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    return server


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.app", description="The Coravela app (local).")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--workspace", default=str(workspace.DEFAULT_ROOT), help="the folder of teams, demos, results, jobs")
    ap.add_argument("--serve", metavar="BUNDLE", help="serve this published bundle read only (src/app/publish.py)")
    ap.add_argument("--open", action="store_true", help="open the app in the browser")
    ap.add_argument("--verbose", action="store_true", help="log every request")
    ap.add_argument("--share", metavar="HTTPS_URL", help="also answer this public address (an ngrok URL, or the reverse "
                    "proxy's in front of a server); with "
                    f"{config.APP_SHARE_PASSWORD_ENV} set, every request needs that password")
    args = ap.parse_args(argv)
    server = make_server(args.port, args.serve or args.workspace, quiet=not args.verbose, share=args.share,
                         password=os.environ.get(config.APP_SHARE_PASSWORD_ENV, ""), serve=bool(args.serve))
    from src.app.pipeline import warm
    warm.analyst_all()          # the Ask chat's analyst data, in the background: a first lookup does not wait for it
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Coravela app on {url}  (workspace {workspace.root()})", flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
