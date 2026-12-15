// The indicator page's players (indicators_page.py inlines it before indicators_page.js; the levels come from
// src/layer3_reads/players/signs.py). indicators_page.js calls INDICATOR_PLAYERS.init(D, section) once: on a page
// with players it adds a Player filter and a "Players" level, and returns the hooks the page asks:
//   keep(r)      a row passes the Player filter: no player picked, or a row of his own levels, or a sign naming him
//                (seen by name, the kill feed, his weapon, his death last round: D.xp);
//   owns(level)  the "Players" level is drawn here, not as one level's plays;
//   plays()      that level: per player (the one picked, else each), his usual spot (CT: the CT cards' hold), then one section per Y of his
//                levels (where he stands, which side, the setup with him in it, CT: up on the T side early), each
//                section the page's own (the same table, badges, filters and reviewer); Ys with no sign passing the
//                filters are listed in one line.

(function () {
  'use strict';
  if (typeof document === 'undefined') return;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const pct = x => `${Math.round(x * 100)}%`;
  let D = null, section = null, pick = -1;

  // his usual spot: on CT the CT cards' reading (his longest hold before his first duel, the same on every page),
  // never the moment the team is set (that reads arrivals); on T where he stands when they are set
  function usual(p) {
    const s = p.summary || {}, h = D.side === 'CT' && D.ct_holds ? D.ct_holds.players[p.id] : null;
    if (h) {
      const fixed = h.main_k * 2 >= h.n ? '' : ', no fixed spot';
      return `${p.n} rounds. Holds ${esc(h.main)} most (${h.main_k} of his ${h.n} rounds, from his holds before his first duel${fixed}).` +
        ` Where he stood when the team was set: ${(s.areas || []).map(a => `${esc(a.area)} ${pct(a.share)}`).join(', ')}.`;
    }
    const areas = (s.areas || []).map(a => `${esc(a.area)} ${pct(a.share)}`).join(', ');
    return `${p.n} rounds. Stands in ${esc(s.main || '?')} most when they are set (${pct(s.share || 0)} of his rounds); his spots: ${areas}.`;
  }
  function head(p) {
    const s = p.summary || {};
    const stand = p.standin ? ` <span class="tag men" title="not on the roster: counted as himself">stand-in${s.replaced && s.replaced.length ? ` for ${esc(s.replaced.map(r => r[0]).join(', '))}` : ''}</span>` : '';
    return `<header class="pl-head"><h2>${esc(p.name)}${stand}</h2><p class="dim">${usual(p)}` +
      `${s.forward ? ` Up on the T side early in ${s.forward}.` : ''}</p></header>`;
  }

  function plays() {
    let n = 0;
    const html = D.players.filter(p => pick < 0 || p.j === pick).map(p => {
      const empty = [];
      const body = D.player_kinds.map(([kind, title]) => {
        const name = `${kind}:${p.j}`, L = D.levels[name];
        if (!L) return '';
        const ys = L.ys.map((y, i) => i).filter(i => L.ys[i].size).sort((a, b) => L.ys[b].size - L.ys[a].size);
        const parts = ys.map(y => {
          const s = section(name, y, `side-${D.side} pl-${kind}`);
          if (!s.n) { empty.push(L.ys[y].noun); return ''; }
          n += s.n;
          return s.html;
        }).join('');
        return parts ? `<h3 class="pl-kind">${esc(title)}</h3>${parts}` : '';
      }).join('');
      const none = empty.length ? `<p class="faint pl-none">No sign passes the filters for: ${esc(empty.join('; '))}.</p>` : '';
      return `<section class="pl-player">${head(p)}${body}${none}</section>`;
    }).join('');
    return { html, n };
  }

  const API = {
    keep(r) {
      if (pick < 0) return true;
      const L = D.levels[r.level];
      if (L && L.player != null) return L.player === pick;
      return (D.xp[r.x] || []).includes(pick);
    },
    owns: level => level === 'players',
    plays,
    pick: () => pick,
  };

  function init(data, sectionOf) {
    D = data; section = sectionOf;
    if (!D.players || !D.players.length) return null;
    const seg = document.querySelector('.seg.levels'), opts = document.querySelector('.opts');
    if (seg) seg.insertAdjacentHTML('beforeend', '<button type="button" data-level="players" title="Each player\'s spot as the play: where he stands, which side, the setup with him, up on the T side early">Players</button>');
    if (opts) {
      const items = D.players.map(p => `<option value="${p.j}">${esc(p.name)}${p.standin ? ' (stand-in)' : ''}</option>`).join('');
      opts.insertAdjacentHTML('afterbegin', `<select id="player" aria-label="Player" title="Only the signs and plays involving him: his own spots, and the signs that name him (seen, the kill feed, his weapon)"><option value="">Every player</option>${items}</select>`);
      document.getElementById('player').addEventListener('input', e => {
        pick = e.target.value === '' ? -1 : +e.target.value;
        if (window.INDICATOR_PAGE) window.INDICATOR_PAGE.redraw();
      });
    }
    return API;
  }
  window.INDICATOR_PLAYERS = { init, pickPlayer: j => { const s = document.getElementById('player'); s.value = j < 0 ? '' : String(j); s.dispatchEvent(new Event('input')); } };
})();
