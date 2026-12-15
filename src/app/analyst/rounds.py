"""A team's rounds as the lookup API reads them (designs/analyst_design.md sections 1-2): built once per team from data
the pipeline already has, then read by every lookup.

    prepare(team_id, root) -> {"team_id", "root", "facts", "cache"}   the server's side, before a lookup: paths only
    round_keys(sources)                                          the server's side, after it: the keys a result may hold
    TeamData(sources)                                            the sandbox's child (or a test): reads those paths

What `prepare` builds (output/.cache/analyst_<team>_<hash>.pkl, one per team and inputs, rebuilt when the facts, a
demo, the region file or this code changes; never a demo parse: the replay's packed rounds and the area control
cache are read as they are):
  - per round of the facts (key "<demo stem>:<round>"): the replay's own sample grid (src/app/api/rounds.py's packed
    round, the blob the replay draws; `t` seconds since freeze end) and per player his region on it (the region
    editor's map, located from the packed spot in 2D as src/app/chat/moment.py does: on FUT it names the same region
    as the facts' kill rows in 1538 of 1542 kills, the rest at stacked floors), health, alive, the bomb, the weapon
    in hand by the game's short names (config.WEAPON_SHORT, as the facts' columns name guns); his name and team (us /
    them) are the facts' players table's;
  - its grenades: the packed round's throws (thrower, thrown at, went off at, gone at, the throw's region) joined with
    the facts' grenade events (same kind, went off within config.CHAT_LOOKUP_GRENADE_MATCH_SEC) for where they went off (region, area,
    group as the facts locate them, with the height);
  - its area control when the demo's control cache exists (src/data/control.py demo_control, the settled label per
    region per sample; the team's job computes it with the facts). Without the cache the round has none: `control`
    is None and the API says so; nothing is computed here.
  - per map: the regions, each one's area (src/layer3_reads/playmatch/formation.area_names, the facts' `area`) and
    group (the editor's, the facts' `group`).

TeamData holds the facts as columns (results/general/facts.json, read directly: the query engine's Facts would import
scipy into every child for nothing) with each table's rows by round key, and the cache."""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import logging
import math
import os
import pickle
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

VERSION = 1
ALIVE, BOMB = 1, 2               # the cache's per-sample flags
_LOG = logging.getLogger(__name__)
_LOCK = threading.Lock()         # guards _PATH_LOCKS and _KEYS only: a build holds its own path's lock
_PATH_LOCKS: dict[str, threading.Lock] = {}


# ── the server's side: build once ────────────────────────────────────────────────────────────────────────────────
def prepare(team_id: str, root: str | Path) -> dict:
    """The paths a lookup reads for `team_id` of the workspace at `root`, the cache built first when missing.
    FileNotFoundError when the team or its facts do not exist."""
    from src import config
    from src.app import workspace
    root = Path(root).resolve()
    if workspace.root() != root:           # the server's own root in practice; a test's otherwise
        workspace.set_root(root)
    team_id = workspace.safe(team_id)
    team = workspace.load_team(team_id)
    if team is None:
        raise FileNotFoundError(f"no team {team_id!r}")
    facts = workspace.result_path(team_id, "general", "facts")
    if not facts.is_file():
        raise FileNotFoundError("the team's facts are not built yet (its job builds them after the formations)")
    if workspace.served():          # a published bundle: the cache as src/app/publish.py copied it, no demo read
        path = workspace.analyst_file(team_id, "rounds.pkl")
        if not path.is_file():
            raise FileNotFoundError("the team's rounds for the lookups were not published with it")
        return {"team_id": team_id, "root": str(root), "facts": str(facts), "cache": str(path)}
    demos = {Path(d["file"]).stem: workspace.demo_path(team_id, d) for d in team.get("demos", []) if d.get("file")}
    path = config.OUTPUT_DIR / ".cache" / f"analyst_{team_id}_{_stamp(facts, demos)}.pkl"
    with path_lock(path):       # one build per cache file; other teams' lookups (and round_keys) do not wait
        if not path.exists():
            from src.app.api import rounds as packed_rounds
            have = {stem: p for stem, p in demos.items() if p.exists()}
            data = build(json.loads(facts.read_text(encoding="utf-8")),
                         lambda stem: packed_rounds.demo_rounds(have[stem]) if stem in have else None,
                         lambda stem, geo: _control(have[stem], geo))
            write_pickle(path, data)
    return {"team_id": team_id, "root": str(root), "facts": str(facts), "cache": str(path)}


