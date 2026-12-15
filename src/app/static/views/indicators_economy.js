// Indicators, Economy (#/team/<id>/map/<map>/<side>/indicators/economy): how the team spends its money on this side,
// from results/<map>/economy_<side>.json (src/app/compute/economy.py). In the Plays tab's look (indicators.css):
// the sidebar (the buys, only what sets them apart), then three sections, each its finding and key numbers first and
// its tables folded: spend or save in the situations that decide it, calling their buy (the record on matches left
// out, the table and where they break what the money says), the plays on each buy; the money estimate's method
// folded last. Every number opens its rounds (the team's, then the other teams') in the shared replay (ctx.replay
// through indicators_common.replaySlot).
import { ensureCss, where, stateBox, replaySlot } from './indicators_common.js';
import { mountQuestions } from './indicators_questions.js';
import * as W from '../components/economy_words.js';
import * as Y from '../components/symbol.js';

const { esc, pct, cap } = W;
const CSS_HREF = new URL('../components/economy.css', import.meta.url).href;
let view = null;

function ensureEconCss() {
  if (typeof document === 'undefined' || document.querySelector(`link[href="${CSS_HREF}"]`)) return;
  document.head.appendChild(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: CSS_HREF }));
}

// ── small parts ──────────────────────────────────────────────────────────────────────────────────────────────────
const { split } = W;
function meter(k, n, k0, n0, label) {
  const w = n ? k / n : 0, m = n0 ? k0 / n0 : null;
  return `<span class="ec-meter" role="img" aria-label="${esc(label)}"><i style="--w:${(w * 100).toFixed(1)}%"></i>` +
    (m == null ? '' : `<u style="--m:${(m * 100).toFixed(1)}%"></u>`) + '</span>';
}
const key = () => W.buyKey();
// a verdict: a tag only when it sets them apart, plain words otherwise (one tag per row at most)
const vtag = v => (W.verdictClass(v) === 'own' ? `<span class="iv-vt own">${esc(W.verdict(v))}</span>` : `<span class="ec-verdict">${esc(W.verdict(v))}</span>`);

// a buy in a table's first column: the weapon it shows (the pistol round: its words)
const buyCell = (b, side) => Y.buyIcon(b, side) || esc(cap(W.BUY[b] || b));

