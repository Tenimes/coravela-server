'use strict';
// Coravela viewer: one team's rounds on one map, for coaches and analysts. Data: data/manifest.js (every round's
// summary and a coarse track for the overlays), data/r/<id>.js (one round in full, loaded when opened).

// ── state ────────────────────────────────────────────────────────────────────
const V = {
  M: null, rounds: {}, loading: {}, mode: 'round', rid: null, t: 0, playing: false, speed: 2,
  filter: { side: 'T', buy: '', result: '', site: '', play: '', fake: '', demo: '', player: '', clutch: '', pm: '' },
  ov: { key: 25, align: 'freeze', trails: true, enemies: false, read: null },
  util: { from: 0, to: 40, kinds: { smoke: true, molotov: true, flash: true, he: true } },
  tog: { trails: true, util: true, states: false, fog: false, ghosts: false, control: false, callouts: false, lineups: true, heat: false, modal: true, persp: 'T', hud: true, hl: true },
  sel: null, hover: null, hidden: new Set(), view: { zoom: 1, px: 0, py: 0 }, ink: [], tool: 'none', color: '#4da3ff',
  bookmarks: [], marks: [], recording: false,
  open: {},                                    // side-panel sections opened or closed by hand (sec), by key
};
const SPEEDS = [0.25, 0.5, 1, 2, 4, 8];
const TEAM_COLORS = ['#ff8a3d', '#ffd166', '#7bd389', '#5ec8f2', '#c77dff', '#ff6fae'];
// the side colours from the theme (src/theme: config.SIDE_COLORS as custom properties), read as radar.js reads them
const cssVar = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const SIDE_COLOR = { T: cssVar('--t'), CT: cssVar('--ct') };
const SIDE_RGB = { T: cssVar('--t-rgb'), CT: cssVar('--ct-rgb') };
const BOMB_COLOR = cssVar('--bomb');          // the bomb carrier's disc, as the replay
// the theme's faces and accent (src/theme: --font, --font-display, --accent), so the canvas matches the page
const FONT = cssVar('--font') || 'Inter, system-ui, sans-serif';
const FONT_NUM = cssVar('--font-display') || 'Space Grotesk, system-ui, sans-serif';
const ACCENT = cssVar('--accent') || '#ffc107';
const PM_RGB = '77, 195, 255';                // a matched play on the seek bar: the replay's first --extra colour
let NADE_COLOR = {};                          // one colour per grenade kind: the replay's (radar.js UTIL_TRAIL), set in start()
const $ = id => document.getElementById(id);
const esc = v => v == null ? '' : String(v).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const radar = new Image();
radar.src = window.RADAR_SRC;
// CS2's own icons from the manifest (weapons by short name, gear, utility types, kill-feed weapons), as Images so
// the canvas can draw them; one redraw per batch of loads
const ICONS = { wep: {}, gear: {}, util: {}, kill: {} };
function loadIcons() {
  const redraw = () => { loadIcons.n = (loadIcons.n || 0) + 1; if (!loadIcons.h) loadIcons.h = requestAnimationFrame(() => { loadIcons.h = 0; draw(); }); };
  for (const [group, uris] of Object.entries(V.M.icons || {})) {
    for (const [k, uri] of Object.entries(uris)) { const img = new Image(); img.onload = redraw; img.src = uri; ICONS[group][k] = img; }
  }
}

window.VIEWER = {
  hl() { return HLV && current() && hlOn() ? HLV.state(V.t) : null; },     // the headless check: the round's highlights
  hlPick(k) { if (HLV) { HLV.pick(k); draw(); } }, hlAll(on) { if (HLV) { HLV.setAll(on); draw(); } },
  manifest(m) { V.M = m; start(); },
  round(id, r) { V.rounds[id] = decode(r); (V.loading[id] || []).forEach(f => f(V.rounds[id])); delete V.loading[id]; },
};

function loadScript(src) {
  const s = document.createElement('script');
  s.src = src;
  s.onerror = () => toast('Could not load ' + src + ': open the viewer from its own folder.');
  document.head.appendChild(s);
}

function getRound(id) {
  if (V.rounds[id]) return Promise.resolve(V.rounds[id]);
  return new Promise(res => {
    if (!V.loading[id]) { V.loading[id] = []; loadScript('data/r/' + id + '.js'); }
    V.loading[id].push(res);
  });
}

// ── data ─────────────────────────────────────────────────────────────────────
function b64(s, T) {
  const bin = atob(s), u = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
  return new T(u.buffer);
}

// one round in full (round_decode.js, shared with the indicator page's reviewer)
function decode(r) { return decodeRound(r, V.M.pos_scale, V.M.wshort); }

function decodeCoarse(c) {
  if (c.dec) return c;
  const sc = V.M.pos_scale;
  c.players.forEach(p => {
    p.X = Float32Array.from(b64(p.x, Int16Array), v => v / sc);
    p.Y = Float32Array.from(b64(p.y, Int16Array), v => v / sc);
    p.A = b64(p.a, Uint8Array);
  });
  c.dec = true;
  return c;
}

const summary = id => V.M.byId[id];
// write a text only when it changed: a DOM write every frame costs a style and layout pass while playing
function setText(el, text) { if (el.textContent !== text) el.textContent = text; }
function setHud(html) { if (setHud.last !== html) { setHud.last = html; $('hud').innerHTML = html; } }
const teamSet = () => new Set(V.M.team_ids || []);
function teamColor(steamid) {
  const i = (V.M.team_ids || []).indexOf(steamid);
  return i >= 0 ? TEAM_COLORS[i % TEAM_COLORS.length] : '#9aa3b2';
}
function nameOf(round, slot) {
  const p = round && round.bySlot ? round.bySlot[slot] : null;
  return p ? p.name : slot;
}

// index of the last sample at or before t (binary search on the round's grid)
function sampleAt(T, t) {
  let lo = 0, hi = T.length - 1;
  if (t <= T[0]) return 0;
  if (t >= T[hi]) return hi;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (T[m] <= t) lo = m; else hi = m; }
  return lo;
}

function playerAt(r, p, t) {
  const i = sampleAt(r.T, t), j = Math.min(i + 1, r.T.length - 1);
  const alive = (p.FL[i] & 1) === 1;
  let x = p.X[i], y = p.Y[i], yaw = p.YAW[i];
  if (j > i && (p.FL[j] & 1) && alive) {
    const f = Math.max(0, Math.min(1, (t - r.T[i]) / (r.T[j] - r.T[i])));
    x += (p.X[j] - x) * f; y += (p.Y[j] - y) * f;
    yaw += ((p.YAW[j] - yaw + 540) % 360 - 180) * f;      // the short way round: 350 to 10 turns 20 degrees, not 340
  }
  return { x, y, i, alive, hp: p.HP[i], yaw, w: p.WEP[i], wep: r.weapons[p.WEP[i]] || '', st: V.M.states[p.ST[i]],
    ms: V.M.micro[p.MS[i]], seen: (p.FL[i] & 8) === 8, bomb: (p.FL[i] & 16) === 16, duck: (p.FL[i] & 2) === 2 };
}

// ── filters ──────────────────────────────────────────────────────────────────
function passes(s) {
  const f = V.filter;
  if (f.side && s.side !== f.side) return false;
  if (f.buy) { const b = s.side ? s.buy[s.side] : ''; if (b !== f.buy) return false; }
  if (f.result === 'won' && !s.won) return false;
  if (f.result === 'lost' && s.won) return false;
  if (f.site) { const site = s.plant ? s.plant.site : 'none'; if ((site || 'none') !== f.site) return false; }
  if (f.play && s.play !== f.play && familyOf(s.play) !== f.play) return false;
  if (f.demo !== '' && String(s.demo) !== f.demo) return false;
  if (f.fake) { const first = s.phases.some(p => / first \(/.test(p.label)); if ((f.fake === 'yes') !== first) return false; }
  if (f.clutch && clutchStart(f.clutch, s.id) == null) return false;
  if (f.pm !== '' && !pmOcc(f.pm, s.id)) return false;
  return true;
}
// play matching's plays (--plays): M.pm [{side, n, phase, label, occ: [[round id, t0, t1], ...]}], numbered as its
// review page numbers them; the filter's value is an index into it; M.pmBy: round id -> [[index, t0, t1], ...]
const pmPlay = v => v === '' ? null : (V.M.pm || [])[+v] || null;
const pmOcc = (v, rid) => { const p = pmPlay(v); return p ? p.occ.find(o => o[0] === rid) || null : null; };
const pmName = p => `${p.side} ${p.label}${p.phase === 'post' ? ' (post-plant)' : ''}`;
const pmShort = p => `${p.side} Play ${p.n} (${p.occ.length})`;
// his clutches (layer 3's clutches.py on his card): the start of his clutch in a round, or null
const clutchesOf = id => ((cardOf(id) || {}).clutch || {}).list || [];
const clutchStart = (id, rid) => { const c = clutchesOf(id).find(x => x.id === rid); return c ? c.t0 : null; };
const filtered = () => V.M.rounds.filter(passes);
// "Fast B Ramp", "Default B Ramp", "Late B Ramp" are one way in at three tempos: the family is "B Ramp"
const familyOf = play => play ? play.replace(/^(Fast|Default|Late) /, '') : null;

// "mouz m1": the opponent and the map number; two matches that would read the same get their event's first word
function demoLabels(demos) {
  const team = (V.M.team.short || '').toLowerCase();
  const base = demos.map(d => {
    const event = d.stem.includes('_') ? d.stem.split('_')[0].split('-')[0] : '';
    const stem = d.stem.replace(/-(de_)?[a-z]+$/, '').replace(/^.*_/, '');
    const m = stem.match(/^(.+)-vs-(.+?)(?:-(m\d+))?$/);
    if (!m) return { label: stem, event };
    const other = m[1].toLowerCase() === team ? m[2] : m[1];
    return { label: other + (m[3] ? ' ' + m[3] : ''), event };
  });
  return base.map(b => base.filter(x => x.label === b.label).length > 1 && b.event ? `${b.label} (${b.event})` : b.label);
}
const demoLabel = d => V.M.demoLabels[d];
const roundLabel = s => `${demoLabel(s.demo)} R${s.round}`;

// the filters behind the Filters button (Side is always on screen); each active one is a chip that clears it
const FILTER_NAMES = { buy: 'Buy', result: 'Result', site: 'Plant', play: 'Play', fake: 'Other site first', demo: 'Match', clutch: 'Clutch of', pm: 'Matched play' };
function filterValue(k, v) {
  if (k === 'demo') return demoLabel(+v);
  if (k === 'clutch') return V.M.names[v] || v;
  if (k === 'fake') return v === 'yes' ? 'yes' : 'no';
  if (k === 'pm') { const p = pmPlay(v); return p ? pmShort(p) : v; }
  return v;
}
function setFilter(key, value) {
  V.filter[key] = value;
  if (key === 'clutch' && value) V.filter.side = '';      // his clutches are on both sides
  if (key === 'pm' && pmPlay(value)) {                    // a play is on one side; its rounds open at its start
    V.filter.side = pmPlay(value).side;
    const s = V.mode === 'round' ? (V.rid && passes(summary(V.rid)) ? summary(V.rid) : filtered()[0]) : null;
    if (s) { openRound(s.id); return; }
  }
  if (V.mode === 'round' && V.rid && !passes(summary(V.rid))) { const first = filtered()[0]; if (first) { openRound(first.id); return; } }
  refresh();
}
function filterBar() {
  const M = V.M, f = V.filter;
  $('sideSeg').innerHTML = [['T', 'Their T'], ['CT', 'Their CT'], ['', 'Both']].map(([v, l]) =>
    `<button data-side="${v}" class="${f.side === v ? 'on' : ''}" title="Their rounds on this side">${l}</button>`).join('');
  $('sideSeg').querySelectorAll('[data-side]').forEach(b => b.onclick = () => setFilter('side', b.dataset.side));
  const active = Object.keys(FILTER_NAMES).filter(k => f[k] !== '');
  $('btnFilters').innerHTML = 'Filters' + (active.length ? `<span class="n">${active.length}</span>` : '');
  $('filterChips').innerHTML = active.map(k => `<span class="chip" data-clear="${k}" title="Clear this filter">${esc(FILTER_NAMES[k])}: ${esc(filterValue(k, f[k]))}<i>&#10005;</i></span>`).join('');
  $('filterChips').querySelectorAll('[data-clear]').forEach(c => c.onclick = e => { e.stopPropagation(); setFilter(c.dataset.clear, ''); });
  const opt = (v, label, cur) => `<option value="${esc(v)}"${String(cur) === String(v) ? ' selected' : ''}>${esc(label)}</option>`;
  const sel = (key, label, opts) => `<label for="f_${key}" class="dim">${label}</label><select id="f_${key}" data-f="${key}">${opts}</select>`;
  const plays = [...new Set(M.rounds.map(r => r.play).filter(Boolean))].sort();
  $('filterPop').innerHTML = `<div class="head"><span class="label">Filter the rounds</span><span class="dim">${filtered().length} of ${M.rounds.length}</span></div><div class="grid">` +
    sel('buy', 'Buy', opt('', 'any', f.buy) + ['full', 'force', 'eco', 'pistol'].map(b => opt(b, b, f.buy)).join('')) +
    sel('result', 'Result', opt('', 'any', f.result) + opt('won', 'won', f.result) + opt('lost', 'lost', f.result)) +
    sel('site', 'Plant', opt('', 'any', f.site) + opt('A', 'A', f.site) + opt('B', 'B', f.site) + opt('none', 'none', f.site)) +
    sel('play', 'Play', opt('', 'any', f.play) + plays.map(p => opt(p, p, f.play)).join('')) +
    sel('fake', 'Other site first', opt('', 'any', f.fake) + opt('yes', 'yes (fake or look)', f.fake) + opt('no', 'no', f.fake)) +
    sel('demo', 'Match', opt('', 'all', f.demo) + M.demos.map((d, i) => opt(i, demoLabel(i), f.demo)).join('')) +
    sel('clutch', 'Clutch of', opt('', 'anyone', f.clutch) + (M.team_players || []).filter(p => clutchesOf(p.steamid).length)
      .map(p => opt(p.steamid, p.name, f.clutch)).join('')) +
    ((M.pm || []).length ? sel('pm', 'Matched play', opt('', 'any', f.pm) + M.pm.map((p, i) => opt(i, pmName(p), f.pm)).join('')) : '') + '</div>' +
    `<div class="foot"><button class="btn" id="filterClear"${active.length ? '' : ' disabled'}>Clear all</button><button class="btn" id="filterDone">Done</button></div>`;
  $('filterPop').querySelectorAll('select').forEach(s => s.onchange = () => { setFilter(s.dataset.f, s.value); s.blur(); });   // shortcuts work again straight away
  $('filterClear').onclick = () => { Object.keys(FILTER_NAMES).forEach(k => { V.filter[k] = ''; }); setFilter('buy', ''); };
  $('filterDone').onclick = () => closePops();
}

// ── popovers (filters, share, layers): one open at a time; a click elsewhere or Esc closes it ──
const POPS = [['btnFilters', 'filterPop'], ['btnExport', 'exportPop'], ['btnLayers', 'layersPop']];
function closePops() { POPS.forEach(([b, p]) => { $(p).hidden = true; $(b).setAttribute('aria-expanded', 'false'); }); }
function togglePop(btn, pop) {
  const open = $(pop).hidden;
  closePops();
  if (!open) return;
  if (pop === 'layersPop') renderLayers();
  $(pop).hidden = false; $(btn).setAttribute('aria-expanded', 'true');
}
POPS.forEach(([b, p]) => { $(b).onclick = e => { e.stopPropagation(); togglePop(b, p); }; $(p).addEventListener('click', e => e.stopPropagation()); });
document.addEventListener('click', closePops);

// a collapsible section of a side panel; a section opened or closed by hand stays so when the panel is rebuilt
function sec(key, title, body, open = true, count = '') {
  const o = key in V.open ? V.open[key] : open;
  return `<details class="sec" data-sec="${key}"${o ? ' open' : ''}><summary>${title}${count !== '' ? ` <span class="count">${count}</span>` : ''}</summary>` +
    `<div class="sec-body">${body}</div></details>`;
}
document.addEventListener('toggle', e => { const d = e.target; if (d.dataset && d.dataset.sec) V.open[d.dataset.sec] = d.open; }, true);
// a column's head: what it lists and how many
const pane = (title, count, body) => `<div class="pane-head"><span class="label">${title}</span><span class="count">${count}</span></div><div class="pane-body">${body}</div>`;

// ── the map ──────────────────────────────────────────────────────────────────
let RADAR = null;                                  // the replay's renderer (radar_host.js makeRadar), once the manifest is here
// the map canvas is opaque (the background is blitted first every frame): the browser composites it cheaper.
// `ctx` is where the drawing helpers draw: paintInto points it at a cache canvas for a while.
const cv = $('map'), ink = $('ink'), ictx = ink.getContext('2d'), mapCtx = cv.getContext('2d', { alpha: false });
let ctx = mapCtx;
function paintInto(g, fn) {
  ctx = g; g.setTransform(DPR, 0, 0, DPR, 0, 0);
  try { fn(); } finally { ctx = mapCtx; }
}
let W = 0, H = 0, DPR = 1;

function resize() {
  const r = $('stage').getBoundingClientRect();
  DPR = window.devicePixelRatio || 1;
  W = r.width; H = r.height;
  for (const c of [cv, ink]) { c.width = Math.round(W * DPR); c.height = Math.round(H * DPR); }
  drawInk.key = undefined;                           // setting a canvas's size clears it, even to the same size
  const tl = $('tl'), tr = tl.getBoundingClientRect();
  tl.width = Math.round(tr.width * DPR); tl.height = Math.round(tr.height * DPR);
  draw();
}

// ── where the map sits ───────────────────────────────────────────────────────
// Round mode draws a broadcast HUD on the stage (scorebug, kill feed, team lists, the round card). The map is fitted
// as large as it can be with none of them over a playable region (V.M.regions): on Ancient CT spawn is right under
// the scorebug, and the players there were hidden at every round start. Other modes: the radar square, centred.
const OCC = { map: null, n: 128, sum: null, box: null };   // the regions on a grid over the 1024 radar, summed
function occupancy() {
  if (OCC.map === V.M.map) return OCC;
  const n = OCC.n, c = 1024 / n, polys = (V.M.regions || []).map(r => r.poly).filter(p => p && p.length > 2);
  const cell = new Uint8Array(n * n), mark = (x, y) => {
    const i = Math.floor(x / c), j = Math.floor(y / c);
    if (i >= 0 && j >= 0 && i < n && j < n) cell[j * n + i] = 1;
  };
  if (!polys.length) cell.fill(1);                         // no regions for this map: all of the square counts
  polys.forEach(p => {
    p.forEach(([x, y]) => mark(x, y));                     // corners too: a corridor thinner than a cell
    const xs = p.map(q => q[0]), ys = p.map(q => q[1]);
    for (let j = Math.floor(Math.min(...ys) / c); j <= Math.floor(Math.max(...ys) / c); j++)
      for (let i = Math.floor(Math.min(...xs) / c); i <= Math.floor(Math.max(...xs) / c); i++)
        if (inPoly((i + 0.5) * c, (j + 0.5) * c, p)) mark((i + 0.5) * c, (j + 0.5) * c);
  });
  const sum = new Int32Array((n + 1) * (n + 1));
  let x0 = n, y0 = n, x1 = -1, y1 = -1;
  for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) {
    const v = cell[j * n + i];
    if (v) { x0 = Math.min(x0, i); y0 = Math.min(y0, j); x1 = Math.max(x1, i); y1 = Math.max(y1, j); }
    sum[(j + 1) * (n + 1) + i + 1] = v + sum[j * (n + 1) + i + 1] + sum[(j + 1) * (n + 1) + i] - sum[j * (n + 1) + i];
  }
  OCC.map = V.M.map; OCC.sum = sum; OCC.box = [x0 * c, y0 * c, (x1 + 1) * c, (y1 + 1) * c];
  return OCC;
}
// does any region touch the radar rectangle [x0, x1] x [y0, y1]
function occupied(x0, y0, x1, y1) {
  const { n, sum } = OCC, c = 1024 / n, k = n + 1;
  const i0 = Math.max(0, Math.floor(x0 / c)), j0 = Math.max(0, Math.floor(y0 / c));
  const i1 = Math.min(n, Math.ceil(x1 / c)), j1 = Math.min(n, Math.ceil(y1 / c));
  return i1 > i0 && j1 > j0 && sum[j1 * k + i1] - sum[j0 * k + i1] - sum[j1 * k + i0] + sum[j0 * k + i0] > 0;
}
// the HUD's boxes in CSS pixels, as drawn in Round mode (drawScorebug, drawKillFeed, drawTeamLists, #hud)
const FEED_W = 300, FEED_ROWS = 5, FEED_ROW = 25, LIST_ROWS = 5;
function hudBoxes() {
  const out = [], card = $('hud'), r = current();
  if (card.innerHTML) out.push([card.offsetLeft, card.offsetTop, card.offsetWidth, card.offsetHeight]);
  out.push([W - 10 - FEED_W, 8, FEED_W, FEED_ROWS * FEED_ROW]);
  if (V.tog.hud) {
    const w = r ? scorebugWidth(r) : 0, h = LIST_ROWS * (RH + RGAP);
    if (w) out.push([W / 2 - w / 2, 8, w, SB_H]);
    out.push([10, H - 10 - h, RW, h], [W - 10 - RW, H - 10 - h, RW, h]);
  }
  return out;
}
// the largest scale, then the place nearest the middle, at which no box (grown by the name tags' reach) covers a region
// Worked out once per frame (draw), before anything is drawn; between frames the clicks read the same BOX.
const BOX = { key: '', s: 1, cx: 0, cy: 0, bx: 512, by: 512 };
function placeMap() {
  const round = V.mode === 'round' && !!V.M;
  if (round && current()) setHud(hudText(summary(V.rid), V.t));   // the card as this frame shows it, measured below
  const boxes = round ? hudBoxes() : [];
  const key = [W, H, V.mode, V.M && V.M.map, boxes.map(b => b.map(Math.round)).join()].join('|');
  if (key === BOX.key) return;
  BOX.key = key;
  if (!round) { Object.assign(BOX, { s: Math.min(W, H) / 1024, cx: W / 2, cy: H / 2, bx: 512, by: 512 }); return; }
  const [x0, y0, x1, y1] = occupancy().box, bw = x1 - x0, bh = y1 - y0, PAD = 16, M = 6;
  const free = (s, cx, cy) => boxes.every(([x, y, w, h]) => !occupied(
    (x - PAD - cx) / s + x0 + bw / 2, (y - PAD - cy) / s + y0 + bh / 2, (x + w + PAD - cx) / s + x0 + bw / 2, (y + h + PAD - cy) / s + y0 + bh / 2));
  for (let s = Math.min((W - 2 * M) / bw, (H - 2 * M) / bh); s > 0.05; s *= 0.98) {
    const hw = bw * s / 2, hh = bh * s / 2, spots = [];
    for (let cx = M + hw; cx <= W - M - hw + 0.5; cx += 6) for (let cy = M + hh; cy <= H - M - hh + 0.5; cy += 6) spots.push([cx, cy]);
    spots.sort((a, b) => Math.hypot(a[0] - W / 2, a[1] - H / 2) - Math.hypot(b[0] - W / 2, b[1] - H / 2));
    const at = spots.find(([cx, cy]) => free(s, cx, cy));
    if (at) { Object.assign(BOX, { s, cx: at[0], cy: at[1], bx: x0 + bw / 2, by: y0 + bh / 2 }); return; }
  }
  Object.assign(BOX, { s: Math.min(W, H) / 1024, cx: W / 2, cy: H / 2, bx: 512, by: 512 });
}