def path_lock(path: Path) -> threading.Lock:
    """This process's lock for one file: held around a cache's build, so two requests never build it twice."""
    with _LOCK:
        return _PATH_LOCKS.setdefault(str(path), threading.Lock())


def write_pickle(path: Path, data: Any) -> None:
    """`data` pickled to `path` through a temporary file of its own in the same folder, then renamed over it: a
    reader sees the old file or the whole new one, and two writers (threads or processes) never share a temp file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.stem + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            pickle.dump(data, f, protocol=pickle.HIGHEST_PROTOCOL)
        _replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _replace(tmp: str, path: Path, tries: int = 50) -> None:
    """os.replace, retried: on Windows a rename over a file another writer is renaming over, or a reader has open,
    fails for a moment with PermissionError."""
    for i in range(tries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.01 * (i + 1))


def _stamp(facts: Path, demos: dict[str, Path]) -> str:
    from src.data.subregions import SUB_REGIONS_DIR
    from src.parsing.stamp import demo_stamp
    st = facts.stat()
    from src import config
    h = hashlib.sha1(f"{VERSION}|{st.st_size}|{st.st_mtime_ns}|{config.CHAT_LOOKUP_GRENADE_MATCH_SEC!r}".encode())
    h.update(Path(__file__).read_bytes())
    for stem, p in sorted(demos.items()):
        h.update(f"{stem}|{demo_stamp(p) if p.exists() else 'missing'}".encode())
    for f in sorted(SUB_REGIONS_DIR.glob("*_subregions.json")):
        fs = f.stat()
        h.update(f"{f.name}|{fs.st_size}|{fs.st_mtime_ns}".encode())
    return h.hexdigest()[:12]


def build(facts: dict, packed: Callable[[str], dict | None],
          control: Callable[[str, _Geo], dict[int, dict]]) -> dict:
    """{"version", "maps": {map key: {game, regions, area, group, control_regions}}, "rounds": {key: round}} (module
    doc). `packed(stem)`: a demo's packed rounds as src/app/api/rounds.demo_rounds gives them ({"rounds": {round:
    {"blob"}}}), None without the demo; `control(stem, geo)`: bundle round -> {"t", "label"} (empty without)."""
    from src.app import workspace
    cols = facts["tables"]
    who = _who(cols["players"]["columns"])
    nades = _facts_grenades(cols["events"]["columns"])
    out: dict[str, Any] = {"version": VERSION, "maps": {}, "rounds": {}}
    geos: dict[str, _Geo] = {}
    by_stem: dict[str, list[tuple[str, int, str]]] = {}
    for k, mk in zip(cols["rounds"]["columns"]["key"], cols["rounds"]["columns"]["map"]):
        stem, _, n = k.rpartition(":")
        by_stem.setdefault(stem, []).append((k, int(n), mk))
    for stem, items in sorted(by_stem.items()):
        data = packed(stem)
        if data is None:
            _LOG.info("analyst: %s: no demo, its rounds have no tracks", stem)
            continue
        mk = items[0][2]
        if mk not in geos:
            geos[mk] = _Geo(workspace.game_map(mk))
            out["maps"][mk] = geos[mk].info
        ctrl = control(stem, geos[mk])
        for key, n, _ in items:
            r = data["rounds"].get(n)
            if r is None:
                continue
            blob = json.loads(gzip.decompress(base64.b64decode(r["blob"])))
            entry = _round(blob, geos[mk], who.get(key, {}))
            entry["grenades"] = _grenades(blob, entry, geos[mk], nades.get(key, []))
            entry["control"] = ctrl.get(n - 1)        # the bundle's rounds count from 0, the game's from 1
            out["rounds"][key] = entry
        _LOG.info("analyst: %s: %d rounds", stem, len(items))
    return out


def _who(p: dict) -> dict[str, dict[str, tuple]]:
    """key -> steamid -> (player, team, side) from the facts' players table."""
    out: dict[str, dict[str, tuple]] = {}
    sids = p.get("steamid") or p["player"]
    for k, sid, name, team, side in zip(p["key"], sids, p["player"], p["team"], p["side"]):
        out.setdefault(k, {})[str(sid)] = (name, team, side)
    return out


def _facts_grenades(e: dict) -> dict[str, list[tuple]]:
    """key -> [(t, kind, player, team, region, area, group)] of the facts' grenade rows."""
    out: dict[str, list[tuple]] = {}
    for i, kind in enumerate(e["kind"]):
        if kind == "grenade" and e["t"][i] is not None:
            out.setdefault(e["key"][i], []).append((float(e["t"][i]), e["detail"][i], e["player"][i], e["team"][i],
                                                    e["region"][i], e["area"][i], e["group"][i]))
    return out


