// The setup cross-check's page (setup_check_page.py; inlined after words.js, the replay's renderer, round_decode.js and
// review.js). One table per list (the team, the other teams): every round where method 2 and the formation disagree.
// A row's moment buttons open the reviewer at that moment (a set: its span shaded, its players ringed); Previous /
// Next step through every moment of the list in order.
(function () {
  'use strict';
  if (typeof document === 'undefined') return;
  const D = JSON.parse(document.getElementById('sc-data').textContent);
  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const note = $('in-note');
  const S = { list: 0 };
  const util = u => Object.entries(u || {}).map(([k, n]) => `${n} ${k}`).join(', ');
  const ending = r => `${r.plant ? `planted ${r.plant}` : 'no plant'}${r.won === true ? ', won' : r.won === false ? ', lost' : ''}`;

  // every moment of a list as one reviewer row, in table order
  const steps = l => D.lists[l].rows.flatMap((r, i) => r.moments.map((m, k) => ({ i, k, row: {
    key: r.key, label: `${r.label}: ${m.what}`, st: m.t, buy: r.buy, end: r.plant || 'none', won: r.won, x: m.t, obs: [],
    subj: m.subj, span: m.t1 != null ? [m.t, m.t1] : null, spanLabel: m.span, op: m.t } })));

  function tabs() {
    const seg = document.querySelector('.seg.lists');
    seg.innerHTML = D.lists.map((l, j) => `<button type="button" role="tab" data-list="${j}" class="${j === S.list ? 'on' : ''}" ` +
      `aria-selected="${j === S.list}">${esc(l.name)}<span class="num">${l.rows.length}</span></button>`).join('');
  }
  function table() {
    const rows = D.lists[S.list].rows;
    document.querySelector('table.sc').tBodies[0].innerHTML = rows.map((r, i) => `<tr><td><b>${esc(r.label)}</b>` +
      `<div class="faint">${esc(r.buy)}, ${esc(ending(r))}</div></td><td>${esc(r.formation || 'no stack')}</td>` +
      `<td>${esc(r.first || 'none')}</td><td>${esc(r.plant || 'none')}</td><td>${esc(r.plan || 'none')}</td>` +
      `<td class="xw">${esc(r.timeline)}</td><td class="xw">${esc(r.causes.join(', ') || 'none')}` +
      `${util(r.utility) ? `<div class="faint">utility there: ${esc(util(r.utility))}</div>` : ''}</td>` +
      `<td class="xw">${esc(r.watch)}</td><td class="bt">` +
      r.moments.map((m, k) => `<button type="button" class="lr" data-row="${i}" data-m="${k}" title="${esc(m.span)}">${esc(m.what)}</button>`).join('') +
      '</td></tr>').join('') || '<tr><td colspan="9" class="faint">No round disagrees.</td></tr>';
  }
  document.querySelector('.seg.lists').addEventListener('click', e => {
    const b = e.target.closest('[data-list]');
    if (!b) return;
    S.list = +b.dataset.list; tabs(); table();
  });
  document.querySelector('table.sc').addEventListener('click', e => {
    const b = e.target.closest('[data-row]');
    if (!b) return;
    if (!window.REVIEW) { note.textContent = 'This page carries no rounds to play.'; return; }
    const all = steps(S.list), i = +b.dataset.row, k = +b.dataset.m;
    const r = D.lists[S.list].rows[i];
    window.REVIEW.open({ sign: 'setup', sentence: `${r.label}: ${r.watch}`, tab: 0, paused: true,
      j: all.findIndex(s => s.i === i && s.k === k), lists: [{ name: D.lists[S.list].name, rows: all.map(s => s.row) }] });
    document.getElementById('rv').scrollIntoView({ block: 'nearest' });
  });
  tabs(); table();
})();