// radar pixels (0..1024) -> CSS pixels on the stage
function fit() { return BOX.s * V.view.zoom; }
function toScreen(x, y) {
  const b = BOX, s = fit();
  return [b.cx + (x - b.bx) * s + V.view.px, b.cy + (y - b.by) * s + V.view.py];
}
function toRadar(sx, sy) {
  const b = BOX, s = fit();
  return [(sx - b.cx - V.view.px) / s + b.bx, (sy - b.cy - V.view.py) / s + b.by];
}
const unitPx = u => u * V.M.scale * fit();      // game units -> CSS pixels

// The toned map (radar.js mapTone, as the replay) and the callouts, painted once per view into a canvas the size of
// the stage; a frame then copies it 1:1 instead of filtering and scaling the 1024 px radar again.
const BG = { canvas: document.createElement('canvas'), key: '' };
function paintBackground() {
  const c = BG.canvas, g = c.getContext('2d'), [x0, y0] = toScreen(0, 0), s = fit();
  c.width = cv.width; c.height = cv.height;
  g.setTransform(DPR, 0, 0, DPR, 0, 0);
  g.fillStyle = '#0b0d10'; g.fillRect(0, 0, W, H);
  if (radar.complete && radar.naturalWidth) g.drawImage(RADAR.mapTone(), x0, y0, 1024 * s, 1024 * s);
  else if (RADAR) {
    const k = s / RADAR.SCALE;
    g.setTransform(DPR * k, 0, 0, DPR * k, DPR * x0, DPR * y0);
    RADAR.into(g, () => RADAR.mapMissing(RADAR.SCALE / s));
    g.setTransform(DPR, 0, 0, DPR, 0, 0);
  }
  if (V.tog.callouts) (V.M.regions || []).forEach(r => {
    if (!r.at) return;
    const [sx, sy] = toScreen(r.at[0], r.at[1]);
    g.font = `10px ${FONT}`; g.textAlign = 'center'; g.lineWidth = 3;
    g.strokeStyle = 'rgba(0,0,0,0.8)'; g.strokeText(r.name, sx, sy); g.fillStyle = 'rgba(230,232,236,0.75)'; g.fillText(r.name, sx, sy);
  });
}
function drawRadar() {
  const key = [cv.width, cv.height, DPR, BOX.key, V.view.zoom, V.view.px, V.view.py, V.tog.callouts, radar.naturalWidth].join();
  if (BG.key !== key) { paintBackground(); BG.key = key; }
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.drawImage(BG.canvas, 0, 0);
  screenSpace();
}

// Two coordinate spaces on the map canvas: CSS pixels (the HUD, overlays, control), and the replay renderer's
// logical units (radar px x RADAR.SCALE) for everything radar.js draws, zoom and pan included.
function screenSpace() { ctx.setTransform(DPR, 0, 0, DPR, 0, 0); }
function worldSpace() {
  const s = fit(), k = s / RADAR.SCALE;
  ctx.setTransform(DPR * k, 0, 0, DPR * k, DPR * (BOX.cx - BOX.bx * s + V.view.px), DPR * (BOX.cy - BOX.by * s + V.view.py));
}
// zoomed in, markers and labels grow only with the square root of the zoom (the replay's rule): the map gets bigger,
// the players stay readable instead of filling it
const markerScale = () => V.view.zoom > 1 ? 1 / Math.sqrt(V.view.zoom) : 1;
function around(x, y, k) { ctx.translate(x, y); ctx.scale(k, k); ctx.translate(-x, -y); }

// a key in the map's corner: drawn on the canvas, so an exported image or clip explains itself. An item is
// [text, colour, number]: the marker as the map draws it (radar.js drawDisc), with the number when it has one.
function drawLegend(items) {
  if (!items.length) return;
  ctx.font = `12px ${FONT}`;
  const w = Math.max(...items.map(([l]) => ctx.measureText(l).width)) + 34, h = items.length * 19 + 8, x = 10, y = H - h - 10;
  ctx.fillStyle = 'rgba(10,12,16,0.82)'; ctx.beginPath(); ctx.roundRect(x, y, w, h, 6); ctx.fill();
  items.forEach(([l, c, n], i) => {
    ctx.save(); ctx.translate(x + 13, y + 14 + i * 19); drawSprite(discSprite(c, n == null ? '' : String(n), 7), 0, 0, 1); ctx.restore();
    ctx.font = `12px ${FONT}`; ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = '#e6e8ec'; ctx.fillText(l, x + 26, y + 18 + i * 19);
  });
}

// the map's labels outside Round mode: a count or a name as the replay's chip (radar.js drawStateChip), placed
// with radar.js placeTags so no label covers a marker or another label (world space, like the markers)
function chipTag(tags, px, py, text, color) { spriteTag(tags, px, py, chipSprite(text, color)); }
function spriteTag(tags, px, py, c) {
  const w = c.width / SPRITE_PX, h = c.height / SPRITE_PX;
  tags.push({ px, py, w, h, spots: RADAR.spots(w, h), draw: (cx, top) => ctx.drawImage(c, cx - w / 2, top, w, h) });
}
// a team player's number on the overlays' markers: his place in the roster, the same in every round (the slot
// number of Round mode changes from round to round)
const playerNumber = id => String((V.M.team_ids || []).indexOf(id) + 1);

function draw() {
  if (!V.M) return;
  HITS = [];
  placeMap();
  drawRadar();
  if (V.mode === 'round') drawRound();
  else if (V.mode === 'utility') drawUtility();
  else drawOverlay();
  drawInk();
  drawTimeline();
  if (V.recording) recordFrame();
}

// ── one round ────────────────────────────────────────────────────────────────
function current() { return V.rid ? V.rounds[V.rid] : null; }

// the highlights file's items (--highlights: src/report/highlights.py), drawn by highlight.js with the J toggle
let HLV = null;
const hasHl = () => !!V.M && Object.keys(V.M.hl || {}).length > 0;
const hlOn = () => hasHl() && V.tog.hl && !!HLV;

function drawRound() {
  const r = current(), s = summary(V.rid);
  if (!r) {
    setHud('');
    ctx.font = `600 15px ${FONT}`; ctx.textAlign = 'center';
    const text = V.rid ? `Loading ${s ? roundLabel(s) : 'the round'}...` : 'Pick a round on the left.', w = ctx.measureText(text).width + 32;
    ctx.fillStyle = 'rgba(10,12,16,0.85)'; ctx.fillRect(W / 2 - w / 2, H / 2 - 20, w, 40);
    ctx.fillStyle = '#e6e8ec'; ctx.fillText(text, W / 2, H / 2 + 5);
    return;
  }
  const t = V.t;
  const view = V.tog.fog ? V.tog.persp : null;
  const enemy = view ? (view === 'T' ? 'CT' : 'T') : null;
  worldSpace();
  if (V.tog.control && r.control) drawControl(r, t);
  if (view && r.fog) drawFog(r, t, view);
  // with the fog on, the hidden side's grenades only once they went off: the flight is not something the other side saw
  RADAR.frame(enemy ? { ...r, utils: r.utils.filter(u => u.side !== enemy || t >= u.t) } : r, t);
  if (V.tog.util) RADAR.drawUtils();
  drawBombSite(r, t);
  RADAR.drawShots();
  const mk = markerScale(), tags = [], first = [], bodies = [], hl = hlOn() ? HLV : null;
  if (hl) { hl.bind(r, V.M.hl[V.rid] || [], $('rhList')); hl.under(t, mk); }
  r.players.forEach(p => {
    const a = playerAt(r, p, t);
    if (!a.alive) { drawDeath(r, p, t, mk); return; }
    if (view && p.side === enemy && !a.seen && !fighting(r, p.slot, t)) { drawLastKnown(r, p, t, mk, tags); return; }
    if (V.tog.trails) drawTrail(r, p, t, a);
    drawPlayer(p, a, mk, V.sel === p.slot ? first : tags, bodies);
  });
  RADAR.placeTags(first.concat(tags), bodies, mk);
  if (hl) hl.over(t, mk);
  screenSpace();
  if (V.tog.hud) { drawScorebug(r, s, t); drawTeamLists(r, t); }
  drawKillFeed(r, t);
  setHud(hudText(s, t));
}

// the replay's marker (radar.js drawBody: view cone, disc, health, number) and name tag with the weapon in hand;
// the bomb carrier's disc in the replay's darker orange with the bomb icon beside it
const slotNumber = p => p.slot.replace(/^(CT_|T_)/, '');
function drawPlayer(p, a, mk, tags, bodies) {
  const S = RADAR.SCALE, px = a.x * S, py = a.y * S, col = a.bomb ? BOMB_COLOR : SIDE_COLOR[p.side];
  ctx.save(); around(px, py, mk);
  if (V.sel === p.slot) {
    ctx.setLineDash([4, 3]); ctx.beginPath(); ctx.arc(px, py, 25, 0, Math.PI * 2);
    ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 1.2; ctx.stroke(); ctx.setLineDash([]);
  }
  RADAR.drawBody(px, py, a, col, slotNumber(p), 36);
  if (a.bomb) iconAt(ICONS.util.c4, px + 12, py - 11, 9);
  ctx.restore();
  bodies.push([px, py]);
  const held = { wep: a.w }, sz = RADAR.nameTagSize(p, held);
  tags.push({ px, py, w: sz.w, h: sz.h, spots: RADAR.spots(sz.w, sz.h), draw: (cx, top) => RADAR.drawNameTag(p, held, cx, top, col) });
  if (V.tog.states && a.st && a.st !== 'NONE') {      // what he is doing, as the replay's state chip in the coach's words
    const text = stateWord(a.st, a.ms), w = RADAR.chipWidth(text), color = (V.M.state_colors || {})[a.st] || '#8b93a1';
    tags.push({ px, py, w, h: 15, spots: [[0, -29], ...RADAR.spots(w, 15)], draw: (cx, top) => RADAR.drawStateChip(text, color, cx, top) });
  }
}

// layer-1 states in a coach's words (no internal names on screen)
const STATE_WORDS = { INITIAL_SETUP: 'setting up', WAITING: 'holding', ROTATING: 'rotating', REPOSITION: 'repositioning',
  RUSHING: 'rushing', LURKING: 'lurking', CONTACT: 'in a fight' };
const MICRO_WORDS = { BOOSTING: 'boosting', JIGGLE_PEEK: 'jiggle peeking', ANTIFLASH_WAIT: 'waiting out a flash',
  CROSS_PUTTING: 'crossing' };
function stateWord(st, ms) {
  const w = STATE_WORDS[st] || st.toLowerCase().replace(/_/g, ' ');
  return ms && ms !== 'NONE' ? w + ', ' + (MICRO_WORDS[ms] || ms.toLowerCase().replace(/_/g, ' ')) : w;
}

// the last `back` seconds of his path, ending where his marker is now (the interpolated position, not the last
// sample: a trail that stops short of the marker jumps forward at every sample)
function drawTrail(r, p, t, a, back = 3) {
  const S = RADAR.SCALE, i0 = sampleAt(r.T, t - back);
  ctx.beginPath();
  let started = false;
  for (let i = i0; i <= a.i; i++) {
    if (!(p.FL[i] & 1)) { started = false; continue; }
    if (!started) { ctx.moveTo(p.X[i] * S, p.Y[i] * S); started = true; } else ctx.lineTo(p.X[i] * S, p.Y[i] * S);
  }
  if (!started) return;
  ctx.lineTo(a.x * S, a.y * S);
  ctx.strokeStyle = RADAR.hexA(SIDE_COLOR[p.side], 0.45); ctx.lineWidth = 2; ctx.lineJoin = ctx.lineCap = 'round'; ctx.stroke();
  ctx.lineJoin = 'miter'; ctx.lineCap = 'butt';
}

// where and when he died: the kill event (a sample's alive flag can blink), else his last alive sample
function deathTime(r, p) {
  if (p.death !== undefined) return p.death;
  const k = r.kills.find(k => k.victim === p.slot);
  let i = k ? sampleAt(r.T, k.t) : -1;
  if (!k) for (let j = 1; j < r.T.length; j++) if (!(p.FL[j] & 1) && (p.FL[j - 1] & 1)) { i = j - 1; break; }
  while (i > 0 && !(p.FL[i] & 1)) i--;
  p.death = i < 0 ? null : [k ? k.t : r.T[i], i];
  return p.death;
}

function drawDeath(r, p, t, mk) {
  const d = deathTime(r, p);
  if (!d || d[0] > t) return;
  const S = RADAR.SCALE, px = p.X[d[1]] * S, py = p.Y[d[1]] * S;
  ctx.save(); around(px, py, mk); RADAR.drawDead(px, py, SIDE_COLOR[p.side]); ctx.restore();
}

// damage between him and the other side in the last 1.5 s: the fight gives him away even when the spotted list does not
const fighting = (r, slot, t) => (r.hurt || []).some(([th, victim, attacker]) => th <= t && t - th < 1.5 && (victim === slot || attacker === slot))
  || r.shots.some(([ts, who]) => who === slot && ts <= t && t - ts < 1.5);
// an enemy the chosen side cannot see: hollow at where it last saw him, with how long ago
function lastReveal(r, slot, t) {
  let best = -Infinity;
  (r.hurt || []).forEach(([th, victim, attacker]) => { if (th <= t && th > best && (victim === slot || attacker === slot)) best = th; });
  r.shots.forEach(([ts, who]) => { if (who === slot && ts <= t && ts > best) best = ts; });
  return best;
}
function drawLastKnown(r, p, t, mk, tags) {
  const i = sampleAt(r.T, t), S = RADAR.SCALE, col = SIDE_COLOR[p.side];
  let j = i;
  while (j > 0 && !(p.FL[j] & 8)) j--;
  const fight = lastReveal(r, p.slot, t);                 // gunfire gives him away too: the later of the two
  if (fight > -Infinity && (!(p.FL[j] & 8) || fight > r.T[j])) j = sampleAt(r.T, fight);
  if (V.tog.ghosts) {                                     // where he really is, faint
    const a = playerAt(r, p, t), gx = a.x * S, gy = a.y * S;
    ctx.save(); around(gx, gy, mk); ctx.globalAlpha = 0.3; RADAR.drawBody(gx, gy, a, col, slotNumber(p), 36); ctx.restore();
  }
  if (!(p.FL[j] & 8) && fight === -Infinity) return;
  const age = t - r.T[j], px = p.X[j] * S, py = p.Y[j] * S;
  ctx.save(); around(px, py, mk);
  ctx.globalAlpha = Math.max(0.25, 1 - age / 20);
  ctx.beginPath(); ctx.arc(px, py, 9, 0, Math.PI * 2); ctx.fillStyle = 'rgba(11, 13, 16, 0.6)'; ctx.fill();
  ctx.setLineDash([3, 2.5]); ctx.strokeStyle = col; ctx.lineWidth = 2; ctx.stroke(); ctx.setLineDash([]);
  ctx.fillStyle = col; ctx.font = `800 10px ${FONT}`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.fillText(slotNumber(p), px, py + 0.5);
  ctx.restore();
  const text = `${p.name} ${Math.round(age)}s ago`, w = RADAR.chipWidth(text);
  tags.push({ px, py, w, h: 15, spots: RADAR.spots(w, 15), draw: (cx, top) => RADAR.drawStateChip(text, '#9aa3b2', cx, top) });
}

// the planted bomb: a pulsing ring and its icon (world space)
function drawBombSite(r, t) {
  const planted = r.bomb.find(b => b.type === 'planted' && b.t0 <= t);
  if (!planted || !planted.at) return;
  const S = RADAR.SCALE, px = planted.at[0] * S, py = planted.at[1] * S, pulse = 0.5 + 0.5 * Math.sin(t * 6);
  ctx.beginPath(); ctx.arc(px, py, 11 + pulse * 4, 0, Math.PI * 2); ctx.strokeStyle = '#ff5252'; ctx.lineWidth = 2; ctx.stroke();
  if (!iconAt(ICONS.util.c4, px, py, 14)) { ctx.fillStyle = '#ff5252'; ctx.fillRect(px - 5, py - 5, 10, 10); }
}

