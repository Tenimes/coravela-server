// The player cards (src/report/ct_cards.py; the data from src/layer3_reads/players/ct_cards.py and t_cards.py): the
// formation pages' Players view opens with one card per player, grouped by role (B, Mid, A). A card: his main spot as
// a big share with the rounds behind it, his holds on a mini-map (amber: his main area; his teammates' spots in his
// rounds as small grey dots, the crop his own), one dot per match on a 0-100% strip (the share of
// that match's rounds at his main area; hollow: too few rounds to read), his spots with their regions and share of his
// opening time, the splits by lineup and buy, his pushes (taking the spot vs pushing off it) against the field's CTs
// holding the same area (each comparison with its verdict, words.js: the team's own / every team does it / can't tell
// yet: ct_cards.versus), his
// first duels by area; on T, instead of the pushes, his roles in the attempts (entry, lurk) and his routes to his
// spots. "His rounds" (or a spot's row) puts those rounds on the overlay (overlay.js), him in colour, his teammates as
// grey dots, each round's hold start marked on the seek bar; no opening rings (calm).
// formation_page.js asks CT_CARDS.html(F, rest) for the view (rest: the setup-moment cards, folded; the analyst's
// build only) and gives it the
// list's clicks first (click(F, e)).

(function () {
  'use strict';
  if (typeof document === 'undefined') return;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const pct = x => (x == null ? '-' : `${Math.round(x * 100)}%`);
  const ROLE = { B: 'B side', Mid: 'Mid', A: 'A side' };
  const MAX_SPOTS = 4, MAX_DUELS = 3, MAP_PAD = 60, MAP_MIN = 300;     // radar pixels (the radar is F.rpx wide)

  function heat(F, c) {
    if (!c.heat.length) return '<div class="ctc-map empty faint">no holds</div>';
    const xs = c.heat.map(h => h[0]), ys = c.heat.map(h => h[1]);
    const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2;
    const w = Math.min(F.rpx, Math.max(MAP_MIN, Math.max(...xs) - Math.min(...xs) + 2 * MAP_PAD, Math.max(...ys) - Math.min(...ys) + 2 * MAP_PAD));
    const x0 = Math.min(Math.max(0, cx - w / 2), F.rpx - w), y0 = Math.min(Math.max(0, cy - w / 2), F.rpx - w);
    const mates = (c.mates || []).map(([x, y]) => `<circle class="mt" cx="${x}" cy="${y}" r="${(w / 132 * 1.6).toFixed(1)}"></circle>`).join('');
    const dots = c.heat.slice().sort((a, b) => (a[3] === c.main) - (b[3] === c.main)).map(([x, y, d, a]) =>
      `<circle class="${a === c.main ? 'm' : 'o'}" cx="${x}" cy="${y}" r="${(w / 132 * (2.5 + Math.min(d, 30) * 0.12)).toFixed(1)}"><title>${esc(a)}, held ${d} s</title></circle>`).join('');
    return `<svg class="ctc-map" viewBox="${x0.toFixed(0)} ${y0.toFixed(0)} ${w.toFixed(0)} ${w.toFixed(0)}" role="img" ` +
      `aria-label="${esc(c.name)}'s holds on the map, his main area in amber, his teammates' spots in grey"><use href="#radar"></use><g class="mts">${mates}</g>${dots}</svg>`;
  }

  // one dot per match at the share of its rounds he held his main area; hollow under the minimum
  function strip(F, c) {
    const read = c.matches.filter(m => m.read && m.share != null);
    const lo = read.length ? Math.min(...read.map(m => m.share)) : null, hi = read.length ? Math.max(...read.map(m => m.share)) : null;
    const dots = c.matches.map(m => `<i class="${m.read ? '' : 'few'}" style="left:${(m.share * 100).toFixed(1)}%;--s:${(6 + Math.min(m.n, 16) * 0.5).toFixed(1)}px" ` +
      `title="${esc(m.label)}: ${Math.round(m.share * m.n)} of ${m.n} rounds at ${esc(c.main)}${m.read ? '' : ' (too few to read)'}"></i>`).join('');
    const band = read.length > 1 ? `<b class="band" style="left:${(lo * 100).toFixed(1)}%;width:${((hi - lo) * 100).toFixed(1)}%"></b>` : '';
    return `<div class="ctc-strip"><div class="track" role="img" aria-label="Share at ${esc(c.main)} in each match">${band}${dots}` +
      `<span class="ax a0">0</span><span class="ax a1">100%</span></div><p class="faint">${read.length ? `${pct(lo)} to ${pct(hi)} across ` +
      `${read.length} match${read.length > 1 ? 'es' : ''}` : 'no match with enough rounds'}${read.length < c.matches.length ? `, ${c.matches.length - read.length} with fewer than ${F.cards.config.PLAYER_CARD_MIN_ROUNDS} rounds hollow` : ''}</p></div>`;
  }

  function spots(n, c) {
    return `<ul class="ctc-spots">${c.areas.slice(0, MAX_SPOTS).map(a => `<li><button type="button" class="sp" data-ctc="${n}" data-area="${esc(a.area)}" ` +
      `title="Play his ${a.k} rounds at ${esc(a.area)} on the overlay"><span class="sa">${esc(a.area)}</span><span class="sb" aria-hidden="true">` +
      `<span style="width:${(a.share * 100).toFixed(1)}%"></span></span><span class="num" title="${pct(a.time)} of his time before contact held here">${a.k} rounds</span></button>` +
      `<span class="faint sr">${esc(a.regions.slice(0, 3).map(([r, k]) => `${r} ${k}`).join(', '))}</span></li>`).join('')}</ul>` +
      (c.areas.length > MAX_SPOTS ? `<p class="faint more">${c.areas.length - MAX_SPOTS} more areas, ${c.areas.slice(MAX_SPOTS).reduce((s, a) => s + a.k, 0)} rounds</p>` : '');
  }

  function split(title, rows, c) {
    const body = rows.map(s => `<tr class="${s.read ? '' : 'few'}"><td>${esc(s.label)}</td><td class="num">${s.n}</td>` +
      `<td class="num"><b>${pct(s.main_share)}</b></td><td class="faint">${s.top && s.top !== c.main ? `${esc(s.top)} ${s.top_k}` : ''}</td></tr>`).join('');
    return `<table class="ctc-split"><caption>${title}</caption><thead><tr><th></th><th>rounds</th><th>${esc(c.main)}</th><th>else top</th></tr></thead><tbody>${body}</tbody></table>`;
  }

  // a comparison with the other teams (ct_cards.versus): both rates with their counts and the verdict (words.js);
  // a gap the luck check alone would pass but the many comparisons on the page do not says why it is not proven
  function vs(F, t, who, field) {
    if (!t) return '';
    const test = t.p == null ? 'not compared (no other-team rounds in his matches)' :
      `compared within each of ${t.matches} match${t.matches === 1 ? '' : 'es'} (the team and the other team of the same match), allowing for every comparison on this page. ${CV.rule}`;
    const why = t.tag === 0 && t.p != null && t.p < 0.05 ? ' <span class="faint">not yet proven: one of many comparisons</span>' : '';
    return `<span class="ctc-vs">${who ? `${who} ` : ''}${pct(t.rate)} <span class="faint">(${t.k} of ${t.n})</span>, ${field} ${pct(t.f_rate)} <span class="faint">(${t.fk} of ${t.fn})</span> ` +
      `<span class="ctc-vt v${t.tag}" title="${esc(test)}">${esc(CV.verdict(t.tag))}</span>${why}</span>`;
  }

  function pushes(F, c) {
    const p = c.pushes, v = c.vs || {};
    const kd = p.off_pushes ? `, ${p.off_kills} kills and ${p.off_deaths} deaths in ${p.off_pushes} pushes` : '';
    const field = c.main ? `<p class="faint">At ${esc(c.main)} he takes it by pushing ${vs(F, v.take, '', 'other teams\' CTs there')}; pushes off ${vs(F, v.off, '', 'other teams\' CTs there')}.</p>` : '';
    return `<div class="ctc-push"><div class="pk"><b class="num">${pct(p.take / p.n)}</b><span>takes his spot by pushing<br><span class="faint">${p.take} of ${p.n} rounds</span></span></div>` +
      `<div class="pk"><b class="num">${pct(p.off / p.n)}</b><span>pushes off a held spot<br><span class="faint">${p.off} of ${p.n} rounds${kd}</span></span></div>${field}</div>`;
  }

  function duels(F, c) {
    if (!c.duels.length) return '';
    return `<p class="ctc-duel"><span class="dim">First duels</span> ${c.duels.slice(0, MAX_DUELS).map(d =>
      `<span class="dl" title="his kills and deaths within ${F.cards.config.PLAYER_DUEL_SEC} s of his first duel">in ${esc(d.area)}: <b class="num">${d.kills}</b> kills, <b class="num">${d.deaths}</b> deaths <span class="faint">(${d.n} duels)</span></span>`).join('; ')}</p>`;
  }

  function fieldLine(F, c) {
    const v = (F.cards.team.areas[c.main] || {}).vs;
    if (!v) return '';
    if (F.cards.side === 'T') return `<p class="ctc-field faint">Rounds someone stands at ${esc(c.main)}: ${vs(F, v.share, F.team, 'other teams')}.</p>`;
    return `<p class="ctc-field faint">Rounds someone holds ${esc(c.main)}: ${vs(F, v.share, F.team, 'other teams')}. ` +
      `${esc(F.team)}'s ${esc(c.main)} holders take it ${vs(F, v.take, 'by pushing', 'other teams')}; push off ${vs(F, v.off, '', 'other teams')}.</p>`;
  }

  // T: his roles in the rounds with an attempt (round_roles: the entry, the lurkers) and his routes to his spots
  function tSide(F, c) {
    const ro = c.roles, n = ro.attempts;
    const routes = c.routes.length ? `<p class="ctc-route"><span class="dim">Routes to his spot</span> ${c.routes.map(([w, k]) =>
      `<span class="rt">${esc(w)} <span class="faint num">${k}</span></span>`).join('')}</p>` : '';
    return `<div class="ctc-push"><div class="pk"><b class="num">${pct(n ? ro.entry / n : null)}</b><span>enters the site first<br><span class="faint">${ro.entry} of ${n} attempts</span></span></div>` +
      `<div class="pk"><b class="num">${pct(n ? ro.lurk / n : null)}</b><span>lurks, away from the pack<br><span class="faint">${ro.lurk} of ${n} attempts</span></span></div>${routes}</div>`;
  }

  // "Signs for this spot" (card_signs.py): per spot of his, the signs before he takes it that raise it over his
  // normal, Maybe or Strong (the indicator page's badges and matches-left-out check), best first
  const BADGE = ['Weak', 'Maybe', 'Strong'], SIGN_AREAS = 3, SIGNS_PER_AREA = 2;
  function signs(F, c) {
    const S = F.cards.signs && F.cards.signs.by_player[c.id];
    if (!F.cards.signs) return '';
    if (!S) return `<div class="ctc-signs"><p class="dim">Signs for this spot</p><p class="faint">Too few rounds to search.</p></div>`;
    const when = w => (w.pre ? 'before the round' : `${Math.round(w.lead)} s before he takes it`);
    const one = (a, w) => `<li><span class="ctc-b t${w.trust}" title="${esc(CV.badges[BADGE[w.trust]] || '')}">${BADGE[w.trust]}</span>` +
      `<span>When ${esc(w.words)}, ${esc(c.name)} is at <b>${esc(a)}</b> in <b class="num">${w.k}</b> of ${w.nx} rounds ` +
      `<span class="faint">(normally ${pct(w.base)}; ${when(w)}; ${w.ho_m ? `found again in ${w.ho_keep} of ${w.ho_m} matches left out` : 'not checked by match'})</span></span></li>`;
    const areas = c.areas.slice(0, SIGN_AREAS).map(a => a.area).filter(a => S.areas[a]);
    const list = areas.flatMap(a => S.areas[a].slice(0, SIGNS_PER_AREA).map(w => one(a, w))).join('');
    const none = c.main && !S.areas[c.main] ? `<p class="faint">No sign before he takes ${esc(c.main)} holds up yet.</p>` : '';
    return `<div class="ctc-signs"><p class="dim">Signs for this spot</p>${none}${list ? `<ul>${list}</ul>` : ''}</div>`;
  }

  function card(F, c, n) {
    const stand = c.standin ? '<span class="tag men" title="not on the roster: his own player">stand-in</span>' : '';
    const half = c.main_k * 2 >= c.n ? (c.main_k * 4 >= c.n * 3 ? 'most of them' : 'half or more') : 'no fixed spot';
    const big = c.main ? `<b class="big num">${pct(c.main_k / c.n)}</b><span class="where">${esc(c.main)}</span>` +
      `<span class="faint" title="${pct((c.areas[0] || {}).time)} of his time before contact is spent holding there">${F.cards.side === 'T' ? 'stands there' : 'holds it'} in ${c.main_k} of ${c.n} rounds (${half})</span>` :
      '<b class="big num">-</b><span class="faint">no spot held</span>';
    const fewMatches = c.matches.length <= 2 || c.n < 30 ? `<span class="tag men" title="too few rounds to read as habits">${c.n} rounds, ${c.matches.length} match${c.matches.length === 1 ? '' : 'es'}: read as examples</span>` : '';
    const nospot = (c.moving ? `<span class="faint" title="rounds he never stopped ${F.cards.config.PLAYER_HOLD_MIN_SEC} s before his first duel or the hit: counted where he was when it came">${c.moving} on the move</span>` : '') +
      (c.no_spot ? `<span class="faint" title="rounds he was only ever in the walk-through areas before his first duel or the hit">${c.no_spot} rounds without a spot</span>` : '');
    return `<li class="grp ctc"><div class="ctc-h"><span class="who">${esc(c.name)}</span>${stand}${fewMatches}<span class="faint">${c.n} rounds</span>${nospot}` +
      `<button type="button" class="lr all" data-ctc="${n}" title="All his rounds on one radar, his teammates in grey, a group per spot">His rounds</button></div>` +
      `<div class="ctc-hero">${heat(F, c)}<div class="ctc-main">${big}${c.main ? strip(F, c) : ''}</div></div>` +
      `<div class="ctc-body"><div>${spots(n, c)}${fieldLine(F, c)}${duels(F, c)}</div>` +
      `<div>${split('By lineup', c.lineups, c)}${split('By buy', c.buys, c)}</div></div>${F.cards.side === 'T' ? tSide(F, c) : pushes(F, c)}${signs(F, c)}</li>`;
  }

  function head(F) {
    const s = F.cards.transit_stats, tr = F.cards.transit.map(a => `${a} (held in ${pct((s[a] || {}).held)} of visits)`).join(' and ');
    const t = F.cards.team.all;
    if (F.cards.side === 'T') {
      return `<li class="ctc-lede"><p>Where each T stands: his longest stop of ${F.cards.config.PLAYER_HOLD_MIN_SEC} s or more ` +
        `(within ${F.cards.config.CT_SETUP_HOLD_RADIUS_U} u) before his first duel or the team's hit; a round he never stops counts where he was when it came. ` +
        `${esc(tr)} are mostly walked through, so a stop there counts only from ${F.cards.config.PLAYER_TRANSIT_SPOT_SEC} s. ` +
        `${F.cards.rounds} rounds; other teams = the opponents' ${F.cards.field_rounds} T rounds in the same matches, compared by spot, not by name.</p></li>`;
    }
    return `<li class="ctc-lede"><p>Where each CT holds: his longest stop of ${F.cards.config.PLAYER_HOLD_MIN_SEC} s or more ` +
      `(within ${F.cards.config.CT_SETUP_HOLD_RADIUS_U} u) before his first duel or the Ts' hit; a round he never stops counts where he was when it came. ` +
      `${esc(tr)} are mostly walked through, so a stop there counts only from ${F.cards.config.PLAYER_TRANSIT_SPOT_SEC} s. ` +
      `${F.cards.rounds} rounds; other teams = the opponents' ${F.cards.field_rounds} CT rounds in the same matches, compared by spot, not by name.</p>` +
      `<p class="faint">A player in a round: ${esc(F.team)} takes a spot by pushing (an early take) ${vs(F, (t.vs || {}).take, '', 'other teams')}; pushes off a held one ${vs(F, (t.vs || {}).off, '', 'other teams')}. ` +
      `Each comparison carries a verdict; it is checked within each match, so a match where everyone pushes counts for nothing.</p></li>`;
  }

  function overlay(F, c, area) {
    const byKey = new Map(F.plays.map(q => [q.key, q]));
    const row = r => { const q = byKey.get(r.key); return q && { key: q.key, label: q.label, st: q.st, buy: q.buy, end: q.rp || 'none', d: 0, medoid: false, who: c.name, mates: true, x: r.t0 }; };
    const names = area ? [area] : [...c.areas.map(a => a.area), null];
    const groups = names.map(a => ({ name: a ? `${a} (${c.rounds.filter(r => r.area === a).length})` : 'No spot',
      rows: c.rounds.filter(r => r.area === a).map(row).filter(Boolean) })).filter(g => g.rows.length);
    window.OVERLAY.open({ title: `${c.name}: ${area ? `his rounds at ${area}` : `his ${c.n} rounds`}, his teammates in grey`, areas: F.areas,
      groups, sync: 'start', xword: 'his hold', calm: true });
  }

  window.CT_CARDS = {
    html(F, rest) {
      const order = ['B', 'Mid', 'A'];
      const cards = F.cards.cards.map((c, n) => [c, n]);
      const roles = [...order, ...new Set(cards.map(([c]) => c.role).filter(r => !order.includes(r)))];
      const bands = roles.map(r => {
        const mine = cards.filter(([c]) => c.role === r);
        return mine.length ? `<li class="ctc-role"><span class="rl">${esc(r)}</span><span>${esc(ROLE[r] || r)}</span><span class="faint">${mine.length} player${mine.length > 1 ? 's' : ''}, by his main spot</span></li>` +
          mine.map(([c, n]) => card(F, c, n)).join('') : '';
      }).join('');
      return head(F) + bands + (rest ? `<li class="ctc-old"><details><summary class="faint">At the team's setup moment (formation matching's reading, arrivals rather than holds)</summary><ol class="groups">${rest}</ol></details></li>` : '');
    },
    click(F, e) {
      const b = e.target.closest('button[data-ctc]');
      if (!b || !F.cards) return false;
      if (window.OVERLAY) overlay(F, F.cards.cards[+b.dataset.ctc], b.dataset.area || null);
      return true;
    },
  };
})();
