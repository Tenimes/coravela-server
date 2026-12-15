// The Ask chat's result cards (designs/chat_design.md sections 3 and 5): one query result drawn as a table or
// round chips, always from the result's own columns and rows (never from the model's text).
// Every card lists the rounds behind each row as chips (labels from the response's rounds_index) and folds the
// normalised query under "What was counted". Pure string builders: the rounds behind the chips go into `reg`
// (a roundLists()), the view opens them in the shared replay. Each row carries its key (data-row: the group label
// as in result.rounds, "all" ungrouped, a listed round's key; every drawing of one row, its table row, rounds line
// or chip, carries the same key) and each number its column (data-col), so a number in the answer (its span's
// row and col, design section 4b) finds the cell it was printed from: rowTarget(). The row label is the result's
// first `label_cols` columns (per_round's distribution: its groups and the count k); units come from `units`.
// Numbers print as the answer prints them (src/app/chat/render.py: integer percent, seconds with one decimal, money
// as $ with thousands, more decimals only where two rows would print alike), the exact value on hover. The heading
// is the result's `title` (plain English), its `notes` the only remarks shown (`describe` sits in the fold under
// "What was counted"; `warnings` and the test's `note` are for the model).

//
// The answer's one visual up front is the shared replay (components/chat_board.js); every card in full sits behind
// "Show the data", and a number or a sentence of the answer opens its own card right there with its rows lit (`item.focus`: the row keys to light, whose rounds alone are
// listed). A replay moment's results (measure "moment", src/app/chat/moment.py) list no rounds: they are one moment.

import { esc } from './chat_text.js';

const CI = ['ci_low', 'ci_high'];
const PROPORTION = new Set(['share', 'rate']);
const VALUE = new Set(['mean', 'median', 'min', 'max', 'sum', 'quantiles']);
// per_round's distribution: one row per count k of matching rows in a round (src/app/chat/query.py PER_ROUND_K)
const DIST = 'distribution';
const PER_ROUND_K = 'count';
const QCOL = /^q(\d+(?:\.\d+)?)$/;
// the facts' time columns are seconds since freeze end (src/app/compute/facts_schema.py), used when a result does
// not name its unit
const SECONDS = /^(t|t_end|.+_t)$/;
export const CHIPS_SHOWN = 10;
// the tests by what they ask, not by their names (src/report/glossary.py keeps statisticians' names off the pages);
// a result carries its own `label`, these are for one saved before it did
const TESTS = { fisher: 'Chance of a gap this size between the groups by luck', chi2: 'Chance of gaps this size between the groups by luck' };
// render.py's columns: proportions print as percent, counts as integers; a value column gains up to EXTRA decimals
const FRACTION = new Set(['share', 'rate', 'ci_low', 'ci_high']);
const COUNTS = new Set(['count', 'rounds', 'rounds_when', 'n', 'rows']);
// render.py PERCENT: a result's unit for a column of fractions printed as percents (a lookup's shares)
const PERCENT = '%';
const EXTRA = 2;

// the query engine's group label (src/app/chat/query.py _label): values joined by " | ", null as "null", "all"
// when ungrouped
const groupKey = (row, g) => (g ? row.slice(0, g).map((v) => (v == null ? 'null' : String(v))).join(' | ') : 'all');

const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
// x rounded half up at d decimals, as render.py's _half_up (the epsilon absorbs 0.285 * 100)
const halfUp = (x, d) => { const f = 10 ** d; return (x < 0 ? -1 : 1) * Math.floor(Math.abs(x) * f + 0.5 + 1e-9) / f; };
const fixed = (x, d) => halfUp(x, d).toFixed(d);
const trim = (s) => (s.includes('.') ? s.replace(/0+$/, '').replace(/\.$/, '') : s);

