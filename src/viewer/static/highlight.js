// A round's highlights (src/report/highlights.py's items) drawn with the replay's renderer in the Coravela amber,
// shared by the indicator pages' round reviewer (src/report/review.js) and the coach viewer (viewer.js). An item names
// players as the demo does; bind() turns the names into the round's players and a "nade" into the round's grenade
// (its thrower and kind, landing nearest the item's time within `match` s), once per round. Drawing is in radar.js's
// logical units (radar px x RADAR.SCALE) on the context radar.js draws into: under() before the players (a move's
// thick trail), over() after them (rings, the killer -> victim line, the seeing or hearing pair, labels; with Focus on,
// everything else dimmed first for `focus` s around an item's moment). An item stays lit from its start to `hold` s
// after it. list() writes the round's highlights into a container with jump buttons and the Focus switch. A round
// with more than `pick_over` items shows only the picked one (a click in the list: it and the items of its sign)
// until "All signs in this round" is ticked; the coach viewer passes 0 (pick always), the reviewer
// config.HIGHLIGHT_PICK_OVER (its rows carry one sign's items).
// A two-floor map drawn as two radars (review.js): host.level() is the floor being drawn (0 upper, 1 lower; null with
// one radar), and only what stands on that floor is drawn there (a line between floors on neither).
// host: { radar, accent, hold, focus, lead, match, pick_over, clock(t) -> text, seek(t), redraw(), level()? }
function makeHighlights(host) {
  const RADAR = host.radar, ACC = host.accent || '#ffc107', HOLD = +host.hold || 2, HALF = (+host.focus || 3) / 2;
  const LEAD = +host.lead || 0, MATCH = +host.match || 1.5, EARLY = 0.5;
  const OVER = host.pick_over != null ? +host.pick_over : Infinity;
  const H = { R: null, src: null, items: [], focus: false, el: null, sel: null, all: false };
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const join = a => a.map(n => H.R.players[n].name).join(', ');

  // ── the round's items, resolved once ─────────────────────────────────────────────────────────────────────────
  function grenade(x, by) {
    const slot = by.length ? H.R.players[by[0]].slot : null, at = x.land != null ? x.land : x.t;
    let best = null, gap = MATCH;
    (H.R.grenades || []).forEach(g => {
      if (g.kind !== x.nade || g.t == null || g.to[0] == null || (slot && g.slot !== slot)) return;
      const d = Math.abs(g.t - at);
      if (d <= gap) { gap = d; best = g; }
    });
    return best;
  }
  function bind(R, items, el) {
    if (H.R === R && H.src === items && H.el === el) return;
    if (H.R !== R || H.src !== items) H.sel = null;          // a new round: nothing picked
    H.R = R; H.src = items; H.el = el || null;
    const idx = new Map((R ? R.players : []).map((p, n) => [p.name, n]));
    const who = names => (names || []).map(n => idx.get(n)).filter(n => n != null);
    H.items = R ? (items || []).map(x => {
      const by = who(x.by), to = who(x.to), g = x.k === 'nade' ? grenade(x, by) : null;
      const t0 = x.k === 'nade' ? Math.min(x.t, x.throw != null ? x.throw : g && g.t0 != null ? g.t0 : x.t) : x.t;
      const t1 = x.k === 'move' ? x.t1 : x.k === 'nade' ? Math.max(x.t, g ? g.t : x.land != null ? x.land : x.t) : x.t;
      return Object.assign({}, x, { by, to, g, t0, t1 });
    }).filter(x => x.by.length || x.to.length || x.g) : [];
    list();
  }
  const picking = () => H.items.length > OVER && !H.all;
  // shown: every item, or (picking) the picked one and the items of its sign (a flash and the player it blinded)
  const shown = x => !picking() || (H.sel != null && (x === H.sel || (!!x.signs && !!H.sel.signs && x.signs[0] === H.sel.signs[0])));
  const lit = (x, t) => shown(x) && t >= x.t0 - EARLY && t <= x.t1 + HOLD;
  const focusing = t => H.focus && H.items.some(x => shown(x) && t >= x.t0 - HALF && t <= x.t1 + HALF);

  // ── where a player is: alive, his marker; dead, where he fell ────────────────────────────────────────────────
  // `off`: on the other floor than the radar being drawn
  const level = () => (host.level ? host.level() : null);
  const off = (lv, l = level()) => l != null && (lv || 0) !== l;
  const offAt = (tr, i) => off(tr.lv ? tr.lv[i] : 0);
  function at(n, t) {
    const tr = H.R.tracks[n], sm = RADAR.sampleTrack(tr, t), SC = RADAR.SCALE;
    let i = RADAR.findIdx(tr.t, t);
    if (sm.alive) return { x: sm.x * SC, y: sm.y * SC, sm, alive: true, off: offAt(tr, i) };
    while (i > 0 && !tr.a[i]) i--;
    return { x: tr.x[i] * SC, y: tr.y[i] * SC, sm, alive: false, off: offAt(tr, i) };
  }

  // ── drawing ──────────────────────────────────────────────────────────────────────────────────────────────────
  const g = () => host.ctx();
  function stroke(c, w, dash) {
    c.lineCap = c.lineJoin = 'round'; c.setLineDash([]);
    c.strokeStyle = 'rgba(5, 6, 8, 0.7)'; c.lineWidth = w + 3; c.stroke();
    c.setLineDash(dash || []); c.strokeStyle = ACC; c.lineWidth = w; c.stroke(); c.setLineDash([]);
  }
  function ring(c, p, r, mk, dash) {
    if (p.off) return;
    c.beginPath(); c.arc(p.x, p.y, r * mk, 0, Math.PI * 2); stroke(c, 2.6 * mk, dash);
  }
  // a line from a to b ending in an arrowhead short of b's marker
  function arrow(c, a, b, mk, dash) {
    const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy);
    if (len < 1 || a.off || b.off) return;
    const ux = dx / len, uy = dy / len, cut = Math.min(len / 2, 14 * mk), ex = b.x - ux * cut, ey = b.y - uy * cut;
    c.beginPath(); c.moveTo(a.x + ux * 11 * mk, a.y + uy * 11 * mk); c.lineTo(ex, ey); stroke(c, 3 * mk, dash);
    const s = 7 * mk;
    c.beginPath(); c.moveTo(ex + ux * s, ey + uy * s); c.lineTo(ex - uy * s * 0.6, ey + ux * s * 0.6);
    c.lineTo(ex + uy * s * 0.6, ey - ux * s * 0.6); c.closePath();
    c.fillStyle = ACC; c.fill(); c.lineWidth = 1; c.strokeStyle = 'rgba(5, 6, 8, 0.7)'; c.stroke();
  }
  // sound waves round its source, moving outward with the clock
  function waves(c, p, t, mk) {
    if (p.off) return;
    for (let k = 0; k < 3; k++) {
      const f = ((t * 1.5 + k / 3) % 1), r = (12 + f * 26) * mk;
      c.beginPath(); c.arc(p.x, p.y, r, 0, Math.PI * 2);
      c.globalAlpha = 1 - f; c.strokeStyle = ACC; c.lineWidth = 2 * mk; c.stroke(); c.globalAlpha = 1;
    }
  }
  // a label above its spot, at the markers' scale as the names are; labels on one spot stack (a word already there is
  // not written twice)
  let LABELS = new Map();
  function label(text, p, mk) {
    if (!text || p.off) return;
    const key = `${Math.round(p.x / 12)},${Math.round(p.y / 12)}`, have = LABELS.get(key) || [];
    if (have.includes(text)) return;
    have.push(text); LABELS.set(key, have);
    const c = g();
    c.save(); c.translate(p.x, p.y - (34 + 17 * (have.length - 1)) * mk); c.scale(mk, mk);
    RADAR.drawStateChip(text, ACC, 0, 0);
    c.restore();
  }
  function body(c, n, t, mk) {
    const q = at(n, t), p = H.R.players[n], col = RADAR.SIDE_COL[p.side];
    if (q.off) return;
    c.save(); c.translate(q.x, q.y); c.scale(mk, mk); c.translate(-q.x, -q.y);
    if (q.alive) RADAR.drawBody(q.x, q.y, q.sm, col, p.slot.replace(/^(CT_|T_)/, ''), 36); else RADAR.drawDead(q.x, q.y, col);
    c.restore();
  }
  // a move's players' paths over its span, thick, up to now
  function under(t, mk = 1) {
    if (!H.R) return;
    const c = g(), SC = RADAR.SCALE;
    H.items.forEach(x => {
      if (x.k !== 'move' || !lit(x, t) || t < x.t0) return;
      x.to.forEach(n => {
        const tr = H.R.tracks[n], i0 = RADAR.findIdx(tr.t, x.t0), i1 = RADAR.findIdx(tr.t, Math.min(t, x.t1));
        c.beginPath();
        let on = false;
        for (let i = i0; i <= i1; i++) {
          if (!tr.a[i] || offAt(tr, i)) { on = false; continue; }
          if (on) c.lineTo(tr.x[i] * SC, tr.y[i] * SC); else { c.moveTo(tr.x[i] * SC, tr.y[i] * SC); on = true; }
        }
        if (on) stroke(c, 5 * mk);
      });
    });
  }
  function one(c, x, t, mk) {
    const P = n => at(n, x.k === 'kill' && x.to.includes(n) ? Math.min(t, x.t) : t);
    if (x.k === 'nade') {
      const SC = RADAR.SCALE, spot = x.g ? { x: x.g.to[0] * SC, y: x.g.to[1] * SC, off: off(x.g.lv) } : null;
      if (spot) {
        const pulse = 1 + 0.12 * Math.sin(t * 6);
        ring(c, spot, 17 * pulse, mk, t < x.g.t ? [5, 4] : null);
        label(x.label, spot, mk);
      }
      x.by.forEach(n => { const p = P(n); ring(c, p, 22, mk, [3, 3]); if (!spot) label(x.label, p, mk); });
      return;
    }
    if (x.k === 'kill' || x.k === 'hit' || x.k === 'sight') {
      const dash = x.k === 'hit' ? [7, 5] : x.k === 'sight' ? [2, 5] : null;
      x.by.forEach(a => x.to.forEach(b => arrow(c, P(a), P(b), mk, dash)));
    } else if (x.k === 'sound') {
      x.to.forEach(m => { const pm = P(m); waves(c, pm, t, mk); x.by.forEach(h => arrow(c, pm, P(h), mk, [2, 5])); });
    }
    x.to.forEach(n => ring(c, P(n), 22, mk));
    if (x.k !== 'move') x.by.forEach(n => ring(c, P(n), 22, mk, [4, 3]));
    const head = x.to.length ? P(x.to[0]) : x.by.length ? P(x.by[0]) : null;
    if (head) label(x.label, head, mk);
  }
  // everything dimmed (Focus, around an item's moment), then the items' players again, then the items
  function over(t, mk = 1) {
    if (!H.R) return 0;
    const c = g(), on = H.items.filter(x => lit(x, t));
    if (focusing(t)) {
      c.save(); c.setTransform(1, 0, 0, 1, 0, 0); c.fillStyle = 'rgba(5, 6, 8, 0.62)';
      c.fillRect(0, 0, c.canvas.width, c.canvas.height); c.restore();
      under(t, mk);
      new Set(H.items.filter(x => shown(x) && t >= x.t0 - HALF && t <= x.t1 + HALF).flatMap(x => x.by.concat(x.to)))
        .forEach(n => body(c, n, t, mk));
    }
    c.save();
    LABELS = new Map();
    on.forEach(x => one(c, x, t, mk));
    c.restore();
    return on.length;
  }

  // ── the list: each highlight with its time and a jump, and the Focus switch ──────────────────────────────────
  function words(x) {
    const by = join(x.by), to = join(x.to);
    if (x.k === 'nade') return `${x.label}${by ? ` by ${by}` : ''}${x.g ? '' : ' (not found in the round)'}`;
    if (x.k === 'kill') return `${by} killed ${to}`;
    if (x.k === 'hit') return `${by} hit ${to} first`;
    if (x.k === 'sight') return `${to} seen${by ? ` by ${by}` : ''}`;
    if (x.k === 'sound') return `${to || 'someone'} ${x.label}${by ? ` by ${by}` : ''}`;
    if (x.k === 'move') return `${x.label}: ${to}`;
    return `${x.label ? x.label + ': ' : ''}${to}`;
  }
  // the signs pointing at it (a highlights file's items): the first, and how many more, all of them on hover
  const signs = x => (x.signs && x.signs.length ? ` <span class="faint" title="${esc(x.signs.join('\n'))}">${esc(x.signs[0])}` +
    `${x.signs.length > 1 ? ` (+${x.signs.length - 1} signs)` : ''}</span>` : '');
  function list() {
    const el = H.el;
    if (!el) return;
    el.hidden = !H.items.length;
    if (!H.items.length) { el.innerHTML = ''; return; }
    const many = H.items.length > OVER;
    el.innerHTML = `<div class="rh-head"><b>Highlighted</b> <span class="faint">${H.items.length} in this round</span>` +
      `<label class="rh-focus" title="Dim everything else for ${(HALF * 2).toFixed(0)} s around each highlight"><input type="checkbox" data-rh-focus${H.focus ? ' checked' : ''}> Focus</label></div>` +
      (many ? `<div class="rh-pick"><label><input type="checkbox" data-rh-all${H.all ? ' checked' : ''}> All signs in this round</label>` +
        `<span class="faint">${H.all ? '' : H.sel ? 'showing the picked sign' : 'pick one to show it on the map'}</span></div>` : '') +
      `<ol class="rh-list">${H.items.map((x, k) => `<li class="${x === H.sel && !H.all ? 'on' : ''}"><button type="button" class="lr" data-rh="${k}">${esc(host.clock ? host.clock(x.t0) : x.t0.toFixed(1))}</button>` +
        `<span>${esc(words(x))}${signs(x)}</span></li>`).join('')}</ol>`;
    el.onclick = e => {
      const b = e.target.closest('[data-rh]');
      if (!b) return;
      pick(+b.dataset.rh);
      if (host.seek) host.seek(Math.max(0, H.items[+b.dataset.rh].t0 - LEAD));
    };
    el.onchange = e => {
      if (e.target.matches('[data-rh-focus]')) H.focus = e.target.checked;
      else if (e.target.matches('[data-rh-all]')) { H.all = e.target.checked; list(); }
      if (host.redraw) host.redraw();
    };
  }
  function setFocus(on) { H.focus = !!on; const b = H.el && H.el.querySelector('[data-rh-focus]'); if (b) b.checked = H.focus; }
  // the item to show (an index into the round's list; null: none), and every item at once or not
  function pick(k) {
    H.sel = k == null ? null : H.items[k] || null;
    list();
    const on = H.el && H.el.querySelector('li.on');
    if (on && on.scrollIntoView) on.scrollIntoView({ block: 'nearest' });
  }
  function setAll(on) { H.all = !!on; list(); }

  return { bind, under, over, setFocus, pick, setAll,
    // the headless check: items bound, lit now, grenades found, Focus on and dimming now
    state: t => ({ items: H.items.length, kinds: H.items.map(x => x.k), lit: H.items.filter(x => lit(x, t)).length,
      nades: H.items.filter(x => x.k === 'nade' && x.g).length, focus: H.focus, dim: focusing(t),
      picking: picking(), shown: H.items.filter(shown).length, all: H.all,
      at: H.items.map(x => x.t0) }) };
}
if (typeof module !== 'undefined') module.exports = { makeHighlights };
