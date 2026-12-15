"""An upload's files turned into CS2 demos, safely (a job step: its own process, with memory and CPU limits).

    python -m src.app.pipeline.unpack <upload dir> --max-bytes N

Reads <upload dir>/manifest.json (src/app/pipeline/upload.py), writes the demos into <upload dir>/demos/ and the
report into <upload dir>/unpacked.json: {demos: [{file, path, sha256, size, mtime, source, header}], skipped: [{name,
why}], rejected: [{name, why}], duplicates: [{name, same_as}], error}.

Formats, told by their first bytes: a bare demo; .gz, .bz2, .xz, .zst (stdlib; .zst through compression.zstd, the
backports.zstd package before Python 3.14) around a demo, a tar or another archive; .zip and .tar (stdlib), .7z
(py7zr, pure Python), .rar (rarfile reads the headers itself; the data comes from unrar or bsdtar run with an
argument list, never a shell). Nested folders are fine; they are flattened.

Every entry of an archive is checked before its data is read where the format lists its entries (zip, rar, 7z), as it
comes for tar: a path that is absolute, has a drive letter or goes up (..), a link (symbolic or hard), a device, a
pipe, a socket or two entries of one name refuse the whole archive (zip slip: nothing it produced is kept), as does a
password or a split archive. Bytes are counted while they are written (src/app/pipeline/sink.py): the upload's total
and file count (over: the whole upload is refused), each archive's and member's ratio to its packed size (a bomb: the
archive is refused), one demo's size (that file is refused). An archive inside an archive is opened down to
config.APP_UNPACK_MAX_NESTING levels; deeper ones are refused. A file is kept only when its first bytes are a CS2
demo, whatever its name; others are skipped (or rejected when named .dem). Files are written under numbered names in
the output folder, then renamed to a cleaned name: an entry's own path never reaches the disk. Identical demos (by
SHA-256) are kept once. Nothing from an upload is ever run or imported."""
from __future__ import annotations

import argparse
import bz2
import contextlib
import gzip
import json
import lzma
import os
import re
import shutil
import stat
import sys
import tarfile
import threading
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

from src import config
from src.app.pipeline import demo_header
from src.app.pipeline.sink import Abort, Budget, Meter, Rejected, Sink

CHUNK = 1 << 20
_COMPRESSED = {".gz": "gz", ".bz2": "bz2", ".xz": "xz", ".zst": "zst", ".tgz": "gz"}
_EARLIEST = datetime(2023, 3, 1, tzinfo=timezone.utc).timestamp()        # CS2's first demos
_GLOB = re.compile(r"[*?\[\]]")           # a RAR tool reads a member name as a pattern


@dataclass
class Entry:
    """One archive entry: `kind` is file, dir, or what makes the archive unsafe (symlink, hard link, device, ...)."""
    name: str
    kind: str
    size: int | None
    packed: int | None
    mtime: float | None
    open: Callable


def safe_member(raw: str) -> str:
    """An entry's path, normalised ("a/b/c.dem"); Rejected when it could leave the folder it is unpacked into."""
    if not raw or any(ord(c) < 32 for c in raw):
        raise Rejected("an entry has a control character in its name")
    path = raw.replace("\\", "/")
    if path.startswith("/") or re.match(r"^[A-Za-z]:", path):
        raise Rejected(f"an entry has an absolute path ({_short(raw)})")
    parts = [p for p in path.split("/") if p not in ("", ".")]
    if ".." in parts:
        raise Rejected(f"an entry's path goes up a folder ({_short(raw)})")
    if not parts:
        raise Rejected("an entry has no name")
    return "/".join(parts)


def _short(text: str) -> str:
    text = "".join(c if c.isprintable() else "?" for c in text)
    return text if len(text) <= 80 else text[:77] + "..."


def _when(epoch: float | None) -> float | None:
    """A file time worth keeping (CS2 demos exist since 2023; none from the future)."""
    return epoch if epoch is not None and _EARLIEST <= epoch <= time.time() + 2 * 86400 else None