/** each column's print decimals over the result's rows (render.py _Table._digits): a percent (share, rate, a
 *  column whose unit is "%") and a count 0, always (render.py's one percent rule); seconds 1, money 0, other values
 *  2, up to EXTRA more while two different values would print alike */
export function digitsOf(cols, rows, units) {
  return cols.map((c, j) => {
    if (COUNTS.has(c) || FRACTION.has(c) || units[j] === PERCENT) return 0;
    const nums = [...new Set(rows.map((r) => r[j]).filter(isNum))];
    let d = units[j] === 's' ? 1 : units[j] === '$' ? 0 : 2;
    const top = d + EXTRA;
    while (d < top && new Set(nums.map((v) => halfUp(v, d))).size < nums.length) d += 1;
    return d;
  });
}

/** a fraction as the answer prints a percent: "39%", "<1%" above 0, ">99%" below 1 */
export function pct(v, d = 0) {
  if (!isNum(v)) return '–';
  const s = fixed(v * 100, d);
  if (v > 0 && +s === 0) return `<${fixed(10 ** -d, d)}%`;
  if (v < 1 && +s === 100) return `>${fixed(100 - 10 ** -d, d)}%`;
  return `${s}%`;
}
/** a Wilson interval as the answer prints it: "31-48%" */
export const interval = (lo, hi, dlo = 0, dhi = 0) => (isNum(lo) && isNum(hi) ? `${fixed(lo * 100, dlo)}-${fixed(hi * 100, dhi)}%` : '');
/** a count as an integer with thousands: "1,204" */
export const count = (v) => (isNum(v) ? Math.round(v).toLocaleString('en') : cell(v));

/** a value with its unit as the answer prints it (render.py _value): "57.4 s", "$9,600", "2.35"; `bare` leaves the
 *  unit to the table's header ("57.4", "9,600") */
export function value(v, unit, d, bare = false) {
  if (!isNum(v)) return cell(v);
  if (unit === '$') {
    const s = Math.abs(halfUp(v, d)).toLocaleString('en', { minimumFractionDigits: d, maximumFractionDigits: d });
    return `${v < 0 ? '-' : ''}${bare ? '' : '$'}${s}`;
  }
  if (unit === 's') return bare ? fixed(v, d) : `${fixed(v, d)} s`;
  return trim(fixed(v, d));
}

// the value as the result holds it, for a tooltip ("39.3%", "57.39 s"): the result rounds once, to a few digits
const exactPct = (v) => `${+(v * 100).toPrecision(12)}%`;
function exact(v, unit, proportion) {
  if (!isNum(v)) return '';
  if (proportion) return exactPct(v);
  if (unit === '$') return `${v < 0 ? '-' : ''}$${Math.abs(v).toLocaleString('en', { maximumFractionDigits: 3 })}`;
  return unit ? `${v} ${unit}` : String(v);
}
// a title attribute with the exact value, when the printed one is rounded
const tip = (shown, full) => (full && full !== shown ? ` title="Exact: ${esc(full)}"` : '');

export function cell(v) {
  if (v == null) return '–';
  if (typeof v === 'boolean') return v ? 'yes' : 'no';
  if (Array.isArray(v)) return v.length ? v.map(cell).join(', ') : '–';
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : String(+v.toFixed(3));
  return String(v);
}

const header = (c, unit) => {
  if (c === 'n' || c === 'k') return c;
  const q = String(c).match(QCOL);
  const s = q ? (+q[1] === 50 ? 'Median' : `Q${q[1]}`) : String(c).replace(/^round\./, '').replace(/_/g, ' ');
  return s.charAt(0).toUpperCase() + s.slice(1) + (unit ? ` (${unit})` : '');
};

/** A registry of round lists for one answer: chips carry its index, the view opens the list at the chip. */
export function roundLists() {
  const lists = [];
  return { lists, add(keys, title, index) { lists.push({ keys, title, index }); return lists.length - 1; } };
}

