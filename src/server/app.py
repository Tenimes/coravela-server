"""Lightweight HTTP server for live macrostate recomputation.

Keeps parsed demo data in memory. The HTML frontend POSTs slider params
to /recompute, and the server re-runs the macrostates with NavMesh-based
distances, returning updated states + logs as JSON.

Usage:
    python -m src.server.app <demo.dem> [--rounds 3,7,12] [--port 8787] [--layers all] [--extra spans.json]

The heavy layers (area control, fog, side maps, Tactics) that --layers leaves out are built when the page first
asks for one (GET /layer) and kept for the session.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pandas as pd

from src import config
from src.pipeline import load_demo_bundle, DemoBundle
from src.layer1_states.engine import slim_logs
from src.layer1_states.prepared_data import PreparedData
from src.server.payload import recompute_payload
from src.server.safety import check_params, is_local_host, is_same_origin, load_params, save_params
from src.replay.builder import LayerSource, add_layer_args, build_replay_html, layer_args, page_rounds
from src.replay.layers import DEFAULT_LAYERS, LAYER_NAMES
from src.data.control import explain as control_explain
from src.layer2_round.labels import load_labels, save_round_label


# ─── Global state (set by main before server starts) ─────────────────────────

_BUNDLE: DemoBundle | None = None
_MV: pd.DataFrame | None = None
_META: pd.DataFrame | None = None
_MAP_NAME: str | None = None
_DEMO_PATH: Path | None = None
_HTML_CACHE: str | None = None
_PREP_DATA: PreparedData | None = None
_SOURCE: LayerSource | None = None  # the heavy layers, each built on first request (GET /layer) and kept
_LAYERS: frozenset[str] = DEFAULT_LAYERS   # --layers: built before the page is served (layer 1 always is: recompute)
_EXTRA: list[dict] = []            # --extra: precomputed span files for the seek bar (src/replay/layers.py)
_TEAM_DEMOS: list[Path] = []       # --with: more demos of the same map for leave-one-demo-out layer-2 readings


_STATUS = {
    "step": "booting",
    "ready": False,
}
_STARTED_AT = time.time()

from src.server.loading_page import LOADING_HTML

class RecomputeHandler(BaseHTTPRequestHandler):
    """Handles GET / (serve HTML) and POST /recompute (re-run macrostates)."""

    def log_message(self, format, *args):
        # Suppress default request logging noise
        pass

    def do_GET(self):
        path = urlparse(self.path).path
        if not is_local_host(self.headers.get("Host")):
            self._send_json({"error": "only local requests are allowed"}, 403)
            return
        if path == "/status":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            payload = {**_STATUS, "elapsed": round(time.time() - _STARTED_AT, 1)}
            self.wfile.write(json.dumps(payload).encode("utf-8"))
        elif path == "/explain":
            self._handle_explain()
        elif path == "/control":
            self._handle_control()
        elif path == "/layer":
            self._handle_layer()
        elif path == "/labels":
            self._send_json(load_labels(_DEMO_PATH.stem) if _DEMO_PATH else {"rounds": {}})
        elif path in ("/", "/index.html"):
            self._serve_html()
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        path = urlparse(self.path).path
        host = self.headers.get("Host")
        if not is_local_host(host) or not is_same_origin(self.headers.get("Origin"), host):
            self._send_json({"error": "cross-origin requests are not allowed"}, 403)
            return
        if path == "/recompute":
            self._handle_recompute()
        elif path == "/labels":
            self._handle_labels()
        else:
            self.send_response(404)
            self.end_headers()

    def _send_json(self, obj: dict, code: int = 200):
        data = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_labels(self):
        """POST /labels {round, labeller, fields, notes}: one labeller's labels for one round (labels.py)."""
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            rnd, labeller = int(body["round"]), str(body["labeller"]).strip()
            fields, notes = dict(body.get("fields", {})), str(body.get("notes", ""))
        except (json.JSONDecodeError, KeyError, ValueError, TypeError):
            self._send_json({"error": "need round, labeller and fields"}, 400)
            return
        if not labeller or len(labeller) > 40 or _DEMO_PATH is None:
            self._send_json({"error": "a labeller name (up to 40 characters) is required"}, 400)
            return
        try:
            self._send_json(save_round_label(_DEMO_PATH.stem, rnd, labeller, fields, notes[:2000]))
        except ValueError as exc:
            self._send_json({"error": str(exc)}, 400)

    def _handle_explain(self):
        """GET /explain?round=3&slot=T_1&t=12.4 -> every explainable algorithm evaluated at that tick."""
        q = parse_qs(urlparse(self.path).query)
        try:
            rnd, slot, t = int(q["round"][0]), q["slot"][0], float(q["t"][0])
        except (KeyError, ValueError, IndexError):
            self._send_json({"error": "need round, slot and t"}, 400)
            return
        result = _PREP_DATA.explain(rnd, slot, t) if _PREP_DATA is not None else None
        if result is None:
            self._send_json({"error": "no data for that player-round (recompute not done yet?)"}, 404)
            return
        self._send_json(result)

    def _handle_control(self):
        """GET /control?round=3&t=12.4&area=Middle -> why that area has its control label then."""
        q = parse_qs(urlparse(self.path).query)
        try:
            rnd, t, area = int(q["round"][0]), float(q["t"][0]), q["area"][0]
        except (KeyError, ValueError, IndexError):
            self._send_json({"error": "need round, t and area"}, 400)
            return
        result = control_explain(_BUNDLE, rnd, t, area) if _BUNDLE is not None else None
        if result is None:
            self._send_json({"error": "no control for that round or area"}, 404)
            return
        self._send_json(result)

    def _handle_layer(self):
        """GET /layer?name=fog -> that layer's part of the page ({"rounds": {round: {key: value}}, "data": {...}}),
        built on the first request and kept (LayerSource), for a page served without it."""
        name = parse_qs(urlparse(self.path).query).get("name", [""])[0]
        if name not in LAYER_NAMES or name == "macro":
            self._send_json({"error": f"no such layer: {name!r}"}, 400)
            return
        if _SOURCE is None:
            self._send_json({"error": "the demo is still loading"}, 503)
            return
        t0 = time.perf_counter()
        try:
            part = _SOURCE.layer(name, page_rounds(_MV, _META))
        except Exception as exc:
            print(f"[server] layer {name} failed: {type(exc).__name__}: {exc}")
            self._send_json({"error": f"{name} could not be built: {type(exc).__name__}: {exc}"}, 500)
            return
        print(f"[server] layer {name} ready in {time.perf_counter() - t0:.1f}s")
        self._send_json(part)

    def _serve_html(self):
        data = (LOADING_HTML if _HTML_CACHE is None else _HTML_CACHE).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_recompute(self):
        global _PREP_DATA
        try:
            params = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        except json.JSONDecodeError:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b"Invalid JSON")
            return
        errors = check_params(params)
        if errors:
            self._send_json({"error": "bad slider values", "details": errors}, 400)
            return

        t0 = time.perf_counter()
        if _PREP_DATA is None:
            _PREP_DATA = PreparedData(_BUNDLE if _BUNDLE is not None else _MV, _MAP_NAME)
        mv_result, logs = _PREP_DATA.recompute(params=params)
        elapsed = time.perf_counter() - t0
        _save_params(params)                  # only sliders that recomputed are kept for the next start

        from src.data.nav_manager import NavManager
        cache = NavManager.cache_stats()
        # logs are slimmed: the panel fetches criteria per tick from /explain
        payload = recompute_payload(mv_result, slim_logs(logs), elapsed, cache)
        self._send_json(payload)
        total_logs = sum(len(r["logs"]) for r in payload["rounds"])
        print(f"[server] Recompute done in {elapsed:.2f}s — {total_logs} logs | cache: {cache['area_cache_size']} areas, {cache['path_cache_size']} paths")