def final_name(rel: str) -> str:
    """The demo's file name in the team: the entry's last segment, compression suffixes off, letters, digits, _ . -
    only, ending in .dem (workspace.safe accepts it)."""
    base = rel.rsplit("/", 1)[-1]
    while Path(base).suffix.lower() in _COMPRESSED:
        base = base[:-len(Path(base).suffix)]
    base = re.sub(r"\.{2,}", ".", re.sub(r"[^A-Za-z0-9_.-]+", "_", base)).strip("._-")
    stem = base[:-4] if base.lower().endswith(".dem") else Path(base).stem      # "notes.txt" holding a demo: notes.dem
    stem = stem.strip("._-")[:100] or "demo"
    return f"{stem}.dem"


class _Prefixed:
    """A stream whose first bytes were read already (to tell what it holds), read again from the start."""

    def __init__(self, head: bytes, rest):
        self.head, self.rest = head, rest

    def read(self, n: int = -1) -> bytes:
        if self.head:
            out, self.head = (self.head, b"") if n < 0 or n >= len(self.head) else (self.head[:n], self.head[n:])
            return out
        return self.rest.read(n)


def _read_upto(stream, n: int) -> bytes:
    out = b""
    while len(out) < n:
        data = stream.read(n - len(out))
        if not data:
            break
        out += data
    return out


