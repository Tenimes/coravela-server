// The Demos view (#/team/<id>/demos): the demos a team is read from, adding (drop or choose .dem files) and deleting
// them, the roster the app proposed (regulars, stand-ins and whom each replaces) for the founder to confirm or edit,
// and the team's job: its steps, progress and log, followed each second, found again after a reload (team.json `job`).
// "Our team" in the heading marks the team as the coach's own (PUT /api/teams/<id>/own, team.json "own"): the Ask
// chat's analyst then searches its rounds and compares its style with the scouted teams' (designs/analyst_design.md 5).

import { shown } from '../components/roster_shown.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const ACTIVE = new Set(['queued', 'running']);
const STATE_WORD = { queued: 'Waiting', running: 'Working', done: 'Done', failed: 'Failed' };
let timer = null;
let saved = null;                      // the roster's "Saved." across the redraw that follows it: {id, text, until}
// a file size people read: under 1 MB in kB (a small archive is not '0 MB'), else whole MB
const size = (b) => (b < 1e6 ? `${Math.max(1, Math.round(b / 1e3))} kB` : `${Math.round(b / 1e6)} MB`);
let live = null;

const CSS = `
.demos { display: grid; gap: var(--sp-5, 24px); max-width: 1120px; font-variant-numeric: tabular-nums lining-nums; }
.demos__head { display: flex; align-items: baseline; justify-content: flex-start; gap: 8px 16px; flex-wrap: wrap; }
.demos__own { margin-left: auto; display: inline-flex; align-items: baseline; gap: var(--sp-2, 8px); font-size: var(--fs-cap, 12px); color: var(--ash); }
.demos__own .pill:not([aria-pressed="true"]) { color: var(--ash); }
.demos__head h2 { font-size: var(--fs-title, 20px); font-weight: 600; font-stretch: 112%; letter-spacing: 0; line-height: 1.2; text-transform: none; }
.demos__grid { display: grid; grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr); gap: var(--sp-6, 32px) var(--sp-7, 48px); align-items: start; }
[data-read-only] .demos__grid { grid-template-columns: 1fr; }
.demos__side { display: grid; gap: var(--sp-6, 32px); min-width: 0; }
/* a block of the page: a hairline above it, no box (designs/visual_language.md section 6) */
.demos__box { border: 0; border-top: 1px solid var(--line); border-radius: 0; background: none; padding: var(--sp-4, 16px) 0 0; }
@media (max-width: 900px) { .demos__grid { grid-template-columns: 1fr; } }
.demos h3 { font-size: var(--fs-ui, 13px); font-weight: 600; margin-bottom: var(--sp-3, 12px); }
.demos__list { min-width: 0; }
.demos table { width: 100%; border-collapse: collapse; font-size: var(--fs-ui, 13px); }
.demos th { text-align: left; font-weight: 400; color: var(--ash); font-size: var(--fs-cap, 12px); padding: 0 var(--sp-3, 12px) var(--sp-2, 8px) 0; border-bottom: 1px solid var(--line-strong); }
.demos th.num-cell { text-align: right; }
.demos td { padding: var(--sp-2, 8px) var(--sp-3, 12px) var(--sp-2, 8px) 0; border-bottom: 1px solid var(--line); vertical-align: baseline; }
.demos td.num-cell { white-space: nowrap; text-align: right; }
.demos td.date { text-align: left; }
.demos td.date { color: var(--ash); }
.demos .won { color: var(--ink); font-weight: 600; }
.demos .lost { color: var(--ash); }
.demos .file { color: var(--dim); font-size: var(--fs-cap, 12px); max-width: 30ch; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 2px; }
.demos .del { font: inherit; font-size: var(--fs-cap, 12px); color: var(--dim); background: none; border: 1px solid transparent; border-radius: var(--r-sm, 3px); padding: var(--sp-1, 4px) var(--sp-3, 12px); cursor: pointer; transition: color 0.1s, border-color 0.1s; }
.demos tr:hover .del { color: var(--ash); border-color: var(--line-strong); }
.demos .del:hover { color: var(--ink); border-color: var(--ink); }
.demos .del:focus-visible { outline: 2px solid var(--flame); outline-offset: 2px; }
.demos .del--yes, .demos tr:hover .del--yes { color: var(--ink); border-color: var(--ink); font-weight: 600; }
.demos .table-wrap { overflow-x: auto; }
@media (max-width: 600px) { .demos .file, .demos .col-map { display: none; } .demos td, .demos th { padding-right: 8px; } .demos .del { color: var(--ash); border-color: var(--line-strong); } }
.job { display: grid; gap: var(--sp-4, 16px); }
.job__top { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.job__step { font-size: var(--fs-body, 15px); font-weight: 600; }
.job__when { margin-left: auto; font-size: var(--fs-ui, 13px); color: var(--ash); }
.job__steps { display: grid; gap: 8px; font-size: var(--fs-ui, 13px); }
.job__steps li { display: flex; gap: 12px; align-items: center; color: var(--ash); }
.job__steps li i { width: 6px; height: 6px; background: var(--line-strong); flex: none; }
.job__steps li.is-done i { background: var(--ash); }
.job__steps li.is-running { color: var(--ink); font-weight: 600; }
.job__steps li.is-running i { background: var(--flame); }
.job__steps li.is-failed { color: var(--ink); }
.job__steps li.is-failed i { background: var(--ink); }
.job__steps li.is-skipped { text-decoration: line-through; }
.job__notes { display: grid; gap: 4px; font-size: var(--fs-ui, 13px); color: var(--ash); }
.job details pre { white-space: pre-wrap; font-size: var(--fs-cap, 12px); color: var(--ash); background: var(--surface); border-radius: var(--r-sm, 3px); padding: var(--sp-3, 12px) var(--sp-4, 16px); max-height: 260px; overflow: auto; margin: 8px 0 0; }
.job details[data-steps] .job__steps { margin-top: 12px; }
.job summary { cursor: pointer; font-size: var(--fs-ui, 13px); color: var(--ash); }
.job__state { font-size: var(--fs-ui, 13px); font-weight: 600; color: var(--ink); }
.job__state.is-quiet { font-weight: 400; color: var(--ash); }
.roster { display: grid; gap: 12px; }
.roster__row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: var(--sp-2, 8px) var(--sp-3, 12px); align-items: center; padding: var(--sp-2, 8px) 0; border-top: 1px solid var(--line); }
.roster__who b { font-weight: 600; }
.roster__who small { display: block; color: var(--dim); font-size: var(--fs-cap, 12px); font-variant-numeric: tabular-nums; }
.roster__show { grid-column: 1 / -1; display: flex; gap: var(--sp-2, 8px); align-items: center; font-size: var(--fs-cap, 12px); color: var(--ash); cursor: pointer; }
.roster__show input { accent-color: var(--ink); margin: 0; }
.roster__note { font-size: var(--fs-cap, 12px); color: var(--ash); }
.demos .drop h3, .roster h3 { margin: 0; }
.roster input[type=text] { width: 100%; min-width: 0; }
.roster select, .roster input[type=text] { font: inherit; font-size: var(--fs-ui, 13px); color: var(--ink); background: var(--surface); border: 1px solid var(--line-strong); border-radius: var(--r-sm, 3px); padding: var(--sp-2, 8px) var(--sp-3, 12px); }
.roster select:focus-visible, .roster input:focus-visible { outline: 2px solid var(--flame); outline-offset: 2px; }
.roster__names { display: grid; grid-template-columns: 1fr 120px; gap: 8px; }
.roster__names label { display: grid; gap: 4px; font-size: var(--fs-cap, 12px); color: var(--ash); }
.roster__replaces { grid-column: 1 / -1; font-size: var(--fs-cap, 12px); color: var(--ash); display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.roster__go { display: flex; gap: var(--sp-3, 12px); align-items: center; flex-wrap: wrap; font-size: var(--fs-ui, 13px); margin-top: var(--sp-2, 8px); }
.roster__warn { font-size: var(--fs-ui, 13px); color: var(--ink); }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
@media (prefers-reduced-motion: reduce) { .demos .del { transition: none; } }
`;

