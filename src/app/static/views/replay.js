// The Replay view (#/team/<id>/replay): the one replay (components/replay.js, mounted inline) full screen: the app's
// sidebar and top bar are hidden while the tab is open (body.rp-tab, restored by dispose()); the replay's Close, in
// its top right corner, goes back to the team. Two ways of watching, switched at the top of the replay's sidebar (its
// slots take the view's blocks): One round, and All at once (every round the filter keeps of the ticked matches on one
// radar). The match picker (components/replay_pick.js, as the replay's round picker under it: each match its opponent,
// score and date, green when the team won it, red when it lost): one round, a match picked plays its first round at
// once; all at once, a checkbox each (the replay's own list then ticks the rounds). The filter, a button under the
// match picker (what it keeps beside it) opening a panel over the page (it moves nothing; outside click or Escape folds
// it), one dropdown a row: the maps and the buys (several may be ticked; none: every one), the side and won or lost, and
// how many rounds it keeps; the sidebar's height below it is the rounds' open list. They narrow the matches and rounds
// listed, the replay's round list and its Previous / Next, and the rounds put on the radar all at once
// (designs/replay_design.md). The way, match and round are kept per team: a reload or a return opens them again.
// Data: GET /api/rounds/matches/<team> (team.json's demos) and GET /api/rounds/match/<team>/<demo> (one demo's rounds),
// src/app/api/rounds.py. Styles: components/replay.css (.rpv), on the theme's tokens.

import { BUY } from '../components/economy_words.js';
import { makePick, float } from '../components/replay_pick.js';

const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const enc = encodeURIComponent;
const cap = w => w.replace(/^./, c => c.toUpperCase());
// the filter's rows: [words, choices [key, words], multi (several may be ticked; none ticked: every one), the words
// with none]; a single one's '' is every round. The maps' choices (null) are the team's matches' maps
const WAYS = [['one', 'One round'], ['all', 'All at once']];
const FILTERS = {
  map: ['Map', null, true, 'All maps'],
  side: ['Side', [['', 'Both'], ['T', 'T'], ['CT', 'CT']], false],
  res: ['Result', [['', 'All'], ['won', 'Won'], ['lost', 'Lost']], false],
  buy: ['Buy', ['pistol', 'eco', 'half', 'force', 'full'].map(b => [b, cap(BUY[b])]), true, 'Any buy'],
};
let live = null;

function css() {
  const href = new URL('../components/replay.css', import.meta.url).href;
  if ([...document.querySelectorAll('link[rel="stylesheet"]')].some(l => l.href === href)) return;
  document.head.appendChild(Object.assign(document.createElement('link'), { rel: 'stylesheet', href }));
}

export async function render(el, ctx) {
  css();
  document.body.classList.add('rp-tab');
  const id = ctx.params.id, team = (ctx.team && ctx.team.name) || 'the team';
  live = { el, ctx, id, matches: [], demo: null, rounds: new Map(), f: { map: [], side: '', res: '', buy: [] },
    handle: null, pick: null, multi: null, fpick: {}, fpop: null, maps: [], way: 'one', ticked: [] };
  el.innerHTML = `<section class="rpv"><p class="rpv__msg" role="status">Loading the matches...</p><div class="rpv__stage"></div></section>`;
  el.addEventListener('click', onClick);
  const msg = el.querySelector('.rpv__msg');
  if (!ctx.replay || typeof ctx.replay.mount !== 'function') { msg.textContent = 'The replay is not available.'; return; }
  sidebar(team);
  try { live.matches = await ctx.api.get(`/rounds/matches/${enc(id)}`, { signal: ctx.signal }); } catch (e) {
    if (e.name !== 'AbortError') msg.textContent = `The matches could not be read: ${e.message}`;
    return;
  }
  if (!live || live.el !== el) return;
  if (!live.matches.length) { msg.textContent = 'This team has no demos yet. Add some in Demos.'; return; }
  drawFilter();
  drawMatches();
  window.addEventListener('pagehide', remember);
  // the choice kept from the last visit, where its matches and round still exist; else the first match
  const was = recalled(), known = d => live.matches.some(m => m.demo === d), ticked = (was.ticked || []).filter(known);
  if (was.way === 'all' && ticked.length) { live.ticked = ticked; way('all'); return; }
  await openMatch(known(was.demo) ? was.demo : live.matches[0].demo, was.round);
}

