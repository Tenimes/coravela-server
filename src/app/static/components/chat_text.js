// The Ask chat's answer text (designs/chat_design.md sections 4b and 5): a small markdown subset turned into HTML that
// is safe by construction. The text is escaped first; only the tags written here are ever added (p, ul, ol, li,
// strong, em, code, del, button, span). Every number the server printed from a result cell (`spans`, each {start, end,
// result, row, col} with offsets into the rendered text) becomes a number button (data-res / data-row / data-col)
// that the view links to its row; `[r3]` / `[r1, r3]` / `[r1; r3]` become citation buttons (data-cite); what the
// checker could not verify (`unverified`, each {token, at}: a free number, or a reference the server could not
// resolve, left in the text as its raw `{...}` token) is struck out exactly there; what it flagged without refusing
// (`soft`, each {token, at, why}: a vague word such as "mostly" with no number beside it, "one" as a pronoun) gets a
// faint dotted underline with its why on hover (never moved: a soft token not at its offset is not drawn); a claim
// the claim audit could not tie to the data (`audit`, each {span, at, verdict, why}: unsupported, or contradicted and
// left after the retry; designs/chat_design.md section 4c) gets a dashed underline on its words between the printed
// numbers, with its why on hover (the same rule: a span not at its offset is not drawn). Offsets
// are UTF-16 code units (JS
// string indexes) when the answer says `offsets: "utf16"`, else code points (Python's), converted here; a span whose
// `text` is not what its offsets cut out of the text is dropped, never drawn on the wrong characters. Pure: no DOM.

import { iconize } from './symbol.js';

export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

// a citation lists one or more result ids, any case, the r optional after the first: [r1; 3] and [R1, r3] cite r1
// and r3 (the results' ids are lower case)
const CITE = /\[\s*(r\d+(?:\s*[,;]\s*r?\d+)*)\s*\]/gi;
const citeIds = (list) => list.split(/[,;]/).map((s) => s.trim().toLowerCase()).map((s) => (s.startsWith('r') ? s : `r${s}`));
const reEsc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
// each marked piece of the raw text (a printed number, a struck token) is cut out before anything is escaped and
// stands in its place as one private-use character (PIECE0 + its index): escaping, citations and markdown never see
// inside it, inline() puts the piece back as its tag
const PIECE0 = 0xE000;
const PIECE_MAX = 0xF8FF - PIECE0;
const PIECES = /[\uE000-\uF8FF]/g;
const isRef = (token) => /^\{[^{}]*\}$/.test(token);

/** A code-point offset of `text` as its UTF-16 index (an astral character, an emoji or a math digit, is two code
 *  units in JS and one code point in Python). An offset past the end maps past the end, so the span is dropped. */
export function unitIndex(text) {
  const at = [0];
  for (const ch of text) at.push(at[at.length - 1] + ch.length);
  return (cp) => (Number.isInteger(cp) && cp >= 0 && cp < at.length ? at[cp] : text.length + 1);
}

// the spans, unverified and soft entries with UTF-16 offsets: as they are when the server says so, else converted
function toUnits(text, spans, bad, offsets, soft = []) {
  if (offsets === 'utf16') return { spans: spans || [], bad: bad || [], soft: soft || [] };
  const u = unitIndex(text);
  const conv = (v) => (v === '' || v == null || Number.isNaN(+v) ? v : u(+v));
  const at = (b) => (b && typeof b === 'object' && b.at != null ? { ...b, at: conv(b.at) } : b);
  return {
    spans: (spans || []).map((s) => (s && typeof s === 'object' ? { ...s, start: conv(s.start), end: conv(s.end) } : s)),
    bad: (bad || []).map(at),
    soft: (soft || []).map(at),
  };
}

/** The soft entries that stand exactly at their offset in `text`, apart from the printed numbers and struck tokens
 *  (`taken`: [{at, token}] and {start, end}); sorted, no overlaps. */
export function softSpans(text, soft, taken = []) {
  const busy = taken.map((t) => (t.token != null ? [t.at, t.at + t.token.length] : [t.start, t.end]));
  const out = [];
  for (const f of soft || []) {
    if (!f || typeof f !== 'object') continue;
    const token = String(f.token ?? '');
    const at = +f.at;
    if (!token.trim() || !Number.isInteger(at) || text.slice(at, at + token.length) !== token) continue;
    if (busy.some(([x, y]) => at < y && x < at + token.length)) continue;
    out.push({ token, at, why: String(f.why ?? '') });
  }
  out.sort((a, b) => a.at - b.at);
  let end = -1;
  return out.filter((f) => (f.at >= end ? ((end = f.at + f.token.length), true) : false));
}