function style() {
  if (document.getElementById('demos-view-css')) return;
  const s = document.createElement('style');
  s.id = 'demos-view-css';
  s.textContent = CSS;
  document.head.appendChild(s);
}

export async function render(el, ctx) {
  style();
  const id = ctx.params.id;
  live = { el, ctx, id, team: null, job: null };
  el.innerHTML = `<section class="demos">
    <div class="demos__head"><h2 class="display">Demos</h2><span class="muted" data-count></span>
      <span class="demos__own" data-write><span data-own-status role="status"></span><button class="pill" type="button" data-rebuild
        title="Read every map of this team again with this version of the app: after an update, or when a page says its results or the Ask chat's facts are out of date">Read again</button><button class="pill" type="button" data-own aria-pressed="false"
        title="Mark these demos as your own team's: the Ask chat can then compare you with the teams you scout">Our team</button></span></div>
    <div class="demos__box job" data-job hidden></div>
    <div class="demos__grid">
      <div class="demos__list"><h3>The demos read</h3><div class="table-wrap" data-list></div></div>
      <div class="demos__side" data-write>
        <form class="demos__box drop" data-add novalidate>
          <h3>Add demos</h3>
          <label class="drop__zone"><input name="demos" type="file" accept=".dem,.gz,.bz2,.xz,.zst,.zip,.rar,.7z,.tar,.tgz" multiple>
            <b>Choose demos</b><span data-picked>or drop demos or archives here</span></label>
          <div class="drop__go"><button class="pill pill--solid" type="submit" disabled>Add</button><span class="muted" data-status role="status"></span></div>
          <div class="drop__bar" hidden><i></i></div>
        </form>
        <form class="demos__box roster" data-roster novalidate></form>
      </div>
    </div>
  </section>`;
  wireAdd(el.querySelector('[data-add]'));
  el.querySelector('[data-own]').addEventListener('click', toggleOwn);
  el.querySelector('[data-rebuild]').addEventListener('click', rebuild);
  await load();
}