// the way, match and round kept per team (localStorage), written when the page goes (a reload) or the tab is left:
// the round picked inside the replay included
const KEEP = 'coravela.replay.pick.';
function remember() {
  if (!live || !live.matches.length) return;
  const at = live.handle && live.handle.moment(), round = live.way === 'one' && at && at.demo === live.demo ? at.round : null;
  try { localStorage.setItem(KEEP + live.id, JSON.stringify({ way: live.way, demo: live.demo, round, ticked: live.ticked })); } catch (e) { /* storage off: nothing kept */ }
}
function recalled() {
  try { return JSON.parse(localStorage.getItem(KEEP + live.id)) || {}; } catch (e) { return {}; }
}

// the replay, mounted once (hidden until its first round opens; its Close back to the team), and the view's blocks:
// the way of watching, the match picker and the filter in its sidebar
function sidebar(team) {
  const { el, ctx, id } = live, part = html => Object.assign(document.createElement('div'), { innerHTML: html });
  live.handle = ctx.replay.mount(el.querySelector('.rpv__stage'), { onClose: () => { location.hash = `#/team/${enc(id)}`; } });
  const s = live.handle.slot;
  s('head').append(...part(`<section class="rp-sec"><div class="rp-modes rpv__ways" role="group" aria-label="How many rounds are on the radar">` +
    `${WAYS.map(([k, w]) => `<button type="button" data-rpvway="${k}" aria-pressed="${k === live.way}">${w}</button>`).join('')}</div>` +
    `<h3 class="rp-h">Match</h3><div class="rpv__pick"></div><div class="rpv__multi" hidden></div>` +
    `<div class="rp-dd rp-dd-sm rpv__fw"><button type="button" class="rp-dd-cur rpv__fb" aria-haspopup="dialog" aria-expanded="false"></button>` +
    `<div class="rpv__fpop" role="dialog" aria-label="Filter the rounds" hidden><div class="rpv__frs"></div><p class="rpv__fnote" hidden></p></div></div></section>`).children);
  live.pick = makePick(el.querySelector('.rpv__pick'), { label: "The team's matches", onPick: demo => { if (demo !== live.demo) openMatch(demo); } });
  live.multi = makePick(el.querySelector('.rpv__multi'), { label: "The team's matches on the radar", multi: true, all: 'All matches',
    summary: on => (on.length === 1 ? stripHtml(on[0].html) : `${on.length} matches`), onPick: demos => { live.ticked = demos; drawMatches(); openMany(); } });
  filterPop();
  const x = el.querySelector('.rp-tools .rp-close');      // the corner's Close says where it goes
  if (x) x.title = `Close the replay: back to ${team}`;
}
const stripHtml = h => String(h).replace(/<small>.*$/, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();

// the team's result in a match from its score (the team's rounds first): 'won', 'lost' or '' (a draw, not known)
function result(m) {
  const s = /^(\d+)\D+(\d+)$/.exec(String(m.score || '').trim());
  return !s || +s[1] === +s[2] ? '' : +s[1] > +s[2] ? 'won' : 'lost';
}
const mapKey = m => String(m || '').replace(/^de_/, '');
const mapName = m => (m ? cap(mapKey(m)) : '');

// ── the filter: a match by its map, a round by its side, result and buy ──
const roundFiltered = () => !!(live.f.side || live.f.res || live.f.buy.length);
function keeps(r) {
  const f = live.f;
  return (!f.side || r.side === f.side) && (!f.res || r.won === (f.res === 'won')) && (!f.buy.length || f.buy.includes(r.buy));
}
const shownMatches = () => live.matches.filter(m => !live.f.map.length || live.f.map.includes(mapKey(m.map)));
// the filter's button and its panel over the page: the button toggles it, a click outside it (its own dropdowns' lists
// are inside) or Escape (unless one of its dropdowns is open: that one folds first) folds it
function filterPop() {
  const b = live.el.querySelector('.rpv__fb'), panel = live.el.querySelector('.rpv__fpop');
  const pop = float(panel, b, { onClose: () => b.setAttribute('aria-expanded', 'false') });
  const open = on => { pop.open(on); if (on) b.setAttribute('aria-expanded', 'true'); };
  b.addEventListener('click', () => open(!pop.isOpen()));
  const onDoc = e => { if (pop.isOpen() && !panel.contains(e.target) && !b.contains(e.target)) open(false); };
  const onEsc = e => {
    if (e.key !== 'Escape' || !pop.isOpen() || panel.querySelector('.rp-dd-cur[aria-expanded="true"]')) return;
    e.preventDefault(); e.stopPropagation();
    open(false);
    b.focus({ preventScroll: true });
  };
  document.addEventListener('click', onDoc, true);
  document.addEventListener('keydown', onEsc, true);
  live.fpop = { destroy() { open(false); document.removeEventListener('click', onDoc, true); document.removeEventListener('keydown', onEsc, true); } };
  face();
}
// the button: "Filter" and what it keeps (the choices made), lit while any is made
function face() {
  const b = live.el.querySelector('.rpv__fb'), f = live.f, words = (k, v) => (FILTERS[k][1] || live.maps).find(([x]) => x === v);
  const on = Object.keys(FILTERS).flatMap(k => [].concat(f[k]).filter(Boolean).map(v => (words(k, v) || [v, v])[1]));
  b.classList.toggle('is-set', on.length > 0);
  b.innerHTML = `<b>Filter</b><span class="rpv__fsum">${esc(on.length ? on.join(' · ') : 'Every round')}</span>`;
}
// the rows, built once (a dropdown each, its label beside it; the map's only with several maps), then set to the filter
function drawFilter() {
  const box = live.el.querySelector('.rpv__frs'), choices = opts => opts || live.maps;
  if (!box.children.length) {
    live.maps = [...new Set(live.matches.map(m => mapKey(m.map)).filter(Boolean))].map(m => [m, mapName(m)]);
    box.innerHTML = Object.entries(FILTERS).map(([k, [w]]) => `<div class="rpv__fr" data-rpvf="${k}"${k === 'map' && live.maps.length < 2 ? ' hidden' : ''}>` +
      `<span class="rpv__fl">${w}</span><div class="rp-dd-sm"></div></div>`).join('');
    Object.entries(FILTERS).forEach(([k, [w, , multi]]) => {
      live.fpick[k] = makePick(box.querySelector(`[data-rpvf="${k}"] .rp-dd-sm`), { label: w, multi, onPick: v => {
        live.f[k] = v;
        applyFilter();
      } });
    });
  }
  Object.entries(FILTERS).forEach(([k, [, opts, multi, none]]) => live.fpick[k].set(
    choices(opts).map(([v, t]) => ({ key: v, text: t, html: `<b>${esc(t)}</b>` })), live.f[k], multi ? none : ''));
  face();
}
// how many of the match's rounds the filter keeps (all at once: of the ticked matches' rounds), under the filter
function note(n, of) {
  const box = live.el.querySelector('.rpv__fnote'), data = live.rounds.get(live.demo), all = live.way === 'all';
  box.hidden = all ? n == null : !roundFiltered() || !data;
  if (box.hidden) return;
  const one = live.maps.length > 1 ? ` (${mapName(allMap())}: the radar shows one map, picked under Map)` : '';
  if (all) { box.textContent = n ? `${n} of ${of} rounds on the radar${one}` : 'No round of the ticked matches fits: tick another match or loosen the filter.'; return; }
  const k = data.rounds.filter(keeps).length;
  box.textContent = k ? `${k} of ${data.rounds.length} rounds of this match` : 'No round of this match fits: pick another match.';
}
function applyFilter() {
  const { handle } = live;
  drawFilter();
  handle.filter(roundFiltered() ? keeps : null);
  drawMatches();
  if (live.way === 'all') { openMany(); return; }
  const list = shownMatches();
  if (list.length && !list.some(m => m.demo === live.demo)) { openMatch(list[0].demo); return; }
  note();
  // the round on the radar left out: the match's first round the filter keeps
  const data = live.rounds.get(live.demo), at = handle.moment(), r = data && at && at.demo === live.demo && data.rounds.find(x => x.n === at.round);
  const first = data && data.rounds.find(keeps);
  if (r && !keeps(r) && first) play([{ demo: live.demo, round: first.n }], { mode: 'round' });
}

// ── the match picker ──
function entry(m) {
  const data = live.rounds.get(m.demo), fit = roundFiltered() && data ? `${data.rounds.filter(keeps).length} rounds fit` : '';
  return `<b>${esc(m.opponent ? `vs ${m.opponent}` : m.demo)}</b><span class="rp-dd-score">${esc(m.score || '')}</span>` +
    `<small>${esc([mapName(m.map), m.date, m.event, fit].filter(Boolean).join(' · '))}</small>`;
}
// all at once: the one map on the radar (a radar shows one map): the ticked matches', unless the map filter leaves it out
function allMap() {
  const now = mapKey((live.matches.find(m => m.demo === (live.ticked[0] || live.demo)) || {}).map), f = live.f.map;
  return !f.length || f.includes(now) ? now : f[0];
}
// one round: the match on the radar; all at once: the ticked ones, of that one map (a map left out: its first match ticked)
function drawMatches() {
  const all = live.way === 'all', map = all ? allMap() : null, list = shownMatches().filter(m => !all || mapKey(m.map) === map);
  const items = list.map(m => ({ key: m.demo, cls: result(m), html: entry(m) })), had = live.ticked.length;
  live.el.querySelector('.rpv__pick').hidden = all;
  live.el.querySelector('.rpv__multi').hidden = !all;
  live.ticked = live.ticked.filter(d => list.some(m => m.demo === d));
  if (all && had && !live.ticked.length && list.length) live.ticked = [list[0].demo];
  if (all) live.multi.set(items, live.ticked, 'No match ticked'); else live.pick.set(items, live.demo, 'No match on this map');
}

// a match picked: its rounds read (once), round `at` if the filter keeps it, else its first round (the filter's first) on the replay
async function openMatch(demo, at = null) {
  const { el } = live;
  live.demo = demo;
  drawMatches();
  if (!(await matchRounds(demo)) || !live || live.el !== el || live.demo !== demo) return;
  drawMatches();
  note();
  const rounds = live.rounds.get(demo).rounds || [], first = rounds.find(r => r.n === at && keeps(r)) || rounds.find(keeps) || rounds[0];
  if (first) play([{ demo, round: first.n }], { mode: 'round' });
}

// a match's rounds (the rounds API's rows), read once; null when they could not be read (said on the page)
async function matchRounds(demo) {
  const { el, ctx, id } = live;
  if (live.rounds.has(demo)) return live.rounds.get(demo);
  try { live.rounds.set(demo, await ctx.api.get(`/rounds/match/${enc(id)}/${enc(demo)}`, { signal: ctx.signal })); } catch (e) {
    if (e.name !== 'AbortError' && live && live.el === el) el.querySelector('.rpv__msg').textContent = `This match's rounds could not be read: ${e.message}`;
    return null;
  }
  return live && live.el === el ? live.rounds.get(demo) : null;
}

// ── all at once: every round the filter keeps of the ticked matches on one radar (the replay's list ticks them) ──
async function openMany() {
  const { el } = live, demos = live.ticked.slice();
  const got = await Promise.all(demos.map(matchRounds));
  if (!live || live.el !== el || live.way !== 'all' || live.ticked.join() !== demos.join()) return;
  drawMatches();
  const all = demos.flatMap((d, i) => ((got[i] && got[i].rounds) || []).map(r => ({ demo: d, r })));
  const rounds = all.filter(x => keeps(x.r)).map(x => ({ demo: x.demo, round: x.r.n, label: label(x.demo, x.r.n) }));
  note(rounds.length, all.length);
  if (!rounds.length) return;
  play(rounds, { mode: 'overlay', modes: false, title: `${rounds.length} rounds at once`, group: 'Rounds' });
}
// the way of watching switched: one round opens the match on the radar (or the first ticked), all at once the match
// on the radar ticked
function way(w) {
  if (w === live.way) return;
  live.way = w;
  live.el.querySelectorAll('[data-rpvway]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.rpvway === w)));
  if (w === 'all') {
    if (!live.ticked.length && live.demo) live.ticked = [live.demo];
    drawMatches();
    openMany();
    return;
  }
  note();
  openMatch(live.ticked[0] || live.demo);
}

// a round's name: the opponent and the round; the match's number in its series too when two ticked matches share an opponent
function label(demo, n) {
  const m = live.matches.find(x => x.demo === demo), twin = m && live.ticked.some(d => d !== demo && (live.matches.find(x => x.demo === d) || {}).opponent === m.opponent);
  const no = twin ? (/-(m\d+)(?:-|$)/i.exec(demo) || [])[1] : '';
  return `${m && m.opponent ? `${m.opponent} ` : ''}${no ? `${no} ` : ''}R${n}`;
}

// the one replay, opened again for each choice
function play(rounds, opts) {
  const { el, id, handle } = live;
  el.querySelector('.rpv__msg').hidden = true;
  handle.open({ team: id, rounds, matchLine: true, ...opts });
  handle.el.focus({ preventScroll: true });      // the replay's keys (Space, Ctrl+Left / Right) work at once
}

function onClick(e) {
  const w = live && e.target.closest('[data-rpvway]');
  if (w) way(w.dataset.rpvway);
}

export function dispose() {
  document.body.classList.remove('rp-tab');
  if (!live) return;
  remember();
  window.removeEventListener('pagehide', remember);
  live.el.removeEventListener('click', onClick);
  if (live.pick) live.pick.destroy();
  if (live.multi) live.multi.destroy();
  Object.values(live.fpick).forEach(p => p.destroy());
  if (live.fpop) live.fpop.destroy();
  if (live.handle && live.handle.destroy) live.handle.destroy();
  live = null;
}