// the audit's verdicts the page marks, with the hover's first words
const CLAIM_TITLE = { unsupported: 'Not checked against the data', contradicted: 'The data says otherwise' };
const CLAIM_MARK = /[*_`\n]/;     // a markdown mark or a line break ends a piece (the markdown stays as it is)
const LINE_MARK = /^[ \t]*(?:[-*+]|\d+[.)]|#{1,6})[ \t]+/gm;

/** The audit's flagged claims as pieces of `text`: each claim standing exactly at its offset, cut around what is
 *  already marked (`taken`: printed numbers, struck and soft tokens), citations, list and heading marks and markdown
 *  marks, so the markdown and the number buttons stay as they are; each piece trimmed of spaces. Sorted, no
 *  overlaps: [{at, end, claim}]. */
export function claimSpans(text, audit, taken = []) {
  const busy = [...taken.map((t) => (t.token != null ? [t.at, t.at + t.token.length] : [t.start, t.end])),
    ...[...text.matchAll(CITE)].map((m) => [m.index, m.index + m[0].length]),
    ...[...text.matchAll(LINE_MARK)].map((m) => [m.index, m.index + m[0].length])];
  const out = [];
  for (const c of audit || []) {
    if (!c || typeof c !== 'object' || !CLAIM_TITLE[c.verdict]) continue;
    const span = String(c.span ?? '');
    const at = +c.at;
    if (!span.trim() || !Number.isInteger(at) || text.slice(at, at + span.length) !== span) continue;
    const claim = { verdict: c.verdict, why: String(c.why ?? '') };
    let from = null;
    let last = null;
    for (let i = at; i <= at + span.length; i += 1) {
      const free = i < at + span.length && !CLAIM_MARK.test(text[i]) && !busy.some(([x, y]) => i >= x && i < y);
      if (free && /\S/.test(text[i])) { if (from === null) from = i; last = i; }
      if (!free && from !== null) { out.push({ at: from, end: last + 1, claim }); from = null; }
    }
  }
  out.sort((a, b) => a.at - b.at);
  let end = -1;
  return out.filter((p) => (p.at >= end ? ((end = p.end), true) : false));
}

/** the result ids a text cites, in order of first mention */
export function citedIds(text) {
  const out = [];
  for (const m of String(text || '').matchAll(CITE)) {
    for (const id of citeIds(m[1])) if (!out.includes(id)) out.push(id);
  }
  return out;
}

/** The unverified entries as {token, at} spans of `text`: an entry's own offset when the token stands there, else
 *  (an older answer kept as plain strings, or a shifted offset) every place the token stands alone outside the
 *  printed numbers (`nums`: the server printed those from a cell). Sorted, no overlaps. */
export function badSpans(text, bad, nums = []) {
  const spans = [];
  for (const b of bad || []) {
    const token = String(b && typeof b === 'object' ? b.token ?? '' : b ?? '');
    if (!token.trim() || token.includes('\n')) continue;
    const at = b && typeof b === 'object' ? +b.at : NaN;
    if (Number.isInteger(at) && text.slice(at, at + token.length) === token) { spans.push({ token, at }); continue; }
    const alone = new RegExp(`(?<![\\w.#])${reEsc(token)}(?![\\w]|\\.\\d)`, 'g');
    for (const m of text.matchAll(alone)) {
      if (!nums.some((n) => m.index < n.end && n.start < m.index + token.length)) spans.push({ token, at: m.index });
    }
  }
  spans.sort((a, b) => a.at - b.at || b.token.length - a.token.length);
  let end = -1;
  return spans.filter((s) => (s.at >= end ? ((end = s.at + s.token.length), true) : false));
}

/** `text` with every unverified token (as badSpans finds it) replaced by "[unverified]": an unverified answer goes
 *  back to the model as history without the numbers no query returned, so it does not read them as its own claims.
 *  `spans`, `bad`, `offsets` as the answer gives them. */
export function withoutUnverified(text, { bad = [], spans = [], offsets = null } = {}) {
  const t = String(text ?? '');
  const u = toUnits(t, spans, bad, offsets);
  const nums = u.spans.filter((s) => s && Number.isInteger(+s.start) && Number.isInteger(+s.end)).map((s) => ({ start: +s.start, end: +s.end }));
  let out = t;
  for (const s of badSpans(t, u.bad, nums).reverse()) out = `${out.slice(0, s.at)}[unverified]${out.slice(s.at + s.token.length)}`;
  return out;
}

/** The number spans of `text` that can be drawn: inside the text, on a printed number, apart from each other and from
 *  every struck span and citation (non-overlapping by construction on the server; a stray one is dropped, not
 *  drawn half). Sorted. */
export function numberSpans(text, spans, struck = []) {
  const taken = [...struck.map((b) => [b.at, b.at + b.token.length]),
    ...[...text.matchAll(CITE)].map((m) => [m.index, m.index + m[0].length])];
  const clash = (a, b) => taken.some(([x, y]) => a < y && x < b);
  const ok = (s) => s && Number.isInteger(+s.start) && Number.isInteger(+s.end) && +s.start >= 0 && +s.end > +s.start
    && +s.end <= text.length && s.result != null && !/\n/.test(text.slice(+s.start, +s.end))
    && (typeof s.text !== 'string' || text.slice(+s.start, +s.end) === s.text);
  const out = (spans || []).filter(ok).map((s) => ({ ...s, start: +s.start, end: +s.end }))
    .sort((a, b) => a.start - b.start || b.end - a.end);
  let end = -1;
  return out.filter((s) => (s.start >= end && !clash(s.start, s.end) ? ((end = s.end), true) : false));
}

// the raw text with each piece replaced by its character (any such characters already in the text are dropped, after
// the offsets are used: the offsets count them); the pieces in order
function mark(text, struck, nums, soft = [], claims = []) {
  const cuts = [...struck.map((b) => ({ at: b.at, end: b.at + b.token.length, bad: b })),
    ...nums.map((s) => ({ at: s.start, end: s.end, num: s })),
    ...soft.map((f) => ({ at: f.at, end: f.at + f.token.length, soft: f })),
    ...claims].sort((a, b) => a.at - b.at);
  const pieces = [];
  let out = '';
  let from = 0;
  for (const c of cuts) {
    if (c.at < from || pieces.length >= PIECE_MAX) continue;
    out += text.slice(from, c.at).replace(PIECES, '') + String.fromCharCode(PIECE0 + pieces.length);
    pieces.push({ ...c, text: text.slice(c.at, c.end).replace(PIECES, '') });
    from = c.end;
  }
  return { marked: out + text.slice(from).replace(PIECES, ''), pieces };
}

const NUMBER_TITLE = 'No query returned this number';
const WORDS = /\S\s+\S.{16,}/;       // a printed cell of several words, long enough to wrap
const REF_TITLE = 'A reference the server could not resolve';
const SOFT_TITLE = 'A vague word: check it against the data';

// where a number came from, for its tooltip: "r1 · B · share" and the result's title on a second line
function numberTag(s, shown, ctx) {
  const where = [s.result, s.row, s.col].filter((v) => v != null && String(v) !== '').map(String);
  const describe = ctx.describe[s.result] || '';
  const tip = esc(where.join(' · ')) + (describe ? `&#10;${esc(describe)}` : '');
  const words = `${shown}, from result ${where.join(', ')}${describe ? `: ${describe}` : ''}. Show its row`;
  const attr = (k, v) => (v == null ? '' : ` data-${k}="${esc(v)}"`);
  const data = `${attr('res', s.result)}${attr('row', s.row)}${attr('col', s.col)} data-tip="${tip}" aria-label="${esc(words)}"`;
  // words a cell printed (what happened next in a round, why two teams are alike) wrap with the sentence: a button
  // is one box and would break the line round it
  if (WORDS.test(shown)) return `<span role="button" tabindex="0" class="chat-num chat-num--words"${data}>${esc(shown)}</span>`;
  return `<button type="button" class="chat-num"${data}>${esc(shown)}</button>`;
}

function pieceTag(p, ctx) {
  if (p.num) return numberTag(p.num, p.text, ctx);
  if (p.soft) return `<span class="chat-soft" title="${esc(p.soft.why || SOFT_TITLE)}">${esc(p.text)}</span>`;
  if (p.claim) {
    const title = `${CLAIM_TITLE[p.claim.verdict]}${p.claim.why ? `: ${p.claim.why}` : ''}`;
    return `<span class="chat-claim is-${p.claim.verdict}" title="${esc(title)}">${esc(p.text)}</span>`;
  }
  const ref = isRef(p.text);
  return `<del class="chat-bad${ref ? ' is-ref' : ''}" title="${ref ? REF_TITLE : NUMBER_TITLE}">${esc(p.text)}</del>`;
}

// the pieces of one escaped line put back as their tags
const tags = (s, ctx) => s.replace(PIECES, (c) => { const p = ctx.pieces[c.charCodeAt(0) - PIECE0]; return p ? pieceTag(p, ctx) : ''; });

function cite(s, known) {
  return s.replace(CITE, (_, ids) => citeIds(ids).map((id) => (known.has(id)
      ? `<button type="button" class="chat-cite" data-cite="${id}" title="Show result ${id}">${id}</button>`
      : `<span class="chat-cite is-gone" title="No result ${id} in this answer">${id}</span>`)).join(''));
}

// one line of escaped text: code spans kept apart, the rest gets the game's icons before a grenade or weapon it names
// (components/symbol.js), citations, bold and italics; the marks last
function inline(line, ctx) {
  return esc(line).split(/(`[^`]+`)/).map((part) => {
    if (/^`[^`]+`$/.test(part)) return `<code>${tags(part.slice(1, -1), ctx)}</code>`;
    let s = cite(iconize(part), ctx.known);
    s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>').replace(/__([^_]+)__/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^\w*])\*([^*\s][^*]*?)\*(?!\w)/g, '$1<em>$2</em>');
    return tags(s, ctx);
  }).join('');
}