// ── the rows: each one a count with its rounds ─────────────────────────────────────────────────────────────────
// row: {id, sec, what, sub, k, n, cap, bars, vs, verdict, lists: [[name, keys]], sentence}
function spendRows(D) {
  return D.spend.map(s => {
    const [what, sub] = W.SITUATION[s.id] || [s.id, ''], t = s.team, o = s.others;
    return { id: `sp|${s.id}`, sec: 'spend', verdict: s.verdict, what, sub, k: t.spent, n: t.n,
      cap: `spent; the other teams ${o.spent} of ${o.n}`,
      bars: `<div><span>${esc(D.team)}</span>${split(t.buys)}</div><div><span>Other teams</span>${split(o.buys, true)}</div>`,
      vs: `${meter(t.spent, t.n, o.spent, o.n, `spent in ${t.spent} of ${t.n}, the other teams ${o.spent} of ${o.n}`)}${vtag(s.verdict)}`,
      lists: [[D.team, Object.values(t.buys).flat()], ['Other teams', Object.values(o.buys).flat()]],
      sentence: `${what} (${sub}): ${D.team} spent in ${t.spent} of ${t.n} rounds (${W.splitWords(t.buys)}); the other teams in ${o.spent} of ${o.n} (${W.splitWords(o.buys)}).` };
  });
}
function cellRows(D) {
  return D.predict.cells.map((c, i) => {
    const k = c.buys[c.call] || 0, ok = c.others_call ? c.others[c.others_call] || 0 : 0, on = Object.values(c.others).reduce((a, b) => a + b, 0);
    const what = W.cellWords(c.when);
    return { id: `cell|${i}`, sec: 'call', what, sub: `the call: ${W.BUY[c.call]}`, k, n: c.n,
      cap: W.splitWords(c.buys),
      bars: `<div><span>${esc(D.team)}</span>${split(c.buys)}</div><div><span>Other teams</span>${on ? split(c.others, true) : '<span class="faint">none</span>'}</div>`,
      vs: `<span>Other teams: <b>${on ? `${esc(W.BUY[c.others_call])} ${ok} of ${on}` : 'no round'}</b></span>`,
      lists: [[D.team, c.keys], ['Other teams', c.others_keys || []]],
      sentence: `${what}: ${D.team} made ${W.aBuy(c.call)} in ${k} of ${c.n} rounds (${W.splitWords(c.buys)}).` };
  });
}
function breakRows(D) {
  return D.breaks.map(b => {
    const real = b.real || {}, kept = (real.full || 0);
    const note = b.id === 'save_forced' && kept ? `; in ${kept} of these ${b.k} they really had the money for a full buy (the count read them short)` : '';
    return { id: `br|${b.id}`, sec: 'call', verdict: b.verdict, what: W.BREAK[b.id] || b.id, sub: `${b.others_n ? `the other teams ${b.others_k} of ${b.others_n}` : 'the other teams were never in this spot'}${note}`,
      k: b.k, n: b.n, cap: b.k ? W.splitWords(b.buys) : 'never',
      bars: '', vs: `${meter(b.k, b.n, b.others_k, b.others_n, `${b.k} of ${b.n}, the other teams ${b.others_k} of ${b.others_n}`)}${vtag(b.verdict)}`,
      lists: [[D.team, b.keys], ['Other teams', b.others_keys || []]],
      sentence: `${W.BREAK[b.id]}: ${b.k} of ${b.n} rounds${note}. The other teams: ${b.others_k} of ${b.others_n}.` };
  });
}
function rowHtml(r, open) {
  return `<div class="ec-row${W.few(r.n) ? ' is-few' : ''}" data-row="${esc(r.id)}" role="button" tabindex="0" aria-expanded="${open}">` +
    `<div class="ec-what">${esc(r.what)}<small>${esc(r.sub)}</small></div>` +
    `<div><div class="k num">${r.k}<span>&nbsp;of&nbsp;${r.n}</span></div><div class="cap">${esc(r.cap)}</div></div>` +
    `<div class="ec-bars">${r.bars}</div><div class="ec-vs">${r.vs}</div></div>`;
}

// ── an opened row: its rounds and the replay ─────────────────────────────────────────────────────────────────
function roundRow(D, k, j, on) {
  const r = D.round_rows[k] || { label: k };
  const prev = r.prev_won == null ? 'no round before' : `${r.prev_won ? 'won' : 'lost'} the round before${r.prev_buy ? ` (${W.BUY[r.prev_buy]})` : ''}`;
  const where = D.side === 'T' ? (r.site === 'A' || r.site === 'B' ? Y.site(r.site, `${r.site} plant`) : Y.noPlant()) : '';
  const plan = r.family ? D.plays && D.plays.names.family[r.family] || r.family : '';
  return `<tr${on ? ' class="on"' : ''}><td>${esc(r.label)}</td><td>${Y.buy(r.buy, D.side)}</td>` +
    `<td title="the money the other side could work out, then what they really had">${W.money(r.est)} <span class="faint">(${W.money(r.wealth)})</span></td>` +
    `<td class="faint">${esc(prev)}</td><td>${where ? `<span class="sym-in">${where}<span>${esc(plan)}</span></span>` : esc(plan)}</td>` +
    `<td class="${r.won ? 'won' : ''}"><span class="sym-end">${Y.how(r.end)}${r.won == null ? '' : r.won ? 'won' : 'lost'}</span></td>` +
    `<td><button type="button" class="iv-play" data-j="${j}">Play</button></td></tr>`;
}
function detailHtml(D, r, ui) {
  const tabs = r.lists.map(([name, keys], i) => keys.length ? `<button type="button" class="iv-pill${ui.tab === i ? ' on' : ''}" data-tab="${i}" aria-pressed="${ui.tab === i}">${esc(name)} <b>${keys.length}</b></button>` : '').join('');
  const keys = listOf(D, r, ui);
  const rows = keys.length ? `<div class="rl-wrap"><table class="rl"><tbody>${keys.map((k, j) => roundRow(D, k, j, j === ui.j)).join('')}</tbody></table></div>`
    : '<p class="faint">No round of these buys in this list.</p>';
  return `<div class="ec-det" data-det="${esc(r.id)}"><p class="full">${esc(r.sentence)}</p><div class="iv-tabs" role="tablist" aria-label="Its rounds">${tabs}</div>` +
    `<div class="iv-rp" data-rp></div>${rows}<p class="faint">Money: what the other side could work out before the buy, the real money in brackets.</p></div>`;
}
const listOf = (D, r, ui) => ((r.lists[ui.tab] || [])[1] || []).filter(k => ui.buys.has((D.round_rows[k] || {}).buy));

