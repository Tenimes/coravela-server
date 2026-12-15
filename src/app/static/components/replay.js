// The app's replay (CONTRACT.md: ctx.replay; designs/replay_design.md): ONE player for one round and for several rounds
// at once. It is the round reviewer (src/report/review.js: the radar with names, guns, health and the kill feed, the
// seek bar with its marks, the sign's highlights with Focus, the earlier rounds of a history sign) laid out calm
// (replay_hud.js), with no bar on top and no gaps: a sidebar on the left (folds to a thin strip, remembered in
// localStorage 'coravela.replay.side'): what is on the radar (the title; the round, the score and how it ended) beside
// the fold button, a view's own blocks (slot()), the round picker (replay_pick.js, inline: an open list filling the
// sidebar's height, the match's rounds, each its number, score, won green / lost red and how it ended; the one on the
// radar lit and scrolled into view), a list's own section (One round / All at once, its rounds). Beside it the
// radar as large as the height allows in a column that takes the width left (zoom: the wheel, + / - / Fit in its
// corner, drag to pan; replay_zoom.js), a slim panel per team flush on its sides, each the column's full height (the
// scouted team always left: a row per player with kills / deaths / assists so far, health, money, his weapon and
// grenades; click to follow him), the sign as a chip over the radar's corner, the filters (the layers and the grenades
// by kind under Utility, checkboxes; remembered per way of watching, replay_filters.js) in a small box under the
// left-hand panel, at the radar's lower left corner, and the tools flush in the top right corner over the right-hand
// panel (the actions, "Ask"; a view's own, slot('tools'); Close). The bottom spans the replay's whole width: the
// transport (one joined group: previous / next round, previous / next event, play, the speed; the seek bar; the clock
// and Select, the keys (?) and Full screen), the event timeline (marks, the round's moments, kills, grenades), and the
// whole match as one timeline (a slim segment per round, won green, lost red, its number and how it ended; a click
// opens the round). Previous / Next round step through the list when it has several rounds, else through the match
// (the rounds a view's filter() keeps); the round picked plays at once. Full screen is the browser's (the Fullscreen
// API on the replay), on every replay, the Ask chat's inline map included.
//
// A list of several rounds also gets its section in the sidebar: One round / All rounds at once (the two ways of
// watching; `modes: false` leaves the switch out, the Replay tab has its own), then the list open like the
// round picker: one round, the one on the radar; all at once, a checkbox each (and All) for the rounds on the radar
// (review.js `together`: the same clock, scrubber, keys and layers), each its colour on the radar. One round is always
// "the round being checked": the clock and the timeline are its own. `mode` says how the list opens: 'round' with the
// one round, 'overlay' with every row ticked (a row's `on: false` leaves it unticked). All at once (the founder's
// spec): smaller discs, the scouted team's players numbered 1 to 5 by name, a colour per round (or per buy, ending, or
// the sides'), the opponents grey dots; the team panels give way to the Players list (the numbers' names; a click
// follows him: he larger and ringed, his teammates small and grey, hidden with the Teammates filter) unless one round
// is on the radar or shown alone; the kill feed, the bomb and the grenades start off (their own remembered filters). A
// click on a player shows only his round, a drag draws a box and shows only the rounds inside it (replay_band.js;
// Shift + drag pans); the chip over the radar, a click on the empty map or Escape shows them all again. With several
// on the radar the list's section also says how they are told apart and how they line up (each from its round start,
// or synced at the rows' moment).
//
// The renderer comes as one classic script from GET /api/rounds/lib/renderer.js; the rounds come from
// GET /api/rounds/batch (src/app/api/rounds.py: the reviewer's packed round), fetched when shown and kept for the
// session.
//
//   open({team, rounds: [{demo, round, t0?, marks?, highlights?, ...}], mode, regions?, title?, sign?, sentence?,
//         actions?}) the replay over the app; close() closes it
//   mount(el, opts) the same replay inside a view's layout; returns {open(opts), close(), destroy(), state(), moment(),
//         slot(name), filter(fn)}
//   createReplay({api}) what the shell calls once (src/app/static/app.js): {open, close, mount, state} on its API
//
// A round's t0 is its moment (round seconds): the reviewer starts INDICATOR_REVIEW_LEAD_SEC before it, the overlay
// lines the rounds up at it (sync 'hit'). marks: [{t, label}] ticks on the seek bar and the timeline's Marks lane; highlights:
// src/report/highlights.py's items. A row may also carry the reviewer's own fields (x, st, obs, subj, causes, board,
// span, spanLabel, places, label, buy, end, won, medoid, on); regions: true opens with the regions drawn, false leaves
// the toggle out; moment: what t0 is, in words ("the hit"; default "the moment"); sync: 'hit' opens the overlay synced
// at it (default 'start'); utils: true draws every checked round's grenades, not only the checked one's; areas:
// [{name, px}] names drawn on the map; colour: 'side' (default), 'round', 'buy' or 'end'. A row's invented: true is a round
// made up, not played (the Ask chat's board): no round line, no round clock, no Ask about this moment. actions: [{label,
// title?, short?, onClick}] extra buttons in the top right corner (a view's own, e.g. a question about this moment;
// `short` the words shown, the label the tooltip): onClick gets
// moment() ({mode, key, demo, round, t, label}: what is on the radar now).
//
// chrome: 'map' is the replay as an inline map (the Ask chat's): the same radar, players, names, weapons and grenades,
// under it one slim row (play, the clock, the seek bar with its marks, Full screen) and the buttons; no sidebar, no
// match timeline, no team panels, no event lanes, no filters, no zoom. A list of several rounds is stepped
// with Previous / Next beside the round's name. A made-up round shown this way is `still` (review.js): the whole map, a
// flash's landing kept marked.
//
// An interval (round mode, a real round): drag across the seek bar with Shift held, or after pressing the transport's
// Select button (touch), or press I at its start and O at its end; it is shaded on the seek bar and the Ask button
// reads "Ask about 1:42-1:20": the Ask tab then gets {.., t0, t} (the interval's start and end) instead of a moment.
// Escape or the button again clears it.
//
// Keys: Space or K play / pause, Left / Right 5 s, J / L the previous / next event, Ctrl+Left / Ctrl+Right the previous
// / next round, Up / Down the previous / next round of the list, 1 to 5 the speed, + / - / 0 zoom in / out / fit, F full
// screen, Escape closes (the keys or the drawer first; full screen, the browser leaves it), ? the keys.
//
// "Ask about this moment" (the actions' last button; one round on screen, a team known): the round and second on
// screen go to that team's Ask tab (views/ask.js) as {team, demo, round, t, label: "Round 14, 1:12" (the scorebug's
// clock)}, left in sessionStorage under ASK_MOMENT and announced by a `cv-ask-moment` event on window; the replay
// closes and the app opens the tab.

const HERE = new URL('.', import.meta.url);
const LIB = '/lib';                // the server's read-only copy of the pages' code (src/app/server.py)
const RPX = 1024;
const ASK_MOMENT = 'coravela.ask.moment';   // views/ask.js MOMENT
let RUNTIME = null;
const ROUNDS = new Map();          // "team|demo:round" -> promise of the round's payload

import { roundItem, matchLine, makePanels, roundEvents, makeTimeline, makeTip, clockShort, HOW, LEGEND } from './replay_hud.js';
import { makePick } from './replay_pick.js';
import { makeFilters, hidden as hiddenUtils } from './replay_filters.js';
import { makeZoom } from './replay_zoom.js';
import { makeBand } from './replay_band.js';

const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const keyOf = r => `${r.demo}:${r.round}`;

function css(href) {
  if ([...document.querySelectorAll('link[rel="stylesheet"]')].some(l => l.href === href)) return Promise.resolve();
  return new Promise(res => {
    const l = document.createElement('link');
    l.rel = 'stylesheet'; l.href = href; l.onload = l.onerror = () => res();
    document.head.appendChild(l);
  });
}
function script(src) {
  return new Promise((res, rej) => {
    const s = document.createElement('script');
    s.src = src; s.onload = () => res(); s.onerror = () => rej(new Error(`could not load ${src}`));
    document.head.appendChild(s);
  });
}
async function json(url) {
  const r = await fetch(url, { headers: { Accept: 'application/json' } });
  const body = await r.json().catch(() => null);
  if (!r.ok) throw new Error((body && body.error) || `${r.status} on ${url}`);
  return body;
}

// the renderer, its styles and the shared config, once per page
function runtime(api) {
  if (!RUNTIME) {
    RUNTIME = (async () => {
      await Promise.all([css(`${api}/rounds/lib/renderer.css`), css(new URL('replay.css', HERE).href)]);
      if (typeof window.makeReviewer !== 'function') await script(`${api}/rounds/lib/renderer.js`);
      const C = await json(`${api}/rounds/config`);
      C.icons.kill = C.icons.kill || {};
      return { C, regions: new Map() };
    })();
    RUNTIME.catch(() => { RUNTIME = null; });
  }
  return RUNTIME;
}
// the map's regions for the Regions toggle: each map's fetched once; regions_layer.js reads #cv-regions when it loads
// (the first map), then CV_REGIONS.use() swaps in the map on screen. Without the swap every later map was drawn with
// the first map's regions (shifted, wrong names)
function regions(api, RT, map) {
  if (!RT.regions.has(map)) {
    RT.regions.set(map, (async () => {
      const body = await json(`${api}/regions/${map.replace(/^de_/, '')}`);
      const list = (Array.isArray(body) ? body : body.regions || []).map(r => ({
        n: r.n != null ? r.n : r.name, s: r.s != null ? r.s : r.side, p: r.p || r.polygon || r.px, c: r.c || r.center || r.label,
        ...(r.f ? { f: r.f } : {}) }));
      return { map, regions: list.filter(r => r.n && r.p && r.c) };
    })().catch(() => null));         // no regions: the replay works without the toggle
  }
  return RT.regions.get(map).then(async data => {
    // none for this map: an empty set, else the previous map's polygons stay drawn on this one
    if (!data) { if (window.CV_REGIONS && window.CV_REGIONS.map !== map) window.CV_REGIONS.use({ map, regions: [] }); return; }
    if (window.CV_REGIONS) {
      if (window.CV_REGIONS.map !== map) window.CV_REGIONS.use(data);
      return;
    }
    if (!REGIONS_LAYER) {          // loaded once, with the first map's regions; two replays opening at once share it
      let el = document.getElementById('cv-regions');
      if (!el) {
        el = document.createElement('script');
        el.type = 'application/json'; el.id = 'cv-regions';
        document.body.appendChild(el);
      }
      el.textContent = JSON.stringify(data);
      REGIONS_LAYER = script(`${LIB}/report/regions_layer.js`);
    }
    await REGIONS_LAYER;
    if (window.CV_REGIONS && window.CV_REGIONS.map !== map) window.CV_REGIONS.use(data);
  }).catch(() => {});              // no regions: the replay works without the toggle
}
let REGIONS_LAYER = null;

