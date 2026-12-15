// Indicators, Findings (#/team/<id>/map/<map>/<side>/indicators/findings): what a coach can plan against, from
// results/<map>/findings_<side>.json (src/layer3_reads/findings/result.py, designs/indicators_v2_design.md section 6).
// At most FINDINGS_PAGE_MAX cards, Strong first, then the leads under one line. Almost wordless: a card is its one
// sentence (short form, findings_short.js), one line of facts as marks and numbers (its level, when you know, the
// matches it held up in, the other teams' count), the action as one short imperative, the counts in one aligned
// table and its rounds to watch in the shared replay (ctx.replay through indicators_common.replaySlot), opened at the
// checkpoint (a read), at freeze end (a situation) or at the event (a habit). Every explanation (when exactly, how it
// held up, what a lead is short of, whose it is, the luck check, the facts) is in the "Why it counts" fold. Under the
// cards, always: "Checked, and not there", one line per question, its words folded.
import { ensureCss, where, stateBox, replaySlot } from './indicators_common.js';
import { esc } from '../components/badge.js';
import * as Y from '../components/symbol.js';
import { terse, act, checkedLine } from './findings_short.js';
import { mountQuestions } from './indicators_questions.js';

const CSS_HREF = new URL('../components/findings.css', import.meta.url).href;
const KIND = { B: 'Read', A: 'Before the round', C: 'Habit', D: "The coach's idea" };
const ORIGIN = { theirs: 'Theirs', map_follow: "The map's, and they follow it", map_break: "The map's, and they break it" };
// a habit's origin is a count against the other teams' rounds, not a test of a law
const ORIGIN_HABIT = { theirs: 'Theirs: other teams do it less', map_follow: 'Other teams do it as often' };
// a lead: the one check it is short of, in a coach's words
const SHORT = { decision: 'no clear action follows from it', time: 'it comes too late to act on',
  gain: 'the rate to expect is too close to their usual', reliable: 'it has not repeated in enough matches yet' };
const SHORT_HABIT = { gain: 'it is not his often enough, nor his alone', reliable: 'it shows in too few matches' };
const MIN_PCT_ROUNDS = 20;   // a percentage only for 20 rounds or more (visual_language.md section 5)
const MAX_DOTS = 12;         // the held-up dots: one per match, a longer run is the numbers alone
let view = null;

function ensureFindingsCss() {
  if (typeof document === 'undefined' || document.querySelector(`link[href="${CSS_HREF}"]`)) return;
  document.head.appendChild(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: CSS_HREF }));
}

// ── words and numbers ────────────────────────────────────────────────────────────────────────────────────────────
const cap = s => (s ? s[0].toUpperCase() + s.slice(1) : '');
const pct = (k, n) => `${Math.round((k / n) * 100)}%`;
const of = (k, n) => (n ? `<b>${k}</b>&nbsp;of&nbsp;${n}` : '<span class="faint">none</span>');
const gloss = (k, n) => (n >= MIN_PCT_ROUNDS ? `<span class="faint">${pct(k, n)}</span>` : '');
const BUYS = [['force buy', 'force'], ['half buy', 'half'], ['full buy', 'full'], ['eco', 'eco']];
// a sentence with its grenades and buys led by their symbols (the words stay)
function sentence(text, side) {
  let h = Y.iconize(esc(text));
  for (const [w, b] of BUYS) {
    const re = new RegExp(`\\b(an? )?(${w})\\b`);
    const icon = Y.buyIcon(b, side);
    if (icon && re.test(h)) { h = h.replace(re, (m, a, word) => `${a || ''}<span class="sym-in">${icon}${word}</span>`); break; }
  }
  return h;
}
// one clock on every card: seconds since freeze end first (as the sentences say "by 15 s in"), the round clock after
const clockOf = (t, clk) => `${Math.round(t)}&nbsp;s in (${esc(clk)})`;

