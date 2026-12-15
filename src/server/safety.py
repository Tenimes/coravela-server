"""Guards for the local server's one state-changing endpoint (POST /recompute saves the sliders)."""
from __future__ import annotations

import base64
import hmac
import json
import math
import time
from pathlib import Path
from urllib.parse import urlparse

from src import config


def is_same_origin(origin: str | None, host: str | None) -> bool:
    """True for requests from our own page (or from non-browser clients, which send no Origin).

    A web page on another site that tries to POST to localhost carries its own Origin and is refused.
    """
    return origin is None or origin == f"http://{host}"


LOCAL_HOSTS = ("127.0.0.1", "localhost", "[::1]")


def share_origin(url: str) -> str:
    """The one outside address a shared app answers (its tunnel's, e.g. https://name.ngrok-free.app): scheme and host
    only, lower case; anything else (a path, no https) is refused, so a typo never opens more than meant."""
    u = urlparse(url.strip())
    if u.scheme != "https" or not u.hostname or (u.path not in ("", "/")) or u.query or u.username:
        raise ValueError(f"--share needs the tunnel's https address and nothing more, e.g. https://name.ngrok-free.app (got {url!r})")
    return f"https://{u.netloc.lower()}"


def is_shared_host(host: str | None, origin: str) -> bool:
    """True when the Host header names the shared address (a tunnel that forwards its own name)."""
    return bool(host) and host.lower() == urlparse(origin).netloc


def password_ok(authorization: str | None, password: str) -> bool:
    """HTTP Basic: any user name, this password (compared in constant time)."""
    if not authorization or not authorization.startswith("Basic "):
        return False
    try:
        given = base64.b64decode(authorization[6:], validate=True).decode("utf-8").partition(":")[2]
    except (ValueError, UnicodeDecodeError):
        return False
    return hmac.compare_digest(given.encode("utf-8"), password.encode("utf-8"))


def is_local_host(host: str | None) -> bool:
    """True when the request names this machine in its Host header.

    The server listens on 127.0.0.1 only, but a page on another site can point its own domain name at 127.0.0.1
    (DNS rebinding): the browser then sends that domain as Host and as Origin, so the origin check alone passes.
    Such a request still carries the foreign name in Host, so anything but a local name is refused.
    """
    if not host:
        return False
    name = host.rsplit(":", 1)[0] if not host.endswith("]") else host
    return name.lower() in LOCAL_HOSTS


def check_params(params: object) -> list[str]:
    """What is wrong with a slider set, before anything is saved or applied (empty = fine).

    Each known slider must convert to its constant's type (a finite number for numbers); unknown keys are left
    alone (apply_param_overrides ignores them). A bad value used to be saved first and crash the recompute, and
    then every later start that loaded the saved file."""
    if not isinstance(params, dict):
        return ["the body must be a JSON object of slider values"]
    errors = []
    for key, value in params.items():
        name = config.PARAM_MAP.get(key)
        if name is None or not hasattr(config, name):
            continue
        current = getattr(config, name)
        if isinstance(current, bool):
            if not isinstance(value, (bool, int)):
                errors.append(f"{key}: expected true or false")
        elif isinstance(current, (int, float)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                errors.append(f"{key}: expected a finite number")
    return errors


def save_params(params: dict, path: Path, keep: int = 20) -> bool:
    """Save slider parameters atomically, keeping timestamped copies of what they replace.

    An empty parameter set never replaces saved sliders (it can only come from a mistake, like a
    script posting {}). Returns whether the file now holds `params`.
    """
    if not params:
        return False
    new = json.dumps(params, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        old = path.read_text(encoding="utf-8")
        if old == new:
            return True
        backups = path.parent / "params_backups"
        backups.mkdir(exist_ok=True)
        (backups / f"{path.stem}_{time.strftime('%Y%m%d_%H%M%S')}_{time.time_ns() % 1_000_000:06d}.json").write_text(old, encoding="utf-8")
        for stale in sorted(backups.glob(f"{path.stem}_*.json"))[:-keep]:
            stale.unlink()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(new, encoding="utf-8")
    tmp.replace(path)
    return True


def migrate_params(params: dict) -> dict:
    """Saved sliders from older versions, translated to today's keys (the file keeps working)."""
    out = dict(params)
    margin = out.pop("lurkPostplantFarMargin", None)    # was "extra distance beyond the close distance"
    if margin is not None and "lurkPostplantMinDist" not in out:
        out["lurkPostplantMinDist"] = float(out.get("lurkPostplantCloseK", config.LURKING_T_POSTPLANT_CLOSE_K)) + float(margin)
    return out


def load_params(path: Path) -> dict | None:
    """Saved slider parameters (in today's keys), or None if missing or unreadable."""
    try:
        saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except (json.JSONDecodeError, OSError):
        return None
    return migrate_params(saved) if isinstance(saved, dict) else saved
