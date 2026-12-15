// The Ask chat's map editor (designs/chat_design.md section 5e): the coach builds a board on the inline map. It draws
// nothing of its own: the board is the model's own spec (src/app/chat/board.py), every edit is sent to
// POST /api/teams/<id>/chat/board, which checks it, lays it out and makes it a round, and the shared replay
// (components/replay.js, chrome: 'map') shows that round at the frame being edited. A piece put by hand is a pin,
// "@x,y" in radar pixels (the server writes its region in front); a play picked from the team's results stands on
// its round's own rows until a piece is moved. The badge on the radar is the server's, as for any board.
//
//   makeEditor(root, {api, team, replay, state, map, mapName, onChange, onAsk, onClose}) -> {destroy(), handle()}
//       state: {spec, moment?, title?, k?} (the view keeps it; `built` is set here: the server's answer)
//       map: the map a board without one starts on (when the kit offers it, else the kit's first); mapName: its words
//   the spec's edits, pure (tested under node): place, move, route, erase, addFrame, dropFrame, hitAt, summary, blank
//
// The tools: Move (drag a piece), Route (drag a player to where he walks next: his spot in the next step, which is
// added when there is none; the server routes the walk along the NavMesh), Erase (tap a piece), a T or CT player
// (named from the roster or not), a smoke, molotov, flash or HE (tap the map to place). Steps are the board's
// frames. While a piece is dragged only a small ring follows the pointer; the piece itself is redrawn by the replay.
// The map is a list of the kit's maps (the ones with regions) above the tools: the server builds no board without
// one when the team has several, and another map starts a blank board there (Undo brings the last one back).

import { esc } from './chat_text.js';
import { loadingHtml } from './loading.js';
import { visible } from './roster_shown.js';

export const KINDS = ['smoke', 'molotov', 'flash', 'he'];
const KIND_WORDS = { smoke: 'Smoke', molotov: 'Molotov', flash: 'Flash', he: 'HE' };
const HIT_CSS_PX = 18;       // how near a tap must be to a piece to take it (CSS px, a fingertip)
const DRAG_CSS_PX = 6;       // a press that moves less is a tap, not a drag
const REF = /^\s*r\d+\s*\|/;

const copy = (x) => JSON.parse(JSON.stringify(x));
const pin = (p) => `@${Math.round(p.x)},${Math.round(p.y)}`;
const frames = (spec) => spec.frames;
export const blank = (map) => ({ ...(map ? { map } : {}), frames: [{}] });
/** does the spec still stand on a result's rows (a play's setup not yet all moved)? */
export const hasRefs = (spec) => frames(spec).some((f) => [...(f.tokens || []), ...(f.utility || [])].some((x) => REF.test(x.at || '')));

/** "2 players, 1 smoke" */
export function summary(spec) {
  const ids = new Set(), kinds = {};
  frames(spec).forEach((f) => {
    (f.tokens || []).forEach((t) => ids.add(t.id));
    (f.utility || []).forEach((u) => { kinds[u.kind] = (kinds[u.kind] || 0) + 1; });
  });
  const n = (k, one, many) => (k ? `${k} ${k === 1 ? one : many}` : '');
  const parts = [n(ids.size, 'player', 'players'), ...KINDS.map((k) => n(kinds[k] || 0, k === 'he' ? 'HE' : k, k === 'he' ? 'HEs' : k === 'flash' ? 'flashes' : `${k}s`)),
    frames(spec).length > 1 ? `${frames(spec).length} steps` : ''].filter(Boolean);
  return parts.length ? parts.join(', ') : 'empty';
}

// ── the spec's edits (each returns a new spec) ───────────────────────────────

function freshId(spec, side) {
  const used = new Set(frames(spec).flatMap((f) => (f.tokens || []).map((t) => t.id)));
  let n = 1;
  while (used.has(`${side.toLowerCase()}${n}`)) n += 1;
  return `${side.toLowerCase()}${n}`;
}

