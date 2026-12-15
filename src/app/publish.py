"""Publish teams for a server (src/app/DEPLOY.md): a bundle the app serves read only (`python -m src.app --serve
<bundle>`), with no demo and no local path in it, so the server never reads a demo.

    python -m src.app.publish --team <id> [--team <id> ...] --out <bundle> [--workspace workspace] [--archive [FILE]]

The bundle is a workspace (src/app/workspace.py) with client.json at its root ({format, version, teams: the ids the
deployment shows, every team published into it}). Per team: team.json (no demo's path, no job; `published` the
time), results/ and meta/ as the workspace has them (each absolute path in their JSON cut to its file name), every
round of every demo as the rounds API answers it (rounds/<demo>/<n>.json and match.json, from
src/app/api/rounds.published_rounds: the packed rounds' cache, a demo packed first when it has none) and the Ask
chat's data when the team has its facts (analyst/rounds.pkl, the lookups' rounds; analyst/similar_<map>.pkl, the
situation search's index per map).

Run it again after adding demos: only what changed is written (a result when its time changed, a round when its
answer did), the rounds of a demo no longer in the team are removed, the bundle's other teams are kept. `--archive`
also writes the whole bundle as one .tar.gz (default: <bundle>.tar.gz beside it) to copy to the server and unpack
over the served folder: the server's own files (saved chats, boards, comments, the chat's spending) are never in a
bundle, so they stay."""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import pickle
import re
import shutil
import tarfile
import tempfile
import time
from pathlib import Path, PurePosixPath, PureWindowsPath

from src.app import workspace

FORMAT = 1
_WINDOWS_ABS = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)")


# ── no local path leaves the laptop ──────────────────────────────────────────────────────────────────────────────
def _local_roots(team_id: str, team: dict) -> tuple[str, ...]:
    """The folders a path in the team's files can start with on this machine: the repository, the workspace, the
    home, the system's temporary folder and every folder the team's demos lie in."""
    from src import config
    dirs = {config.BASE_DIR, workspace.root(), Path.home(), Path(tempfile.gettempdir())}
    dirs |= {workspace.demo_path(team_id, d).parent for d in team.get("demos", []) if d.get("file")}
    return tuple(sorted({str(Path(p).resolve()) for p in dirs}, key=len, reverse=True))


def scrub(value, roots: tuple[str, ...]):
    """`value` with every absolute path (any Windows one, a POSIX one under one of `roots`) cut to its file name: the stems the pages read stay, where the files lay does not."""
    if isinstance(value, dict):
        return {k: scrub(v, roots) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub(v, roots) for v in value]
    if isinstance(value, str):
        if _WINDOWS_ABS.match(value):
            return PureWindowsPath(value).name
        if value.startswith("/") and any(value == r or value.startswith(r.rstrip("/") + "/") for r in roots):
            return PurePosixPath(value).name
    return value


# ── writing ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _write(path: Path, data: bytes) -> bool:
    """`data` to `path` unless it already holds exactly that; True when written."""
    if path.is_file() and path.stat().st_size == len(data) and path.read_bytes() == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return True


def _json(obj) -> bytes:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _copy_tree(src: Path, dst: Path, roots: tuple[str, ...]) -> int:
    """Every file of `src` into `dst` (JSON scrubbed), skipping one whose time is unchanged; the copy keeps the
    source's time, which is also what the server's caches key on. Files `dst` has and `src` has not are removed."""
    written, seen = 0, set()
    for f in sorted(src.rglob("*")) if src.is_dir() else []:
        if not f.is_file() or f.suffix in (".tmp", ".part"):
            continue
        out = dst / f.relative_to(src)
        seen.add(out)
        st = f.stat()
        if out.is_file() and out.stat().st_mtime_ns == st.st_mtime_ns:
            continue
        if f.suffix == ".json":
            _write(out, _json(scrub(json.loads(f.read_text(encoding="utf-8")), roots)))
        else:
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, out)
        os.utime(out, ns=(st.st_atime_ns, st.st_mtime_ns))
        written += 1
    for old in [p for p in dst.rglob("*") if p.is_file() and p not in seen] if dst.is_dir() else []:
        old.unlink()
    return written


# ── a team ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _dest(out: Path, path: Path) -> Path:
    """Where a workspace path goes in the bundle (the same place under its root)."""
    return out / path.relative_to(workspace.root())


def _rounds(team_id: str, team: dict, out: Path, roots: tuple[str, ...]) -> tuple[int, int, list[str]]:
    """Every demo's rounds and match into the bundle: (rounds written, rounds unchanged, notes)."""
    from src.app.api import rounds
    written = same = 0
    notes, stems = [], set()
    for d in team.get("demos", []):
        if not d.get("file"):
            continue
        stem = Path(d["file"]).stem
        stems.add(stem)
        folder = _dest(out, workspace.rounds_file(team_id, stem, "match.json")).parent
        if not workspace.demo_path(team_id, d).exists():
            notes.append(f"{stem}: demo not on this machine, " + ("its published rounds kept" if folder.is_dir()
                                                                   else "NOT published: the replay cannot show it"))
            continue
        payloads, match = rounds.published_rounds(team_id, stem)
        files = {f"{n}.json": p for n, p in payloads.items()} | {"match.json": match}
        for name, body in files.items():
            changed = _write(folder / name, _json(scrub(body, roots)))
            if name != "match.json":
                written, same = written + changed, same + (not changed)
        for old in folder.glob("*.json"):
            if old.name not in files:
                old.unlink()
    base = _dest(out, workspace.rounds_dir(team_id))
    for gone in [p for p in base.iterdir() if p.is_dir() and p.name not in stems] if base.is_dir() else []:
        shutil.rmtree(gone)
    return written, same, notes