function whenText(c, D) {
  const w = c.when || {};
  if (w.words) return esc(w.words);
  if (w.kind === 'pre') return 'Before the round: the whole freeze time.';
  if (w.kind === 'habit') return w.t == null ? 'Any round: prepare for it.' : `Any round, usually ${clockOf(w.t, w.clock)}: prepare for it.`;
  const open = w.open ? ` In ${pct(w.open.k, w.open.n)} of their ${D.side} rounds the ${D.side === 'CT' ? 'T hit' : 'hit'} has not come by then.` : '';
  const lead = c.lead != null ? ` The hit comes ${Math.round(c.lead)}&nbsp;s later at the median.` : '';
  return `${clockOf(w.t, w.clock)}.${D.side === 'T' ? lead : open}`;
}
// the matches it held up in, as numbers: a merged habit counts its weakest line
function heldCount(c) {
  if (c.kind === 'C' && (c.members || []).length) {
    const ms = c.members;
    return { up: Math.min(...ms.map(m => m.up)), n: Math.max(...ms.map(m => m.matches)) };
  }
  return { up: c.up, n: c.kind === 'C' ? ((c.held || {}).n || c.matches) : c.matches };
}
function heldText(c) {
  const h = c.held || {}, { up, n } = heldCount(c);
  if (c.kind === 'C' && (c.members || []).length) return `${c.members.length === 1 ? 'In' : 'Each line in at least'} ${up} of ${n} matches; a count, not a test.`;
  if (c.kind === 'C') return `In ${up} of ${n} matches; a count, not a test.`;
  const dir = `${c.up} of ${c.matches} matches`;
  if (h.folds != null && h.k != null) return `${dir}; picked again without each match, then right ${h.k} of ${h.n} on it.`;
  if (h.k == null && (c.team_only || h.what)) return `${dir}; ${esc(h.what || 'not yet picked again without each match')}.`;
  if (h.what && h.k != null && h.expect == null) return `${dir}; ${esc(h.what)}: ${h.k} of ${h.n}.`;
  if (h.expect != null && h.n) return `${dir}; each match left out: ${h.k} of ${h.n}, the other matches' rate gives about ${Math.round(h.expect)}.`;
  return `${dir}.`;
}

// ── the facts line: marks and numbers, each one's words in its tooltip and the fold ──────────────────────────────
const LEVEL = { Strong: '<span class="ib t2">Strong</span>', Habit: '<span class="ib t2 fd-habit">Habit</span>', Lead: '<span class="ib t1">Lead</span>' };
// when you know, as the clock mark and its second (a read, a habit's usual moment), or the moment's name
function whenShort(c) {
  const w = c.when || {};
  if (w.kind === 'pre') return /sighting/.test(w.words || '') ? 'first sighting' : 'freeze time';
  return w.t == null ? '' : `${Math.round(w.t)}&nbsp;s`;
}
function heldDots(up, n) {
  if (!n || n > MAX_DOTS) return '';
  return `<span class="fd-dots" aria-hidden="true">${Array.from({ length: n }, (_, i) => `<i${i < up ? ' class="on"' : ''}></i>`).join('')}</span>`;
}
// the other teams' count beside their mark (the hollow square of the table's "Other teams" row)
function fieldOf(c) {
  if (c.field && c.field.n) return c.field;
  const fm = (c.members || []).filter(m => m.field && m.field.n);
  return fm.length === 1 && c.members.length === 1 ? fm[0].field : null;
}
function factsLine(c, D, inLeads) {
  const when = whenShort(c), { up, n } = heldCount(c), f = fieldOf(c);
  const level = inLeads ? `<span class="ib t1 fd-bare" role="img" aria-label="Lead" title="Lead"></span>` : (LEVEL[c.level] || LEVEL.Lead);
  const item = (tip, body) => `<span class="fd-f" title="${esc(tip.replace(/&nbsp;/g, ' '))}">${body}</span>`;
  const fieldTip = f ? `Other teams: ${f.k} of ${f.n}${f.n0 ? `, otherwise ${f.k0} of ${f.n0}` : ''}` : '';
  return `<div class="fd-line">${level}` +
    (when ? item(`When you know: ${whenText(c, D)}`, `${Y.mark('time', 'When you know')}<span>${when}</span>`) : '') +
    (n ? item(`Held up: ${heldText(c)}`, `${heldDots(up, n)}<span>${up}&nbsp;/&nbsp;${n} matches</span>`) : '') +
    (f ? item(fieldTip, `<span class="fd-mark is-field" aria-hidden="true"></span><span>${f.k}&nbsp;of&nbsp;${f.n}</span>`) : '') +
    `</div>`;
}