async function load() {
  const { ctx, id, el } = live;
  let team;
  try { team = await ctx.api.get(`/teams/${encodeURIComponent(id)}`, { signal: ctx.signal }); } catch (e) {
    if (e.name === 'AbortError') return;
    el.querySelector('[data-list]').innerHTML = `<p class="muted">This team could not be read: ${esc(e.message)}</p>`;
    return;
  }
  live.team = team;
  drawList(team);
  drawRoster(team);
  drawOwn(team);
  if (saved && saved.id === id && Date.now() < saved.until) el.querySelector('[data-roster-status]').textContent = saved.text;
  saved = null;
  if (team.job) follow(team.job, true);
}

// ─── our team ────────────────────────────────────────────────────────────────

function drawOwn(team) {
  const b = live.el.querySelector('[data-own]');
  b.setAttribute('aria-pressed', String(team.own === true));
}

async function toggleOwn() {
  const { ctx, id, el } = live;
  const b = el.querySelector('[data-own]'), status = el.querySelector('[data-own-status]');
  const own = b.getAttribute('aria-pressed') !== 'true';
  b.disabled = true;
  status.textContent = '';
  try {
    const res = await ctx.api.put(`/teams/${encodeURIComponent(id)}/own`, { own });
    if (!live) return;
    live.team = res.team || { ...live.team, own };
    drawOwn(live.team);
    ctx.refreshTeams?.();
  } catch (e) {
    if (live) status.textContent = `Not saved: ${e.message}`;
  } finally {
    b.disabled = false;
  }
}

// ─── read every map again ────────────────────────────────────────────────────

async function rebuild() {
  const { ctx, id, el } = live;
  const b = el.querySelector('[data-rebuild]'), status = el.querySelector('[data-own-status]');
  b.disabled = true;
  status.textContent = '';
  try {
    const { job_id: job } = await ctx.api.post(`/teams/${encodeURIComponent(id)}/rebuild`);
    if (live) follow(job);
  } catch (e) {
    if (live) { status.textContent = `Not started: ${e.message}`; b.disabled = false; }
  }
}

