// The review page's Label view (inlined by playmatch_page.py after playmatch_page.js; design doc section 4b): the
// result's label set one pair at a time, both stretches playing in sync in the two panes (each from the page's lead
// before its own start, shaded), answered Same play / Partly / Different with an optional note. The pair's S and
// sentence stay hidden until it is answered, so they cannot steer the eye. Answers are kept in this browser under the
// side and the label set's id (a reload keeps them) and export as labels.json for src/layer3_reads/playmatch/fit.py.
(function () {
  'use strict';
  if (typeof document === 'undefined') return;
  const P = JSON.parse(document.getElementById('pm-data').textContent), L = P.label;
  const view = document.getElementById('label-view');
  if (!L || !view) return;
  const $ = id => document.getElementById(id);
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const KEYS = ['same', 'partly', 'different'];      // keys 1, 2, 3
  const rows = [...$('label-rows').children], duo = document.querySelector('.duo');
  const player = duo && (window.BRIEF_PLAYERS || []).find(p => p.setPane);
  const store = `playmatch-labels:${L.side}:${L.id}`;
  const note = $('lab-note'), reveal = $('lab-reveal');
  let state = { at: 0, answers: {} };
  try { const kept = JSON.parse(localStorage.getItem(store) || 'null'); if (kept && kept.answers) state = kept; } catch (e) { /* no storage: answers live until the page closes */ }
  const save = () => { try { localStorage.setItem(store, JSON.stringify(state)); } catch (e) { /* as above */ } };
  const done = () => L.pairs.filter(q => state.answers[q.pair] && state.answers[q.pair].label).length;

  function show(k, play) {
    state.at = Math.max(0, Math.min(L.pairs.length - 1, k));
    save();
    const q = L.pairs[state.at], ans = state.answers[q.pair] || {};
    $('lab-progress').textContent = `${done()} / ${L.pairs.length}`;
    $('n-label').textContent = `${done()} / ${L.pairs.length}`;
    $('lab-pos').textContent = `pair ${state.at + 1} of ${L.pairs.length}`;
    $('lab-pair').innerHTML = '<span class="tag">opening</span>' +
      `<span><b class="ab">A</b>${esc(q.la)} <span class="faint">left pane</span></span><span><b class="ab">B</b>${esc(q.lb)} <span class="faint">right pane</span></span>`;
    view.querySelectorAll('[data-answer]').forEach(b => b.classList.toggle('on', b.dataset.answer === ans.label));
    note.value = ans.note || '';
    reveal.hidden = !ans.label;
    reveal.innerHTML = ans.label ? `<span class="num">S ${q.S.toFixed(2)}</span> <b>${esc(q.stretch)}</b> · ${esc(q.text)}` : '';
    if (play !== false) replay();
  }
  function replay() {
    const q = L.pairs[state.at];
    if (!player) return;
    rows[state.at].click();                  // playmatch_player.js loads a [data-pair] row and plays it from the lead
    window.PLAYMATCH.shade([q.a, q.b]);
  }
  function answer(label) {
    const q = L.pairs[state.at];
    state.answers[q.pair] = { label, note: note.value.trim() };
    show(state.at, false);
  }
  function exported() {
    return L.pairs.filter(q => state.answers[q.pair] && state.answers[q.pair].label).map(q => ({
      pair: q.pair, a: q.a, b: q.b, S: q.S, shift: q.shift, label: state.answers[q.pair].label,
      note: state.answers[q.pair].note || '', phase: q.phase, side: L.side, set: L.id }));
  }
  const say = text => { $('lab-msg').textContent = text; setTimeout(() => { $('lab-msg').textContent = ''; }, 2000); };

  view.querySelectorAll('[data-answer]').forEach(b => { b.onclick = () => answer(b.dataset.answer); });
  note.oninput = () => {
    const q = L.pairs[state.at], ans = state.answers[q.pair];
    if (ans) { ans.note = note.value.trim(); save(); } else state.answers[q.pair] = { label: null, note: note.value.trim() };
  };
  $('lab-prev').onclick = () => show(state.at - 1);
  $('lab-next').onclick = () => show(state.at + 1);
  $('lab-open').onclick = () => {
    const k = L.pairs.findIndex((q, i) => i > state.at && !(state.answers[q.pair] || {}).label);
    const any = k >= 0 ? k : L.pairs.findIndex(q => !(state.answers[q.pair] || {}).label);
    if (any >= 0) show(any); else say('Every pair is answered.');
  };
  $('lab-replay').onclick = replay;
  $('lab-copy').onclick = () => window.PLAYMATCH.copyText(JSON.stringify(exported(), null, 1),
    () => say(`Copied ${done()} labels.`), 'The labels');
  $('lab-download').onclick = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(exported(), null, 1)], { type: 'application/json' }));
    const a = Object.assign(document.createElement('a'), { href: url, download: `labels_${L.side}.json` });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    say(`Downloaded ${done()} labels.`);
  };
  document.addEventListener('keydown', e => {
    if (view.hidden || e.ctrlKey || e.metaKey || e.altKey || e.target.closest('input, textarea, select')) return;
    const k = { 1: 0, 2: 1, 3: 2 }[e.key];
    if (k != null) answer(KEYS[k]);
    else if (e.key === 'ArrowRight') show(state.at + 1);
    else if (e.key === 'ArrowLeft') show(state.at - 1);
    else if (e.key === 'r' || e.key === 'R') replay();
    else if (e.key === ' ' && player) { if (player.playing) player.pause(); else player.play(); }
    else return;
    e.preventDefault();
  });
  document.querySelector('[data-tab="label"]').addEventListener('click', () => show(state.at));
  $('n-label').textContent = `${done()} / ${L.pairs.length}`;
  window.PLAYMATCH_LABEL = { state: () => state, exported };   // the headless check reads them
})();
