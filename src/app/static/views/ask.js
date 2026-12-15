// Ask (#/team/<id>/ask): a coach's questions about the team, answered by POST /api/teams/<id>/chat
// (src/app/api/chat.py, designs/chat_design.md sections 4b and 5). The model only phrases what the query engine
// counted and writes no digit: the server prints every number from a result cell, and each one is a mark that names
// its cell on hover and, clicked, lights that row and cell in its result's card (so a number phrased against the
// wrong row is caught by eye). [r3] citations scroll to the card; the cards draw the results' own rows
// (components/chat_cards.js), every round is a chip that opens the shared replay (ctx.replay), and an answer the
// checker could not verify carries a warning band with the bad tokens struck out.
//
// An answer is its short text and at most ONE visual: the shared replay, mounted inline in its card (ctx.replay.mount,
// components/chat_board.js), Full screen opening the same over the app (ctx.replay.open). It shows a board (design
// section 5d: a round the replay plays; a board from the data lists the rounds it stands on after it) or a radar
// show's rounds (section 5b: each at the event it counted; its View menu has them all on one radar, synced there).
// The reasons stay hidden until asked for: a click on a number or on a sentence holding numbers opens, right under
// that line, the cards of its results with its rows lit and only their rounds (the query, the test and the notes
// folded in each card), and "Show the data" unfolds every card.
//
// A replay moment: the replay's "Ask about this moment" (components/replay.js) leaves {team, demo, round, t, label}
// in sessionStorage under MOMENT and fires `cv-ask-moment`; the team's chat takes it as a chip above the box ("Round
// 14, 1:12") and sends it with every question while it stays (POST body `moment`, src/app/chat/moment.py).
//
// An interval: the replay's seek-bar selection sends the same with `t0` (its start; `t` its end): the chip reads
// "Interval" and the turn's facts are the interval's.
//
// The map (design section 5e): "Map" beside the box opens the coach's own board at the end of the conversation, the
// inline map with its editor (components/chat_edit.js: players, grenades, routes, steps, their plays); Edit on any
// board of the conversation takes that board up instead. While it is open every question goes with it (POST body
// `board`, its spec; a play's own moment as `moment`), the asked board stays in the question's bubble, and the
// answer may bring a changed board, which Edit takes up again.
//
// The analyst's tools (src/app/chat/analyst_tools.py): a situation search shown as "radar" is its rounds on the inline
// map, closest first, each opened at its matched moment, with the ranked list under it (each round's closeness in
// words and what happened next; a click steps the map, as Previous / Next do); a lookup's or a team search's table is
// the visual itself (its page columns, a round as its chip), the program folded under "What was computed".
//
// The layout: the view fills the window under the header; the conversation scrolls in its log and the question box
// stays at the bottom (chat.css). Waiting (an answer, the saved conversations, the map) shows the loading mark
// (components/loading.js).
//
// The conversation is kept per team in memory and in sessionStorage, and saved in the workspace under its own id
// (api/chats.py) at each question and answer; History lists the team's saved conversations to open again or delete,
// New conversation starts another. A request keeps running when the view goes (an answer takes a while); it lands in
// the team's history and is drawn if the view is showing that team again.

import { esc, renderText, citedIds, withoutUnverified } from '../components/chat_text.js';
import { CHIPS_SHOWN, card, roundLists, rowTarget } from '../components/chat_cards.js';
import { costText } from '../components/chat_cost.js';
import { boardHtml, boardOpts, fullOpts, markRanked } from '../components/chat_board.js';
import { makeEditor, blank, hasRefs, summary } from '../components/chat_edit.js';
import { loadingHtml } from '../components/loading.js';

const EXAMPLES = [
  'Which site do they plant on eco rounds?',
  'When they buy a P250 on T, where do they go?',
  'How often do they win after losing the pistol?',
  'Who dies first on CT, and where?',
];
const STORE = 'coravela.ask.v1.';
export const MOMENT = 'coravela.ask.moment';   // the replay's moment waiting for its team's chat (components/replay.js)
const HIT_MS = 2000;          // how long a number's row stays lit (chat.css chat-hit runs as long)
const chats = new Map();      // team id -> {turns: [{role, content, response?, moment?, board?}], cid, api, pending, error, draft, moment, board}
let live = null;              // {el, id, ctx}: the view on screen

let styled = null;
// the stylesheet, linked once; the box is measured, so the view waits for it
function style() {
  if (!styled) {
    styled = new Promise((done) => {
      const link = Object.assign(document.createElement('link'), { rel: 'stylesheet', href: new URL('../components/chat.css', import.meta.url).href });
      link.onload = link.onerror = () => done();
      document.head.append(link);
    });
  }
  return styled;
}

// ── the history ──────────────────────────────────────────────────────────────

function chatOf(id) {
  if (!chats.has(id)) {
    let turns = [];
    try { turns = JSON.parse(sessionStorage.getItem(STORE + id) || '[]'); } catch { turns = []; }
    let moment = null;
    try { moment = JSON.parse(sessionStorage.getItem(`${STORE}${id}.moment`) || 'null'); } catch { moment = null; }
    let board = null;         // the coach's board in the editor: {spec, moment?, title?, k}
    try { board = JSON.parse(sessionStorage.getItem(`${STORE}${id}.board`) || 'null'); } catch { board = null; }
    const cid = sessionStorage.getItem(`${STORE}${id}.cid`) || null;     // the saved conversation's id, from its first question
    chats.set(id, { turns: Array.isArray(turns) ? turns : [], cid, api: null, pending: null, error: null, draft: '', moment,
      board: board && board.spec && Array.isArray(board.spec.frames) ? board : null });
  }
  return chats.get(id);
}