// Area control and the fog of war for the side in view, as the replay draws them (radar.js controlItems / fogItems
// and regionWash: the regions that matter now, shaded on the map's floor; world space). Fog codes as the replay's
// fog layer: '-' surely empty, '0'..'9' tenths of the chance an enemy is there (summed over enemies, capped at 1).
function drawControl(r, t) {
  const { items, named } = RADAR.controlItems(V.M.regions || [], r.control, V.M.control_labels, t);
  RADAR.regionWash(items, 'control');
  RADAR.regionLabels(named, RADAR.SCALE / fit());
}

function drawFog(r, t, side) {
  const f = r.fog, rows = f && f[side]; if (!rows || !f.t.length) return;
  RADAR.regionWash(RADAR.fogItems(V.M.regions || [], rows[sampleAt(f.t, t)] || '', side), 'fog');
}

const WEAPON_WORDS = { usp_silencer: 'USP-S', m4a1_silencer: 'M4A1-S', m4a1: 'M4A4', ak47: 'AK', awp: 'AWP', hkp2000: 'P2000',
  glock: 'Glock', galilar: 'Galil', fiveseven: 'Five-SeveN', elite: 'Dualies', deagle: 'Deagle', tec9: 'Tec-9', mac10: 'MAC-10',
  ump45: 'UMP', m4a1_s: 'M4A1-S', 'd. berettas': 'Dualies', mp9: 'MP9', mp7: 'MP7', famas: 'FAMAS', ssg08: 'Scout', hegrenade: 'HE', inferno: 'fire', planted_c4: 'bomb', knife: 'knife',
  cz75a: 'CZ75', p250: 'P250', revolver: 'R8', p90: 'P90', bizon: 'Bizon', nova: 'Nova', xm1014: 'XM', mag7: 'MAG-7', sawedoff: 'Sawed-off',
  negev: 'Negev', m249: 'M249', aug: 'AUG', sg556: 'SG', g3sg1: 'G3SG1', scar20: 'SCAR', taser: 'Zeus', world: 'world' };
const weaponWord = w => { const k = (w || '').replace(/^weapon_/, ''); return WEAPON_WORDS[k] || WEAPON_WORDS[k.toLowerCase()] || V.M.wshort[k] || k.replace(/_/g, '-'); };
// ── broadcast HUD: scorebug, team lists, kill feed ───────────────────────────
// Drawn on the map canvas, not as page elements, so a saved image or clip carries it. Clickable parts register a
// box in HITS while they are drawn; a click on the map tries those first.
let HITS = [];
const hitAt = (mx, my) => HITS.find(b => mx >= b.x && mx <= b.x + b.w && my >= b.y && my <= b.y + b.h);

// an icon centred on (cx, cy), h high, at its own proportions; 0 when it is not there (the caller draws a fallback)
function iconAt(img, cx, cy, h, alpha = 1) {
  if (!img || !img.complete || !img.naturalWidth) return 0;
  const w = h * img.naturalWidth / img.naturalHeight, keep = ctx.globalAlpha;   // fades with what it sits on
  ctx.globalAlpha = keep * alpha; ctx.drawImage(img, cx - w / 2, cy - h / 2, w, h); ctx.globalAlpha = keep;
  return w;
}
const iconWidth = (img, h) => img && img.complete && img.naturalWidth ? h * img.naturalWidth / img.naturalHeight : 0;

// value at sample i of a [first sample, value, ...] run list (the builder's gear runs)
function runValue(runs, i) {
  let v = 0;
  for (let k = 0; k < runs.length && runs[k] <= i; k += 2) v = runs[k + 1];
  return v;
}
function gearAt(r, p, i) {
  if (!p.inv) return null;
  return { arm: runValue(p.arm, i), helm: runValue(p.helm, i), kit: runValue(p.kit, i), cash: runValue(p.cash, i),
    items: (r.loadouts || [])[runValue(p.inv, i)] || [] };
}

function ellipsis(text, max) {
  if (ctx.measureText(text).width <= max) return text;
  while (text.length > 1 && ctx.measureText(text + '...').width > max) text = text.slice(0, -1);
  return text + '...';
}
function panel(x, y, w, h, edge, side) {
  ctx.fillStyle = 'rgba(11,13,16,0.8)'; ctx.fillRect(x, y, w, h);
  if (edge) { ctx.fillStyle = edge; ctx.fillRect(side === 'right' ? x + w - 3 : x, y, 3, h); }
}

// teams, the score before the round (the winner's point lands at the round end), the clock that becomes the bomb timer
const SB_H = 36, SB_BOX = 38, SB_MID = 78;
// the team names and their widths; 0 wide when there is no score to show (placeMap keeps the map clear of it)
function scorebugParts(r) {
  if (!r.score) return { w: 0 };
  ctx.font = `700 12px ${FONT}`;
  const name = side => ellipsis((r.teams && r.teams[side]) || side, 130);
  const nCT = name('CT'), nT = name('T'), wCT = ctx.measureText(nCT).width + 20, wT = ctx.measureText(nT).width + 20;
  return { nCT, nT, wCT, wT, w: wCT + SB_BOX * 2 + SB_MID + wT };
}
const scorebugWidth = r => scorebugParts(r).w;
function drawScorebug(r, s, t) {
  if (!r.score || !s) return;
  const over = t >= s.end - 0.05 && r.winner, h = SB_H, y = 8;
  const { nCT, nT, wCT, wT, w } = scorebugParts(r), box = SB_BOX, mid = SB_MID, x = Math.round(W / 2 - w / 2);
  panel(x, y, w, h);
  ctx.textAlign = 'center';
  ctx.fillStyle = SIDE_COLOR.CT; ctx.fillText(nCT, x + wCT / 2, y + 16);
  ctx.fillStyle = SIDE_COLOR.T; ctx.fillText(nT, x + w - wT / 2, y + 16);
  ctx.font = `10px ${FONT}`; ctx.fillStyle = '#8b93a1';      // the buy, under the name
  ctx.fillText(s.buy.CT || '', x + wCT / 2, y + 29); ctx.fillText(s.buy.T || '', x + w - wT / 2, y + 29);
  [['CT', x + wCT], ['T', x + wCT + box + mid]].forEach(([side, bx]) => {
    const won = over && r.winner === side;
    ctx.fillStyle = `rgba(${SIDE_RGB[side]},${won ? 0.6 : 0.2})`;
    ctx.fillRect(bx, y, box, h); ctx.fillStyle = SIDE_COLOR[side]; ctx.fillRect(bx, y + h - 2, box, 2);
    ctx.font = `600 20px ${FONT_NUM}`; ctx.fillStyle = '#fff';
    ctx.fillText(String(r.score[side] + (won ? 1 : 0)), bx + box / 2, y + 25);
  });
  const cx = x + wCT + box + mid / 2, plant = s.plant && t >= s.plant.t;
  const clock = plant ? clockText(s, t).replace(/^bomb /, '') : clockText(null, t);
  ctx.font = `600 16px ${FONT_NUM}`; ctx.fillStyle = plant ? '#ff5252' : '#fff';
  const cw = ctx.measureText(clock).width, iw = plant ? iconWidth(ICONS.util.c4, 13) : 0;
  if (iw) iconAt(ICONS.util.c4, cx - (cw + iw + 4) / 2 + iw / 2, y + 13, 13);
  ctx.fillText(clock, cx + (iw ? (iw + 4) / 2 : 0), y + 19);
  ctx.font = `9px ${FONT}`; ctx.fillStyle = '#8b93a1';
  ctx.fillText(`ROUND ${s.round}`, cx, y + 31);
}

const RW = 214, RH = 41, RGAP = 3;      // a team-list row: CT bottom left, T bottom right (mirrored, like a broadcast)
// who fired within the last `secs` (the shots are sorted: a binary search, not a scan of the round's shots per player)
function shooters(r, t, secs) {
  let lo = 0, hi = r.shots.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (r.shots[m][0] < t - secs) lo = m + 1; else hi = m; }
  const out = new Set();
  for (let k = lo; k < r.shots.length && r.shots[k][0] <= t; k++) out.add(r.shots[k][1]);
  return out;
}

// The lists change at most once a sample (health, gear, the item in hand) or when a shot lights a weapon: painted
// into a canvas of their own when that changes and copied on the frames between (icons, text measuring and
// ellipsis were the most expensive part of a frame).
const LISTS = { canvas: document.createElement('canvas'), key: '', hits: [], top: 0 };
function drawTeamLists(r, t) {
  const firing = shooters(r, t, 0.3), sides = ['CT', 'T'].map(side => r.players.filter(p => p.side === side && !p.slot.endsWith('_6')));
  const key = [V.rid, sampleAt(r.T, t), [...firing].join(), V.sel, cv.width, cv.height, DPR, loadIcons.n].join('|');
  if (key !== LISTS.key) {
    const c = LISTS.canvas, keep = HITS;
    if (c.width !== cv.width || c.height !== cv.height) { c.width = cv.width; c.height = cv.height; }   // a new size reallocates
    else c.getContext('2d').clearRect(0, 0, c.width, c.height);
    HITS = [];
    paintInto(c.getContext('2d'), () => sides.forEach((rows, k) => {
      const right = k === 1, x = right ? W - 10 - RW : 10;
      rows.forEach((p, q) => teamRow(r, p, t, x, H - 10 - (rows.length - q) * (RH + RGAP), right, firing.has(p.slot)));
    }));
    LISTS.hits = HITS; HITS = keep; LISTS.key = key;
    LISTS.top = Math.max(0, Math.floor((H - 10 - Math.max(...sides.map(x => x.length)) * (RH + RGAP)) * DPR));
  }
  HITS.push(...LISTS.hits);
  const c = LISTS.canvas, h = c.height - LISTS.top;             // only the band the lists are in
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  if (h > 0) ctx.drawImage(c, 0, LISTS.top, c.width, h, 0, LISTS.top, c.width, h);
  screenSpace();
}

function teamRow(r, p, t, x, y, right, shooting) {
  const a = playerAt(r, p, t), gear = gearAt(r, p, a.i), sel = V.sel === p.slot;   // dead: his last gear, for the money
  const held = V.M.wshort[a.wep] || a.wep, firing = a.alive && shooting;
  ctx.save();
  if (!a.alive) ctx.globalAlpha = 0.4;
  panel(x, y, RW, RH, SIDE_COLOR[p.side], right ? 'right' : 'left');
  if (sel) { ctx.strokeStyle = ACCENT; ctx.lineWidth = 1; ctx.strokeRect(x + 0.5, y + 0.5, RW - 1, RH - 1); }
  // a cursor that walks from the outer edge inwards: left to right for CT, right to left for T
  const pad = 9; let cur = right ? x + RW - pad : x + pad;
  const take = w => { const at = right ? cur - w : cur; cur += right ? -(w + 5) : w + 5; return at; };
  ctx.textAlign = right ? 'right' : 'left'; ctx.font = `600 12px ${FONT_NUM}`; ctx.fillStyle = '#e6e8ec';
  const hpX = take(24);
  ctx.fillText(a.alive ? String(a.hp) : '', right ? hpX + 24 : hpX, y + 15);
  ctx.textAlign = 'left'; ctx.font = `9px ${FONT_NUM}`; ctx.fillStyle = '#8b93a1';
  const armX = take(30);                                   // armour in a slot of its own width, so the name never moves
  if (a.alive && gear && gear.arm > 0) {
    const img = ICONS.gear[gear.helm ? 'helmet' : 'armor'], w = iconWidth(img, 11);
    if (w) iconAt(img, (right ? armX + 30 - w / 2 : armX + w / 2), y + 11, 11, 0.85);
    if (gear.arm < 100) ctx.fillText(String(gear.arm), right ? armX : armX + w + 2, y + 15);
  }
  ctx.font = `12px ${FONT_NUM}`;
  const cash = gear ? '$' + gear.cash : '', cashW = ctx.measureText(cash).width;
  ctx.fillStyle = a.alive ? '#7fd18b' : '#e6e8ec'; ctx.textAlign = right ? 'left' : 'right';
  ctx.fillText(cash, right ? x + pad + 2 : x + RW - pad - 2, y + 15);
  ctx.font = `600 12px ${FONT}`; ctx.fillStyle = '#e6e8ec';
  const room = Math.abs(cur - (right ? x + pad + cashW + 6 : x + RW - pad - cashW - 6));
  const name = ellipsis(p.name, room);
  ctx.textAlign = right ? 'right' : 'left'; ctx.fillText(name, cur, y + 15);
  if (!a.alive) { const nw = ctx.measureText(name).width; ctx.fillRect(right ? cur - nw : cur, y + 11, nw, 1); }
  // health bar
  ctx.fillStyle = 'rgba(255,255,255,0.15)'; ctx.fillRect(x + pad, y + 20, RW - 2 * pad, 2);
  ctx.fillStyle = a.hp > 20 ? '#e8eaed' : '#f87171'; ctx.fillRect(right ? x + RW - pad - (RW - 2 * pad) * a.hp / 100 : x + pad, y + 20, (RW - 2 * pad) * a.hp / 100, 2);
  if (a.alive) gearLine(gear, held, firing, x, y + 31, right);
  ctx.restore();
  HITS.push({ x, y, w: RW, h: RH, tip: `${p.name}: click to follow`, go: () => { V.sel = V.sel === p.slot ? null : p.slot; draw(); } });
}

// second line: guns, grenades and zeus, then kit or bomb at the inner end; the item in hand lit, glowing while he shoots
function gearLine(gear, held, firing, x, cy, right) {
  const items = gear ? gear.items : [held], kind = w => V.M.kind[w] || 'other';
  const pad = 9; let cur = right ? x + RW - pad : x + pad;
  const put = (name, h, alpha) => {
    const img = ICONS.wep[name] || ICONS.gear[name], lit = name === held;
    let w = iconWidth(img, h);
    if (!w) { ctx.font = `9px ${FONT_NUM}`; w = ctx.measureText(name).width; }
    const at = right ? cur - w : cur; cur += right ? -(w + 4) : w + 4;
    if (lit && firing) { ctx.shadowColor = 'rgba(255,210,120,0.95)'; ctx.shadowBlur = 6; }
    if (img && img.naturalWidth) iconAt(img, at + w / 2, cy, h, lit ? 1 : alpha);
    else { const keep = ctx.globalAlpha; ctx.globalAlpha = keep * (lit ? 1 : alpha); ctx.fillStyle = '#e6e8ec'; ctx.textAlign = 'left'; ctx.fillText(name, at, cy + 3); ctx.globalAlpha = keep; }
    ctx.shadowBlur = 0;
  };
  items.filter(w => !['grenade', 'zeus', 'c4'].includes(kind(w))).forEach(w => put(w, 12, 0.45));
  items.filter(w => ['grenade', 'zeus'].includes(kind(w))).forEach(w => put(w, 10, 0.45));
  // kit or bomb at the far end of the line
  cur = right ? x + pad : x + RW - pad;
  const end = (img, h) => { const w = iconWidth(img, h); if (w) iconAt(img, right ? cur + w / 2 : cur - w / 2, cy, h, 0.9); };
  if (items.some(w => kind(w) === 'c4')) end(ICONS.wep.C4 || ICONS.util.c4, 12);
  else if (gear && gear.kit) end(ICONS.gear.kit, 12);
}

// the last five kills, top right; a click goes to two seconds before the kill
function drawKillFeed(r, t) {
  const rows = r.kills.filter(k => k.t <= t && t - k.t < 8).slice(-FEED_ROWS);
  let y = 8;
  rows.forEach(k => {
    const a = r.bySlot[k.attacker], v = r.bySlot[k.victim], img = ICONS.kill[k.weapon];
    ctx.font = `600 12px ${FONT}`;
    const an = a ? a.name : 'world', vn = v ? v.name : '', iw = iconWidth(img, 14) || ctx.measureText(weaponWord(k.weapon)).width;
    const hs = k.headshot ? 'HS' : '', hw = hs ? 20 : 0;
    const w = ctx.measureText(an).width + iw + hw + ctx.measureText(vn).width + 30, x = W - 10 - w;
    ctx.globalAlpha = Math.min(1, (8 - (t - k.t)) / 1.5);
    panel(x, y, w, 22);
    if (t - k.t < 0.6) { ctx.strokeStyle = 'rgba(255,82,82,0.9)'; ctx.lineWidth = 1; ctx.strokeRect(x + 0.5, y + 0.5, w - 1, 21); }
    let cx = x + 8;
    ctx.textAlign = 'left'; ctx.fillStyle = a ? SIDE_COLOR[a.side] : '#8b93a1'; ctx.fillText(an, cx, y + 15); cx += ctx.measureText(an).width + 7;
    if (img && img.naturalWidth) iconAt(img, cx + iw / 2, y + 11, 14);
    else { ctx.fillStyle = '#8b93a1'; ctx.fillText(weaponWord(k.weapon), cx, y + 15); }
    cx += iw + 7;
    if (hs) { ctx.font = `700 9px ${FONT}`; ctx.fillStyle = '#ff6b6b'; ctx.fillText(hs, cx, y + 14); cx += hw; ctx.font = `600 12px ${FONT}`; }
    ctx.fillStyle = v ? SIDE_COLOR[v.side] : '#8b93a1'; ctx.fillText(vn, cx, y + 15);
    ctx.globalAlpha = 1;
    HITS.push({ x, y, w, h: 22, tip: 'Go to 2 s before this kill', go: () => seek(k.t - 2) });
    y += FEED_ROW;
  });
}

function clockText(s, t) {
  const plant = s && s.plant ? s.plant.t : null;
  if (plant != null && t >= plant) {
    const left = Math.max(0, V.M.bomb_time - (t - plant));
    return 'bomb ' + Math.floor(left / 60) + ':' + String(Math.floor(left % 60)).padStart(2, '0');
  }
  const left = Math.max(0, V.M.round_time - t);
  return Math.floor(left / 60) + ':' + String(Math.floor(left % 60)).padStart(2, '0');
}

function hudText(s, t) {
  if (!s) return '';
  const res = s.won == null ? '' : s.won ? '<span class="win">won</span>' : '<span class="loss">lost</span>';
  // the buys, clock and each player's money are on the map (scorebug, team lists): here what the round was
  const kit = !V.tog.hud ? ` · T ${esc(s.buy.T)} · CT ${esc(s.buy.CT)}` : '';
  return `<b>${esc(roundLabel(s))}</b> · ${esc(V.M.team.short || '')} ${s.side || ''} · ${res}` +
    (s.play ? `<div>${esc(s.play)}</div>` : '') +
    `<div class="dim" title="equipment value, and money left after the buy">kit T $${s.equip.T} (left $${s.money.T}) · ` +
    `CT $${s.equip.CT} (left $${s.money.CT})${kit}</div>`;
}

// ── overlays: many rounds at one moment ──────────────────────────────────────
function anchorOf(s) {
  const a = V.ov.align;
  if (a === 'contact') return s.contact;
  if (a === 'plant') return s.plant ? s.plant.t : null;
  if (a === 'read') { const x = (V.ov.read ? V.ov.read.rounds : []).find(q => q.id === s.id); return x ? x.t : null; }
  if (a === 'clutch') return V.filter.clutch ? clutchStart(V.filter.clutch, s.id) : 0;
  return 0;
}

function overlayRounds() {
  if (V.mode === 'reads' && V.ov.read) {
    const ids = new Set(V.ov.read.rounds.map(q => q.id));
    return V.M.rounds.filter(s => ids.has(s.id));
  }
  return filtered();
}