// ─── the demos ───────────────────────────────────────────────────────────────

function drawList(team) {
  const { el } = live;
  const demos = joinParts([...(team.demos || [])].sort((a, b) => String(b.date || '').localeCompare(String(a.date || '')) || a.file.localeCompare(b.file)));
  const rounds = demos.reduce((n, d) => n + (d.rounds || 0), 0);
  const games = team.played?.matches;
  el.querySelector('[data-count]').textContent = demos.length
    ? `${demos.length} map${demos.length === 1 ? '' : 's'}${games ? ` in ${games} match${games === 1 ? '' : 'es'}` : ''}${rounds ? `, ${rounds} rounds` : ''}` : '';
  const box = el.querySelector('[data-list]');
  if (!demos.length) { box.innerHTML = '<p class="muted">No demos yet. Add some on the right.</p>'; return; }
  box.innerHTML = `<table><thead><tr><th>Date</th><th>Opponent</th><th class="col-map">Map</th><th class="num-cell">Score</th><th class="num-cell">Rounds</th><th data-write><span class="sr-only">Delete</span></th></tr></thead><tbody>${
    demos.map((d) => `<tr>
      <td class="num-cell date">${esc(d.date || '')}</td>
      <td><b>${esc(d.opponent || 'unknown')}</b><div class="file" title="${esc(d.files.join(', '))}">${esc(d.event ? `${d.event.replace(/-/g, ' ')}, ` : '')}${esc(d.files.length > 1 ? `in ${d.files.length} parts: ${d.files.join(', ')}` : d.file)}</div></td>
      <td class="col-map">${esc(cap(d.map || ''))}</td>
      <td class="num-cell">${score(d.score)}</td>
      <td class="num-cell">${esc(d.rounds ?? '')}</td>
      <td data-write>${d.files.map((f, k) => `<button class="del" type="button" data-del="${esc(f)}">Delete${d.files.length > 1 ? ` part ${k + 1}` : ''}</button>`).join('')}</td></tr>`).join('')}</tbody></table>`;
  box.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', () => askDelete(b)));
}

// the files of one map recorded in parts (same match and map number) as one row: rounds and score added up
function joinParts(demos) {
  const out = [];
  const at = new Map();
  for (const d of demos) {
    const key = d.match && d.map_no ? `${d.match}|${d.map_no}` : d.file;
    const row = at.get(key);
    if (!row) { const r = { ...d, files: [d.file] }; at.set(key, r); out.push(r); continue; }
    row.files.push(d.file);
    row.files.sort();
    row.rounds = (row.rounds || 0) + (d.rounds || 0);
    const [a, b] = [row.score, d.score].map((x) => String(x || '').split('-').map(Number));
    row.score = a.length === 2 && b.length === 2 && ![...a, ...b].some(Number.isNaN) ? `${a[0] + b[0]}-${a[1] + b[1]}` : '';
  }
  return out;
}

function askDelete(button) {
  if (button.dataset.armed) return remove(button.dataset.del, button);
  button.dataset.armed = '1';
  button.classList.add('del--yes');
  button.textContent = 'Delete for good?';
  setTimeout(() => { if (button.isConnected && !button.disabled) { delete button.dataset.armed; button.classList.remove('del--yes'); button.textContent = 'Delete'; } }, 4000);
}

async function remove(file, button) {
  const { ctx, id } = live;
  button.disabled = true;
  button.textContent = 'Deleting';
  try {
    const { job_id: job } = await ctx.api.del(`/teams/${encodeURIComponent(id)}/demos/${encodeURIComponent(file)}`);
    await refreshTeam();
    follow(job);
  } catch (e) {
    button.disabled = false;
    button.textContent = 'Delete';
    showStatus(`It could not be deleted: ${e.message}`);
  }
}