class Unpacker:
    """One upload's files, unpacked into `out`; what was kept, skipped, rejected and found twice."""

    def __init__(self, out: Path, budget: Budget):
        self.out, self.budget = out, budget
        self.demos: list[dict] = []
        self.skipped: list[dict] = []
        self.rejected: list[dict] = []
        self.duplicates: list[dict] = []
        self.lock = threading.Lock()
        self._n = 0
        self.out.mkdir(parents=True, exist_ok=True)

    def number(self, suffix: str) -> Path:
        with self.lock:
            self._n += 1
            return self.out / f".{self._n:05d}{suffix}"

    def report(self, what: str, name: str, why: str) -> None:
        with self.lock:
            getattr(self, what).append({"name": name, "why": why})
        print(f"{what}: {name} ({why})", flush=True)

    # ---------------------------------------------------------------- the upload's files

    def upload_file(self, path: Path, rec: dict) -> None:
        """One file of the upload (level 0): a demo as it is, an archive opened."""
        if rec["kind"] == "demo":
            self.keep_demo(path, rec["name"], rec["name"], rec["sha256"], rec["size"], None)
        else:
            self.archive(path, rec["name"], rec["kind"], 0)

    def archive(self, path: Path, name: str, kind: str, level: int) -> None:
        """Every entry of one archive; refused whole (nothing it produced kept) when it is unsafe or a bomb."""
        before = {k: len(getattr(self, k)) for k in ("demos", "skipped", "rejected", "duplicates")}
        meter = Meter(name, path.stat().st_size, config.APP_UNPACK_MAX_RATIO, config.APP_UNPACK_RATIO_FLOOR)
        nested: list[tuple[Path, str, str]] = []
        try:
            {"zip": self._zip, "tar": self._tar, "7z": self._7z, "rar": self._rar}.get(kind, self._stream)(
                path, name, kind, level, meter, nested)
        except Rejected as exc:
            self._undo(before, nested)
            return self.report("rejected", name, str(exc))
        except Abort:
            self._undo(before, nested)
            raise
        for npath, nname, nkind in nested:          # opened only once their archive was found sound
            try:
                self.archive(npath, nname, nkind, level + 1)
            finally:
                npath.unlink(missing_ok=True)

    def _undo(self, before: dict, nested: list) -> None:
        with self.lock:
            for d in self.demos[before["demos"]:]:
                Path(d["path"]).unlink(missing_ok=True)
            for key, n in before.items():
                del getattr(self, key)[n:]
        for npath, _, _ in nested:
            npath.unlink(missing_ok=True)

    # ---------------------------------------------------------------- entries, whatever the format

    def entries(self, items: Iterable[Entry], name: str, level: int, meter: Meter, nested: list,
                listed: bool) -> None:
        """Check the entries (all of them first when the format lists them), then unpack each file."""
        items = list(items) if listed else items
        if listed:
            self._check(items, name)
        seen: set[str] = set()
        for e in items:
            rel = self._entry_ok(e, name, seen)
            if rel is None:
                continue
            display = f"{name}/{rel}"
            if e.kind == "badname":
                self.report("rejected", display, "a name with * ? [ or ] cannot be read from a RAR archive")
                continue
            member = Meter(display, e.packed, config.APP_UNPACK_MAX_RATIO, config.APP_UNPACK_RATIO_FLOOR, meter)
            writer = Member(self, display, rel, e.mtime, level, member, nested)
            with e.open() as stream:
                while writer.feed(stream.read(CHUNK)):
                    pass
                while not listed and (data := stream.read(CHUNK)):      # tar would skip it by unpacking it anyway:
                    member.add(len(data))                                 # counted, so a bomb cannot hide in a skip
                    self.budget.take(len(data))
            writer.finish()

    def _check(self, items: list[Entry], name: str) -> None:
        if len([e for e in items if e.kind != "dir"]) + self.budget.files > self.budget.max_files:
            raise Abort(f"the upload holds more than {self.budget.max_files} files")
        seen: set[str] = set()
        for e in items:
            self._entry_ok(e, name, seen, count=False)
            if e.kind == "file" and e.packed and e.size and e.size > config.APP_UNPACK_RATIO_FLOOR and \
                    e.size > e.packed * config.APP_UNPACK_MAX_RATIO:      # the headers already say bomb
                raise Rejected(f"{_short(e.name)} unpacks to more than {config.APP_UNPACK_MAX_RATIO:g} times its size"
                               " (a zip bomb?)")

    def _entry_ok(self, e: Entry, name: str, seen: set[str], count: bool = True) -> str | None:
        """The entry's path when it is a file to unpack, None for a folder; Rejected when it makes the archive unsafe."""
        rel = safe_member(e.name)
        if e.kind == "dir":
            return None
        if e.kind not in ("file", "badname"):
            raise Rejected(f"it holds a {e.kind} ({_short(rel)}); links and special files are not allowed")
        if rel.lower() in seen:
            raise Rejected(f"two entries are named {_short(rel)}")
        seen.add(rel.lower())
        if count:
            self.budget.count()
        return rel

    # ---------------------------------------------------------------- formats

    def _zip(self, path: Path, name: str, kind: str, level: int, meter: Meter, nested: list) -> None:
        with open(path, "rb") as fh:
            end = zipfile._EndRecData(fh)          # the entry count, before the central directory is read
        if end and end[zipfile._ECD_ENTRIES_TOTAL] > self.budget.max_files:
            raise Abort(f"the upload holds more than {self.budget.max_files} files")
        try:
            with zipfile.ZipFile(path) as zf:
                self.entries((_zip_entry(zf, i) for i in zf.infolist()), name, level, meter, nested, listed=True)
        except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, OSError, ValueError) as exc:
            raise Rejected(f"a damaged zip archive ({_short(str(exc))})") from exc
        except NotImplementedError as exc:
            raise Rejected(f"a zip compression this server cannot read ({_short(str(exc))})") from exc

    def _tar(self, path: Path | None, name: str, kind: str, level: int, meter: Meter, nested: list,
             stream=None) -> None:
        try:
            with tarfile.open(path, mode="r|", fileobj=stream) as tf:
                self.entries((_tar_entry(tf, m) for m in tf), name, level, meter, nested, listed=False)
        except (tarfile.TarError, EOFError, OSError) as exc:
            raise Rejected(f"a damaged tar archive ({_short(str(exc))})") from exc

    def _7z(self, path: Path, name: str, kind: str, level: int, meter: Meter, nested: list) -> None:
        import py7zr
        try:
            with py7zr.SevenZipFile(path, mode="r") as sz:
                if sz.needs_password():
                    raise Rejected("a password-protected archive")
                items = [_7z_entry(f) for f in sz.files]
                self._check(items, name)
                writers = _SevenZipWriters(self, items, name, level, meter, nested)
                sz.extractall(factory=writers)
                writers.finish()
        except (Rejected, Abort):
            raise
        except Exception as exc:            # py7zr raises many types on a damaged or hostile archive
            raise Rejected(f"a damaged or unsupported 7z archive ({_short(str(exc))})") from exc

    def _rar(self, path: Path, name: str, kind: str, level: int, meter: Meter, nested: list) -> None:
        rarfile = _rarfile()
        try:
            with rarfile.RarFile(str(path)) as rf:
                if rf.needs_password():
                    raise Rejected("a password-protected archive")
                items = [_rar_entry(rf, i, path) for i in rf.infolist()]
                self.entries(items, name, level, meter, nested, listed=True)
        except rarfile.RarCannotExec as exc:
            raise Rejected("RAR archives cannot be opened on this server (it needs unrar or bsdtar)") from exc
        except (rarfile.Error, EOFError, OSError) as exc:
            raise Rejected(f"a damaged RAR archive ({_short(str(exc))})") from exc

    def _stream(self, path: Path, name: str, kind: str, level: int, meter: Meter, nested: list) -> None:
        """A single compressed file (.gz, .bz2, .xz, .zst): a demo, a tar (one archive with it: .tar.gz) or another
        archive inside."""
        try:
            with _decompressor(kind, path) as s:
                head = _read_upto(s, demo_header.SNIFF_BYTES)
                if demo_header.sniff(head) == "tar":
                    return self._tar(None, name, "tar", level, meter, nested, stream=_Prefixed(head, s))
                self.budget.count()
                inner = name[:-len(Path(name).suffix)] if Path(name).suffix.lower() in _COMPRESSED else name
                writer = Member(self, name, inner, None, level, meter, nested)
                data = head
                while writer.feed(data):
                    data = s.read(CHUNK)
                writer.finish()
        except (EOFError, OSError, lzma.LZMAError, ValueError) as exc:
            raise Rejected(f"a damaged or cut-off compressed file ({_short(str(exc))})") from exc

    # ---------------------------------------------------------------- demos

    def keep_demo(self, path: Path, display: str, rel: str, sha: str, size: int, mtime: float | None) -> None:
        """A finished demo: its header read, a duplicate dropped, renamed to its final name."""
        try:
            header = demo_header.read(path)
        except (ValueError, OSError) as exc:
            path.unlink(missing_ok=True)
            return self.report("rejected", display, str(exc))
        with self.lock:
            same = next((d for d in self.demos if d["sha256"] == sha), None)
            if same is None:
                taken = {d["file"].lower() for d in self.demos}
                file = final_name(rel)
                k = 2
                while file.lower() in taken:
                    file, k = f"{final_name(rel)[:-4]}-{k}.dem", k + 1
                target = self.out / file
                os.replace(path, target)
                self.demos.append({"file": file, "path": str(target), "sha256": sha, "size": size,
                                   "mtime": _when(mtime), "source": display, "header": header})
            else:
                path.unlink(missing_ok=True)
                self.duplicates.append({"name": display, "same_as": same["source"]})
        print(f"{'kept' if same is None else 'duplicate'}: {display} ({header.get('map')})", flush=True)