// The replay's smoke and fire (radar.js drawUtils) as stamps for the overlays: drawn once per kind and side into a
// small canvas, then copied per grenade. An overlay can hold a hundred of them; their particles drawn one by one
// cost ~70 ms a frame. Growth and fade as in drawUtils: a smoke blooms over 0.8 s, both fade over their last 1.5 s.
// The particles are made to be 'screen'-blended (black adds nothing), which costs three times a plain copy: the
// stamp turns its brightness into opacity once, so a plain copy reads the same on the dark map.
const STAMPS = {}, STAMP_PX = 2;                      // 2 px per logical unit: the copies at the shown size come from it
const stampSize = type => type === 'smoke' ? 100 : 150;   // logical units across: the particles' widest spread
function stamp(type, side) {
  const key = type + side;
  if (STAMPS[key]) return STAMPS[key];
  const size = stampSize(type), c = document.createElement('canvas'), g = c.getContext('2d', { willReadFrequently: true });
  const mid = size / 2 / RADAR.SCALE;
  c.width = c.height = size * STAMP_PX;
  g.scale(STAMP_PX, STAMP_PX);
  RADAR.into(g, () => { RADAR.frame({ utils: [{ type, side, x: mid, y: mid, t: -3, life: 60 }], wshort: [] }, 0); RADAR.drawUtils(); });
  const im = g.getImageData(0, 0, c.width, c.height), d = im.data;
  for (let i = 0; i < d.length; i += 4) {
    const a = d[i + 3] / 255, m = Math.max(d[i], d[i + 1], d[i + 2]) * a;   // the light this pixel adds
    if (m <= 0) { d[i + 3] = 0; continue; }
    const f = 255 / m;
    d[i] *= f * a; d[i + 1] *= f * a; d[i + 2] *= f * a; d[i + 3] = m;
  }
  g.putImageData(im, 0, 0);
  if (RADAR.imagesReady()) STAMPS[key] = c;            // not kept before the particle images are in
  return c;
}
// Stamps at the size they show (device px), so a copy is 1:1 and not resampled; a blooming smoke (other sizes every
// frame) is scaled from the master instead.
const SIZED = {};
function stampAt(type, side, w) {
  const key = type + side + w;
  if (SIZED[key]) return SIZED[key];
  if (Object.keys(SIZED).length > 64) for (const k in SIZED) delete SIZED[k];   // zooming makes new sizes: bounded
  const c = document.createElement('canvas');
  c.width = c.height = w;
  c.getContext('2d').drawImage(stamp(type, side), 0, 0, w, w);
  if (STAMPS[type + side]) SIZED[key] = c;             // only from a master that is kept
  return c;
}
// us: [{ type, side, x, y (radar px), t (when it went off, relative to the moment), life, a (opacity) }], drawn
// with the current world transform (worldSpace)
function drawStamps(us) {
  const m = ctx.getTransform(), S = RADAR.SCALE;
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  // the same grenade in many rounds lands on the same spot: one copy with their opacities combined, not one each
  const same = new Map();
  us.forEach(u => {
    const age = -u.t, fade = Math.max(0, Math.min(1, (u.life - age) / 1.5));
    const grow = u.type === 'smoke' ? 1 - Math.pow(1 - Math.min(1, age / 0.8), 3) : 1, w = Math.round(stampSize(u.type) * grow * m.a);
    if (!(w > 1) || !fade) return;
    const x = Math.round(m.a * u.x * S + m.e - w / 2), y = Math.round(m.d * u.y * S + m.f - w / 2), a = u.a * fade;
    if (grow < 1) { ctx.globalAlpha = a; ctx.drawImage(stamp(u.type, u.side), x, y, w, w); return; }
    const key = `${u.type}${u.side}${Math.round(u.x / 4)},${Math.round(u.y / 4)}`, q = same.get(key);
    if (q) q.clear *= 1 - a; else same.set(key, { u, w, x, y, clear: 1 - a });
  });
  same.forEach(({ u, w, x, y, clear }) => { ctx.globalAlpha = 1 - clear; ctx.drawImage(stampAt(u.type, u.side, w), x, y); });
  ctx.restore();
}

// The outside-Round markers and labels as sprites: a radar.js drawing (drawDisc, drawUtilMark, drawStateChip) made
// once per look into a small canvas, then copied. A hundred discs, each a path, a stroke and its number as text, a
// grenade's SVG icon or a chip's text set and measured again every frame cost several ms a frame. `w` x `h` logical
// units; paint(cx, cy) draws centred. Kept once the images it may use are in (fonts: cleared in start()).
const SPRITES = {}, SPRITE_PX = 4;                    // drawn at 4 px per logical unit: sharp up to the deepest zoom
function sprite(key, w, h, paint) {
  if (SPRITES[key]) return SPRITES[key];
  const c = document.createElement('canvas'), g = c.getContext('2d');
  c.width = Math.ceil(w * SPRITE_PX); c.height = Math.ceil(h * SPRITE_PX);
  g.scale(SPRITE_PX, SPRITE_PX);
  RADAR.into(g, () => paint(w / 2, h / 2));
  if (RADAR.imagesReady()) SPRITES[key] = c;
  return c;
}
// world space, centred on (px, py); `k` the markers' scale (markerScale)
function drawSprite(c, px, py, k) {
  const w = c.width / SPRITE_PX * k, h = c.height / SPRITE_PX * k;
  ctx.drawImage(c, px - w / 2, py - h / 2, w, h);
}
const discSprite = (color, n, r, shadow = false) => {        // the shadow (blur 5) needs room around the disc
  const size = Math.ceil(r + (shadow ? 8 : 2)) * 2;
  return sprite(`d${color}|${n}|${r}|${shadow}`, size, size, (x, y) => RADAR.drawDisc(x, y, color, n, { r, shadow }));
};
const markSprite = (kind, color, r) => sprite(`u${kind}|${color}|${r}`, Math.ceil(r + 2) * 2, Math.ceil(r + 2) * 2,
  (x, y) => RADAR.drawUtilMark(kind, x, y, color, r));
const chipSprite = (text, color) => SPRITES[`c${text}|${color}`] || sprite(`c${text}|${color}`, RADAR.chipWidth(text), 15,
  x => RADAR.drawStateChip(text, color, x, 0));
// a name tag without the weapon (the overlays know where a player is, not what he holds)
const nameSprite = (p, color) => {
  const key = `n${p.name}|${color}`, who = { name: p.name, slot: p.slot }, held = { wep: null };
  if (SPRITES[key]) return SPRITES[key];
  const sz = RADAR.nameTagSize(who, held);
  return sprite(key, sz.w + 2, sz.h + 2, x => RADAR.drawNameTag(who, held, x, 1, color));
};

// Every shown round at the overlay's moment: its players (markers, or heat samples) and grenades, as lists to draw;
// the trails are drawn on the way (screen space, under everything else).
function overlayMoment(list) {
  const team = teamSet(), key = V.ov.key, S = RADAR.SCALE;
  const readAns = V.ov.read ? Object.fromEntries(V.ov.read.rounds.map(q => [q.id, q.answer])) : {};
  const o = { heat: [], discs: [], top: [], effects: [], live: [], pops: [], enemySides: new Set(), shown: 0 };
  const trailAlpha = Math.max(0.06, Math.min(0.3, 6 / list.length));
  list.forEach(s => {
    const a = anchorOf(s); if (a == null) return;
    const c = decodeCoarse(s.coarse), at = a + key, i = Math.round(at * c.hz);
    if (i < 0 || i >= c.n) return;
    const counter = V.mode === 'reads' && V.ov.read && readAns[s.id] !== V.ov.read.answer;
    const hi = V.hover === s.id;
    c.players.forEach(p => {
      const mine = team.has(p.steamid);
      if (!mine && !V.ov.enemies) return;
      if (V.mode === 'player' && V.filter.player && p.steamid !== V.filter.player) return;
      if (V.hidden.has(p.steamid)) return;
      const color = V.mode === 'reads' && V.ov.read ? (counter ? '#ff4fd8' : '#ffd166') : mine ? teamColor(p.steamid) : SIDE_COLOR[p.side] || '#8b93a1';
      if (V.tog.heat) {           // density: his samples within a second of the moment, summed as light
        for (let q = Math.max(0, i - c.hz); q <= Math.min(c.n - 1, i + c.hz); q++) if (p.A[q]) o.heat.push([p.X[q], p.Y[q], color]);
        return;
      }
      if (!p.A[i]) return;
      if (V.ov.trails) drawCoarseTrail(p, Math.max(0, Math.round(Math.max(a, at - 15) * c.hz)), i, color, hi ? 0.9 : trailAlpha, hi ? 2.5 : 1.2);
      if (!mine) o.enemySides.add(p.side);
      (hi ? o.top : o.discs).push({ p, mine, color, px: p.X[i] * S, py: p.Y[i] * S, n: mine ? playerNumber(p.steamid) : slotNumber(p) });
    });
    if (V.tog.util) (s.nades || []).forEach(([kind, tn, x, y, side, , gone]) => {
      if (s.side && side !== s.side) return;
      if (tn > at || Math.max(gone, tn + 2) < at) return;
      if (kind === 'smoke' || kind === 'molotov' || kind === 'incendiary') {
        if (gone < at) return;
        const u = { type: kind, x, y, side, t: tn - at, life: gone - tn, a: 0.3 };
        o.effects.push(u);
        if (hi) o.live.push({ ...u, a: 0.6 });
      } else o.pops.push({ kind, px: x * S, py: y * S, hi });
    });
    o.shown++;
  });
  return o;
}
// his coarse path from sample i0 to i (screen space; a gap where he was dead)
function drawCoarseTrail(p, i0, i, color, alpha, width) {
  ctx.beginPath();
  let started = false;
  for (let q = i0; q <= i; q++) {
    if (!p.A[q]) { started = false; continue; }
    const [sx, sy] = toScreen(p.X[q], p.Y[q]);
    if (!started) { ctx.moveTo(sx, sy); started = true; } else ctx.lineTo(sx, sy);
  }
  ctx.strokeStyle = color; ctx.globalAlpha = alpha; ctx.lineWidth = width; ctx.stroke();
  ctx.globalAlpha = 1;
}
// world space: grenades, then everyone else (the other team under the team), the hovered round on top with its
// names, the usual places and his lineups; their labels placed last (radar.js placeTags)
function drawOverlayMarks(o) {
  const mk = markerScale(), tags = [], bodies = [];
  drawStamps(o.effects); drawStamps(o.live);         // the hovered round's again on top, so they stand out
  o.pops.forEach(u => { ctx.globalAlpha = u.hi ? 0.95 : 0.55; drawSprite(markSprite(u.kind, NADE_COLOR[u.kind] || '#999', 8), u.px, u.py, mk); });
  o.discs.sort((a, b) => a.mine - b.mine).forEach(d => {
    ctx.globalAlpha = d.mine ? 0.9 : 0.6; drawSprite(discSprite(d.color, d.n, d.mine ? 6.5 : 5), d.px, d.py, mk);
  });
  ctx.globalAlpha = 1;
  o.top.forEach(d => {
    drawSprite(discSprite(d.color, d.n, 9, true), d.px, d.py, mk);
    bodies.push([d.px, d.py]);
    spriteTag(tags, d.px, d.py, nameSprite(d.p, d.color));
  });
  if (V.tog.modal && V.mode !== 'reads') drawModal(tags, bodies);
  if (V.mode === 'player' && ctOn() && V.tog.lineups) {
    const tp = (V.M.team_players || []).find(q => q.steamid === V.filter.player);
    drawCtUtility(tp ? tp.name : null, tags, bodies);
  } else if (V.mode === 'player' && V.filter.player && V.tog.lineups) drawLineups(V.filter.player, tags, bodies);
  RADAR.placeTags(tags, bodies, mk);
}
// density instead of dots: each sample a soft spot of light in his colour (screen space)
function drawHeat(heat) {
  if (!heat.length) return;
  const rad = Math.max(10, unitPx(110)), a = Math.min(0.35, 4 / Math.sqrt(heat.length));
  ctx.globalCompositeOperation = 'lighter';
  heat.forEach(([x, y, col]) => {
    const [sx, sy] = toScreen(x, y), g = ctx.createRadialGradient(sx, sy, 0, sx, sy, rad);
    g.addColorStop(0, col + Math.round(a * 255).toString(16).padStart(2, '0')); g.addColorStop(1, col + '00');
    ctx.fillStyle = g; ctx.fillRect(sx - rad, sy - rad, rad * 2, rad * 2);
  });
  ctx.globalCompositeOperation = 'source-over';
}

// The players as the replay draws them (radar.js drawDisc: the disc with its dark rim and number; the hovered
// round's players full size with their name tags), each team player in his own colour and number (the legend and
// the side panels use the same), the other team in the replay's side colours, smaller and dimmed. Their grenades
// up at the moment with the replay's effects (smokes, fires) and landing marks (a flash or HE in the last 2 s).
function drawOverlay() {
  const list = overlayRounds(), key = V.ov.key, o = overlayMoment(list);
  worldSpace();
  drawOverlayMarks(o);
  screenSpace();
  drawHeat(o.heat);
  if (V.mode === 'reads' && V.ov.read) drawLegend([["went the read's way", '#ffd166'], ['went the other way', '#ff4fd8']]);
  else drawLegend((V.M.team_players || []).filter(p => V.mode !== 'player' || !V.filter.player || p.steamid === V.filter.player)
    .map(p => [p.name, teamColor(p.steamid), playerNumber(p.steamid)])
    .concat([...o.enemySides].sort().map(side => [`the other team (${side})`, SIDE_COLOR[side] || '#8b93a1'])));
  const what = V.ov.align === 'freeze' ? `${key} s after the start (${clockText(null, key)})`
    : `${key >= 0 ? '+' : ''}${key} s from ${({ contact: 'the first contact', plant: 'the plant', read: 'the cue', clutch: 'his clutch start' })[V.ov.align]}`;
  const missing = list.length - o.shown;
  setHud(`<b>${o.shown}</b> rounds at ${esc(what)}` + (missing ? ` <span class="dim">(${missing} of the ${list.length} have no such moment: over earlier, no plant, no contact)</span>` : '') + (V.mode === 'reads' && V.ov.read ?
    ` · <span style="color:#ffd166">&#9679;</span> went the read's way · <span style="color:#ff4fd8">&#9679;</span> went the other way` : ''));
}

// ── utility: every grenade of the filtered rounds ────────────────────────────
// their grenades of these rounds grouped by spot: landings of one kind within half an effect's radius of the spot's
// mean (an 18 px grid once split one smoke in two). keep(kind, t, round) picks which grenades count.
function spotsOf(list, keep, each) {
  const spots = [];
  let n = 0;
  list.forEach(s => (s.nades || []).forEach(([kind, tn, x, y, side, who, , x0, y0]) => {
    if ((s.side && side !== s.side) || !keep(kind, tn, s, who)) return;
    if (each) each(kind, x, y);
    const reach = (kind === 'smoke' ? 144 : kind === 'molotov' ? 110 : 90) * 0.5 * V.M.scale;
    let c = null, bd = reach;
    spots.forEach(q => { if (q.kind !== kind) return; const d = Math.hypot(q.x - x, q.y - y); if (d < bd) { bd = d; c = q; } });
    if (!c) spots.push(c = { kind, sx: 0, sy: 0, n: 0, x, y, rounds: new Set(), times: [], who: {}, from: [] });
    c.sx += x; c.sy += y; c.n++; c.x = c.sx / c.n; c.y = c.sy / c.n; c.rounds.add(s.id); c.times.push(tn); n++;
    c.who[who] = (c.who[who] || 0) + 1;
    if (x0 != null) c.from.push([x0, y0]);
  }));
  // a spot's mean moves as landings join, so two spots of one grenade can end up side by side: join them
  for (let i = 0; i < spots.length; i++) for (let j = spots.length - 1; j > i; j--) {
    const a = spots[i], b = spots[j], reach = (a.kind === 'smoke' ? 144 : a.kind === 'molotov' ? 110 : 90) * 0.5 * V.M.scale;
    if (a.kind !== b.kind || Math.hypot(a.x - b.x, a.y - b.y) >= reach) continue;
    a.sx += b.sx; a.sy += b.sy; a.n += b.n; a.x = a.sx / a.n; a.y = a.sy / a.n; b.rounds.forEach(r => a.rounds.add(r));
    a.times.push(...b.times); a.from.push(...b.from); Object.entries(b.who).forEach(([k, v]) => { a.who[k] = (a.who[k] || 0) + v; });
    spots.splice(j, 1);
  }
  return { spots, n };
}

// the places a spot is thrown from, most used first (a median of seven origins is none of them)
function originGroups(from) {
  const r = 400 * V.M.scale, groups = [];             // 400 game units
  from.forEach(([x, y]) => { const g = groups.find(g => Math.hypot(g.x - x, g.y - y) < r);
    if (g) { g.k++; g.x += (x - g.x) / g.k; g.y += (y - g.y) / g.k; } else groups.push({ x, y, k: 1 }); });
  return groups.sort((a, b) => b.k - a.k);
}
function mainOrigin(from) {
  const best = originGroups(from)[0];
  return best ? { at: [best.x, best.y], k: best.k, of: from.length } : null;
}

function inPoly(x, y, poly) {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}
// the place a point is in; a flash pops in the air above the floor's outlines, so then the nearest place ("near Elbow")
function regionAt(x, y) {
  const regs = V.M.regions || [], r = regs.find(r => inPoly(x, y, r.poly));
  if (r) return r.name;
  let best = null, bd = Infinity;
  regs.forEach(q => { if (!q.at) return; const d = Math.hypot(q.at[0] - x, q.at[1] - y); if (d < bd) { bd = d; best = q; } });
  return best ? 'near ' + best.name : '?';
}
// "cmtry 26, Krabeni 9": who threw a spot's grenades, most first
const throwers = c => {
  const all = Object.entries(c.who).sort((a, b) => b[1] - a[1]), top = all.slice(0, 4).map(([id, k]) => `${V.M.names[id] || '?'} ${k}`);
  return top.join(', ') + (all.length > 4 ? ` +${all.length - 4} more` : '');
};
const median = a => { const b = [...a].sort((p, q) => p - q); return b.length ? b[Math.floor(b.length / 2)] : null; };

// one play at a glance: how often, how it went, where and when it plants, the grenades it uses in most of its rounds
function playCard(name) {
  const rounds = filtered().filter(s => s.play === name || familyOf(s.play) === name);
  if (!rounds.length) return '';
  const won = rounds.filter(s => s.won).length, plants = rounds.filter(s => s.plant);
  const sites = {}; plants.forEach(s => { const k = s.plant.site || '?'; sites[k] = (sites[k] || 0) + 1; });
  const pt = median(plants.map(s => s.plant.t));
  const { spots } = spotsOf(rounds, (kind, tn, s) => kind !== 'decoy' && tn <= (s.plant ? s.plant.t : s.end));
  const usual = spots.filter(c => c.rounds.size >= Math.max(2, rounds.length / 3)).sort((a, b) => median(a.times) - median(b.times));
  return `<h3>${esc(name)}</h3><div class="note">${rounds.length} rounds here, won ${won}. ` +
    (plants.length ? `Planted in ${plants.length} (${Object.entries(sites).map(([k, v]) => `${k} ${v}`).join(', ')}), usually at ${clockText(null, pt)}.` : 'No plant.') +
    '</div>' + (usual.length ? '<div class="list">' + usual.map(c =>
      `<div class="row"><span><span style="color:${NADE_COLOR[c.kind]}">&#9679;</span> ${esc(c.kind)} ${esc(regionAt(c.x, c.y))}</span>` +
      `<span class="dim">${clockText(null, median(c.times))} · ${c.rounds.size}/${rounds.length}</span></div>` +
      `<div class="sub" style="margin:-2px 0 4px 14px">${esc(throwers(c))}</div>`).join('') + '</div>'
      : '<div class="note">No grenade in a third of its rounds.</div>');
}