// each column's unit: the result's `units` ("s", "$" or null); a result without them: the measure's unit on its
// value columns, the facts' seconds when it measures a time column
function unitsOf(res, cols, fn, vi) {
  const own = res.units && typeof res.units === 'object' ? res.units : null;
  const m = (res.query && res.query.measure) || {};
  const old = res.unit || m.unit || (VALUE.has(fn) && m.col && SECONDS.test(String(m.col).replace(/^round\./, '')) ? 's' : '');
  return cols.map((c, i) => {
    if (own) return own[c] || '';
    return VALUE.has(fn) && (i === vi || QCOL.test(String(c)) || c === fn) ? old : '';
  });
}

// the measure as drawn: per_round draws its stat (mean / median / max, quantiles, a distribution) over the rounds'
// counts, the rest their own fn
function measureFn(res) {
  const m = (res.query && res.query.measure) || {};
  const fn = res.measure || m.fn || 'count';
  return fn === 'per_round' ? { fn: m.stat || 'mean', perRound: true } : { fn, perRound: false };
}

// how many leading columns label a row: the result's label_cols, else its group_by (and a distribution's k), else
// a guess from the first cell
function labelCols(res, cols, rows, fn, list) {
  if (list) return 0;
  if (Number.isInteger(res.label_cols) && res.label_cols >= 0) return Math.min(res.label_cols, cols.length);
  const groupBy = res.query && Array.isArray(res.query.group_by) ? res.query.group_by : null;
  if (groupBy) return Math.min(groupBy.length + (fn === DIST ? 1 : 0), cols.length);
  return rows.length > 1 && typeof (rows[0] || [])[0] === 'string' ? 1 : 0;
}

// the columns a measure is drawn from: the value, its range (a proportion's interval, the quartiles of quantiles)
function measureCols(cols, rows, fn, g) {
  const at = (name) => cols.indexOf(name);
  if (fn === 'list') return { vi: -1, lo: -1, hi: -1 };
  if (fn === DIST) return { vi: at('share'), lo: at('ci_low'), hi: at('ci_high') };
  if (fn === 'quantiles') {
    const qs = cols.map((c, i) => ({ m: String(c).match(QCOL), i })).filter((x) => x.m).map((x) => ({ q: +x.m[1], i: x.i }));
    const find = (q) => (qs.find((x) => x.q === q) || { i: -1 }).i;
    const mid = find(50);
    return { vi: mid >= 0 ? mid : (qs[Math.floor(qs.length / 2)] || { i: -1 }).i, lo: find(25), hi: find(75) };
  }
  let vi = at(fn);
  if (vi < 0) vi = cols.findIndex((c, i) => i >= g && !CI.includes(c) && rows.some((r) => typeof r[i] === 'number'));
  return { vi, lo: at('ci_low'), hi: at('ci_high') };
}

/** The shape of a result: its label columns, the measure's value column and what each row stands for. A `list`
 *  result (the rounds tool) is one round per row, its label cell the row's name; a per_round distribution one count
 *  k per row ("k = 3"), after its groups. */