function wireAdd(form) {
  const input = form.querySelector('input[type=file]');
  const zone = form.querySelector('.drop__zone');
  const go = form.querySelector('button');
  const picked = form.querySelector('[data-picked]');
  let files = [];
  const pick = (list) => {
    files = [...list].filter((f) => /\.(dem|gz|bz2|xz|zst|zip|rar|7z|tar|tgz)$/i.test(f.name));
    picked.textContent = files.length ? `${files.length} file${files.length === 1 ? '' : 's'}, ${size(files.reduce((a, f) => a + f.size, 0))}`
      : 'or drop demos or archives here';
    go.disabled = !files.length;
  };
  input.addEventListener('change', () => pick(input.files));
  zone.addEventListener('dragover', (e) => { e.preventDefault(); zone.classList.add('is-over'); });
  zone.addEventListener('dragleave', () => zone.classList.remove('is-over'));
  zone.addEventListener('drop', (e) => { e.preventDefault(); zone.classList.remove('is-over'); pick(e.dataTransfer.files); });
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!files.length) return;
    const bar = form.querySelector('.drop__bar');
    const data = new FormData();
    for (const f of files) data.append('demos', f, f.name);
    go.disabled = true;
    bar.hidden = false;
    try {
      const { job_id: job } = await live.ctx.api.upload(`/teams/${encodeURIComponent(live.id)}/demos`, data, (x) => {
        bar.firstElementChild.style.width = `${Math.round(x * 100)}%`;
        showStatus(`Uploading, ${Math.round(x * 100)}%`);
      });
      showStatus('Uploaded. The demos are read below.');
      files = [];
      input.value = '';
      picked.textContent = 'or drop demos or archives here';
      bar.hidden = true;
      await refreshTeam();
      follow(job);
    } catch (err) {
      go.disabled = false;
      showStatus(`The upload failed: ${err.message}`);
    }
  });
}

function showStatus(text) {
  const s = live && live.el.querySelector('[data-status]');
  if (s) s.textContent = text;
}

// ─── the roster ──────────────────────────────────────────────────────────────

function drawRoster(team) {
  const form = live.el.querySelector('[data-roster]');
  const roster = team.roster || [];
  const regulars = roster.filter((p) => !p.stand_in);
  form.innerHTML = `<h3>Roster</h3>
    ${team.roster_confirmed === false ? '<p class="roster__warn">Proposed from the demos. Check it, then confirm.</p>' : ''}
    <div class="roster__names">
      <label>Team name<input type="text" name="name" value="${esc(team.name || '')}" maxlength="64"></label>
      <label>Tag<input type="text" name="tag" value="${esc(team.tag || '')}" maxlength="12"></label>
    </div>
    <div>${roster.map((p, i) => `<div class="roster__row" data-i="${i}">
      <div class="roster__who"><b>${esc(p.name)}</b><small>${esc(playedText(p.steamid))} · ${esc(p.steamid)}</small></div>
      <select name="role" aria-label="Role of ${esc(p.name)}">
        <option value="regular"${p.stand_in ? '' : ' selected'}>Regular</option>
        <option value="stand_in"${p.stand_in ? ' selected' : ''}>Stand-in</option>
        <option value="out">Not in the team</option>
      </select>
      <label class="roster__show"><input type="checkbox" name="shown"${shown(p) ? ' checked' : ''}> Show in the report</label>
      ${p.stand_in ? `<div class="roster__replaces">Played for
        <select name="replaces"><option value="">nobody in particular</option>${regulars.map((r) =>
          `<option value="${esc(r.steamid)}"${r.steamid === p.replaces ? ' selected' : ''}>${esc(r.name)}</option>`).join('')}</select></div>` : ''}
    </div>`).join('')}</div>
    <div class="roster__go"><button class="pill pill--solid" type="submit">${team.roster_confirmed === false ? 'Confirm roster' : 'Save roster'}</button>
      <span class="muted" data-roster-status role="status"></span></div>
    <p class="roster__note">The regulars are the team the results follow; a stand-in's rounds still count. Changing who is a regular reads every map again.
      Show in the report: whether the pages list him (on by default for the regulars, off for a stand-in); his rounds count either way, and nothing is read again.</p>`;
  form.querySelectorAll('select[name=role]').forEach((s) => s.addEventListener('change', () => {
    const i = Number(s.closest('[data-i]').dataset.i);
    const p = live.team.roster[i];
    // a new role takes its default for the report (regulars shown, stand-ins hidden) until the switch is set again
    const redraw = () => { const t = readForm(form); delete t.roster[i].shown; drawRoster(t); };
    if (s.value === 'stand_in' && !p.stand_in) { live.team.roster[i] = { ...p, stand_in: true }; redraw(); }
    if (s.value === 'regular' && p.stand_in) { const { stand_in, replaces, ...rest } = p; live.team.roster[i] = rest; redraw(); }
  }));
  form.onsubmit = (e) => { e.preventDefault(); saveRoster(form); };
}

