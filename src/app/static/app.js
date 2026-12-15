// The app's shell: the sidebar of teams, a team's tabs, the hash router and the view loading.
//
// A view is a module in views/ with `export async function render(el, ctx)` and, optionally, `export function
// dispose()`. ctx = {api, route, params, query (the hash's ?a=1&b=2, for links into a view), replay, theme, team
// (team.json), maps (the pool, `ready` or coming), readOnly, signal (aborted when the view goes), navigate(hash),
// refreshTeams() (after a job changed the teams)}. The previous
// view is disposed (its signal aborted) before the next one renders; its last picture stays on screen until the new
// one is drawn, then the two cross-fade, so a tab change never flashes an empty page.
//
// A read-only server (python -m src.app --serve, the manifest's read_only) marks <html data-read-only>: theme.css hides
// every [data-write] control, and ctx.readOnly tells a view.
//
// ctx.replay is the shared replay (components/replay.js, the replay owner's): when that module exists it is
// loaded once and either exports createReplay({api, theme}) or an object `replay` with open(); until then a stub
// says what was asked for.

import { createApi } from './api.js';
import { placeholder } from './placeholder.js';
import { INDICATOR_TABS, SECTION_OF, href, match, onSide, route } from './routes.js';
import { useIcons } from './components/symbol.js';
import { setTeam } from './components/roster_shown.js';
import { listen as rowClicks } from './components/row_click.js';
import { claim, forgetTab } from './owner.js';

const api = createApi();
const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const el = { app: $('#app'), teams: $('#teams'), title: $('#team-title'), nav: $('#nav'), top: $('#top'), stage: $('#stage'),
  loading: $('#loading'), menu: $('#menu-btn'), scrim: $('#scrim'), logo: $('#logo') };

const state = { manifest: { maps: [], views: [], components: [], sides: {} }, teams: [], team: null, teamId: null,
  live: null, pane: null, token: 0, seq: 0, lastSide: 'T', replay: null, routeName: null };

const theme = {
  get sides() { return state.manifest.sides; },
  color(name) { return getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim(); },
};

// ─── the replay ──────────────────────────────────────────────────────────────

function replayStub() {
  let dlg = null;
  return {
    stub: true,
    open(opts = {}) {
      dlg?.remove();
      dlg = document.createElement('dialog');
      dlg.className = 'sheet';
      const rounds = (opts.rounds || []).slice(0, 8);
      dlg.innerHTML = `<h2>Replay</h2>
        <p class="muted">The replay is not in this build yet. It will open ${opts.mode === 'overlay' ? 'these rounds on one map' : 'this round'}:</p>
        <ul>${rounds.map((r) => `<li>${esc(r.demo)}, round ${esc(r.round)}${r.t0 != null ? `, from ${esc(r.t0)} s` : ''}</li>`).join('')}
        ${(opts.rounds || []).length > rounds.length ? `<li>and ${opts.rounds.length - rounds.length} more</li>` : ''}</ul>
        <form method="dialog"><button class="pill pill--solid" autofocus>Close</button></form>`;
      document.body.append(dlg);
      dlg.addEventListener('close', () => dlg.remove());
      dlg.showModal();
      return { close: () => dlg?.close() };
    },
    close() { dlg?.close(); },
  };
}

async function loadReplay() {
  if (!state.manifest.components.includes('replay')) return replayStub();
  try {
    const mod = await import('./components/replay.js');
    const made = mod.createReplay ? await mod.createReplay({ api, theme }) : (mod.replay || mod.default);
    state.replayConfigure = mod.configure || null;
    if (made && typeof made.open === 'function') return made;
    console.warn('components/replay.js exports neither createReplay() nor replay.open(): using the stub');
  } catch (e) {
    console.error('the replay failed to load', e);
  }
  return replayStub();
}

// ─── teams (sidebar) and the team's header ───────────────────────────────────

const list = (xs) => (xs.length > 1 ? `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}` : xs[0] || 'no map');
const mapName = (key) => (state.manifest.maps.find((m) => m.key === key) || { name: key }).name;

function drawTeams() {
  if (!state.teams.length) {
    el.teams.innerHTML = '<p class="side__empty">No teams yet. Add one from its demos.</p>';
    return;
  }
  el.teams.innerHTML = state.teams.map((t) => {
    const maps = (t.maps || []).map(mapName).join(', ');
    const meta = `${t.demos} demo${t.demos === 1 ? '' : 's'}${maps ? `, ${maps}` : ''}`;
    return `<a class="team-link" href="${href('team', { id: t.id })}" data-team="${esc(t.id)}"><b>${esc(t.name)}</b><small>${esc(meta)}</small></a>`;
  }).join('');
  markTeam();
}

