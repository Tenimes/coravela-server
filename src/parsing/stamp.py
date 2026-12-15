"""A demo file as every per-demo cache knows it: its name and its content, not where it lies or when it was written.

`demo_stamp(path)` is the name, the size and a hash of the first, middle and last MiB of the file (a CS2 demo's header
and its last ticks differ between any two matches; reading 3 MiB takes milliseconds where hashing a 500 MB demo takes
seconds). So the same demo uploaded to a second team (the other side of a match), copied to another folder or touched
keeps its parse, its area control, its fog and every other read; a demo whose bytes change is read again. The name
stays in it because the reads name the rounds after it (\"<stem>:<round>\")."""
from __future__ import annotations

import hashlib
import os
from functools import lru_cache
from pathlib import Path

_CHUNK = 1 << 20


def demo_stamp(path: Path | str) -> str:
    path = Path(path)
    st = path.stat()
    return _stamp(str(path.resolve()), st.st_size, st.st_mtime_ns)


@lru_cache(maxsize=4096)
def _stamp(resolved: str, size: int, mtime_ns: int) -> str:
    h = hashlib.sha1(str(size).encode())
    with open(resolved, "rb") as f:
        for at in sorted({0, max(0, size // 2 - _CHUNK // 2), max(0, size - _CHUNK)}):
            f.seek(at)
            h.update(f.read(_CHUNK))
    return f"{os.path.basename(resolved)}|{size}|{h.hexdigest()[:16]}"