// In the replay's utility look: each landing a small dot in the kind's colour (radar.js UTIL_TRAIL), each usual spot
// the replay's landing mark (radar.js drawUtilMark: the grenade's icon) with its share as a chip; the picked spot's
// usual throw spots as the replay's lineups (radar.js drawLineup) with how often.
function drawUtility() {
  const list = filtered(), u = V.util, S = RADAR.SCALE, mk = markerScale();
  worldSpace();
  const dots = {};                                      // one path per kind: a few hundred landings, a few fills
  const { spots, n } = spotsOf(list, (kind, tn) => u.kinds[kind] && tn >= u.from && tn <= u.to, (kind, x, y) => {
    const path = dots[kind] || (dots[kind] = new Path2D()), r = (kind === 'smoke' ? 3.5 : 2.6) * mk;
    path.moveTo(x * S + r, y * S); path.arc(x * S, y * S, r, 0, Math.PI * 2);
  });
  ctx.globalAlpha = 0.6;                                // plain dots, as the replay's throw spots (drawLineup)
  Object.entries(dots).forEach(([kind, path]) => { ctx.fillStyle = NADE_COLOR[kind]; ctx.fill(path); });
  ctx.globalAlpha = 1;
  const minSpot = Math.max(3, Math.round(list.length * V.M.view.spot_share));
  V.utilCells = spots.filter(c => c.rounds.size >= minSpot).sort((a, b) => b.rounds.size - a.rounds.size);
  const tags = [], bodies = [];
  const sel = V.utilSel && V.utilCells.find(c => c.kind === V.utilSel.kind && Math.hypot(c.x - V.utilSel.x, c.y - V.utilSel.y) < 30);
  if (sel) {
    const col = NADE_COLOR[sel.kind];
    originGroups(sel.from).filter(g => g.k >= 2).slice(0, 4).forEach(g => {
      RADAR.drawLineup({ kind: sel.kind, throw: [g.x, g.y], land: [sel.x, sel.y] }, col, () => {});   // the spot's mark follows
      chipTag(tags, g.x * S, g.y * S, String(g.k), col);
    });
  }
  [...V.utilCells].reverse().forEach(c => {            // the most used on top
    const px = c.x * S, py = c.y * S, on = c === sel;
    if (on) { ctx.beginPath(); ctx.arc(px, py, 14 * mk, 0, Math.PI * 2); ctx.strokeStyle = ACCENT; ctx.lineWidth = 3 * mk; ctx.stroke(); }
    drawSprite(markSprite(c.kind, NADE_COLOR[c.kind], on ? 11 : 9), px, py, mk);
    bodies.push([px, py]);
  });
  V.utilCells.forEach(c => chipTag(tags, c.x * S, c.y * S, Math.round(100 * c.rounds.size / list.length) + '%', NADE_COLOR[c.kind]));
  RADAR.placeTags(tags, bodies, mk);
  screenSpace();
  drawLegend(Object.keys(u.kinds).filter(k => u.kinds[k]).map(k => [k, NADE_COLOR[k]]));
  setHud(`<b>${n}</b> grenades in ${list.length} rounds, ${u.from}-${u.to} s after the start` +
    ` · <span class="dim">%: share of these rounds with a grenade on that spot (shown from ${minSpot} rounds; click one for its rounds)</span>`);
}

// ── timeline ─────────────────────────────────────────────────────────────────
function tlRange() {
  if (V.mode === 'round') { const s = summary(V.rid); return [0, s ? s.end : V.M.round_time]; }
  if (V.mode === 'utility') return [0, V.M.round_time];
  return V.ov.align === 'freeze' ? [0, V.M.round_time] : [-30, 45];
}
function tlValue() { return V.mode === 'round' ? V.t : V.mode === 'utility' ? V.util.to : V.ov.key; }

function drawTimeline() {
  const c = $('tl'), g = c.getContext('2d'), w = c.width / DPR, h = c.height / DPR;
  g.setTransform(DPR, 0, 0, DPR, 0, 0); g.clearRect(0, 0, w, h);
  const [a, b] = tlRange(), X = v => (v - a) / (b - a) * w;
  g.fillStyle = 'rgba(255, 255, 255, 0.08)'; g.fillRect(0, h / 2 - 2, w, 4);
  if (V.mode === 'round') {
    const s = summary(V.rid);
    if (s) {
      const ph = s.phases, cols = ['#1f252e', '#262d38'];
      ph.forEach((p, k) => {
        const x0 = X(p.t), x1 = X(k + 1 < ph.length ? ph[k + 1].t : s.end);
        g.fillStyle = p.label === 'Post-plant' ? 'rgba(255, 255, 255, 0.16)' : /^(Commit|Hit|Re-hit)/.test(p.label) ? `rgba(${SIDE_RGB.T}, 0.3)` : cols[k % 2];
        g.fillRect(x0, 2, Math.max(1, x1 - x0 - 1), 11);
        g.fillStyle = 'rgba(255, 255, 255, 0.66)'; g.font = `500 10px ${FONT}`; g.textAlign = 'left';
        if (x1 - x0 > 40) g.fillText(p.label, x0 + 3, 11);
      });
      // the round's matched plays (--plays): a band under the phases, the filter's play brighter, its label inside
      (V.M.pmBy[s.id] || []).forEach(([i, t0, t1]) => {
        const on = V.filter.pm !== '' && +V.filter.pm === i, x0 = X(t0), x1 = Math.max(X(t0) + 2, X(t1));
        g.fillStyle = `rgba(${PM_RGB}, ${on ? 0.3 : 0.14})`; g.fillRect(x0, 15, x1 - x0, h - 16);
        g.fillStyle = `rgba(${PM_RGB}, ${on ? 1 : 0.6})`; g.fillRect(x0, 15, x1 - x0, 2);
        g.font = `600 10px ${FONT}`; g.textAlign = 'left';
        const text = pmShort(V.M.pm[i]);
        if (x1 - x0 > g.measureText(text).width + 6) { g.fillStyle = 'rgba(255, 255, 255, 0.85)'; g.fillText(text, x0 + 3, 30); }
      });
      const r = current();
      (r ? r.kills : []).forEach(k => {
        const v = r.bySlot[k.victim]; g.fillStyle = v ? SIDE_COLOR[v.side] : '#999';
        const x = X(k.t); g.beginPath(); g.moveTo(x, h - 4); g.lineTo(x - 4, h - 12); g.lineTo(x + 4, h - 12); g.fill();
      });
      if (s.plant) { g.fillStyle = '#ff4444'; g.fillRect(X(s.plant.t) - 1.5, 2, 3, h - 4); }
    }
  }
  const x = X(tlValue());
  g.fillStyle = ACCENT; g.fillRect(x - 1, 0, 2, h);           // the playhead: the accent, the one moving thing
  g.beginPath(); g.arc(x, h / 2, 5, 0, Math.PI * 2); g.fill();
  setText($('clock'), V.mode === 'round' ? clockText(summary(V.rid), V.t)
    : V.mode === 'utility' ? clockText(null, V.util.to) : V.ov.align === 'freeze' ? clockText(null, V.ov.key) : (V.ov.key >= 0 ? '+' : '') + V.ov.key + ' s');
}

function timelineAt(e) {
  const r = $('tl').getBoundingClientRect(), [a, b] = tlRange();
  return a + (b - a) * Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
}

function setTimelineValue(v) {
  if (V.mode === 'round') seek(v);
  else if (V.mode === 'utility') {
    V.util.to = Math.max(0, Math.round(v)); V.util.from = Math.min(V.util.from, V.util.to);
    if ($('uTo')) { $('uTo').value = V.util.to; $('uFrom').value = V.util.from; }
    if ($('uSpot')) $('uSpot').textContent = 'Click a number on the map.';
    draw();
  }
  else { V.ov.key = Math.round(v); draw(); updateWhere(); }
  saveHash();
}

// ── playback ─────────────────────────────────────────────────────────────────
let last = 0;
function tick(now) {
  if (V.playing && V.mode === 'round') {
    const s = summary(V.rid), dt = Math.min(0.25, (now - last) / 1000);   // a slow frame skips ahead, it does not slow the round
    V.t += dt * V.speed;
    if (s && V.t >= s.end) { V.t = s.end; V.playing = false; playButton(); if (V.recording) stopRecording(); }
    draw();
    if (now - (tick.side || 0) > 200) { tick.side = now; liveStory(); }
  }
  last = now;
  requestAnimationFrame(tick);
}
function seek(t) {
  if (V.mode !== 'round') return;
  const s = summary(V.rid); V.t = Math.max(0, Math.min(s ? s.end : 200, t)); draw(); liveStory(); saveHash();
}
function playButton() {
  $('play').innerHTML = V.playing ? '&#10073;&#10073;' : '&#9654;'; $('speed').textContent = 'x' + V.speed;
  $('play').disabled = $('speed').disabled = V.mode !== 'round';       // an overlay is one moment: the timeline moves it
}
function togglePlay() { if (V.mode !== 'round') return; if (V.recording) { stopRecording(); return; } V.playing = !V.playing; playButton(); if (!V.playing) saveHash(); }

async function openRound(id, t) {
  stopRecording();
  V.mode = 'round'; V.rid = id; V.playing = false; V.sel = null;
  const sm = summary(id);
  if (t == null) { const o = pmOcc(V.filter.pm, id); if (o) t = o[1]; }   // filtered by a matched play: at its start
  V.t = Math.max(0, Math.min(sm ? sm.end : 0, t != null ? t : 0));
  layout(); draw();
  await getRound(id);
  if (V.rid === id) { draw(); sideRound(); saveHash(); }
}

// jump to the next / previous event of a kind from now
function jump(kind, dir = 1) {
  const r = current(), s = summary(V.rid); if (!r || !s) return;
  let times = [];
  if (kind === 'kill') times = r.kills.map(k => k.t - 1.5);       // land just before the kill, then the next one
  if (kind === 'grenade') times = r.grenades.map(g => g.t0).filter(v => v != null);
  if (kind === 'plant') times = s.plant ? [s.plant.t] : [];
  if (kind === 'contact') times = s.contact != null ? [s.contact - 1] : [];
  if (kind === 'execute') times = s.phases.filter(p => /^(Commit|Hit|Re-hit)| first \(/.test(p.label)).map(p => p.t);
  if (kind === 'end') times = [s.end];
  times.sort((a, b) => a - b);
  const next = dir > 0 ? times.find(v => v > V.t + 0.05) : times.reverse().find(v => v < V.t - 0.3);
  if (next == null) { toast('No ' + ({ execute: 'hit', end: 'round end' }[kind] || kind) + (dir > 0 ? ' after' : ' before') + ' this moment'); return; }
  seek(next);
}

function stepRound(dir) {
  const list = filtered(), k = list.findIndex(s => s.id === V.rid);
  const next = list[k + dir] || (k < 0 ? list[0] : null);
  if (next) openRound(next.id); else toast('No more rounds in this filter');
}

// ── side panels ──────────────────────────────────────────────────────────────
function layout() {
  document.querySelectorAll('#modes button').forEach(b => b.classList.toggle('on', b.dataset.mode === V.mode));
  filterBar();
  left();
  if (V.mode === 'round') sideRound(); else if (V.mode === 'utility') sideUtility(); else sideOverlay();
  playButton();
}

function roundItem(s, mark = '') {
  const res = s.won == null ? '' : s.won ? '<span class="win">W</span>' : '<span class="loss">L</span>';
  const o = pmOcc(V.filter.pm, s.id);
  const sub = o ? `Play ${pmPlay(V.filter.pm).n}: ${clockText(s, o[1])} to ${clockText(s, o[2])}`
    : s.play || (s.plant ? 'plant ' + (s.plant.site || '?') : 'no plant');
  return `<div class="item${s.id === V.rid ? ' on' : ''}" data-id="${s.id}"><div class="row"><span>${mark}${esc(roundLabel(s))} ` +
    `<span class="${s.side || ''}">${s.side || ''}</span> ${res}</span><span class="dim">${esc(s.side ? s.buy[s.side] : '')}</span></div>` +
    `<div class="sub">${esc(sub)}</div></div>`;
}

function left() {
  const el = $('left');
  document.querySelector('main').classList.toggle('noleft', false);
  if (V.mode === 'reads') { el.innerHTML = pane('Reads', '', readsList()); bindReads(); return; }
  if (V.mode === 'overlay' || V.mode === 'player') {
    el.innerHTML = pane('Plays', '', '<div class="list">' + playsList() + '</div>');
    el.querySelectorAll('[data-play]').forEach(d => d.onclick = () => { V.filter.play = V.filter.play === d.dataset.play ? '' : d.dataset.play; refresh(); });
    if (V.mode === 'player') {
      el.innerHTML = teamTable() + el.innerHTML;
      el.querySelectorAll('[data-play]').forEach(d => d.onclick = () => { V.filter.play = V.filter.play === d.dataset.play ? '' : d.dataset.play; refresh(); });
      el.querySelectorAll('[data-pl]').forEach(d => d.onclick = () => { V.filter.player = V.filter.player === d.dataset.pl ? '' : d.dataset.pl; refresh(); });
    }
    return;
  }
  const list = filtered();
  el.innerHTML = pane('Rounds', list.length, '<div class="list">' + list.map(x => roundItem(x)).join('') + '</div>');
  el.querySelectorAll('[data-id]').forEach(d => d.onclick = () => openRound(d.dataset.id));
}

// ── the team: who does what (layer 3's player cards, over all their T rounds) ─
const cardOf = id => (V.M.cards || []).find(c => c.player === id);
const pct = (k, n) => n ? Math.round(100 * k / n) + '%' : '-';
// ── their CT side (layer 3's ct_scout): where each one plays, the early grenades, retakes, what makes them rotate ─
const ctOn = () => V.filter.side === 'CT' && V.M.ct;
const ctPlayer = name => (V.M.ct.players || []).find(p => p.player === name);
function ctTable() {
  const rows = (V.M.team_players || []).map(p => {
    const c = ctPlayer(p.name) || {};
    return `<tr class="item${V.filter.player === p.steamid ? ' on' : ''}" data-pl="${p.steamid}"><td><span style="color:${teamColor(p.steamid)}">&#9679;</span> ${esc(p.name)}</td>` +
      `<td>${esc(c.anchor || c.usual || '-')}</td><td>${c.full ? pct(c.awp_full, c.full) : '-'}</td><td>${c.n ? pct(c.forward, c.n) : '-'}</td>` +
      `<td>${c.dies_first_of ? pct(c.dies_first, c.dies_first_of) : '-'}</td></tr>`;
  }).join('');
  return pane('Team', `their CT rounds: ${V.M.ct.rounds}`, `<table class="team"><tr><th></th><th title="the site he holds (or where he usually plays)">plays</th>` +
    '<th title="full buys with a sniper">AWP</th><th title="rounds he goes forward early (past the T entrances)">fwd</th>' +
    '<th title="rounds he is the first CT to die">1st death</th></tr>' + rows + '</table>');
}
function ctCard(id) {
  const tp = (V.M.team_players || []).find(q => q.steamid === id), c = tp && ctPlayer(tp.name);
  if (!c) return '';
  const top = a => (a || []).map(x => `${x.region} ${x.k}`).join(', ') || '-';
  const lines = [
    `${c.n} CT rounds. ${c.anchor ? `Holds ${c.anchor}` : `Plays ${c.usual || 'all over'}`} (${Object.entries(c.areas || {}).map(([k, v]) => `${k} ${v}`).join(', ')}).`,
    `Usual spots: ${top(c.spots)}. On pistols: ${top(c.pistol)}.`,
    `Sniper on ${c.awp_full} of ${c.full} full buys.`,
    `Goes forward in ${c.forward} (${pct(c.forward, c.n)}), at ${top(c.forward_at)}, about ${clockText(null, c.forward_t)}; died there ${c.forward_died}, killed ${c.forward_kills}.`,
    `First CT to die in ${c.dies_first} of ${c.dies_first_of}; mid duels won ${c.mid_won} of ${c.mid_duels}.`,
    ...(c.traits || []).map(t => t[0].toUpperCase() + t.slice(1) + '.'),
  ];
  const fwd = (c.forward_rounds || []).slice(0, 8).map(([rid, t]) => { const s = summary(rid);
    return s ? `<div class="item" data-go="${rid}" data-t="${t}"><span class="dim">${esc(roundLabel(s))} ${clockText(null, t)}</span></div>` : ''; }).join('');
  return `<h3 class="name" style="color:${teamColor(id)}">${esc(tp.name)} on CT</h3>` + lines.map(l => `<div class="note">${esc(l)}</div>`).join('') +
    (fwd ? `<h3>Forward, a few rounds</h3><div class="list">${fwd}</div>` : '');
}
function ctSummary() {
  const ct = V.M.ct, tot = ct.utility ? ct.utility.rounds : ct.main;
  const plants = (ct.plants || []).filter(x => x.site).map(x =>
    `<div class="note">${esc(x.site)}: planted on them ${x.planted} times; they went for the retake in ${x.retakes}, defused ${x.defused}, won ${x.ct_won} of those rounds.</div>`).join('');
  const early = ((ct.utility || {}).early || []).slice(0, V.M.view.lineups_drawn).map(u =>
    `<div class="row"><span><span style="color:${NADE_COLOR[u.kind]}">&#9679;</span> ${esc(u.kind)} ${esc(u.from)} to ${esc(u.region)}</span>` +
    `<span class="dim">${clockText(null, u.t)} · ${u.rounds}/${tot}</span></div><div class="sub" style="margin:-2px 0 4px 14px">${esc(u.thrower || '?')}</div>`).join('');
  const rot = (ct.triggers || []).map(x => {
    const real = x.p <= ct.rules.lean_p;
    return `<div class="note">After their ${x.kind === 'fight' ? 'first fight' : 'first grenade'} at ${esc(x.site)} (${x.n} rounds): rotated in ${x.rotated}, ` +
      `against ${x.before} in the ${ct.rules.trigger} s just before${real ? `: a reaction, about ${x.delay.toFixed(1)} s later` : ': no more than they drift anyway'}.</div>`;
  }).join('');
  return `<h3>Their CT side</h3><div class="note">${ct.rounds} CT rounds (${ct.main} with the usual five). Pick a player in the table for his card.</div>` +
    (plants ? '<h3>Plants against them (all CT rounds)</h3>' + plants : '') + (early ? '<h3>Their early grenades</h3><div class="list">' + early + '</div>' : '') +
    retakes(ct) + (rot ? '<h3>Rotations</h3>' + rot : '');
}
function retakes(ct) {
  return (ct.hits || []).map(h => `<h3>Retake ${esc(h.site)} (${h.n} plants, usual five only)</h3><div class="note">Went for the retake in ${h.retakes} (defused ${h.defused}), ` +
    (h.retake_delay != null ? `about ${Math.round(h.retake_delay)} s after the plant with ${(h.retake_men || 0).toFixed(1)} players. ` : '') + `In through ${(h.doors || []).map(d => `${d.region} ${d.k}`).join(', ')}.</div>` +
    `<div class="note">Who comes: ${(h.came || []).map(c => `${c.player} ${c.k}`).join(', ')}${(h.there || []).length ? `; already there: ${h.there.map(c => `${c.player} ${c.k}`).join(', ')}` : ''}.</div>`).join('');
}
// their early CT grenades on the map (everyone's, or one player's) as the replay's lineups, with in how many rounds
// (world space; the counts go into `tags`, the landings into `bodies`, for radar.js placeTags)
function drawCtUtility(name, tags, bodies) {
  ((V.M.ct.utility || {}).early || []).filter(u => !name || u.thrower === name).slice(0, V.M.view.lineups_drawn).forEach(u => {
    if (!u.throw || !u.land) return;
    drawLineupMark(u.kind, u.throw, u.land, u.rounds, tags, bodies);
  });
}
// one lineup (radar.js drawLineup; the landing alone when there is no usual throw spot) and its count as a chip
function drawLineupMark(kind, from, land, count, tags, bodies) {
  const S = RADAR.SCALE, col = NADE_COLOR[kind] || '#999', px = land[0] * S, py = land[1] * S;
  ctx.save(); ctx.globalAlpha = 0.9;
  const mark = (k, x, y, c) => drawSprite(markSprite(k, c, 13), x, y, 1);
  if (from) RADAR.drawLineup({ kind, throw: from, land }, col, mark); else mark(kind, px, py, col);
  ctx.restore();
  bodies.push([px, py]);
  chipTag(tags, px, py, String(count), col);
}

function teamTable() {
  if (ctOn()) return ctTable();
  const rows = (V.M.team_players || []).map(p => {
    const c = cardOf(p.steamid) || {};
    return `<tr class="item${V.filter.player === p.steamid ? ' on' : ''}" data-pl="${p.steamid}"><td><span style="color:${teamColor(p.steamid)}">&#9679;</span> ${esc(p.name)}</td>` +
      `<td>${pct(c.sniper, c.rounds)}</td><td>${pct(c.bomb, c.rounds)}</td><td>${pct(c.entry, c.rounds)}</td><td>${pct(c.lurk, c.rounds)}</td></tr>`;
  }).join('');
  return pane('Team', 'their T rounds', '<table class="team"><tr><th></th><th title="rounds holding a sniper">AWP</th>' +
    '<th title="rounds carrying the bomb">bomb</th><th title="rounds as the entry">entry</th><th title="rounds lurking">lurk</th></tr>' + rows + '</table>');
}
function playerCard(id) {
  if (ctOn()) return ctCard(id);
  const c = cardOf(id), p = (V.M.team_players || []).find(q => q.steamid === id);
  if (!c || !p) return '';
  const regions = o => Object.entries(o || {}).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([k, v]) => `${k} ${v}`).join(', ');
  const g = c.grenades || {};
  const lines = [
    `${c.rounds} T rounds. Kills ${c.kills}, deaths ${c.deaths}, alive at the end ${c.survived}.`,
    `Holds a sniper in ${c.sniper} of his ${c.rounds} T rounds (${pct(c.sniper, c.rounds)}, every buy counted); carries the bomb in ${c.bomb}.`,
    `Entry in ${c.entry} (${regions(c.entry_sites)}): died ${c.entry_died}, traded ${c.entry_traded}.`,
    `Lurks in ${c.lurk}${c.lurk ? ' (' + regions(c.lurk_regions) + ')' : ''}.`,
    `Opening duels: won ${c.opening_won} of ${c.opening}${(c.opening_at || []).length ? ', mostly ' + c.opening_at.map(o => `${o.region} ${o.won}/${o.n}`).join(', ') : ''}.`,
    `First to die in ${c.first_death}; dies most at ${(c.died_at || []).map(d => `${d.region} ${d.k}`).join(', ') || '-'}.`,
    `Grenades: ${['smoke', 'flash', 'molotov', 'he'].map(k => `${g[k] || 0} ${k}`).join(', ')}.`,
  ];
  const { rounds, spots } = hisGrenades(id);
  const lu = spots.map(q => { const o = mainOrigin(q.from); return `<div class="row"><span><span style="color:${NADE_COLOR[q.kind]}">&#9679;</span> ` +
    `${esc(q.kind)} ${o ? esc(regionAt(o.at[0], o.at[1]).replace(/^near /, '')) + (o.k < o.of ? ` (${o.k} of ${o.of})` : '') + ' to ' : ''}${esc(regionAt(q.x, q.y))}</span><span class="dim">${clockText(null, median(q.times))} · ${q.rounds.size}/${rounds}</span></div>`; }).join('');
  return sec('card', `<span class="swatch" style="background:${teamColor(id)}"></span> ${esc(p.name)}`, lines.map(l => `<div class="note">${esc(l)}</div>`).join('')) +
    (lu ? sec('nades', 'His grenades', `<div class="note">In 3 or more of his ${rounds} rounds here.</div><label class="check"><input type="checkbox" id="luShow"${V.tog.lineups ? ' checked' : ''}> Show on the map</label><div class="list">${lu}</div>`) : '');
}
// His tendencies against his teammates (layer 3's player_habits, both sides: stated plain, leaning faded and labelled),
// what his rounds can find, and his clutches (clutches.py: counts seen, never a habit; each one opens at its start)
function playerReads(id) {
  const c = cardOf(id), p = (V.M.team_players || []).find(q => q.steamid === id);
  if (!c || !p) return '';
  const items = (c.tendencies || []).map(t => {
    const text = t.text.startsWith(p.name + ' ') ? t.text.slice(p.name.length + 1) : t.text;
    return `<div class="note${t.level === 'leaning' ? ' lean' : ''}"><span class="${t.side}">${t.side}</span> ${esc(text[0].toUpperCase() + text.slice(1))}: ` +
      `${t.k} of ${t.n} (teammates ${t.others_k} of ${t.others_n})${t.level === 'leaning' ? ' <span class="leanTag">leaning</span>' : ''}</div>`;
  });
  const shown = 6, rest = items.slice(shown);   // stated first (the module sorts them); the rest folds away
  const tend = items.slice(0, shown).join('') + (rest.length ? `<details><summary class="dim">${rest.length} more</summary>${rest.join('')}</details>` : '');
  const d = c.detect, gap = s => d.gap[s] == null || d.gap[s] >= 1 ? null : Math.round(d.gap[s] * 100);
  const sides = d ? ['T', 'CT'].filter(s => d.rounds[s]).map(s => gap(s) == null ? `${s} too few rounds (${d.rounds[s]})`
    : `${s} about ${gap(s)} points (${d.rounds[s]} rounds)`) : [];
  const can = sides.length ? `<div class="note">His rounds find something he does in one round in ${Math.round(1 / d.share)} only when it is ` +
    `that much more often than his teammates: ${sides.join(', ')}. Not listed means not provable yet.</div>` : '';
  return sec('tend', 'Against his teammates', `${tend || '<div class="note">Nothing sets him apart from his teammates in these rounds.</div>'}${can}`, false) + clutchPanel(id, c.clutch);
}
function clutchPanel(id, k) {
  if (!k) return sec('clutch', 'Clutches', '<div class="note">No clutch in these demos.</div>', false, 0);
  const by = k.by.map(x => `${x.side} ${x.odds} ${x.won}/${x.n}`).join(', ');
  const seen = k.seen.map(x => `<div class="note">${esc(x.situation[0].toUpperCase() + x.situation.slice(1))}: ${esc(x.text)} ${x.k} of ${x.n}</div>`).join('');
  const list = k.list.map(x => { const s = summary(x.id);
    return s ? `<div class="item row" data-clutch="${x.id}" data-t="${x.t0}" title="open the round at the start of his clutch"><span>${esc(roundLabel(s))} ` +
      `<span class="${x.side}">${x.side}</span> ${x.odds}</span><span class="dim">${clockText(s, x.t0)} · ${esc(x.plan)} · ${x.won ? '<span class="win">W</span>' : '<span class="loss">L</span>'}</span></div>` : ''; }).join('');
  return sec('clutch', 'Clutches', `<div class="note">Won ${k.won} of ${k.n}: ${by} (won / played)</div>` +
    (seen ? '<div class="note">What he did, as seen (too few clutches to call a habit):</div>' + seen : '') +
    `<label class="check"><input type="checkbox" id="clutchOnly"${V.filter.clutch === id ? ' checked' : ''}> Only his clutch rounds, at the clutch start</label>` +
    `<div class="list">${list}</div>`, false, `${k.won}/${k.n}`);
}
// his grenades over the filtered rounds he played, by spot (the card's own list stops at three)
function hisGrenades(id) {
  const side = ctOn() ? 'CT' : 'T';            // a T card counts his T rounds, even with Side on both
  const mine = filtered().filter(s => s.side === side && s.coarse.players.some(p => p.steamid === id));
  const { spots } = spotsOf(mine, (kind, tn, s, who) => who === id && kind !== 'decoy');
  return { rounds: mine.length, spots: spots.filter(q => q.rounds.size >= 3).sort((a, b) => b.rounds.size - a.rounds.size) };
}
// on the map: from his usual throw spot to the landing, with how often
function drawLineups(id, tags, bodies) {
  hisGrenades(id).spots.slice(0, V.M.view.lineups_drawn).forEach(q => {      // his most used; the card lists them all
    const o = mainOrigin(q.from);                      // a minority origin is not "where he throws it from"
    drawLineupMark(q.kind, o && o.k >= o.of / 2 ? o.at : null, [q.x, q.y], q.rounds.size, tags, bodies);
  });
}