// ── the figures: one table, numbers right-aligned ────────────────────────────────────────────────────────────────
function counted(c) {
  const p = terse(c.counted || c.phrase);
  const site = c.y && (c.y.value === 'A' || c.y.value === 'B') ? `${Y.site(c.y.value)} ` : '';
  return `${site}${esc(c.y && c.y.player && p.startsWith(c.y.player) ? p : cap(p))}`;
}
const fieldLabel = '<span class="fd-mark is-field"></span>Other teams';
// a merged habit (who stands where, their early utility): one line per habit, its rounds and the other teams'
function habitLines(c, D) {
  const field = c.members.some(m => m.field);
  const rows = c.members.map((m, i) => `<tr><td>${sentence(terse(m.words), D.side)}</td>` +
    `<td class="num">${of(m.k, m.n)} ${gloss(m.k, m.n)}</td>${field ? `<td class="num faint">${m.field ? `${m.field.k}&nbsp;of&nbsp;${m.field.n}` : ''}</td>` : ''}` +
    `<td>${(m.rounds.both || []).length ? `<button type="button" class="iv-play" data-watch="m${i}|both">Watch</button>` : ''}</td></tr>`).join('');
  return `<div class="fd-figs fd-members"><table><thead><tr><th></th><th class="num">Rounds</th>${field ? `<th class="num">${fieldLabel}</th>` : ''}<th></th></tr></thead>` +
    `<tbody>${rows}</tbody></table></div>`;
}
function figures(c, D) {
  const habit = c.kind === 'C';
  if (habit && (c.members || []).length) return habitLines(c, D);
  // a habit's sentence already names what is counted; a read's head says what Then and Otherwise count
  const head = habit ? `<th></th><th class="num">Rounds</th>${c.own ? '<th class="num">Of the team\'s</th>' : ''}`
    : `<th>${counted(c)}</th><th class="num">Then</th><th class="num">Otherwise</th>`;
  const row = (label, r, cls = '', tip = '') => habit
    ? `<tr class="${cls}"><td>${label}</td><td class="num">${of(r.k, r.n)} ${gloss(r.k, r.n)}</td>${c.own ? `<td class="num">${r.own ? of(r.own.k, r.own.n) : ''}</td>` : ''}</tr>`
    : `<tr class="${cls}"><td>${label}</td><td class="num"${tip}>${of(r.k, r.n)} ${gloss(r.k, r.n)}</td><td class="num">${r.n0 == null ? '' : `${of(r.k0, r.n0)} ${gloss(r.k0, r.n0)}`}</td></tr>`;
  const expect = c.expect != null && !habit ? ` title="Expect about ${Math.round(c.expect * 100)}%"` : '';
  const who = habit && c.y && c.y.player ? c.y.player : D.team;      // a player's habit: his own count
  const rows = [row(`<span class="fd-mark"></span>${esc(who)}`, c, 'is-team', expect)];
  (c.versions || []).forEach(v => rows.push(row(esc(cap(terse(v.words))), v, 'is-version')));
  if (c.field) rows.push(row(fieldLabel, c.field, 'is-field'));
  (c.controls || []).forEach(v => rows.push(row(`${esc(D.team)}, ${esc(terse(v.words))}`, v, 'is-version')));
  return `<div class="fd-figs"><table><thead><tr>${head}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`;
}
// a story's other cells: each its own line, its own rounds
function members(c, D) {
  const ms = c.members || [];
  if (!ms.length || !c.story) return '';
  return `<div class="fd-figs fd-members"><table><thead><tr><th></th><th class="num">${esc(D.team)}</th>` +
    `<th class="num">Otherwise</th><th class="num">${fieldLabel}</th><th></th></tr></thead><tbody>${ms.map((m, i) => `<tr><td>${sentence(terse(m.words), D.side)}</td>` +
    `<td class="num">${of(m.k, m.n)}</td><td class="num">${of(m.k0, m.n0)}</td><td class="num faint">${m.field ? `${m.field.k}&nbsp;of&nbsp;${m.field.n}` : ''}</td>` +
    `<td>${m.rounds && (m.rounds.both || []).length ? `<button type="button" class="iv-play" data-watch="m${i}|both">Watch ${m.rounds.both.length}</button>` : ''}</td></tr>`).join('')}</tbody></table></div>`;
}

