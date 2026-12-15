"""The background jobs (CONTRACT.md, workspace/jobs/<id>.json): create a team from demos, add demos, delete one, rebuild
after a roster edit. One job at a time per team (config.APP_JOB_WORKERS threads in all), each step a separate process
(src/app/pipeline/build.py), its state written to disk as it goes, so a page reload finds it and an app restart picks
up the jobs it left queued or running (they start again from the top: results are only replaced whole).

Job: {id, team, kind: create|add|delete|roster|rebuild (every map read again, asked for on the Demos tab), state: queued|running|done|failed, progress 0..1, step (the running
step's name), steps: [{name, state, weight}], log_tail, notes (plain sentences for the founder), error, created,
started, finished}. The full log is jobs/<id>.log."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import traceback
import uuid
from collections import deque
from pathlib import Path

from src import config, workers
from src.app import workspace
from src.app.pipeline import build, intake, matches, parallel, prepare, teams
from src.app.pipeline import roster as rosters

ACTIVE = ("queued", "running")
_RUNNERS: dict[Path, "Runner"] = {}
_RUNNERS_GUARD = threading.Lock()


def runner() -> "Runner":
    """The runner of the current workspace (one per workspace root, started on first use, which first removes what
    an earlier run of the app left: uploads and work folders of jobs no longer queued)."""
    root = workspace.root()
    with _RUNNERS_GUARD:
        if root not in _RUNNERS:
            _RUNNERS[root] = Runner(root)
            _RUNNERS[root].sweep()
        return _RUNNERS[root]


def job_path(job_id: str) -> Path:
    return workspace.jobs_dir() / f"{workspace.safe(job_id)}.json"


def uploads_dir(job_id: str) -> Path:
    return workspace.root() / "uploads" / workspace.safe(job_id)


def new_job_id() -> str:
    return uuid.uuid4().hex[:12]


class Runner:
    def __init__(self, root: Path, workers: int | None = None, start: bool = True):
        self.root = root
        self.cv = threading.Condition()
        self.jobs: dict[str, dict] = {}        # queued and running jobs
        self.order: list[str] = []             # queued ids, oldest first
        self.busy: set[str] = set()            # teams (or create jobs) with a running job
        self._recover()
        for _ in range((workers or config.APP_JOB_WORKERS) if start else 0):
            threading.Thread(target=self._loop, daemon=True, name="app-job").start()

    def submit(self, kind: str, team: str | None, payload: dict, job_id: str | None = None) -> dict:
        """Queue a job; a roster rebuild (or read-again) already queued for the team takes this one's maps instead."""
        with self.cv:
            if kind in ("roster", "rebuild"):
                same = next((self.jobs[j] for j in self.order if self.jobs[j]["team"] == team
                             and self.jobs[j]["kind"] in ("roster", "rebuild")), None)
                if same is not None:
                    same["payload"]["maps"] = _union(same["payload"].get("maps"), payload.get("maps"))
                    teams.write_json(job_path(same["id"]), same)
                    return same
            job = {"id": job_id or new_job_id(), "team": team, "kind": kind, "state": "queued", "progress": 0.0,
                   "step": "Waiting for the team's earlier job", "steps": [], "log_tail": [], "notes": [],
                   "error": None, "created": teams.now(), "started": None, "finished": None, "payload": payload}
            self.jobs[job["id"]] = job
            self.order.append(job["id"])
            teams.write_json(job_path(job["id"]), job)
            self.cv.notify_all()
        if team:
            teams.update(team, lambda t: t.__setitem__("job", job["id"]))
        return job

    def get(self, job_id: str) -> dict:
        """The job as last written (a running job rewrites its file each APP_JOB_WRITE_SEC)."""
        path = job_path(job_id)
        if not path.exists():
            raise FileNotFoundError(f"no job {job_id!r}")
        return json.loads(path.read_text(encoding="utf-8"))

    def queued_after(self, job: dict) -> dict | None:
        """A later job of the same team still waiting (it rebuilds the results anyway)."""
        with self.cv:
            return next((self.jobs[j] for j in self.order if self.jobs[j]["team"] == job["team"] and j != job["id"]), None)

    def wait_idle(self, timeout: float = 60.0) -> bool:
        """Every job finished (tests)."""
        end = time.time() + timeout
        with self.cv:
            while self.jobs and time.time() < end:
                self.cv.wait(0.1)
            return not self.jobs

    def _key(self, job: dict) -> str:
        return job["team"] or job["id"]

    def active_count(self, team: str | None = None) -> int:
        """Jobs queued or running (of one team)."""
        with self.cv:
            return sum(1 for j in self.jobs.values() if team is None or j["team"] == team)

    def uploads_bytes(self, team: str) -> int:
        """What the team's waiting jobs hold in uploads (its quota counts them)."""
        with self.cv:
            ids = [j["id"] for j in self.jobs.values() if j["team"] == team]
        return sum(teams.dir_size(uploads_dir(i)) for i in ids)

    def sweep(self) -> None:
        """Uploads and work folders of jobs not queued or running: what a crash or a stop left behind."""
        with self.cv:
            keep = set(self.jobs)
        base = self.root / "uploads"
        for d in base.iterdir() if base.exists() else []:
            if d.name not in keep:
                shutil.rmtree(d, ignore_errors=True)
        for d in (self.root / "teams").glob("*/.work/*"):
            if d.name not in keep:
                shutil.rmtree(d, ignore_errors=True)

    def _next(self) -> dict | None:
        for j in self.order:
            if self._key(self.jobs[j]) not in self.busy:
                return self.jobs[j]
        return None

    def _loop(self) -> None:
        while True:
            with self.cv:
                job = self._next()
                while job is None:
                    self.cv.wait()
                    job = self._next()
                self.order.remove(job["id"])
                key = self._key(job)
                self.busy.add(key)
            try:
                JobRun(self, job).run()
            finally:
                with self.cv:
                    self.busy.discard(key)
                    self.jobs.pop(job["id"], None)
                    self.cv.notify_all()

    def _recover(self) -> None:
        """Jobs the app left queued or running when it stopped go back in the queue, oldest first."""
        base = self.root / "jobs"
        found = []
        for path in base.glob("*.json") if base.exists() else []:
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if job.get("state") in ACTIVE:
                job |= {"state": "queued", "progress": 0.0, "steps": [], "step": "Waiting (the app was restarted)"}
                found.append(job)
        for job in sorted(found, key=lambda j: j.get("created") or ""):
            self.jobs[job["id"]] = job
            self.order.append(job["id"])