// "7 of 9 matches, 12 of 15 maps": how much of the team's demos a player is in (the server counts a map in parts once)
function playedText(steamid) {
  const all = live.team?.played;
  if (!all) return '';
  const me = all.by?.[steamid] || { matches: 0, maps: 0 };
  return `${me.matches} of ${all.matches} match${all.matches === 1 ? '' : 'es'}, ${me.maps} of ${all.maps} map${all.maps === 1 ? '' : 's'}`;
}

function readForm(form) {
  const t = live.team;
  t.name = form.elements.name.value;
  t.tag = form.elements.tag.value;
  form.querySelectorAll('[data-i]').forEach((row) => {
    const p = t.roster[Number(row.dataset.i)];
    p.out = row.querySelector('select[name=role]').value === 'out';
    p.shown = row.querySelector('input[name=shown]').checked;
    const rep = row.querySelector('select[name=replaces]');
    if (rep) { if (rep.value) p.replaces = rep.value; else delete p.replaces; }
  });
  return t;
}

async function saveRoster(form) {
  const status = form.querySelector('[data-roster-status]');
  const t = readForm(form);
  const roster = t.roster.filter((p) => !p.out).map(({ out, ...p }) => p);
  if (!roster.some((p) => !p.stand_in)) { status.textContent = 'Keep at least one regular.'; return; }
  status.textContent = 'Saving';
  try {
    const res = await live.ctx.api.put(`/teams/${encodeURIComponent(live.id)}/roster`, { roster, name: t.name, tag: t.tag });
    live.team = { ...res.team, played: live.team.played };   // the roster's answer has no counts; the demos are the same
    drawRoster(live.team);
    const said = res.job_id ? 'Saved. The maps are read again below.' : 'Saved.';
    live.el.querySelector('[data-roster-status]').textContent = said;
    // refreshTeams draws the view again (the team's name may have changed): the next drawing says it again
    saved = { id: live.id, text: said, until: Date.now() + 5000 };
    live.ctx.refreshTeams?.();
    if (res.job_id) follow(res.job_id);
  } catch (e) {
    status.textContent = `It could not be saved: ${e.message}`;
  }
}

// ─── the job ─────────────────────────────────────────────────────────────────

function follow(jobId, quiet = false) {
  stop();
  const { ctx } = live;
  const tick = async () => {
    let job;
    try { job = await ctx.api.get(`/jobs/${encodeURIComponent(jobId)}`, { signal: ctx.signal }); } catch (e) {
      if (!live) return;
      if (e.name !== 'AbortError' && !quiet) drawJob({ id: jobId, state: 'failed', step: 'This job could not be read', steps: [], notes: [], log_tail: [] });
      stop();
      return;
    }
    if (!live) return;
    const wasActive = live.job && ACTIVE.has(live.job.state);
    live.job = job;
    drawJob(job);
    if (!ACTIVE.has(job.state)) {
      stop();
      if (wasActive) finished();
    }
  };
  tick();
  timer = setInterval(tick, 1000);
}

async function finished() {
  const { ctx, id } = live;
  ctx.api.invalidate(`/teams/${encodeURIComponent(id)}/results`);
  ctx.refreshTeams?.();
  await refreshTeam();
}

async function refreshTeam() {
  if (!live) return;
  try {
    live.team = await live.ctx.api.get(`/teams/${encodeURIComponent(live.id)}`, { signal: live.ctx.signal });
    if (!live) return;
    drawList(live.team);
    drawRoster(live.team);
    drawOwn(live.team);
  } catch { /* the next poll tries again */ }
}