/** a new piece in step k: {side, player?} a player (he stands there in the later steps too) or {kind} a grenade */
export function place(spec, k, piece, p) {
  const out = copy(spec);
  if (piece.kind) {
    (out.frames[k].utility = out.frames[k].utility || []).push({ kind: piece.kind, at: pin(p) });
    return out;
  }
  const tok = { id: freshId(out, piece.side), side: piece.side, ...(piece.player ? { player: piece.player } : {}), at: pin(p) };
  out.frames.slice(k).forEach((f) => { (f.tokens = f.tokens || []).push({ ...tok }); });
  return out;
}

/** a piece of step k moved; a player keeps standing there in the later steps where he had not moved on */
export function move(spec, k, hit, p) {
  const out = copy(spec);
  if (hit.type === 'utility') { out.frames[k].utility[hit.i].at = pin(p); delete out.frames[k].utility[hit.i].from; return out; }
  const was = (out.frames[k].tokens.find((t) => t.id === hit.id) || {}).at;
  for (let j = k; j < out.frames.length; j++) {
    const t = (out.frames[j].tokens || []).find((x) => x.id === hit.id);
    if (!t || (j > k && t.at !== was)) break;
    t.at = pin(p);
  }
  // his walk here from the step before is no longer the one an arrow named
  out.frames.forEach((f) => { if (f.arrows) f.arrows = f.arrows.filter((a) => a.from !== was && a.to !== was); });
  out.frames[k].notes = (out.frames[k].notes || []).filter((n) => n.at !== was);
  return out;
}

/** a player's route from step k: where he stands in step k + 1 (a copy of step k's players when there is none) */
export function route(spec, k, id, p) {
  const out = copy(spec);
  if (k + 1 >= out.frames.length) out.frames.push({ tokens: copy(out.frames[k].tokens || []) });
  const next = out.frames[k + 1];
  const here = out.frames[k].tokens.find((t) => t.id === id);
  let t = (next.tokens = next.tokens || []).find((x) => x.id === id);
  if (!t) { t = { ...here }; next.tokens.push(t); }
  const was = t.at;
  for (let j = k + 1; j < out.frames.length; j++) {
    const x = (out.frames[j].tokens || []).find((y) => y.id === id);
    if (!x || (j > k + 1 && x.at !== was)) break;
    x.at = pin(p);
  }
  return out;
}

/** a piece taken off: a grenade from its step, a player from this step on */
export function erase(spec, k, hit) {
  const out = copy(spec);
  if (hit.type === 'utility') { out.frames[k].utility.splice(hit.i, 1); return out; }
  out.frames.slice(k).forEach((f) => {
    const gone = (f.tokens || []).filter((t) => t.id === hit.id).map((t) => t.at);
    f.tokens = (f.tokens || []).filter((t) => t.id !== hit.id);
    if (f.arrows) f.arrows = f.arrows.filter((a) => !gone.includes(a.from));
    if (f.notes) f.notes = f.notes.filter((n) => !gone.includes(n.at));
  });
  if (k > 0 && out.frames[k - 1].arrows) {
    const ids = new Set((out.frames[k].tokens || []).map((t) => t.at));
    out.frames[k - 1].arrows = out.frames[k - 1].arrows.filter((a) => ids.has(a.to));
  }
  return out;
}

/** a step after the last: the players where they stand */
export function addFrame(spec) {
  const out = copy(spec), last = out.frames[out.frames.length - 1];
  out.frames.push({ tokens: copy(last.tokens || []) });
  return out;
}
export function dropFrame(spec, k) {
  const out = copy(spec);
  if (out.frames.length < 2) return out;
  out.frames.splice(k, 1);
  out.frames.forEach((f) => { delete f.arrows; });     // an arrow named a walk between two steps that are no longer neighbours
  return out;
}

/** the piece of a laid-out frame (the server's `layout[k]`) nearest a radar point within `radius` px: players first */
export function hitAt(frame, p, radius) {
  const nearest = (list, hit) => {
    let best = null, near = radius;
    (list || []).forEach((x, i) => { const d = Math.hypot(x.px[0] - p.x, x.px[1] - p.y); if (d <= near) { near = d; best = hit(x, i); } });
    return best;
  };
  return nearest(frame && frame.tokens, (t) => ({ type: 'token', id: t.id, side: t.side, name: t.name }))
    || nearest(frame && frame.utility, (u, i) => ({ type: 'utility', i, kind: u.kind }));
}