// the rounds' payloads (the packed round and its summary), fetched once each, in batches (GET /rounds/batch): a queue
// per team, CHUNK rounds a request, at most LANES requests at a time; rounds asked for with `front` (the one on screen,
// the checked ones) jump the queue
const CHUNK = 8, LANES = 3, QUEUES = new Map();
function want(api, team, keys, front = false) {
  const qk = `${api}|${team}`;
  if (!QUEUES.has(qk)) QUEUES.set(qk, { keys: [], wait: new Map(), active: 0 });
  const Q = QUEUES.get(qk), fresh = [];
  const out = keys.map(key => {
    const k = `${team}|${key}`;
    if (!ROUNDS.has(k)) {
      let hold;
      const p = new Promise((resolve, reject) => { hold = { resolve, reject }; });
      p.catch(() => ROUNDS.delete(k));
      ROUNDS.set(k, p); Q.wait.set(key, hold); fresh.push(key);
    } else if (front && Q.wait.has(key)) fresh.push(key);
    return ROUNDS.get(k);
  });
  if (fresh.length) {
    const set = new Set(fresh);
    Q.keys = front ? [...fresh, ...Q.keys.filter(k => !set.has(k))] : [...Q.keys, ...fresh.filter(k => !Q.keys.includes(k))];
    pump(api, team, Q);
  }
  return out;
}
function pump(api, team, Q) {
  while (Q.active < LANES && Q.keys.length) {
    const keys = Q.keys.splice(0, CHUNK).filter(k => Q.wait.has(k));
    if (!keys.length) continue;
    Q.active += 1;
    const settle = (k, ok, v) => { const h = Q.wait.get(k); if (h) { Q.wait.delete(k); if (ok) h.resolve(v); else h.reject(v); } };
    json(`${api}/rounds/batch?team=${encodeURIComponent(team)}&rounds=${keys.map(encodeURIComponent).join(',')}`)
      .then(body => {
        (body.rounds || []).forEach(p => settle(p.key, true, p));
        keys.forEach(k => settle(k, false, new Error(`no round ${k}`)));
      }, e => keys.forEach(k => settle(k, false, e)))
      .finally(() => { Q.active -= 1; pump(api, team, Q); });
  }
}
const fetchRound = (api, team, key) => want(api, team, [key], true)[0];
// "ewc-2026_fut-vs-mouz-m1-ancient", 7 -> "fut vs mouz m1 R7" until the server's label arrives
function shortLabel(demo, n) {
  const m = /([a-z0-9-]+?)-vs-([a-z0-9-]+?)-(m\d+)/i.exec(String(demo).split('_').pop());
  return m ? `${m[1]} vs ${m[2]} ${m[3]} R${n}` : `${demo} R${n}`;
}

// ── the layout ──────────────────────────────────────────────────────────────────────────────────────────────────
// the round mode's three layouts by the width beside the sidebar: wide (the scouted team | radar | the opponents), mid
// (radar | both teams), narrow (the radar the full width, the teams and the filters in a drawer; under a mid width the
// sidebar stacks over the radar, data-stack); the radar square and as large as the height left by the bottom allows
// (the sheet's height, or the window's inline); the panels slim
const WIDE = 1000, MID = 700, P_MIN = 240, P_MAX = 360, RADAR_MIN = 280;   // the panels flush with the radar, wider while the height caps the radar: no gap
const WIDE_KEEP = 0.85;            // the wide layout stays while its radar is at least this share of the one-column layout's
const TOP_SHARE = 0.4;             // a replay starting within this share of the window's height counts as "at the top of its page"
const PANEL_MS = 100;              // the team panels follow a playing round this often (their text, not the radar)
const COLOURS = [['side', 'Sides'], ['round', 'By round'], ['buy', 'By buy'], ['end', 'By ending']];
const RATES = [0.5, 1, 2, 4, 8];
const ASK_WORDS = 'Ask about this moment';
const SPAN_MIN = 0.5, SPAN_KEY = 5;   // an interval's shortest length; what I or O alone selects around the second on the radar (s)
const ICON = {
  prev: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 3v10M13 3L6 8l7 5z" fill="currentColor" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>',
  next: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M13 3v10M3 3l7 5-7 5z" fill="currentColor" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>',
  back: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3L5 8l5 5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/><path d="M12.5 3v10" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  fwd: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6 3l5 5-5 5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/><path d="M3.5 3v10" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  left: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3L5 8l5 5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  right: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6 3l5 5-5 5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  full: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 6V2.5H6M10 2.5h3.5V6M13.5 10v3.5H10M6 13.5H2.5V10" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  unfull: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6 2.5V6H2.5M13.5 6H10V2.5M10 13.5V10h3.5M2.5 10H6v3.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  fold: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M9.5 3.5L5 8l4.5 4.5M13 3.5L8.5 8l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  ask: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 3.5h11v7H7l-3 2.5v-2.5H2.5z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>',
  close: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  span: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M5 3H3v10h2M11 3h2v10h-2" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/><path d="M6.5 8h3" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>',
};
const KEYS = [['Space or K', 'play or pause'], ['Left / Right', '5 seconds back / on'], ['J / L', 'the previous / next event'],
  ['Ctrl + Left / Right', 'the previous / next round'], ['I / O', 'the start / end of an interval to ask about'],
  ['Up / Down', 'the previous / next round of the list'], ['1 to 5', 'speed 0.5x, 1x, 2x, 4x, 8x'],
  ['+ / - / 0', 'zoom in / out / fit the round'], ['Drag', 'several rounds: a box round the rounds to see alone (Shift + drag pans)'],
  ['F', 'full screen'], ['Escape', 'every ticked round again, or close'], ['?', 'these keys']];
const SIDE_KEY = 'coravela.replay.side';     // localStorage: '0' when the sidebar is folded

