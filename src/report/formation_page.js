// The page of formation matching (inlined by formation_page.py after words.js, the replay's renderer and
// playmatch_player.js, which plays two rounds side by side). A coach reads "setups" and "example rounds"; the
// distance columns, the numbers and the average-linkage view are the analyst build's (F.analyst). The slider picks lambda; the page draws Python's types at it (formation_types:
// a medoid and every round nearer than lambda), or the average-linkage clusters at the same lambda. A type's card: the
// medoid's setup as counts on the map's areas, its core against chance, the field's badge, its members from the
// medoid out. Play: a member beside the medoid, synced at the hit (each pane from its own setup moment less F.sync s,
// so all reach their setup moments together; a mark on the seek bar) or from freeze end; Setup: the panes at their own
// setup moments, paused; Play all: every round of the type on one radar (overlay.js), its field rounds unchecked.

// paneStarts and seekMarks: sync_player.js, inlined before this file

(function () {
  'use strict';
  if (typeof document === 'undefined') return;
  const F = JSON.parse(document.getElementById('fm-data').textContent);
  const $ = id => document.getElementById(id);
  const slider = $('lam'), value = $('lam-value'), summary = $('lam-summary'), list = $('types'), note = $('fm-note');
  const duo = document.querySelector('.duo'), player = duo && (window.BRIEF_PLAYERS || []).find(p => p.setPane);
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const clock = (t, plant) => CV.moment(t, plant);
  const fmt = x => x.toFixed(2);
  let view = F.cards ? 'players' : 'types', mode = 'hit', shown = [], cur = [];      // the player cards open first

  // the round's flag: players dead before the setup (counted at their role's spot, at a lower weight), or missing
  const men = p => (p.died ? ` <span class="tag men" title="dead before they were set: counted where his role stood, at a lower weight">${p.died} dead before ${F.dead_before}</span>` : '') +
    (p.n < F.size ? ` <span class="tag men" title="players missing from the round">${p.n}-man</span>` : '');
  const ending = p => `${p.rp ? `planted ${p.rp}` : 'no plant'}${p.won === true ? ', won' : p.won === false ? ', lost' : ''}`;
  const tally = (ids, f) => {
    const c = new Map();
    ids.forEach(i => { const k = f(F.plays[i]); c.set(k, (c.get(k) || 0) + 1); });
    return [...c].sort((a, b) => b[1] - a[1] || String(a[0]).localeCompare(String(b[0]))).map(([k, n]) => `${k} ${n}`).join(', ');
  };

  // the medoid's setup as counts on the map: a disc per area with players, its count inside
  function minimap(counts) {
    const pts = F.areas.map((a, i) => [a, counts[i]]).filter(([, n]) => n > 0);
    const xs = pts.map(([a]) => a.px[0]), ys = pts.map(([a]) => a.px[1]);
    const pad = 150, x0 = Math.max(0, Math.min(...xs) - pad), y0 = Math.max(0, Math.min(...ys) - pad);
    const w = Math.min(F.rpx, Math.max(380, Math.max(...xs) - x0 + pad, Math.max(...ys) - y0 + pad));
    const dots = pts.map(([a, n]) => `<g class="ar"><circle cx="${a.px[0]}" cy="${a.px[1]}" r="${22 + 8 * n}"></circle>` +
      `<text x="${a.px[0]}" y="${a.px[1]}" dy="0.35em">${n}</text><text class="an" x="${a.px[0]}" y="${a.px[1] + 34 + 8 * n}">` +
      `${esc(a.name)}</text></g>`).join('');
    return `<svg class="fmap" viewBox="${x0} ${y0} ${w} ${w}" role="img" aria-label="The example round's setup on the map">` +
      `<use href="#radar"></use>${dots}</svg>`;
  }

  // a setup's card: its example round's setup on the map and in words (told apart by its example round when two
  // setups read the same), how many rounds against what chance alone gives, the verdict against the other teams
  function card(t, n, linkage, twin) {
    const ids = t.members.map(([i]) => i), m = t.medoid, mp = F.plays[m];
    const d = F.dist, an = F.analyst;
    const fr = t.field_rate == null ? 'no rounds' : `${Math.round(t.field_rate * 100)}% (${t.field_hits} of ${t.field_rounds})`;
    const badge = t.label ? `<span class="badge b-${CV.verdictClass(t.label)}" title="${esc(`${F.team} ${Math.round(t.team_rate * 100)}% of its rounds, other teams ${fr}. ${CV.rule}`)}">${esc(CV.verdict(t.label))}</span>` : '';
    const exp = t.expected != null ? +t.expected : null, few = exp != null && exp >= ids.length;
    const core = linkage || exp == null ? '' : `<span class="${few ? 'weak' : 'faint'}" title="five of the team's players taken from five different rounds put about ${exp.toFixed(0)} rounds this close: habits without a call">` +
      `chance alone gives about ${exp.toFixed(0)}${few ? ': not a pattern' : ''}</span>`;
    const rows = t.members.map(([i, x], k) => {
      const p = F.plays[i];
      const btn = k ? `<button type="button" class="lr" data-a="${m}" data-b="${i}">Play</button><button type="button" class="lr" data-a="${m}" data-b="${i}" data-setup="1">Setup</button>` :
        `<span class="tag">example round</span><button type="button" class="lr" data-a="${m}" data-b="${m}" data-setup="1">Setup</button>`;
      const dist = an ? `<td class="num">${k ? fmt(x) : ''}</td><td class="num faint">${k ? fmt(d.setup[m][i]) : ''}</td>` +
        `<td class="num faint">${k ? fmt(d.seq[m][i]) : ''}</td>${d.route ? `<td class="num faint">${k ? fmt(d.route[m][i]) : ''}</td>` : ''}` : '';
      return `<tr class="${k ? '' : 'med'}">${dist}` +
        `<td>${esc(p.label)}</td><td>${esc(p.sp)}${men(p)}</td>` +
        `<td class="faint" title="${esc(p.rule)}">${clock(p.st, p.pt)}</td><td class="faint">${esc(p.buy)}</td><td class="dim">${esc(ending(p))}</td><td class="bt">${btn}</td></tr>`;
    }).join('');
    const field = (t.examples || []).map(([f, x]) => {
      const key = F.field_keys[f], p = F.fr[key];
      return p ? `<span class="chip fld">${esc(p.label)}${an ? ` <span class="dc">${fmt(x)}</span>` : ''} <span class="faint">${esc(p.sw)}</span>` +
        `<button type="button" class="lr" data-a="${m}" data-f="${esc(key)}">Play</button></span>` : '';
    }).join('');
    const short = ids.filter(i => F.plays[i].died || F.plays[i].n < F.size).length;
    const all = window.OVERLAY ? `<button type="button" class="lr all" data-ov="${n - 1}" title="Every round of the ${linkage ? 'cluster' : 'setup'} on one radar, both sides, the whole round">Play all</button>` : '';
    const name = twin ? `${mp.sw} (like ${mp.label})` : mp.sw;
    return `<li class="grp ft"><div class="ft-hero"><div class="ft-map">${minimap(mp.setup)}</div><div class="ft-main">` +
      `<div class="ft-l1">${an ? `<span class="k num">${n}</span>` : ''}<h3 class="ft-name">${esc(name)}</h3>${badge}${all}</div>` +
      `<div class="ft-big"><b class="num">${ids.length}</b><span class="dim">rounds</span>${core}` +
      `${short ? `<span class="faint" title="rounds with a player dead before the setup (or missing)">${short} with deaths</span>` : ''}</div>` +
      `<div class="chips ft-end">${endChips(ids)}<span class="ft-buys faint" title="Buys">${esc(tally(ids, p => p.buy))}</span></div>` +
      `<p class="ft-seq faint" title="The example round: the moment they are set and the places they held on the way">Example round ${esc(mp.label)}, set at ${clock(mp.st, mp.pt)}: ${esc(mp.seq.join(' > '))}</p>` +
      (field ? `<div class="field"><span class="faint" title="Other teams' rounds this alike to the example round, closest first">Other teams</span><div class="chips">${field}</div></div>` : '') +
      `</div></div><div class="tablewrap"><table class="mem"><thead><tr>${an ? `<th title="combined distance to the example round">d</th><th title="setup distance">set</th><th title="sequence distance">seq</th>${d.route ? '<th title="route distance">rte</th>' : ''}` : ''}<th>round</th><th>setup</th>` +
      `<th title="the moment they are set">set at</th><th>buy</th><th title="how the round ended">end</th><th></th></tr></thead><tbody>${rows}</tbody></table></div></li>`;
  }
  // how the type's rounds end: a chip per plant site (none: no plant), its rounds won and lost
  function endChips(ids) {
    const c = new Map();
    ids.forEach(i => {
      const p = F.plays[i], k = p.rp || 'none', e = c.get(k) || c.set(k, { n: 0, w: 0, l: 0 }).get(k);
      e.n += 1; e.w += p.won === true; e.l += p.won === false;
    });
    return [...c].sort((a, b) => b[1].n - a[1].n).map(([k, e]) => `<span class="ec" title="${k === 'none' ? 'no plant' : `planted ${esc(k)}`}: ` +
      `${e.n} rounds, ${e.w} won, ${e.l} lost"><b>${esc(k)}</b><span class="num">${e.n}</span><span class="wl num"><i class="w">${e.w}W</i><i class="l">${e.l}L</i></span></span>`).join('');
  }

  function draw() {
    if (view === 'players' && window.FORMATION_PLAYERS) {
      const rest = F.players ? window.FORMATION_PLAYERS.html(F) : '';
      list.innerHTML = F.cards && window.CT_CARDS ? window.CT_CARDS.html(F, F.analyst ? rest : '') : rest;
      if ($('fm-verdict')) $('fm-verdict').textContent = '';
      $('n-types').textContent = F.types[+slider.value].length;
      if ($('n-linkage')) $('n-linkage').textContent = F.linkage[+slider.value].length;
      return;
    }
    const k = +slider.value, lam = F.lambdas[k];
    const types = view === 'types' ? F.types[k] : F.linkage[k];
    value.textContent = lam.toFixed(2);
    const cover = types.filter(t => t.members.length >= 3).reduce((s, t) => s + t.members.length, 0);
    summary.textContent = `${types.length} ${view === 'types' ? 'setups' : 'clusters'} of 2 or more; ${cover} of ${F.plays.length} rounds in one of 3 or more` +
      (Math.abs(lam - F.lambda0) < 1e-9 ? ' (the default)' : '');
    $('n-types').textContent = F.types[k].length;
    if ($('n-linkage')) $('n-linkage').textContent = F.linkage[k].length;
    cur = types;
    const seen = new Map();
    types.forEach(t => { const w = F.plays[t.medoid].sw; seen.set(w, (seen.get(w) || 0) + 1); });
    list.innerHTML = types.length ? types.map((t, n) => card(t, n + 1, view !== 'types', seen.get(F.plays[t.medoid].sw) > 1)).join('') : '<li class="empty faint">No two rounds this close.</li>';
    verdictLine(types);
  }
  // the page's one honest line over its setups: whether any is the team's own against the other teams
  function verdictLine(types) {
    const el = $('fm-verdict');
    if (!el || view === 'players') return;
    const own = types.filter(t => CV.verdictClass(t.label) === 'own').length;
    el.textContent = !types.length ? '' : own ? `${own} setup${own === 1 ? ' is' : 's are'} ${CV.verdict(2)} at this setting; every other one is also played by the other teams or can't be told apart from them yet.`
      : `No setup here is ${CV.verdict(2)}: every one is also played by the other teams, or can't be told apart from them yet.`;
  }

  // the setup moment on the seek bar: where each pane reaches its own (one mark when synced at the hit)
  function marks() {
    if (player) seekMarks(duo, player, shown.map((p, n) => ({ t: p.st - player.occ()[n].start, title: 'setup moment' })));
  }

  // two rows (plays) into the panes; `setup`: paused at the setup moments
  function play(rows, setup, quiet) {
    if (!player) return;
    if (rows.some(p => !player.has(p.key))) { note.textContent = 'This round is not on the page.'; return; }
    note.textContent = '';
    shown = rows;
    const s = paneStarts(rows, setup ? 'hit' : mode, F.sync, F.lead);
    player.zero = (setup ? 'hit' : mode) === 'hit' ? `the moment ${F.moment}` : 'the round starts';
    player.setPanes(s.occ, s.lead);
    if (setup) { player.pause(); player.t = 0; player.paint(); }
    if (quiet) { player.pause(); player.t = player.lo; player.started = false; player.paint(); }
    marks();
    if (!quiet) duo.scrollIntoView({ block: 'nearest' });
  }

  // every round of type t (and the field rounds it lists, hidden at first) on one radar (overlay.js)
  function overlay(t, n) {
    const m = t.medoid, mp = F.plays[m];
    const row = (p, d, med) => ({ key: p.key, label: p.label, st: p.st, buy: p.buy, end: p.rp || 'none', d, medoid: med });
    const field = (t.examples || []).map(([f, x]) => [F.field_keys[f], x]).filter(([k]) => F.fr[k]).map(([k, x]) => row(F.fr[k], x, false));
    window.OVERLAY.open({ title: `${view === 'types' ? 'Setup' : 'Cluster'}: ${mp.sw}`, areas: F.areas,
      groups: [{ name: `Its ${t.members.length} rounds`, rows: t.members.map(([i, x]) => row(F.plays[i], x, i === m)) },
        { name: 'Other teams\' rounds this alike', field: true, rows: field }] });
  }

  list.addEventListener('click', e => {
    if (window.CT_CARDS && window.CT_CARDS.click(F, e)) return;                        // the player cards' overlay
    if (window.FORMATION_PLAYERS && window.FORMATION_PLAYERS.click(F, e)) return;      // the Players view's overlay
    const o = e.target.closest('button[data-ov]');
    if (o) { overlay(cur[+o.dataset.ov], +o.dataset.ov); return; }
    const btn = e.target.closest('button.lr');
    if (!btn) return;
    if (btn.dataset.f) play([F.plays[+btn.dataset.a], F.fr[btn.dataset.f]], false);
    else play([F.plays[+btn.dataset.a], F.plays[+btn.dataset.b]], !!btn.dataset.setup);
  });
  document.querySelectorAll('[data-sync]').forEach(b => b.addEventListener('click', () => {
    mode = b.dataset.sync;
    document.querySelectorAll('[data-sync]').forEach(x => x.classList.toggle('on', x === b));
    if (shown.length) play(shown, false);
  }));
  window.addEventListener('resize', marks);
  window.FORMATION_PAGE = { play: (ids, setup) => play(ids.map(i => F.plays[i]), !!setup), shown: () => shown,
    overlay: k => overlay(cur[k], k) };   // the headless check
  document.querySelectorAll('[data-view]').forEach(b => b.addEventListener('click', () => {
    view = b.dataset.view;
    document.querySelectorAll('[data-view]').forEach(x => x.classList.toggle('on', x === b));
    draw();
  }));
  slider.max = F.lambdas.length - 1;
  slider.value = Math.max(0, F.lambdas.findIndex(x => Math.abs(x - F.lambda0) < 1e-9));
  slider.addEventListener('input', draw);
  draw();
  // the player opens on the default lambda's first type, its medoid and nearest member, synced at the hit, paused
  const t0 = F.types[+slider.value][0];
  if (player && t0 && t0.members.length > 1) play(t0.members.slice(0, 2).map(([i]) => F.plays[i]), false, true);
})();