// a line's sentences, each one that holds a printed number wrapped (class chat-sent): a click on its words opens the
// rows and rounds behind its numbers (views/ask.js). Split on the marked text, where a number is one character, so a
// decimal point never ends a sentence.
const hasNumber = (part, ctx) => [...part.matchAll(PIECES)].some((m) => { const p = ctx.pieces[m[0].charCodeAt(0) - PIECE0]; return p && p.num; });
function sentences(line, ctx) {
  return line.split(/(?<=[.!?])\s+(?=\S)/).map((part) => {
    const html = inline(part, ctx);
    return hasNumber(part, ctx) ? `<span class="chat-sent">${html}</span>` : html;
  }).join(' ');
}

const LIST = /^\s*(?:([-*+])|(\d+)[.)])\s+(.*)$/;

/** Markdown subset to HTML: paragraphs, bullet and numbered lists, headings as bold lines, bold, italics, inline
 *  code, citations, the printed numbers. `known`: the result ids this answer has; `bad`: the unverified tokens
 *  ({token, at}, `at` the offset in `text`); `soft`: the words the checker flagged without refusing ({token, at,
 *  why}, underlined); `audit`: the claim audit's verdicts ({span, at, verdict, why}; the unsupported and
 *  contradicted ones underlined, dashed); `spans`: the printed numbers ({start, end, result, row, col, text});
 *  `offsets`: the answer's offset unit ("utf16", else code points); `describe`: each result id's describe, for the
 *  numbers' tooltips. */
