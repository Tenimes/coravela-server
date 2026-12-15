# The Coravela app (Phases 1 and 2): how to run it

One local web app: a sidebar of teams; in a team its overview (roles, pace, movement, economy, saves), each
map's overview, T and CT formations and indicators (plays, economy, change of plan, pushing), and its demos. Ancient only for now (the other maps are shown as coming). Everything runs on this laptop; the browser
talks to `http://127.0.0.1:8790/` only.

All commands are PowerShell, run from the repository folder, with the venv's Python.

## 1. Get the branch

```powershell
cd C:\path\to\coravela-software
git fetch origin app
git switch app                 # first time: git switch -c app --track origin/app
git pull
.\.venv\Scripts\python.exe -m src.tests      # the quick checks, about a minute; all must say PASS or SKIP
```

## 2. Start the app

```powershell
.\.venv\Scripts\python.exe -m src.app --port 8790 --open
```

Open **http://127.0.0.1:8790/** (`--open` does it for you). Leave the window running; Ctrl+C stops the app.
Teams, demos, results and jobs live in `workspace\` (gitignored); `--workspace D:\coravela-ws` puts them elsewhere.

## 3. Create a team from your demos

**A. In the app (simplest).** On the start page, *Choose demos* (or drop the `.dem` files, or archives of them:
see *Uploads* below), optionally name the team, *Add team*. The app copies the demos into the workspace, proposes the roster from the players it finds (a
sixth player with enough rounds is proposed as a stand-in), then builds every result. Its progress is on the
team's *Demos* tab. A new demo costs about 6 minutes of one core the first time (parsed, then area control, fog and
the other per-demo reads, all cached; a demo already read costs seconds, even when added to a second team), and a
map's results about 10 more minutes of one core for ten demos. The job spreads both over the cores: demos side by
side, then maps and sides side by side, so ten demos take about 15 minutes on 8 cores and six maps of ten about an
hour (`APP_PIPELINE_WORKERS` in `src/config.py`: 0 = one per core, at most one per 3 GB of memory; 1 = one at a time;
every value gives the same results). Phase 2 adds three team steps of about a minute each for ten demos, movement,
saves and economy, run beside the map's builders (the economy last, after the formations). For scale: three demos
already read once took about 7 minutes from upload to the last step on a 2-core machine; removing one of them, about
a minute.
Check the roster on the Demos tab and confirm it; a change of the regulars rebuilds the results.

**B. Demos already on disk, without copying them.** With the app running, in a second PowerShell window:

```powershell
$demos = (Get-ChildItem .\data\*.dem).FullName
$body  = @{ paths = $demos } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8790/api/teams -ContentType 'application/json' -Body $body
```

It answers `{job_id: ...}`; the team appears in the sidebar and its Demos tab shows the job. The demos stay where
they are (the team references them), so do not move or delete them.

Each job first prepares every demo (its own reads, demos side by side). Then, per map: plan changes, indicators
(T, CT), formations and player cards (T, CT), play matching (T, CT), CT pushes; for the team: roles, pace and map
overview, movement, saves (retakes and post-plants), economy; and it packs every demo's rounds for the replay, so the
first open of a round is fast. A step starts as soon as what it reads is there (the indicators wait for the plan
changes, the formations for the indicators, the economy for every map's formations; the rest only for the prepared
demos), the longest first. The Demos tab shows each step's state while the job runs.

**C. The dev team FUT from results you already have (optional).** If a folder holds the builders' JSON
(`formation_T.json`, `formation_CT.json`, `indicators_T.json`, `indicators_CT.json`, `ct_pushes.json`,
`plan_changes_T.json`, `plan_changes_CT.json`, `playmatch_T.json`, `playmatch_CT.json`) for the ten FUT demos in
`data\`, and `roster.txt` lists the five regulars' steamids:

```powershell
.\.venv\Scripts\python.exe -m src.app.fixture --from C:\path\to\results --roster C:\path\to\roster.txt
.\.venv\Scripts\python.exe -m src.app.pipeline.warm (Get-ChildItem .\data\*.dem).FullName
```

The first line writes the team (each demo with its date, rounds and score, read from the parsed demo), copies the
results, then computes the overview's results itself (roles, pace, map overview, then movement, economy and saves:
a few minutes, longer the first time the per-demo caches are built), so no tab says "not computed yet". The second packs the rounds for the replay. Then start the app (step 2).

Once FUT is in the workspace, `.\.venv\Scripts\python.exe -m src.app.fixture` with no arguments keeps its results
and roster and recomputes the overview; `.\.venv\Scripts\python.exe -m src.app.compute --team
workspace\teams\fut\team.json` recomputes only roles, pace and map overview, and `src.app.compute.movement`,
`src.app.compute.economy`, `src.app.compute.saves` with the same `--team` argument each recompute one Phase 2 result
(any team: its demos and results folder come from its team.json; the economy reads the formations' results, so run it
after them).

**Uploads: what the app takes, and its limits.** A bare `.dem`; a demo compressed alone (`.dem.gz`, `.dem.bz2`,
`.dem.xz`, `.dem.zst`); archives `.zip`, `.rar` (as HLTV ships them), `.7z`, `.tar`, `.tar.gz`, with folders inside,
several maps of a match, several archives in one upload, and one archive inside another (a `.rar` inside the `.zip`,
no deeper). A file counts by its first bytes, not its name: only CS2 demos (`PBDEMS2`) are kept; a readme, a picture
or a CS:GO demo is reported and dropped. An archive with a path leaving its folder (`..`, `/`, `C:`), a link, a
device, two entries of one name, a password, split volumes, or that unpacks to more than 20 times its size is refused
whole. The same demo twice (by content) is kept once, also against the team's demos. The job's notes say it in one
line (*3 demos added: Ancient vs MOUZ, ...; 1 skipped: notes.txt; 1 rejected: fake.dem (not a CS2 demo)*), group the
maps of each match in order, and say *stored, map not ready yet* for a map without regions (it is kept and read once
its regions are drawn). Every limit (upload size, files, ratio, nesting, a team's disk quota, jobs and uploads at
once) is an `APP_UPLOAD_*` / `APP_UNPACK_*` / `APP_TEAM_QUOTA_BYTES` / `APP_JOB_MAX_*` constant in `src/config.py`.
A `.rar` needs `unrar` or `bsdtar` on the machine: Windows 10 and 11 have bsdtar already (`tar.exe`); on Linux,
`apt install unrar` or `apt install libarchive-tools`. On a server, set `APP_LOCAL_PATHS = False` (way B above reads
any `.dem` path on the server's disk).

## 4. Where things are

| Page | Address |
|---|---|
| Start (add a team) | `#/` |
| Team overview: roles, pace, then the Movement, Economy and Saves panels | `#/team/<id>` |
| Map overview: both sides, then Where they move (heat maps) and After the plant (retakes, post-plants, every save round) | `#/team/<id>/map/ancient` |
| Formations | `#/team/<id>/map/ancient/T/formations` (or `CT`) |
| Indicators: plays | `#/team/<id>/map/ancient/T/indicators/plays` |
| Indicators: economy (spend or save, calling their buy, plays by buy, the money estimate; T and CT) | `.../T/indicators/economy` |
| Indicators: change of plan (T), pushing (CT) | `.../T/indicators/plan-changes`, `.../CT/indicators/pushing` |
| Demos (add, delete, roster, job progress) | `#/team/<id>/demos` |
| Ask (questions in plain English, answered from the team's facts) | `#/team/<id>/ask` |

Keys: `t` / `c` switch the side and keep your place.

## 5. Ask: questions in plain English

The Ask tab answers a coach's question ("which site do they go when they buy a P250?") from the team's facts
(`results/general/facts.json`, one of the job's team steps): Claude writes typed queries, the code counts, Claude
phrases the answer, and every number in it is checked against what the queries returned (`designs/chat_design.md`).
It needs an Anthropic API key in the window that starts the app:

```powershell
$env:ANTHROPIC_API_KEY = "sk-ant-..."
.\.venv\Scripts\python.exe -m src.app --port 8790 --open
```

A team built before this step has no facts yet: `.\.venv\Scripts\python.exe -m src.app.compute.facts --team
workspace\teams\<id>\team.json` computes them (seconds once the demos' caches exist). The model is `CHAT_MODEL` in
`src/config.py`; each question costs one to six cents (more with a cold prompt cache, the first question after five
quiet minutes). Under each answer a muted line gives its tokens and estimated price and the day's spend; past
`CHAT_DAILY_USD_CAP` (default $5) the chat answers "the daily limit is reached" until midnight without calling the
model. The day's spend is in `workspace\chat_usage.json`.