function playsList() {
  const counts = {};
  const keep = V.filter.play; V.filter.play = '';
  const pool = filtered(); V.filter.play = keep;
  const fam = {};
  pool.forEach(s => { if (!s.play) return; const k = familyOf(s.play), c = fam[k] = fam[k] || { n: 0, w: 0, plants: {}, names: new Set() };
    c.n++; c.w += s.won ? 1 : 0; c.names.add(s.play); const site = s.plant ? s.plant.site || '?' : 'none'; c.plants[site] = (c.plants[site] || 0) + 1; });
  const fams = Object.entries(fam).filter(([, c]) => c.names.size > 1).sort((a, b) => b[1].n - a[1].n).map(([name, c]) =>
    `<div class="item${V.filter.play === name ? ' on' : ''}" data-play="${esc(name)}"><div class="row"><b>${esc(name)}</b><span class="dim">${c.n}</span></div>` +
    `<div class="sub">all tempos · won ${c.w} of ${c.n} · plant ${Object.entries(c.plants).map(([k, v]) => `${k === 'none' ? 'none' : k} ${v}`).join(', ')}</div></div>`).join('');
  const tiny = V.M.view.play_min_n, unlabelled = pool.filter(s => !s.play).length;
  pool.forEach(s => { if (!s.play) return; const c = counts[s.play] = counts[s.play] || { n: 0, w: 0 }; c.n++; c.w += s.won ? 1 : 0; });
  const items = Object.entries(counts).sort((a, b) => b[1].n - a[1].n);
  const row = ([name, c]) =>
    `<div class="item${V.filter.play === name ? ' on' : ''}" data-play="${esc(name)}"><div class="row"><span>${esc(name)}</span>` +
    `<span class="dim">${c.n}</span></div><div class="sub">won ${c.w} of ${c.n}</div></div>`;
  const big = items.filter(([, c]) => c.n >= tiny), small = items.filter(([, c]) => c.n < tiny);
  if (!items.length) return '<div class="note">No plays in these rounds (plays are read on their T side only).</div>';
  const defs = '<div class="note"><a href="#" data-defs>What Fast, Default, Late, rush and "after ... first" mean</a></div>';
  return defs + (fams ? '<div class="note">By way in (every tempo together):</div>' + fams + '<div class="note">By tempo:</div>' : '') + big.map(row).join('') +
    (small.length ? `<details><summary class="dim">${small.length} plays seen under ${tiny} times</summary>${small.map(row).join('')}</details>` : '') +
    (unlabelled ? `<div class="note">${unlabelled} of these rounds have no play read.</div>` : '');
}

// what the map shows, as buttons: each one is its keyboard shortcut, so a click and a key do exactly the same
const SHOW = [['hud', 'Team lists', 'i'], ['trails', 'Trails', 't'], ['util', 'Grenades', 'y'], ['states', 'What they do', 's'],
  ['fog', 'Fog', 'f'], ['control', 'Area control', 'a'], ['callouts', 'Callouts', 'l'], ['hl', 'Highlights', 'j']];
// what the Layers menu offers in this mode: [label, on, key or '', what a click does]; a key's click is that key press,
// so the keyboard handler stays the one place a toggle is defined (fog's reset, its toast)
function layerItems() {
  const press = key => () => document.dispatchEvent(new KeyboardEvent('keydown', { key }));
  const callouts = ['Callouts', V.tog.callouts, 'l', press('l')];
  if (V.mode === 'round') return SHOW.filter(([k]) => k !== 'hl' || hasHl()).map(([k, label, key]) => [label, V.tog[k], key, press(key)]);
  if (V.mode === 'utility') return [callouts];
  const ov = V.ov, set = f => () => { f(); draw(); updateWhere(); saveHash(); };
  return [['Trails (last 15 s)', ov.trails, 't', press('t')], ['Density instead of dots', V.tog.heat, 'h', press('h')],
    ['Their grenades up at that moment', V.tog.util, 'y', press('y')], ["Each player's usual place", V.tog.modal, '', set(() => { V.tog.modal = !V.tog.modal; })],
    ['The other team', ov.enemies, '', set(() => { ov.enemies = !ov.enemies; })], callouts];
}
function renderLayers() {
  const items = layerItems();
  $('layersPop').innerHTML = '<div class="menu-head label">The map shows</div>' + items.map(([label, on, key], i) =>
    `<button data-li="${i}" class="${on ? 'on' : ''}" role="menuitemcheckbox" aria-checked="${!!on}">${esc(label)}<span class="key">${esc(key.toUpperCase())}</span></button>`).join('');
  $('layersPop').querySelectorAll('[data-li]').forEach(b => b.onclick = () => { items[+b.dataset.li][3](); renderLayers(); });
}
function syncShow() { if (!$('layersPop').hidden) renderLayers(); }

// the story's "now" follows playback in place (rebuilding the panel every frame swallowed clicks)
function liveStory() {
  const r = current(); if (V.mode !== 'round' || !r) return;
  const t = V.t;
  let now = null;
  document.querySelectorAll('#right .story [data-t]').forEach(d => { d.classList.remove('now'); if (+d.dataset.at <= t + 0.01) now = d; });
  if (now) now.classList.add('now');
}

function sideRound() {
  const r = current(), s = summary(V.rid), el = $('right');
  if (!s) { el.innerHTML = pane('Round', '', '<div class="note">Open a round from the list.</div>') + bookmarkPanel(); bindBookmarks(); return; }
  const plantT = s.plant ? s.plant.t : Infinity;
  const story = [...s.phases.map(p => ({ t: p.t, go: p.t, html: esc(p.label) })),
    ...(r ? r.kills.map(k => ({ t: k.t, go: k.t - 1.5, html: `<span class="dim">${esc(nameOf(r, k.attacker))} killed ${esc(nameOf(r, k.victim))}</span>` })) : [])]
    .sort((a, b) => a.t - b.t)
    .map(x => `<div class="item" data-t="${x.go}" data-at="${x.t}"><b>${x.t <= plantT ? clockText(null, x.t) : clockText(s, x.t)}</b>${x.html}</div>`).join('');
  const res = s.won == null ? '' : s.won ? '<span class="win">won</span>' : '<span class="loss">lost</span>';
  el.innerHTML = pane(`${esc(roundLabel(s))} <span class="${s.side || ''}">${s.side || ''}</span>`, `${res} ${esc(s.side ? s.buy[s.side] : '')}`,
    (hlOn() && (V.M.hl[V.rid] || []).length ? '<div class="rh" id="rhList" hidden></div>' : '') +
    `<div class="list story">${story}</div>`) + bookmarkPanel();
  el.querySelectorAll('.story [data-t]').forEach(d => d.onclick = () => seek(+d.dataset.t));
  if (r && hlOn()) HLV.bind(r, V.M.hl[V.rid] || [], $('rhList'));       // the list into the panel just written
  liveStory();
  bindBookmarks();
}

// at the moment shown, each of their players' places over the rounds on screen: "Krabeni: Ruins 31, Lower T 12 (of 74)"
function whereData() {
  const team = teamSet(), list = overlayRounds(), by = {}, names = {};
  let n = 0;
  list.forEach(s => {
    const a = anchorOf(s); if (a == null) return;
    const c = decodeCoarse(s.coarse), i = Math.round((a + V.ov.key) * c.hz);
    if (i < 0 || i >= c.n) return;
    n++;
    c.players.forEach(p => {
      if (!team.has(p.steamid)) return;
      names[p.steamid] = p.name;
      const place = p.A[i] ? regionAt(p.X[i], p.Y[i]).replace(/^near /, '') : 'dead';
      (by[p.steamid] = by[p.steamid] || {})[place] = (by[p.steamid][place] || 0) + 1;
    });
  });
  return { n, by, names };
}
// each player's most usual place at the moment, marked on the map with how often (not hidden players): a ring in his
// colour with the markers' dark rim, his name and count as a chip (world space; labels into `tags`)
function drawModal(tags, bodies) {
  const { n, by, names } = whereData(); if (!n) return;
  const at = name => { const r = (V.M.regions || []).find(q => q.name === name); return r ? r.at : null; };
  Object.entries(by).forEach(([id, places]) => {
    if (V.hidden.has(id) || (V.mode === 'player' && V.filter.player && id !== V.filter.player)) return;
    const tot = Object.values(places).reduce((a, b) => a + b, 0);
    const best = Object.entries(places).filter(([r]) => r !== 'dead').sort((a, b) => b[1] - a[1])[0];
    const xy = best && at(best[0]); if (!xy) return;
    const S = RADAR.SCALE, px = xy[0] * S, py = xy[1] * S, k = markerScale(), col = teamColor(id);
    ctx.beginPath(); ctx.arc(px, py, 12 * k, 0, Math.PI * 2);
    ctx.strokeStyle = '#0b0d10'; ctx.lineWidth = 5 * k; ctx.stroke(); ctx.strokeStyle = col; ctx.lineWidth = 3 * k; ctx.stroke();
    bodies.push([px, py]);
    chipTag(tags, px, py, `${names[id]} ${best[1]}/${tot}`, col);
  });
}
// the table follows the moment (timeline, keys, buttons), rebuilt at most every 150 ms
function renderWhere() { const box = $('whereBox'); if (box) { box.innerHTML = whereTable(); bindWhere(box); } }
function updateWhere() { clearTimeout(updateWhere.h); updateWhere.h = setTimeout(renderWhere, 150); }
function bindWhere(el) {
  el.querySelectorAll('[data-hide]').forEach(d => d.onclick = () => {
    const id = d.dataset.hide; V.hidden.has(id) ? V.hidden.delete(id) : V.hidden.add(id); renderWhere(); draw(); saveHash();
  });
}
function whereTable() {
  const { n, by, names } = whereData();
  if (!n) return '';
  const rows = Object.entries(by).map(([id, places]) => {
    const tot = Object.values(places).reduce((a, b) => a + b, 0);
    const dead = places.dead || 0, alive = tot - dead;
    const top = Object.entries(places).filter(([r]) => r !== 'dead').sort((a, b) => b[1] - a[1])
      .filter(([, k]) => k >= alive * V.M.view.where_min_share).slice(0, 4);
    return `<div class="item row${V.hidden.has(id) ? ' off' : ''}" data-hide="${id}" title="click to hide or show him on the map"><span style="color:${teamColor(id)}">${esc(names[id])}</span>` +
      `<span class="dim">${top.map(([r, k]) => `${esc(r)} ${k}`).join(', ') || '-'}${dead ? ` · dead ${dead}` : ''} <span title="rounds he played of these">(of ${tot})</span></span></div>`;
  }).join('');
  return `<div class="note">Over ${n} rounds at this moment. Click a name to hide him on the map.</div><div class="list where">${rows}</div>`;
}