class Member:
    """One entry's bytes as they come: its first bytes say what it is; a demo or (shallow enough) archive is written,
    anything else is reported and read no further. Every byte is counted (the meters, the upload's budget)."""

    def __init__(self, up: Unpacker, display: str, rel: str, mtime: float | None, level: int, meter: Meter,
                 nested: list):
        self.up, self.display, self.rel, self.mtime, self.level = up, display, rel, mtime, level
        self.meter, self.nested = meter, nested
        self.head = bytearray()
        self.kind: str | None = None
        self.sink: Sink | None = None
        self.decided = False
        self.dropped = False

    def feed(self, data: bytes) -> bool:
        """Count and write `data`; False once nothing more of this entry needs reading (its end, or not kept)."""
        if not data:
            return False
        self.meter.add(len(data))
        self.up.budget.take(len(data))
        if not self.decided:
            self.head += data
            if len(self.head) < demo_header.SNIFF_BYTES:
                return True
            data = self._decide()
        if self.sink is None:
            return False
        try:
            self.sink.write(data)
        except Rejected as exc:            # this file alone is too large: refused, the rest goes on
            self.sink.discard()
            self.sink, self.dropped = None, True
            self.up.report("rejected", self.display, f"a file {exc}")
            return False
        return True

    def _decide(self) -> bytes:
        self.decided = True
        self.kind = demo_header.sniff(bytes(self.head))
        if self.kind == "demo":
            self.sink = Sink(self.up.number(".dem"), config.APP_DEMO_MAX_BYTES)
        elif self.kind in demo_header.ARCHIVES and self.level + 1 <= config.APP_UNPACK_MAX_NESTING:
            self.sink = Sink(self.up.number(".arc"), self.up.budget.max_bytes)
        data, self.head = bytes(self.head), bytearray()
        return data

    def finish(self) -> None:
        if not self.decided:
            self._decide_and_write()
        if self.dropped:
            return
        if self.sink is None:
            return self._report()
        self.sink.close()
        if self.kind == "demo":
            self.up.keep_demo(self.sink.path, self.display, self.rel, self.sink.sha.hexdigest(), self.sink.size,
                              self.mtime)
        else:
            self.nested.append((self.sink.path, self.display, self.kind))

    def _decide_and_write(self) -> None:
        data = self._decide()
        if self.sink is not None and data:
            self.sink.write(data)

    def _report(self) -> None:
        if self.kind in demo_header.ARCHIVES:
            self.up.report("rejected", self.display, "an archive inside an archive inside the upload is not opened")
        elif self.kind == "csgo":
            self.up.report("rejected", self.display, "a CS:GO demo, not CS2")
        elif self.rel.lower().endswith(".dem"):
            self.up.report("rejected", self.display, "not a CS2 demo (wrong header)")
        else:
            self.up.report("skipped", self.display, "not a demo or an archive")