export function model(res) {
  const cols = res.columns || [];
  const rows = res.rows || [];
  const { fn, perRound } = measureFn(res);
  const list = fn === 'list';
  const dist = perRound && fn === DIST;
  const g = labelCols(res, cols, rows, fn, list);
  const at = (name) => cols.indexOf(name);
  const { vi, lo, hi } = measureCols(cols, rows, fn, g);
  const valued = VALUE.has(fn);
  // rate: rounds_when of rounds; share: rounds of all rounds; a value measure: n values over its rounds
  const ni = valued ? at('n') : fn === 'rate' ? at('rounds') : -1;
  const ki = fn === 'rate' ? at('rounds_when') : -1;
  const ri = at('rounds');
  const ci = at('count');
  const wi = perRound ? at('rows') : -1;
  const keyAt = at('key');
  const labelAt = at('label');
  const proportion = PROPORTION.has(fn) || PROPORTION.has(cols[vi]);
  const units = unitsOf(res, cols, fn, vi);
  const part = (v, j) => (dist && j === g - 1 ? `k = ${cell(v)}` : v == null ? 'none' : cell(v));
  const groupLabel = (r) => (g ? r.slice(0, g).map(part).join(' · ') : 'All rounds');
  return {
    cols, g, fn, vi, lo, hi, proportion, value: valued, list, dist, perRound, units, digits: digitsOf(cols, rows, units),
    rows: rows.map((r, i) => ({
      i, cells: r,
      label: list ? String(r[labelAt] ?? r[keyAt] ?? '') : groupLabel(r),
      rkey: list ? String(r[keyAt] ?? i) : groupKey(r, g),
      key: list && keyAt >= 0 ? r[keyAt] : null,
      value: vi >= 0 ? r[vi] : null,
      lo: lo >= 0 ? r[lo] : null, hi: hi >= 0 ? r[hi] : null,
      n: ni >= 0 ? r[ni] : null, k: ki >= 0 ? r[ki] : null,
      rounds: ri >= 0 ? r[ri] : null, count: dist || ci < 0 ? null : r[ci], matched: wi >= 0 ? r[wi] : null,
      keys: list ? listKeys(res, r[keyAt]) : rowKeys(res, r, i, g),
    })),
  };
}

// a list row's rounds: result.rounds keyed by the row's key cell, else the row's key itself
function listKeys(res, key) {
  if (key == null) return [];
  const rd = res.rounds;
  const own = rd && !Array.isArray(rd) ? rd[key] : null;
  return Array.isArray(own) && own.length ? own : [String(key)];
}

// a group label's parts compared as values: Python writes a float 2.0 as "2.0", JSON hands JS the number 2
export const normLabel = (s) => String(s).split(' | ').map((p) => (/^-?\d+(?:\.\d+)?$/.test(p) ? String(+p) : p)).join(' | ');

// the round keys behind one row: result.rounds is keyed by the row's group value (all rows' keys when ungrouped)
function rowKeys(res, row, i, g) {
  const rd = res.rounds;
  if (!rd) return [];
  if (Array.isArray(rd)) return Array.isArray(rd[i]) ? rd[i] : (i === 0 || !g ? rd : []);
  const entries = Object.keys(rd);
  if (!g) return entries.length === 1 ? rd[entries[0]] : (rd.all || rd[''] || []);
  const label = groupKey(row, g);
  if (rd[label]) return rd[label];
  const want = normLabel(label);
  const hit = entries.find((k) => normLabel(k) === want);
  return hit ? rd[hit] : [];
}

const roundLabel = (key, index, labels) => {
  const r = index && index[key];
  if (r && r.label) return r.label;
  if (labels && labels[key]) return labels[key];
  const i = key.lastIndexOf(':');
  return i < 0 ? key : `${key.slice(0, i)}, round ${key.slice(i + 1)}`;
};

// `rowOf`: a list's chips are its rows, each chip carries its row's key
function chips(keys, title, ctx, labels = null, rowOf = null) {
  if (!keys || !keys.length) return '<span class="chat-none">no rounds</span>';
  const li = ctx.reg.add(keys, title, ctx.index);
  const more = keys.length - CHIPS_SHOWN;
  const row = (k) => (rowOf && rowOf[k] != null ? ` data-row="${esc(rowOf[k])}"` : '');
  const one = (k, j) => `<button type="button" class="chat-chip" data-rl="${li}" data-j="${j}" data-key="${esc(k)}"${row(k)}${j >= CHIPS_SHOWN ? ' hidden' : ''}
    title="Open in the replay">${esc(roundLabel(k, ctx.index, labels))}</button>`;
  return keys.map(one).join('') + (more > 0 ? `<button type="button" class="chat-more" aria-expanded="false">+${more} more</button>` : '');
}

