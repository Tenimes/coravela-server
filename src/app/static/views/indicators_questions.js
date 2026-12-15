// The coach's questions on top of every Indicators tab (designs/coach_questions.md; the result is
// src/layer3_reads/findings/questions.py's questions_<side>.json, served as /api/indicators/<team>/<map>/questions).
// A tab is never empty: each question a coach brings to it is one row with the team's count, the comparison (their
// own rounds otherwise, the other teams), a level (Finding, Lead, or nothing in their data) and its rounds to watch
// in the shared replay. Findings and leads first, then the list's order. No words beyond the question: the buys,
// sites and grenades are symbols (components/symbol.js).
import { esc } from '../components/badge.js';
import * as Y from '../components/symbol.js';
import { replaySlot, where } from './indicators_common.js';
import { visible } from '../components/roster_shown.js';

const CSS_HREF = new URL('../components/questions.css', import.meta.url).href;
const ORDER = { Finding: 0, Lead: 1 };
const MIN_PCT_ROUNDS = 20;      // a percentage only for 20 rounds or more (visual_language.md section 5)
const TOKEN = {
  eco: s => Y.buy('eco', s), half: s => Y.buy('half', s), force: s => Y.buy('force', s), full: s => Y.buy('full', s),
  A: () => Y.site('A'), B: () => Y.site('B'), awp: () => Y.weapon('AWP'), nades: () => Y.grenades(),
  smoke: () => Y.util('smoke'), flash: () => Y.util('flash'), molotov: () => Y.util('molotov'), he: () => Y.util('he'),
};

function ensureCss() {
  if (document.querySelector(`link[href="${CSS_HREF}"]`)) return;
  document.head.appendChild(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: CSS_HREF }));
}

// the question's words, each {token} drawn as its symbol; the plain form (the token's word) for the replay's title
const words = (ask, side) => esc(ask).replace(/\{(\w+)\}/g, (m, k) => (TOKEN[k] ? `<span class="sym-in">${TOKEN[k](side)}</span>` : m));
const plain = ask => ask.replace(/\{(\w+)\}/g, (m, k) => ({ nades: 'grenades', awp: 'AWP', full: 'full buy', eco: 'eco', force: 'force buy', half: 'half buy' }[k] || k));
const of = (k, n) => (n ? `<b>${k}</b>&nbsp;of&nbsp;${n}${n >= MIN_PCT_ROUNDS ? ` <span class="cq-pc">${Math.round(k / n * 100)}%</span>` : ''}` : '<span class="cq-none">none</span>');
const quiet = (k, n) => (n == null ? '' : n ? `${k}&nbsp;of&nbsp;${n}` : 'none');

function row(a, side, on, cols) {
  const lv = a.level === 'Finding' || a.level === 'Lead' ? `<b class="cq-lv cq-lv--${a.level.toLowerCase()}">${a.level}</b>` : '';
  const who = a.name ? ` <b class="cq-name">${esc(a.name)}</b>` : '';
  const yes = a.rounds.yes.length, no = a.rounds.no.length;
  const btn = (list, n, label) => (n ? `<button type="button" class="iv-play${on === list ? ' on' : ''}" data-cq-watch="${esc(a.id)}|${list}" title="${label}">${list === 'yes' ? 'Watch' : 'Not'}&nbsp;${n}</button>` : '');
  const note = a.note ? ` title="${esc(a.note)}"` : '';
  return `<tr class="cq-row cq-row--${a.level === 'Finding' ? 'finding' : a.level === 'Lead' ? 'lead' : 'rest'}${on ? ' on' : ''}" data-cq="${esc(a.id)}">` +
    `<td class="cq-ask">${words(a.ask, side)}${who}</td>` +
    `<td class="num cq-team" data-h="They">${a.level === 'Not measured' ? '' : of(a.k, a.n)}</td>` +
    (cols.else ? `<td class="num cq-else" data-h="Otherwise">${a.kind === 'cond' ? quiet(a.k0, a.n0) : ''}</td>` : '') +
    (cols.field ? `<td class="num cq-field" data-h="Other teams">${quiet(a.fk, a.fn)}</td>` : '') +
    `<td class="cq-verdict"${note}>${lv}<span>${esc(a.verdict)}</span></td>` +
    `<td class="cq-watch">${btn('yes', yes, 'The rounds where they did')}${btn('no', no, 'The rounds where they did not')}</td></tr>`;
}

