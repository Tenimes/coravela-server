// The founder's comments on the indicator page (inlined by indicators_page.py before indicators_page.js). Every sign
// row, coach's hypothesis and play header carries a slot ([data-cm="<row id>"]); its button opens a small editor: a
// verdict (Agree / Disagree / Unsure / Interesting), the coach's verdict on a sign (Strong / Maybe / Weak / Wrong: it
// replaces the badge the page shows, `coach(key)`), a note and a wording suggestion. Saved on every change in
// localStorage under the side and the result's build hash (a blocked storage keeps them for the session only);
// "Download comments" writes comments_<side>.json (each entry with the row's words and numbers, the page's build), and
// .md for reading; "Load comments" merges a file back, the newer entry winning per level, play and sign. The page asks
// `keep(id)` for its "only commented" filter and calls `paint()` after each draw; it gives `info(id)` and `build()`.
// The round reviewer (review.js) asks REVIEW_LABELS.show(box, spec, row) for each round it shows: under the radar,
// for that round in the sign's context (spec.ctx), "Did the sign really happen?" Yes / No / Unclear (keys 1 2 3), "Is
// the play right?" Yes / Partly / No (Q W E), a note, N for the next round; kept in the same store as kind "round".

const CM_VERDICTS = ['Agree', 'Disagree', 'Unsure', 'Interesting'];
const CM_COACH = ['Strong', 'Maybe', 'Weak', 'Wrong'];      // the coach's verdict on a sign: replaces its badge

