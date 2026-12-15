// The scouting report (inlined by scout_report_page.py after words.js, the replay's renderer, round_decode.js,
// regions_layer.js, highlight.js and review.js). A click on a plan (the list, the hero, the bar) opens its card; the card's replay holds the page's one
// round reviewer (#rv, review.js) and its one overlay (#ov, overlay.js), moved into the open card. One round: the
// plan's rounds on a strip, grouped by match; a click on a sign lists the sign's rounds instead (with the plan, then
// with another plan), its moment marked on the seek bar and its people ringed. All at once: the overlay plays the
// list's rounds on one radar; its code and tracks are unpacked the first time it opens (gzip block, base64).
(function () {
  'use strict';
  if (typeof document === 'undefined') return;
  const $ = id => document.getElementById(id);
  const D = JSON.parse($('sr-data').textContent);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const rv = $('rv'), ov = $('ov');
  const S = { plan: null, sign: null, tab: 0, lists: [], mode: 'one' };
  // a name or a sign inside a sentence: its first letter small unless it is a name ("B stack", "CTs")
  const low = w => (/^[A-Z][A-Z0-9 -]/.test(w) ? w : w.charAt(0).toLowerCase() + w.slice(1));
  const planOf = y => D.plans.find(p => p.y === y);
  const cardOf = y => document.querySelector(`.play[data-plan="${y}"]`);

  // ── the lists the replay walks ─────────────────────────────────────────────────────────────────────────────────
  const row = (i, x, obs, subj, hl) => { const r = D.rounds[i], at = x != null && x >= 0;
    return { key: r.key, label: r.label, st: r.st, buy: r.buy, end: r.end, won: r.won, x: at ? x : null, obs: obs || [], subj: subj || [],
      hl: at ? hl || [] : [] }; };        // hl: what the sign points at in the round (highlight.js draws it)
  function planLists(p) {
    return [{ name: `Its ${p.ids.length} rounds`, ids: p.ids, rows: p.ids.map(i => row(i)) }];
  }
  function signLists(p, s) {
    const occ = new Map(s.occ.map(o => [o[0], o])), mine = new Set(p.ids);
    const at = i => { const o = occ.get(i); return row(i, o[1], o[2], o[3], o[4]); };
    const both = [...occ.keys()].filter(i => mine.has(i)), other = [...occ.keys()].filter(i => !mine.has(i));
    return [{ name: 'With the sign, this plan', ids: both, rows: both.map(at) },
      { name: 'With the sign, another plan', ids: other, rows: other.map(at) }];
  }
  function spec(j, paused) {
    const p = planOf(S.plan), s = S.sign;
    return { sign: s ? s.words : p.name, sentence: s ? s.said : `${p.name}: ${p.ids.length} rounds, each from ${rv.dataset.lead} s before ${D.word}.`,
      tab: S.tab, j, paused, lists: S.lists.map(l => ({ name: l.name, rows: l.rows })) };
  }

  // ── the strip: the list's rounds by match, the one shown ringed ──────────────────────────────────────────────────
  function strip(card) {
    const box = card.querySelector('[data-strip]'), L = S.lists[S.tab] || { rows: [] };
    const cur = window.REVIEW && window.REVIEW.state ? window.REVIEW.state() : {};
    const tabs = S.lists.length > 1 ? `<div class="strip__tabs" role="tablist">${S.lists.map((l, k) =>
      `<button type="button" role="tab" data-tab="${k}" class="${k === S.tab ? 'on' : ''}" aria-selected="${k === S.tab}">${esc(l.name)} ${l.rows.length}</button>`).join('')}</div>` : '';
    const groups = new Map();
    L.rows.forEach((r, j) => { const m = r.label.replace(/ R\d+$/, ''); (groups.get(m) || groups.set(m, []).get(m)).push([r, j]); });
    box.innerHTML = tabs + (L.rows.length ? [...groups].map(([m, rs]) => `<div class="strip__m"><span title="${esc(m)}">${esc(m)}</span><div class="strip__r">` +
      rs.map(([r, j]) => `<button type="button" data-j="${j}" class="${r.won === false ? 'lost' : ''}${cur.checked === r.key && cur.tab === S.tab ? ' on' : ''}" ` +
        `title="${esc(`${r.label}: ${r.buy || ''}, ${r.end === 'none' ? 'no plant' : `planted ${r.end}`}, ${r.won ? 'won' : 'lost'}`)}">${esc(r.label.match(/R(\d+)$/) ? r.label.match(/R(\d+)$/)[1] : j + 1)}</button>`).join('') +
      '</div></div>').join('') : '<p class="replay__key">No round in this list.</p>');
  }
  function say(card) {
    const p = planOf(S.plan), s = S.sign, L = S.lists[S.tab] || { rows: [] };
    card.querySelector('[data-say]').textContent = s ? s.said : `Every round of the ${low(p.name)}, from ${rv.dataset.lead} s before ${D.word}. Pick a sign above to watch its rounds instead.`;
    card.querySelector('[data-what]').textContent = s ? `${L.rows.length} ${L.rows.length === 1 ? 'round' : 'rounds'} ${low(L.name)}` : `all ${p.ids.length}`;
  }
  function show(j, paused) {
    const card = cardOf(S.plan);
    if (!window.REVIEW || !card) return;
    const L = S.lists[S.tab];
    if (!L || !L.rows.length) { S.tab = S.lists.findIndex(l => l.rows.length); if (S.tab < 0) S.tab = 0; }
    say(card);
    Promise.resolve(window.REVIEW.open(spec(j, paused))).then(() => strip(card));
    strip(card);
  }

  // ── the overlay: its code and tracks unpacked on first use ────────────────────────────────────────────────────
  let ovReady = null;
  function overlayReady() {
    if (ovReady) return ovReady;
    const b64 = $('sr-tracks').textContent.trim();
    if (!b64) return (ovReady = Promise.reject(new Error('no tracks')));
    const bin = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
    ovReady = new Response(new Blob([bin]).stream().pipeThrough(new DecompressionStream('gzip'))).text().then(text => {
      const data = document.createElement('script');
      data.type = 'application/json'; data.id = 'brief-tracks'; data.textContent = text;
      document.body.appendChild(data);
      const code = document.createElement('script');
      code.textContent = $('sr-ovcode').textContent;
      document.body.appendChild(code);
      if (!window.OVERLAY) throw new Error('overlay failed');
    });
    return ovReady;
  }
  function playAll() {
    const p = planOf(S.plan), L = S.lists[S.tab] || { rows: [] };
    return overlayReady().then(() => {
      const med = p.medoid;
      window.OVERLAY.open({ title: S.sign ? `${S.sign.words}: ${low(L.name)}` : `${p.name}: every round`, areas: D.areas, xword: 'the sign',
        groups: [{ name: L.name, rows: L.rows.map(r => ({ key: r.key, label: r.label, st: r.st, buy: r.buy, end: r.end, medoid: r.key === med, x: r.x })) }] });
    }).catch(() => { cardOf(S.plan).querySelector('[data-say]').textContent = 'This page carries no round tracks for the overlay.'; });
  }
  function mode(m) {
    const card = cardOf(S.plan);
    if (!card) return;
    S.mode = m;
    card.querySelectorAll('[data-mode]').forEach(b => { b.classList.toggle('on', b.dataset.mode === m); b.setAttribute('aria-selected', b.dataset.mode === m); });
    card.querySelector('.replay__body').classList.toggle('all', m === 'all');
    rv.hidden = m === 'all';
    if (m === 'all') { if (window.REVIEW) window.REVIEW.pause(); playAll(); }
    else { if (window.OVERLAY && !ov.hidden) window.OVERLAY.close(); ov.hidden = true; if (window.REVIEW) window.REVIEW.paint(); }
  }

  // ── a plan, a sign ─────────────────────────────────────────────────────────────────────────────────────────────
  function openPlan(y, scroll) {
    const p = planOf(y), card = cardOf(y);
    if (!p || !card) return;
    if (window.OVERLAY && !ov.hidden) window.OVERLAY.close();
    document.querySelectorAll('.play[data-plan]').forEach(c => { c.hidden = c !== card; });
    document.querySelectorAll('a.plan[data-open]').forEach(a => a.classList.toggle('on', +a.dataset.open === y));
    const stage = card.querySelector('[data-stage]');
    stage.appendChild(rv); stage.appendChild(ov);
    S.plan = y; S.sign = null; S.tab = 0; S.lists = planLists(p);
    card.querySelectorAll('.sign.on').forEach(el => el.classList.remove('on'));
    S.mode = 'one'; mode('one');
    show(Math.max(0, p.medoid ? p.ids.findIndex(i => D.rounds[i].key === p.medoid) : 0), true);
    if (scroll) card.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
    try { history.replaceState(null, '', `#plan-${y}`); } catch (e) { /* a file page may refuse it */ }
  }
  function openSign(el) {
    const p = planOf(S.plan), s = p && p.signs.find(x => x.id === el.dataset.sign);
    if (!s) return;
    const card = cardOf(S.plan);
    card.querySelectorAll('.sign').forEach(x => x.classList.toggle('on', x === el));
    S.sign = s; S.tab = 0; S.lists = signLists(p, s);
    if (S.mode === 'all') playAll(); else show(0, false);
    card.querySelector('.replay').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
  }

  document.addEventListener('click', e => {
    const open = e.target.closest('[data-open]');
    if (open) { e.preventDefault(); openPlan(+open.dataset.open, true); return; }
    if (e.target.closest('[data-guide]')) { e.preventDefault(); const g = $('guide'); g.open = true; g.scrollIntoView({ block: 'start' }); return; }
    const card = e.target.closest('.play[data-plan]');
    if (!card) return;
    const sign = e.target.closest('.sign[data-sign]'), m = e.target.closest('[data-mode]');
    const tab = e.target.closest('.strip [data-tab]'), pick = e.target.closest('.strip [data-j]');
    if (sign) openSign(sign);
    else if (m) mode(m.dataset.mode);
    else if (tab) { S.tab = +tab.dataset.tab; show(0, false); }
    else if (pick) { if (S.mode === 'all') mode('one'); show(+pick.dataset.j, false); }
    else if (e.target.closest('#rv')) setTimeout(() => strip(card), 0);     // Previous / Next in the reviewer
  });
  document.addEventListener('keydown', e => {
    const sign = e.target.closest && e.target.closest('.sign[data-sign]');
    if (sign && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); openSign(sign); }
  });
  // the overlay's Close button: back to one round
  if (ov) new MutationObserver(() => { if (ov.hidden && S.mode === 'all') mode('one'); }).observe(ov, { attributes: true, attributeFilter: ['hidden'] });

  const want = /^#plan-(\d+)$/.exec(location.hash);
  openPlan(want && planOf(+want[1]) ? +want[1] : D.plans[0].y, !!want);
  window.SCOUT_REPORT = { openPlan, openSign: id => { const el = document.querySelector(`.play:not([hidden]) .sign[data-sign="${CSS.escape(id)}"]`); if (el) openSign(el); },
    mode, state: () => ({ plan: S.plan, sign: S.sign && S.sign.id, tab: S.tab, mode: S.mode, rows: (S.lists[S.tab] || { rows: [] }).rows.length,
      keys: (S.lists[S.tab] || { rows: [] }).rows.map(r => r.key) }) };
})();