const newCid = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
const chatsUrl = (id, cid = '') => `/teams/${encodeURIComponent(id)}/chats${cid ? `/${encodeURIComponent(cid)}` : ''}`;

// `remote` false: only the tab's copy (a conversation just opened from the workspace is already saved there)
function save(id, { remote = true } = {}) {
  const { turns, moment, board, cid, api } = chatOf(id);
  if (remote && cid && api && turns.length) api.put(chatsUrl(id, cid), { turns }).catch(() => { /* the tab keeps it */ });
  try { if (cid) sessionStorage.setItem(`${STORE}${id}.cid`, cid); else sessionStorage.removeItem(`${STORE}${id}.cid`); } catch { /* storage off */ }
  try { sessionStorage.setItem(`${STORE}${id}.moment`, JSON.stringify(moment || null)); } catch { /* storage off */ }
  try {
    sessionStorage.setItem(`${STORE}${id}.board`, JSON.stringify(board ? { spec: board.spec, moment: board.moment || null, title: board.title || null, k: board.k || 0 } : null));
  } catch { /* storage off */ }
  try { sessionStorage.setItem(STORE + id, JSON.stringify(turns)); } catch {
    // over the quota: keep the words, drop the results
    try { sessionStorage.setItem(STORE + id, JSON.stringify(turns.map(({ role, content }) => ({ role, content })))); } catch { /* storage off */ }
  }
}

// the history sent with a question: from the (n + 1)-th last question on, n the earlier questions the model reads
// (each answer's history_turns, config.CHAT_HISTORY_TURNS; the server trims the same way, llm.history); an unverified
// answer without its struck tokens (each "[unverified]"), so the model does not take the numbers no query returned
// for its own findings
function recent(turns) {
  const n = turns.map(t => t.response && t.response.history_turns).filter(Number.isFinite).pop();
  const asks = turns.flatMap((t, i) => (t.role === 'user' ? [i] : []));
  return n != null && asks.length > n + 1 ? turns.slice(asks[asks.length - n - 1]) : turns;
}
export const messages = (turns) => recent(turns).map(({ role, content, response: r }) => ({
  role,
  content: role === 'assistant' && r && r.verified === false && r.answer && r.answer.text === content
    ? withoutUnverified(content, { bad: r.unverified, spans: r.answer.spans, offsets: r.answer.offsets }) : content,
}));

// ── a replay moment ──────────────────────────────────────────────────────────

/** the moment the replay left for team `id`, now the chat's chip (true when there was one) */
function takeMoment(id) {
  let m = null;
  try { m = JSON.parse(sessionStorage.getItem(MOMENT) || 'null'); } catch { m = null; }
  if (!m || m.team !== id || !m.demo || !Number.isFinite(+m.round) || !Number.isFinite(+m.t)) return false;
  sessionStorage.removeItem(MOMENT);
  const chat = chatOf(id);
  chat.moment = { demo: String(m.demo), round: +m.round, t: +m.t, ...(Number.isFinite(m.t0) ? { t0: +m.t0 } : {}),
    label: String(m.label || `Round ${m.round}`) };
  save(id);
  return true;
}
const momentChip = (m, removable) => `<span class="chat-moment"><span class="chat-moment__k">${m.t0 != null ? 'Interval' : 'Moment'}</span>${esc(m.label)}${removable
  ? '<button type="button" class="chat-moment__x" data-act="unmoment" aria-label="Ask without this moment">&times;</button>' : ''}</span>`;
// the map's chip: a play's name (", edited" once a piece was moved and it is the coach's sketch), else what is on it
const boardName = (b) => (b.title ? `${b.title}${(b.built || b).badge === 'sketch' ? ', edited' : ''}` : summary(b.spec));
const boardChip = (b, removable) => `<span class="chat-moment"><span class="chat-moment__k">Map</span>${esc(boardName(b))}${removable
  ? '<button type="button" class="chat-moment__x" data-act="unboard" aria-label="Put the map away">&times;</button>' : ''}</span>`;
if (typeof window !== 'undefined') {
  window.addEventListener('cv-ask-moment', () => {
    if (live && takeMoment(live.id)) { redraw(live.id); live.el.querySelector('textarea')?.focus({ preventScroll: false }); }
  });
}

// ── asking ───────────────────────────────────────────────────────────────────

function errorWords(e, id) {
  const body = (e && e.body) || {};
  if (e && e.status === 503 && body.missing_key) {
    return { title: 'No API key', html: `The chat needs an Anthropic API key. Set <code>ANTHROPIC_API_KEY</code> in the
      environment of the app (PowerShell: <code>$env:ANTHROPIC_API_KEY = "..."</code>) and restart the app.` };
  }
  if (e && e.status === 404 && body.missing) {
    return { title: 'Facts not computed yet', html: `The chat reads the team's facts, which are not computed yet for this
      team. Press <b>Read again</b> on its <a href="#/team/${encodeURIComponent(id)}/demos">Demos</a> tab (or run
      <code>python -m src.app.compute.facts --team workspace/teams/${esc(id)}/team.json</code>), then ask again.` };
  }
  if (e && body.rebuild) {
    return { title: 'Facts need recomputing', html: `This team's facts are out of date or damaged (built by an older
      version of the app, or a rebuild under way). Press <b>Read again</b> on its
      <a href="#/team/${encodeURIComponent(id)}/demos">Demos</a> tab and ask again once it is done.` };
  }
  if (e && body.upstream) {
    const code = body.status != null ? ` (${esc(body.status)})` : '';
    return { title: 'No answer from the model', html: `Claude's API answered an error${code}: ${esc(body.error || e.message || 'no reason given')}.
      Ask again in a moment.` };
  }
  if (e && e.status === 404) return { title: 'No chat here', html: 'This build of the app has no chat API (POST /api/teams/&lt;id&gt;/chat).' };
  if (!e || !e.status) return { title: 'The app is not answering', html: 'Is the app still running? Start it again and retry.' };
  return { title: `The chat failed (${esc(e.status)})`, html: esc(body.error || e.message || 'no reason given') };
}

