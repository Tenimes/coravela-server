// The coach's comments on the Indicators tabs, as on the HTML pages (src/report/indicators_comments.js, the same
// entries and file format, so a comments_<side>.json moves between them): on each sign and play a verdict (Agree /
// Disagree / Unsure / Interesting), the coach's verdict on a sign (Strong / Maybe / Weak / Wrong: it replaces the badge
// shown), a note and a better wording; per round under the replay "Did the sign really happen?" and "Is the play
// right?". Kept in the team's workspace (src/app/api/indicators.py, comments routes), saved on every change; Download
// writes the JSON or a text version, Load merges a file back (the newer entry winning per key).
import { esc } from './badge.js';

export const VERDICTS = ['Agree', 'Disagree', 'Unsure', 'Interesting'];
export const COACH = ['Strong', 'Maybe', 'Weak', 'Wrong'];
const SIGN_OK = [['Yes', '1'], ['No', '2'], ['Unclear', '3']], PLAY_OK = [['Yes', 'q'], ['Partly', 'w'], ['No', 'e']];

export const keyOf = info => `${info.level}|${info.sign || '-'}|${info.play_raw}`;
export const roundKey = (info, round) => `round|${keyOf(info)}|${round}`;

// the store of one view: entries by key, `save(all)` writes them (debounced by the caller)
export function commentStore(entries, save) {
  const all = Object.fromEntries((entries || []).filter(e => e && e.key).map(e => [e.key, e]));
  return {
    get: k => all[k] || null,
    set(k, entry) {
      if (!entry.verdict && !entry.coach && !entry.note && !entry.wording && !entry.sign_ok && !entry.play_ok) delete all[k];
      else all[k] = Object.assign({}, entry, { key: k, timestamp: new Date().toISOString() });
      save(Object.values(all));
    },
    entries: () => Object.values(all),
    merge(list) {
      let n = 0;
      (list || []).forEach(e => {
        if (!e || !e.key) return;
        const old = all[e.key];
        if (!old || String(e.timestamp || '') > String(old.timestamp || '')) { all[e.key] = e; n += 1; }
      });
      save(Object.values(all));
      return n;
    },
  };
}

export function commentsJson(store, build) {
  const entries = store.entries().sort((a, b) => `${a.level}|${a.play}|${a.sentence}`.localeCompare(`${b.level}|${b.play}|${b.sentence}`));
  return { build, exported: new Date().toISOString(), count: entries.length, comments: entries };
}
export function commentsMd(doc) {
  const b = doc.build || {}, lines = [`# Comments on ${b.team || 'the team'} ${b.side || ''} (${b.map || ''})`, '',
    `Built ${b.built || ''}, ${(b.demos || []).length} demos, config ${b.config_hash || ''}.`, ''];
  doc.comments.filter(e => e.kind === 'round').forEach(e => {
    lines.push(`- ${e.level_label || e.level}, ${e.play}: ${e.sentence} | ${e.round_label || e.round}${e.field ? ' (another team)' : ''}: ` +
      `sign happened ${e.sign_ok || '?'}, play right ${e.play_ok || '?'}${e.note ? `; ${e.note}` : ''}`);
  });
  doc.comments.filter(e => e.kind !== 'round').forEach(e => {
    const n = e.numbers || {};
    lines.push(`## ${e.level_label || e.level}: ${e.play}`, '', e.kind === 'play' ? '(the play itself)' : `${e.sentence}`, '');
    if (e.kind !== 'play') lines.push(`${n.badge || ''}, ${n.k} of ${n.n_X} (normally ${n.p0}), play had sign ${n.k} of ${n.n_Y}, ${n.matches} matches, warning ${n.warning}`, '');
    lines.push(`**${e.verdict || 'No verdict'}**${e.coach ? ` (coach: ${e.coach})` : ''}${e.note ? `: ${e.note}` : ''}`, '');
    if (e.wording) lines.push(`Wording: ${e.wording}`, '');
  });
  return lines.join('\n');
}