export function renderText(text, { known = [], bad: badIn = [], spans: spansIn = [], offsets = null, describe = {},
  soft: softIn = [], audit = [] } = {}) {
  const src = String(text || '');
  const { spans, bad, soft } = toUnits(src, spansIn, badIn, offsets, softIn);
  const struck = badSpans(src, bad, numberSpans(src, spans));
  const nums = numberSpans(src, spans, struck);
  const flagged = softSpans(src, soft, [...struck, ...nums]);
  // the audit's offsets are always UTF-16 (it came with the checker's)
  const claims = offsets === 'utf16' ? claimSpans(src, audit, [...struck, ...nums, ...flagged]) : [];
  const { marked, pieces } = mark(src, struck, nums, flagged, claims);
  const ctx = { known: new Set(known), pieces, describe: describe || {} };
  const blocks = [];
  let para = [];
  let list = null;
  const flushPara = () => { if (para.length) blocks.push(`<p>${para.map((l) => sentences(l, ctx)).join('<br>')}</p>`); para = []; };
  const flushList = () => { if (list) blocks.push(`<${list.tag}>${list.items.map((i) => `<li>${sentences(i, ctx)}</li>`).join('')}</${list.tag}>`); list = null; };
  for (const raw of marked.replace(/\r\n?/g, '\n').split('\n')) {
    const line = raw.replace(/\s+$/, '');
    if (!line.trim()) { flushPara(); flushList(); continue; }
    const m = line.match(LIST);
    if (m) {
      flushPara();
      const tag = m[1] ? 'ul' : 'ol';
      if (list && list.tag !== tag) flushList();
      if (!list) list = { tag, items: [] };
      list.items.push(m[3]);
      continue;
    }
    if (list && /^\s{2,}\S/.test(raw)) { list.items[list.items.length - 1] += ` ${line.trim()}`; continue; }
    flushList();
    const h = line.match(/^#{1,6}\s+(.*)$/);
    if (h) { flushPara(); blocks.push(`<p class="chat-h">${inline(h[1], ctx)}</p>`); continue; }
    para.push(line.trim());
  }
  flushPara();
  flushList();
  return blocks.join('');
}
