"""Demos sent to the app: a multipart upload streamed to disk part by part (a demo is 300-550 MB, an archive of a
match more: nothing sits in memory whole), or a JSON list of demo files already on this machine ({"paths": [...]}:
referenced, not copied; config.APP_LOCAL_PATHS).

An upload is hostile until proven otherwise. Before a byte is read: the jobs waiting, the uploads streaming at once,
the size (Content-Length, required), the team's disk quota and the disk's free space. While reading: a part's
headers are bounded, the body must end with the closing delimiter exactly at Content-Length (anything shorter is a cut
off upload, refused whole), and each file is kept only when its first bytes are a CS2 demo or an archive or compressed
file, whatever its name (src/app/pipeline/demo_header.sniff); the rest is skipped and reported. Files are written
under numbered names in the job's folder: no name from the request ever reaches the disk. What the archives hold is
unpacked later, in the job (src/app/pipeline/unpack.py)."""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import threading
from pathlib import Path

from src import config
from src.app import workspace
from src.app.errors import HttpError
from src.app.pipeline import demo_header, jobs, teams
from src.app.pipeline.sink import Sink

CHUNK = 1 << 20
FIELD_MAX = 4096          # a text field longer than this is dropped
EPILOGUE_MAX = 1024       # bytes allowed after the closing delimiter (browsers send a CRLF)
_STREAMING = threading.BoundedSemaphore(config.APP_UPLOAD_MAX_CONCURRENT)
_SNIFF_WHY = {"csgo": "a CS:GO demo, not CS2"}


class Cut(ValueError):
    """The body ended before its Content-Length or without its closing delimiter."""


def boundary(content_type: str) -> bytes:
    m = re.search(r'boundary="?([^";]+)"?', content_type or "")
    if not m or not content_type.lower().startswith("multipart/form-data") or len(m.group(1)) > 200:
        raise ValueError("send the demos as multipart/form-data")
    return m.group(1).encode("latin-1")


class _Body:
    """The request body, read in chunks and never past its length; the stream ending early is a cut-off upload."""

    def __init__(self, stream, length: int):
        self.stream, self.left = stream, length

    def read(self, n: int = CHUNK) -> bytes:
        if self.left <= 0:
            raise Cut("the upload was cut off")
        try:
            data = self.stream.read(min(n, self.left))
        except (TimeoutError, ConnectionError) as exc:
            raise Cut("the upload was cut off (the connection stalled or dropped)") from exc
        if not data:
            raise Cut("the upload was cut off")
        self.left -= len(data)
        return data


class _Part:
    """One file part being received: its first bytes are held until they tell what the file is, then it is written
    (a demo or an archive) or dropped."""

    def __init__(self, dest: Path, index: int, name: str, limit: int):
        self.dest, self.index, self.name, self.limit = dest, index, name, limit
        self.head = bytearray()
        self.sink: Sink | None = None
        self.kind: str | None = None
        self.decided = False

    def feed(self, data: bytes) -> None:
        if not self.decided:
            self.head += data
            if len(self.head) < demo_header.SNIFF_BYTES:
                return
            data = self._decide()
        if self.sink is not None and data:
            self.sink.write(data)

    def _decide(self) -> bytes:
        self.decided = True
        self.kind = demo_header.sniff(bytes(self.head))
        if self.kind in ("demo", *demo_header.ARCHIVES):
            self.sink = Sink(self.dest / f"{self.index:03d}", self.limit)
        data, self.head = bytes(self.head), bytearray()
        return data

    def finish(self) -> dict:
        if not self.decided:
            self.feed(self._decide())
        if self.sink is None:
            return {"name": self.name, "kind": self.kind}
        self.sink.close()
        return {"name": self.name, "kind": self.kind, "path": self.sink.path.name, "size": self.sink.size,
                "sha256": self.sink.sha.hexdigest()}

    def drop(self) -> None:
        if self.sink is not None:
            self.sink.discard()