function markTeam() {
  for (const a of el.teams.querySelectorAll('[data-team]')) {
    if (a.dataset.team === state.teamId) a.setAttribute('aria-current', 'true'); else a.removeAttribute('aria-current');
  }
}

async function refreshTeams() {
  try { state.teams = await api.get('/teams'); } catch (e) { state.teams = []; if (e.status !== 404) console.error(e); }
  state.team = null;
  drawTeams();
}

async function loadTeam(id) {
  // a job may have finished since the results were kept (only the Demos page follows it): the list says so
  const seen = state.teams.find((t) => t.id === id);
  try { state.teams = await api.get('/teams'); } catch { /* the last list stands */ }
  const now = state.teams.find((t) => t.id === id);
  if (seen && now && (seen.updated !== now.updated || seen.job !== now.job)) { api.invalidate(); state.team = null; }
  if (state.team && state.team.id === id) return state.team;
  if (!state.teams.some((t) => t.id === id)) { state.team = null; return null; }   // not in the workspace: no 404 to ask for
  try { state.team = await api.get(`/teams/${encodeURIComponent(id)}`); } catch (e) {
    if (e.status !== 404) console.error(e);
    state.team = null;
  }
  return state.team;
}

function drawTitle(team) {
  if (!team) { el.title.innerHTML = ''; return; }
  const roster = team.roster || [];
  const standins = roster.filter((p) => p.stand_in).length;
  const n = (team.demos || []).length;
  const meta = [`${n} demo${n === 1 ? '' : 's'}`, `${roster.length - standins} players`]
    .concat(standins ? [`${standins} stand-in${standins === 1 ? '' : 's'}`] : []).join(', ');
  el.title.innerHTML = `<h1>${esc(team.name)}</h1><p>${esc(meta)}${team.published ? ` · updated ${esc(day(team.published))}` : ''}</p>`;
}

// a published team's time (src/app/publish.py, "2026-12-13T18:02:00Z") as a day: "13 Dec"
function day(iso) {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
}

// ─── the tabs: the maps row, then one row with the side, the section and the indicator tabs ───

const cur = (on) => (on ? ' aria-current="page"' : '');

function drawNav(r) {
  const p = r.params;
  if (!state.teamId || !state.team) { el.nav.innerHTML = ''; return; }
  const id = p.id;
  // a tab for each read map the team has demos on (and the one on screen); every other map in the "more maps" menu
  const has = new Set((state.team.demos || []).map((d) => d.map));
  const ready = state.manifest.maps.filter((m) => m.ready);
  const tabbed = ready.filter((m) => has.has(m.key) || m.key === p.map);
  const empty = ready.filter((m) => !tabbed.includes(m));
  const soon = state.manifest.maps.filter((m) => !m.ready);
  const maps = tabbed.map((m) => `<a class="tab${p.map === m.key ? ' is-in' : ''}" href="${href('map', { id, map: m.key })}" data-map="${esc(m.key)}"${cur(r.name === 'map' && p.map === m.key)}>${esc(m.name)}</a>`).join('')
    + moreMaps(id, tabbed, empty, soon);
  let html = `<div class="tabs tabs--maps">
    <a class="tab" href="${href('team', { id })}"${cur(r.name === 'team')}>Overview</a>${maps}<span class="gap"></span>
    <a class="tab" href="${href('replay', { id })}"${cur(r.name === 'replay')}>Replay</a>
    <a class="tab" href="${href('ask', { id })}"${cur(r.name === 'ask')}>Ask</a>
    <a class="tab" href="${href('demos', { id })}"${cur(r.name === 'demos')}>Demos</a></div>`;
  if (p.map && state.manifest.maps.some((m) => m.key === p.map && m.ready)) {
    const leaf = SECTION_OF[r.name] === 'indicators' ? `<span class="sep" aria-hidden="true"></span>${leafRow(r)}` : '';
    html += `<div class="nav__row">${mapRow(r)}${leaf}</div>`;
  }
  el.nav.innerHTML = html;
  fitWatch.disconnect();
  if (el.nav.querySelector('.tabs--maps')) fitWatch.observe(el.nav.querySelector('.tabs--maps'));
  fitMaps();
  document.fonts.ready.then(fitMaps);   // measuring above starts the display font's load: fit again once it is in
  el.nav.querySelectorAll('.tabs').forEach(edges);
  const pop = el.nav.querySelector('.more-maps__pop');
  if (pop) pop.addEventListener('toggle', (e) => { if (e.newState === 'open') placePop(pop); });
}