def _analyst(team_id: str, out: Path) -> list[str]:
    """The Ask chat's data for the team (built here when missing, from the packed rounds and the plays' caches)."""
    from src.app.analyst import rounds as analyst_rounds
    from src.app.analyst import similar_cache
    if not workspace.result_path(team_id, workspace.GENERAL, "facts").is_file():
        return ["no facts yet: the Ask chat cannot answer for this team"]
    sources = analyst_rounds.prepare(team_id, workspace.root())
    _write(_dest(out, workspace.analyst_file(team_id, "rounds.pkl")), Path(sources["cache"]).read_bytes())
    notes, keep = [], {"rounds.pkl"}
    tj, _, _ = similar_cache.team_info(team_id)
    for m in similar_cache.team_maps(tj):
        try:
            idx = similar_cache.index(team_id, m)
        except similar_cache.SimilarError as e:
            notes.append(f"situation search on {m}: {e}")
            continue
        name = f"similar_{m}.pkl"
        keep.add(name)
        _write(_dest(out, workspace.analyst_file(team_id, name)),
               pickle.dumps(dataclasses.replace(idx, memo={}), protocol=pickle.HIGHEST_PROTOCOL))
    folder = _dest(out, workspace.analyst_file(team_id, "rounds.pkl")).parent
    for old in folder.glob("*.pkl"):
        if old.name not in keep:
            old.unlink()
    return notes


def publish_team(team_id: str, out: Path, when: str) -> dict:
    """One team into the bundle at `out` (module doc): {"results", "rounds", "unchanged", "notes"}."""
    team_id = workspace.safe(team_id)
    raw = workspace.team_json(team_id)
    if workspace.load_team(team_id) is None:
        raise SystemExit(f"no team {team_id!r} in {workspace.root()}")
    team = json.loads(raw.read_text(encoding="utf-8"))
    roots = _local_roots(team_id, team)
    results = sum(_copy_tree(workspace.team_dir(team_id) / sub, _dest(out, workspace.team_dir(team_id) / sub), roots)
                  for sub in ("results", "meta"))
    written, same, notes = _rounds(team_id, team, out, roots)
    notes += _analyst(team_id, out)
    for d in team.get("demos", []):
        d.pop("path", None)             # a referenced demo's place on this machine
    team.pop("job", None)
    team["published"] = when
    _write(_dest(out, raw), _json(scrub(team, roots)))
    return {"results": results, "rounds": written, "unchanged": same, "notes": notes}


def _client(out: Path, team_ids: list[str], when: str) -> None:
    """client.json: the version (this publish) and the teams shown, the ones published before kept."""
    path = out / workspace.CLIENT_FILE
    old = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    teams = sorted(set(old.get("teams") or []) | set(team_ids))
    _write(path, json.dumps({"format": FORMAT, "version": when, "teams": teams}, indent=2).encode("utf-8"))


def archive(out: Path, dest: Path) -> Path:
    """The whole bundle as one .tar.gz (paths inside relative to the bundle, `/` on every system)."""
    tmp = dest.with_name(dest.name + ".part")
    with tarfile.open(tmp, "w:gz", compresslevel=6) as tar:
        for f in sorted(out.rglob("*")):
            if f.is_file() and f.resolve() != dest.resolve() and not f.name.endswith(".part"):
                tar.add(f, arcname=f.relative_to(out).as_posix())
    os.replace(tmp, dest)
    return dest


def publish(team_ids: list[str], out: Path, archive_to: Path | None = None) -> dict:
    """Every team of `team_ids` into the bundle `out`, then client.json, then the archive when asked."""
    if workspace.served():
        raise SystemExit(f"{workspace.root()} is a published bundle: publish reads a workspace")
    out = out.resolve()
    if out == workspace.root() or workspace.root() in out.parents:
        raise SystemExit("the bundle must be outside the workspace")
    when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    done = {t: publish_team(t, out, when) for t in team_ids}
    _client(out, list(done), when)
    if archive_to is not None:
        archive(out, archive_to)
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.app.publish", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--team", action="append", required=True, help="a team id of the workspace (repeat for more)")
    ap.add_argument("--out", required=True, type=Path, help="the bundle folder (kept between publishes)")
    ap.add_argument("--workspace", default=str(workspace.DEFAULT_ROOT))
    ap.add_argument("--archive", nargs="?", const="", metavar="FILE", help="also write the bundle as one .tar.gz")
    args = ap.parse_args(argv)
    workspace.set_root(args.workspace)
    dest = None if args.archive is None else Path(args.archive) if args.archive else \
        args.out.resolve().parent / f"{args.out.resolve().name}.tar.gz"
    started = time.time()
    for team_id, s in publish(args.team, args.out, dest).items():
        print(f"{team_id}: {s['results']} result files, {s['rounds']} rounds written ({s['unchanged']} unchanged)")
        for n in s["notes"]:
            print(f"  {n}")
    print(f"bundle {args.out.resolve()} ready in {time.time() - started:.0f} s" + (f"; archive {dest}" if dest else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