def save_multipart(stream, length: int, content_type: str, dest: Path) -> dict:
    """{files: [{name, kind, path, size, sha256}], skipped: [{name, why}], rejected: [{name, why}], fields: {name:
    text}}: every file part that is a demo or an archive, written to `dest`; the others reported, not written."""
    delim = b"--" + boundary(content_type)
    dest.mkdir(parents=True, exist_ok=True)
    body, buf = _Body(stream, length), bytearray()
    out: dict = {"files": [], "skipped": [], "rejected": [], "fields": {}}
    _fill_until(body, buf, delim, config.APP_UPLOAD_HEADER_MAX)
    del buf[:buf.index(delim) + len(delim)]
    for index in range(config.APP_UPLOAD_MAX_PARTS + 1):
        while len(buf) < 2:
            buf += body.read()
        if buf.startswith(b"--"):
            return _closing(body, buf, out)
        if index == config.APP_UPLOAD_MAX_PARTS:
            raise ValueError(f"the upload has more than {config.APP_UPLOAD_MAX_PARTS} parts")
        _fill_until(body, buf, b"\r\n\r\n", config.APP_UPLOAD_HEADER_MAX)
        cut = buf.index(b"\r\n\r\n")
        head = bytes(buf[:cut]).decode("utf-8", "replace")
        del buf[:cut + 4]
        _one_part(body, buf, delim, head, dest, index, length, out)
    raise ValueError("the upload has too many parts")


def _fill_until(body: _Body, buf: bytearray, mark: bytes, limit: int) -> None:
    while mark not in buf:
        if len(buf) > limit:
            raise ValueError("a part's headers are too long")
        buf += body.read()


def _closing(body: _Body, buf: bytearray, out: dict) -> dict:
    """After the closing delimiter: at most a short epilogue, and the body must end exactly at its length."""
    extra = len(buf) - 2
    while body.left > 0:
        extra += len(body.read())
        if extra > EPILOGUE_MAX:
            raise ValueError("unexpected data after the upload's end")
    return out


def _one_part(body: _Body, buf: bytearray, delim: bytes, head: str, dest: Path, index: int, limit: int,
              out: dict) -> None:
    """Stream one part's body up to the next delimiter into its file (or field, or nowhere)."""
    filename = _disposition(head, "filename")
    field = _disposition(head, "name") if filename is None else None
    part = _Part(dest, index, display_name(filename), limit) if filename is not None else None
    end = b"\r\n" + delim
    text = bytearray()
    try:
        while True:
            i = buf.find(end)
            take = i if i >= 0 else max(0, len(buf) - (len(end) - 1))     # a delimiter may straddle two reads
            chunk = bytes(buf[:take])
            del buf[:take]
            if part is not None:
                part.feed(chunk)
            elif field is not None and len(text) <= FIELD_MAX:
                text += chunk
            if i >= 0:
                del buf[:len(end)]
                break
            buf += body.read()
    except BaseException:
        if part is not None:
            part.drop()
        raise
    if part is not None:
        _report(out, part.finish())
    elif field is not None and len(text) <= FIELD_MAX:
        out["fields"][field] = text.decode("utf-8", "replace")


def _report(out: dict, rec: dict) -> None:
    if rec.get("path"):
        out["files"].append(rec)
    elif rec["kind"] in _SNIFF_WHY:
        out["rejected"].append({"name": rec["name"], "why": _SNIFF_WHY[rec["kind"]]})
    elif rec["name"].lower().endswith(".dem"):
        out["rejected"].append({"name": rec["name"], "why": "not a CS2 demo (wrong header)"})
    else:
        out["skipped"].append({"name": rec["name"], "why": "not a demo or an archive"})


def _disposition(head: str, key: str) -> str | None:
    line = next((x for x in head.split("\r\n") if x.lower().startswith("content-disposition:")), "")
    m = re.search(rf'(?:^|;)\s*{key}="([^"]*)"', line.split(":", 1)[-1], re.I)
    return m.group(1) if m else None


def display_name(raw: str | None) -> str:
    """A name from a request or an archive, for the job's log only: its last segment, printable, at most 120
    characters. Never used as a path."""
    name = re.split(r"[\\/]", raw or "")[-1]
    name = "".join(c for c in name if c.isprintable()).strip()
    return (name[:117] + "...") if len(name) > 120 else (name or "(no name)")