// the view's comments: `info(id)` describes a slot, `redraw()` after a coach's verdict changes a badge
export async function comments(api, path, build, { info, redraw, paint: painted }) {
  let saved = [], timer = null, failed = false;
  try { saved = ((await api.get(path)) || {}).comments || []; } catch (e) { failed = true; }
  const put = list => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      fetch(`/api${path}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ build, comments: list }) })
        .then(r => { failed = !r.ok; painted(); }).catch(() => { failed = true; painted(); });
    }, 250);
  };
  const store = commentStore(saved, put);
  let pop = null, lab = null;

  function paint(root) {
    root.querySelectorAll('[data-cm]').forEach(slot => {
      const i = info(slot.dataset.cm);
      if (!i) return;
      const e = store.get(keyOf(i));
      slot.innerHTML = `<button type="button" class="cm-b${e ? ' has' : ''}" title="${e ? esc(`${e.verdict || 'Note'}: ${e.note || ''}`) : 'Comment on this'}">` +
        `${e ? esc(e.verdict || (e.coach ? `Coach: ${e.coach}` : 'Noted')) : 'Comment'}</button>`;
    });
  }
  function count() {
    const all = store.entries(), rounds = all.filter(e => e.kind === 'round'), n = all.length - rounds.length;
    return `${n} comment${n === 1 ? '' : 's'}, ${rounds.length} round${rounds.length === 1 ? '' : 's'} labelled${failed ? ' (not saved: the app is not reachable)' : ''}`;
  }
  const close = () => { if (pop) { pop.remove(); pop = null; } };
  function open(slot) {
    close();
    const i = info(slot.dataset.cm), k = keyOf(i), e = store.get(k) || {};
    const radio = (name, v, on) => `<label class="ch"><input type="radio" name="${name}" value="${v}"${on ? ' checked' : ''}><span>${v || 'none'}</span></label>`;
    pop = Object.assign(document.createElement('div'), { className: 'cm-pop' });
    pop.setAttribute('role', 'dialog');
    pop.setAttribute('aria-label', 'Comment');
    pop.innerHTML = `<p>${esc(i.kind === 'play' ? i.play : i.sentence)}</p>` +
      `<div class="grp" role="radiogroup" aria-label="Verdict">${VERDICTS.map(v => radio('cm-v', v, e.verdict === v)).join('')}</div>` +
      (i.kind === 'play' ? '' : `<div class="grp" role="radiogroup" aria-label="Coach's verdict"><span>Coach's verdict (replaces the badge)</span>` +
        `${['', ...COACH].map(v => radio('cm-c', v, (e.coach || '') === v)).join('')}</div>`) +
      `<label>Note<textarea rows="3">${esc(e.note || '')}</textarea></label>` +
      `<label>Better wording<input type="text" value="${esc(e.wording || '')}" placeholder="${i.kind === 'play' ? 'How you would name this play' : 'How you would say this sign'}"></label>` +
      '<div class="acts"><button type="button" class="iv-pill" data-cm-clear>Clear</button><button type="button" class="iv-pill on" data-cm-close>Done</button></div>';
    const write = () => {
      const v = pop.querySelector('input[name="cm-v"]:checked'), c = pop.querySelector('input[name="cm-c"]:checked');
      const was = (store.get(k) || {}).coach || '', coach = c ? c.value : '';
      store.set(k, Object.assign({}, i, { verdict: v ? v.value : '', coach, note: pop.querySelector('textarea').value.trim(),
        wording: pop.querySelector('input[type="text"]').value.trim() }));
      if (coach !== was) redraw(); else painted();
    };
    pop.addEventListener('input', write);
    pop.addEventListener('change', write);
    pop.querySelector('[data-cm-clear]').addEventListener('click', () => { store.set(k, {}); close(); redraw(); });
    pop.querySelector('[data-cm-close]').addEventListener('click', close);
    document.body.appendChild(pop);
    const r = slot.getBoundingClientRect(), w = Math.min(340, innerWidth - 24);
    pop.style.width = `${w}px`;
    pop.style.left = `${Math.max(12, Math.min(r.right - w, innerWidth - w - 12)) + scrollX}px`;
    pop.style.top = `${r.bottom + 6 + scrollY}px`;
    pop.querySelector('textarea').focus();
  }
  function onClick(ev) {
    const b = ev.target.closest('[data-cm] .cm-b');
    if (b) { ev.stopPropagation(); ev.preventDefault(); open(b.closest('[data-cm]')); return true; }
    if (pop && !pop.contains(ev.target)) close();
    return false;
  }
  function download(kind) {
    const doc = commentsJson(store, build), side = (build && build.side) || 'side';
    const blob = kind === 'md' ? new Blob([commentsMd(doc)], { type: 'text/markdown' }) : new Blob([JSON.stringify(doc, null, 1)], { type: 'application/json' });
    const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: `comments_${side}.${kind}` });
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 0);
  }
  async function load(file) {
    let doc = null;
    try { doc = JSON.parse(await file.text()); } catch (e) { doc = null; }
    const n = doc && Array.isArray(doc.comments) ? store.merge(doc.comments) : -1;
    redraw();
    return n < 0 ? 'That file is not a comments file.' : `${n} comment${n === 1 ? '' : 's'} loaded.`;
  }
  const tools = '<button type="button" class="iv-pill" data-cm-dl="json">Download</button><button type="button" class="iv-pill" data-cm-dl="md">As text</button>' +
    '<label class="iv-pill">Load<input type="file" data-cm-file accept="application/json,.json" hidden></label>';

  // the round being labelled under the replay: {box, ctx (the sign's info), round {key, label, x}}
  function label(box, ctx, round) {
    if (!box) return;
    if (!ctx || !round) { box.hidden = true; lab = null; return; }
    lab = { box, ctx, round, k: roundKey(ctx, round.key) };
    const e = store.get(lab.k) || {}, done = store.entries().filter(x => x.kind === 'round' && x.key.startsWith(`round|${keyOf(ctx)}|`)).length;
    const pick = (field, opts) => opts.map(([v, key]) => `<button type="button" class="iv-pill${e[field] === v ? ' on' : ''}" data-lab="${field}" data-v="${v}" title="key ${key.toUpperCase()}">${v}</button>`).join('');
    box.innerHTML = `<span class="faint">${esc(round.label)}</span><div class="q"><span>Did the sign really happen?</span>${pick('sign_ok', SIGN_OK)}</div>` +
      `<div class="q"><span>Is the play right?</span>${pick('play_ok', PLAY_OK)}</div>` +
      `<input type="text" data-lab-note value="${esc(e.note || '')}" placeholder="What you see in this round" aria-label="Note on this round">` +
      `<span class="faint">${done} round${done === 1 ? '' : 's'} labelled for this sign. Keys 1 2 3, Q W E, N next round.</span>`;
    box.hidden = false;
  }
  function labelSet(field, value) {
    if (!lab) return;
    const { ctx, round, k } = lab, e = store.get(k) || {};
    const next = Object.assign({}, e, { kind: 'round', side: ctx.side, level: ctx.level, level_label: ctx.level_label, play: ctx.play,
      play_raw: ctx.play_raw, sign: ctx.sign, sentence: ctx.sentence, round: round.key, round_label: round.label, sign_t: round.x,
      field: !!ctx.field, numbers: ctx.numbers });
    next[field] = field === 'note' ? value : e[field] === value ? '' : value;
    store.set(k, next);
    if (field !== 'note') label(lab.box, ctx, round);
    painted();
  }
  // a key under the replay: true when it was a label key
  function onKey(ev) {
    if (!lab || lab.box.hidden || ev.target.closest('input, textarea, select') || ev.ctrlKey || ev.metaKey || ev.altKey) return false;
    const k = ev.key.toLowerCase(), s = SIGN_OK.find(([, key]) => key === k), p = PLAY_OK.find(([, key]) => key === k);
    if (s) labelSet('sign_ok', s[0]);
    else if (p) labelSet('play_ok', p[0]);
    else return false;
    return true;
  }
  function onLabelEvent(ev) {
    const b = ev.target.closest('[data-lab]');
    if (b && ev.type === 'click') { labelSet(b.dataset.lab, b.dataset.v); return true; }
    if (ev.type === 'input' && ev.target.matches('[data-lab-note]')) { labelSet('note', ev.target.value); return true; }
    return false;
  }
  return { store, paint, count, onClick, close, download, load, tools, label, onKey, onLabelEvent,
    coach: k => { const e = store.get(k); return (e && e.coach) || ''; },
    has: id => { const i = info(id); return !!(i && store.get(keyOf(i))); } };
}