async function ask(id, api, question) {
  const chat = chatOf(id);
  if (chat.pending || !question.trim()) return;
  chat.error = null;
  chat.draft = '';
  if (!chat.cid) chat.cid = newCid();
  // the coach's board goes with the question and into its bubble; a play's pieces still on its round's rows need
  // that round's moment, which then is the turn's (the replay's chip waits for the next question)
  const draft = chat.board && chat.board.built ? chat.board : null;
  const own = draft && draft.moment && hasRefs(draft.spec) ? draft.moment : null;
  const moment = own || chat.moment;
  chat.turns.push({ role: 'user', content: question.trim(), ...(moment && !own ? { moment } : {}),
    ...(draft ? { board: { ...draft.built, title: draft.title || null }, ...(own ? { boardMoment: own } : {}) } : {}) });
  if (draft) dropDraft(id);
  save(id);
  const body = { messages: messages(chat.turns), ...(draft ? { board: draft.spec } : {}),
    ...(moment ? { moment: { demo: moment.demo, round: moment.round, t: moment.t, ...(moment.t0 != null ? { t0: moment.t0 } : {}) } } : {}) };
  const req = api.post(`/teams/${encodeURIComponent(id)}/chat`, body);
  chat.pending = req;
  redraw(id, { scroll: 'end' });
  try {
    const res = await req;
    const text = (res && res.answer && res.answer.text) || '';
    chat.turns.push({ role: 'assistant', content: text, response: res });
  } catch (e) {
    // the question goes back into the box, so a retry or a fix is one keypress
    const q = chat.turns.pop();
    chat.error = { question: q.content, moment: q.moment, ...errorWords(e, id) };
    chat.draft = q.content;
    if (draft && !chat.board) chat.board = { spec: draft.spec, moment: draft.moment || null, title: draft.title || null, k: draft.k || 0 };
  } finally {
    chat.pending = null;
    save(id);
    redraw(id, { scroll: 'last' });
  }
}

// ── drawing ──────────────────────────────────────────────────────────────────

// each unverified entry is {token, at}: struck at its offset in the text, listed once here; a raw {...} token is a
// reference the server could not resolve, anything else a number no query returned
// the answer stopped at the query limit (config.CHAT_MAX_STEPS): written from what was found by then
const capNote = (res) => (res.capped ? `<div class="chat-unverified chat-capped" role="note"><b>Query limit reached.</b> ` +
  'This answer was written from the queries run by then; asking for one thing at a time may settle the rest.</div>' : '');

function band(res, bad) {
  if (res.verified !== false) return capNote(res);
  const tokens = [...new Set(bad.map((b) => String(b && typeof b === 'object' ? b.token ?? '' : b ?? '')).filter((t) => t.trim()))];
  const refs = tokens.filter((t) => /^\{[^{}]*\}$/.test(t));
  const nums = tokens.filter((t) => !refs.includes(t));
  const list = (ts) => ts.map((t) => `<del>${esc(t)}</del>`).join(', ');
  const parts = [
    nums.length ? `No query returned ${nums.length === 1 ? 'this' : 'these'}: ${list(nums)}.` : '',
    refs.length ? `${refs.length === 1 ? 'A reference' : 'References'} the server could not resolve: ${list(refs)}.` : '',
  ].filter(Boolean);
  return `${capNote(res)}<div class="chat-unverified" role="note"><b>Not verified.</b> ${parts.length
    ? `${parts.join(' ')} Read ${tokens.length === 1 ? 'it' : 'them'} as unchecked.`
    : 'The checker could not match every number in this answer to a query.'}</div>`;
}