def local_paths(paths: list) -> list[Path]:
    """Demo files on this machine (absolute, or relative to the repository), each checked to be a CS2 demo."""
    if not config.APP_LOCAL_PATHS:
        raise HttpError(403, "demos on the server's disk cannot be referenced here; upload them")
    if not isinstance(paths, list) or not paths:
        raise ValueError("give a non-empty list of demo paths")
    out = []
    for p in paths:
        path = Path(str(p))
        path = path if path.is_absolute() else config.BASE_DIR / path
        if path.suffix.lower() != ".dem" or not path.is_file():
            raise ValueError(f"not a demo file: {p}")
        with open(path, "rb") as f:
            if demo_header.sniff(f.read(demo_header.SNIFF_BYTES)) != "demo":
                raise ValueError(f"not a CS2 demo: {p}")
        out.append(Path(os.path.abspath(path)))        # not resolved: a data/ symlink stays data/
    return out


@contextlib.contextmanager
def admitted(req, team_id: str | None):
    """Refuse an upload before reading it (the jobs waiting, uploads at once, its size, the quota, the free disk),
    and hold one of the streaming slots while it is read."""
    run = jobs.runner()            # exists before any upload folder: its start-up sweep never removes one in flight
    if run.active_count() >= config.APP_JOB_MAX_ACTIVE or \
            (team_id and run.active_count(team_id) >= config.APP_JOB_MAX_ACTIVE_PER_TEAM):
        raise HttpError(429, "too many jobs are waiting; try again when the current ones have finished")
    if (req.headers.get("Content-Type") or "").startswith("application/json"):
        yield
        return
    if req.length <= 0:
        raise HttpError(411, "the upload needs a Content-Length")
    if req.length > config.APP_UPLOAD_MAX_BYTES:
        raise HttpError(413, f"the upload is larger than {config.APP_UPLOAD_MAX_BYTES / 1024 ** 3:.0f} GB")
    used = teams.disk_used(team_id) + run.uploads_bytes(team_id) if team_id else 0
    if used + req.length > config.APP_TEAM_QUOTA_BYTES:
        raise HttpError(413, f"the team's disk quota would be exceeded ({used / 1024 ** 3:.1f} of "
                             f"{config.APP_TEAM_QUOTA_BYTES / 1024 ** 3:.0f} GB used)")
    root = workspace.root()
    root.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(root).free - req.length < config.APP_DISK_RESERVE_BYTES:
        raise HttpError(507, "the server is low on disk space; try again later")
    if not _STREAMING.acquire(blocking=False):
        raise HttpError(429, "other uploads are being received; try again in a moment")
    try:
        yield
    finally:
        _STREAMING.release()


def receive(req, dest: Path) -> dict:
    """The job payload for a request's demos: {"uploads": dir} for an upload (its manifest.json lists the files kept
    and dropped), {"refs": [...]} for local paths, with the team `name` when one was given."""
    ctype = req.headers.get("Content-Type") or ""
    if ctype.startswith("application/json"):
        body = req.json() or {}
        payload, name = {"refs": [str(p) for p in local_paths(body.get("paths"))]}, body.get("name")
    else:
        got = save_multipart(req.stream, req.length, ctype, dest / "in")
        if not got["files"]:
            dropped = [f"{x['name']} ({x['why']})" for x in got["skipped"] + got["rejected"]]
            raise ValueError("no demo or archive in the upload" + (f": {', '.join(dropped[:5])}" if dropped else ""))
        teams.write_json(dest / "manifest.json", {k: got[k] for k in ("files", "skipped", "rejected")})
        payload, name = {"uploads": str(dest)}, got["fields"].get("name")
    if isinstance(name, str) and name.strip():
        payload["name"] = name.strip()[:64]
    return payload


def receive_or_clean(req, dest: Path) -> dict:
    """`receive`, leaving nothing on disk when the request is refused."""
    try:
        return receive(req, dest)
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise


def manifest(upload_dir: Path) -> dict:
    return json.loads((upload_dir / "manifest.json").read_text(encoding="utf-8"))
