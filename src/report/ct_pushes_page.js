// The CT pushes section of the CT pushes page (inlined by ct_pushes_page.py after the indicators page's script, whose
// round reviewer and round labels it uses, and after regions_layer.js): the push tree against the other teams (each
// node's rounds with a push there, the verdict; a row filters the list below), then every push, filterable by area,
// region, kind and spot; Play opens the list in the reviewer from just before the push, its span shaded on the seek
// bar, the founder's round label asked there ("Did the sign really happen?": the push).
(function () {
  'use strict';
  if (typeof document === 'undefined') return;
  const P = JSON.parse(document.getElementById('cp-data').textContent);
  const D = JSON.parse(document.getElementById('in-data').textContent);
  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const when = t => CV.moment(t);                                     // words.js: "1:42 left (13 s in)"
  const pct = (k, n) => (n ? `${Math.round(k / n * 100)}%` : '');
  const SPOT = { take: 'early take', off: 'off a held spot', both: 'both' };
  const rd = i => D.rounds[i];
  const side = r => P.regions[r] || 'contested';
  const place = (area, region) => `${esc(region)}${area !== region ? ` <span class="faint">${esc(area)}</span>` : ''}` +
    ` <span class="cp-side s-${side(region)}" title="the region editor's side">${side(region) === 'contested' ? 'contested' : side(region)}</span>`;
  const line = p => `${rd(p.i).label} ${when(p.t0)}: ${p.players.join(', ')} from ${p.from_region} into ${p.to_region} ` +
    `(${p.to}), ${p.kind}, ${p.outcome}${p.retreated ? ', retreated' : ''}`;
  const S = { filter: '' };

  // the filter: every push, a node of the tree (area, then its regions), solo / group, early takes / off a held spot
  const areas = [...new Set(P.pushes.map(p => p.to))].sort();
  $('cp-filter').innerHTML = '<option value="">Every push</option>' + areas.map(a => {
    const regs = [...new Set(P.pushes.filter(p => p.to === a).map(p => p.to_region))].sort();
    return `<option value="a|${esc(a)}">Into the ${esc(a)} area</option>` + regs.map(r => `<option value="r|${esc(r)}">&nbsp;&nbsp;into ${esc(r)}</option>`).join('');
  }).join('') + '<option value="k|solo">Solo</option><option value="k|group">Group</option>' +
    '<option value="s|take">Early takes</option><option value="s|off">Pushes off a held spot</option>';
  const keep = p => {
    const [k, v] = S.filter.split('|');
    return !S.filter || (k === 'a' ? p.to === v : k === 'r' ? p.to_region === v : k === 'k' ? p.kind === v : p.sk === v || p.sk === 'both');
  };
  let shown = [];
  function pushes() {
    shown = P.pushes.filter(keep);
    $('cp-rows').innerHTML = shown.length ? shown.map((p, j) => `<tr><td>${esc(rd(p.i).label)}</td><td class="num">${when(p.t0)}</td>` +
      `<td>${esc(p.players.join(', '))}</td><td>${place(p.from, p.from_region)}</td><td><b>${place(p.to, p.to_region)}</b></td>` +
      `<td>${p.kind}</td><td>${esc(SPOT[p.sk] || '')}</td><td>${esc(p.outcome)}</td><td>${p.retreated ? 'yes' : 'no'}</td>` +
      `<td class="num">${CV.metres(p.depth)}</td><td class="bt"><button type="button" class="lr" data-cp="${j}">Play</button></td></tr>`).join('')
      : '<tr><td colspan="11" class="faint">No push here.</td></tr>';
    $('cp-shown').textContent = `${shown.length} pushes in ${new Set(shown.map(p => p.i)).size} rounds`;
  }
  // the tree against the other teams: any push, then each area with its regions under it
  function versus() {
    $('cp-vs').innerHTML = P.versus.map(w => {
      const d = w.path.length - 1, f = d === 1 ? `a|${w.path[1]}` : d === 2 ? `r|${w.path[2]}` : '';
      return `<tr class="d${d}${S.filter === f ? ' on' : ''}"><td class="pw">${esc(w.words.charAt(0).toUpperCase() + w.words.slice(1))}</td>` +
        `<td class="num">${w.k} of ${w.n} <span class="faint">${pct(w.k, w.n)}</span></td>` +
        `<td class="num">${w.fk} of ${w.fn} <span class="faint">${pct(w.fk, w.fn)}</span></td><td class="dim">${esc(w.verdict)}</td>` +
        `<td class="bt">${w.k ? `<button type="button" class="lr" data-cpf="${esc(f)}">Show</button>` : ''}</td></tr>`;
    }).join('');
  }
  function draw() { pushes(); versus(); }
  $('cp-filter').addEventListener('input', () => { S.filter = $('cp-filter').value; draw(); });
  $('cpush').addEventListener('click', e => {
    const f = e.target.closest('[data-cpf]'), b = e.target.closest('button[data-cp]');
    if (f) { S.filter = f.dataset.cpf; $('cp-filter').value = S.filter; draw(); return; }
    if (!b || !window.REVIEW) return;
    const j = +b.dataset.cp, p = shown[j];
    const rows = shown.map(q => ({ key: rd(q.i).key, label: rd(q.i).label, st: q.t0, buy: rd(q.i).buy, end: rd(q.i).plant || 'none',
      won: rd(q.i).won, x: null, obs: [], subj: q.players, span: [q.t0, q.t1], spanLabel: line(q), op: q.t0, hl: q.hl || [],
      places: [q.from_region, q.to_region] }));
    // the round label in the reviewer asks of this push: one key per push (its region and start)
    const ctx = { kind: 'round', side: 'CT', level: 'pushes', level_label: 'The pushes found', play: line(p),
      play_raw: `${p.to_region} @ ${p.t0}`, sign: 'the push', sentence: line(p), numbers: {} };
    window.REVIEW.open({ sign: 'the push', sentence: line(p), tab: 0, j, ctx, lists: [{ name: 'Pushes', rows }] });
    const rv = document.getElementById('rv');
    if (rv && innerWidth <= 900) rv.scrollIntoView({ block: 'nearest' });
  });
  draw();
  window.CT_PUSHES = { pushes: () => shown.length, filter: v => { S.filter = v; $('cp-filter').value = v; draw(); },
    play: j => document.querySelector(`button[data-cp="${j}"]`).click() };      // the headless check
})();