// ── one replay ──────────────────────────────────────────────────────────────────────────────────────────────────
function makeReplay(host, { api = '/api', sheet = false, onClose = null } = {}) {
  const el = document.createElement('div');
  el.className = `rp${sheet ? ' rp-sheet' : ' rp-inline'}`;
  el.hidden = true;
  el.tabIndex = -1;
  el.setAttribute('role', sheet ? 'dialog' : 'region');
  el.setAttribute('aria-label', 'Replay');
  // no bar on top: the sidebar on the left (what is on the radar beside the fold button, a view's own blocks in its
  // slots, the round picker, a list's rounds), the radar and the panels, the tools in the top right corner (the
  // actions, a view's own, Close), and the bottom the full width (the transport, the event timeline, the whole match).
  // `.rp-bar` is the Ask chat's inline map's row only (chrome: 'map')
  el.innerHTML = `<aside class="rp-side" aria-label="Rounds and options"><div class="rp-side-box">` +
    `<div class="rp-side-top"><div class="rp-what"><h2 class="rp-title"></h2><span class="rp-sub"></span></div>` +
    `<div class="rp-slot" data-slot="top"></div><button type="button" class="rp-side-t" aria-expanded="true" ` +
    `aria-label="Hide the sidebar" title="Hide the sidebar">${ICON.fold}</button></div>` +
    `<div class="rp-side-in"><div class="rp-slot" data-slot="head"></div>` +
    `<section class="rp-sec rp-rpick-w" hidden><h3 class="rp-h">Round</h3><div class="rp-rpick"></div></section>` +
    `<section class="rp-sec rp-listw" hidden><h3 class="rp-h rp-list-h">Rounds</h3><div class="rp-modes" role="group" aria-label="How many rounds are on the radar">` +
    `<button type="button" data-rpmode="round">One round</button><button type="button" data-rpmode="overlay">All at once</button></div>` +
    `<div class="rp-lpick"></div><div class="rp-lmulti"></div><p class="rp-alive" role="status"></p>` +
    `<div class="rp-many" hidden><div class="rp-seg" data-rpseg="col" role="group" aria-label="How the rounds are told apart">` +
    COLOURS.map(([k, w]) => `<button type="button" data-v="${k}">${w}</button>`).join('') + `</div>` +
    `<div class="rp-seg rp-sync" data-rpseg="sync" role="group" aria-label="How the rounds line up"><button type="button" data-v="start">From round start</button>` +
    `<button type="button" data-v="hit">Synced at the moment</button></div>` +
    `<label class="chk"><input type="checkbox" data-rpopt="utils">Every round's grenades</label></div></section>` +
    `<div class="rp-slot" data-slot="foot"></div></div></div></aside>` +
    `<div class="rp-tools" role="toolbar" aria-label="The replay"><div class="rp-actions" role="group" aria-label="More"></div>` +
    `<div class="rp-slot" data-slot="tools"></div>` +
    (sheet || onClose ? `<button type="button" class="rp-tool rp-close" aria-label="Close the replay" title="Close the replay (Escape)">${ICON.close}</button>` : '') +
    `</div>` +
    `<div class="rp-bar"><div class="rp-nav" role="group" aria-label="The rounds" hidden><button type="button" class="rp-ib" data-rpnav="-1" aria-label="The previous round">${ICON.back}</button>` +
    `<span class="rp-nav-l"></span><button type="button" class="rp-ib" data-rpnav="1" aria-label="The next round">${ICON.fwd}</button></div></div>` +
    `<div class="rp-body"><p class="rp-wait" role="status"></p></div><div class="rp-foot"><nav class="rp-mt" aria-label="The whole match" hidden></nav></div>`;
  host.appendChild(el);
  const body = el.querySelector('.rp-body'), wait = el.querySelector('.rp-wait'), tip = makeTip(el), foot = el.querySelector('.rp-foot');
  const mline = el.querySelector('.rp-mt'), rpickW = el.querySelector('.rp-rpick-w'), listW = el.querySelector('.rp-listw');
  const tools = el.querySelector('.rp-tools');       // the top right corner's buttons: moved into the layout by place()
  const part = (cls, html = '', tag = 'div') => Object.assign(document.createElement(tag), { className: cls, innerHTML: html });
  // the buttons that outlive a reviewer (one per replay), placed by placeChrome(): Full screen, the keys, the drawer
  const fsb = part('rp-ib rp-fs', ICON.full, 'button');
  Object.assign(fsb, { type: 'button', title: 'Full screen (F)' });
  fsb.setAttribute('aria-pressed', 'false'); fsb.setAttribute('aria-label', 'Full screen (F)');
  const keysW = part('rp-keys-w', `<button type="button" class="rp-ib rp-keys-b" aria-expanded="false" aria-label="Keys and timeline (?)" title="Keys and timeline (?)">?</button>` +
    `<div class="rp-keys" hidden><h3 class="rp-h">Keys</h3><dl>${KEYS.map(([k, w]) => `<div><dt><kbd>${esc(k)}</kbd></dt><dd>${esc(w)}</dd></div>`).join('')}</dl>` +
    `<h3 class="rp-h">On the timeline</h3><ul class="rp-legend">${LEGEND.map(([c, w]) => `<li><i class="tl-ev ${c}"></i>${esc(w)}</li>`).join('')}</ul></div>`);
  const keys = keysW.querySelector('.rp-keys');
  const drawerB = part('rp-tb rp-drawer-b', 'Players', 'button');
  drawerB.type = 'button'; drawerB.setAttribute('aria-expanded', 'false');
  const roundPick = makePick(el.querySelector('.rp-rpick'), { label: "The match's rounds", inline: true, onPick: k => { if (rv) goto(k); } });
  // a list's rounds: one of them on the radar (one round), or a checkbox each for the rounds on the radar (all at once)
  const listPick = makePick(el.querySelector('.rp-lpick'), { label: 'The rounds of the list', inline: true, onPick: k => {
    const r = rows().find(x => x.key === k);
    if (r && rv) check(r, false);
  } });
  const listMulti = makePick(el.querySelector('.rp-lmulti'), { label: 'The rounds on the radar', multi: true, all: 'All rounds', inline: true,
    summary: on => `${on.length} of ${rows().length} rounds on the radar`, onPick: keys => { if (rv) tick(keys); } });
  let RT = null, rv = null, rvRoot = null, spec = null, mode = 'round', token = 0, opener = null;
  const shown = new Set();                // the list's rows on the radar (with others in it: several rounds at once)
  let col = 'side', sync = 'start', allUtils = false;   // the list's choices for several rounds
  let solo = null;                        // the ticked rounds shown alone (a player's round clicked, a box drawn on the radar): keys; null: all
  let hud = null, follow;                 // follow: the player picked in a panel (undefined: the row's own `who`)
  let sel = null, arm = false;            // the interval selected on the seek bar ([t0, t1]); Select pressed (the next drag selects)
  let roundOk = null;                     // a view's filter of the match's rounds (filter()): the picker and the steps skip the others
  const rows = () => (spec ? spec.rows : []);
  const PAY = new Map();                  // round key -> its payload (side, won, how, kda, the match's rounds)
  const q = s => rvRoot.querySelector(s);

  // ── the reviewer, built once: review.js's parts moved into the replay's layout (it finds them inside its root) ──
  function reviewer() {
    if (rv) return rv;
    const C = RT.C;
    rvRoot = document.createElement('section');
    rvRoot.className = 'rv';
    rvRoot.setAttribute('aria-label', 'Round reviewer');
    Object.assign(rvRoot.dataset, { trail: C.review.trail, lead: C.review.lead, mark: C.review.mark, moment: spec.moment || 'the moment',
      from: C.overlay.from, fade: C.overlay.fade, light: C.review.light });
    body.appendChild(rvRoot);
    rv = window.makeReviewer(rvRoot, { config: C, radar: `${api}/rounds/radar/${spec.map}`, radarLower: `${api}/rounds/radar/${spec.map}?level=lower`, rates: RATES, onFrame: frame, hud: false,
      onPick: r => { if (mode === 'overlay') focus(r ? [r.key] : null); }, source: {
      has: k => /:\d+$/.test(k),
      blob: async k => {
        try {
          const p = await fetchRound(api, spec.team, k);
          Object.assign(C.icons.kill, p.kill_icons || {});
          known(p);
          return p.blob;
        } catch (e) { return null; }
      },
      // the scorebug and the panels call the scouted team by the app's name ("FUT"), not the demo's ("FUT Esports")
      names: k => { const p = PAY.get(k); return p && p.side && p.team_name ? { [p.side]: p.team_name } : null; },
      roster: k => (PAY.get(k) || {}).roster || null } });
    arrange(C);
    return rv;
  }
  // the layout's parts around review.js's own (built once per reviewer): the panels, the radar with the sign's chip
  // over its corner, the dock (the transport beside the timeline); review.js's list head, team lists, scorebug and
  // speed buttons stay hidden (the bar names the round, the panels list the players, the dock has the speed)
  function arrange(C) {
    const teams = { L: part('rp-team rp-teamL', '', 'section'), R: part('rp-team rp-teamR', '', 'section') };
    const colL = part('rp-col rp-colL'), colR = part('rp-col rp-colR');      // filled by place()
    const legend = part('rp-pnum', '', 'section');
    legend.setAttribute('aria-label', 'The players on the radar');
    legend.addEventListener('click', e => { const b = e.target.closest('[data-rpwho]'); if (b) pick(b.dataset.rpwho); });
    // and the rounds on the radar, each its colour: a click shows it alone (again: all of them), the pointer on one fades the others
    const rkey = part('rp-rkey', '', 'section');
    rkey.setAttribute('aria-label', 'The rounds on the radar');
    const rowAt = e => { const b = e.target.closest('[data-rpsolo]'); return b ? b.dataset.rpsolo : null; };
    rkey.addEventListener('click', e => { const k = rowAt(e); if (k) focus(solo && solo.length === 1 && solo[0] === k ? null : [k]); });
    rkey.addEventListener('mouseover', e => { if (!solo) rv.light(rowAt(e)); });
    rkey.addEventListener('mouseleave', () => rv.light(null));
    const drawer = part('rp-drawer', '<button type="button" class="rp-tb rp-drawer-x">Close</button>');
    drawer.firstChild.addEventListener('click', () => drawerOpen(false));
    const stage = part('rp-stage'), sign = part('rp-sign', '<button type="button" class="rp-sign-b" aria-expanded="false"><b>Sign</b><span></span></button><div class="rp-sign-p" hidden></div>');
    const only = part('rp-solo', '', 'button');
    only.type = 'button'; only.hidden = true;
    only.addEventListener('click', () => focus(null));
    stage.append(q('.rv-map'), sign, only);
    sign.querySelector('.rp-sign-p').append(q('.rv-sign'), q('.rv-cause'), q('.rh'), q('.rv-label'), q('.rv-legend'));
    sign.firstChild.addEventListener('click', () => signOpen(sign.querySelector('.rp-sign-p').hidden));
    const bug = stage.querySelector('.scorebug');      // its width follows the teams' names: the chip moves with it
    const bugWatch = bug && typeof ResizeObserver === 'function' ? new ResizeObserver(() => signClear()) : null;
    if (bugWatch) bugWatch.observe(bug);
    // the transport: one joined group left of the seek bar (the round and event steps round play, the speed); right of
    // it the clock and a second group (Select, the keys, Full screen; placeChrome() moves them for the inline map)
    const ctl = part('rp-ctl'), ctr = part('rp-ctr');
    const btn = (k, icon, label) => `<button type="button" class="rp-ib" data-rpk="${k}" aria-label="${label}" title="${label}">${icon}</button>`;
    ctl.innerHTML = `<div class="rp-tr" role="group" aria-label="Playback">${btn('rd-1', ICON.prev, 'The previous round (Ctrl+Left)')}` +
      `${btn('ev-1', ICON.left, 'The previous event (J)')}<span data-slot="pp"></span>${btn('ev1', ICON.right, 'The next event (L)')}` +
      `${btn('rd1', ICON.next, 'The next round (Ctrl+Right)')}<button type="button" class="rp-rate" title="Speed: click for the next (1 to 5)" ` +
      `aria-label="Speed">1x</button></div>`;
    ctr.innerHTML = `<div class="rp-tr rp-tr2" role="group" aria-label="Tools"><button type="button" class="rp-ib rp-sel" data-rpk="sel" aria-pressed="false" ` +
      `aria-label="Select an interval to ask about" ` +
      `title="Select an interval to ask about: press, then drag across the seek bar (or I at its start, O at its end)">${ICON.span}</button></div>`;
    ctl.querySelector('[data-slot="pp"]').replaceWith(q('.ov-ctl .pp'));
    const dock = part('rp-dock'), tl = part('rp-tl'), seek = part('tl-seek', '<span class="tl-name">Time</span>'), lanes = part('tl-host');
    const filters = part('rp-filters');
    filters.setAttribute('role', 'group');
    filters.setAttribute('aria-label', 'On the radar');
    seek.appendChild(q('.ov-scrub'));
    tl.append(seek, lanes);
    dock.append(ctl, tl, ctr);
    rvRoot.append(colL, stage, colR, drawer);
    hud = { C, teams, legend, rkey, only, colL, colR, drawer, stage, sign, dock, ctl, ctr, bugWatch, clk: q('.ov-ctl .clk'), filtersEl: filters, rate: ctl.querySelector('.rp-rate'),
      sel: ctr.querySelector('.rp-sel'), R: null, row: null, at: 0,
      scrub: seek.querySelector('.ov-scrub'), panels: makePanels(teams, { C, radar: rv.radar, onPick: pick }), timeline: makeTimeline(lanes, { C, tip, onSeek: jump }),
      filters: makeFilters(filters, { apply: layers, regions: setRegions }),
      // several rounds on the radar: a drag draws a box (the rounds inside shown alone), Shift + drag pans
      zoom: makeZoom(stage, rv, { on: () => !!spec && spec.chrome !== 'map', pans: e => !boxing() || e.shiftKey }),
      band: makeBand(stage, rv, { on: boxing, onSelect: keys => focus(keys) }) };
    dock.addEventListener('click', e => {
      const b = e.target.closest('[data-rpk]');
      if (b && b.dataset.rpk === 'sel') { if (sel || arm) select(null); else armed(true); return; }
      if (b) { const [k, d] = [b.dataset.rpk.slice(0, 2), +b.dataset.rpk.slice(2)]; if (k === 'ev') eventJump(d); else if (k === 'rd') stepRound(d); }
      if (e.target.closest('.rp-rate')) rv.rate(RATES[(RATES.indexOf(rv.state().rate) + 1) % RATES.length]);
    });
  }
  function drawerOpen(on) {
    if (rvRoot) rvRoot.classList.toggle('rp-drawn', on);
    drawerB.setAttribute('aria-expanded', String(on));
  }
  function signOpen(on) {
    hud.sign.querySelector('.rp-sign-p').hidden = !on;
    hud.sign.firstChild.setAttribute('aria-expanded', String(on));
  }
  // the keys and the timeline's marks, over the transport's right end (the ? button, the ? key)
  function keysOpen(on) {
    keys.hidden = on != null ? !on : !keys.hidden;
    keysW.firstChild.setAttribute('aria-expanded', String(!keys.hidden));
  }
  // the sidebar folded to a thin strip (remembered for every replay) or open
  function sideOpen(on, keep = true) {
    el.toggleAttribute('data-folded', !on);
    const t = el.querySelector('.rp-side-t'), w = on ? 'Hide the sidebar' : 'Show the sidebar';
    t.setAttribute('aria-expanded', String(on)); t.setAttribute('aria-label', w); t.title = w;
    if (keep) try { localStorage.setItem(SIDE_KEY, on ? '1' : '0'); } catch (e) { /* storage off: not remembered */ }
    relayout();
  }

  // ── every frame the reviewer draws: the panels, the timeline's playhead; a new round: the sidebar, the round picker, the sign ──
  function frame(R, t) {
    if (!hud) return;
    if (rv.floors() !== (hud.floors || 1)) { hud.floors = rv.floors(); relayout(); }    // a two-floor map: two radars, wider
    const row = rv.row(), p = PAY.get(row && row.key) || {}, now = rv.now();
    if (R !== hud.R || row !== hud.row) {
      hud.R = R; hud.row = row; hud.hi = 0;
      hud.panels.reset();
      signFor(row);
      select(null);
      el.toggleAttribute('data-invented', !!(row && row.invented));
      // nothing moves on a board of one frame: no seek bar to show
      el.toggleAttribute('data-held', !!(row && row.invented && (row.marks || []).length < 2));
      hud.zoom.sync();                    // a new round opens on its own view
      nav();
      meta(R, p);
      rounds_();
      list_();
    }
    if (now.hi !== hud.hi) {              // a longer round joined the radar: the timeline on the new scale
      hud.hi = now.hi;
      hud.timeline.build(R, roundEvents(hud.C, R, row, spec, rvRoot.dataset.moment), now.hi);
    }
    if (now.co !== hud.co) { hud.co = now.co; list_(); }       // a round decoded: its colour on the radar known
    numbers();
    const at = performance.now();
    if (!now.playing || at - hud.at >= PANEL_MS) {
      hud.at = at;
      hud.panels.update(R, t, follow !== undefined ? follow : row && row.who, p.side, p.kda);
    }
    hud.timeline.update(t);
    const part = (Math.min(1, t / Math.max(now.hi, 1e-6))).toFixed(3), r = `${now.rate}x`;
    if (part !== hud.part) { hud.part = part; hud.scrub.style.setProperty('--p', part); }
    if (hud.rateText !== r) { hud.rateText = r; hud.rate.textContent = r; }
  }
  // the sign's chip over the radar's corner: shown when the round has a sign, highlights or earlier rounds; open
  // by itself only for a sign about earlier rounds (its Play this round)
  function signFor(row) {
    const has = !!(row && (spec.sign || spec.sentence || (row.hl || []).length || row.causes || row.board));
    hud.sign.hidden = !has;
    hud.sign.querySelector('.rp-sign-b span').textContent = spec.sign || (row && row.hl && row.hl.length ? `${row.hl.length} highlighted` : '');
    if (has) signOpen(!!(row.causes && row.causes.length));
    requestAnimationFrame(signClear);
  }
  // the chip never covers the scorebug: where the radar is too narrow for both on one line, it drops under it
  function signClear() {
    const sign = hud && hud.sign, bug = rvRoot && rvRoot.querySelector('.scorebug');
    if (!sign || sign.hidden) return;
    sign.style.top = '';
    if (!bug || bug.hidden || !bug.offsetWidth) return;
    const a = sign.firstChild.getBoundingClientRect(), b = bug.getBoundingClientRect(), stage = sign.offsetParent;
    if (a.right + 8 > b.left && a.left < b.right + 8 && stage) sign.style.top = `${Math.round(b.bottom - stage.getBoundingClientRect().top + 8)}px`;
  }
  // the sidebar's line under the title: the round, the score before it (the scouted team first) and how it ended
  function meta(R, p) {
    if (hud.row && hud.row.invented) { el.querySelector('.rp-sub').textContent = ''; return; }
    const own = p.side || 'CT', other = own === 'T' ? 'CT' : 'T', team = s => (R.teams && R.teams[s]) || s;
    const score = R.score ? `${team(own)} ${R.score[own]} - ${R.score[other]} ${team(other)}` : '';
    // all at once the line names the set, not the round under it (its score and ending belong to one round)
    if (mode === 'overlay' && !el.hasAttribute('data-one')) {
      const n = `${onRadar().length} rounds`;       // said once: not under a title that already counts them
      el.querySelector('.rp-sub').textContent = el.querySelector('.rp-title').textContent.startsWith(n) ? '' : `${n} at once`;
      return;
    }
    el.querySelector('.rp-sub').textContent = [`Round ${R.round + 1}`, score,
      p.won != null && `${p.won ? 'won' : 'lost'}${HOW[p.how] ? `, ${HOW[p.how]}` : ''}`].filter(Boolean).join('  ·  ');
  }
  // a player picked in a panel (his steamid) or the Players list (his name): followed (he in colour, his teammates
  // grey); picked again: nobody
  function pick(id) {
    const now = whoName(), p = hud.R && hud.R.players.find(x => x.steamid === id || x.name === id);
    // a stand-in may not play the round under the set (p not found): his name alone still toggles him
    follow = now != null && (p ? now === p.name : now === id) ? null : id;
    keepScroll(() => rv.follow(follow));
    numbers();
  }
  // the player followed, by name (a panel's pick, else the row's own `who`, a name or a steamid; null: nobody)
  function whoName() {
    const row = rv && rv.row(), w = follow !== undefined ? follow : row && row.who;
    const p = w != null && hud && hud.R ? hud.R.players.find(x => x.steamid === w || x.name === w) : null;
    return p ? p.name : w != null ? w : null;
  }
  // several rounds at once: the scouted team's numbers on the radar as a list (a click follows the player), the
  // opponents' grey dots, and the Teammates filter usable while a player is followed; drawn when they change
  function numbers() {
    if (!hud) return;
    const who = whoName(), nums = rv.numbers(), key = `${mode}|${who}|${nums.join()}`;
    if (key === hud.numKey) return;
    hud.numKey = key;
    hud.filters.enable('mates', who != null, 'Follow a player first: pick him in a team panel or in the Players list');
    hud.legend.innerHTML = `<h3 class="rp-h">Players</h3><ol>${nums.sort((a, b) => a[1] - b[1]).map(([name, n]) =>
      `<li><button type="button" data-rpwho="${esc(name)}" aria-pressed="${name === who}" title="${name === who ? 'Stop following him' : `Follow ${esc(name)}`}">` +
      `<i>${n}</i><span>${esc(name)}</span></button></li>`).join('')}</ol>` +
      `<p><i class="rp-odot" aria-hidden="true"></i>an opponent</p><p class="rp-pnote">A colour per round. Click a player on the radar to see only ` +
      `his round, or drag a box round several.</p>`;
  }
  // the redraw a pick causes must not move the page: every scrolled box around the replay (and the page) is put back
  // where it was, now and once the layout has settled
  function keepScroll(fn) {
    const boxes = [];
    for (let n = el.parentElement; n; n = n.parentElement) if (n.scrollTop || n.scrollLeft) boxes.push([n, n.scrollTop, n.scrollLeft]);
    const root = document.scrollingElement || document.documentElement;
    boxes.push([root, root.scrollTop, root.scrollLeft]);
    const back = () => boxes.forEach(([n, top, left]) => { if (n.scrollTop !== top || n.scrollLeft !== left) { n.scrollTop = top; n.scrollLeft = left; } });
    fn();
    back();
    requestAnimationFrame(() => { back(); requestAnimationFrame(back); });
  }
  // an event of the timeline: the radar a moment before it (the highlights' lead), playing or not as it was
  function jump(t, ev, exact) {
    rv.seek(exact ? t : Math.max(0, t - hud.C.hl.lead));
  }
  function eventJump(dir) {
    if (!hud || !hud.R) return;
    const lead = hud.C.hl.lead, now = rv.state().t, evs = hud.timeline.events().filter(e => e.key).map(e => Math.max(0, e.t - lead));
    const to = dir > 0 ? evs.find(x => x > now + 0.25) : [...evs].reverse().find(x => x < now - 0.25);
    if (to != null) rv.seek(to); else if (dir < 0) rv.seek(0);
  }

  // what the server says of a round fills its row where the caller left it out (label, buy, ending, won, how)
  function known(p) {
    PAY.set(p.key, p);
    rows().filter(r => r.key === p.key).forEach(r => {
      if (!r.labelSet) r.label = p.label;
      ['buy', 'end', 'won', 'how'].forEach(k => { if (r[k] === undefined) r[k] = p[k]; });
      r.side = p.side;
    });
    // an earlier round of a history sign: its buy and ending as the server read them (the reviewer shows both)
    rows().forEach(r => (r.causes || []).filter(c => c.key === p.key).forEach(c => {
      ['buy', 'end', 'won', 'how'].forEach(k => { if (c[k] === undefined) c[k] = p[k]; });
    }));
    // a round of the match visited (goto): its side too, which the Opponents filter needs to tell the teams apart
    const v = rv && rv.row();
    if (v && v.key === p.key && v.side === undefined) v.side = p.side;
    if (hud && hud.row && hud.row.key === p.key) rounds_();
    if (hud && !hud.listing) hud.listing = requestAnimationFrame(() => { hud.listing = 0; list_(); });
  }
  // the sidebar's round picker and the whole match's timeline: every round of the match on the radar (those a view's
  // filter leaves out not listed, faint on the timeline), the list's rounds marked, the one on the radar lit; a round of
  // the list is stepped to, any other one visited (the list stays where it was)
  function rounds_() {
    const cur = hud && hud.row, p = cur && PAY.get(cur.key);
    if (hud) hud.dock.querySelectorAll('[data-rpk^="rd"]').forEach(b => { b.disabled = !roundTo(+b.dataset.rpk.slice(2)); });
    const none = !p || !p.match || spec.chrome === 'map' || !!cur.invented;
    // the whole match's strip only where the replay browses a match (the Replay tab, spec.matchLine): a round opened
    // from a page's list belongs to that list, not to its match
    mline.hidden = none || !spec.matchLine;
    rpickW.hidden = none || mode === 'overlay';      // all at once: the rounds are ticked in the list's own checkboxes
    if (mline.hidden) mline.innerHTML = '';
    if (none) { roundPick.set([], null); title(); return; }
    const keys = rows().map(r => r.key), inList = k => keys.indexOf(k);
    const ok = m => !roundOk || `${p.demo}:${m.n}` === cur.key || roundOk(m);
    roundPick.set(p.match.filter(ok).map(m => roundItem(m, p.demo, inList)), cur.key);
    if (!mline.hidden) mline.innerHTML = matchLine(p.match, p.demo, cur.key, inList, roundOk);
    title();
  }
  // Previous / Next round (the transport's buttons, Ctrl+Left / Ctrl+Right): the list's rounds when it has several, else
  // the match's rounds (those a view's filter keeps); the key of the round that way (null: none)
  function roundTo(d) {
    const n = rows().length, r = hud && hud.row;
    if (!r || !rv) return null;
    if (n > 1) { const j = current() ? rows().indexOf(current()) : rv.state().j; return rows()[(j + d + n) % n].key; }
    const p = PAY.get(r.key), ms = p && p.match ? p.match.filter(m => !roundOk || `${p.demo}:${m.n}` === r.key || roundOk(m)) : [];
    const i = ms.findIndex(m => `${p.demo}:${m.n}` === r.key), m = i >= 0 ? ms[i + d] : null;
    return m ? `${p.demo}:${m.n}` : null;
  }
  function stepRound(d) { const k = roundTo(d); if (k) goto(k); }
  // a round picked (the transport's steps, Ctrl+Left / Right, the round picker, the whole match's timeline): it plays at
  // once, whether the last one was playing or not (a media player's next track; it was drawn only on the next input)
  function goto(key) {
    const j = rows().findIndex(r => r.key === key);
    if (j >= 0) return check(rows()[j], false);
    const p = PAY.get(hud.row && hud.row.key) || {};
    return rv.visit({ key, label: `${String(p.label || '').replace(/\s*R\d+$/, '')} R${key.split(':').pop()}`, op: RT.C.review.lead,
      side: (PAY.get(key) || {}).side }, false);
  }
  // the map chrome's Previous / Next: the round's name and its place in the list
  function nav() {
    const box = el.querySelector('.rp-nav'), n = rows().length, r = hud && hud.row;
    box.hidden = !(spec && spec.chrome === 'map' && n > 1 && r);
    if (box.hidden) return;
    box.querySelector('.rp-nav-l').textContent = `${r.label || ''}  ·  ${rows().indexOf(r) + 1} of ${n}`;
    prefetch(token);                  // the rounds either side of this one
  }
  // ── an interval of the round, to ask about (module comment) ──
  const cut = t => Math.round(t * 100) / 100;
  function armed(on) {
    arm = on;
    el.toggleAttribute('data-arm', on);
    const b = el.querySelector('.rp-sel');
    if (b) b.setAttribute('aria-pressed', String(on || !!sel));
  }
  function select(span) {
    sel = span && span[1] - span[0] >= SPAN_MIN ? [cut(span[0]), cut(span[1])] : null;
    if (rv) rv.span(sel, 'the interval to ask about');
    el.toggleAttribute('data-span', !!sel);
    armed(false);
    const ask = el.querySelector('.rp-ask');
    if (ask && hud && hud.R) {
      const words = sel ? `${clockShort(hud.C, hud.R, sel[0])}-${clockShort(hud.C, hud.R, sel[1])}` : '';
      ask.innerHTML = `${ICON.ask}${esc(sel ? `Ask about ${words}` : ASK_WORDS)}`;
      ask.title = sel ? `Ask about ${words}` : ASK_WORDS;
      ask.dataset.short = spec.chrome === 'map' ? (sel ? `Ask about ${words}` : 'Ask about this') : sel ? `Ask ${words}` : 'Ask';
    }
  }
  // a drag across the seek bar that selects (Shift held, or Select pressed) instead of seeking
  function dragSpan(e) {
    const bar = e.target.closest && e.target.closest('.ov-scrub');
    if (!bar || !rv || !(arm || e.shiftKey) || (hud.row && hud.row.invented)) return;
    e.preventDefault(); e.stopPropagation();
    const input = bar.querySelector('input'), hi = rv.state().hi;
    const at = ev => { const r = input.getBoundingClientRect(); return Math.max(0, Math.min(1, (ev.clientX - r.left) / Math.max(1, r.width))) * hi; };
    const t0 = at(e);
    rv.pause();
    const move = ev => { const t = at(ev); rv.span([Math.min(t0, t), Math.max(t0, t)], ''); rv.seek(t); };
    const up = ev => {
      window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
      const t = at(ev);
      select([Math.min(t0, t), Math.max(t0, t)]);
      if (sel) rv.seek(sel[0]);
    };
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
  }
  el.addEventListener('pointerdown', dragSpan, true);
  // I / O: the interval's start / end at the second on the radar (the other end kept when it still makes a span)
  function mark(end) {
    const t = rv.state().t, hi = rv.state().hi;
    if (hud.row && hud.row.invented) return;
    const a = end ? (sel && sel[0] < t ? sel[0] : Math.max(0, t - SPAN_KEY)) : t;
    const b = end ? t : (sel && sel[1] > t ? sel[1] : Math.min(hi, t + SPAN_KEY));
    select([a, b]);
  }
  // the moment on screen for the Ask tab: the round the reviewer shows (an earlier round of a history sign included);
  // with an interval selected, the interval
  function askMoment() {
    const st = rv ? rv.state() : null;
    const key = st && st.loaded ? String(st.key || '') : '';
    const i = key.lastIndexOf(':');
    if (!spec || !spec.team || i < 0) return;
    const round = +key.slice(i + 1), clock = (rvRoot.querySelector('.sb-clock') || {}).textContent || '';
    const m = sel ? { team: spec.team, demo: key.slice(0, i), round, t0: sel[0], t: sel[1],
      label: `Round ${round}, ${clockShort(hud.C, hud.R, sel[0])}-${clockShort(hud.C, hud.R, sel[1])}` }
      : { team: spec.team, demo: key.slice(0, i), round, t: Math.round(st.t * 100) / 100,
        label: `Round ${round}${clock.trim() ? `, ${clock.trim()}` : ''}` };
    try { sessionStorage.setItem(ASK_MOMENT, JSON.stringify(m)); } catch (e) { return; }
    if (spec.chrome === 'map') {            // the chat's own inline map: it stays, the question box takes the chip
      rv.pause();
      window.dispatchEvent(new CustomEvent('cv-ask-moment', { detail: m }));
      return;
    }
    hide();             // not close(): its onClose would send the Replay tab to the team first
    window.dispatchEvent(new CustomEvent('cv-ask-moment', { detail: m }));
    const to = `#/team/${encodeURIComponent(spec.team)}/ask`;
    if (location.hash !== to) location.hash = to;
  }
  function title() {
    const r = hud && hud.row ? hud.row : null, set = mode === 'overlay' && !el.hasAttribute('data-one');
    el.querySelector('.rp-title').textContent = spec.title || spec.sign || (r && !set ? r.label : `${set ? onRadar().length : rows().length} rounds`);
    nav();
  }

  // ── a list's section and several rounds at once (module comment) ──
  // the list's row on the radar as the round being checked (null while an earlier round or another round of the match is visited)
  const current = () => { const k = hud && hud.row && hud.row.key; return rows().find(r => r.key === k) || null; };
  const onRadar = () => { const cur = current(); return rows().filter(r => r === cur || shown.has(r)); };
  const END = { A: 'A plant', B: 'B plant' };
  // the sidebar's list: its rounds open (one round: the one on the radar; all at once: a checkbox each for the
  // rounds on the radar), each its colour on the radar, name, buy and ending; drawn again only when it changes
  function list_() {
    if (!hud) return;
    const rs = rows(), cur = current(), over = mode === 'overlay';
    listW.hidden = rs.length < 2 || spec.chrome === 'map';
    if (listW.hidden) { hud.listKey = ''; listPick.set([], null); listMulti.set([], []); count(); return; }
    el.querySelector('.rp-list-h').textContent = spec.group || 'Rounds';
    el.querySelector('.rp-lpick').hidden = over;
    el.querySelector('.rp-lmulti').hidden = !over;
    const items = rs.map(r => {
      const facts = [r.buy, r.end !== undefined && (END[r.end] || 'no plant'), r.won === true ? 'won' : r.won === false ? 'lost' : ''].filter(Boolean).join(', ');
      return { key: r.key, text: r.label, cls: `${r.won === true ? 'won' : r.won === false ? 'lost' : ''}${r === cur ? ' in' : ''}`,
        html: `<b><i class="rp-dd-sw" style="--c:${rv.colourOf(r)}" aria-hidden="true"></i>${esc(r.label)}${r.medoid ? ' <em>example</em>' : ''}</b>` +
          (facts ? `<small>${esc(facts)}</small>` : '') };
    });
    const on = over ? rs.filter(r => shown.has(r) || r === cur).map(r => r.key) : null;
    const key = JSON.stringify([over, items, on, cur && cur.key, solo]);
    if (key === hud.listKey) { count(); return; }
    hud.listKey = key;
    if (over) listMulti.set(items, on); else listPick.set(items, cur ? cur.key : null, 'Another round of the match');
    hud.rkey.innerHTML = over ? `<h3 class="rp-h">Rounds on the radar</h3><ol>${items.filter(i => on.includes(i.key)).map(i =>
      `<li><button type="button" class="${i.cls}" data-rpsolo="${esc(i.key)}" aria-pressed="${!!solo && solo.includes(i.key)}" ` +
      `title="${solo && solo.length === 1 && solo[0] === i.key ? 'Every ticked round again' : 'Only this round'}">${i.html}</button></li>`).join('')}</ol>` : '';
    count();
  }
  // the rounds still loading for the radar, under the list
  function count() {
    const box = el.querySelector('.rp-alive'), n = onRadar().length, got = rv ? rv.now().co + 1 : n;
    box.textContent = hud && !listW.hidden && mode === 'overlay' && got < n ? `Loading ${n - got} of ${n} rounds...` : '';
    if (hud && hud.R) meta(hud.R, PAY.get(hud.row && hud.row.key) || {});
  }
  // the rounds ticked in the list: on the radar (none ticked: the round being checked stays; that round
  // unticked: the first one ticked becomes it, the clock kept)
  function tick(keys) {
    const on = new Set(keys), cur = current();
    shown.clear();
    rows().forEach(r => { if (on.has(r.key)) shown.add(r); });
    if (!shown.size && cur) shown.add(cur);
    const next = cur && !shown.has(cur) ? rows().find(r => shown.has(r)) : null;
    together();
    if (next) rv.go(rows().indexOf(next), undefined, true);
  }
  // all at once: the rounds on the radar (null: one, or one round at a time). One round on the radar, or one shown
  // alone, has its team panels (data-one); with more the Players list and the colours stand in for them
  function many() {
    const rs = mode === 'overlay' ? rows().filter(r => shown.has(r) || r === current()) : [];
    el.dataset.mode = mode;
    el.toggleAttribute('data-one', rs.length < 2 || (!!solo && solo.length === 1));
    title();
    el.querySelectorAll('[data-rpmode]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.rpmode === mode)));
    el.querySelector('.rp-listw .rp-modes').hidden = rows().length < 2 || spec.modes === false;
    el.querySelector('.rp-many').hidden = rs.length < 2;
    el.querySelector('.rp-sync').hidden = !rows().some(r => r.st != null && r.st !== 0);
    el.querySelector('.rp-sync [data-v="hit"]').textContent = `Synced at ${spec.moment || 'the moment'}`;
    el.querySelectorAll('[data-rpseg] button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.v === (b.parentElement.dataset.rpseg === 'col' ? col : sync))));
    el.querySelector('[data-rpopt="utils"]').checked = allUtils;
    if (hud) {
      regionsShown(); hud.filters.use(mode === 'overlay' ? 'many' : 'round');
      const one = solo && rows().find(r => r.key === solo[0]);
      hud.only.hidden = !solo;
      hud.only.innerHTML = solo ? `<b>${esc(solo.length === 1 ? `Only ${one ? one.label : 'this round'}` : `Only ${solo.length} rounds`)}</b><span>Show all</span>` : '';
      hud.only.title = 'Every ticked round on the radar again (Escape, or a click on the map)';
      numbers();
    }
    return rs.length > 1 ? rs : null;
  }
  // the ticked rows changed (or how they line up): fetched in batches, drawn as they come; a round shown alone ends
  function together() {
    solo = null;
    const rs = many();
    if (rs) want(api, spec.team, rs.map(r => r.key), true).forEach(p => p.then(known, () => {}));
    rv.together(rs, { sync, utils: allUtils });
    rv.solo(null);
    hud.zoom.sync();                      // the rounds together open on the whole floor
    list_();
  }
  // only these ticked rounds on the radar (a click on a player: his round; a box drawn on the radar: the rounds in it;
  // null: all of them again); the round being checked one of them, the clock kept
  function focus(keys) {
    solo = keys && keys.length && mode === 'overlay' ? keys.slice() : null;
    const next = solo && !solo.includes(current() && current().key) ? rows().find(r => r.key === solo[0]) : null;
    rv.solo(solo);
    many();
    list_();
    if (next) rv.go(rows().indexOf(next), undefined, true);
  }
  const boxing = () => mode === 'overlay' && !!spec && spec.chrome !== 'map' && onRadar().length > 1;
  // a row becomes the round being checked: with several on the radar it joins them and the clock stays; alone, it
  // opens at its own moment; `paused` false plays it (undefined: playing as the last one was)
  function check(r, paused) {
    const j = rows().indexOf(r);
    if (j < 0 || r === current()) return;
    if (mode === 'overlay') { shown.add(r); rv.together(many(), { sync, utils: allUtils }); }
    return rv.go(j, paused, mode === 'overlay');
  }

  // rounds fetched before (the reviewer keeps its decoded ones, the overlay its tracks, and neither asks again): their
  // summary on the rows at once
  function primed() {
    const keys = rows().flatMap(r => [r.key, ...(r.causes || []).map(c => c.key)]).filter(k => ROUNDS.has(`${spec.team}|${k}`));
    return Promise.all(keys.map(k => ROUNDS.get(`${spec.team}|${k}`).then(known, () => {})));
  }

  // ── how a list opens: 'round' with the one round, 'overlay' with every row checked (a row's on: false: not) ──
  async function setMode(m, j) {
    const tk = ++token, rs = rows();
    if (rv) rv.pause();
    wait.textContent = '';
    reviewer();
    placeChrome();
    rvRoot.hidden = false;
    hud.row = null;                     // the sidebar, the round picker and the list drawn again for the round on the radar
    layout();
    await primed();
    if (tk !== token) return;
    shown.clear();
    solo = null;
    let at = j != null ? j : spec.j || 0;
    if (m === 'overlay' && rs.length > 1) {
      rs.filter(r => r.on !== false).forEach(r => shown.add(r));
      const example = rs.findIndex(r => r.medoid && shown.has(r));
      if (j == null) at = example >= 0 ? example : Math.max(0, rs.findIndex(r => shown.has(r)));
      shown.add(rs[at]);
      want(api, spec.team, rs.filter(r => shown.has(r)).map(r => r.key), true).forEach(p => p.then(known, () => {}));
    }
    mode = m === 'overlay' && rs.length > 1 ? 'overlay' : 'round';
    rv.colour(col);
    await rv.open({ sign: spec.sign || '', sentence: spec.sentence || '', lists: [{ name: spec.group || 'Rounds', rows: rs }], j: at, paused: !!spec.paused,
      areas: spec.areas || [], xword: spec.xword, together: shown.size > 1 ? { rows: rs.filter(r => shown.has(r)), sync, utils: allUtils } : null });
    if (tk !== token) return;
    many();
    rounds_();
    list_();
    layout();
    if (spec.regions) setRegions(true);
    prefetch(tk);
    title();
  }
  // the other rounds of the list in the background (batched, after the one on screen), so Next is instant. The map
  // chrome steps one round at a time and has no round picker to fill: only the rounds either side (a smoke question's map
  // fetched and kept all 115 of its rounds, for each answer)
  function prefetch(tk) {
    const j = rv ? rv.state().j : 0, keys = rows().map(r => r.key);
    const ahead = spec.chrome === 'map' ? [keys[j + 1], keys[j - 1]].filter(k => k != null) : [...keys.slice(j + 1), ...keys.slice(0, j)];
    want(api, spec.team, ahead).forEach(p => p.then(x => { if (tk === token) known(x); }, () => {}));
  }
  // the filters (replay_filters.js) on the reviewer: its layers and the grenade kinds left out
  function layers(f) {
    if (!rv) return;
    ['kills', 'bomb', 'names', 'opp', 'mates'].forEach(k => rv.opt(k, f[k]));
    rv.hideUtils(hiddenUtils(f));
  }
  // the regions: the toggle regions_layer.js mounted in the reviewer (one state for the page: CV_REGIONS.on)
  function setRegions(on) {
    const c = rvRoot && rvRoot.querySelector('[data-cvr]');
    if (c && c.checked !== on) { c.checked = on; c.dispatchEvent(new Event('change', { bubbles: true })); }
    regionsShown();
  }
  function regionsShown() {
    if (!hud) return;
    const has = !!(spec && spec.regions !== false && rvRoot.querySelector('[data-cvr]'));
    hud.filters.regionsShown(has, !!(window.CV_REGIONS && window.CV_REGIONS.on));
  }
  document.addEventListener('cv-regions', regionsShown);

  // ── the layout: the radar's size, the panels' width and where they go (module comment above WIDE) ──
  function layout() {
    const root = rvRoot;
    if (el.hidden || !root || root.hidden || !hud) return;
    // the sidebar beside the radar while that leaves the radar at least the mid layout's width, else over it
    const es = getComputedStyle(el), side = parseFloat(es.getPropertyValue(el.hasAttribute('data-folded') ? '--rp-fold-w' : '--rp-side-w')) || 0;
    el.toggleAttribute('data-stack', spec.chrome !== 'map' && el.clientWidth - side < MID);
    const W = root.clientWidth, cs = getComputedStyle(body);
    // inline, the window's height; less what stands above a replay near the top of its page (the Replay tab), so the
    // whole player fits the first screen. Full screen, the screen's. Less the bottom (the transport, the timelines)
    const full = document.fullscreenElement === el, above = sheet || full ? 0 : el.getBoundingClientRect().top + window.scrollY;
    const room = (sheet || full ? el.clientHeight : window.innerHeight - (above < window.innerHeight * TOP_SHARE ? above : 0))
      - el.querySelector('.rp-bar').offsetHeight - foot.offsetHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
    // the width the height allows (the inline map's transport under the radar, in its own column): a two-floor map's
    // radars stand side by side, twice as wide as high
    const avail = (room - (hud.dock.parentElement === root ? hud.dock.offsetHeight : 0)) * (hud.floors || 1);
    let lay = spec.chrome === 'map' ? 'narrow' : W >= WIDE ? 'wide' : W >= MID ? 'mid' : 'narrow';
    // a panel on each side would squeeze the radar well under what the height allows: both panels in one column
    if (lay === 'wide' && W - 2 * P_MIN < WIDE_KEEP * Math.min(avail, W - P_MIN)) lay = 'mid';
    if (root.dataset.lay !== lay) place(lay);
    root.dataset.lay = lay;
    if (lay !== 'narrow') drawerOpen(false);
    const sides = lay === 'wide' ? 2 : 1;
    let size = lay === 'narrow' ? (spec.chrome === 'map' && !full ? W : Math.min(W, Math.max(RADAR_MIN, avail))) : Math.min(avail, W - sides * P_MIN);
    const panel = Math.max(P_MIN, Math.min(P_MAX, Math.floor((W - size) / Math.max(1, sides))));
    size = Math.floor(Math.max(Math.min(RADAR_MIN, W), size));
    root.style.setProperty('--rp-panel', `${panel}px`);
    if (root.style.getPropertyValue('--rp-size') !== `${size}px`) root.style.setProperty('--rp-size', `${size}px`);   // review.js repaints at the new size
    root.style.setProperty('--rp-high', `${Math.floor(size / (hud.floors || 1))}px`);
    requestAnimationFrame(signClear);
  }
  // the panels into the layout's columns (CSS: the grid areas): the scouted team left with the filters under it, at
  // the radar's lower left corner; the corner's tools over the opponents right (mid: one column; narrow: the panels
  // and the filters in the drawer, the tools a row over the radar, where they cover nothing)
  function place(lay) {
    const { L, R } = hud.teams, { colL, colR, drawer, filtersEl: f, legend: n, rkey: k } = hud;
    ({ wide: [[colL, [L, n, f]], [colR, [tools, R, k]]], mid: [[colR, [tools, L, R, n, k, f]]], narrow: [[drawer, [L, R, n, k, f]]] })[lay]
      .forEach(([box, kids]) => kids.forEach(k => box.appendChild(k)));
    if (lay === 'narrow') body.insertBefore(tools, rvRoot);
  }
  let pending = 0;
  const relayout = () => { if (!pending) pending = requestAnimationFrame(() => { pending = 0; layout(); }); };
  const watcher = typeof ResizeObserver === 'function' ? new ResizeObserver(relayout) : null;
  if (watcher) { watcher.observe(el); watcher.observe(foot); }     // the bottom grows (the match's timeline, a lane): the radar shrinks
  window.addEventListener('resize', relayout);

  // ── full screen (the Fullscreen API on the replay; the button again, F or Escape leaves): the button at the
  // transport's right end, or with the map chrome at the end of its slim row ──
  function fullScreen(on) {
    const now = document.fullscreenElement === el;
    if (on === now || !el.requestFullscreen) return;
    if (now) document.exitFullscreen().catch(() => {}); else el.requestFullscreen().catch(() => {});
  }
  function onFull() {
    const on = document.fullscreenElement === el;
    el.toggleAttribute('data-full', on);
    fsb.setAttribute('aria-pressed', String(on));
    fsb.innerHTML = on ? ICON.unfull : ICON.full;
    fsb.title = on ? 'Leave full screen (F or Escape)' : 'Full screen (F)';
    relayout();
  }
  // the transport and the buttons by chrome: the inline map's slim row under its radar (play, the clock, Select, Full
  // screen; the buttons in its row below), else the bottom the replay's whole width (the speed at the end of the left
  // group; the clock, Select, the keys, the drawer and Full screen right of the seek bar; the buttons in the corner)
  function placeChrome() {
    const { ctl, ctr, dock, clk, rate, sel } = hud, actions = el.querySelector('.rp-actions');
    if (spec.chrome === 'map') {
      ctl.querySelector('.rp-tr').append(rate, sel);
      fsb.classList.remove('rp-fs-c');
      ctl.append(clk, fsb);
      rvRoot.appendChild(dock);
      el.querySelector('.rp-bar').appendChild(actions);
    } else {
      // the interval question and the keys under the transport; Full screen in the radar's bottom-left corner beside
      // the zoom; the clock only where the scorebug is not (all at once), it says the same
      ctl.querySelector('.rp-tr').append(rate);
      const tools2 = ctr.querySelector('.rp-tr2') || ctl.querySelector('.rp-tr2');
      ctl.append(tools2);
      tools2.append(sel, keysW);
      ctr.prepend(clk);
      ctr.append(drawerB);
      const zoomBox = hud.stage.querySelector('.rp-zoom');
      fsb.classList.toggle('rp-fs-c', !!zoomBox);         // the radar's bottom-right corner, the zoom in the left one
      if (zoomBox) zoomBox.parentElement.appendChild(fsb); else ctr.append(fsb);
      foot.insertBefore(dock, mline);
      tools.prepend(actions);
    }
  }
  fsb.hidden = !document.fullscreenEnabled;
  fsb.addEventListener('click', () => fullScreen(document.fullscreenElement !== el));
  document.addEventListener('fullscreenchange', onFull);

  // ── what is on the radar now (the actions' argument), and the bar's extra buttons ──
  function moment() {
    const s = rv && rv.state(), r = s ? rows()[s.j] : null, key = s && s.key;
    return { mode, key, demo: key ? key.replace(/:\d+$/, '') : null, round: key ? +key.split(':').pop() : null, t: s ? s.t : null,
      label: r ? r.label : null, keys: onRadar().map(x => x.key) };
  }
  // the view's own buttons, then "Ask about this moment" when the rows name a team
  function actions(list, team, chrome) {
    const box = el.querySelector('.rp-actions');
    box.innerHTML = '';
    const ask = team ? [{ label: ASK_WORDS, short: chrome === 'map' ? 'Ask about this' : 'Ask', cls: 'rp-ask', onClick: askMoment }] : [];
    [...(list || []), ...ask].forEach(a => {
      const b = Object.assign(document.createElement('button'), { type: 'button', className: `rp-tool rp-act${a.cls ? ` ${a.cls}` : ''}`, textContent: a.label || '' });
      b.title = a.title || a.label || '';
      if (a.cls === 'rp-ask') b.insertAdjacentHTML('afterbegin', ICON.ask);     // a button, not the corner's heading
      if (a.short) b.dataset.short = a.short;      // the label shown in the corner (the full words its tooltip)
      b.addEventListener('click', () => { if (a.onClick) a.onClick(moment()); });
      box.appendChild(b);
    });
    box.hidden = !box.children.length;
  }

  // ── open / close ──
  async function open(opts) {
    const tk = ++token;
    opener = document.activeElement;
    el.hidden = false;
    el.scrollTop = 0;
    if (sheet) document.body.classList.add('rp-open');
    wait.textContent = 'Loading the replay...';
    actions(opts.actions, !!opts.team, opts.chrome);
    RT = await runtime(api);
    if (tk !== token) return;
    const list = (opts.rounds || []).map((r, n) => {
      // highlights: items (src/report/highlights.py) drawn in both modes; a name or steamid among them is the player
      // to follow (as `who`, or opts.focus.players): he in colour, his teammates grey (overlay: `mates` as grey dots)
      const items = (r.highlights || r.hl || []).filter(x => x && typeof x === 'object');
      const names = (r.highlights || []).filter(x => typeof x === 'string');
      const focus = opts.focus || {};
      const row = Object.assign({}, r, { key: keyOf(r), n, hl: items,
        who: r.who != null ? r.who : names[0] != null ? names[0] : (focus.players || [])[0],
        lit: items.map(x => ({ t0: x.throw != null ? Math.min(x.throw, x.t) : x.t, t1: Math.max(x.t, x.t1 != null ? x.t1 : x.land != null ? x.land : x.t),
          names: [...(x.by || []), ...(x.to || [])] })) });
      if (row.who != null && row.mates == null) row.mates = focus.dim ? focus.dim === 'teammates' : true;
      row.labelSet = r.label != null;
      if (!row.labelSet) row.label = shortLabel(r.demo, r.round);
      if (r.t0 != null) { row.op = r.op != null ? r.op : r.t0; if (row.st == null) row.st = r.t0; }
      if (row.op == null && row.x == null && row.st == null) row.op = RT.C.review.lead;     // no moment: from round start
      if (opts.chrome === 'map' && row.invented) row.still = true;
      return row;
    });
    if (!list.length) { wait.textContent = 'No round to show.'; return; }
    // one radar shows one map: a list from several maps (the Team overview's counts) asks which map's rounds first
    const of = opts.mapOf || MAP_OF;
    const maps = !opts.map && of ? [...new Set(list.map(r => of(r.demo)).filter(Boolean))] : [];
    if (maps.length > 1) { chooseMap(opts, maps, of); return; }
    let map = opts.map;
    if (!map) {
      try { map = (await fetchRound(api, opts.team, list[0].key)).map; } catch (e) { wait.textContent = `This round could not be loaded: ${e.message}`; return; }
    }
    if (tk !== token) return;
    if (opts.regions !== false) await regions(api, RT, map);
    if (tk !== token) return;
    if (spec && spec.map !== map) reset();
    spec = Object.assign({}, opts, { map, rows: list });
    if (opts.chrome) el.dataset.chrome = opts.chrome; else delete el.dataset.chrome;
    follow = undefined;
    // several rounds at once are told apart by colour (a colour per round) unless the caller asks otherwise
    col = COLOURS.some(([k]) => k === opts.colour) ? opts.colour : 'round'; sync = opts.sync === 'hit' ? 'hit' : 'start'; allUtils = !!opts.utils;
    await setMode(opts.mode === 'overlay' && list.length > 1 ? 'overlay' : 'round', opts.j);
    if (sheet && tk === token) el.querySelector('.rp-close').focus({ preventScroll: true });
  }
  function reset() {
    if (hud) { hud.zoom.destroy(); hud.band.destroy(); if (hud.bugWatch) hud.bugWatch.disconnect(); hud.dock.remove(); hud.filtersEl.remove(); el.appendChild(tools); }
    if (rv) { rv.destroy(); rvRoot.remove(); rv = rvRoot = hud = null; }
  }
  function chooseMap(opts, maps, of) {
    reset();
    spec = null;
    const n = m => opts.rounds.filter(r => of(r.demo) === m).length;
    const name = m => m.replace(/^de_/, '').replace(/^./, c => c.toUpperCase());
    wait.innerHTML = `These rounds are on ${maps.length} maps, and the radar shows one map at a time. Open: ` +
      maps.map(m => `<button type="button" class="rp-act" data-rpmap="${esc(m)}">${esc(name(m))} (${n(m)})</button>`).join(' ');
    wait.querySelectorAll('[data-rpmap]').forEach(b => b.addEventListener('click', () =>
      open(Object.assign({}, opts, { rounds: opts.rounds.filter(r => of(r.demo) === b.dataset.rpmap) }))));
  }
  // a user's Close tells the view (onClose); a view taking the replay down (destroy) only hides it, or leaving the
  // Replay tab by its own links would be sent on to the team overview by onClose
  function close() {
    if (hide() && onClose) onClose();
  }
  function hide() {
    if (el.hidden) return false;
    token += 1;
    fullScreen(false);
    if (rv) rv.pause();
    tip.hide();
    el.hidden = true;
    if (sheet) {
      document.body.classList.remove('rp-open');
      if (opener && opener.focus && document.contains(opener)) opener.focus();
    }
    return true;
  }

  el.querySelector('.rp-listw .rp-modes').addEventListener('click', e => {
    const b = e.target.closest('[data-rpmode]');
    if (b && b.dataset.rpmode !== mode && spec) setMode(b.dataset.rpmode, rv ? rv.state().j : undefined);
  });
  // several rounds: how they are told apart, how they line up, whose grenades
  el.querySelector('.rp-many').addEventListener('click', e => {
    const b = e.target.closest('[data-rpseg] button');
    if (!b || !rv) return;
    if (b.parentElement.dataset.rpseg === 'col') { col = b.dataset.v; rv.colour(col); many(); list_(); } else { sync = b.dataset.v; together(); }
  });
  el.querySelector('[data-rpopt="utils"]').addEventListener('change', e => { allUtils = e.target.checked; if (rv) together(); });
  keysW.firstChild.addEventListener('click', () => keysOpen());
  drawerB.addEventListener('click', () => drawerOpen(!(rvRoot && rvRoot.classList.contains('rp-drawn'))));
  el.querySelector('.rp-side-t').addEventListener('click', () => sideOpen(el.hasAttribute('data-folded')));
  sideOpen((() => { try { return localStorage.getItem(SIDE_KEY) !== '0'; } catch (e) { return true; } })(), false);
  mline.addEventListener('click', e => { const b = e.target.closest('[data-rpkey]'); if (b && rv) goto(b.dataset.rpkey); });
  el.querySelector('.rp-nav').addEventListener('click', e => {
    const b = e.target.closest('[data-rpnav]'), n = rows().length;
    if (b && rv && n > 1) rv.go((rv.state().j + +b.dataset.rpnav + n) % n, true);
  });
  // the keys close on a click anywhere else
  const onDoc = e => { if (!keys.hidden && !keysW.contains(e.target)) keysOpen(false); };
  document.addEventListener('click', onDoc, true);
  const x = el.querySelector('.rp-close');
  if (x) x.addEventListener('click', close);
  // the inline replay takes the keys once clicked anywhere in it (the radar is not focusable by itself)
  el.addEventListener('pointerdown', e => { if (!sheet && !e.target.closest('button, input, select, textarea, a')) el.focus({ preventScroll: true }); });
  const onKey = e => {
    if (el.hidden || (!sheet && !el.contains(document.activeElement))) return;
    if (e.target.closest && e.target.closest('input:not([type="range"]), select, textarea')) return;
    if (e.key === 'Escape') {
      if (document.fullscreenElement === el) fullScreen(false);
      else if (!keys.hidden) keysOpen(false);
      else if (rvRoot && rvRoot.classList.contains('rp-drawn')) drawerOpen(false);
      else if (solo) focus(null);
      else if (sel || arm) select(null);
      else if (sheet) close();
      return;
    }
    if (rv && (e.ctrlKey || e.metaKey) && !e.altKey && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
      e.preventDefault();
      stepRound(e.key === 'ArrowLeft' ? -1 : 1);
      return;
    }
    if (!rv || e.ctrlKey || e.metaKey || e.altKey) return;
    const act = key(e.key);
    if (act) { e.preventDefault(); act(); }
  };
  // a key's action (the module comment lists them)
  function key(k) {
    const s = () => rv.state(), n = rows().length;
    const round = d => () => { if (n > 1) check(rows()[(s().j + d + n) % n]); };
    const play = () => (s().playing ? rv.pause() : rv.play());
    const map = { ' ': play, k: play, K: play, ArrowLeft: () => rv.seek(s().t - 5), ArrowRight: () => rv.seek(s().t + 5),
      j: () => eventJump(-1), J: () => eventJump(-1), l: () => eventJump(1), L: () => eventJump(1),
      f: () => fullScreen(document.fullscreenElement !== el), F: () => fullScreen(document.fullscreenElement !== el),
      i: () => mark(0), I: () => mark(0), o: () => mark(1), O: () => mark(1),
      ArrowUp: round(-1), ArrowDown: round(1), '?': () => keysOpen() };
    if (/^[1-5]$/.test(k)) return () => rv.rate(RATES[+k - 1]);
    const zoom = hud && spec.chrome !== 'map' ? { '+': () => hud.zoom.step(1), '=': () => hud.zoom.step(1), '-': () => hud.zoom.step(-1),
      0: () => hud.zoom.reset() } : {};
    return map[k] || zoom[k] || null;
  }
  document.addEventListener('keydown', onKey);

  return {
    el, open, close, moment,
    // a view's own blocks: slot('top') beside the fold button, 'head' above the round picker (the Replay tab: the way of
    // watching, the match picker, the filter's button), 'foot' under the rounds, 'tools' in the top right corner before
    // Close
    slot: name => el.querySelector(`.rp-slot[data-slot="${name}"]`),
    // a view's filter of the match's rounds (fn(row of the rounds API) -> bool; null: every round): the round picker
    // lists only those it keeps (and the round on the radar), Previous / Next step through them, the timeline fades
    // the others
    filter(fn) { roundOk = typeof fn === 'function' ? fn : null; if (hud && hud.row) rounds_(); },
    destroy() {
      hide(); reset(); roundPick.destroy(); listPick.destroy(); listMulti.destroy();
      document.removeEventListener('keydown', onKey); document.removeEventListener('click', onDoc, true);
      document.removeEventListener('cv-regions', regionsShown); document.removeEventListener('fullscreenchange', onFull);
      window.removeEventListener('resize', relayout); if (watcher) watcher.disconnect(); el.remove();
    },
    // the headless check: how many rounds are on the radar, the reviewer's own state, the layout and the radar's size.
    // `overlay` (several rounds at once) keeps the old overlay's fields for the views and checks that read them
    state: () => {
      const root = rvRoot, s = rv ? rv.state() : null, n = onRadar().length;
      return { open: !el.hidden, mode, rounds: rows().length, round: s,
        overlay: mode === 'overlay' && s ? { sync: s.sync, drawn: s.co + 1, shown: n, t: s.t, lo: 0, hi: s.hi, playing: s.playing, dots: s.drawn - s.opp, opp: s.opp,
          ticks: s.marks, open: !el.hidden, fps: s.fps, solo: null } : null, regions: !!(window.CV_REGIONS && window.CV_REGIONS.on),
        strip: el.querySelectorAll('.rp-rpick .rp-dd-opt').length, side: !el.hasAttribute('data-folded'), loaded: rv ? rows().filter(r => rv.has(r.key)).length : 0,
        layout: root ? root.dataset.lay || null : null, size: root ? parseFloat(root.style.getPropertyValue('--rp-size')) || 0 : 0,
        follow: follow === undefined ? null : follow, events: hud ? hud.timeline.events().length : 0,
        players: hud ? el.querySelectorAll('.rp-team .rp-pl').length : 0, actions: el.querySelectorAll('.rp-actions button').length,
        panel: root ? parseFloat(root.style.getPropertyValue('--rp-panel')) || 0 : 0, list: listW.hidden ? 0 : el.querySelectorAll('.rp-listw .rp-dd-list [data-key]').length,
        ticked: mode === 'overlay' ? onRadar().length : 0, solo: solo ? solo.length : 0, one: el.hasAttribute('data-one'),
        numbers: hud ? el.querySelectorAll('.rp-pnum [data-rpwho]').length : 0,
        chrome: (spec && spec.chrome) || null, span: sel ? sel.slice() : null, armed: arm, colour: col,
        filters: hud ? hud.filters.state() : null, view: rv ? rv.view() : null, zoomed: hud ? hud.zoom.zoomed() : false,
        full: document.fullscreenElement === el, matchline: el.querySelectorAll('.rp-mt .rp-mts').length };
    },
    // the one player; `overlay()` is the same player while several rounds are on the radar (the views that paused it)
    reviewer: () => rv, overlay: () => (mode === 'overlay' ? rv : null),
  };
}

// ── the shared replay over the app (ctx.replay) ─────────────────────────────────────────────────────────────────
let SHEET = null;
let API_BASE = '/api';
let MAP_OF = null;          // demo -> its map (the shell's team), so a list from several maps can be split by map
export function configure({ api, mapOf } = {}) {
  if (api) API_BASE = api.replace(/\/$/, '');
  if (mapOf !== undefined) MAP_OF = mapOf;
}
export function open(opts) {
  if (!SHEET) SHEET = makeReplay(document.body, { api: API_BASE, sheet: true });
  return SHEET.open(opts);
}
export function close() { if (SHEET) SHEET.close(); }
export function state() { return SHEET ? SHEET.state() : { open: false }; }
// what the replay over the app shows now ({mode, key, demo, round, t, label}; null when it is closed)
export function moment() { return SHEET && SHEET.state().open ? SHEET.moment() : null; }
// the replay inside a view (formations, indicators): opts as open() takes them, opened at once when they name rounds
export function mount(el, opts = {}) {
  const r = makeReplay(el, { api: opts.api || API_BASE, onClose: opts.onClose || null });
  if (opts.rounds && opts.rounds.length) r.open(opts);
  return r;
}
// the shell's hook: ctx.replay, on the shell's API object (api.url) or a base path
export function createReplay({ api } = {}) {
  if (api) configure({ api: typeof api === 'string' ? api : api.url ? api.url('/').replace(/\/$/, '') : undefined });
  return { open, close, mount, state, moment };
}
export default { open, close, mount, state, moment, configure, createReplay };