export function answerHtml(turn, n, reg) {
  const res = turn.response;
  if (!res || !res.answer) {
    return `<div class="chat-text">${renderText(turn.content)}</div>`;
  }
  const results = res.results || {};
  const show = (res.answer.show || []).filter((s) => s && s.result);
  const spans = Array.isArray(res.answer.spans) ? res.answer.spans.filter((s) => s && s.result != null) : [];
  const board = (res.answer.show || []).find((s) => s && s.as === 'board' && s.board);
  // a result the text cites, prints a number from or places a board's piece by, but does not show, still gets its
  // card (a table), so every number and every piece can be traced to its row
  const placed = board && Array.isArray(board.board.results) ? board.board.results.map(String) : [];
  const extra = [...new Set([...spans.map((s) => String(s.result)), ...citedIds(res.answer.text), ...placed])]
    .filter((rid) => !show.some((s) => s.result === rid) && results[rid]).map((rid) => ({ result: rid, as: 'table' }));
  const items = [...show, ...extra];
  const uid = `ask-${n}`;
  const known = items.map((s) => s.result);
  // a number's tooltip names its result by the card's heading
  const describe = Object.fromEntries(Object.entries(results).map(([rid, r]) => [rid, (r && (r.title || r.describe)) || '']));
  const bad = res.verified === false ? (res.unverified || []) : [];
  const ctx = { reg, index: res.rounds_index || {}, uid };
  // the one visual up front: the replay of a board, else of the first radar entry (a situation search's rounds with
  // their ranked list), else an analyst tool's table (a lookup's, a team search's: its page columns, the program or
  // how it matched folded under it)
  const held = heldOf(turn);
  const tab = held ? null : show.find((s) => s.as === 'table' && results[s.result] && results[s.result].ok && results[s.result].tool);
  const shown = held ? boardHtml(held, `${n}`) : tab ? card(results[tab.result], { ...tab, compact: true }, { ...ctx, uid: `${uid}-v` }) : '';
  const cards = items.map((s) => card(results[s.result], s.as === 'radar' ? { ...s, as: 'table' } : s, ctx)).join('');
  // the server's notes on the answer as a whole: with the data
  const notes = (Array.isArray(res.warnings) ? res.warnings : []).filter((w) => w != null && String(w).trim());
  const warn = notes.length ? `<ul class="chat-warn chat-notes">${notes.map((w) => `<li>${esc(w)}</li>`).join('')}</ul>` : '';
  const tokens = costText(res);
  const meta = [res.model, res.steps != null ? `${res.steps} step${res.steps === 1 ? '' : 's'}` : '', tokens].filter(Boolean).join(' · ');
  const data = cards || warn ? `<details class="chat-data"><summary>Show the data</summary><div class="chat-cards">${warn}${cards}</div></details>` : '';
  return `${band(res, bad)}<div class="chat-text" data-uid="${uid}">${renderText(res.answer.text, { known, bad, spans, describe, offsets: res.answer.offsets, soft: res.soft || [], audit: res.audit || [] })}</div>
    ${shown ? `<div class="chat-visual">${shown}</div>` : ''}${data}
    ${meta ? `<p class="chat-meta">${esc(meta)}</p>` : ''}`;
}

function logHtml(chat, reg) {
  const out = chat.turns.map((t, n) => (t.role === 'user'
    ? `<div class="chat-msg chat-msg--user${t.board ? ' has-board' : ''}">${t.moment ? momentChip(t.moment, false) : ''}${t.board
      ? `${boardChip(t.board, false)}${boardHtml(t.board, `${n}`)}` : ''}<p>${esc(t.content)}</p></div>`
    : `<article class="chat-msg chat-msg--answer" data-turn="${n}">${answerHtml(t, n, reg)}</article>`));
  if (chat.pending) out.push(`<div class="chat-msg chat-msg--answer chat-pending">${loadingHtml('Counting')}</div>`);
  if (chat.error) {
    out.push(`<div class="chat-msg chat-msg--user is-failed">${chat.error.moment ? momentChip(chat.error.moment, false) : ''}<p>${esc(chat.error.question)}</p></div>
      <div class="chat-msg chat-error" role="alert"><b>${esc(chat.error.title)}</b><p>${chat.error.html}</p>
      <p><button type="button" class="pill" data-act="retry">Ask again</button></p></div>`);
  }
  return out.join('');
}

function emptyHtml(team) {
  return `<div class="chat-empty">
    <p class="muted">Ask about ${esc(team)} in plain words. Every number comes from a query over their rounds: click it
    for the rows and rounds behind it.</p>
    <div class="chat-examples">${EXAMPLES.map((q) => `<button type="button" class="pill" data-example="${esc(q)}">${esc(q)}</button>`).join('')}</div>
  </div>`;
}

function redraw(id, { scroll = null } = {}) {
  if (!live || live.id !== id || !live.el.isConnected) return;
  const { el } = live;
  const chat = chatOf(id);
  const reg = roundLists();
  live.reg = reg;
  const log = el.querySelector('.chat-log');
  const team = (live.ctx.team && live.ctx.team.name) || id;
  const proofs = keepProofs(log);
  log.innerHTML = chat.turns.length || chat.pending || chat.error ? logHtml(chat, reg) : chat.board ? '' : emptyHtml(team);
  el.querySelector('[data-act="clear"]').hidden = !chat.turns.length;
  const box = el.querySelector('textarea');
  const send = el.querySelector('[data-act="send"]');
  if (chat.draft && !box.value) { box.value = chat.draft; fit(box); }
  const chip = el.querySelector('.chat-form__moment');
  chip.innerHTML = `${chat.moment ? momentChip(chat.moment, true) : ''}${chat.board ? boardChip(chat.board, true) : ''}`;
  chip.hidden = !chat.moment && !chat.board;
  box.placeholder = chat.board ? 'Ask about this map' : chat.moment ? `Ask about this ${chat.moment.t0 != null ? 'interval' : 'moment'}` : `Ask about ${team}`;
  el.querySelector('[data-act="map"]').hidden = !!chat.board;
  mountDraft(chat, log);
  send.disabled = !!chat.pending;
  restoreProofs(log, proofs);
  mountBoards(chat, log, !!scroll);
  if (scroll === 'end') toBottom('smooth');
  if (scroll === 'last') {
    const target = chat.error ? log.querySelector('.chat-error') : [...log.querySelectorAll('.chat-msg--answer')].pop();
    target?.scrollIntoView({ block: 'start', behavior: 'smooth' });
    if (!chat.error) box.focus({ preventScroll: true });
  }
}