// ── the rounds to watch ───────────────────────────────────────────────────────────────────────────────────────────
// which of the three lists a button plays, in the card's own direction: a "they do not" card's rounds are its x_only
function lists(c) {
  const R = c.rounds || {}, neg = !!c.negated, side = c.kind === 'B' ? 'without the sign' : 'otherwise';
  const holds = neg ? 'x_only' : 'both', fails = neg ? 'both' : 'x_only';
  const out = [];
  if (c.kind === 'C' && (c.members || []).length) return out;      // each line has its own Watch
  if (c.kind === 'C') {   // a habit: his rounds with it, his rounds without it, a teammate's
    const n = k => (R[k] || []).length;
    if (n('both')) out.push(['both', `Watch ${n('both')}`, 'His rounds with it']);
    if (n('x_only')) out.push(['x_only', `${n('x_only')} without it`, 'His rounds without it']);
    if (n('y_only')) out.push(['y_only', `${n('y_only')} by a teammate`, 'The rounds a teammate did it']);
    return out;
  }
  if ((R[holds] || []).length) out.push([holds, `Watch ${R[holds].length}`, 'The rounds where it held']);
  if ((R[fails] || []).length) out.push([fails, `${R[fails].length} exception${R[fails].length === 1 ? '' : 's'}`, 'The rounds where it did not hold']);
  if (!neg && (R.y_only || []).length) out.push(['y_only', `${R.y_only.length} anyway`, `The rounds ${side} where it happened anyway`]);
  return out;
}
const HABIT_MOMENT = { push: 'the push', entry: 'the entry', lurk: 'the lurk', opening_death: 'the death', spot: 'the hold', utility: 'the grenade' };
const MOMENT = { read: c => `by ${Math.round(c.when.t)} s in`, pre: () => 'freeze end',
  habit: (c, t) => (t ? HABIT_MOMENT[c.y.cls] || 'the moment' : 'freeze end') };
function roundsOf(c, key, D) {
  const [src, list] = key.startsWith('m') ? [c.members[+key.slice(1).split('|')[0]], key.split('|')[1]] : [c, key];
  return (src.rounds[list] || []).map(r => {
    const at = r.key.lastIndexOf(':');
    return { demo: r.key.slice(0, at), round: +r.key.slice(at + 1), key: r.key, label: D.labels[r.key] || r.key, t0: r.t,
      marks: [{ t: r.t, label: (MOMENT[c.when.kind] || MOMENT.habit)(c, r.t) }] };
  });
}