/** The tab's questions into `host`; returns {dispose}. Without the result (not computed yet) the host stays empty. */
export async function mountQuestions(host, ctx, tab) {
  if (!host) return { dispose() {} };
  ensureCss();
  const at = where(ctx), side = tab === 'pushing' ? 'CT' : at.side;
  let D;
  try { D = await ctx.api.get(`/indicators/${encodeURIComponent(at.team)}/${encodeURIComponent(at.map)}/questions?side=${side}`); } catch (e) { return { dispose() {} }; }
  // a question about one player stays out when the report hides him (a stand-in)
  const list = visible((D.tabs || {})[tab] || [], a => [a.name, a.steamid, a.sid]).map((a, i) => ({ a, i })).sort((p, q) => (ORDER[p.a.level] ?? 2) - (ORDER[q.a.level] ?? 2) || p.i - q.i).map(p => p.a);
  if (!list.length) return { dispose() {} };
  const slot = replaySlot(ctx, at.team, tab === 'pushing');
  const ui = { id: '', list: '', all: false };   // all: every question, not only the findings and leads
  const n = lv => list.filter(a => a.level === lv).length;
  const counts = [[n('Finding'), 'finding'], [n('Lead'), 'lead']].filter(([k]) => k).map(([k, w]) => `${k} ${w}${k > 1 ? 's' : ''}`);
  const rounds = (a, which) => a.rounds[which].map(([key, t]) => {
    const cut = key.lastIndexOf(':');
    return { demo: key.slice(0, cut), round: +key.slice(cut + 1), key, label: D.labels[key] || key, x: null, t0: t, marks: t ? [{ t, label: 'the moment' }] : [] };
  });
  // folded to the findings and leads: the list is the same for every level of the tab, its full table one click away
  const top = list.filter(a => a.level === 'Finding' || a.level === 'Lead');
  function draw() {
    const shown = ui.all ? list : top;
    // a comparison column no shown question has (a player's own questions have neither) is left out, not drawn empty
    const cols = { else: shown.some(a => a.kind === 'cond'), field: shown.some(a => a.fn != null) };
    const more = list.length > top.length
      ? `<button type="button" class="iv-play" data-cq-all>${ui.all ? 'Only the findings and leads' : `All ${list.length} questions`}</button>` : '';
    host.innerHTML = `<section class="cq" data-cq-tab="${esc(tab)}"><header class="cq-head"><h2>What a coach asks</h2>` +
      `<p>${list.length} questions on every ${esc(side)} round of this map, whatever is picked above${counts.length ? `; ${counts.join(', ')}` : '; nothing sets them apart'}</p>${more}</header>` +
      (shown.length ? `<div class="cq-tbl"><table><thead><tr><th></th><th class="num">${esc(D.team)}</th>${cols.else ? '<th class="num">Otherwise</th>' : ''}${cols.field ? '<th class="num">Other teams</th>' : ''}<th></th><th></th></tr></thead>` +
      `<tbody>${shown.map(a => row(a, side, ui.id === a.id ? ui.list : '', cols)).join('')}</tbody></table></div>` : '') +
      `<div class="cq-rp" data-cq-rp${ui.id ? '' : ' hidden'}></div></section>`;
  }
  function watch(id, which) {
    const a = list.find(x => x.id === id);
    if (!a) return;
    if (ui.id === id && ui.list === which) { Object.assign(ui, { id: '', list: '' }); slot.clear(); draw(); return; }
    Object.assign(ui, { id, list: which });
    draw();
    const rs = rounds(a, which), said = `${plain(a.ask)}${a.name ? `: ${a.name}` : ''}${which === 'no' ? ' (the rounds without)' : ''}`;
    slot.show(`cq|${tab}|${id}|${which}`, rs, 0, { title: said, sign: said, sentence: said, moment: 'the moment' }, () => {});
    slot.attach(host.querySelector('[data-cq-rp]'));
  }
  const onClick = e => {
    if (e.target.closest('[data-cq-all]')) { ui.all = !ui.all; draw(); if (ui.id) slot.attach(host.querySelector('[data-cq-rp]')); return; }
    const b = e.target.closest('[data-cq-watch]');
    if (b) { const [id, which] = b.dataset.cqWatch.split('|'); watch(id, which); }
  };
  host.addEventListener('click', onClick);
  draw();
  host.__cq = { D, list, watch };
  return { dispose() { host.removeEventListener('click', onClick); slot.clear(); } };
}