class _Geo:
    """A map while the cache is built: its tactical map (not cached) and `info`, what the cache keeps of it."""

    def __init__(self, game: str) -> None:
        from src.layer2_round.tactical_map import load_tactical_map
        from src.layer3_reads.playmatch.formation import area_names
        self.game, self.tmap = game, load_tactical_map(game)
        areas = area_names(self.tmap)
        names = list(self.tmap.names)
        self.index = {n: i for i, n in enumerate(names)}
        self.info = {"game": game, "regions": names, "area": [areas.get(n) for n in names],
                     "group": [self.tmap.group_of(n) for n in names], "control_regions": None}

    def locate(self, px: np.ndarray, py: np.ndarray) -> np.ndarray:
        """Region index of radar pixels, in 2D (moment.py's way; a track's gaps keep its region)."""
        from src.data.map_transform import pixel_to_game
        if not len(px):
            return np.zeros(0, dtype=np.int16)
        gx, gy = pixel_to_game(self.game, np.asarray(px, dtype=float), np.asarray(py, dtype=float))
        names = self.tmap.locate(np.asarray(gx, dtype=float), np.asarray(gy, dtype=float), None)
        return np.array([self.index.get(str(n), -1) for n in names], dtype=np.int16)

    def region_at(self, x: Any, y: Any) -> str | None:
        if x is None or y is None:
            return None
        i = int(self.locate(np.array([float(x)]), np.array([float(y)]))[0])
        return self.info["regions"][i] if i >= 0 else None


def _arr(b64: str, dtype: str) -> np.ndarray:
    return np.frombuffer(base64.b64decode(b64), dtype=dtype)


def _round(packed: dict, geo: _Geo, who: dict[str, tuple]) -> dict:
    """One round's tracks on the packed grid (module doc)."""
    from src import config
    from src.viewer.pack import FLAGS, POS_SCALE
    t = (_arr(packed["t"], "<i4") / 1000.0).astype(np.float32)
    players = packed.get("players") or []
    wshort = [config.WEAPON_SHORT.get(w, w) or None for w in packed.get("weapons") or []]
    reg, hp, fl, wep, meta = [], [], [], [], []
    for p in players:
        sid = str(p.get("steamid"))
        name, team, side = who.get(sid, (str(p.get("name")), None, p.get("side")))
        f = _arr(p["fl"], "u1")
        reg.append(geo.locate(_arr(p["x"], "<i2") / POS_SCALE, _arr(p["y"], "<i2") / POS_SCALE))
        hp.append(_arr(p["hp"], "u1"))
        fl.append(((f & FLAGS["alive"]) > 0) * ALIVE + ((f & FLAGS["bomb"]) > 0) * BOMB)
        wep.append(_arr(p["wep"], "u1"))
        meta.append({"steamid": sid, "slot": p.get("slot"), "player": name, "team": team,
                     "side": side or p.get("side")})
    shape = (len(players), len(t))
    stack = lambda xs, dt: np.array(xs, dtype=dt).reshape(shape)
    return {"t": t, "players": meta, "reg": stack(reg, np.int16), "hp": stack(hp, np.uint8),
            "fl": stack(fl, np.uint8), "wep": stack(wep, np.uint8), "weapons": wshort}


def _grenades(packed: dict, entry: dict, geo: _Geo, rows: list[tuple]) -> list[dict]:
    """The round's grenades (module doc), by the time they were thrown."""
    from src import config
    by_slot = {p["slot"]: p for p in entry["players"]}
    free = list(rows)
    out = []
    for g in sorted(packed.get("grenades") or [], key=lambda g: float(g.get("t0") or 0)):
        kind, land = g.get("kind"), g.get("t")
        p = by_slot.get(g.get("slot"), {})
        hit = next((r for r in free if land is not None and r[1] == kind
                    and abs(r[0] - float(land)) <= config.CHAT_LOOKUP_GRENADE_MATCH_SEC), None)
        if hit is not None:
            free.remove(hit)
        fx, fy = (g.get("from") or [None, None])[:2]
        tx, ty = (g.get("to") or [None, None])[:2]
        throw = geo.region_at(fx, fy)
        if hit is not None:
            region, area, group = hit[4], hit[5], hit[6]
        else:
            region = geo.region_at(tx, ty)
            i = geo.index.get(region, -1)
            area, group = (geo.info["area"][i], geo.info["group"][i]) if i >= 0 else (None, None)
        out.append({"kind": kind, "player": hit[2] if hit else p.get("player"),
                    "team": hit[3] if hit else p.get("team"),
                    "t_throw": _num(g.get("t0")), "t_land": _num(land), "t_end": _num(g.get("t1")),
                    "throw_region": throw, "region": region, "area": area, "group": group})
    return out