// the conversation scrolls in its log (chat.css), not the window
const toBottom = (behavior = 'auto') => { const log = live && live.el.querySelector('.chat-log'); if (log) log.scrollTo({ top: log.scrollHeight, behavior }); };
// the box grows with its text (border-box: the height takes the borders too)
const fit = (box) => { box.style.height = 'auto'; box.style.height = `${Math.min(box.scrollHeight + box.offsetHeight - box.clientHeight, 240)}px`; };

// ── the round chips, citations and the form ──────────────────────────────────

function openRounds(ctx, id, list, j) {
  if (!list || !ctx.replay || typeof ctx.replay.open !== 'function') return;
  const index = list.index || {};
  const here = index[list.keys[j]] || {};
  // one map per replay: the clicked round's map, the rest of the row's rounds on it
  const keys = list.keys.filter((k) => !here.map || !index[k] || !index[k].map || index[k].map === here.map);
  const rounds = keys.map((k) => {
    const i = k.lastIndexOf(':');
    const info = index[k] || {};
    return { demo: info.match || k.slice(0, i), round: info.round != null ? +info.round : +k.slice(i + 1), ...(info.label ? { label: info.label } : {}) };
  });
  const opts = { team: id, rounds, mode: 'round', title: list.title, j: Math.max(0, keys.indexOf(list.keys[j])) };
  if (!dockRounds(ctx, opts)) ctx.replay.open(opts);
}

// the rounds in the page's free right-hand column (the same replay, mounted; its own Close and Full screen), so the
// conversation stays in view; on a screen too narrow for the column, over the app as before
const DOCK_MIN_PX = 1280;
function dockRounds(ctx, opts) {
  const page = live && live.el.querySelector('.chat-page'), dock = page && page.querySelector('.chat-dock');
  if (!dock || typeof ctx.replay.mount !== 'function' || window.innerWidth < DOCK_MIN_PX) return false;
  page.classList.add('has-dock');
  dock.hidden = false;
  if (live.dock) live.dock.open(opts);
  else live.dock = ctx.replay.mount(dock, { ...opts, onClose: closeDock });
  return true;
}
function closeDock() {
  if (!live) return;
  if (live.dock && live.dock.destroy) live.dock.destroy();
  live.dock = null;
  const page = live.el.querySelector('.chat-page'), dock = page && page.querySelector('.chat-dock');
  if (page) page.classList.remove('has-dock');
  if (dock) { dock.replaceChildren(); dock.hidden = true; }
}

// ── the reasons behind a line: its cards, right under it ─────────────────────

// the answer's response behind an element of its message
function responseOf(node) {
  const msg = node.closest('.chat-msg--answer');
  const turn = msg && live ? chatOf(live.id).turns[+msg.dataset.turn] : null;
  return { msg, res: turn && turn.response };
}

// the cells to light in a card: its rows and cells for HIT_MS (a chip folded under "+n more" unfolded)
function light(cardEl, row, col) {
  const { rows, cells } = rowTarget(cardEl, row ?? null, col ?? null);
  for (const c of [...rows, ...cells]) {
    if (c.hidden) c.parentElement.querySelector('.chat-more[aria-expanded="false"]')?.click();
  }
  for (const node of new Set([...rows, ...cells])) {
    node.classList.remove('is-hit', 'is-hit-cell');
    void node.offsetWidth;        // restart the fade on a second click
    node.classList.add(cells.includes(node) ? 'is-hit-cell' : 'is-hit');
    clearTimeout(node.hitTimer);
    node.hitTimer = setTimeout(() => node.classList.remove('is-hit', 'is-hit-cell'), HIT_MS);
  }
}

/** Open (or, asked again, close) the cards behind one line of an answer right under it: `nums` the number marks
 *  ({res, row, col}) the line holds, or a result cited whole ({res}). Each card lights its rows and lists only their
 *  rounds; its query, test and notes are in the card. */