def _union(a: list | None, b: list | None) -> list | None:
    """Maps to rebuild; None means every map."""
    return None if a is None or b is None else sorted(set(a) | set(b))


class JobRun:
    """One job being run: its steps, log and progress, written to its file as they change."""

    def __init__(self, owner: Runner, job: dict):
        self.owner, self.job = owner, job
        self.tail: deque[str] = deque(job.get("log_tail") or [], maxlen=config.APP_JOB_LOG_LINES)
        self.saved = 0.0
        self.log_file = job_path(job["id"]).with_suffix(".log")
        self.work = None
        self.lock = threading.Lock()             # steps running at once share the log
        self.outcome: dict = {"skipped": [], "rejected": [], "duplicates": [], "left_out": []}   # for the summary
        self.found: dict[str, dict] = {}         # an uploaded demo's stem -> what unpacking it found

    # ---------------------------------------------------------------- bookkeeping

    def save(self, force: bool = False) -> None:
        if force or time.time() - self.saved >= config.APP_JOB_WRITE_SEC:
            self.saved = time.time()
            with self.owner.cv:
                self.job["log_tail"] = list(self.tail)
                steps = self.job["steps"]
                total = sum(s["weight"] for s in steps) or 1.0
                done = sum(s["weight"] for s in steps if s["state"] in ("done", "failed", "skipped"))
                done += sum(s["weight"] * s["part"] for s in steps if s["state"] == "running" and s.get("part"))
                self.job["progress"] = round(1.0 if self.job["state"] == "done" else done / total, 3)
                snapshot = json.loads(json.dumps(self.job))
            with self.lock:
                teams.write_json(job_path(self.job["id"]), snapshot)

    def log(self, line: str) -> None:
        with self.lock:
            self.tail.append(line)
            with self.log_file.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        try:
            self.save()
        except OSError:      # the progress file is rewritten at the next line; a step's output must keep being read
            pass

    def note(self, text: str) -> None:
        self.job["notes"].append(text)
        self.log(f"note: {text}")

    def plan(self, steps: list[build.Step], replace_from: int | None = None) -> list[dict]:
        """Add steps to the job's list (from `replace_from` on, the placeholder they replace is dropped)."""
        rows = [{"name": s.name, "state": "pending", "weight": round(s.weight, 1)} for s in steps]
        with self.owner.cv:
            if replace_from is not None:
                del self.job["steps"][replace_from:]
            self.job["steps"].extend(rows)
        self.save(force=True)
        return rows

    # ---------------------------------------------------------------- running

    def run(self) -> None:
        job = self.job
        job |= {"state": "running", "started": teams.now(), "error": None}
        self.log(f"job {job['id']}: {job['kind']} ({job['team'] or 'new team'})")
        try:
            {"create": self._create, "add": self._add, "delete": self._delete, "roster": self._roster,
             "rebuild": self._roster}[job["kind"]]()
            failed = [s["name"] for s in job["steps"] if s["state"] == "failed"]
            if failed:
                raise RuntimeError(f"{len(failed)} step{'s' if len(failed) > 1 else ''} failed: {', '.join(failed)}")
            job["state"] = "done"
        except Exception as exc:          # a failed job is reported on its page, never takes the runner down
            job["state"], job["error"] = "failed", str(exc)
            for line in traceback.format_exc().rstrip().splitlines()[-8:]:
                self.log(line)
        finally:
            if self.work is not None:
                shutil.rmtree(self.work, ignore_errors=True)
            shutil.rmtree(uploads_dir(job["id"]), ignore_errors=True)   # what was kept has moved into the team
            for row in job["steps"]:
                if row["state"] in ("pending", "running"):
                    row["state"] = "skipped"            # a failed job runs nothing after the failure
            job["finished"], job["step"] = teams.now(), ("Done" if job["state"] == "done" else "Failed")
            self.save(force=True)

    def step(self, row: dict, step: build.Step, inner: int = 1) -> bool:
        """Run one step's process; on success move its outputs into place. The previous results stay on failure.
        `inner`: the processes the step's own loops may use (src/workers.py)."""
        with self.owner.cv:
            row["state"] = "running"
            row["t0"] = teams.now()          # the page shows each step's time
            self.job["step"] = " | ".join(r["name"] for r in self.job["steps"] if r["state"] == "running")
        self.log(f"== {step.name}")
        env = {**os.environ, "PYTHONUNBUFFERED": "1", workers.ENV: str(inner)}
        proc = subprocess.Popen(step.argv, cwd=config.BASE_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", env=env)
        for line in proc.stdout:
            self._part(row, line.rstrip())
            self.log(line.rstrip())
        code = proc.wait()
        moved = 0
        if code == 0:
            for name, dest in step.outputs.items():
                src = step.work / name if step.work else None
                if src is not None and src.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(src, dest)
                    moved += 1
        ok = code == 0 and (moved > 0 or not step.outputs)
        if not ok:
            self.log(f"{step.name}: step failed (exit {code}{', no result written' if code == 0 else ''})")
        with self.owner.cv:
            row["state"] = "done" if ok else "failed"
            row["t1"] = teams.now()
            self.job["step"] = " | ".join(r["name"] for r in self.job["steps"] if r["state"] == "running") or step.name
        self.save(force=True)
        return ok

    def _part(self, row: dict, line: str) -> None:
        """The demos' preparation as it goes: its demos read so far (prepare.py's lines), shown on the step and
        counted in the progress, which otherwise stood at 0 for the whole first step (minutes a demo)."""
        if row["name"] != build.PREPARE:
            return
        m = re.match(r"\[prepare\] (\d+) demos, ", line)
        if m:
            row["of"] = int(m.group(1))
            # within a demo: each round's area control and fog, out of every round of the team's demos (a demo
            # already prepared prints none, its share comes with its read line)
            team = workspace.load_team(self.job["team"]) if self.job.get("team") else None
            row["rounds"] = 2 * sum(int(d.get("rounds") or 0) for d in (team or {}).get("demos", []))
        elif line.startswith(prepare.READ_MARK) and row.get("of"):
            row["read"] = row.get("read", 0) + 1
        elif line.startswith(("[control] round ", "[fog] round ")):
            row["done_rounds"] = row.get("done_rounds", 0) + 1
        else:
            return
        by_demo = row.get("read", 0) / row["of"] if row.get("of") else 0.0
        by_round = row.get("done_rounds", 0) / row["rounds"] if row.get("rounds") else 0.0
        row["part"] = min(1.0, max(by_demo, by_round))

    def run_all(self, rows: list[dict], steps: list[build.Step]) -> list[bool]:
        """Every step, up to parallel.workers() at once, each once the steps it comes `after` have ended (done or
        failed: a builder then reads the previous result, as one at a time did), the longest first; a step's own
        loops get the cores in proportion to its weight among the running steps. [succeeded] in the steps' order."""
        n = parallel.workers(len(steps))
        names = {s.name for s in steps}
        ok: list[bool | None] = [None] * len(steps)
        ended: set[str] = set()
        cv = threading.Condition()

        def go(i: int, inner: int) -> None:
            try:
                ok[i] = self.step(rows[i], steps[i], inner)
            except Exception as exc:         # the step's thread itself broke: the step failed, it is not left "running"
                self.log(f"{steps[i].name}: step failed ({type(exc).__name__}: {exc})")
                with self.owner.cv:
                    rows[i]["state"] = "failed"
            finally:
                with cv:
                    ok[i] = bool(ok[i])
                    ended.add(steps[i].name)
                    cv.notify_all()

        waiting, running = list(range(len(steps))), set()
        with cv:
            while waiting or running:
                ready = sorted((i for i in waiting if all(a in ended or a not in names for a in steps[i].after)),
                               key=lambda i: -steps[i].weight)                   # the longest first
                start = ready[:max(0, n - len(running))]
                running |= set(start)
                load = sum(steps[i].weight for i in running) or 1.0
                for i in start:              # the cores, shared by the running steps' expected time, for their loops
                    waiting.remove(i)
                    inner = max(1, round(n * steps[i].weight / load))
                    threading.Thread(target=go, args=(i, inner), daemon=True, name="app-step").start()
                if not running:
                    raise RuntimeError(f"steps waiting on each other: {[steps[i].name for i in waiting]}")
                cv.wait()
                running = {i for i in running if ok[i] is None}
        return [bool(v) for v in ok]

    def run_steps(self, rows: list[dict], steps: list[build.Step]) -> None:
        self.run_all(rows, steps)
        for step in steps:
            for page in step.work.glob("*.html") if step.work else []:
                page.unlink(missing_ok=True)      # the CLI's own page: the app draws the JSON itself

    # ---------------------------------------------------------------- the kinds

    def _intake(self, sources: list[Path], staging: Path, placeholder: float) -> list[dict]:
        """Read each demo (a separate process: the first read parses and caches it); its metadata or a note."""
        steps = [build.Step(f"Read {p.stem}", build._py("src.app.pipeline.intake", p, "--out", staging / f"{p.stem}.json"),
                            {}, config.APP_JOB_CACHED_SEC if intake.cached(p) else config.APP_JOB_PARSE_SEC)
                 for p in sources]
        rows = self.plan(steps + [build.Step("Build the results", [], {}, placeholder)])
        metas = []
        for ok, src in zip(self.run_all(rows, steps), sources):     # each demo parsed in its own process, at once
            if ok:
                metas.append(json.loads((staging / f"{src.stem}.json").read_text(encoding="utf-8")))
            else:
                self.outcome["left_out"].append(f"{src.name} (it could not be read)")
        return metas

    def _with_found(self, metas: list[dict], staging: Path) -> list[dict]:
        """Each uploaded demo's metadata with what unpacking found (content hash, file time, archive, header)."""
        out = []
        for meta in metas:
            meta = meta | self.found.get(meta["stem"], {})
            teams.write_json(staging / f"{meta['stem']}.json", meta)
            out.append(meta)
        return out

    def _gather(self) -> list[Path]:
        """The job's demos: an upload unpacked (a step of its own process, src/app/pipeline/unpack.py), or the files
        on this machine it references. What the upload held besides goes into the job's summary."""
        payload = self.job["payload"]
        self.outcome = {"skipped": [], "rejected": [], "duplicates": [], "left_out": []}
        self.found: dict[str, dict] = {}
        if not payload.get("uploads"):
            refs = [Path(p) for p in payload.get("refs", [])]
            # a folder of demos on this machine is one batch, as an archive is (its file times are copy times)
            self.found = {p.stem: {"archive": f"folder:{p.parent}"} for p in refs}
            return refs
        up = Path(payload["uploads"])
        files = json.loads((up / "manifest.json").read_text(encoding="utf-8"))["files"]
        room = config.APP_TEAM_QUOTA_BYTES - (teams.disk_used(self.job["team"]) if self.job["team"] else 0)
        step = build.Step("Unpack the upload", build._py("src.app.pipeline.unpack", up, "--max-bytes", max(room, 0)),
                          {}, config.APP_UNPACK_SEC_PER_GB * sum(f["size"] for f in files) / 1024 ** 3 + 1.0)
        done = self.step(self.plan([step])[0], step)
        report = up / "unpacked.json"
        if not done or not report.exists():
            raise ValueError("the upload could not be unpacked (a damaged archive, or one past a limit of this server)")
        rep = json.loads(report.read_text(encoding="utf-8"))
        for key in ("skipped", "rejected", "duplicates"):
            self.outcome[key] = rep[key]
        if rep["error"]:
            raise ValueError(f"the upload was refused: {rep['error']}")
        demos = (up / "demos").resolve()
        for d in rep["demos"]:
            self.found[Path(d["file"]).stem] = {"sha256": d["sha256"], "recorded": d["mtime"], "header": d["header"],
                                                "archive": d["source"].split("/", 1)[0], "source": d["source"]}
        return [demos / workspace.safe(d["file"]) for d in rep["demos"]]

    def _create(self) -> None:
        job = self.job
        if job["team"] and workspace.load_team(job["team"]):        # restarted after the team was made
            return self.compute(None)
        sources = self._gather()
        if not sources:
            self.summary([])
            raise ValueError("no CS2 demo in the upload")
        staging = uploads_dir(job["id"]) / "meta"
        metas = self._with_found(self._intake(sources, staging, _estimate(len(sources))), staging)
        if not metas:
            self.summary([])
            raise ValueError("none of the demos could be read")
        proposal = rosters.propose(metas)
        if job["payload"].get("name"):                               # the founder named the team on upload
            proposal |= {"name": job["payload"]["name"], "tag": rosters.tag(job["payload"]["name"])}
        team_id = teams.new_id(proposal["tag"])
        by_stem = {s.stem: s for s in sources}
        team = {"id": team_id, "name": proposal["name"], "tag": proposal["tag"], "roster": proposal["roster"],
                "roster_confirmed": False, "demos": [], "updated": teams.now(), "job": job["id"]}
        workspace.team_dir(team_id).mkdir(parents=True)
        for meta in metas:
            if meta["stem"] in proposal["demos"]:
                team["demos"].append(self._keep(team_id, meta, by_stem[meta["stem"]], staging, proposal["roster"]))
            else:
                self.outcome["left_out"].append(f"{meta['file']} ({proposal['name']} does not play in it)")
        teams.write_json(workspace.team_json(team_id), team)
        job["team"] = team_id
        self.log(f"team {team_id}: {proposal['name']}, roster "
                 + ", ".join(p["name"] + (" (stand-in)" if p.get("stand_in") else "") for p in proposal["roster"]))
        self.summary(team["demos"])
        self.group_matches(team_id, {d["file"] for d in team["demos"]})
        if teams.ready_maps_of(team):
            self.compute(None)
        else:
            self.plan([], replace_from=len(job["steps"]) - 1)

    def _keep(self, team_id: str, meta: dict, src: Path, staging: Path, roster: list[dict]) -> dict:
        """Move an uploaded demo and its metadata into the team (a referenced file stays where it is)."""
        uploaded = self.job["payload"].get("uploads") and Path(self.job["payload"]["uploads"]) in src.parents
        if uploaded:
            dest = workspace.team_dir(team_id) / "demos" / src.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(src, dest)                  # keeps the size and time: the parse cache stays valid
        target = teams.meta_path(team_id, meta["stem"])
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(staging / f"{meta['stem']}.json", target)
        return teams.demo_entry(meta, roster, None if uploaded else src)

    def _add(self) -> None:
        team_id = self.job["team"]
        team = teams.get(team_id)
        gathered = self._gather()
        if not gathered:
            self.summary([])
            raise ValueError("no CS2 demo in the upload")
        sources = self._new_to_team(team_id, team, gathered)
        staging = uploads_dir(self.job["id"]) / "meta"
        metas = self._with_found(self._intake(sources, staging, _estimate(len(team.get("demos", [])) + len(sources))),
                                 staging)
        added, maps = [], set()
        for meta in metas:
            if not rosters.plays_in(meta, team["roster"]):
                self.outcome["left_out"].append(f"{meta['file']} ({team['name']} does not play in it)")
                continue
            added.append(self._keep(team_id, meta, next(s for s in sources if s.stem == meta["stem"]), staging,
                                    team["roster"]))
            maps.add(added[-1]["map"])

        def change(t: dict) -> None:
            t["demos"] += added
            every = teams.metas(team_id, t)
            if every:
                proposal = rosters.propose(every)["roster"]
                t["roster"] = teams.merge_roster(t["roster"], proposal) if t.get("roster_confirmed") else proposal
        teams.update(team_id, change)
        self.summary(added)
        self.group_matches(team_id, {d["file"] for d in added})
        if set(maps) & set(teams.ready_maps_of(teams.get(team_id))):
            self.compute(sorted(maps))
        else:
            self.plan([], replace_from=len(self.job["steps"]) - 1)

    def _new_to_team(self, team_id: str, team: dict, sources: list[Path]) -> list[Path]:
        """The demos the team does not hold yet (by content when both are known, else by name); an upload's demo
        named like a different demo of the team is renamed (<name>-2.dem)."""
        have_sha = {d["sha256"]: d["file"] for d in team.get("demos", []) if d.get("sha256")}
        taken = {Path(d["file"]).stem.lower() for d in team.get("demos", [])}
        out = []
        for src in sources:
            info = self.found.get(src.stem)
            sha = (info or {}).get("sha256")      # known for an upload's demo; a local path may come without it
            if sha and sha in have_sha:
                self.outcome["duplicates"].append({"name": info["source"], "same_as": have_sha[sha]})
                continue
            if not sha and src.stem.lower() in taken:
                self.outcome["duplicates"].append({"name": src.name, "same_as": "a demo already in the team"})
                continue
            if sha and src.stem.lower() in taken:
                k = 2
                while f"{src.stem}-{k}".lower() in taken:
                    k += 1
                renamed = src.with_name(f"{src.stem}-{k}.dem")
                os.replace(src, renamed)
                self.found[renamed.stem] = self.found.pop(src.stem)
                src = renamed
            taken.add(src.stem.lower())
            out.append(src)
        return out

    def summary(self, added: list[dict]) -> None:
        """The job's result in one note: "3 demos added: Ancient vs MOUZ, ...; 1 skipped: notes.txt; 1 rejected:
        x.dem (not a CS2 demo)"; a demo on a map not ready yet is said to be stored."""
        o, parts = self.outcome, []
        n = len(added)
        parts.append(f"{n} demo{'s' if n != 1 else ''} added" + (": " + ", ".join(_demo_words(d) for d in added) if n else ""))
        if o["skipped"]:
            parts.append(f"{len(o['skipped'])} skipped: " + ", ".join(x["name"] for x in o["skipped"]))
        if o["rejected"]:
            parts.append(f"{len(o['rejected'])} rejected: " + ", ".join(f"{x['name']} ({x['why']})" for x in o["rejected"]))
        if o["duplicates"]:
            parts.append(f"{len(o['duplicates'])} already in the team or in the upload twice: "
                         + ", ".join(f"{x['name']} (same as {x['same_as']})" for x in o["duplicates"]))
        if o["left_out"]:
            parts.append(f"{len(o['left_out'])} left out: " + ", ".join(o["left_out"]))
        self.note("; ".join(parts) + ".")

    def group_matches(self, team_id: str, new: set[str]) -> None:
        """Every demo of the team in its match (team.json: match, map_no, match_label); a note for each match of
        two maps or more that this job's demos are in."""
        team = teams.get(team_id)
        found = matches.group(teams.metas(team_id, team))
        where = {m["file"]: (g, k) for g in found for k, m in zip(matches.numbers(g), g)}
        ids = {p["steamid"] for p in team.get("roster", [])}

        def change(t: dict) -> None:
            for d in t.get("demos", []):
                if d["file"] in where:
                    g, k = where[d["file"]]
                    d |= {"match": matches.match_id(g), "map_no": k, "match_label": matches.label(g, ids, team.get("name"))}
        teams.update(team_id, change)
        for g in found:
            if len(g) > 1 and new & {m["file"] for m in g}:
                firsts = {matches.base(m["stem"]): m for m in g}.values()   # a map in parts named once
                self.note(f"One match, {matches.label(g, ids, team.get('name'))}: " + ", ".join(f"{k} {_map_words(m['map'])}"
                                                                     for k, m in enumerate(firsts, 1)) + ".")

    def _delete(self) -> None:
        team_id, payload = self.job["team"], self.job["payload"]
        own = workspace.team_dir(team_id) / "demos" / workspace.safe(payload["file"])
        own.unlink(missing_ok=True)
        teams.meta_path(team_id, Path(payload["file"]).stem).unlink(missing_ok=True)
        self.log(f"{payload['file']} removed")
        team = teams.get(team_id)
        if payload.get("map") and payload["map"] not in teams.maps_of(team):
            teams.remove_map_results(team_id, payload["map"])
            self.log(f"no {payload['map']} demos left: its results were removed")
        self.compute([payload["map"]] if payload.get("map") in teams.maps_of(team) else [])

    def _roster(self) -> None:
        self.compute(self.job["payload"].get("maps"))

    def compute(self, maps: list[str] | None) -> None:
        """Rebuild `maps` (None: every map) and the team-wide kinds, unless a later job of the team will."""
        job, team_id = self.job, self.job["team"]
        placeholder = len(job["steps"]) - 1 if job["steps"] and job["steps"][-1]["name"] == "Build the results" else None
        maps = _union(maps, job["payload"].get("also", []))
        later = self.owner.queued_after(job)
        if later is not None:
            with self.owner.cv:
                later["payload"]["also"] = _union(later["payload"].get("also", []), maps)
            self.plan([], replace_from=placeholder)
            return self.note("The results are rebuilt by the next job of this team, already waiting.")
        team = teams.get(team_id)
        self.work = workspace.team_dir(team_id) / ".work" / job["id"]
        self.work.mkdir(parents=True, exist_ok=True)
        roster_file = self.work / "roster.txt"
        roster_file.write_text("\n".join(rosters.regulars(team["roster"])) + "\n", encoding="utf-8")
        ready = teams.ready_maps_of(team)            # demos on the other maps are stored, not read
        todo = [m for m in (ready if maps is None else maps) if m in ready]
        every = [p for m in ready for p in teams.demo_paths(team_id, team, m)]
        steps = build.prepare_steps([p for m in todo for p in teams.demo_paths(team_id, team, m)], roster_file)
        steps += [s for m in todo for s in build.map_steps(team_id, m, teams.demo_paths(team_id, team, m), roster_file,
                                                            self.work / m)]
        steps += build.overview_steps(team_id, every)
        steps += build.economy_steps(team_id, every, todo)
        steps += build.facts_steps(team_id, every, todo)
        steps += build.replay_steps(every)
        rows = self.plan(steps, replace_from=placeholder)
        if not build.overview_available():
            self.note("Roles, pace and the map overview are not in this build of the app yet.")
        self.run_steps(rows, steps)
        teams.update(team_id, lambda t: t.__setitem__("updated", teams.now()))


def _map_words(name: str | None) -> str:
    """'de_mirage' or 'mirage' -> 'Mirage'; a map outside the pool by its own name ('de_cache' -> 'Cache')."""
    for key, words, game in workspace.MAPS:
        if name in (key, game):
            return words
    return str(name or "an unknown map").removeprefix("de_").capitalize()


def _demo_words(entry: dict) -> str:
    """'Ancient vs MOUZ', or 'Mirage vs MOUZ (stored, map not ready yet)'."""
    words = _map_words(entry.get("map")) + (f" vs {entry['opponent']}" if entry.get("opponent") else "")
    ready = entry.get("map") in [k for k, _, _ in workspace.MAPS] and workspace.map_ready(entry["map"])
    return words if ready else words + " (stored, map not ready yet)"


def _estimate(n_demos: int) -> float:
    """The placeholder weight of the results before the maps are known (one map)."""
    return sum(config.APP_JOB_STEP_SEC.values()) * max(n_demos, 1) / 10