// ── a card ──────────────────────────────────────────────────────────────────────────────────────────────────────
// what the card is and whose, what a lead is short of: words for the fold
function about(c) {
  const g = c.gates || {}, short = Object.keys(SHORT).filter(k => g[k] === false);
  const words = short.map(k => (c.kind === 'C' && SHORT_HABIT[k]) || SHORT[k]);
  if (c.needs) words.unshift(`needs ${c.needs}`);
  const kind = c.by === 'grid' ? 'From the grid' : c.kind === 'B' ? `Read by ${Math.round(c.when.t)} s in`
    : c.kind === 'C' ? 'Any round, a count' : KIND[c.kind];
  const origin = c.kind === 'C' ? (ORIGIN_HABIT[c.origin] || '') : (ORIGIN[c.origin] || '');
  return { short: words.length ? `${cap(words.join('; '))}.` : '', kind: [kind, origin].filter(Boolean).join('. ') + '.' };
}
// a p or q as people read it: two significant digits (0.016, 0.0065), never the float's sixteen
const pv = x => (x == null ? '' : +x >= 0.1 ? (+x).toFixed(2) : String(+(+x).toPrecision(2)));
function why(c, D) {
  const A = about(c), lines = [];
  if (A.short) lines.push(esc(A.short));
  lines.push(esc(A.kind));
  lines.push(`When you know: ${whenText(c, D)}`, `Held up: ${heldText(c)}`);
  if (c.expect != null && c.kind !== 'C') lines.push(`Expect about ${Math.round(c.expect * 100)}% on a new match.`);
  if (c.action && act(c.action) !== c.action) lines.push(`What to do: ${esc(c.action)}`);
  if (c.words && terse(c.words) !== c.words) lines.push(`In full: ${sentence(c.words, D.side)}`);
  const p = c.story ? c.story.p : c.p;
  if (p != null) lines.push(c.story ? `Luck check: p ${pv(p)} for the story of ${c.story.size} cells (its smallest cell's p times ${c.story.size}).`
    : `Luck check: p ${pv(p)}, exact within matches${c.q != null ? `, ${pv(c.q)} once the other signs tested are counted` : ''}.`);
  if (c.family_n) lines.push(`One of ${c.family_n} questions in its family (${esc(c.family)}).`);
  if (c.kind === 'C') lines.push('A habit is a count, not a test: how often, in how many matches, and whose.');
  (c.facts || []).forEach(f => lines.push(esc(f)));
  if (c.story) lines.push(esc(cap(c.story.words)) + '.');
  (c.members || []).forEach(m => m.origin === 'theirs' && lines.push(`${esc(m.words)}: their own, other teams do it less.`));
  (c.members || []).forEach(m => (m.facts || []).length && lines.push(`${esc(m.words)}: ${m.facts.map(esc).join(' ')}`));
  (c.versions || []).forEach(v => v.p != null && lines.push(`${esc(cap(v.words))}: p ${pv(v.p)}.`));
  (c.controls || []).forEach(v => v.p != null && lines.push(`${esc(cap(v.words))}: p ${pv(v.p)}.`));
  const root = !c.story && c.kind !== 'C' && (c.members || []).length ? `<div class="fd-figs fd-members"><table><thead><tr><th>The same reading, other moments and counts</th>` +
    `<th class="num">${esc(D.team)}</th><th class="num">Otherwise</th><th class="num">Other teams</th></tr></thead><tbody>${c.members.map(m => `<tr><td>${sentence(cap(m.words), D.side)}</td>` +
    `<td class="num">${of(m.k, m.n)}</td><td class="num">${of(m.k0, m.n0)}</td><td class="num faint">${m.field ? `${m.field.k}&nbsp;of&nbsp;${m.field.n}` : ''}</td></tr>`).join('')}</tbody></table></div>` : '';
  return `<details class="iv-fold fd-why"><summary>Why it counts</summary><ul>${lines.map(l => `<li>${l}</li>`).join('')}</ul>${root}</details>`;
}
function card(c, D, ui, inLeads) {
  const on = k => ui.card === c.id && ui.list === k;
  const btns = lists(c).map(([k, label, tip]) => `<button type="button" class="iv-pill${on(k) ? ' on' : ''}" data-watch="${k}"` +
    ` aria-pressed="${on(k)}"${tip ? ` title="${esc(tip)}"` : ''}>${esc(label)}</button>`).join('');
  const open = ui.card === c.id, todo = act(c.action);
  return `<article class="fd-card" data-card="${esc(c.id)}">` +
    `<div class="fd-grid${c.kind === 'C' && (c.members || []).length ? ' fd-grid-wide' : ''}"><div class="fd-say"><p class="fd-sentence">${sentence(terse(c.words), D.side)}</p>` +
    `${factsLine(c, D, inLeads)}${todo ? `<p class="fd-do">${sentence(todo, D.side)}</p>` : ''}</div>${figures(c, D)}</div>` +
    `${members(c, D)}<div class="fd-watch">${btns}</div>` +
    (open ? `<div class="fd-rp"><div class="iv-rp" data-rp></div><div class="rl-wrap"><table class="rl"><tbody data-rl></tbody></table></div></div>` : '') +
    `${why(c, D)}</article>`;
}