// "n more maps": the read maps the team has no demos on (links: their page says so) and the maps still coming, plus
// the tabbed maps the window has no room for (hidden until fitMaps moves them here). A popover, so the tabs row's
// scrolling never clips it.
function moreMaps(id, tabbed, empty, soon) {
  if (!tabbed.length && !empty.length && !soon.length) return '';
  const items = tabbed.map((m) => `<a href="${href('map', { id, map: m.key })}" data-map="${esc(m.key)}" hidden>${esc(m.name)}</a>`)
    .concat(empty.map((m) => `<a href="${href('map', { id, map: m.key })}">${esc(m.name)}<small>no demos yet</small></a>`))
    .concat(soon.map((m) => `<span>${esc(m.name)}<small>coming</small></span>`)).join('');
  return `<button type="button" class="tab more-maps" popovertarget="more-maps" aria-haspopup="true"></button>
    <div class="more-maps__pop" id="more-maps" popover>${items}</div>`;
}

// the row's width changes with the window, and from none to its own when the header first shows (it is hidden until
// a team is on screen): each change fits it again
const fitWatch = new ResizeObserver(() => fitMaps());

// the maps row fits the window: map tabs move into "more maps" from the last one on (never the map on screen) until
// Overview, the maps, Replay, Ask and Demos all show; only a phone too narrow for those few still scrolls
function fitMaps() {
  const row = el.nav.querySelector('.tabs--maps'), btn = row && row.querySelector('.more-maps');
  if (!btn) return;
  const tabs = [...row.querySelectorAll('.tab[data-map]')];
  const items = new Map([...el.nav.querySelectorAll('.more-maps__pop [data-map]')].map((a) => [a.dataset.map, a]));
  const label = () => {
    const n = [...btn.nextElementSibling.children].filter((c) => !c.hidden).length;
    btn.hidden = !n;
    btn.textContent = `${n} more map${n === 1 ? '' : 's'}`;
  };
  tabs.forEach((t) => { t.hidden = false; items.get(t.dataset.map).hidden = true; });
  label();
  const movable = tabs.filter((t) => !t.classList.contains('is-in')).reverse();
  for (const t of movable) {
    if (row.scrollWidth <= row.clientWidth) break;
    t.hidden = true;
    items.get(t.dataset.map).hidden = false;
    label();
  }
  if (row.edges) row.edges();   // the fade on a cut side follows the new fit
}

// the popover under its button, inside the window
function placePop(pop) {
  const b = el.nav.querySelector('.more-maps').getBoundingClientRect(), w = pop.offsetWidth;
  pop.style.left = `${Math.max(8, Math.min(b.left, innerWidth - w - 8))}px`;
  pop.style.top = `${b.bottom + 6}px`;
}

// a tabs row wider than the window scrolls; the side with tabs out of sight fades (data-more l / r / lr)
function edges(row) {
  const set = () => {
    const l = row.scrollLeft > 1, r = row.scrollLeft + row.clientWidth < row.scrollWidth - 1;
    if (l || r) row.dataset.more = `${l ? 'l' : ''}${r ? 'r' : ''}`; else delete row.dataset.more;
  };
  row.addEventListener('scroll', set, { passive: true });
  row.edges = set;
  const on = row.querySelector('[aria-current="page"], .is-in');
  if (on && on.offsetLeft + on.offsetWidth > row.clientWidth) row.scrollLeft = on.offsetLeft - row.clientWidth / 3;
  set();
}

function mapRow(r) {
  const p = r.params;
  const side = p.side || state.lastSide;
  const sides = ['T', 'CT'].map((s) => `<a class="${s}" href="${onSide(r.name, p, s)}"${p.side === s ? ' aria-current="true"' : ''}
    title="${s} side (key ${s === 'T' ? 'T' : 'C'})">${s}</a>`).join('');
  const section = SECTION_OF[r.name];
  const sec = (name, label) => `<a class="tab${section === name ? ' is-in' : ''}" href="${href(name, { ...p, side })}"${cur(r.name === name)}>${label}</a>`;
  return `<span class="sides" role="group" aria-label="Side">${sides}</span>
    <span class="sep" aria-hidden="true"></span>
    <div class="tabs tabs--sub">${sec('formations', 'Formations')}${sec('indicators', 'Indicators')}</div>`;
}