_PARAMS_FILE = config.OUTPUT_DIR / "macrostate_params.json"


def _save_params(params: dict):
    """Persist current slider params (timestamped backups, never replaced by an empty set)."""
    save_params(params, _PARAMS_FILE)


def _load_params() -> dict | None:
    """Load previously saved params, or None if not found or holding bad values (then config defaults apply)."""
    saved = load_params(_PARAMS_FILE)
    if saved is not None and check_params(saved):
        print(f"[server] Ignoring {_PARAMS_FILE}: {'; '.join(check_params(saved))}")
        return None
    return saved


def _set_progress(cur: int, tot: int):
    _STATUS["prog_cur"] = cur
    _STATUS["prog_tot"] = tot
    _STATUS["prog_unit"] = "Round"


def _prep_status(step: str, cur: int | None, tot: int | None) -> None:
    """PreparedData's slow steps (view tracing: one pass per view ray direction)."""
    _STATUS["step"] = step
    if cur is None:
        for k in ("prog_cur", "prog_tot", "prog_unit"):
            _STATUS.pop(k, None)
    else:
        _STATUS.update(prog_cur=cur, prog_tot=tot, prog_unit="Pass")


def _generate_html():
    """Generate initial HTML using saved params (if any) or config defaults."""
    global _HTML_CACHE

    saved_params = _load_params()
    if saved_params:
        print(f"[server] Using saved params from {_PARAMS_FILE}")
    else:
        print("[server] No saved params, using config.py defaults")

    _STATUS["step"] = "computing_states"
    _STATUS.pop("prog_cur", None)
    _STATUS.pop("prog_tot", None)
    print("[macrostate] Computing macrostates...")
    mv_computed, logs = _PREP_DATA.recompute(params=saved_params, progress_cb=_set_progress)

    _STATUS["step"] = "building_html"
    _STATUS.pop("prog_cur", None)
    _STATUS.pop("prog_tot", None)
    print("[replay] Building HTML...")
    # The live page gets slim logs (criteria come from /explain); the saved static copy keeps everything.
    _HTML_CACHE = build_replay_html(
        _BUNDLE,
        mv=mv_computed, meta=_META, logs=slim_logs(logs), map_name=_MAP_NAME,
        saved_params=saved_params, progress_cb=_set_progress, layers=_LAYERS, extra=_EXTRA, source=_SOURCE, lazy=True
    )
    _STATUS["ready"] = True
    print(f"[server] HTML ready ({len(_HTML_CACHE) // 1024} KB); writing the full static copy in the background")
    threading.Thread(target=_write_static_copy, args=(mv_computed, logs, saved_params), daemon=True).start()