// the row keys a card lights (item.focus), as normLabel compares them
const focusSet = (focus) => new Set((Array.isArray(focus) ? focus : []).filter((k) => k != null)
  .flatMap((k) => [String(k), String(k).split(' & ').join(' | ')]).map(normLabel));

function roundsBlock(m, res, ctx, focus = null) {
  if (m.fn === 'moment') return '';
  const lit = focusSet(focus);
  const all = m.rows.filter((r) => r.keys && r.keys.length);
  const mine = all.filter((r) => lit.has(normLabel(r.rkey)));
  const rows = mine.length ? mine : all;
  if (!rows.length) return '';
  if (m.list) {
    // one chip per listed round, named by its row
    const keys = [...new Set(rows.flatMap((r) => r.keys))];
    const labels = Object.fromEntries(rows.filter((r) => r.label).flatMap((r) => r.keys.map((k) => [k, r.label])));
    const rowOf = Object.fromEntries(rows.flatMap((r) => r.keys.map((k) => [k, r.rkey])));
    return `<div class="chat-rounds"><div class="chat-rounds__row"><span class="chat-rounds__chips">${chips(keys, res.title || res.describe || res.id, ctx, labels, rowOf)}</span></div></div>`;
  }
  const solo = rows.length === 1 && !m.g;
  return `<div class="chat-rounds">${rows.map((r) => `<div class="chat-rounds__row" data-row="${esc(r.rkey)}">
      ${solo ? '' : `<span class="chat-rounds__k">${esc(r.label)}<small>${r.keys.length}</small></span>`}
      <span class="chat-rounds__chips">${chips(r.keys, `${res.title || res.describe || res.id}${solo ? '' : `: ${r.label}`}`, ctx)}</span>
    </div>`).join('')}</div>`;
}

// a distribution's count column is k, a round's number of matching rows
const colName = (m, i) => (m.dist && i === m.g - 1 && m.cols[i] === PER_ROUND_K ? 'k' : m.cols[i]);