// ── the sections: each one its finding and key numbers first, its tables folded ───────────────────────────────
const differs = r => r.verdict === 'more' || r.verdict === 'less';
const fold = (id, title, n, body) => `<details class="iv-fold" data-fold="${id}"><summary>${title}<span>${n}</span></summary>${body}</details>`;
const rowsOf = (D, list, ui) => list.map(r => rowHtml(r, ui.open === r.id) + (ui.open === r.id ? detailHtml(D, r, ui) : '')).join('');

function spendSection(D, rows, ui) {
  const odd = rows.filter(differs), rest = rows.filter(r => !differs(r) && !ui.apart);
  const finding = odd.length ? `They spend differently from the other teams in ${odd.length} of the ${rows.length} situations that decide it.`
    : `In every situation that decides it they spend about as often as the other teams.`;
  return `<section class="iv-sec ec-sec" id="ec-spend" data-sec="spend"><h3>Spend or save</h3><p class="iv-find" title="A round counts as spent on a half, force or full buy; an eco keeps the money.">${finding}</p>` +
    (odd.length ? `<div class="ec-rows">${rowsOf(D, odd, ui)}</div>` : '') +
    (rest.length ? fold('spend', odd.length ? 'The other situations' : 'Every situation', rest.length, `${key()}<div class="ec-rows">${rowsOf(D, rest, ui)}</div>`) : '') + '</section>';
}
function callSection(D, cells, brk, ui) {
  const p = D.predict, o = p.others, other = D.side === 'T' ? 'CTs' : 'Ts';
  const odd = brk.filter(differs), restB = brk.filter(r => !differs(r) && !ui.apart);
  const finding = p.held && p.held.n ? `The ${other} can call their buy in <b class="num">${p.held.k}</b>&nbsp;of&nbsp;${p.held.n} rounds from the money; ` +
    `always guessing their usual buy gets ${p.base.k}.` : esc(W.heldSentence(p, D.team, D.side));
  const fig = (label, a, b, few) => `<tr${few ? ' class="is-few"' : ''}><td>${label}</td><td class="num"><b>${a.k}</b>&nbsp;of&nbsp;${a.n}</td><td class="num faint">${b.k}</td></tr>`;
  const figs = `<table class="iv-figs"><thead><tr><th></th><th class="num">From the money</th><th class="num">A guess</th></tr></thead><tbody>` +
    fig(`When they did not full buy${W.few(p.not_full.n) ? ' <span class="faint">few rounds</span>' : ''}`, p.not_full, p.base_not_full) +
    fig('The other teams, called the same way', o.held, o.base) + '</tbody></table>';
  return `<section class="iv-sec ec-sec" id="ec-call" data-sec="call"><h3>Calling their buy</h3>` +
    `<p class="iv-find" title="${esc(`Each of the ${p.matches} matches left out in turn: the table fitted on the others, then read on it. Pistol rounds left out. The ${other} see the score, last round's result, its kills and who survived with what.`)}">${finding}</p>${figs}` +
    (odd.length ? `<div class="ec-rows">${rowsOf(D, odd, ui)}</div>` : '') +
    fold('table', `What the ${other} can know, and the buy that follows`, cells.length, `<div class="ec-rows">${rowsOf(D, cells, ui)}</div>`) +
    (restB.length ? fold('breaks', 'Against what the money says', restB.length, `<div class="ec-rows">${rowsOf(D, restB, ui)}</div>`) : '') + '</section>';
}
function playsSection(D, ui) {
  const P = D.plays;
  if (!P) return '<section class="iv-sec ec-sec" id="ec-plays" data-sec="plays"><h3>Plays by buy</h3><p class="empty">The formations have not been computed for this side yet.</p></section>';
  const name = (kind, v) => (kind === 'site' ? (v === 'no plant' ? 'No plant' : `${v} plant`) : kind === 'setup' ? P.names.setup[v] || `Setup ${+v + 1}` : P.names.family[v] || v);
  const item = (e, kind, x) => {
    const id = `pl|${e.buy}|${kind}|${x.value}`;
    const shown = kind === 'site' ? (x.value === 'A' || x.value === 'B' ? Y.site(x.value, name(kind, x.value)) : Y.noPlant()) : esc(name(kind, x.value));
    return `<button type="button" data-play="${esc(id)}" class="ec-pick${ui.open === id ? ' on' : ''}" title="${esc(`${name(kind, x.value)}: ${x.k} of ${e.n} on ${W.aBuy(e.buy)}; the other teams ${x.others_k} of ${e.others_n}`)}">` +
      `${kind === 'site' ? `<span class="sym-in">${shown}<b class="num">${x.k}</b></span>` : `${shown}&nbsp;<b class="num">${x.k}</b>`}</button>`;
  };
  const buys = P.buys.filter(e => ui.buys.has(e.buy) && e.n);
  // the key numbers: per buy its rounds, won, its most played plan and plant; the rest of each list folded
  const row = e => `<tr><td>${buyCell(e.buy, D.side)}</td><td class="num">${e.n}</td><td class="num">${e.won}</td>` +
    `<td>${(e.family || [])[0] ? item(e, 'family', e.family[0]) : ''}</td>${D.side === 'T' ? `<td>${(e.site || [])[0] ? item(e, 'site', e.site[0]) : ''}</td>` : ''}</tr>`;
  const dets = buys.filter(e => ui.open.startsWith(`pl|${e.buy}|`)).map(e => detailHtml(D, playRow(D, ui.open), ui)).join('');
  const more = buys.map(e => {
    const part = (kind, skip) => (e[kind] || []).slice(skip, kind === 'setup' ? 3 : 6).map(x => item(e, kind, x)).join('');
    const lines = [['Plan', part('family', 1)], ...(D.side === 'T' ? [['Plant', part('site', 1)]] : []), ['Setups seen most', part('setup', 0)]].filter(([, h]) => h);
    return lines.length ? `<tr><td>${buyCell(e.buy, D.side)}</td><td>${lines.map(([k, h]) => `<span class="ec-k">${k}</span> ${h}`).join('<br>')}</td></tr>` : '';
  }).join('');
  const hf = P.held.family;
  const finding = hf.k > hf.base_k ? `Their buy gives their plan away: called from the buy ${hf.k} of ${hf.n} times on matches left out, from their usual plan alone ${hf.base_k}.`
    : `Their buy does not give their plan away: called from the buy ${hf.k} of ${hf.n} times on matches left out, from their usual plan alone ${hf.base_k}.`;
  return `<section class="iv-sec ec-sec" id="ec-plays" data-sec="plays"><h3>Plays by buy</h3><p class="iv-find">${finding}</p>` +
    (buys.length ? `<table class="iv-figs ec-plays"><thead><tr><th>Buy</th><th class="num">Rounds</th><th class="num">Won</th><th>Plan played most</th>${D.side === 'T' ? '<th>Plant most</th>' : ''}</tr></thead>` +
      `<tbody>${buys.map(row).join('')}</tbody></table>` : '<p class="empty">No buy ticked in the sidebar.</p>') + dets +
    (more ? fold('plays', 'The other plans, plants and setups', buys.length, `<table class="iv-figs ec-more"><tbody>${more}</tbody></table>`) : '') + '</section>';
}
function playRow(D, id) {
  const [, buy, kind, value] = id.split('|'), e = D.plays.buys.find(x => x.buy === buy), x = (e[kind] || []).find(y => String(y.value) === value) || { keys: [], others_keys: [] };
  const label = kind === 'site' ? (value === 'no plant' ? 'no plant' : `${value} plant`) : kind === 'setup' ? D.plays.names.setup[value] : D.plays.names.family[value] || value;
  return { id, lists: [[D.team, x.keys], ['Other teams', x.others_keys || []]], what: label,
    sentence: `${cap(W.BUY[buy])}: ${label} in ${x.k} of ${e.n} rounds; the other teams ${x.others_k} of ${e.others_n} on the same buy.` };
}
function moneySection(D) {
  const e = D.estimate, o = D.estimate_others, other = D.side === 'T' ? 'CTs' : 'Ts';
  if (!e || !e.n) return '';
  return `<section class="iv-sec ec-sec ec-money" id="ec-money" data-sec="money">` + fold('money', 'How the money is worked out', '',
    `<p class="lede">What the ${other} can work out, player by player: the start money each half, then each round's reward (the win by how it ended, the loss bonus, the plant, his kills by weapon), ` +
    'capped at $16k a player, less the gear he was seen with, plus what the survivors carry in (guns, grenades left, a defuse kit, armour still good). A gun dropped to a teammate and a reward the rules here miss make it drift; it is checked against the money they really had.</p>' +
    `<dl><div><dt>Off by, in half the rounds</dt><dd>${W.money(e.median_gap)} or less<small>in three rounds of four, ${W.money(e.q3_gap)} or less; the other teams ${W.money(o.median_gap)}</small></dd></div>` +
    `<div><dt>Same reading as the real money</dt><dd>${e.same_option} of ${e.n}<small>full buy, save, short even after a save, or the half's last round</small></dd></div>` +
    `<div><dt>A full buy</dt><dd>${W.money(D.rule.full_buy[D.side])}<small>a team's rifles, armour and grenades on ${D.side}</small></dd></div></dl>`) + '</section>';
}