def _write_static_copy(mv, logs: list[dict], saved_params: dict | None) -> None:
    """Build the offline replay with full debug data and save it next to the demo."""
    try:
        html = build_replay_html(_BUNDLE, mv=mv, meta=_META,
                                 logs=logs, map_name=_MAP_NAME, saved_params=saved_params, layers=_LAYERS,
                                 extra=_EXTRA, source=_SOURCE)
        out_file = _DEMO_PATH.parent / f"{_DEMO_PATH.stem}_macrostate_replay.html"
        out_file.write_text(html, encoding="utf-8")
        print(f"[server] static copy saved to {out_file} ({len(html) // 1024} KB)")
    except Exception as exc:
        print(f"[server] could not save the static copy: {exc}")


def load_data(demo_path: Path, rounds: list[int] | None):
    global _BUNDLE, _MV, _META, _MAP_NAME, _PREP_DATA, _SOURCE

    def _status_cb(step: str):
        _STATUS["step"] = step
        if step == "events_cached":
            _STATUS["events_cached"] = True

    print(f"[bundle] Loading {demo_path.name} bundle...")
    _BUNDLE = load_demo_bundle(demo_path, rounds=rounds, status_cb=_status_cb)
    _MV = _BUNDLE.mv
    _META = _BUNDLE.meta
    _MAP_NAME = _BUNDLE.map_name
    print(f"[bundle] Ready: {len(_MV)} samples, {len(_META)} rounds, map={_MAP_NAME}")
    _STATUS.update(map=_MAP_NAME, rounds=len(_META), samples=len(_MV))

    _STATUS["step"] = "preparing_data"
    _PREP_DATA = PreparedData(_BUNDLE, status_cb=_prep_status)

    _SOURCE = LayerSource(_BUNDLE, team_demos=_TEAM_DEMOS)
    for name in sorted(_LAYERS - {"macro"}):       # asked for up front; the others wait for the page (GET /layer)
        _prep_status(f"building_{name}", None, None)
        print(f"[{name}] Building...")
        _SOURCE.layer(name, page_rounds(_MV, _META))

    # Generate initial HTML
    _generate_html()



def _load_in_background(demo_path: Path, rounds: list[int] | None):
    """Thread target: surface a failure on the loading page instead of hanging forever."""
    try:
        load_data(demo_path, rounds)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        _STATUS["error"] = f"{type(exc).__name__}: {exc}"


def main():
    global _DEMO_PATH, _LAYERS

    parser = argparse.ArgumentParser(
        description="Macrostate replay server with live NavMesh recomputation"
    )
    parser.add_argument("demo", type=Path, help="Path to .dem file")
    parser.add_argument("--rounds", type=str, default=None,
                        help="Comma-separated round indices (e.g. '3,7,12')")
    parser.add_argument("--port", type=int, default=8787,
                        help="HTTP port (default: 8787)")
    parser.add_argument("--no-browser", action="store_true",
                        help="Don't auto-open browser")
    parser.add_argument("--with", dest="team_demos", type=Path, nargs="*", default=[],
                        help="more demos of the same map: layer 2 reads this demo with a fit on those (leave-one-demo-out)")
    add_layer_args(parser)
    args = parser.parse_args()

    if not args.demo.exists():
        print(f"ERROR: Demo file not found: {args.demo}", file=sys.stderr)
        sys.exit(1)
    layers, _EXTRA[:] = layer_args(parser, args)
    _LAYERS = layers | {"macro"}          # the server exists to recompute layer 1

    rounds = None
    if args.rounds:
        rounds = [int(r.strip()) for r in args.rounds.split(",")]

    _DEMO_PATH = args.demo
    _TEAM_DEMOS[:] = args.team_demos
    _STATUS["demo"] = args.demo.name

    # Start heavy background parsing
    threading.Thread(target=_load_in_background, args=(args.demo, rounds), daemon=True).start()

    # Start server
    server = ThreadingHTTPServer(("127.0.0.1", args.port), RecomputeHandler)
    url = f"http://127.0.0.1:{args.port}"
    print(f"\n[server] Listening on {url}")
    print("[server] Press Ctrl+C to stop\n")

    if not args.no_browser:
        webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[server] Shutting down.")
        server.shutdown()


if __name__ == "__main__":
    main()