function leafRow(r) {
  const p = r.params;
  const tabs = INDICATOR_TABS[p.side].map((name) => {
    return `<a class="tab" href="${href(name, p)}"${cur(r.name === name)}>${esc(route(name).title)}</a>`;
  }).join('');
  return `<div class="tabs tabs--leaf">${tabs}</div>`;
}

// ─── views ───────────────────────────────────────────────────────────────────

function builtin(kind, r) {
  return {
    async render(pane, ctx) {
      if (kind === 'not-found') {
        pane.innerHTML = `<section class="note-panel"><h2>No page at this address</h2>
          <p>Check the link, or start from the list of teams.</p><p><a class="pill" href="#/">Go to the start</a></p></section>`;
      } else if (kind === 'no-team') {
        pane.innerHTML = `<section class="note-panel"><h2>No team called ${esc(r.params.id)}</h2>
          <p>It is not in this workspace. Pick a team on the left, or add it from its demos.</p>
          <p data-write><a class="pill pill--solid" href="#/">Add team</a></p></section>`;
      } else if (kind === 'coming') {
        pane.innerHTML = `<section class="note-panel"><h2>${esc(mapName(r.params.map))} is not read yet</h2>
          <p>Coravela reads ${esc(list(state.manifest.maps.filter((m) => m.ready).map((m) => m.name)))} so far. The other maps follow once their regions are drawn.</p></section>`;
      } else {
        await placeholder(pane, ctx, { title: r.title || r.view, lines: [`This view (views/${r.view}.js) is not built yet.`] });
      }
    },
  };
}

function errorView(err, r) {
  return {
    render(pane) {
      pane.innerHTML = `<section class="note-panel error-panel"><h2>This view did not load</h2>
        <p class="muted">${esc(r.view || r.name)} failed: the console has the details. Other tabs still work.</p>
        <pre>${esc(err && (err.stack || err.message || err))}</pre></section>`;
    },
  };
}

async function viewModule(r) {
  if (!r.view) return builtin(r.name, r);
  if (!state.manifest.views.includes(r.view)) return builtin('placeholder', r);
  try { return await import(`./views/${r.view}.js`); } catch (e) { console.error(e); return errorView(e, r); }
}

function disposeLive() {
  const live = state.live;
  state.live = null;
  if (!live) return;
  live.abort.abort();
  try { live.mod.dispose?.(); } catch (e) { console.error(e); }
}

async function show(r, mod) {
  const token = ++state.token;
  const slow = setTimeout(() => el.loading.classList.add('on'), 150);
  disposeLive();
  const pane = document.createElement('div');
  pane.className = 'pane is-entering';
  el.stage.append(pane);
  const abort = new AbortController();
  state.live = { mod, abort };
  const query = Object.fromEntries(new URLSearchParams(location.hash.split('?')[1] || ''));
  const ctx = { api, route: { name: r.name, view: r.view, title: r.title, hash: location.hash }, params: { ...r.params }, query,
    replay: state.replay, theme, team: state.team, maps: state.manifest.maps, signal: abort.signal,
    readOnly: !!state.manifest.read_only,
    navigate: (hash) => { location.hash = hash; },
    refreshTeams: () => window.dispatchEvent(new CustomEvent('coravela:teams-changed')) };
  setTeam(state.team);
  // the replay splits a list from several maps by map (the overview's counts): each demo's map, from the team
  const maps = new Map(((state.team && state.team.demos) || []).map((d) => [d.file.replace(/\.dem$/i, ''), d.map]));
  state.replayConfigure?.({ mapOf: maps.size ? (demo) => maps.get(demo) || null : null });
  try { await mod.render(pane, ctx); } catch (e) {
    if (abort.signal.aborted) { pane.remove(); return; }
    console.error(e);
    errorView(e, r).render(pane);
  }
  clearTimeout(slow);
  if (token !== state.token) { pane.remove(); return; }
  el.loading.classList.remove('on');
  const old = state.pane;
  state.pane = pane;
  if (old) { old.classList.add('is-leaving'); setTimeout(() => old.remove(), 200); }
  requestAnimationFrame(() => pane.classList.remove('is-entering'));
}

// ─── routing ─────────────────────────────────────────────────────────────────

function titleOf(r) {
  const p = r.params;
  const bits = [state.team && state.team.name, p.map && mapName(p.map), p.side, r.title].filter(Boolean);
  return `${bits.join(' ') || 'Add a team'} | Coravela`;
}