// ── the toolbar ──────────────────────────────────────────────────────────────

const FOLDED = { erase: 'Erase', T: 'T player', CT: 'CT player' };     // the tools in More's menu (with KIND_WORDS)
const tool = (id, label, on, title = '') => `<button type="button" class="pill chat-edit__t${on === id ? ' is-on' : ''}" data-tool="${id}" aria-pressed="${on === id}"${title ? ` title="${esc(title)}"` : ''}>${label}</button>`;

/** the map the board is on: the server's when built, else the spec's */
export const mapOf = (S) => (S.built && S.built.map) || (S.spec && S.spec.map) || '';

export function barHtml(S, kit, mapName = (m) => m) {
  const spec = S.spec, n = frames(spec).length, k = Math.min(S.k || 0, n - 1);
  const maps = (kit && kit.maps) || [], on = mapOf(S);
  const mapPick = maps.length > 1 ? `<label class="chat-edit__map"><span class="chat-edit__k">Map</span><select data-edit="map">${on && !maps.includes(on) ? '<option value="" selected></option>' : ''}${
    maps.map((m) => `<option value="${esc(m)}"${m === on ? ' selected' : ''}>${esc(mapName(m))}</option>`).join('')}</select></label>` : '';
  const used = new Set(frames(spec).flatMap((f) => (f.tokens || []).map((t) => t.player).filter(Boolean)));
  const names = visible((kit && kit.players) || [], (p) => [p]).filter((p) => !used.has(p));   // not a player the report hides
  const who = S.tool === 'T' || S.tool === 'CT'
    ? `<label class="chat-edit__who"><span class="sr-only">Which player</span><select data-edit="who"><option value="">Unnamed</option>${names.map((p) => `<option${S.who === p ? ' selected' : ''}>${esc(p)}</option>`).join('')}</select></label>` : '';
  const plays = ((kit && kit.plays) || []).filter((p) => !on || p.map === on);    // a play is shown on its own map
  const group = (side) => { const ps = plays.filter((p) => p.side === side); return ps.length ? `<optgroup label="${side} side">${ps.map((p) => `<option value="${esc(`${p.map}|${p.side}|${p.n}`)}">${esc(p.name)}${p.name.endsWith(')') ? ', ' : ' ('}${p.rounds} rounds${p.name.endsWith(')') ? '' : ')'}</option>`).join('')}</optgroup>` : ''; };
  const picker = plays.length ? `<label class="chat-edit__plays"><span class="sr-only">Load one of their plays</span><select data-edit="play"><option value="">Their plays</option>${group('T')}${group('CT')}</select></label>` : '';
  const max = (kit && kit.limits && kit.limits.frames) || 6;
  const steps = `<span class="chat-edit__steps" role="group" aria-label="Steps"><span class="chat-edit__k">Step</span>${frames(spec).map((_, j) => `<button type="button" class="pill chat-edit__s${j === k ? ' is-on' : ''}" data-step="${j}" aria-pressed="${j === k}">${j + 1}</button>`).join('')}` +
    `<button type="button" class="pill chat-edit__s" data-edit="step+" title="Add a step: the players where they stand"${n >= max ? ' disabled' : ''}>+</button>` +
    (n > 1 ? `<button type="button" class="pill chat-edit__s" data-edit="step-" title="Remove this step">&minus;</button>` : '') + '</span>';
  // on a phone the row is Move, Route, More (named after the tool picked in it) and Ask about this; the rest folds
  // into More's menu (chat.css). Elsewhere the fold is no box and More is not shown
  const folded = FOLDED[S.tool] || KIND_WORDS[S.tool];
  return `${mapPick}<div class="chat-edit__row${S.more ? ' is-more' : ''}" role="toolbar" aria-label="Edit the map">
      <span class="chat-edit__g">${tool('move', 'Move', S.tool, 'Drag a piece to move it')}${tool('route', 'Route', S.tool, 'Drag a player to where he walks next')}</span>
      <button type="button" class="pill chat-edit__t chat-edit__more${folded ? ' is-on' : ''}" data-edit="more" aria-expanded="${!!S.more}">${folded || 'More'}</button>
      <div class="chat-edit__fold">
      <span class="chat-edit__g">${tool('erase', 'Erase', S.tool, 'Tap a piece to remove it')}</span>
      <span class="chat-edit__g">${tool('T', '<i class="chat-edit__d T"></i>T', S.tool, 'Tap the map to place a T player')}${tool('CT', '<i class="chat-edit__d CT"></i>CT', S.tool, 'Tap the map to place a CT player')}${who}</span>
      <span class="chat-edit__g">${KINDS.map((x) => tool(x, KIND_WORDS[x], S.tool, `Tap the map to place ${x === 'he' ? 'an HE' : `a ${x}`}`)).join('')}</span>
      ${steps}${piecesHtml(S, k)}${picker}
      <span class="chat-edit__g chat-edit__end"><button type="button" class="pill chat-edit__t" data-edit="undo"${S.undo && S.undo.length ? '' : ' disabled'}>Undo</button>
      <button type="button" class="pill chat-edit__t" data-edit="close" title="Put the map away">Close</button></span>
      </div>
      <button type="button" class="pill pill--flame chat-edit__t chat-edit__ask" data-edit="ask">Ask about this</button>
    </div>`;
}