// what was checked and came back empty: one line each (what was asked, what came of it), its words folded
function checked(D) {
  const rows = (D.checked || []).map(x => {
    const L = checkedLine(x.words);
    return `<li><details class="iv-fold"><summary><span>${esc(L.what)}</span><span class="fd-came">${esc(L.came)}</span></summary>` +
      `<p>${esc(x.words)}</p></details></li>`;
  }).join('');
  const H = D.hidden || {}, over = H.over_limit || 0, failed = H.failed != null ? H.failed : (H.n || 0) - over;
  const more = [over ? `${over} more not shown (${H.limit || 12}-card limit)` : '', failed ? `${failed} more failed the checks` : '']
    .filter(Boolean).join(', ');
  return `<section class="fd-checked"><h2>Checked, and not there</h2>${rows ? `<ul>${rows}</ul>` : '<p class="faint">No family came back empty.</p>'}` +
    `${more ? `<p class="faint" title="The luck check, the buy, or too few rounds">${more}.</p>` : ''}</section>`;
}

// ── the view ────────────────────────────────────────────────────────────────────────────────────────────────────
export async function render(el, ctx) {
  ensureCss();
  ensureFindingsCss();
  const at = where(ctx);
  stateBox(el, 'Reading', 'Loading the findings...');
  let D;
  try { D = await ctx.api.get(`/indicators/${encodeURIComponent(at.team)}/${encodeURIComponent(at.map)}/findings?side=${at.side}`); } catch (e) {
    if (e.status && e.status !== 404) stateBox(el, 'Could not read it', esc(e.message));
    else stateBox(el, 'Not ready yet', `The findings have not been computed for this team and map yet. Add its demos, or press Read again, on the <a href="#/team/${esc(at.team)}/demos">Demos</a> tab.`);
    view = null;
    return;
  }
  view = mount(el, ctx, D, at);
}

function head(D) {
  const leads = D.cards.filter(c => c.level === 'Lead').length, found = D.cards.length - leads;
  const count = (k, w) => `${k} ${w}${k === 1 ? '' : 's'}`;
  const title = !D.cards.length ? `Nothing to plan against yet on ${D.side}` : `${count(found, 'finding')}, ${count(leads, 'lead')}`;
  const P = D.pool || {}, teams = Array.isArray(P.teams) ? P.teams.length : P.teams;
  // the other teams' rounds as the cards count them (a card's "then" and "otherwise" together); the pool's own count
  // is the rounds still running at the first checkpoint, fewer than the cards' tables show
  const field = Math.max(0, ...D.cards.map(c => (c.field ? (c.field.n || 0) + (c.field.n0 || 0) : 0)));
  const rounds = field || (typeof P.rounds === 'number' ? P.rounds : (P.rounds || {})[D.side]);
  const pool = teams ? `; ${teams} other teams` : '';
  const n = rounds ? `, ${rounds} of their rounds` : '';
  return `<header class="iv-head"><div><h1 class="iv-title">${esc(title)}</h1>` +
    `<p class="iv-lede">${esc(D.team)} on ${D.side}, ${D.matches} matches${esc(pool)}${esc(n)}.</p></div></header>`;
}