// ── the sidebar: the buys and "only where they differ", the filters this tab has ───────────────────────────────
function sidebar(D, ui) {
  const all = Object.values(D.round_rows).filter(r => r.team), n = b => all.filter(r => r.buy === b).length;
  return '<button type="button" class="iv-pill fs-toggle" aria-expanded="false">Filters</button>' +
    `<section><h3>Buy</h3>${['pistol', 'eco', 'half', 'force', 'full'].map(b => `<label class="opt${n(b) ? '' : ' zero'}" title="${esc(W.BUY_TIP[b])}"><input type="checkbox" data-buy="${b}"${ui.buys.has(b) ? ' checked' : ''}>` +
      `<span class="ec-buyopt">${esc(cap(W.BUY[b]))}${Y.buyIcon(b, D.side)}</span><span class="n"></span></label>`).join('')}<button type="button" class="clear" data-allbuys>Every buy</button></section>` +
    `<section><label class="opt"><input type="checkbox" data-apart${ui.apart ? ' checked' : ''}><span>Only where they differ from the other teams</span><span></span></label></section>`;
}

// ── the view ──────────────────────────────────────────────────────────────────────────────────────────────────
export async function render(el, ctx) {
  ensureCss();
  ensureEconCss();
  const at = where(ctx);
  stateBox(el, 'Reading', 'Loading the economy...');
  let D;
  try { D = await ctx.api.get(`/teams/${encodeURIComponent(at.team)}/results/${encodeURIComponent(at.map)}/economy?side=${at.side}`); } catch (e) {
    if (e.status && e.status !== 404 && !e.missing) stateBox(el, 'Could not read it', esc(e.message));
    else stateBox(el, 'Not ready yet', `The economy has not been computed for this team and map yet. Add its demos, or press Read again, on the <a href="#/team/${esc(at.team)}/demos">Demos</a> tab.`);
    view = null;
    return;
  }
  view = mount(el, ctx, D, at);
}