// the pieces of step k as the server laid them out (`built.edit`: each a pin with its region), each named as on the
// map: what the side column lists at a desk
function piecesHtml(S, k) {
  const f = S.built && S.built.edit && S.built.edit.frames[k], L = S.built && S.built.layout && S.built.layout[k];
  if (!f || !L) return '';
  const where = (at) => { const r = typeof at === 'string' ? at.split('@')[0] : ''; return r && !/^r\d+\|/.test(r) ? r : ''; };
  const name = new Map((L.tokens || []).map((t) => [t.id, t.name]));
  const rows = [...(f.tokens || []).map((t) => `<li><i class="chat-edit__d ${t.side === 'CT' ? 'CT' : 'T'}"></i><span>${esc(name.get(t.id) || t.id)}</span><span>${esc(where(t.at))}</span></li>`),
    ...(f.utility || []).map((u) => `<li><i class="chat-edit__d chat-edit__d--u"></i><span>${esc(KIND_WORDS[u.kind] || u.kind)}</span><span>${esc(where(u.at))}</span></li>`)];
  return `<div class="chat-edit__pieces"><span class="chat-edit__k">On the map${frames(S.spec).length > 1 ? ` in step ${k + 1}` : ''}</span>${rows.length ? `<ul>${rows.join('')}</ul>` : '<p>Nothing yet. Pick a player or a grenade and tap the map.</p>'}</div>`;
}

const HINTS = { move: 'Drag a piece to move it.', route: 'Drag a player to where he walks next.', erase: 'Tap a piece to remove it.',
  T: 'Tap the map to place a T player.', CT: 'Tap the map to place a CT player.', smoke: 'Tap the map to place a smoke.',
  molotov: 'Tap the map to place a molotov.', flash: 'Tap the map to place a flash.', he: 'Tap the map to place an HE.' };

// ── the editor ───────────────────────────────────────────────────────────────

