"""What a file is, from its first bytes (never its name), and a CS2 demo's header, read without the demo parser.

`sniff(head)` names the format of the first SNIFF_BYTES of a file: "demo" (a CS2 demo: the PBDEMS2 magic), "csgo"
(a CS:GO demo, HL2DEMO), an archive or compressed stream ("zip", "rar", "7z", "tar", "gz", "bz2", "xz", "zst"), or
None. `read(path)` reads a demo's file header (map, server, client, build) and its file info (the recording's length,
which a demo cut off before its end lacks) with a few bounded reads: an upload's demo is described before any native
parser touches it.

Layout (CS2): "PBDEMS2\\0", int32 offset of the file info frame, int32 offset of the spawn groups, then frames of
varint command, varint tick, varint size and a protobuf message; the first frame is the file header (command 1), the
frame at the file info offset is the file info (command 2). Bit 64 of a command marks a Snappy-compressed message."""
from __future__ import annotations

import struct
from pathlib import Path

MAGIC = b"PBDEMS2\x00"
SNIFF_BYTES = 512                  # the tar magic sits at byte 257
HEADER_MAX = 64 * 1024             # a file header or file info message larger than this is not a demo's
DEM_FILE_HEADER, DEM_FILE_INFO, DEM_COMPRESSED = 1, 2, 64
ARCHIVES = ("zip", "rar", "7z", "tar", "gz", "bz2", "xz", "zst")

# CDemoFileHeader (demo.proto): field number -> key, strings only (the varints below)
_HEADER_STR = {3: "server", 4: "client", 5: "map", 11: "demo_version", 14: "game"}
_HEADER_INT = {2: "network_protocol", 13: "build"}


def sniff(head: bytes) -> str | None:
    if head.startswith(MAGIC):
        return "demo"
    if head.startswith(b"HL2DEMO\x00"):
        return "csgo"
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return "zip"
    if head.startswith((b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")):
        return "rar"
    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return "7z"
    if head.startswith(b"\x1f\x8b"):
        return "gz"
    if head.startswith(b"BZh"):
        return "bz2"
    if head.startswith(b"\xfd7zXZ\x00"):
        return "xz"
    if head.startswith(b"\x28\xb5\x2f\xfd"):
        return "zst"
    if len(head) >= 262 and head[257:262] == b"ustar":
        return "tar"
    return None


def _varint(buf: bytes, i: int) -> tuple[int, int]:
    out = shift = 0
    while True:
        if i >= len(buf) or shift > 63:
            raise ValueError("bad varint")
        b = buf[i]
        out |= (b & 0x7F) << shift
        i, shift = i + 1, shift + 7
        if not b & 0x80:
            return out, i


def _frame(buf: bytes) -> tuple[int, bytes]:
    """(command, message) of the frame at the start of `buf`."""
    cmd, i = _varint(buf, 0)
    _, i = _varint(buf, i)                 # the tick
    size, i = _varint(buf, i)
    if size > HEADER_MAX or i + size > len(buf):
        raise ValueError("frame too large or cut off")
    return cmd, buf[i:i + size]


def _fields(msg: bytes):
    """(field number, wire type, value) of a protobuf message; length-delimited values as bytes."""
    i = 0
    while i < len(msg):
        key, i = _varint(msg, i)
        num, wire = key >> 3, key & 7
        if wire == 0:
            val, i = _varint(msg, i)
        elif wire == 1:
            val, i = msg[i:i + 8], i + 8
        elif wire == 2:
            n, i = _varint(msg, i)
            val, i = msg[i:i + n], i + n
        elif wire == 5:
            val, i = msg[i:i + 4], i + 4
        else:
            raise ValueError("bad wire type")
        if i > len(msg):
            raise ValueError("message cut off")
        yield num, wire, val


def _text(raw: bytes) -> str:
    """A header string as plain text (printable characters only, at most 128)."""
    return "".join(c for c in raw.decode("utf-8", "replace") if c.isprintable())[:128]


def read(path: Path) -> dict:
    """{map, server, client, build, network_protocol, demo_version, game, playback_sec, complete}; ValueError when
    the file is not a CS2 demo. `complete` is False for a demo without its file info (cut off before its end)."""
    size = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(16 + HEADER_MAX)
        if not head.startswith(MAGIC) or len(head) < 16:
            raise ValueError("not a CS2 demo (wrong header)")
        info_at = struct.unpack_from("<i", head, 8)[0]
        try:
            cmd, msg = _frame(head[16:])
        except ValueError:
            raise ValueError("not a CS2 demo (damaged header)") from None
        if cmd & ~DEM_COMPRESSED != DEM_FILE_HEADER:
            raise ValueError("not a CS2 demo (no file header)")
        out: dict = {"map": None, "server": None, "client": None, "build": None, "network_protocol": None,
                     "demo_version": None, "game": None, "playback_sec": None, "complete": False}
        if not cmd & DEM_COMPRESSED:
            try:
                for num, wire, val in _fields(msg):
                    if num in _HEADER_STR and wire == 2:
                        out[_HEADER_STR[num]] = _text(val)
                    elif num in _HEADER_INT and wire == 0:
                        out[_HEADER_INT[num]] = int(val)
            except ValueError:
                raise ValueError("not a CS2 demo (damaged header)") from None
        if 16 < info_at < size:
            f.seek(info_at)
            out |= _file_info(f.read(4096))
    return out


def _file_info(buf: bytes) -> dict:
    """The recording's length from the file info frame (CDemoFileInfo.playback_time, a float), when it is there."""
    try:
        cmd, msg = _frame(buf)
    except ValueError:
        return {}
    if cmd & ~DEM_COMPRESSED != DEM_FILE_INFO:
        return {}
    out = {"complete": True}
    if not cmd & DEM_COMPRESSED:
        try:
            for num, wire, val in _fields(msg):
                if num == 1 and wire == 5:
                    out["playback_sec"] = round(struct.unpack("<f", val)[0], 1)
        except ValueError:
            pass
    return out
