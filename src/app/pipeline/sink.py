"""Bytes from an upload written to disk under limits: a `Sink` is one file being written (its size, its SHA-256, its
first bytes for sniffing), a `Meter` counts what one source (an archive, a member) has produced against its packed size,
a `Budget` what one whole upload may still write. Every limit is checked on each write, before the bytes reach the
disk, so a header that lies about sizes changes nothing."""
from __future__ import annotations

import hashlib
import threading
from pathlib import Path

from src.app.pipeline.demo_header import SNIFF_BYTES


class Rejected(Exception):
    """This file or archive is refused (the reason is the message); the rest of the upload goes on."""


class Abort(Exception):
    """The whole upload is refused (it went over a limit of the upload itself)."""


class Budget:
    """What one upload may still write and how many entries it may hold; shared by threads (py7zr writes from its
    workers)."""

    def __init__(self, max_bytes: int, max_files: int):
        self.max_bytes, self.max_files = max_bytes, max_files
        self.bytes = self.files = 0
        self._lock = threading.Lock()

    def take(self, n: int) -> None:
        with self._lock:
            self.bytes += n
            if self.bytes > self.max_bytes:
                raise Abort(f"the upload unpacks to more than {_gb(self.max_bytes)} (the limit, or the team's disk quota left)")

    def count(self, n: int = 1) -> None:
        with self._lock:
            self.files += n
            if self.files > self.max_files:
                raise Abort(f"the upload holds more than {self.max_files} files")


class Meter:
    """Bytes produced from `packed` bytes: past `floor`, more than `ratio` times `packed` is a bomb."""

    def __init__(self, what: str, packed: int | None, ratio: float, floor: int, parent: "Meter | None" = None):
        self.what, self.packed, self.ratio, self.floor, self.parent = what, packed, ratio, floor, parent
        self.out = 0
        self._lock = threading.Lock()

    def add(self, n: int) -> None:
        with self._lock:
            self.out += n
            if self.packed is not None and self.out > self.floor and self.out > self.packed * self.ratio:
                raise Rejected(f"{self.what} unpacks to more than {self.ratio:g} times its size (a zip bomb?)")
        if self.parent is not None:
            self.parent.add(n)


class Sink:
    """One file being written: refused past `max_size`; each write counted by the meter and the budget first."""

    def __init__(self, path: Path, max_size: int, budget: Budget | None = None, meter: Meter | None = None):
        self.path, self.max_size, self.budget, self.meter = path, max_size, budget, meter
        self.size = 0
        self.sha = hashlib.sha256()
        self.head = bytearray()
        self._f = open(path, "xb")              # never an existing file (nor a link planted in its place)

    def write(self, data: bytes) -> int:
        n = len(data)
        self.size += n
        if self.size > self.max_size:
            raise Rejected(f"larger than {_gb(self.max_size)}")
        if self.meter is not None:
            self.meter.add(n)
        if self.budget is not None:
            self.budget.take(n)
        if len(self.head) < SNIFF_BYTES:
            self.head += data[:SNIFF_BYTES - len(self.head)]
        self.sha.update(data)
        self._f.write(data)
        return n

    def close(self) -> None:
        if not self._f.closed:
            self._f.close()

    def discard(self) -> None:
        self.close()
        self.path.unlink(missing_ok=True)


def _gb(n: int) -> str:
    return f"{n / 1024 ** 3:.1f} GB" if n >= 1024 ** 3 else f"{n / 1024 ** 2:.1f} MB"