def _num(v: Any) -> float | None:
    return None if v is None or not math.isfinite(float(v)) else round(float(v), 3)


def _control(demo: Path, geo: _Geo) -> dict[int, dict]:
    """bundle round -> {"t", "label"} from the demo's area control cache when it exists (never computed here)."""
    from src.data import control
    from src.data.view_geometry import CACHE_DIR
    from src.pipeline import load_demo_bundle
    tools = control.control_tools(geo.game)
    if tools is None:
        return {}
    bundle = load_demo_bundle(demo)
    if not (CACHE_DIR / f"control_{control.control_key(bundle, tools)}.npz").exists():
        _LOG.info("analyst: %s: no area control cache, its rounds have no control", demo.stem)
        return {}
    geo.info["control_regions"] = list(tools.g.regions)
    return {int(r): {"t": rc.times.astype(np.float32), "label": rc.label.astype(np.int8)}
            for r, rc in control.demo_control(bundle).items()}


# ── the child's side: read ───────────────────────────────────────────────────────────────────────────────────────
def _clean(v: Any) -> Any:
    return None if isinstance(v, float) and not math.isfinite(v) else v


def _natural(key: str) -> tuple:
    stem, _, n = key.rpartition(":")
    return (stem, int(n)) if n.isdigit() else (stem, 10 ** 9)


_KEYS: dict[str, tuple[tuple, frozenset]] = {}


def round_keys(sources: dict) -> frozenset[str]:
    """The round keys of `prepare`'s facts, for the server's side (the sandbox re-checks the keys a lookup's child
    returned); read once per facts file and kept until it changes."""
    path = Path(sources["facts"])
    st = path.stat()
    stamp = (st.st_size, st.st_mtime_ns)
    with path_lock(path):       # not the cache's lock: a team's build never holds this up
        with _LOCK:
            hit = _KEYS.get(str(path))
        if hit is None or hit[0] != stamp:
            with open(path, encoding="utf-8") as f:
                facts = json.load(f)
            keys = (facts.get("tables") or {}).get("rounds", {}).get("columns", {}).get("key") or []
            hit = (stamp, frozenset(k for k in keys if isinstance(k, str)))
            with _LOCK:
                _KEYS[str(path)] = hit
    return hit[1]


class TeamData:
    """The facts and the cache of one team, read from `prepare`'s paths (module doc)."""

    def __init__(self, sources: dict) -> None:
        with open(sources["facts"], encoding="utf-8") as f:
            facts = json.load(f)
        with open(sources["cache"], "rb") as f:
            self.cache = pickle.load(f)
        self.team = facts.get("team")
        self.maps = list(facts.get("maps") or [])
        self.index = facts.get("rounds_index") or {}
        self.schema = facts.get("schema") or {}
        self.cols = {t: d["columns"] for t, d in (facts.get("tables") or {}).items() if t in self.schema}
        self.rows: dict[str, dict[str, list[int]]] = {}
        for t, c in self.cols.items():
            by: dict[str, list[int]] = {}
            for i, k in enumerate(c["key"]):
                by.setdefault(k, []).append(i)
            self.rows[t] = by
        self.keys = sorted(self.rows.get("rounds", {}), key=_natural)

    def row(self, table: str, i: int, cols: list[str] | None = None) -> dict:
        c = self.cols[table]
        return {name: _clean(c[name][i]) for name in (cols or list(c))}

    def round_row(self, key: str) -> dict:
        hit = self.rows.get("rounds", {}).get(key)
        return self.row("rounds", hit[0]) if hit else {}

    def table_rows(self, table: str, key: str) -> list[dict]:
        return [self.row(table, i) for i in self.rows.get(table, {}).get(key, [])]

    def values(self, table: str, col: str) -> list | None:
        """A categorical column's values as the schema lists them (None for a free one)."""
        meta = (self.schema.get(table) or {}).get("columns", {}).get(col) or {}
        return meta.get("values")

    def track(self, key: str) -> dict | None:
        return self.cache["rounds"].get(key)

    def geo(self, key: str) -> dict:
        mk = (self.index.get(key) or {}).get("map") or (self.maps[0] if self.maps else None)
        return self.cache["maps"].get(mk) or {"regions": [], "area": [], "group": [], "control_regions": None}