function openProof(anchor, nums) {
  const { msg, res } = responseOf(anchor);
  if (!msg || !res || !nums.length) return;
  const block = anchor.closest('.chat-text > *') || anchor;
  const sig = nums.map((x) => `${x.res}|${x.row ?? ''}`).join(';');
  const open = msg.querySelector('.chat-proof');
  const same = open && open.dataset.sig === sig && open.previousElementSibling === block;
  if (open) open.remove();
  msg.querySelectorAll('.is-open').forEach((x) => x.classList.remove('is-open'));
  if (same) return;
  const byRes = new Map();
  nums.forEach((x) => { if (!byRes.has(x.res)) byRes.set(x.res, []); if (x.row != null) byRes.get(x.res).push(x.row); });
  const ctx = { reg: live.reg, index: res.rounds_index || {}, uid: `ask-${msg.dataset.turn}-why` };
  const cards = [...byRes].map(([rid, rows]) => card((res.results || {})[rid], { result: rid, as: 'table', focus: rows }, ctx)).join('');
  const box = Object.assign(document.createElement('div'), { className: 'chat-proof' });
  box.dataset.sig = sig;
  box.innerHTML = `<div class="chat-proof__bar"><span>Where ${nums.length === 1 && nums[0].row != null ? 'this number' : 'this'} comes from</span>
    <button type="button" class="chat-proof__x" data-act="unproof">Hide</button></div><div class="chat-cards">${cards}</div>`;
  block.after(box);
  anchor.classList.add('is-open');
  for (const x of nums) {
    const cardEl = box.querySelector(`.chat-card[data-rid="${CSS.escape(String(x.res))}"]`);
    if (cardEl && x.row !== undefined) light(cardEl, x.row, x.col);
  }
  box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

// a redraw of the log keeps each answer's open cards: where each stood (its line's index among the message's
// elements, the box taken out first) and which marks were open; the redrawn message is the same HTML
function keepProofs(log) {
  return [...log.querySelectorAll('.chat-msg--answer[data-turn]')].flatMap((msg) => {
    const box = msg.querySelector('.chat-proof');
    const prev = box && box.previousElementSibling;
    if (!prev) return [];
    box.remove();
    const all = [...msg.querySelectorAll('*')];
    return [{ turn: msg.dataset.turn, box, at: all.indexOf(prev), open: all.flatMap((x, i) => (x.classList.contains('is-open') ? [i] : [])) }];
  });
}
function restoreProofs(log, proofs) {
  for (const p of proofs) {
    const msg = log.querySelector(`.chat-msg--answer[data-turn="${CSS.escape(p.turn)}"]`);
    const all = msg ? [...msg.querySelectorAll('*')] : [];
    if (!all[p.at]) continue;
    p.open.forEach((i) => all[i] && all[i].classList.add('is-open'));
    all[p.at].after(p.box);
  }
}

const numOf = (b) => ({ res: b.dataset.res || '', row: b.dataset.row ?? null, col: b.dataset.col ?? null });

// a number's tooltip (chat.css .chat-num::after, at most TIP_W wide) shifted left so it stays inside the log, which
// clips what overflows it (it scrolls)
const TIP_W = 340;
function placeTip(e) {
  const num = e.target.closest && e.target.closest('.chat-num');
  if (!num) return;
  const r = num.getBoundingClientRect();
  const w = Math.min(TIP_W, window.innerWidth * 0.8);
  const edge = Math.min(window.innerWidth, num.closest('.chat-log')?.getBoundingClientRect().right ?? Infinity);
  num.style.setProperty('--tip-dx', `${Math.min(0, edge - 12 - (r.left - 6 + w))}px`);
}

// ── the visual: the shared replay inside its card ────────────────────────────

// what a turn's inline map shows ({replay, caption?}): the board the coach asked with; an answer's board, else its
// first radar entry
function heldOf(turn) {
  if (turn && turn.role === 'user') return turn.board && turn.board.replay ? turn.board : null;
  const show = (turn && turn.response && turn.response.answer && turn.response.answer.show) || [];
  const board = show.find((s) => s && s.as === 'board' && s.board && s.board.replay);
  if (board) return board.board;
  const radar = show.find((s) => s && s.as === 'radar' && s.radar && s.radar.replay);
  return radar ? radar.radar : null;
}
// each answer's replay is mounted once (only a new answer's plays); a redraw of the log moves the mounted replay
// into the new card as it is (playing or paused, at its second), and a replay no longer in the log is destroyed
function mountBoards(chat, log, fresh) {
  if (!live.ctx.replay || typeof live.ctx.replay.mount !== 'function') return;
  const last = chat.turns.length - 1, seen = new Set();
  log.querySelectorAll('.chat-board[data-board]').forEach((card) => {
    const n = +card.dataset.board, held = heldOf(chat.turns[n]);
    const slot = card.querySelector('.chat-board__replay');
    if (!held || !slot) return;
    seen.add(held);
    const had = live.boards.get(held);
    if (had) { slot.replaceWith(had.slot); markRanked(card, rankedAt(card)); }
    else {
      const asked = chat.turns[n].role === 'user';
      const opts = boardOpts(held, live.id, asked || !(fresh && n === last),
        { onFull: () => fullBoard(held, live.ctx, live.id), onEdit: () => editBoard(live.id, held, chat.turns[n]) });
      const handle = live.ctx.replay.mount(slot, asked ? {} : opts);
      // the board the coach asked with rests on its first step as he built it (its grenades down), not at second 0
      if (asked) handle.open(opts).then(() => { const rv = handle.reviewer(), at = held.layout && held.layout[0]; if (rv && at) rv.seek(at.t); });
      live.boards.set(held, { slot, handle });
    }
  });
  for (const [b, { handle }] of live.boards) {
    if (!seen.has(b)) { if (handle && handle.destroy) handle.destroy(); live.boards.delete(b); }
  }
}
// a situation search's ranked list (components/chat_board.js) and the inline map under it: a click steps the map
function mountedOf(cardEl) {
  if (!cardEl || !live) return null;
  const held = heldOf(chatOf(live.id).turns[+cardEl.dataset.board]);
  const m = held && live.boards.get(held);
  return m && m.handle && m.handle.reviewer ? m.handle.reviewer() : null;
}
function rankedAt(cardEl) {
  const rv = mountedOf(cardEl);
  return rv ? rv.state().j : 0;
}
function stepRanked(cardEl, j) {
  const rv = mountedOf(cardEl);
  if (!rv) return;
  rv.go(j, true);
  markRanked(cardEl, j);
}
function dropBoards() {
  if (live) live.boards.forEach(({ handle: h }) => h && h.destroy && h.destroy());
  if (live) live.boards = new Map();
}
// Larger: the same replay in the page's right-hand column (over the app on a narrow screen), the inline ones paused
function fullBoard(held, ctx, id) {
  if (!live || !ctx.replay || typeof ctx.replay.open !== 'function') return;
  live.boards.forEach(({ handle: h }) => {
    const rv = h && h.reviewer && h.reviewer(), ov = h && h.overlay && h.overlay();
    if (rv) rv.pause();
    if (ov) ov.pause();
  });
  const opts = fullOpts(held, id);
  if (!dockRounds(ctx, opts)) ctx.replay.open(opts);
}

// ── the coach's own board: the editor at the end of the conversation ─────────

// the editor is built once per board and, like an answer's replay, moved into each redrawn log as it is
function mountDraft(chat, log) {
  if (!chat.board) { dropEditor(); return; }
  if (!live.editor || live.editor.state() !== chat.board) {
    dropEditor();
    const root = Object.assign(document.createElement('section'), { className: 'chat-msg chat-draft' });
    root.setAttribute('aria-label', 'Your map');
    const id = live.id, box = () => live && live.el.querySelector('textarea');
    live.editor = makeEditor(root, { api: live.ctx.api, team: id, replay: live.ctx.replay, state: chat.board, map: usualMap(live.ctx), mapName: (m) => mapWords(live.ctx, m),
      onChange: () => { save(id); chips(id); },
      onAsk: () => { const b = box(); if (b && b.value.trim()) live.el.querySelector('form').requestSubmit(); else if (b) b.focus(); },
      onClose: () => { dropDraft(id); save(id); redraw(id); } });
    live.draftEl = root;
  }
  log.append(live.draftEl);
}
// a new board starts on the map of most of the team's demos; a map is named as the app's tabs name it
function usualMap(ctx) {
  const n = new Map();
  ((ctx.team && ctx.team.demos) || []).forEach((d) => { if (d.map) n.set(d.map, (n.get(d.map) || 0) + 1); });
  return [...n].sort((a, b) => b[1] - a[1])[0]?.[0] || '';
}
const mapWords = (ctx, key) => ((ctx.maps || []).find((m) => m.key === key) || { name: key }).name;
// the board's chip above the box, as the board changes
function chips(id) {
  const chat = chatOf(id), chip = live && live.id === id ? live.el.querySelector('.chat-form__moment') : null;
  if (chip && chat.board) chip.innerHTML = `${chat.moment ? momentChip(chat.moment, true) : ''}${boardChip(chat.board, true)}`;
}
function dropEditor() {
  if (live && live.editor) { live.editor.destroy(); live.draftEl.remove(); live.editor = live.draftEl = null; }
}
function dropDraft(id) { chatOf(id).board = null; if (live && live.id === id) dropEditor(); }
// a new board, or a board of the conversation taken up: a play still on its round's rows keeps them (and its moment),
// any other board comes as its pieces where they were drawn (`edit`: pins)
function openDraft(id, from = null) {
  const chat = chatOf(id);
  if (chat.pending) return;
  chat.board = from || { spec: blank(), moment: null, title: null, k: 0 };
  save(id);
  redraw(id);
  requestAnimationFrame(() => live && live.draftEl && live.draftEl.scrollIntoView({ block: 'end', behavior: 'smooth' }));
}
function editBoard(id, held, turn) {
  if (!held.edit) return;
  const kept = turn && turn.boardMoment && hasRefs(held.spec);
  openDraft(id, kept ? { spec: held.spec, moment: turn.boardMoment, title: held.title || null, k: 0 } : { spec: held.edit, moment: null, title: null, k: 0 });
}

function onClick(e, ctx, id) {
  if (!live) return;
  // a cell of words in the text (components/chat_text.js): a span that acts as the number marks do
  const words = e.target.closest('.chat-num[role="button"]');
  if (words) { openProof(words, [numOf(words)]); return; }
  const t = e.target.closest('button');
  if (!t) {
    // a sentence's words: the rows behind every number it holds
    const sent = e.target.closest('.chat-sent');
    if (sent && !window.getSelection()?.toString()) openProof(sent, [...sent.querySelectorAll('.chat-num')].map(numOf));
    return;
  }
  if (t.dataset.example) { ask(id, ctx.api, t.dataset.example); return; }
  if (t.classList.contains('chat-num')) { openProof(t, [numOf(t)]); return; }
  if (t.dataset.cite) { openProof(t, [{ res: t.dataset.cite }]); return; }
  if (t.dataset.rl != null) { openRounds(ctx, id, live.reg.lists[+t.dataset.rl], +t.dataset.j); return; }
  if (t.dataset.rank != null) { stepRanked(t.closest('.chat-board'), +t.dataset.rank); return; }
  // the inline map's own Previous / Next (the replay steps first): its ranked list follows
  if (t.dataset.rpnav != null) { const b = t.closest('.chat-board'); if (b) markRanked(b, rankedAt(b)); return; }
  if (t.classList.contains('chat-more')) {
    const open = t.getAttribute('aria-expanded') !== 'true';
    t.parentElement.querySelectorAll('.chat-chip').forEach((c, j) => { if (j >= CHIPS_SHOWN) c.hidden = !open; });
    t.setAttribute('aria-expanded', String(open));
    t.textContent = open ? 'fewer' : `+${t.parentElement.querySelectorAll('.chat-chip').length - CHIPS_SHOWN} more`;
    return;
  }
  if (t.dataset.act === 'unproof') {
    const box = t.closest('.chat-proof');
    box?.closest('.chat-msg--answer')?.querySelectorAll('.is-open').forEach((x) => x.classList.remove('is-open'));
    box?.remove();
    return;
  }
  if (t.dataset.act === 'map') { openDraft(id); return; }
  if (t.dataset.act === 'unboard') { dropDraft(id); save(id); redraw(id); return; }
  if (t.dataset.act === 'unmoment') { chatOf(id).moment = null; save(id); redraw(id); live.el.querySelector('textarea').focus(); return; }
  if (t.dataset.act === 'retry') { const chat = chatOf(id); const q = chat.error && chat.error.question; if (q) { live.el.querySelector('textarea').value = ''; ask(id, ctx.api, q); } return; }
  if (t.dataset.act === 'past') { togglePast(id, t.getAttribute('aria-expanded') !== 'true'); return; }
  if (t.dataset.openChat) { openChat(id, t.dataset.openChat); return; }
  if (t.dataset.delChat) { deleteChat(id, t.dataset.delChat); return; }
  if (t.dataset.act === 'clear') {
    const chat = chatOf(id);
    if (chat.pending) return;
    chat.turns = []; chat.error = null; chat.draft = ''; chat.cid = null;
    save(id);
    redraw(id);
    live.el.querySelector('textarea').focus();
  }
}

// ── the saved conversations ──────────────────────────────────────────────────

const when = (sec) => new Date(sec * 1000).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

async function togglePast(id, open) {
  if (!live) return;
  const box = live.el.querySelector('.chat-past');
  live.el.querySelector('[data-act="past"]').setAttribute('aria-expanded', String(open));
  box.hidden = !open;
  if (!open) return;
  box.innerHTML = loadingHtml('Reading the saved conversations');
  let list = [];
  try { list = (await chatOf(id).api.get(chatsUrl(id))).chats || []; } catch { box.innerHTML = '<p class="muted">The saved conversations could not be read.</p>'; return; }
  if (!live || live.id !== id) return;
  const cur = chatOf(id).cid;
  box.innerHTML = list.length ? `<ul>${list.map((c) => `<li class="${c.id === cur ? 'is-current' : ''}">
      <button type="button" class="chat-past__open" data-open-chat="${esc(c.id)}"${c.id === cur ? ' aria-current="true"' : ''}>${esc(c.title || 'Untitled')}
        <span class="faint">${esc(when(c.updated))}, ${c.questions} question${c.questions === 1 ? '' : 's'}</span></button>
      <button type="button" class="chat-past__del" data-del-chat="${esc(c.id)}" aria-label="Delete this conversation">Delete</button></li>`).join('')}</ul>`
    : '<p class="muted">No saved conversations yet: each one is kept from its first question.</p>';
}

async function openChat(id, cid) {
  const chat = chatOf(id);
  if (chat.pending) return;
  let doc;
  try { doc = await chat.api.get(chatsUrl(id, cid)); } catch { return; }
  Object.assign(chat, { turns: Array.isArray(doc.turns) ? doc.turns : [], cid, error: null, draft: '' });
  save(id, { remote: false });
  togglePast(id, false);
  redraw(id);
  requestAnimationFrame(() => toBottom());
}

async function deleteChat(id, cid) {
  const chat = chatOf(id);
  if (chat.pending && chat.cid === cid) return;
  if (!window.confirm('Delete this conversation?')) return;
  try { await chat.api.del(chatsUrl(id, cid)); } catch { return; }
  if (chat.cid === cid) { Object.assign(chat, { turns: [], cid: null, error: null }); save(id, { remote: false }); redraw(id); }
  togglePast(id, true);
}

export async function render(el, ctx) {
  await style();
  const id = ctx.params.id;
  const team = (ctx.team && ctx.team.name) || id;
  el.innerHTML = `<div class="chat-page"><div class="chat">
    <header class="chat-head">
      <h2 class="display">Ask</h2>
      <span class="chat-head__acts"><button type="button" class="pill" data-act="past" aria-expanded="false">History</button>
      <button type="button" class="pill" data-act="clear" hidden>New conversation</button></span>
    </header>
    <div class="chat-past" hidden></div>
    <div class="chat-log" role="log" aria-live="polite" aria-label="Conversation about ${esc(team)}"></div>
    <form class="chat-form" autocomplete="off">
      <div class="chat-form__moment" hidden></div>
      <label class="chat-box"><span class="sr-only">Your question</span>
        <textarea rows="1" placeholder="Ask about ${esc(team)}" maxlength="2000"></textarea></label>
      <button type="button" class="pill chat-form__map" data-act="map" title="Build a setup on the map and ask about it">Map</button>
      <button type="submit" class="pill pill--flame" data-act="send">Ask</button>
    </form>
  </div><aside class="chat-dock" aria-label="Replay" hidden></aside></div>`;
  live = { el, id, ctx, reg: roundLists(), boards: new Map() };
  chatOf(id).api = ctx.api;
  const box = el.querySelector('textarea');
  const form = el.querySelector('form');
  box.value = chatOf(id).draft || '';
  fit(box);
  box.addEventListener('input', () => { chatOf(id).draft = box.value; fit(box); });
  box.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
  });
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    const q = box.value;
    if (!q.trim() || chatOf(id).pending) return;
    box.value = '';
    fit(box);
    ask(id, ctx.api, q);
  });
  el.addEventListener('click', (e) => onClick(e, ctx, id));
  el.addEventListener('keydown', (e) => {
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches('.chat-num[role="button"]')) { e.preventDefault(); e.target.click(); }
  });
  el.addEventListener('pointerover', placeTip);
  el.addEventListener('focusin', placeTip);
  takeMoment(id);
  redraw(id);
  const chat = chatOf(id);
  // no focus on open: the box turns orange only when the coach goes to it
  if (chat.turns.length || chat.pending) requestAnimationFrame(() => toBottom());
}

export function dispose() {
  closeDock();
  dropBoards();
  dropEditor();
  live = null;
}