async function onRoute() {
  const r = match(location.hash);
  if (r.redirect) { location.replace(r.redirect); return; }
  const seq = ++state.seq;
  closeDrawer();
  const before = state.routeName;
  state.routeName = r.name;
  state.teamId = r.params.id || null;
  if (r.params.side) state.lastSide = r.params.side;
  const team = state.teamId ? await loadTeam(state.teamId) : null;
  if (seq !== state.seq) return;      // a newer route started while the team loaded
  markTeam();
  drawTitle(team);
  drawNav(r);
  el.top.classList.toggle('is-empty', !team);
  document.title = titleOf(r);
  let mod;
  if (state.teamId && !team) mod = builtin('no-team', r);
  else if (r.params.map && !state.manifest.maps.some((m) => m.key === r.params.map && m.ready)) mod = builtin('coming', r);
  else mod = await viewModule(r);
  if (seq !== state.seq) return;
  if (before !== r.name) window.scrollTo({ top: 0 });
  await show(r, mod);
}

// ─── drawer (phone) and keys ─────────────────────────────────────────────────

function closeDrawer() {
  el.app.classList.remove('drawer-open');
  el.menu.setAttribute('aria-expanded', 'false');
}

function toggleDrawer() {
  const open = !el.app.classList.contains('drawer-open');
  el.app.classList.toggle('drawer-open', open);
  el.menu.setAttribute('aria-expanded', String(open));
  if (open) (el.teams.querySelector('a') || $('#add-team')).focus();
}

function onKey(e) {
  if (e.key === 'Escape' && el.app.classList.contains('drawer-open')) { closeDrawer(); el.menu.focus(); return; }
  if (e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
  const t = e.target;
  if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
  const r = match(location.hash);
  const side = { t: 'T', c: 'CT' }[e.key.toLowerCase()];
  if (side && r.params && r.params.map && r.name !== 'not-found' && !r.redirect) {
    e.preventDefault();
    location.hash = onSide(r.name, r.params, side);
  }
}

// --top-h: the sticky header's height (0 where it scrolls away, on a phone), so a view's own sticky part sits below it
function watchTop() {
  const set = () => {
    const sticky = getComputedStyle(el.top).position === 'sticky';
    document.documentElement.style.setProperty('--top-h', `${sticky ? Math.round(el.top.getBoundingClientRect().height) : 0}px`);
  };
  new ResizeObserver(set).observe(el.top);
  window.addEventListener('resize', set);
  window.addEventListener('resize', () => el.nav.querySelectorAll('.tabs').forEach((row) => row.edges && row.edges()));
  set();
}

/** The logged-in user in the sidebar's foot, with Log out (an app without users shows nothing). A login through the
 * browser's own prompt (HTTP Basic) cannot be logged out from the page, so it gets no button. Awaited before the first
 * view: the browser's chats and settings must be this user's by then (owner.js). */
async function showUser() {
  let me;
  try { me = await api.get('/me'); } catch { return; }
  if (!me || !me.user) return;
  const user = me.user.username;
  claim(user);
  // another login in another tab: this tab still shows the last user's chats, so it starts again
  document.addEventListener('visibilitychange', async () => {
    if (document.hidden) return;
    const now = await api.get('/me').catch(() => null);
    if (now && now.user && now.user.username !== user) location.reload();
  });
  $('#user-name').textContent = me.user.name;
  $('#user-sub').textContent = me.user.expires ? `Access until ${new Date(me.user.expires).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })}` : '';
  $('#logout').hidden = me.user.basic;
  $('#logout').addEventListener('click', async () => {
    try { await api.post('/logout'); } finally { forgetTab(); location.replace('/login'); }
  });
  $('#user').hidden = false;
}

async function boot() {
  try { state.manifest = await api.get('/app'); } catch (e) { console.error('the app manifest did not load', e); }
  document.documentElement.toggleAttribute('data-read-only', !!state.manifest.read_only);
  useIcons(state.manifest.icons);
  await showUser();
  fetch('/lib/theme/logo.svg').then((res) => (res.ok ? res.text() : '')).then((svg) => { if (svg) el.logo.innerHTML = svg; });
  state.replay = await loadReplay();
  await refreshTeams();
  watchTop();
  el.menu.addEventListener('click', toggleDrawer);
  el.scrim.addEventListener('click', closeDrawer);
  document.addEventListener('keydown', onKey);
  rowClicks(document);
  window.addEventListener('hashchange', onRoute);
  window.addEventListener('coravela:teams-changed', async () => { api.invalidate(); await refreshTeams(); onRoute(); });
  await onRoute();
}

boot();
