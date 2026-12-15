// The formation page's Players view (formation_page.py inlines it before formation_page.js; the data from
// src/layer3_reads/players/setups.py). One card per player, by steamid (a stand-in is his own player): his rounds,
// his usual spot at the setup moment and how consistent he is (its share), his spots as a heat list (each area's share
// with its regions), his place in each formation type at the page's lambda ("Cave 13 of 13"), and the rounds he was
// off his usual spot (against his main area; "off in this setup": against his own usual area in that round's type).
// Play puts a deviation beside one of his usual rounds (the page's two panes, synced at the setup moment); Overlay
// draws all his rounds on one radar with only him of his team (overlay.js `who`), one group per area he stood in,
// opened paused at every round's own setup moment (synced at the hit).
// formation_page.js asks FORMATION_PLAYERS.html(F) for the view and gives it the list's clicks first (click(F, e)).

(function () {
  'use strict';
  if (typeof document === 'undefined') return;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const pct = x => `${Math.round(x * 100)}%`;
  const ending = q => `${q.rp ? `planted ${q.rp}` : 'no plant'}${q.won === true ? ', won' : q.won === false ? ', lost' : ''}`;
  const MAX_ROLES = 8;

  // one of his rounds at his usual spot to compare a deviation with: the same type first, else any
  function usual(p, r) {
    const ok = p.rounds.filter(x => !x.off);
    return (ok.find(x => x.type >= 0 && x.type === r.type) || ok[0] || r).i;
  }

  function heat(p) {
    return `<ul class="heat">${p.areas.map(a => `<li><span class="ha">${esc(a.area)}</span><span class="hb" aria-hidden="true">` +
      `<span style="width:${(a.share * 100).toFixed(1)}%"></span></span><span class="num">${a.k} <span class="faint">(${pct(a.share)})</span></span>` +
      `<span class="faint hr">${esc(a.regions.slice(0, 3).map(([r, k]) => `${r} ${k}`).join(', '))}</span></li>`).join('')}</ul>`;
  }

  // his place in each formation type at the page's lambda: a row per type he played twice or more, biggest first
  function roles(F, p) {
    const out = [];
    (F.roles || []).forEach((t, ti) => {
      const me = t.players.find(x => x.id === p.id);
      if (me && me.n >= 2) out.push({ ti, t, me });
    });
    out.sort((a, b) => b.t.size - a.t.size || a.ti - b.ti);
    if (!out.length) return '';
    const row = ({ t, me }) => `<tr><td class="faint">${esc(t.sw)}</td><td>${esc(me.area)}</td>` +
      `<td class="num">${me.k} of ${me.n}</td></tr>`;
    return `<h4 class="pl-h">His spot in each setup <span class="faint">(at the page's first How alike setting)</span></h4>` +
      `<table class="mem roles"><thead><tr><th>setup</th><th>his usual spot</th><th>rounds</th></tr></thead>` +
      `<tbody>${out.slice(0, MAX_ROLES).map(row).join('')}</tbody></table>` +
      (out.length > MAX_ROLES ? `<details><summary class="faint">${out.length - MAX_ROLES} more setups</summary><table class="mem roles"><tbody>${out.slice(MAX_ROLES).map(row).join('')}</tbody></table></details>` : '');
  }

  function devTable(F, p, list) {
    const rows = list.map(r => {
      const q = F.plays[r.i], u = usual(p, r);
      return `<tr><td>${esc(q.label)}</td><td>${esc(r.area)} <span class="faint">${esc(r.region)}</span>${r.dead ? ` <span class="tag men" title="dead before ${esc(F.dead_before)}: at his role's spot">dead</span>` : ''}</td>` +
        `<td class="faint">${esc(q.sp)}</td>` +
        `<td class="faint" title="${esc(q.rule)}">${CV.moment(q.st)}</td><td class="faint">${esc(q.buy)}</td><td class="dim">${esc(ending(q))}</td>` +
        `<td class="bt"><button type="button" class="lr" data-a="${u}" data-b="${r.i}" title="beside one of his rounds at his usual spot">Play</button>` +
        `<button type="button" class="lr" data-a="${u}" data-b="${r.i}" data-setup="1">Setup</button></td></tr>`;
    }).join('');
    return `<table class="mem dev"><thead><tr><th>round</th><th>his spot</th><th>setup</th><th>set at</th>` +
      `<th>buy</th><th>round</th><th></th></tr></thead><tbody>${rows}</tbody></table>`;
  }

  // the rounds he was off his own usual spot in that round's setup type (the deviations that mean something when
  // his spot follows the setup), then, folded, every round off his main area
  function deviations(F, p) {
    const inType = p.rounds.filter(r => r.off_type), off = p.rounds.filter(r => r.off);
    const head = `<h4 class="pl-h">Off his usual spot in that setup <span class="num faint">${inType.length} of ${p.n}</span></h4>`;
    return head + (inType.length ? devTable(F, p, inType) : `<p class="faint">Never off his own spot in a setup he played ${F.setup_min} or more times.</p>`) +
      (off.length ? `<details class="pl-all"><summary class="faint">Every round away from ${esc(p.main)}, his main spot (${off.length})</summary>${devTable(F, p, off)}</details>` : '');
  }

  function card(F, p, n) {
    const stand = p.standin ? `<span class="tag men" title="not on the roster: his own player">stand-in${p.replaced.length ? ` for ${esc(p.replaced.map(([x, k]) => `${x} (${k})`).join(', '))}` : ''}</span>` : '';
    const fwd = F.side === 'CT' ? `<span class="faint" title="rounds he spent ${F.forward_sec} s or more up on the T side before ${esc(F.dead_before)}">up early ${p.forward}</span>` : '';
    const ov = window.OVERLAY ? `<button type="button" class="lr all" data-pov="${n}" title="All his rounds on one radar, only him of his team, a group per spot">Overlay</button>` : '';
    return `<li class="grp pl"><div class="gh"><span class="k">${esc(p.name)}</span><span class="facts"><b>${p.n} rounds</b> · stands in ` +
      `<b>${esc(p.main)}</b> when they are set in ${pct(p.share)} of them</span>${stand}${fwd}${ov}</div>` +
      `<div class="plbody">${heat(p)}${roles(F, p)}${deviations(F, p)}</div></li>`;
  }

  function overlay(F, p) {
    const row = r => { const q = F.plays[r.i]; return { key: q.key, label: q.label, st: q.st, buy: q.buy, end: q.rp || 'none', d: 0, medoid: false, who: p.name }; };
    window.OVERLAY.open({ title: `${p.name}: his ${p.n} rounds, only him of his team`, areas: F.areas,
      groups: p.areas.map(a => ({ name: `${a.area} (${a.k})`, rows: p.rounds.filter(r => r.area === a.area).map(row) })),
      sync: 'hit', t: 0, paused: true });      // every round at its own setup moment: where he stands
  }

  window.FORMATION_PLAYERS = {
    html: F => (F.players || []).map((p, n) => card(F, p, n)).join('') || '<li class="empty faint">No players read.</li>',
    click(F, e) {
      const b = e.target.closest('button[data-pov]');
      if (!b) return false;
      overlay(F, F.players[+b.dataset.pov]);
      return true;
    },
    overlay: (F, n) => overlay(F, F.players[n]),
  };
})();