function mount(el, ctx, D, at) {
  const ui = { card: '', list: '', j: 0 };    // the card and list being watched (a card's id may hold any character)
  const slot = replaySlot(ctx, at.team, true);
  const strong = D.cards.filter(c => c.level !== 'Lead'), leads = D.cards.filter(c => c.level === 'Lead');
  // the cards, then the coach's questions, then what was checked and not there
  el.innerHTML = `<div class="iv iv-findings">${head(D)}<div class="fd-main" data-main></div><div data-cq></div><div data-checked></div></div>`;
  const root = el.firstElementChild, main = root.querySelector('[data-main]'), done = root.querySelector('[data-checked]');
  const cq = mountQuestions(root.querySelector('[data-cq]'), ctx, 'findings');
  const byId = id => D.cards.find(c => c.id === id);

  function draw() {
    const folds = new Set([...main.querySelectorAll('[data-card] details[open]')].map(d => d.closest('[data-card]').dataset.card));
    const opened = [...done.querySelectorAll('.fd-checked details')].map((d, i) => (d.open ? i : -1)).filter(i => i >= 0);
    main.innerHTML = (strong.length ? `<div class="fd-list">${strong.map(c => card(c, D, ui, false)).join('')}</div>` : '') +
      (leads.length ? `<section class="fd-leads"><h2>Leads</h2><p class="fd-note">Unlikely to be chance; one check still short.</p>` +
        `<div class="fd-list">${leads.map(c => card(c, D, ui, true)).join('')}</div></section>` : '') +
      (!D.cards.length ? `<p class="fd-note">No finding passed the checks for ${esc(D.team)} on ${D.side}. What was looked at is below.</p>` : '');
    done.innerHTML = checked(D);
    folds.forEach(id => { const d = main.querySelector(`[data-card="${CSS.escape(id)}"] details`); if (d) d.open = true; });
    const asked = done.querySelectorAll('.fd-checked details');
    opened.forEach(i => { if (asked[i]) asked[i].open = true; });
  }
  function drawList(rounds) {
    const tb = main.querySelector('[data-rl]');
    if (!tb) return;
    tb.innerHTML = rounds.map((r, j) => `<tr${j === ui.j ? ' class="on"' : ''}><td>${esc(r.label)}</td><td class="num">${esc(r.marks[0].label)}</td>` +
      `<td><button type="button" class="iv-play" data-j="${j}">Play</button></td></tr>`).join('');
  }
  function play(j) {
    const c = byId(ui.card), key = ui.list;
    if (!c) return;
    const rounds = roundsOf(c, key, D);
    if (!rounds.length) return;
    ui.j = Math.min(j, rounds.length - 1);
    const title = cap(c.words).replace(/\.$/, '');
    slot.show(`${ui.card}\n${key}`, rounds, ui.j, { title, sentence: c.words, moment: rounds[0].marks[0].label }, i => {
      ui.j = i;
      main.querySelectorAll('[data-rl] tr').forEach((tr, k) => tr.classList.toggle('on', k === i));
    });
    drawList(rounds);
    slot.attach(main.querySelector('[data-rp]'));
  }
  function watch(id, key) {
    slot.clear();
    const same = ui.card === id && ui.list === key;
    Object.assign(ui, { card: same ? '' : id, list: same ? '' : key, j: 0 });
    draw();
    if (ui.card) play(0);
  }
  main.addEventListener('click', e => {
    const w = e.target.closest('[data-watch]'), p = e.target.closest('[data-j]');
    if (w) { watch(w.closest('[data-card]').dataset.card, w.dataset.watch); return; }
    if (p) play(+p.dataset.j);
  });
  draw();
  root.__fd = { D, ui, watch, play };
  return { dispose() { slot.clear(); cq.then(q => q.dispose()); } };
}

export function dispose() {
  if (view) view.dispose();
  view = null;
}