function drawJob(job) {
  const box = live.el.querySelector('[data-job]');
  box.hidden = false;
  live.el.querySelector('[data-rebuild]').disabled = ACTIVE.has(job.state);
  const pct = Math.round((job.progress || 0) * 100);
  const badge = ACTIVE.has(job.state) ? 'job__state is-quiet' : 'job__state';
  const what = { create: 'Reading the new team', add: 'Adding demos', delete: 'Removing a demo', roster: 'Reading again after the roster change',
    rebuild: 'Reading every map again' }[job.kind] || 'Job';
  const when = job.finished ? `finished ${job.finished.replace('T', ' ')}` : job.started ? `started ${job.started.replace('T', ' ')}${eta(job)}` : 'waiting for the team\'s earlier job';
  const open = box.querySelector('details[data-log]')?.open;
  const stepsOpen = box.querySelector('details[data-steps]')?.open;
  box.innerHTML = `<div class="job__top"><span class="${badge}">${esc(STATE_WORD[job.state] || job.state)}</span>
      <span class="job__step">${esc(what)}${ACTIVE.has(job.state) && job.step ? `: ${esc(job.step)}` : ''}</span>
      <span class="job__when">${esc(when)}</span></div>
    <div class="drop__bar" title="${pct}%"><i style="width:${pct}%"></i></div>
    ${job.error ? `<p class="roster__warn">${esc(job.error)}</p>` : ''}
    ${(job.notes || []).length ? `<div class="job__notes">${job.notes.map((n) => `<p>${esc(n)}</p>`).join('')}</div>` : ''}
    ${(job.steps || []).length ? (job.state === 'done'
      ? `<details data-steps${stepsOpen ? ' open' : ''}><summary>${job.steps.length} steps</summary>${steps(job)}</details>` : steps(job)) : ''}
    <details data-log${open ? ' open' : ''}><summary>Log</summary><pre>${esc((job.log_tail || []).join('\n'))}</pre></details>`;
  const pre = box.querySelector('pre');
  if (pre) pre.scrollTop = pre.scrollHeight;
}

function steps(job) {
  const part = (s) => (s.state === 'running' && s.of
    ? ` (${s.read || 0} of ${s.of} demos read${s.part ? `, ${Math.round(s.part * 100)}%` : ''})` : '');
  // how long a step took, or has been running
  const took = (s) => (s.t0 ? ` · ${span((s.t1 ? Date.parse(s.t1) : Date.now()) - Date.parse(s.t0))}` : '');
  return `<ol class="job__steps">${job.steps.map((s) => `<li class="is-${esc(s.state)}"><i></i>${esc(s.name)}${esc(part(s))}${esc(took(s))}</li>`).join('')}</ol>`;
}

/** the time a running job has left and when it should end: its time so far over its share done (the steps'
 *  weights are estimates, so a rough figure, only once 3% is done) */
function eta(job) {
  const p = job.progress || 0, gone = Date.now() - Date.parse(job.started);
  if (!ACTIVE.has(job.state) || p < 0.03 || !(gone > 0)) return '';
  const left = gone * (1 - p) / p;
  const end = new Date(Date.now() + left).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  return ` · ${Math.round(p * 100)}% · about ${span(left)} left (around ${end})`;
}

/** a duration in words: "45 s", "12 min", "1 h 05 min" */
function span(ms) {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s} s`;
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} min`;
}

function cap(s) { return s ? s[0].toUpperCase() + s.slice(1) : s; }

/** "13-6" as the page writes a score: an en dash, the team's won maps in the accent */
function score(text) {
  const m = /^(\d+)\s*[-–:]\s*(\d+)$/.exec(String(text || ''));
  if (!m) return esc(text || '');
  return `<span class="${+m[1] > +m[2] ? 'won' : 'lost'}">${m[1]}–${m[2]}</span>`;
}

function stop() { if (timer) clearInterval(timer); timer = null; }

export function dispose() { stop(); live = null; }