// the comments of one page: {key: entry}, read from and written to `storage` (localStorage or a stand-in)
function commentStore(storage, key) {
  let all = {};
  try { all = JSON.parse(storage.getItem(key) || '{}') || {}; } catch (e) { all = {}; }
  const save = () => { try { storage.setItem(key, JSON.stringify(all)); } catch (e) { /* storage blocked: memory only */ } };
  return {
    get: k => all[k] || null,
    // an entry with no verdict, note or wording is removed
    set(k, entry) {
      if (!entry.verdict && !entry.coach && !entry.note && !entry.wording && !entry.sign_ok && !entry.play_ok) delete all[k];
      else all[k] = Object.assign({}, entry, { key: k, timestamp: new Date().toISOString() });
      save();
    },
    entries: () => Object.values(all),
    count: () => Object.keys(all).length,
    // entries from a file, the newer one winning per key; returns how many were taken
    merge(list) {
      let n = 0;
      (list || []).forEach(e => {
        if (!e || !e.key) return;
        const old = all[e.key];
        if (!old || String(e.timestamp || '') > String(old.timestamp || '')) { all[e.key] = e; n += 1; }
      });
      save();
      return n;
    },
  };
}
// the file: the page's build, then every entry (sorted by level, play, sign)
function commentsJson(store, build) {
  const entries = store.entries().sort((a, b) => `${a.level}|${a.play}|${a.sentence}`.localeCompare(`${b.level}|${b.play}|${b.sentence}`));
  return { build, exported: new Date().toISOString(), count: entries.length, comments: entries };
}
function commentsMd(doc) {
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
if (typeof module !== 'undefined') module.exports = { commentStore, commentsJson, commentsMd, CM_VERDICTS, CM_COACH };

(function () {
  'use strict';
  if (typeof document === 'undefined') return;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  let store = null, only = false, pop = null;
  const page = () => window.INDICATOR_PAGE;
  function ready() {
    if (store || !page()) return store;
    const b = page().build();
    let storage = null;
    try { storage = window.localStorage; storage.getItem('x'); } catch (e) { storage = null; }
    const mem = {};
    store = commentStore(storage || { getItem: k => mem[k] || null, setItem: (k, v) => { mem[k] = v; } }, `coravela.comments.${b.side}.${b.hash}`);
    return store;
  }
  const keyOf = info => `${info.level}|${info.sign || '-'}|${info.play_raw}`;
  const roundKey = (ctx, round) => `round|${keyOf(ctx)}|${round}`;
  const isRound = e => e.kind === 'round';

  function paint() {
    if (!ready()) return;
    document.querySelectorAll('[data-cm]').forEach(slot => {
      const info = page().info(slot.dataset.cm);
      if (!info) return;
      const e = store.get(keyOf(info));
      slot.innerHTML = `<button type="button" class="cm-b${e ? ' has' : ''}" title="${e ? esc(`${e.verdict || 'Note'}: ${e.note || ''}`) : 'Comment on this'}">` +
        `${e ? esc(e.verdict || (e.coach ? `Coach: ${e.coach}` : 'Noted')) : 'Comment'}</button>`;
    });
    const count = document.getElementById('cm-count'), all = store.entries(), rounds = all.filter(isRound), n = all.length - rounds.length;
    const ok = rounds.filter(e => e.sign_ok).length, yes = rounds.filter(e => e.sign_ok === 'Yes').length;
    if (count) count.textContent = `${n} comment${n === 1 ? '' : 's'}, ${rounds.length} round${rounds.length === 1 ? '' : 's'} labelled` +
      (ok ? ` (sign happened in ${Math.round(100 * yes / ok)}%)` : '');
  }
  function tools() {
    const box = document.getElementById('cm-tools');
    if (!box) return;
    box.innerHTML = '<label class="chk"><input type="checkbox" id="cm-only">Only commented</label>' +
      '<button type="button" class="lr" id="cm-dl">Download comments</button><button type="button" class="lr" id="cm-md">Download as text</button>' +
      '<label class="lr cm-load">Load comments<input type="file" id="cm-file" accept="application/json,.json" hidden></label>';
    box.querySelector('#cm-only').addEventListener('change', e => { only = e.target.checked; page().redraw(); });
    box.querySelector('#cm-dl').addEventListener('click', () => save('json'));
    box.querySelector('#cm-md').addEventListener('click', () => save('md'));
    box.querySelector('#cm-file').addEventListener('change', e => {
      const f = e.target.files[0];
      if (!f) return;
      f.text().then(text => {
        let doc = null;
        try { doc = JSON.parse(text); } catch (err) { doc = null; }
        const n = doc && Array.isArray(doc.comments) ? ready().merge(doc.comments) : 0;
        note(doc ? `${n} comment${n === 1 ? '' : 's'} loaded.` : 'That file is not a comments file.');
        page().redraw();
      });
      e.target.value = '';
    });
  }
  function note(text) {
    const el = document.getElementById('in-note');
    if (el) el.textContent = text;
  }
  function save(kind) {
    const doc = commentsJson(ready(), page().build()), side = doc.build.side || 'side';
    const blob = kind === 'md' ? new Blob([commentsMd(doc)], { type: 'text/markdown' }) : new Blob([JSON.stringify(doc, null, 1)], { type: 'application/json' });
    const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: `comments_${side}.${kind}` });
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 0);
  }

  // the editor of one slot: saved on every change
  function close() { if (pop) { pop.remove(); pop = null; } }
  function open(slot) {
    close();
    const info = page().info(slot.dataset.cm), k = keyOf(info), e = store.get(k) || {};
    pop = Object.assign(document.createElement('div'), { className: 'cm-pop' });
    pop.setAttribute('role', 'dialog');
    pop.setAttribute('aria-label', 'Comment');
    pop.innerHTML = `<p class="faint">${esc(info.kind === 'play' ? info.play : info.sentence)}</p>` +
      `<div class="cm-v" role="radiogroup" aria-label="Verdict">${CM_VERDICTS.map(v => `<label><input type="radio" name="cm-v" value="${v}"${e.verdict === v ? ' checked' : ''}>${v}</label>`).join('')}</div>` +
      (info.kind === 'play' ? '' : `<div class="cm-v cm-coach" role="radiogroup" aria-label="Coach's verdict"><span class="faint">Coach's verdict (replaces the badge):</span>` +
        `${['', ...CM_COACH].map(v => `<label><input type="radio" name="cm-c" value="${v}"${(e.coach || '') === v ? ' checked' : ''}>${v || 'none'}</label>`).join('')}</div>`) +
      `<label class="cm-f">Note<textarea rows="3">${esc(e.note || '')}</textarea></label>` +
      `<label class="cm-f">Better wording<input type="text" value="${esc(e.wording || '')}" placeholder="${info.kind === 'play' ? 'How you would name this play' : 'How you would say this sign'}"></label>` +
      '<div class="cm-a"><button type="button" class="lr" data-cm-clear>Clear</button><button type="button" class="lr" data-cm-close>Done</button></div>';
    const write = () => {
      const v = pop.querySelector('input[name="cm-v"]:checked'), c = pop.querySelector('input[name="cm-c"]:checked');
      const was = (store.get(k) || {}).coach || '', coach = c ? c.value : '';
      store.set(k, Object.assign({}, info, { verdict: v ? v.value : '', coach, note: pop.querySelector('textarea').value.trim(),
        wording: pop.querySelector('input[type="text"]').value.trim() }));
      if (coach !== was) page().redraw(); else paint();      // a coach's verdict changes the row's badge
    };
    pop.addEventListener('input', write);
    pop.addEventListener('change', write);
    pop.querySelector('[data-cm-clear]').addEventListener('click', () => { store.set(k, {}); close(); page().redraw(); });
    pop.querySelector('[data-cm-close]').addEventListener('click', close);
    document.body.appendChild(pop);
    const r = slot.getBoundingClientRect(), w = Math.min(360, innerWidth - 24);
    pop.style.width = `${w}px`;
    pop.style.left = `${Math.max(12, Math.min(r.right - w, innerWidth - w - 12)) + scrollX}px`;
    pop.style.top = `${r.bottom + 6 + scrollY}px`;
    pop.querySelector('textarea').focus();
  }
  // a slot's click opens its editor and never reaches the row under it
  document.addEventListener('click', ev => {
    const b = ev.target.closest('[data-cm] .cm-b');
    if (b) { ev.stopPropagation(); ev.preventDefault(); open(b.closest('[data-cm]')); return; }
    if (pop && !pop.contains(ev.target)) close();
  }, true);
  document.addEventListener('keydown', ev => { if (ev.key === 'Escape') close(); });

  // ── per-round labels in the reviewer ────────────────────────────────────────────────────────────────────────
  const SIGN_OK = [['Yes', '1'], ['No', '2'], ['Unclear', '3']], PLAY_OK = [['Yes', 'q'], ['Partly', 'w'], ['No', 'e']];
  let lab = null;                                   // {box, ctx, row, k}: the round being labelled
  function labelBox() {
    const { box, ctx, row, k } = lab, e = store.get(k) || {};
    const done = store.entries().filter(x => isRound(x) && x.key.startsWith(`round|${keyOf(ctx)}|`)).length;
    const pick = (field, opts) => opts.map(([v, key]) => `<button type="button" class="lr${e[field] === v ? ' on' : ''}" data-lab="${field}" data-v="${v}" ` +
      `title="key ${key.toUpperCase()}">${v} <span class="faint">${key.toUpperCase()}</span></button>`).join('');
    box.innerHTML = `<div class="rl-q"><span>Did the sign really happen?</span>${pick('sign_ok', SIGN_OK)}</div>` +
      `<div class="rl-q"><span>Is the play right?</span>${pick('play_ok', PLAY_OK)}</div>` +
      `<label class="rl-n">Note <input type="text" value="${esc(e.note || '')}" placeholder="What you see in this round"></label>` +
      `<p class="faint rl-c">${done} round${done === 1 ? '' : 's'} labelled for this sign. Keys: 1 2 3, Q W E, N next round.</p>`;
    box.hidden = false;
  }
  function labelSet(field, value) {
    if (!lab) return;
    const { ctx, row, k } = lab, e = store.get(k) || {};
    const next = Object.assign({}, e, { kind: 'round', side: ctx.side, level: ctx.level, level_label: ctx.level_label, play: ctx.play,
      play_raw: ctx.play_raw, sign: ctx.sign, sentence: ctx.sentence, round: row.key, round_label: row.label, sign_t: row.x,
      field: !!ctx.field, numbers: ctx.numbers });
    next[field] = field === 'note' ? value : e[field] === value ? '' : value;
    store.set(k, next);
    if (field !== 'note') labelBox();
    paint();
  }
  window.REVIEW_LABELS = {
    show(box, spec, row) {
      if (!box) return;
      if (!ready() || !spec || !spec.ctx || !row) { box.hidden = true; lab = null; return; }
      lab = { box, ctx: spec.ctx, row, k: roundKey(spec.ctx, row.key) };
      labelBox();
    },
  };
  document.addEventListener('click', ev => {
    const b = ev.target.closest('.rv-label [data-lab]');
    if (b) labelSet(b.dataset.lab, b.dataset.v);
  });
  document.addEventListener('input', ev => { if (ev.target.closest('.rv-label .rl-n')) labelSet('note', ev.target.value); });
  document.addEventListener('keydown', ev => {
    if (!lab || lab.box.hidden || lab.box.closest('[hidden]') || ev.target.closest('input, textarea, select') || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    const k = ev.key.toLowerCase(), s = SIGN_OK.find(([, key]) => key === k), p = PLAY_OK.find(([, key]) => key === k);
    if (s) labelSet('sign_ok', s[0]);
    else if (p) labelSet('play_ok', p[0]);
    else if (k === 'n') { const next = document.querySelector('#rv [data-rvstep="1"]'); if (next && !next.disabled) next.click(); }
    else return;
    ev.preventDefault();
  });

  window.INDICATOR_COMMENTS = {
    paint: () => { if (!document.getElementById('cm-only')) tools(); paint(); },
    keep: id => {
      if (!only || !ready()) return true;
      const info = page().info(id);
      return !!(info && store.get(keyOf(info)));
    },
    store: () => ready(),
    // the coach's verdict set on this page for a row's key (level|sign|play), '' when none
    coach: key => { const e = ready() && store.get(key); return (e && e.coach) || ''; },
  };
})();