// `only`: the columns to draw (an analyst result's page_cols, up front), else all; `keys`: {li, index} when a row's
// `key` cell is its round, drawn as the chip that opens it (its label from the rounds index)
function table(m, focus = null, only = null, keys = null) {
  const lit = focusSet(focus);
  // a list's key is the chip, its label the row's name
  const shown = m.cols.map((c, i) => i).filter((i) => !CI.includes(m.cols[i]) && !(m.list && m.cols[i] === 'key')
    && (!only || only.includes(m.cols[i])));
  const isHead = (i) => i < m.g || (m.list && m.cols[i] === 'label');
  // a column of words (a lookup's or a search's: what happened next, why two teams are alike) reads left to right
  const text = (i) => !isHead(i) && m.rows.some((r) => typeof r.cells[i] === 'string');
  const hasCi = m.proportion && m.rows.some((r) => r.lo != null && r.hi != null);
  const head = shown.map((i) => {
    const th = `<th scope="col"${isHead(i) || text(i) ? '' : ' class="is-num"'}>${esc(header(colName(m, i), m.units[i]))}</th>`;
    return i === m.vi && hasCi ? `${th}<th scope="col" class="is-num">Interval</th>` : th;
  }).join('');
  const col = (i) => ` data-col="${esc(m.cols[i])}"`;
  // as the answer prints the cell, the unit left to the header ("9,600" under "Median ($)"); the exact value on hover
  const num = (v, i) => {
    const frac = FRACTION.has(m.cols[i]) || m.units[i] === PERCENT || (i === m.vi && m.proportion);
    if (!isNum(v)) return { shown: cell(v), full: '' };
    if (frac) return { shown: pct(v, m.digits[i]), full: exact(v, '', true) };
    if (COUNTS.has(m.cols[i])) return { shown: count(v), full: '' };
    return { shown: value(v, m.units[i], m.digits[i], true), full: exact(v, m.units[i], false) };
  };
  const ci = (r) => {
    const shown = interval(r.lo, r.hi, m.digits[m.lo], m.digits[m.hi]);
    return `<td class="is-num is-ci" data-col="ci ci_low ci_high"${tip(shown, isNum(r.lo) && isNum(r.hi) ? `${exactPct(r.lo)}-${exactPct(r.hi)}` : '')}>${esc(shown)}</td>`;
  };
  const chip = (v, j) => `<button type="button" class="chat-chip" data-rl="${keys.li}" data-j="${j}" data-key="${esc(v)}" title="Open in the replay">${esc(roundLabel(String(v), keys.index))}</button>`;
  const body = m.rows.map((r, j) => `<tr data-row="${esc(r.rkey)}"${lit.has(normLabel(r.rkey)) ? ' class="is-focus"' : ''}>${shown.map((i) => {
    const v = r.cells[i];
    const n = isHead(i) ? null : num(v, i);
    const td = isHead(i) ? `<th scope="row"${col(i)}>${keys && m.cols[i] === 'key' && v != null ? chip(v, j) : esc(cell(v))}</th>`
      : text(i) ? `<td class="is-text"${col(i)}>${esc(cell(v))}</td>` : `<td class="is-num"${col(i)}${tip(n.shown, n.full)}>${esc(n.shown)}</td>`;
    return i === m.vi && hasCi ? `${td}${ci(r)}` : td;
  }).join('')}</tr>`).join('');
  return `<div class="chat-table"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}

// the test as the coach reads it: the result's label (query.py), never its note (the test's name and table, for the
// model and the audit)
function testLine(t) {
  if (!t) return '';
  const p = !isNum(t.p) ? '' : t.p === 0 ? ': p < 0.001' : `: p = ${t.p}`;
  return `<p class="chat-test" data-col="p">${esc(t.label || `${TESTS[t.name] || 'Chance of a gap this size by luck'}${p}`)}</p>`;
}

/** One result's card. `item`: the answer's show entry ({result, as, focus?, compact?}); ctx: {reg, index
 *  (rounds_index), uid}. `compact`: an analyst tool's result as the answer's one visual (its page_cols; a lookup's
 *  or a search's rounds as chips in their own rows); its program or how it matched folded under it. */
export function card(res, item, ctx) {
  const id = item.result;
  const dom = esc(`${ctx.uid}-${id}`);      // the id is the model's string: escaped like any other
  if (!res) {
    return `<section class="chat-card is-failed" id="${dom}" data-rid="${esc(id)}"><header><span class="chat-rid">${esc(id)}</span>
      <h4>This result is not in the answer.</h4></header></section>`;
  }
  if (res.ok === false) {
    return `<section class="chat-card is-failed" id="${dom}" data-rid="${esc(id)}"><header><span class="chat-rid">${esc(id)}</span>
      <h4>The query failed</h4></header><p class="chat-test">${esc(res.error || 'no reason given')}</p></section>`;
  }
  const m = model(res);
  const as = item.as || 'table';
  // nothing matched (an ungrouped result comes as one row of zeros): the warning says so, no empty table
  const empty = res.total_rounds === 0 || !m.rows.length;
  // an analyst tool's result up front (item.compact): its page columns, each round its own chip in its row
  const compact = !!item.compact;
  const only = compact && Array.isArray(res.page_cols) ? res.page_cols : null;
  const keyed = compact && m.cols[0] === 'key' && m.g === 1 ? { li: ctx.reg.add(m.rows.map((r) => String(r.cells[0])), res.title || res.id, ctx.index), index: ctx.index } : null;
  const body = empty || as === 'rounds' ? '' : table(m, item.focus, only, keyed);
  const n = res.total_rounds != null ? `${count(res.total_rounds)} round${res.total_rounds === 1 ? '' : 's'}` : '';
  // the coach's notes only: the result's warnings are for the model
  const own = (Array.isArray(res.notes) ? res.notes : []).filter((w) => w != null && String(w).trim());
  const notes = own.length ? own : empty ? ['No rounds match.'] : [];
  const warn = notes.length ? `<ul class="chat-warn">${notes.map((w) => `<li>${esc(w)}</li>`).join('')}</ul>` : '';
  // how it came about, folded: a query's JSON, a lookup's program (its code is its describe), a search's words
  const query = res.query ? `<details class="chat-counted"><summary>What was counted</summary>
      ${res.describe ? `<p>${esc(res.describe)}</p>` : ''}<pre><code>${esc(JSON.stringify(res.query, null, 2))}</code></pre></details>`
    : res.tool === 'lookup' && res.describe ? `<details class="chat-counted"><summary>What was computed</summary><pre><code>${esc(res.describe)}</code></pre></details>`
      : res.tool && res.describe ? `<details class="chat-counted"><summary>How it was matched</summary><p>${esc(res.describe)}</p></details>` : '';
  return `<section class="chat-card" id="${dom}" data-rid="${esc(id)}" tabindex="-1" aria-label="Result ${esc(id)}">
    <header><span class="chat-rid">${esc(id)}</span><h4>${esc(res.title || res.describe || 'Result')}</h4>${n ? `<small data-col="total">${esc(n)}</small>` : ''}</header>
    ${body}${empty ? '' : testLine(res.test)}${warn}${empty || keyed || (compact && res.tool !== 'lookup') ? '' : roundsBlock(m, res, ctx, item.focus)}${query}
  </section>`;
}

// the columns a number's col stands for in a row: k_of_n is its count and its total (rate: rounds_when of rounds;
// share: rounds, the total in the card's header), ci the interval cell, median a quantiles result's q50, ord (an
// event's order, printed as an ordinal) the row's nth
const COLS_OF = { k_of_n: ['k_of_n', 'rounds_when', 'rounds'], ci: ['ci'], median: ['median', 'q50'], q50: ['q50', 'median'], ord: ['nth'] };

/** Where a number in the answer came from, inside its result's card (an element): {row, rows, cells}. `rows`: every
 *  drawing of the row (its table row, its rounds line, a list's chip), by its key (a two-column group may
 *  come as "T & A"); `row` the one to scroll to, the card's body first. A round by its listed row or its chip, p
 *  the test line, total the header's count. Either may be empty: a number from a column the card does not draw
 *  lights its row alone, and one whose row is not drawn finds nothing (the view flashes the card). */
export function rowTarget(cardEl, row, col) {
  const c = col == null ? '' : String(col);
  if (c === 'p' || c === 'total') return { row: null, rows: [], cells: [...cardEl.querySelectorAll(`[data-col="${c}"]`)] };
  const all = [...cardEl.querySelectorAll('[data-row]')];
  const wants = row == null ? ['all'] : [String(row), String(row).split(' & ').join(' | ')].map(normLabel);
  let rows = all.filter((r) => wants.includes(normLabel(r.dataset.row)));
  if (!rows.length && row == null && new Set(all.map((r) => r.dataset.row)).size === 1) rows = all;
  // a round: its row in a list, and its chip wherever the card lists it
  const chips = c === 'round' ? [...cardEl.querySelectorAll('.chat-chip[data-key]')].filter((x) => x.dataset.key === String(row)) : [];
  if (!rows.length) return { row: null, rows: [], cells: chips };
  const names = COLS_OF[c] || [c];
  const cells = rows.flatMap((r) => [...r.querySelectorAll('[data-col]')]).filter((x) => x.dataset.col.split(' ').some((n) => names.includes(n)));
  const main = rows.find((r) => !r.closest('.chat-rounds')) || rows[0];
  return { row: main, rows, cells: [...new Set([...cells, ...chips])] };
}