export function makeEditor(root, { api, team, replay, state: S, map = '', mapName = (m) => m, onChange = () => {}, onAsk = () => {}, onClose = () => {} }) {
  root.classList.add('chat-edit');
  root.innerHTML = `<div class="chat-edit__bar"></div><div class="chat-edit__stage"><div class="chat-board__replay">${loadingHtml('Drawing the map', { block: true })}</div><i class="chat-edit__ghost" hidden></i></div><p class="chat-edit__note" role="status"></p>`;
  const bar = root.querySelector('.chat-edit__bar'), stage = root.querySelector('.chat-edit__stage'), ghost = root.querySelector('.chat-edit__ghost');
  const note = root.querySelector('.chat-edit__note');
  const url = `/teams/${encodeURIComponent(team)}/chat/board`;
  let kit = null, handle = null, busy = false, dead = false, watch = 0;
  S.tool = S.tool || 'move'; S.k = S.k || 0; S.undo = S.undo || []; S.more = false;
  const rv = () => handle && handle.reviewer && handle.reviewer();
  const layout = () => (S.built && S.built.layout) || [];
  const say = (text, bad = false) => { note.textContent = text || HINTS[S.tool] || ''; note.classList.toggle('is-bad', !!bad); };
  const draw = () => { bar.innerHTML = barHtml(S, kit, mapName); root.dataset.tool = S.tool; };

  // the board's round in the inline map, held at the step being edited (or played from `from` to it: a new route)
  async function show(from = null) {
    if (!S.built || dead) return;
    const opts = { mode: 'round', j: 0, ...S.built.replay, chrome: 'map', team, paused: true, ...(S.title && !S.built.caption ? { title: S.title } : {}) };
    if (!handle) { const slot = root.querySelector('.chat-board__replay'); slot.replaceChildren(); handle = replay.mount(slot, {}); }
    await handle.open(opts);
    const r = rv(), L = layout();
    if (!r || dead || !L.length) return;
    S.k = Math.min(S.k, L.length - 1);
    cancelAnimationFrame(watch);
    if (from != null && L[from]) {
      r.seek(L[from].t); r.play();
      const until = () => { if (dead || !r.state().playing) return; if (r.state().t >= L[S.k].t) { r.pause(); r.seek(L[S.k].t); } else watch = requestAnimationFrame(until); };
      watch = requestAnimationFrame(until);
    } else r.seek(L[S.k].t);
  }
  // the spec sent to the server: what comes back (written out, laid out, a round) is the board from now on
  async function apply(next, { k = S.k, from = null, moment = S.moment, title = S.title } = {}) {
    if (busy) return;
    busy = true; root.classList.add('is-busy');
    const at = moment && hasRefs(next) ? moment : null;
    try {
      const res = await api.post(url, { board: next, ...(at ? { moment: { demo: at.demo, round: at.round, t: at.t } } : {}) });
      S.undo.push({ spec: S.spec, moment: S.moment, title: S.title, k: S.k });
      Object.assign(S, { spec: res.board.spec, built: res.board, moment: at, title: at ? title : null, k });
      draw(); say();
      await show(from);
      onChange(S);
    } catch (e) {
      if (!handle) root.querySelector('.chat-board__replay').replaceChildren();
      say((e && e.body && e.body.error) || (e && e.message) || 'The map could not be updated.', true);
    } finally { busy = false; root.classList.remove('is-busy'); }
  }
  async function loadPlay(value) {
    const [map, side, n] = value.split('|');
    if (busy) return;
    busy = true; root.classList.add('is-busy');
    try {
      const res = await api.post(url, { play: { map, side, n: +n } });
      S.undo.push({ spec: S.spec, moment: S.moment, title: S.title, k: S.k });
      Object.assign(S, { spec: res.board.spec, built: res.board, moment: res.moment, title: res.play.title, k: 0 });
      draw(); say(`${res.play.title}: where they stood in ${res.moment.label}. Move a piece and it becomes your sketch.`);
      await show();
      onChange(S);
    } catch (e) {
      say((e && e.body && e.body.error) || (e && e.message) || 'The play could not be loaded.', true);
    } finally { busy = false; root.classList.remove('is-busy'); }
  }

  bar.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b || b.disabled) return;
    if (b.dataset.edit === 'more') { S.more = !S.more; draw(); return; }
    if (S.more) { S.more = false; draw(); }            // whatever was picked in the menu, it closes
    if (b.dataset.tool) { S.tool = b.dataset.tool; draw(); say(); return; }
    if (b.dataset.step != null) { S.k = +b.dataset.step; draw(); const r = rv(); if (r && layout()[S.k]) { r.pause(); r.seek(layout()[S.k].t); } return; }
    const act = b.dataset.edit;
    if (act === 'step+') apply(addFrame(S.spec), { k: frames(S.spec).length });
    if (act === 'step-') apply(dropFrame(S.spec, S.k), { k: Math.max(0, S.k - 1) });
    if (act === 'undo' && S.undo.length && !busy) {
      const u = S.undo.pop();
      apply(u.spec, { k: u.k, moment: u.moment, title: u.title }).then(() => { S.undo.pop(); draw(); });   // undoing is no step to undo
    }
    if (act === 'ask') onAsk(S);
    if (act === 'close') onClose(S);
  });
  bar.addEventListener('change', (e) => {
    const s = e.target.closest('select');
    if (s && s.dataset.edit === 'who') { S.who = s.value; if (S.more) { S.more = false; draw(); } }
    if (s && s.dataset.edit === 'play' && s.value) { S.more = false; loadPlay(s.value); }
    if (s && s.dataset.edit === 'map' && s.value && s.value !== mapOf(S)) apply(blank(s.value), { k: 0, moment: null, title: null });
  });

  // ── the pointer on the radar: a tap places or erases, a drag moves a piece or draws a player's route ──
  const spot = (e) => { const r = rv(); return r ? r.at(e.clientX, e.clientY) : null; };
  function ghostAt(e, side) {
    const box = stage.getBoundingClientRect();
    ghost.hidden = false; ghost.dataset.side = side || '';
    ghost.style.transform = `translate(${e.clientX - box.left}px, ${e.clientY - box.top}px)`;
  }
  function down(e) {
    if (!e.target.closest || !e.target.closest('.rv-map canvas') || busy || (e.button != null && e.button > 0)) return;
    if (S.more) { S.more = false; draw(); }
    const r = rv(), L = layout()[S.k], p = spot(e);
    if (!r || !L || !p) return;
    e.preventDefault();
    if (r.state().playing || Math.abs(r.state().t - L.t) > 0.05) { cancelAnimationFrame(watch); r.pause(); r.seek(L.t); }
    const hit = hitAt(L, p, HIT_CSS_PX * p.k);
    if (S.tool === 'T' || S.tool === 'CT') { const who = S.who; S.who = ''; apply(place(S.spec, S.k, { side: S.tool, player: who || undefined }, p)); return; }
    if (KINDS.includes(S.tool)) { apply(place(S.spec, S.k, { kind: S.tool }, p)); return; }
    if (!hit) { say(S.tool === 'erase' ? 'Tap a piece of this step to remove it.' : 'Press on a piece of this step, then drag.'); return; }
    if (S.tool === 'erase') { apply(erase(S.spec, S.k, hit)); return; }
    if (S.tool === 'route' && hit.type !== 'token') { say('Only a player walks a route: drag a player.'); return; }
    const x0 = e.clientX, y0 = e.clientY;
    let dragged = false;
    const moveTo = (ev) => { if (Math.hypot(ev.clientX - x0, ev.clientY - y0) >= DRAG_CSS_PX) dragged = true; if (dragged) ghostAt(ev, hit.side); };
    const up = (ev) => {
      window.removeEventListener('pointermove', moveTo); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
      ghost.hidden = true;
      const to = spot(ev);
      if (!dragged || !to || ev.type === 'pointercancel') return;
      if (S.tool === 'route') apply(route(S.spec, S.k, hit.id, to), { k: S.k + 1, from: S.k });
      else apply(move(S.spec, S.k, hit, to));
    };
    window.addEventListener('pointermove', moveTo); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
  }
  stage.addEventListener('pointerdown', down);

  draw(); say();
  const kitted = api.get(`${url}/kit`).then((k) => { if (!dead) { kit = k; draw(); } }, () => {});
  // the board as it stands (a fresh map, an answer's board taken up, the one kept from before): built by the server.
  // A board without a map waits for the kit's maps and starts on `map` (or the first): with several maps the server
  // refuses it, and the inline map stayed empty
  const ready = S.spec.map ? Promise.resolve() : kitted.then(() => {
    const maps = (kit && kit.maps) || [];
    const pick = maps.includes(map) ? map : maps[0];
    if (pick) S.spec = { ...S.spec, map: pick };
  });
  ready.then(() => apply(S.spec)).then(() => { S.undo.pop(); draw(); });

  return { handle: () => handle, state: () => S, destroy() { dead = true; cancelAnimationFrame(watch); if (handle && handle.destroy) handle.destroy(); } };
}