function sideOverlay() {
  const el = $('right'), ov = V.ov, list = overlayRounds();
  const al = (v, l) => `<option value="${v}"${ov.align === v ? ' selected' : ''}>${l}</option>`;
  const head = V.mode === 'reads' ? 'Read' : V.mode === 'player' ? 'Player' : 'Overlay';
  el.innerHTML = pane(head, `${list.length} rounds`, '') +
    (V.mode === 'player' && V.filter.player ? playerCard(V.filter.player) + playerReads(V.filter.player) : V.mode === 'player' && ctOn() ? sec('ct', 'Their CT side', ctSummary()) : '') +
    (V.mode === 'player' && !V.filter.player && !ctOn() ? '<div class="note" style="padding:0 12px">Pick a player in the team table for his card.</div>' : '') +
    (V.filter.play && V.mode !== 'reads' ? sec('play', 'Play', playCard(V.filter.play)) : '') +
    sec('moment', 'Moment', `<div class="field"><span>Align to</span><select id="ovAlign">${al('freeze', 'round start')}${al('contact', 'first contact')}${al('plant', 'the plant')}` +
      (V.mode === 'reads' ? al('read', 'the cue') : '') + (V.filter.clutch ? al('clutch', 'his clutch start') : '') + '</select></div>' +
      '<div class="choices">' + [15, 25, 45].map(k => `<button class="btn${V.ov.key === k ? ' on' : ''}" data-key="${k}">${V.ov.align === 'freeze' ? clockText(null, k) : '+' + k + ' s'}</button>`).join('') + '</div>' +
      `<div class="choices"><button class="btn" data-preset="A" title="10 s after the plant">${V.filter.side === 'CT' ? 'Their retake A' : 'Post-plant A'}</button>` +
      `<button class="btn" data-preset="B" title="10 s after the plant">${V.filter.side === 'CT' ? 'Their retake B' : 'Post-plant B'}</button>` +
      '<button class="btn" data-preset="CT" title="1:40 on the clock">Their CT setup</button></div>' +
      '<div class="note">Drag the timeline to move the moment. Hover a round to pick it out; click it to open it there.</div>') +
    sec('where', 'Where they are', `<div id="whereBox">${whereTable()}</div>`) +
    sec('rounds-' + V.mode, 'Rounds', '<div class="list">' + list.map(x => roundItem(x, readMark(x))).join('') + '</div>', V.mode === 'reads', list.length) + bookmarkPanel();
  bindWhere(el);
  el.querySelectorAll('[data-go]').forEach(d => d.onclick = () => openRound(d.dataset.go, Math.max(0, +d.dataset.t - 3)));
  el.querySelectorAll('[data-clutch]').forEach(d => d.onclick = () => openRound(d.dataset.clutch, +d.dataset.t));
  if ($('clutchOnly')) $('clutchOnly').onchange = e => {
    V.filter.clutch = e.target.checked ? V.filter.player : '';
    if (V.filter.clutch) { V.filter.side = ''; V.ov.align = 'clutch'; V.ov.key = 0; }   // his clutches are on both sides
    else if (V.ov.align === 'clutch') { V.ov.align = 'freeze'; V.ov.key = 25; }
    refresh();
  };
  if ($('luShow')) $('luShow').onchange = e => { V.tog.lineups = e.target.checked; draw(); };
  $('ovAlign').onchange = e => { V.ov.align = e.target.value; V.ov.key = e.target.value === 'freeze' ? 25 : 0; layout(); draw(); saveHash(); };
  el.querySelectorAll('[data-key]').forEach(b => b.onclick = () => { V.ov.key = +b.dataset.key; draw(); updateWhere(); saveHash(); });
  el.querySelectorAll('[data-preset]').forEach(b => b.onclick = () => {
    const k = b.dataset.preset;
    if (k === 'CT') { V.filter.side = 'CT'; V.filter.site = ''; V.ov.align = 'freeze'; V.ov.key = 15; }
    else { V.filter.site = k; V.ov.align = 'plant'; V.ov.key = 10; if (!V.filter.side) V.filter.side = 'T'; }
    refresh();                                     // Side and Play stay as chosen: on their CT this is their retake
  });
  el.querySelectorAll('[data-id]').forEach(d => {
    d.onmouseenter = () => { V.hover = d.dataset.id; draw(); };
    d.onmouseleave = () => { V.hover = null; draw(); };
    d.onclick = () => { const s = summary(d.dataset.id), a = anchorOf(s); openRound(d.dataset.id, Math.max(0, (a || 0) + V.ov.key)); };
  });
  bindBookmarks();
}

function sideUtility() {
  const el = $('right'), u = V.util;
  el.innerHTML = pane('Utility', `${filtered().length} rounds`, '') + sec('kinds', 'Grenades', Object.keys(u.kinds).map(k =>
    `<label class="check"><input type="checkbox" data-kind="${k}"${u.kinds[k] ? ' checked' : ''}> ` +
    `<span class="swatch" style="background:${NADE_COLOR[k]}"></span> ${k}</label>`).join('') +
    `<div class="field"><span>From <input id="uFrom" type="number" min="0" max="115" value="${u.from}" style="width:56px"> to ` +
    `<input id="uTo" type="number" min="0" max="160" value="${u.to}" style="width:56px"> s after the start</span></div>` +
    '<div class="note">Only their grenades, on the side chosen (both: each round\'s own side). The timeline moves the end.</div>') +
    sec('spot', 'Spot', '<div id="uSpot" class="note">Click a number on the map.</div>') + bookmarkPanel();
  el.querySelectorAll('[data-kind]').forEach(c => c.onchange = () => { V.util.kinds[c.dataset.kind] = c.checked; draw(); });
  $('uFrom').onchange = e => { V.util.from = +e.target.value; draw(); };
  $('uTo').onchange = e => { V.util.to = Math.max(V.util.from, +e.target.value || 0); e.target.value = V.util.to; draw(); };
  bindBookmarks();
}

function readMark(s) {
  if (V.mode !== 'reads' || !V.ov.read) return '';
  const q = V.ov.read.rounds.find(q => q.id === s.id), same = q && q.answer === V.ov.read.answer;
  return `<span style="color:${same ? '#ffd166' : '#ff4fd8'}" title="${esc(q ? q.answer : '')}">&#9679;</span> `;
}

// ── reads ────────────────────────────────────────────────────────────────────
function readsList() {
  const reads = V.M.reads || [];
  if (V.filter.side === 'CT') return '<div class="note">Reads are about their T side (what the CTs facing them can see or hear). Set Side to their T, or open Player for their CT side.</div>';
  if (!reads.length) return '<div class="note">No tell engine file in this build (python -m src.layer3_reads.tells, then --tells).</div>';
  const split = c => Object.entries(c).map(([k, v]) => `${({ none: 'no plant', same: 'that site', other: 'other site' })[k] || k} ${v}`).join(' · ');      // keys differ per question (A/B, same/other site)
  // tendencies: where they go by buy, for them and for the teams they played (the same question, the same rounds' kind)
  const buys = ['pistol', 'eco', 'force', 'full'].map(b => reads.find(x => x.family === 'buy' && x.variant === b)).filter(Boolean);
  const share = (c, k) => { const n = (c.A || 0) + (c.B || 0) + (c.none || 0); return n ? Math.round(100 * (c[k] || 0) / n) + '%' : '-'; };
  const tend = buys.length ? '<h3>Tendencies: where they plant</h3><table class="reads"><tr><th>buy</th><th>A</th><th>B</th><th>none</th><th>rounds</th></tr>' +
    buys.map(x => `<tr class="item" data-read="${reads.indexOf(x)}"><td>${esc(x.variant)}</td><td>${share(x.counts, 'A')}</td><td>${share(x.counts, 'B')}</td>` +
      `<td>${share(x.counts, 'none')}</td><td>${x.n}</td></tr>` +
      (x.field && x.field.counts ? `<tr class="dim"><td>others</td><td>${share(x.field.counts, 'A')}</td><td>${share(x.field.counts, 'B')}</td>` +
        `<td>${share(x.field.counts, 'none')}</td><td>${x.field.n}</td></tr>` : '')).join('') + '</table>' : '';
  // cues: something the CTs can see or hear, then what followed; strongest first, the field beside each
  // ranked by what the cue adds over their own habit: the shrunk rate minus how often they plant there anyway
  const LIFT = V.M.view.read_lift, lift = x => (x.shrunk || 0) - (x.base || 0);
  const cues = reads.filter(x => x.family !== 'buy' && x.n >= V.M.view.read_min_n).sort((a, b) => lift(b) - lift(a));
  const strong = cues.filter(x => lift(x) >= LIFT), weak = cues.filter(x => lift(x) < LIFT);
  const item = x => {
    // per plant on both sides: what the team-vs-field test compares
    const f = x.field || {}, other = f.planted ? `others ${f.k}/${f.planted}` : 'others: none';
    return `<div class="item${V.ov.read === x ? ' on' : ''}" data-read="${reads.indexOf(x)}"><div class="row"><b>${x.k}/${x.n} rounds</b>` +
      `<span class="dim">per plant: theirs ${x.k}/${x.planted || x.n}, ${esc(other)}${f.differs ? ' · differs' : ''}</span></div>` +
      `<div class="sub"><b style="color:var(--text)">+${Math.round(100 * lift(x))} pts</b> over their usual ${Math.round(100 * (x.base || 0))}% of rounds` +
      (x.delay ? ` · plant about ${Math.round(x.delay[1])} s after the cue${x.delay[1] < 20 ? ' (late: little time to act)' : ''}` : '') + '</div>' +
      `<div class="sub">${esc(x.sentence || x.variant)}</div>` +
      `<div class="sub">${esc(split(x.counts || {}))}</div></div>`;
  };
  return '<div class="note">Over all their T rounds in these matches: the filters do not change the reads.</div>' +
    tend + `<h3>Cues (${strong.length})</h3><div class="note">What the CTs can see or hear, then where the bomb went. ` +
    'Ranked by how much the cue adds over where they plant anyway, with how long before the plant it comes. "others": the teams they played. ' +
    'Open one to see its rounds: yellow went its way, magenta did not.</div>' +
    '<div class="list">' + (strong.map(item).join('') || '<div class="note">None strong enough.</div>') + '</div>' +
    (weak.length ? `<details><summary class="dim">${weak.length} weaker cues (adding under ${Math.round(LIFT * 100)} points over their habit)</summary>` +
      '<div class="list">' + weak.map(item).join('') + '</div></details>' : '');
}
function bindReads() {
  $('left').querySelectorAll('[data-read]').forEach(d => d.onclick = () => {
    V.ov.read = V.M.reads[+d.dataset.read]; V.ov.align = 'read'; V.ov.key = 0; layout(); draw(); saveHash();
  });
}

// ── bookmarks and notes (kept in this browser) ───────────────────────────────
const storeKey = () => 'coravela.viewer.' + (V.M.team.short || '') + '.' + V.M.map;
function loadStore() {
  try { const s = JSON.parse(localStorage.getItem(storeKey()) || '{}'); V.bookmarks = s.bookmarks || []; V.marks = s.marks || []; } catch (e) { V.bookmarks = []; }
}
function saveStore() {
  try { localStorage.setItem(storeKey(), JSON.stringify({ bookmarks: V.bookmarks, marks: V.marks })); } catch (e) { toast('Bookmarks could not be saved in this browser'); }
}
function bookmarkPanel() {
  return sec('bm', 'Bookmarks', '<div class="list bm">' + (V.bookmarks.map((b, i) =>
    `<div class="item" data-bm="${i}"><div class="row"><span>${esc(b.caption || '(no caption)')}</span><span class="dim" data-del="${i}" title="Remove">&#10005;</span></div>` +
    `<div class="sub">${esc(b.label)}</div></div>`).join('') || '<div class="note">Press B to bookmark this moment.</div>') + '</div>', false, V.bookmarks.length || '');
}
function bindBookmarks() {
  document.querySelectorAll('[data-bm]').forEach(d => d.onclick = e => {
    if (e.target.dataset.del != null) { V.bookmarks.splice(+e.target.dataset.del, 1); saveStore(); layout(); return; }
    restore(V.bookmarks[+d.dataset.bm].state);
  });
}
function bookmark() {
  const caption = prompt('Caption for this bookmark');
  if (caption === null) return;
  const s = summary(V.rid);
  const label = V.mode === 'round' && s ? `${roundLabel(s)} ${clockText(s, V.t)}` : `${V.mode} · ${overlayRounds().length} rounds · ${$('clock').textContent}`;
  V.bookmarks.push({ caption, label, state: stateObj() });
  saveStore(); layout(); toast('Bookmarked');
}

// ── links: every view is a URL ───────────────────────────────────────────────
function stateObj() {
  return { m: V.mode, r: V.rid, t: Math.round(V.t * 10) / 10, f: { ...V.filter }, k: V.ov.key, a: V.ov.align,
    rd: V.ov.read ? V.M.reads.indexOf(V.ov.read) : -1, s: V.sel, ink: JSON.parse(JSON.stringify(V.ink)),
    v: JSON.parse(JSON.stringify({ u: V.util, e: V.ov.enemies, tr: V.ov.trails, g: V.tog, z: V.view, h: [...V.hidden] })) };
}
function hashNow() {
  const st = stateObj(), q = new URLSearchParams();
  q.set('m', st.m); if (st.r) q.set('r', st.r); q.set('t', st.t); q.set('k', st.k);
  if (st.a !== 'read' || st.m === 'reads') q.set('a', st.a);
  Object.entries(st.f).forEach(([k, v]) => { if (v !== '') q.set('f_' + k, v); });
  if (st.rd >= 0 && st.m === 'reads') q.set('rd', st.rd); if (st.s) q.set('s', st.s);
  q.set('v', JSON.stringify(st.v));
  return '#' + q.toString();
}
function saveHash(now = false) {
  clearTimeout(saveHash.h);              // browsers throttle replaceState: passive saves wait for the view to settle
  if (now) history.replaceState(null, '', hashNow());
  else saveHash.h = setTimeout(() => history.replaceState(null, '', hashNow()), 150);
}
function readHash() {
  const q = new URLSearchParams(location.hash.slice(1));
  if (!q.has('m')) return null;
  const f = {};
  for (const k of Object.keys(V.filter)) f[k] = q.get('f_' + k) || '';
  // a round is its id, or its report key "demo stem:round" (the coach brief's links: it does not know the ids)
  const r = q.get('r');
  return { m: q.get('m'), r: (V.M.byKey && V.M.byKey[r]) || r, t: +q.get('t') || 0, f, k: +q.get('k') || 0, a: q.get('a') || 'freeze',
    rd: q.has('rd') ? +q.get('rd') : -1, s: q.get('s'), v: (() => { try { return JSON.parse(q.get('v') || 'null'); } catch (e) { return null; } })() };
}
function restore(st) {
  V.filter = { ...V.filter, ...st.f }; V.ov.key = st.k; V.ov.align = st.a;
  V.ov.read = st.rd >= 0 ? V.M.reads[st.rd] : null; V.ink = st.ink ? JSON.parse(JSON.stringify(st.ink)) : V.ink;
  if (st.v) {
    if (st.v.u) V.util = { ...V.util, ...st.v.u, kinds: { ...V.util.kinds, ...(st.v.u.kinds || {}) } };
    if (st.v.e != null) V.ov.enemies = st.v.e; if (st.v.tr != null) V.ov.trails = st.v.tr;
    if (st.v.g) V.tog = { ...V.tog, ...st.v.g }; if (st.v.z) V.view = { ...V.view, ...st.v.z };
    V.hidden = new Set(st.v.h || []);
  }
  if (st.m === 'round' && st.r && V.M.byId[st.r]) { openRound(st.r, st.t).then(() => { V.sel = st.s || null; draw(); sideRound(); }); }
  else { V.mode = st.m; layout(); draw(); }
  saveHash();
}
function copyLink() {
  saveHash(true);
  const url = location.href;
  (navigator.clipboard ? navigator.clipboard.writeText(url) : Promise.reject()).then(() => toast('Link copied'), () => prompt('Copy this link', url));
}

// ── drawing ──────────────────────────────────────────────────────────────────
let stroke = null;
function setTool(tool) {
  V.tool = tool; $('stage').classList.toggle('drawing', tool !== 'none'); $('btnDraw').classList.toggle('on', tool !== 'none');
  document.querySelectorAll('#drawbar [data-tool]').forEach(b => b.classList.toggle('on', b.dataset.tool === tool));
}
function drawInk() {
  // a drawing belongs where it was made: a round's for 5 s from its moment, another view's while that view is open
  const now = V.t, live = V.ink.filter(s => s.m !== V.mode ? false : V.mode !== 'round' ? true
    : s.r === V.rid && now >= s.t0 - 0.05 && now <= s.t0 + 5);
  // repainted only when what it shows changed: clearing it every frame made the browser recomposite a second
  // full-size layer on every frame of playback
  const key = stroke ? null : [ink.width, ink.height, BOX.key, V.view.zoom, V.view.px, V.view.py, V.ink.length, ...live.map(s => V.ink.indexOf(s))].join();
  if (key !== null && key === drawInk.key) return;
  drawInk.key = key;
  ictx.setTransform(DPR, 0, 0, DPR, 0, 0); ictx.clearRect(0, 0, W, H);
  (stroke ? [...live, stroke] : live).forEach(s => inkShape(ictx, s, toScreen));
}
function inkShape(g, s, map) {
  g.strokeStyle = s.color; g.fillStyle = s.color; g.lineWidth = 3; g.lineCap = 'round'; g.lineJoin = 'round';
  const pts = s.pts.map(([x, y]) => map(x, y));
  if (s.tool === 'pen' && pts.length > 1) { g.beginPath(); pts.forEach(([x, y], i) => i ? g.lineTo(x, y) : g.moveTo(x, y)); g.stroke(); }
  if ((s.tool === 'arrow' || s.tool === 'circle') && pts.length > 1) {
    const [a, b] = [pts[0], pts[pts.length - 1]];
    if (s.tool === 'circle') { g.beginPath(); g.arc(a[0], a[1], Math.hypot(b[0] - a[0], b[1] - a[1]), 0, Math.PI * 2); g.stroke(); }
    else {
      g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.stroke();
      const ang = Math.atan2(b[1] - a[1], b[0] - a[0]);
      g.beginPath(); g.moveTo(b[0], b[1]); g.lineTo(b[0] - 12 * Math.cos(ang - 0.45), b[1] - 12 * Math.sin(ang - 0.45));
      g.lineTo(b[0] - 12 * Math.cos(ang + 0.45), b[1] - 12 * Math.sin(ang + 0.45)); g.closePath(); g.fill();
    }
  }
  if (s.tool === 'text' && s.text) {
    g.font = `bold 15px ${FONT}`; g.lineWidth = 4; g.strokeStyle = 'rgba(0,0,0,0.8)'; g.textAlign = 'left';
    g.strokeText(s.text, pts[0][0], pts[0][1]); g.fillText(s.text, pts[0][0], pts[0][1]);
  }
}
ink.addEventListener('pointerdown', e => {
  if (V.tool === 'none') return;
  const r = ink.getBoundingClientRect(), p = toRadar(e.clientX - r.left, e.clientY - r.top);
  if (V.tool === 'text') {
    const text = prompt('Text'); if (text) { V.ink.push({ tool: 'text', color: V.color, pts: [p], text, t0: V.t, m: V.mode, r: V.rid }); drawInk(); saveHash(); }
    return;
  }
  stroke = { tool: V.tool, color: V.color, pts: [p], t0: V.t, m: V.mode, r: V.rid };
  ink.setPointerCapture(e.pointerId);
});
ink.addEventListener('pointermove', e => {
  if (!stroke) return;
  const r = ink.getBoundingClientRect(); stroke.pts.push(toRadar(e.clientX - r.left, e.clientY - r.top)); drawInk();
});
ink.addEventListener('pointerup', () => { if (stroke && stroke.pts.length > 1) V.ink.push(stroke); stroke = null; drawInk(); });

// ── export: an image, a clip ─────────────────────────────────────────────────
function captionText() {
  const s = summary(V.rid);
  if (V.mode === 'round' && s) return `${V.M.team.short || ''} ${roundLabel(s)} · ${clockText(s, V.t)}`;
  const f = Object.entries(V.filter).filter(([, v]) => v !== '').map(([k, v]) => k === 'demo' ? demoLabel(+v) : v).join(', ');
  return `${V.M.team.short || ''} · ${f || 'all rounds'} · n=${overlayRounds().length} · ${$('clock').textContent}`;
}
function composite(scale = 2) {
  const out = document.createElement('canvas');
  out.width = Math.round(W * scale); out.height = Math.round(H * scale) + 34 * scale;
  const g = out.getContext('2d');
  g.fillStyle = '#0b0d10'; g.fillRect(0, 0, out.width, out.height);
  g.drawImage(cv, 0, 0, out.width, out.height - 34 * scale); g.drawImage(ink, 0, 0, out.width, out.height - 34 * scale);
  g.fillStyle = '#e6e8ec'; g.font = `${14 * scale}px ${FONT}`; g.textAlign = 'left';
  g.fillText(captionText(), 10 * scale, out.height - 11 * scale);
  return out;
}
function download(blob, name) {
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}
const fileStem = () => captionText().replace(/[^A-Za-z0-9]+/g, '_').replace(/^_|_$/g, '').slice(0, 80);
// drawn again at twice the screen's resolution, not an enlarged copy of the screen
function exportPng() {
  const keep = DPR, hi = Math.max(2, keep);
  DPR = hi;
  for (const c of [cv, ink]) { c.width = Math.round(W * hi); c.height = Math.round(H * hi); }
  drawInk.key = undefined;
  draw();
  const out = composite(hi);
  DPR = keep; resize();
  out.toBlob(b => { download(b, fileStem() + '.png'); toast('Image saved'); });
}