# ---------------------------------------------------------------- per-format entries

def _zip_entry(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> Entry:
    mode = info.external_attr >> 16
    fmt = stat.S_IFMT(mode)
    if info.is_dir():
        kind = "dir"
    elif fmt == stat.S_IFLNK:
        kind = "symbolic link"
    elif fmt not in (0, stat.S_IFREG):
        kind = "device or special file"
    elif info.flag_bits & 0x1:
        raise Rejected("a password-protected archive")
    else:
        kind = "file"
    try:
        mtime = datetime(*info.date_time, tzinfo=timezone.utc).timestamp()
    except ValueError:
        mtime = None
    return Entry(info.filename, kind, info.file_size, info.compress_size, mtime, lambda: zf.open(info))


def _tar_entry(tf: tarfile.TarFile, m: tarfile.TarInfo) -> Entry:
    if m.isdir():
        kind = "dir"
    elif m.issym():
        kind = "symbolic link"
    elif m.islnk():
        kind = "hard link"
    elif m.ischr() or m.isblk():
        kind = "device"
    elif m.isfifo():
        kind = "pipe"
    elif m.issparse() or not m.isreg():
        kind = "special file"
    else:
        kind = "file"
    opener = (lambda: tf.extractfile(m)) if kind == "file" else contextlib.nullcontext
    return Entry(m.name, kind, m.size, None, float(m.mtime) if m.mtime else None, opener)


def _7z_entry(f) -> Entry:
    mode = f.posix_mode
    if f.is_directory:
        kind = "dir"
    elif f.is_symlink or f.is_junction:
        kind = "symbolic link"
    elif f.is_socket:
        kind = "socket"
    elif mode is not None and stat.S_IFMT(mode) not in (0, stat.S_IFREG):
        kind = "device or special file"
    else:
        kind = "file"
    when = f.lastwritetime
    return Entry(f.filename, kind, f.uncompressed, f.compressed, when.totimestamp() if when else None,
                 contextlib.nullcontext)


def _rar_entry(rf, info, path: Path) -> Entry:
    rarfile = _rarfile()
    redir = info.file_redir[0] if info.file_redir else None
    if info.needs_password():
        raise Rejected("a password-protected archive")
    if info.flags & (rarfile.RAR_FILE_SPLIT_BEFORE | rarfile.RAR_FILE_SPLIT_AFTER):
        raise Rejected("an archive split into volumes; upload it as one archive")
    if info.is_dir():
        kind = "dir"
    elif info.is_symlink():
        kind = "symbolic link"
    elif redir in (rarfile.RAR5_XREDIR_HARD_LINK, rarfile.RAR5_XREDIR_FILE_COPY):
        kind = "hard link"
    elif info.host_os == rarfile.RAR_OS_UNIX and info.mode and stat.S_IFMT(info.mode) not in (0, stat.S_IFREG):
        kind = "device or special file"
    elif _GLOB.search(info.filename):
        kind = "badname"
    else:
        kind = "file"
    when = info.mtime.timestamp() if getattr(info, "mtime", None) else None
    tool = _rar_tool() if info.compress_type != rarfile.RAR_M0 and kind == "file" else None
    opener = (lambda: _Bsdtar(tool, path, info.filename)) if tool else (lambda: rf.open(info))
    return Entry(info.filename, kind, info.file_size, info.compress_size, when, opener)


class _SevenZipWriters:
    """py7zr's writer factory: each member's bytes go through a `Member` (py7zr decompresses every member; what is not
    kept is still counted). py7zr names a member by its cleaned relative path."""

    def __init__(self, up: Unpacker, items: list[Entry], name: str, level: int, meter: Meter, nested: list):
        self.up, self.name, self.level, self.meter, self.nested = up, name, level, meter, nested
        self.items = {safe_member(e.name): e for e in items}
        self.made: list = []

    def create(self, filename: str):
        from py7zr.io import Py7zIO
        rel = safe_member(filename)
        entry = self.items.get(rel)
        if entry is None or entry.kind != "file":
            raise Rejected(f"an entry py7zr names differently from its listing ({_short(filename)})")
        self.up.budget.count()
        display = f"{self.name}/{rel}"
        member = Meter(display, entry.packed, config.APP_UNPACK_MAX_RATIO, config.APP_UNPACK_RATIO_FLOOR, self.meter)
        writer = Member(self.up, display, rel, entry.mtime, self.level, member, self.nested)

        class _IO(Py7zIO):
            done = False

            def write(self, s) -> int:
                writer.feed(bytes(s))
                return len(s)

            def read(self, size=None) -> bytes:
                return b""

            def seek(self, offset, whence=0) -> int:
                return 0

            def flush(self) -> None:
                return None

            def size(self) -> int:
                return 0

            def close(self) -> None:
                if not self.done:
                    self.done = True
                    writer.finish()
        made = _IO()
        self.made.append(made)
        return made

    def finish(self) -> None:
        for made in self.made:           # a member py7zr did not close itself
            made.close()


# ---------------------------------------------------------------- tools

def _decompressor(kind: str, path: Path):
    if kind == "gz":
        return gzip.open(path, "rb")
    if kind == "bz2":
        return bz2.open(path, "rb")
    if kind == "xz":
        return lzma.open(path, "rb")
    if kind == "zst":
        try:
            from compression import zstd             # Python 3.14
        except ImportError:
            from backports import zstd
        return zstd.open(path, "rb")
    raise Rejected(f"not an archive this server reads ({kind})")


_RAR_READY = False
_RAR_TOOL: list = []          # [bsdtar's path, or None when rarfile has a tool of its own], once looked up


def _rarfile():
    """rarfile, set up once: no temporary files of its own (USE_EXTRACT_HACK)."""
    global _RAR_READY
    import rarfile
    if not _RAR_READY:
        rarfile.USE_EXTRACT_HACK = 0
        _RAR_READY = True
    return rarfile


def _rar_tool() -> str | None:
    """None when rarfile has unrar, unar or 7-Zip for compressed entries; else bsdtar's path (Windows 10+ ships it as
    tar.exe), which this module runs itself: rarfile passes bsdtar "-f --" before the archive, so bsdtar cannot open
    it. RarCannotExec when there is neither."""
    rarfile = _rarfile()
    if not _RAR_TOOL:
        # 7-Zip where Windows installs it, when it is not on PATH: Windows' own bsdtar (libarchive 3.5) writes zeros
        # for RAR5 members instead of failing, so it is only the last resort
        seven = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "7-Zip" / "7z.exe"
        if os.name == "nt" and not shutil.which(rarfile.SEVENZIP_TOOL) and seven.exists():
            rarfile.SEVENZIP_TOOL = str(seven)
        try:
            rarfile.tool_setup(bsdtar=False)
            _RAR_TOOL.append(None)
        except rarfile.RarCannotExec:
            tar = shutil.which("bsdtar") or (shutil.which("tar") if os.name == "nt" else None)
            if tar is None:
                raise
            _RAR_TOOL.append(tar)
    return _RAR_TOOL[0]


class _Bsdtar:
    """One RAR member's data from bsdtar, run with an argument list (no shell; the name after "--", never an option,
    and never a pattern: names with * ? [ ] are refused before). Its exit code is checked once the data was read
    to the end; a member left early (not a demo) just stops the program."""

    def __init__(self, tool: str, archive: Path, member: str):
        import subprocess
        self.proc = subprocess.Popen([tool, "-x", "--to-stdout", "-f", str(archive), "--", member],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.ended = False

    def __enter__(self):
        return self

    def read(self, n: int = -1) -> bytes:
        data = self.proc.stdout.read(n)
        self.ended = self.ended or not data
        return data

    def __exit__(self, *exc) -> None:
        import subprocess
        self.proc.stdout.close()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        if self.ended and self.proc.returncode != 0 and exc[0] is None:
            raise Rejected("a damaged RAR archive (bsdtar could not unpack it)")


# ---------------------------------------------------------------- the step

def unpack(upload_dir: Path, max_bytes: int) -> dict:
    """Unpack every file the upload kept (manifest.json) into upload_dir/demos; the report."""
    man = json.loads((upload_dir / "manifest.json").read_text(encoding="utf-8"))
    out = upload_dir / "demos"
    shutil.rmtree(out, ignore_errors=True)           # a job restarted after a crash starts clean
    up = Unpacker(out, Budget(max_bytes, config.APP_UNPACK_MAX_FILES))
    error = None
    try:
        for rec in man["files"]:
            up.budget.count()
            up.upload_file(upload_dir / "in" / Path(rec["path"]).name, rec)
    except Abort as exc:
        error = str(exc)
        shutil.rmtree(out, ignore_errors=True)
        up.demos = []
    for leftover in out.glob(".*") if out.exists() else []:
        leftover.unlink(missing_ok=True)
    return {"demos": up.demos, "skipped": man.get("skipped", []) + up.skipped,
            "rejected": man.get("rejected", []) + up.rejected, "duplicates": up.duplicates, "error": error}


def _limit() -> None:
    """This process's memory and CPU (Linux, macOS): a hostile archive kills the step, never the machine."""
    try:
        import resource
    except ImportError:                 # Windows: no rlimits
        return
    mem = config.APP_UNPACK_MEMORY_MB * 1024 ** 2
    resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    resource.setrlimit(resource.RLIMIT_CPU, (config.APP_UNPACK_CPU_SEC, config.APP_UNPACK_CPU_SEC))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.app.pipeline.unpack", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("upload_dir", type=Path)
    ap.add_argument("--max-bytes", type=int, default=config.APP_UNPACK_MAX_TOTAL_BYTES)
    args = ap.parse_args(argv)
    _limit()
    report = unpack(args.upload_dir, min(args.max_bytes, config.APP_UNPACK_MAX_TOTAL_BYTES))
    tmp = args.upload_dir / "unpacked.json.tmp"
    tmp.write_text(json.dumps(report, indent=1), encoding="utf-8")
    os.replace(tmp, args.upload_dir / "unpacked.json")
    print(f"[unpack] {len(report['demos'])} demos, {len(report['skipped'])} skipped, {len(report['rejected'])} "
          f"rejected, {len(report['duplicates'])} duplicates" + (f"; refused: {report['error']}" if report["error"] else ""),
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
