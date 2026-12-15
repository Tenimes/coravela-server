// The start: add a team from its demos (POST /api/teams, then the job's progress), or open one already here. A
// read-only server (ctx.readOnly) adds nothing: the start is its first team.

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
let timer = null;
// a file size people read: under 1 MB in kB (a small archive is not '0 MB'), else whole MB
const size = (b) => (b < 1e6 ? `${Math.max(1, Math.round(b / 1e3))} kB` : `${Math.round(b / 1e6)} MB`);

export async function render(el, ctx) {
  let teams = [];
  try { teams = await ctx.api.get('/teams', { signal: ctx.signal }); } catch { /* none yet */ }
  if (ctx.readOnly) {
    if (teams.length) location.replace(`#/team/${encodeURIComponent(teams[0].id)}`);
    else el.innerHTML = '<section class="note-panel"><h2>No team yet</h2></section>';
    return;
  }
  const ready = (ctx.maps || []).filter((m) => m.ready).map((m) => m.name);
  const maps = ready.length ? ` Maps read: ${ready.length > 1 ? `${ready.slice(0, -1).join(', ')} and ${ready[ready.length - 1]}` : ready[0]}.` : '';
  el.innerHTML = `<section class="welcome">
    <h2 class="display welcome__title"><span>Add a</span><span class="indent">team.</span></h2>
    <div class="welcome__grid">
      <p class="welcome__lede">Drop in a team's demos. Coravela proposes the roster from the players it finds, then reads
        every round: their setups, what gives each plan away and how they push.${esc(maps)}</p>
      <form class="drop" novalidate>
        <label class="drop__zone" for="demo-files">
          <input id="demo-files" name="demos" type="file" accept=".dem,.gz,.bz2,.xz,.zst,.zip,.rar,.7z,.tar,.tgz" multiple>
          <b>Choose demos</b><span data-picked>or drop demos or archives here</span>
        </label>
        <label class="drop__name">Team name <small>Optional. Left empty, it is taken from the demos.</small>
          <input name="name" type="text" autocomplete="off" spellcheck="false" placeholder="From the demos"></label>
        <div class="drop__go"><button class="pill pill--solid" type="submit" disabled>Add team</button><span class="muted" data-status role="status"></span></div>
        <div class="drop__bar" hidden><i></i></div>
      </form>
    </div>
    ${teams.length ? `<div class="welcome__teams"><p class="muted">Or open a team</p><div>${teams.map((t) =>
      `<a class="pill" href="#/team/${encodeURIComponent(t.id)}">${esc(t.name)}</a>`).join('')}</div></div>` : ''}
  </section>`;
  wire(el.querySelector('form'), ctx);
}

function wire(form, ctx) {
  const input = form.querySelector('input[type=file]');
  const zone = form.querySelector('.drop__zone');
  const go = form.querySelector('button');
  const picked = form.querySelector('[data-picked]');
  let files = [];
  const pick = (list) => {
    files = [...list].filter((f) => /\.(dem|gz|bz2|xz|zst|zip|rar|7z|tar|tgz)$/i.test(f.name));
    picked.textContent = files.length ? `${files.length} file${files.length === 1 ? '' : 's'}, ${size(files.reduce((a, f) => a + f.size, 0))}` : 'or drop demos or archives here';
    go.disabled = !files.length;
  };
  input.addEventListener('change', () => pick(input.files));
  zone.addEventListener('dragover', (e) => { e.preventDefault(); zone.classList.add('is-over'); });
  zone.addEventListener('dragleave', () => zone.classList.remove('is-over'));
  zone.addEventListener('drop', (e) => { e.preventDefault(); zone.classList.remove('is-over'); pick(e.dataTransfer.files); });
  form.addEventListener('submit', (e) => { e.preventDefault(); if (files.length) send(form, files, ctx); });
}

async function send(form, files, ctx) {
  const status = form.querySelector('[data-status]');
  const bar = form.querySelector('.drop__bar');
  const fill = (x) => { bar.hidden = false; bar.firstElementChild.style.width = `${Math.round(x * 100)}%`; };
  const data = new FormData();
  for (const f of files) data.append('demos', f, f.name);
  const name = form.elements.name.value.trim();
  if (name) data.append('name', name);
  form.querySelector('button').disabled = true;
  status.textContent = 'Uploading';
  try {
    const { job_id: job } = await ctx.api.upload('/teams', data, (x) => { fill(x * 0.2); status.textContent = `Uploading, ${Math.round(x * 100)}%`; });
    follow(job, form, ctx, fill);
  } catch (e) {
    form.querySelector('button').disabled = false;
    status.textContent = e.status === 404 || e.status === 405
      ? 'Adding a team is not in this build yet.' : `The upload failed: ${e.message}`;
  }
}

function follow(job, form, ctx, fill) {
  const status = form.querySelector('[data-status]');
  timer = setInterval(async () => {
    let j;
    try { j = await ctx.api.get(`/jobs/${encodeURIComponent(job)}`, { signal: ctx.signal }); } catch { return; }
    fill(0.2 + 0.8 * (j.progress || 0));
    status.textContent = j.step || j.state;
    if (j.state === 'done') { stop(); ctx.refreshTeams(); if (j.team) ctx.navigate(`#/team/${encodeURIComponent(j.team)}`); }
    if (j.state === 'failed') { stop(); status.textContent = `It failed: ${j.log_tail || j.step || 'see the server console'}`; }
  }, 1000);
}

function stop() { clearInterval(timer); timer = null; }

export function dispose() { stop(); }