function mount(el, ctx, D, at) {
  const ui = { open: '', tab: 0, j: 0, apart: false, buys: new Set(['pistol', 'eco', 'half', 'force', 'full']) };
  const rows = { spend: spendRows(D), cells: cellRows(D), breaks: breakRows(D) };
  const find = id => (id.startsWith('pl|') ? playRow(D, id) : [...rows.spend, ...rows.cells, ...rows.breaks].find(r => r.id === id));
  const slot = replaySlot(ctx, at.team, true);
  const t = D.buys.team;
  el.innerHTML = `<div class="iv iv-economy"><header class="iv-head"><div><h1 class="iv-title">How ${esc(D.team)} spend on&nbsp;${D.side}</h1>` +
    `<p class="iv-lede" title="A buy is read from each player's kit and spending at freeze end; the other teams are ${esc(D.team)}'s opponents in the same matches, on ${D.side} (${D.others_rounds} rounds).">` +
    `${D.rounds} ${D.side} rounds from ${D.matches} demo${D.matches === 1 ? "" : "s"}.</p></div></header>` +
    '<div class="iv-body"><aside data-fs></aside><div class="iv-main" data-main></div></div><div data-cq></div></div>';
  const root = el.firstElementChild, fs = root.querySelector('[data-fs]'), main = root.querySelector('[data-main]');
  fs.classList.add('fs');
  fs.setAttribute('aria-label', 'Filters');
  fs.innerHTML = sidebar(D, ui);

  function draw() {
    const open = new Set([...main.querySelectorAll('details[open][data-fold]')].map(d => d.dataset.fold));
    main.innerHTML = spendSection(D, rows.spend, ui) + callSection(D, rows.cells, rows.breaks, ui) + playsSection(D, ui) + moneySection(D);
    main.querySelectorAll('details[data-fold]').forEach(d => { if (open.has(d.dataset.fold) || (ui.open && d.querySelector(`[data-det="${CSS.escape(ui.open)}"]`))) d.open = true; });
    const ph = ui.open && main.querySelector(`[data-det="${CSS.escape(ui.open)}"] [data-rp]`);
    if (ph) slot.attach(ph); else if (!ui.open) slot.clear();
  }
  function play(j) {
    const r = find(ui.open);
    if (!r) return;
    const keys = listOf(D, r, ui);
    if (!keys.length) return;
    ui.j = Math.min(j, keys.length - 1);
    const rounds = keys.map(k => { const at2 = k.lastIndexOf(':'), rr = D.round_rows[k] || {};
      return { demo: k.slice(0, at2), round: +k.slice(at2 + 1), key: k, label: rr.label, buy: rr.buy, end: rr.site || 'none', won: rr.won }; });
    slot.show(`${r.id}|${ui.tab}|${[...ui.buys].join(',')}`, rounds, ui.j, { title: r.what, sentence: r.sentence }, i => {
      ui.j = i;
      main.querySelectorAll(`[data-det="${CSS.escape(ui.open)}"] table.rl tr`).forEach((tr, k) => tr.classList.toggle('on', k === i));
    });
    slot.attach(main.querySelector(`[data-det="${CSS.escape(ui.open)}"] [data-rp]`));
  }
  function open(id, tab = 0) {
    if (ui.open === id) { ui.open = ''; slot.clear(); draw(); return; }
    slot.clear();
    Object.assign(ui, { open: id, tab, j: 0 });
    const r = find(id);
    if (r && !listOf(D, r, ui).length) ui.tab = r.lists.findIndex(([, ks]) => ks.length) >= 0 ? r.lists.findIndex(([, ks]) => ks.length) : 0;
    draw();
    play(0);
  }
  main.addEventListener('click', e => {
    const q = s => e.target.closest(s);
    if (q('[data-tab]')) { ui.tab = +q('[data-tab]').dataset.tab; ui.j = 0; slot.clear(); draw(); play(0); return; }
    if (q('.iv-play')) { play(+q('.iv-play').dataset.j); return; }
    if (q('.ec-det')) return;
    const row = q('[data-row]') || q('[data-play]');
    if (row) open(row.dataset.row || row.dataset.play);
  });
  main.addEventListener('keydown', e => {
    const row = e.target.closest && e.target.closest('[data-row]');
    if (row && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); open(row.dataset.row); }
  });
  fs.addEventListener('click', e => {
    const tg = e.target.closest('.fs-toggle');
    if (tg) { const on = fs.classList.toggle('open'); tg.setAttribute('aria-expanded', String(on)); return; }
    if (e.target.closest('[data-allbuys]')) { ['pistol', 'eco', 'half', 'force', 'full'].forEach(b => ui.buys.add(b)); fs.innerHTML = sidebar(D, ui); slot.clear(); draw(); if (ui.open) play(0); }
  });
  fs.addEventListener('change', e => {
    const b = e.target.dataset.buy;
    if (b) { e.target.checked ? ui.buys.add(b) : ui.buys.delete(b); }
    else if (e.target.matches('[data-apart]')) ui.apart = e.target.checked;
    else return;
    slot.clear();
    draw();
    if (ui.open) play(0);
  });
  draw();
  root.__ec = { D, ui, open, play, draw, rows };
  const cq = mountQuestions(root.querySelector('[data-cq]'), ctx, 'economy');   // the coach's questions, under the tab's content
  return { dispose() { slot.clear(); cq.then(q => q.dispose()); } };
}

export function dispose() {
  if (view) view.dispose();
  view = null;
}
