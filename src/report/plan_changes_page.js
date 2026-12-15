// The plan changes section of a plan changes page (inlined by plan_changes_page.py after the indicators page's
// script, whose round reviewer it uses): every plan change of the side as a row; Play opens the list in the reviewer
// at the change's moment with the change shaded on the seek bar (T: to the hit or the plant at the new site; CT: to
// the 2nd CT's arrival).
(function () {
  'use strict';
  if (typeof document === 'undefined') return;
  const P = JSON.parse(document.getElementById('pc-data').textContent);
  const D = JSON.parse(document.getElementById('in-data').textContent);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const when = t => CV.moment(t);                                   // words.js: "1:42 left (13 s in)"
  const rd = i => D.rounds[i];
  const HOW = { setup: 'stacked there', 'set up': 'set up there', hit: 'hit there', worked: 'worked there' };
  const BY = { team: '3 together', 'bomb carrier': 'the bomb carrier', hit: 'at the hit' };
  const item = c => ({ key: rd(c.i).key, label: rd(c.i).label, st: c.t, buy: rd(c.i).buy, end: rd(c.i).plant || 'none',
    won: rd(c.i).won, x: null, obs: [], subj: [], span: [c.t, Math.max(c.t, c.t1)], op: c.t, hl: c.hl || [] });
  const say = c => `${rd(c.i).label}: ${c.src} to ${c.dst} at ${when(c.t)} (${c.kind})` +
    (c.players.length ? `, ${c.players.join(', ')}` : '');
  const T = P.side === 'T';
  const row = (c, j) => {
    const mid = T ?
      `<td>${esc(c.src)}, ${esc(HOW[c.how] || c.how)} ${c.plan_t != null ? when(c.plan_t) : ''}</td><td>${esc(c.kind)}${c.losses ? `, ${c.losses} lost there` : ''}</td>` +
      `<td>${esc(BY[c.by] || c.by)}${c.players.length ? ` (${esc(c.players.join(', '))})` : ''}</td><td>${esc(c.outcome)}</td>` :
      `<td class="num">${esc(c.setup)}</td><td>${esc(c.kind)}</td><td>${esc(c.players.join(', '))}</td>` +
      `<td>${c.hit_t != null ? `${esc(c.hit_site)} at ${when(c.hit_t)}` : 'no hit'}</td>`;
    return `<tr><td>${esc(rd(c.i).label)}</td><td class="num">${when(c.t)}</td><td><b>${esc(c.src)} to ${esc(c.dst)}</b></td>${mid}` +
      `<td class="bt"><button type="button" class="lr" data-pc="${j}">Play</button></td></tr>`;
  };
  document.getElementById('pc-rows').innerHTML = P.changes.length ? P.changes.map(row).join('') :
    '<tr><td colspan="8" class="faint">No plan change found.</td></tr>';
  const rows = P.changes.map(item);
  document.getElementById('pc').addEventListener('click', e => {
    const b = e.target.closest('button[data-pc]');
    if (!b || !window.REVIEW) return;
    const j = +b.dataset.pc;
    window.REVIEW.open({ sign: 'Plan changes', sentence: say(P.changes[j]), tab: 0, j, lists: [{ name: 'Plan changes', rows }] });
    const rv = document.getElementById('rv');
    if (rv && innerWidth <= 900) rv.scrollIntoView({ block: 'nearest' });
  });
  window.PC_PAGE = { changes: () => P.changes.length,
    play: j => document.querySelector(`button[data-pc="${j}"]`).click() };   // the headless check
})();