let rec = null, recCanvas = null, recCtx = null;
function exportClip() {
  if (V.recording) { stopRecording(); return; }
  if (V.mode !== 'round' || !current()) { toast('Clips are made from a round: open one first'); return; }
  if (!window.MediaRecorder) { toast('This browser cannot record clips'); return; }
  const start = Math.max(0, V.t - 5), stop = Math.min(summary(V.rid).end, V.t + 10);
  recCanvas = document.createElement('canvas'); recCanvas.width = Math.round(W * 1.5); recCanvas.height = Math.round(H * 1.5) + 50;
  recCtx = recCanvas.getContext('2d');
  const chunks = [], stream = recCanvas.captureStream(30);
  rec = new MediaRecorder(stream, { mimeType: MediaRecorder.isTypeSupported('video/webm;codecs=vp9') ? 'video/webm;codecs=vp9' : 'video/webm' });
  rec.ondataavailable = e => e.data.size && chunks.push(e.data);
  rec.onstop = () => { download(new Blob(chunks, { type: 'video/webm' }), fileStem() + '.webm'); toast('Clip saved'); };
  V.clipStop = stop; V.t = start; V.recording = true; V.playing = true; playButton(); rec.start();
  toast(`Recording ${Math.round(stop - start)} s at x${V.speed}...`);
}
function recordFrame() {
  if (!recCtx) return;
  recCtx.fillStyle = '#0b0d10'; recCtx.fillRect(0, 0, recCanvas.width, recCanvas.height);
  recCtx.drawImage(cv, 0, 0, recCanvas.width, recCanvas.height - 50); recCtx.drawImage(ink, 0, 0, recCanvas.width, recCanvas.height - 50);
  recCtx.fillStyle = '#e6e8ec'; recCtx.font = `22px ${FONT}`; recCtx.fillText(captionText(), 14, recCanvas.height - 16);
  if (V.t >= V.clipStop) stopRecording();
}
function stopRecording() { if (!V.recording) return; V.recording = false; V.playing = false; playButton(); if (rec && rec.state !== 'inactive') rec.stop(); }

// ── keyboard and mouse ───────────────────────────────────────────────────────
const HELP = [
  ['Watch', [['Space', 'play / pause'], ['Left / Right', 'step one sample (Shift: 1 s, Ctrl: 5 s)'], ['Up / Down', 'faster / slower'],
    ['N / Shift+N', 'next / previous round'], ['R O U', 'round, overlay, utility'], ['Scroll / drag', 'zoom / pan the map; double-click resets']]],
  ['Jump to', [['K / Shift+K', 'next / previous kill'], ['C', 'first contact'], ['E', 'next hit (commit, other site, re-hit)'], ['P', 'the plant'],
    ['G', 'next grenade'], ['D', 'round end'], ['Home', 'round start'], ['X', 'overlay: next anchor (start, contact, plant)']]],
  ['Players', [['Click', 'a player on the map or in the team lists follows him; a kill in the feed jumps to it'], ['1-5', 'select a player of their team'],
    ['0', 'clear the selection']]],
  ['The map (Layers)', [['I', 'team lists, scorebug'], ['T', 'trails'], ['Y', 'grenades on the map'], ['S', 'what each player is doing (words)'],
    ['F', 'fog of war for the side in view (V swaps): where it thinks the enemies are; enemies shown only when spotted or fighting'],
    ['Shift+F', 'with the true positions faint'], ['V', 'switch side: T view / CT view'], ['A', 'area control'], ['L', 'callouts (place names)'],
    ['J', 'highlights (built with --highlights): the signs\' grenades, kills, sightings, sounds and moves, listed in the round panel with Focus'],
    ['H', 'overlay: density instead of dots']]],
  ['Keep and share', [['B', 'bookmark this moment'], ['W', 'draw (Esc to stop)'], ['Ctrl+Z', 'undo drawing'], ['Ctrl+Backspace', 'clear drawing'],
    ['Ctrl+C', 'copy a link to this moment'], ['Ctrl+E', 'save an image'], ['Ctrl+Shift+E', 'save a 15 s clip'], ['?', 'this help']]]];

document.addEventListener('keydown', e => {
  if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT' || e.target.tagName === 'TEXTAREA') return;
  const k = e.key, ctrl = e.ctrlKey || e.metaKey;
  if (ctrl && (k === 'c' || k === 'C')) { if (!window.getSelection().toString()) { e.preventDefault(); copyLink(); } return; }
  if (ctrl && (k === 'e' || k === 'E')) { e.preventDefault(); e.shiftKey ? exportClip() : exportPng(); return; }
  if (ctrl && (k === 'z' || k === 'Z')) { e.preventDefault(); V.ink.pop(); drawInk(); return; }
  if (ctrl && k === 'Backspace') { e.preventDefault(); V.ink = []; drawInk(); return; }
  if (ctrl && (k === 'ArrowRight' || k === 'ArrowLeft') && V.mode === 'round') { e.preventDefault(); seek(V.t + (k === 'ArrowRight' ? 5 : -5)); return; }
  if (ctrl || e.altKey) return;
  const r = current(), step = e.shiftKey ? 1 : 1 / 8;
  const act = {
    ' ': togglePlay, ArrowRight: () => V.mode === 'round' ? seek(V.t + step) : setTimelineValue(tlValue() + 1),
    ArrowLeft: () => V.mode === 'round' ? seek(V.t - step) : setTimelineValue(tlValue() - 1),
    ArrowUp: () => { V.speed = SPEEDS[Math.min(SPEEDS.length - 1, SPEEDS.indexOf(V.speed) + 1)]; playButton(); },
    ArrowDown: () => { V.speed = SPEEDS[Math.max(0, SPEEDS.indexOf(V.speed) - 1)]; playButton(); },
    k: () => jump('kill', 1), K: () => jump('kill', -1), c: () => jump('contact', 1), C: () => jump('contact', 1),
    e: () => jump('execute', 1), p: () => jump('plant', 1), g: () => jump('grenade', 1), d: () => jump('end', 1),
    Home: () => seek(0), n: () => stepRound(1), N: () => stepRound(-1),
    r: () => setMode('round'), o: () => setMode('overlay'), u: () => setMode('utility'),
    t: () => { V.tog.trails = !V.tog.trails; V.ov.trails = V.tog.trails; draw(); },
    y: () => { V.tog.util = !V.tog.util; draw(); },
    i: () => { V.tog.hud = !V.tog.hud; draw(); },
    s: () => { V.tog.states = !V.tog.states; draw(); if (V.mode === 'round') sideRound(); },
    v: () => { V.tog.persp = V.tog.persp === 'T' ? 'CT' : 'T'; toast((V.tog.fog ? 'Fog: ' : 'Next fog view: ') + V.tog.persp + ' side'); draw(); },
    f: () => { V.tog.fog = !V.tog.fog; V.tog.ghosts = false; toast(V.tog.fog ? `Fog of war, ${V.tog.persp} side: tinted where it thinks enemies are, dark where it knows none are` : 'Fog off'); draw(); },
    F: () => { V.tog.fog = true; V.tog.ghosts = !V.tog.ghosts; draw(); },
    a: () => { V.tog.control = !V.tog.control; draw(); },
    l: () => { V.tog.callouts = !V.tog.callouts; draw(); },
    j: () => { if (!hasHl()) return; V.tog.hl = !V.tog.hl; if (V.mode === 'round') sideRound(); draw(); },
    h: () => { V.tog.heat = !V.tog.heat; if (V.mode !== 'round') { layout(); draw(); } }, b: bookmark, w: () => setTool(V.tool === 'none' ? 'arrow' : 'none'),
    Escape: () => { closePops(); if (V.tool !== 'none') setTool('none'); else if ($('help').hidden === false) $('help').hidden = true; },
    x: () => { const order = ['freeze', 'contact', 'plant']; V.ov.align = order[(order.indexOf(V.ov.align) + 1) % 3]; V.ov.key = V.ov.align === 'freeze' ? 25 : 0; layout(); draw(); },
    '?': () => { $('help').hidden = !$('help').hidden; },
    0: () => { V.sel = null; draw(); liveStory(); },
  };
  if (/^[1-5]$/.test(k) && r && V.mode === 'round') {
    const s = summary(V.rid), side = s && s.side ? s.side : 'T', mine = r.players.filter(p => p.side === side);
    const p = mine[+k - 1]; if (p) { V.sel = p.slot; draw(); liveStory(); } e.preventDefault(); return;
  }
  if (act[k]) { e.preventDefault(); act[k](); syncShow(); saveHash(); }
});

function setMode(m) {
  stopRecording();
  if (m === 'round' && (!V.rid || !passes(summary(V.rid)))) { const first = filtered()[0]; if (first) { openRound(first.id); return; } }
  V.mode = m; V.playing = false; if (m !== 'reads' && V.ov.align === 'read') V.ov.align = 'freeze'; layout(); draw(); saveHash(); }

// the map may not leave the stage: at most half of it off any edge
function clampPan() {
  const s = fit() * 1024, mx = Math.max(0, (s - W) / 2 + W / 2), my = Math.max(0, (s - H) / 2 + H / 2);
  V.view.px = Math.max(-mx, Math.min(mx, V.view.px)); V.view.py = Math.max(-my, Math.min(my, V.view.py));
}
ink.addEventListener('wheel', e => { e.preventDefault(); cv.dispatchEvent(new WheelEvent('wheel', e)); }, { passive: false });   // zoom while drawing
cv.addEventListener('wheel', e => {
  e.preventDefault();
  const r = cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top, before = toRadar(mx, my);
  V.view.zoom = Math.max(1, Math.min(4, V.view.zoom * (e.deltaY < 0 ? 1.15 : 1 / 1.15)));
  const [ax, ay] = toScreen(before[0], before[1]); V.view.px += mx - ax; V.view.py += my - ay;
  clampPan(); draw();
}, { passive: false });
let drag = null;
cv.addEventListener('pointerdown', e => { drag = { x: e.clientX, y: e.clientY, px: V.view.px, py: V.view.py, moved: false }; });
window.addEventListener('pointermove', e => {
  if (!drag) return;
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  if (Math.abs(dx) + Math.abs(dy) > 4) drag.moved = true;
  if (drag.moved) { V.view.px = drag.px + dx; V.view.py = drag.py + dy; clampPan(); draw(); }
});
window.addEventListener('pointerup', e => {
  if (drag && !drag.moved) clickMap(e);
  drag = null;
});
cv.addEventListener('mousemove', e => {
  const tip = $('tip'), r = current();
  if (V.mode !== 'round' || !r || drag) { tip.style.display = 'none'; return; }
  const b = cv.getBoundingClientRect(), mx = e.clientX - b.left, my = e.clientY - b.top, t = V.t;
  const hit = hitAt(mx, my);
  cv.style.cursor = hit ? 'pointer' : '';
  if (hit) { tip.textContent = hit.tip; tip.style.left = (mx + 14) + 'px'; tip.style.top = (my + 10) + 'px'; tip.style.display = 'block'; return; }
  const g = r.grenades.find(g => {
    if (g.t0 == null || t < g.t || t > (g.t1 != null ? g.t1 : g.t + 1.5)) return false;
    const [sx, sy] = toScreen(g.to[0], g.to[1]);
    return Math.hypot(sx - mx, sy - my) < (g.kind === 'smoke' ? unitPx(144) : g.kind === 'molotov' ? unitPx(110) : 10);
  });
  if (!g) { tip.style.display = 'none'; return; }
  tip.textContent = `${g.side || ''} ${g.kind} by ${nameOf(r, g.slot)}, thrown ${clockText(null, g.t0)}, popped ${clockText(null, g.t)}` +
    (g.t1 != null ? `, gone ${clockText(null, g.t1)}` : '');
  tip.style.left = (mx + 14) + 'px'; tip.style.top = (my + 10) + 'px'; tip.style.display = 'block';
});
cv.addEventListener('mouseleave', () => { $('tip').style.display = 'none'; });
cv.addEventListener('dblclick', () => { V.view = { zoom: 1, px: 0, py: 0 }; draw(); });

function clickMap(e) {
  const r = cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
  const hit = hitAt(mx, my);
  if (hit) { hit.go(); saveHash(); return; }
  if (V.mode === 'round' && current()) {
    let best = null, bd = 14;
    current().players.forEach(p => { const a = playerAt(current(), p, V.t); if (!a.alive) return; const [sx, sy] = toScreen(a.x, a.y);
      const d = Math.hypot(sx - mx, sy - my); if (d < bd) { bd = d; best = p.slot; } });
    V.sel = best === V.sel ? null : best; draw(); sideRound(); return;
  }
  if (V.mode === 'utility' && V.utilCells) {
    const c = V.utilCells.find(c => { const [sx, sy] = toScreen(c.x, c.y); return Math.hypot(sx - mx, sy - my) < 14; });
    if (!c) return;
    V.utilSel = { kind: c.kind, x: c.x, y: c.y }; draw();
    const origins = originGroups(c.from).filter(g => g.k >= 2).slice(0, 4);
    $('uSpot').innerHTML = `${c.kind} in ${esc(regionAt(c.x, c.y))}: ${c.rounds.size} of ${filtered().length} rounds (${c.n} landings), ` +
      `usually at ${clockText(null, median(c.times))}. Thrown by ${esc(throwers(c))}.` +
      (origins.length ? ` From ${origins.map(g => `${esc(regionAt(g.x, g.y).replace(/^near /, ''))} ${g.k}`).join(', ')} (arrows on the map).` : '') +
      ' Click a round to watch it a few seconds before it lands.<div class="list">' +
      [...c.rounds].map(id => roundItem(summary(id))).join('') + '</div>';
    document.querySelectorAll('#uSpot [data-id]').forEach(d => d.onclick = () => {
      const s = summary(d.dataset.id), g = (s.nades || []).find(n => n[0] === c.kind && Math.hypot(n[2] - c.x, n[3] - c.y) < 40);
      openRound(d.dataset.id, g ? Math.max(0, g[1] - 4) : 0);
    });
    return;
  }
  if (V.mode !== 'round') {
    // the nearest ghost: open its round at this moment
    let best = null, bd = 10;
    overlayRounds().forEach(s => { const a = anchorOf(s); if (a == null) return; const c = decodeCoarse(s.coarse), i = Math.round((a + V.ov.key) * c.hz);
      c.players.forEach(p => { if (i < 0 || i >= c.n || !p.A[i] || V.hidden.has(p.steamid)) return; if (!teamSet().has(p.steamid) && !V.ov.enemies) return;
        const [sx, sy] = toScreen(p.X[i], p.Y[i]), d = Math.hypot(sx - mx, sy - my); if (d < bd) { bd = d; best = [s, a]; } }); });
    if (best) openRound(best[0].id, Math.max(0, best[1] + V.ov.key));
  }
}

// timeline
(() => {
  const tl = $('tl'); let down = false;
  tl.addEventListener('pointerdown', e => { down = true; tl.setPointerCapture(e.pointerId); setTimelineValue(timelineAt(e)); });
  tl.addEventListener('pointermove', e => {
    if (down) setTimelineValue(timelineAt(e));
    const tip = $('tltip'), v = timelineAt(e), rr = tl.getBoundingClientRect();
    let text = V.mode === 'round' ? clockText(summary(V.rid), v) : (V.ov.align === 'freeze' || V.mode === 'utility' ? clockText(null, v) : Math.round(v) + ' s');
    const r = current();
    if (V.mode === 'round' && r) {
      const k = r.kills.find(k => Math.abs(k.t - v) < 0.6);
      if (k) text += ` · ${nameOf(r, k.attacker)} killed ${nameOf(r, k.victim)}`;
    }
    if (V.mode === 'round') (V.M.pmBy[V.rid] || []).filter(([, t0, t1]) => v >= t0 && v <= t1).forEach(([i]) => { text += ` · ${pmName(V.M.pm[i])}`; });
    tip.textContent = text; tip.style.left = (e.clientX - rr.left) + 'px'; tip.style.display = 'block';
  });
  tl.addEventListener('pointerup', () => { down = false; });
  tl.addEventListener('pointerleave', () => { $('tltip').style.display = 'none'; });
})();

$('play').onclick = togglePlay;
$('speed').onclick = () => { V.speed = SPEEDS[(SPEEDS.indexOf(V.speed) + 1) % SPEEDS.length]; playButton(); };
$('btnShare').onclick = () => { closePops(); copyLink(); }; $('btnPng').onclick = () => { closePops(); exportPng(); };
$('btnClip').onclick = () => { closePops(); exportClip(); };
$('btnDraw').onclick = () => setTool(V.tool === 'none' ? 'arrow' : 'none');
$('btnHelp').onclick = () => { $('help').hidden = !$('help').hidden; };
$('help').onclick = () => { $('help').hidden = true; };
document.addEventListener('click', e => { if (e.target.dataset && e.target.dataset.defs !== undefined) { e.preventDefault(); $('help').hidden = false; } });
document.querySelectorAll('#modes button').forEach(b => b.onclick = () => setMode(b.dataset.mode));
document.querySelectorAll('#drawbar [data-tool]').forEach(b => b.onclick = () => setTool(b.dataset.tool));
document.querySelectorAll('#drawbar [data-color]').forEach(b => b.onclick = () => { V.color = b.dataset.color; });
window.addEventListener('resize', resize);
radar.onload = draw;

function toast(text) { const t = $('toast'); t.textContent = text; t.classList.add('show'); clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.remove('show'), 2200); }
function refresh() { layout(); draw(); saveHash(); }

function start() {
  const M = V.M;
  M.byId = Object.fromEntries(M.rounds.map(s => [s.id, s]));
  M.byKey = Object.fromEntries(M.rounds.map(s => [`${M.demos[s.demo].stem}:${s.round}`, s.id]));
  M.pmBy = {};
  (M.pm || []).forEach((p, i) => p.occ.forEach(([rid, t0, t1]) => { (M.pmBy[rid] = M.pmBy[rid] || []).push([i, t0, t1]); }));
  M.demoLabels = demoLabels(M.demos);
  M.names = {};
  M.rounds.forEach(s => s.coarse.players.forEach(p => { M.names[p.steamid] = p.name; }));
  loadIcons();
  RADAR = makeRadar({ ctx: mapCtx, img: radar, draw: () => draw(), icons: M.icons || {}, kind: M.kind });
  M.hl = M.hl || {};
  HLV = makeHighlights(Object.assign({ radar: RADAR, ctx: () => ctx, accent: cssVar('--accent'), clock: t => clockText(summary(V.rid), t),
    seek: t => seek(t), redraw: () => draw() }, M.hl_cfg || {}));
  NADE_COLOR = RADAR.UTIL_TRAIL;
  if (document.fonts) document.fonts.ready.then(() => {   // the fonts (Inter): text measured or drawn before they load is redrawn
    for (const k in SPRITES) delete SPRITES[k];
    draw();
  });
  $('teamName').textContent = M.team.short || 'Viewer';
  $('mapName').textContent = M.map;
  $('sample').textContent = `${M.demos.length} matches, ${M.rounds.length} rounds`;
  $('help').innerHTML = '<div class="box pop"><div class="head"><b>Keys and labels</b><button class="btn btn-ghost" title="Close (Esc)">&#10005;</button></div><div class="cols">' +
    HELP.map(([group, keys]) => `<h3>${esc(group)}</h3>` + keys.map(([k, d]) => `<div><kbd>${esc(k)}</kbd>${esc(d)}</div>`).join('')).join('') + '</div>' +
    '<h3>What the labels mean</h3><div class="cols">' + (M.definitions || []).map(([k, d]) => `<div><b>${esc(k)}</b>: ${esc(d)}</div>`).join('') + '</div></div>';
  loadStore();
  layout();
  new ResizeObserver(() => resize()).observe($('stage'));
  resize();
  const st = readHash();
  if (st) restore(st);
  else { const first = filtered()[0]; layout(); if (first) openRound(first.id); }
  requestAnimationFrame(tick);
}

loadScript('data/manifest.js');
