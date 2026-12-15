// The overlay (overlay.py; inlined after playmatch_player.js, whose window.BRIEF_TRACKS gives the decoded round
// tracks and the replay's renderer): every round of a type on ONE radar at once, both sides. From round start (the
// default) every round runs whole, freeze end to its end, on the round clock (after the plant, the time since it),
// each one's setup moment ticked on the seek bar in its colour and its dots ringed when it gets there; Sync at hit
// runs each from its own setup moment, so all reach the hit (or their set moment) at t = 0. Each round its own colour
// and number (the checklist's), or a colour per buy or per ending; the team as filled dots, the opponents as rings in
// the round's colour, dimmer; short fading trails, the medoid drawn stronger, a cross where a player died (then he is
// gone), a line from killer to victim; the bomb (its carrier ringed, dropped, planted, defused or exploded) and the
// grenades on toggles, and the map's regions (regions_layer.js, when the page carries them). A checklist shows or hides each round, its number solos it; hovering one lights its dots (the
// others at the page's opacity), clicking a dot names its round. It is the pages' only player: the page opens it
// with OVERLAY.open({title, areas: [{name, px}], groups: [{name, field, rows: [{key, label, st, buy, end, d, medoid,
// on, x, who, mates, lit}]}], sync, t, paused, pick, xword, calm, utils}): a row's `on` says whether it starts checked (default: yes, a field
// group's no); `who` a player's name (or steamid): only he is drawn of his team (a stand-in too), his teammates with `mates` as
// small grey dots (no number, no trail: the focus stays on him); `calm`: no opening or growing rings (the player cards); `x` a moment of its own (the sign, round seconds) marked on the seek bar as `xword`; `lit` [{t0, t1, names}]: the players a highlight names, ringed while it lasts; `sync` 'start'
// (default) or 'hit', `t` where to start, `paused` not to play, `pick` the row to light, `utils` the grenades on.

// the grenade kinds, each its own toggle (radar.js's UTIL_CFG types)
const NADES = [['smoke', 'Smokes'], ['molotov', 'Molotovs'], ['flash', 'Flashes'], ['he', 'HEs'], ['decoy', 'Decoys']];

// the rounds' colours (ovPalette, OV_BY): round_colours.js, inlined before this script

// The overlay without the page: its rows, which are shown, their colours, and each round's team at a moment.
// groups as OVERLAY.open takes them; get(key): the decoded round (playmatch_player.js); hz: track samples per second.
// `sync`: 'start', t is the round's time since freeze end, the same for every round; 'hit', t is seconds from each
// round's own setup moment st. `accent`: the medoid's colour (the theme's); every other round takes the next of the
// palette in the checklist's order (its number, n + 1), after 24 the palette again
function overlayModel(groups, get, hz, accent = '#ffc107') {
  const rows = [], pal = ovPalette(accent);
  groups.forEach((g, gi) => g.rows.forEach(r => rows.push({ ...r, group: gi, field: !!g.field, n: rows.length })));
  const med = rows.find(r => r.medoid);
  let k = 0;
  rows.forEach(r => { r.hue = r === med ? accent : pal[k++ % pal.length]; });
  const on = new Set(rows.filter(r => (r.on != null ? r.on : !r.field)).map(r => r.n));
  const of = g => rows.filter(r => r.group === g);
  const M = {
    rows, on, groups, sync: 'start',
    rt: (r, t) => (M.sync === 'hit' ? r.st : 0) + t,          // row r's round time at t
    // the time axis: from round start, freeze end to the end of the longest member round (the whole round); synced
    // at the hit, every member round whole too (from the freeze end of the one set latest to the end of the one
    // running longest after its moment), never narrower than `before` to `after`: a short window around the moment
    // left the rest of the rounds out of reach
    axis(before, after) {
      const mine = rows.filter(r => !r.field).map(r => [r, get(r.key)]).filter(([, R]) => R);
      if (M.sync === 'hit') {
        if (!mine.length) return [before, after];
        return [Math.min(before, Math.floor(-Math.max(...mine.map(([r]) => r.st || 0)))),
          Math.max(after, Math.ceil(Math.max(...mine.map(([r, R]) => R.end - (r.st || 0)))))];
      }
      return [0, Math.ceil(mine.length ? Math.max(...mine.map(([, R]) => R.end)) : 1)];
    },
    shown: () => rows.filter(r => on.has(r.n)),
    show: (n, v) => { if (v) on.add(n); else on.delete(n); },
    all: g => of(g).forEach(r => on.add(r.n)),
    none: g => of(g).forEach(r => on.delete(r.n)),
    invert: g => of(g).forEach(r => M.show(r.n, !on.has(r.n))),
    onlyMedoid: () => rows.forEach(r => M.show(r.n, !!r.medoid)),
    colour(r, mode) {
      const by = OV_BY[mode];
      if (!by) return r.hue;
      const v = mode === 'end' ? (r.end === 'A' || r.end === 'B' ? r.end : 'none') : r.buy;
      return (by[v] || ['#e6e8eb'])[0];
    },
    // the team's players of row r at t (with `opp` the other side's too, team false): the living with their trail
    // (last `trail` s, oldest first, [x, y, age]), the dead of the last `death` s with the age of their death; `i` the
    // player's index in the round (the kills' and the bomb's). Before freeze end the round waits at its start; after
    // its end it is gone.
    at(r, t, trail, death, opp = false) {
      const R = get(r.key);
      if (!R || M.rt(r, t) > R.end) return [];
      const rt = Math.max(0, M.rt(r, t)), out = [];
      R.players.forEach((p, pi) => {
        const team = r.who ? p.name === r.who || (p.steamid != null && p.steamid === r.who) : !!p.team;   // a row's `who` (name or steamid): only he of his team
        const mate = !!(r.who && p.team && !team);
        if (mate ? !r.mates : !team && !opp) return;
        const fi = rt * hz, i = Math.min(Math.floor(fi), R.n - 1), f = Math.max(0, Math.min(1, fi - i));
        if (p.A[i]) {
          const j = i + 1 < R.n && p.A[i + 1] ? i + 1 : i;
          const x = p.X[i] + (p.X[j] - p.X[i]) * f, y = p.Y[i] + (p.Y[j] - p.Y[i]) * f, tr = [];
          for (let k = Math.max(0, Math.ceil((rt - trail) * hz)); k <= i; k++) {
            if (p.A[k]) tr.push([p.X[k], p.Y[k], rt - k / hz]); else tr.length = 0;
          }
          tr.push([x, y, 0]);
          out.push({ team, mate, i: pi, name: p.name, side: p.side, alive: true, x, y, trail: tr });
        } else if (p.last[i] >= 0) {
          const j = p.last[i], age = Math.max(0, rt - (j + 1) / hz);
          if (age < death) out.push({ team, mate, i: pi, name: p.name, side: p.side, alive: false, x: p.X[j], y: p.Y[j], age });
        }
      });
      return out;
    },
    // the kills of row r in the last `win` s before t: killer's spot at the kill (null if unknown), the victim's
    // last spot, the age
    kills(r, t, win) {
      const R = get(r.key), rt = M.rt(r, t);
      if (!R || !R.kills || rt > R.end) return [];
      return R.kills.filter(([kt]) => rt >= kt && rt - kt < win).map(([kt, a, v]) =>
        ({ from: a >= 0 ? spot(R, R.players[a], kt) : null, to: spot(R, R.players[v], kt), age: rt - kt }))
        .filter(k => k.to);
    },
    // the bomb of row r at t: its carrier's index (-1: none), where it lies dropped, the plant (with how it ended and
    // how long ago, once it has)
    bomb(r, t) {
      const R = get(r.key), rt = M.rt(r, t);
      if (!R || rt > R.end) return null;
      const b = R.bomb || { carry: [], drop: [] }, P = R.plant;
      const c = b.carry.find(([a, z]) => rt >= a && rt < z), d = b.drop.find(([a, z]) => rt >= a && rt < z);
      return { carrier: c ? c[2] : -1, drop: d ? [d[2], d[3]] : null,
        plant: P && rt >= P.t ? { x: P.x, y: P.y, end: P.t1 != null && rt >= P.t1 ? P.end : null, age: P.t1 != null ? rt - P.t1 : 0 } : null };
    },
    // every shown round's living players at t: [{n, x, y}] (radar px)
    dots: (t, trail, death) => M.shown().flatMap(r => M.at(r, t, trail, death).filter(p => p.alive && !p.mate).map(p => ({ n: r.n, x: p.x, y: p.y }))),
    // a square around where every round's players, both sides, went between lo and hi (all rows, so hiding one or
    // the opponents never moves the map)
    box(lo, hi, rpx) {
      let x0 = rpx, y0 = rpx, x1 = 0, y1 = 0;
      rows.forEach(r => {
        const R = get(r.key);
        if (!R) return;
        const a = Math.max(0, Math.floor(M.rt(r, lo) * hz)), b = Math.min(R.n - 1, Math.ceil(M.rt(r, hi) * hz));
        R.players.forEach(p => {
          for (let i = a; i <= b; i++) {
            if (!p.A[i]) continue;
            x0 = Math.min(x0, p.X[i]); x1 = Math.max(x1, p.X[i]); y0 = Math.min(y0, p.Y[i]); y1 = Math.max(y1, p.Y[i]);
          }
        });
      });
      if (x1 < x0) return [0, 0, rpx];
      const w = Math.min(rpx, Math.max(360, x1 - x0 + 120, y1 - y0 + 120)), cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
      return [Math.max(0, Math.min(rpx - w, cx - w / 2)), Math.max(0, Math.min(rpx - w, cy - w / 2)), w];
    },
  };
  // where player p is (or last was alive) at round time t, [x, y]; null if never alive by then
  function spot(R, p, t) {
    if (!p) return null;
    const fi = Math.max(0, t) * hz, i = Math.min(Math.floor(fi), R.n - 1);
    if (p.A[i]) {
      const j = i + 1 < R.n && p.A[i + 1] ? i + 1 : i, f = Math.max(0, Math.min(1, fi - i));
      return [p.X[i] + (p.X[j] - p.X[i]) * f, p.Y[i] + (p.Y[j] - p.Y[i]) * f];
    }
    return p.last[i] >= 0 ? [p.X[p.last[i]], p.Y[p.last[i]]] : null;
  }
  return M;
}
if (typeof module !== 'undefined') module.exports = { overlayModel, ovPalette, ovOklab, ovDist };   // src/tests/test_formation.py runs it in node

// The overlay's drawing (the sheet's light renderer: many rounds at once): the toned radar with the formation areas' names, then for each row its kills' lines, the opponents
// (rings), the team (numbered dots), the bomb and, on request, the grenades. T: window.BRIEF_TRACKS; cfg: the trail,
// death, ring and kill seconds. draw(V) paints one frame of V = {M (overlayModel), rows (drawn, in that order, the
// last on top), t, view, areas, col, team, opp, kills, bomb, nades (the grenade kinds drawn), fade, focus} and keeps
// where the dots are (dots: the
// team's, hits: both sides', for clicks).
function ovCanvas(cv, T, cfg) {
  const { decoded, radar: RADAR, img, RPX } = T;
  const DPR = Math.min(Math.max(window.devicePixelRatio || 1, 1), 2), g = cv.getContext('2d');
  const TRAIL = cfg.trail, DEATH = cfg.death, RING = cfg.ring, KILL = cfg.kill;
  const css = (name, fallback) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
  const BOMB = css('--bomb', '#ffa07a'), MATE = '#9aa3ad';
  let bg = null, bgKey = '', V = null;
  const out = { dots: [], hits: [], reset: () => { bgKey = ''; } };
  // the Regions toggle names the region under the pointer (regions_layer.js)
  cv.addEventListener('mousemove', e => {
    if (!V || !window.CV_REGIONS) return;
    const r = cv.getBoundingClientRect(), [bx, by, bw] = V.view;
    if (window.CV_REGIONS.hover(RADAR, bx + (e.clientX - r.left) / r.width * bw, by + (e.clientY - r.top) / r.height * bw)) out.draw(V);
  });
  cv.addEventListener('mouseleave', () => { if (V && window.CV_REGIONS && window.CV_REGIONS.hover(RADAR, null)) out.draw(V); });

  // the map: the toned radar and the formation areas' names, drawn once per view and size
  function background(w, view, areas) {
    const key = `${w}|${view.join(',')}|${img.complete && img.naturalWidth}|${areas.length}`;
    if (bg && key === bgKey) return bg;
    bg = bg || document.createElement('canvas');
    bg.width = bg.height = Math.round(w * DPR);
    const b = bg.getContext('2d'), [bx, by, bw] = view, s = w / bw;
    b.setTransform(DPR, 0, 0, DPR, 0, 0);
    b.fillStyle = '#050505'; b.fillRect(0, 0, w, w);
    if (img.complete && img.naturalWidth) {
      const f = img.naturalWidth / RPX;
      b.drawImage(RADAR.mapTone(), bx * f, by * f, bw * f, bw * f, 0, 0, w, w);
    }
    b.font = `600 ${Math.round(Math.max(10, Math.min(13, w / 60)))}px Inter, system-ui, sans-serif`;
    b.textAlign = 'center'; b.textBaseline = 'middle'; b.lineJoin = 'round';
    areas.forEach(a => {
      const x = (a.px[0] - bx) * s, y = (a.px[1] - by) * s;
      if (x < 0 || y < 0 || x > w || y > w) return;
      b.lineWidth = 3; b.strokeStyle = 'rgba(0, 0, 0, 0.85)'; b.strokeText(a.name, x, y);
      b.fillStyle = 'rgba(255, 255, 255, 0.62)'; b.fillText(a.name, x, y);
    });
    bgKey = key;
    return bg;
  }

  out.draw = view => {
    V = view;
    const w = cv.clientWidth || 300;
    if (cv.width !== Math.round(w * DPR)) { cv.width = cv.height = Math.round(w * DPR); }
    const [bx, by, bw] = V.view, s = w / bw, u = Math.max(0.9, Math.min(1.4, w / 640));
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.drawImage(background(w, V.view, V.areas || []), 0, 0);
    if (!(img.complete && img.naturalWidth) || (window.CV_REGIONS && window.CV_REGIONS.on)) {
      const k = s / RADAR.SCALE;
      g.setTransform(DPR * k, 0, 0, DPR * k, -bx * s * DPR, -by * s * DPR);
      if (!(img.complete && img.naturalWidth)) RADAR.into(g, () => RADAR.mapMissing(1 / k));
      // regions_layer.js: under the grenades and the players
      if (window.CV_REGIONS && window.CV_REGIONS.on) window.CV_REGIONS.draw(RADAR, g, 1 / k);
    }
    if (V.nades.length) {
      const k = s / RADAR.SCALE;
      g.setTransform(DPR * k, 0, 0, DPR * k, -bx * s * DPR, -by * s * DPR);
      RADAR.into(g, () => V.rows.forEach(r => {
        const R = decoded(r.key);
        if (!R || V.M.rt(r, V.t) > R.end) return;
        RADAR.frame({ utils: R.utils.filter(x => V.nades.includes(x.type)), shots: [], tracks: [], wshort: [] }, Math.max(0, V.M.rt(r, V.t)));
        RADAR.drawUtils();
      }));
    }
    g.setTransform(DPR, 0, 0, DPR, 0, 0);
    g.lineCap = 'round'; g.lineJoin = 'round'; g.textAlign = 'center'; g.textBaseline = 'middle';
    out.dots = []; out.hits = [];
    const P = { X: v => (v - bx) * s, Y: v => (v - by) * s, u };
    V.rows.forEach(r => paintRound(r, V.focus, P));
    g.globalAlpha = 1;
  };
  // one round: the kills' lines, the opponents (rings), the team (numbered dots), the bomb
  function paintRound(r, focus, P) {
    const { X, Y, u } = P, col = V.M.colour(r, V.col), dim = focus != null && focus !== r.n ? V.fade : 1;
    const big = r.medoid || r.n === focus, since = V.M.rt(r, V.t) - r.st, num = String(r.n + 1), rad = (big ? 8 : 6.6) * u;
    const bomb = V.bomb ? V.M.bomb(r, V.t) : null, ps = V.M.at(r, V.t, TRAIL, DEATH, V.opp);
    // a row's `lit` ([{t0, t1, names}], round seconds): the players its highlights name, from t0 until RING s after t1
    const rt = V.M.rt(r, V.t), lit = new Set((r.lit || []).filter(h => rt >= h.t0 - 0.5 && rt <= h.t1 + RING).flatMap(h => h.names));
    g.strokeStyle = col;
    if (V.kills) V.M.kills(r, V.t, KILL).forEach(k => {
      const a = 1 - k.age / KILL, grow = V.calm ? 0 : 8 * k.age / KILL;
      if (k.from) {
        g.globalAlpha = dim * 0.9 * a; g.lineWidth = 1.6 * u;
        g.beginPath(); g.moveTo(X(k.from[0]), Y(k.from[1])); g.lineTo(X(k.to[0]), Y(k.to[1])); g.stroke();
      }
      g.globalAlpha = dim * a; g.lineWidth = 2 * u;
      g.beginPath(); g.arc(X(k.to[0]), Y(k.to[1]), (6 + grow) * u, 0, Math.PI * 2); g.stroke();
    });
    ps.forEach(p => {          // his teammates (a row's `mates`): small grey dots under everything, no trail
      if (!p.mate || !V.mates) return;
      if (!p.alive) { cross(p, MATE, dim * 0.5, P); return; }
      g.globalAlpha = dim * 0.55; g.fillStyle = MATE;
      g.beginPath(); g.arc(X(p.x), Y(p.y), 3.6 * u, 0, Math.PI * 2); g.fill();
    });
    ps.forEach(p => {
      if (p.team || p.mate) return;
      if (r.who) {            // one player followed: the opponents stay quiet, small rings in their side's colour, no trail
        const sc = RADAR.SIDE_COL[p.side] || MATE;
        if (!p.alive) { cross(p, sc, dim * 0.4, P); return; }
        g.globalAlpha = dim * 0.6; g.lineWidth = 1.4 * u; g.strokeStyle = sc;
        g.beginPath(); g.arc(X(p.x), Y(p.y), 3.6 * u, 0, Math.PI * 2); g.stroke();
        if (bomb && bomb.carrier === p.i) carrier(X(p.x), Y(p.y), 3.6 * u, dim, u);
        out.hits.push({ n: r.n, x: X(p.x), y: Y(p.y) });
        return;
      }
      if (!p.alive) { cross(p, col, dim * 0.75, P); return; }
      trail(p, col, 1.1 * u, dim * 0.45, P);
      g.globalAlpha = dim * 0.8;
      g.beginPath(); g.arc(X(p.x), Y(p.y), 5 * u, 0, Math.PI * 2);
      g.fillStyle = 'rgba(11, 13, 16, 0.6)'; g.fill(); g.lineWidth = 2 * u; g.strokeStyle = col; g.stroke();
      if (bomb && bomb.carrier === p.i) carrier(X(p.x), Y(p.y), 5 * u, dim, u);
      out.hits.push({ n: r.n, x: X(p.x), y: Y(p.y) });
    });
    g.font = `700 ${Math.round((num.length > 1 ? 7.5 : 8.5) * u)}px Inter, system-ui, sans-serif`;
    ps.forEach(p => {
      if (!p.team || !V.team) return;
      if (!p.alive) { cross(p, col, dim, P); return; }
      const x = X(p.x), y = Y(p.y);
      trail(p, col, (big ? 2.6 : 1.6) * u, dim * 0.75, P);
      g.globalAlpha = dim;
      g.beginPath(); g.arc(x, y, rad, 0, Math.PI * 2);
      g.fillStyle = col; g.fill();
      g.lineWidth = (r.medoid ? 2 : 1) * u; g.strokeStyle = r.medoid ? '#ffffff' : '#000000'; g.stroke();
      g.fillStyle = '#0b0d10'; g.fillText(num, x, y + 0.5 * u);        // its number, as in the checklist
      if (!V.calm && since >= 0 && since < RING) {   // the round has just reached its setup moment: a ring opens round the dot
        g.globalAlpha = dim * (1 - since / RING); g.lineWidth = 2 * u; g.strokeStyle = col;
        g.beginPath(); g.arc(x, y, rad + (3 + 10 * since / RING) * u, 0, Math.PI * 2); g.stroke();
      }
      if (bomb && bomb.carrier === p.i) carrier(x, y, rad, dim, u);
      out.dots.push({ n: r.n, x, y }); out.hits.push({ n: r.n, x, y });
      if (lit.has(p.name)) {         // a highlight of this round names him now: a dashed white ring
        g.globalAlpha = dim; g.lineWidth = 2 * u; g.strokeStyle = '#ffffff'; g.setLineDash([4 * u, 3 * u]);
        g.beginPath(); g.arc(x, y, rad + 4 * u, 0, Math.PI * 2); g.stroke(); g.setLineDash([]);
      }
    });
    if (bomb) drawBomb(bomb, dim, P);
  }
  // a player's trail fading with age: its segments in FADE_STEPS bands of age, one stroke a band (hundreds of players)
  const FADE_STEPS = 3;
  function trail(p, col, width, alpha, { X, Y }) {
    g.strokeStyle = col; g.lineWidth = width;
    for (let b = 0; b < FADE_STEPS; b++) {
      let any = false;
      g.beginPath();
      for (let k = 1; k < p.trail.length; k++) {
        const [x0, y0, a0] = p.trail[k - 1], [x1, y1] = p.trail[k];
        if (Math.min(FADE_STEPS - 1, Math.floor(a0 / TRAIL * FADE_STEPS)) !== b) continue;
        g.moveTo(X(x0), Y(y0)); g.lineTo(X(x1), Y(y1)); any = true;
      }
      if (any) { g.globalAlpha = alpha * (1 - (b + 0.5) / FADE_STEPS); g.stroke(); }
    }
  }
  function cross(p, col, dim, { X, Y, u }) {
    const x = X(p.x), y = Y(p.y), a = 4.5 * u;
    g.globalAlpha = dim * (1 - p.age / DEATH); g.lineWidth = 2.2 * u; g.strokeStyle = col;
    g.beginPath(); g.moveTo(x - a, y - a); g.lineTo(x + a, y + a); g.moveTo(x + a, y - a); g.lineTo(x - a, y + a); g.stroke();
  }
  function carrier(x, y, r, dim, u) {
    g.globalAlpha = dim; g.lineWidth = 2.2 * u; g.strokeStyle = BOMB;
    g.beginPath(); g.arc(x, y, r + 3 * u, 0, Math.PI * 2); g.stroke();
  }
  // the bomb lying dropped, planted (T colour), defused (CT colour) or going off (a burst)
  function drawBomb(b, dim, { X, Y, u }) {
    const mark = (x, y, col, r) => { g.globalAlpha = dim; RADAR.into(g, () => RADAR.drawUtilMark('c4', X(x), Y(y), col, r * u)); };
    if (b.drop) mark(b.drop[0], b.drop[1], BOMB, 6);
    if (!b.plant) return;
    const p = b.plant;
    if (p.end === 'exploded') {
      if (p.age > 1.5 || V.calm) return;
      g.globalAlpha = dim * (1 - p.age / 1.5); g.lineWidth = 3 * u; g.strokeStyle = RADAR.SIDE_COL.T;
      g.beginPath(); g.arc(X(p.x), Y(p.y), (8 + 40 * p.age / 1.5) * u, 0, Math.PI * 2); g.stroke();
      return;
    }
    mark(p.x, p.y, p.end === 'defused' ? RADAR.SIDE_COL.CT : RADAR.SIDE_COL.T, 7);
  }
  return out;
}

// makeOverlay(root, T, opt) builds the sheet in `root` (its data-* as sheet() writes them) over T = {D: {hz, plant_tol,
// round_time}, decoded(key), radar, img, RPX} (window.BRIEF_TRACKS on the pages). opt.embedded: it sits inside
// another component (the app's replay), which owns the page: no page scroll lock, and Close calls opt.onClose.
function makeOverlay(root, T, opt) {
  'use strict';
  opt = opt || {};
  const { D, decoded, img, RPX } = T;
  const WORD = root.dataset.moment;
  const mmss = s => { s = Math.max(0, Math.floor(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };   // src/clock.py
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  // sync: 'start' (every round whole from freeze end, the round clock) or 'hit'; before / after: the hit's window;
  // team / opp / kills / bomb / NADES: what is drawn (each grenade kind its own toggle); solo: the one round drawn (its number clicked); fade:
  // the others' opacity while one round is lit
  const S = { sync: 'start', before: +root.dataset.from, after: +root.dataset.to, lo: 0, hi: 1, t: 0, playing: false, rate: 1,
    col: 'round', fit: false, team: true, mates: true, opp: true, kills: true, bomb: true, ...Object.fromEntries(NADES.map(([k]) => [k, false])), solo: null, fade: +root.dataset.fade,
    hover: null, pick: null, last: 0, view: [0, 0, RPX], frames: 0, since: 0 };
  let M = null, spec = null, areas = [], dots = [], hits = [], opener = null;

  const nades = () => NADES.map(([k]) => k).filter(k => S[k]);
  const toggle = (k, w, tip) => `<label class="chk" title="${tip}" data-ovchk="${k}"><input type="checkbox" data-ovopt="${k}" ${S[k] ? 'checked' : ''}>${w}</label>`;
  // the toggles by kind, each group under its name (one flat row of a dozen look-alike boxes reads as noise)
  const grp = (name, body) => `<div class="ov-tg" role="group" aria-label="${name}"><span class="ov-tgh">${name}</span>${body}</div>`;
  root.innerHTML = `<div class="ov-top"><h2 class="ov-title"></h2><span class="ov-count faint" role="status"></span>` +
    `<button type="button" class="ov-x">Close</button></div><div class="ov-body"><div class="ov-stage">` +
    `<div class="ov-mapwrap"><canvas class="ov-map" role="img" aria-label="Every shown round on one radar"></canvas>` +
    `<div class="ov-pick" hidden></div><div class="ov-box" hidden></div></div><div class="ov-ctl"><button type="button" class="pp">Play</button>` +
    `<span class="clk num"></span><span class="ov-scrub"><input type="range" step="0.05" aria-label="Time">` +
    `<span class="ov-zero" title="${esc(WORD)}"></span><span class="ov-ticks"></span></span><span class="seg ov-rate" role="group" aria-label="Speed">` +
    ['0.5', '1', '2'].map(r => `<button type="button" data-ovrate="${r}" class="${r === '1' ? 'on' : ''}">${r}x</button>`).join('') +
    `</span></div><div class="ov-opts"><span class="seg ov-sync" role="group" aria-label="How the rounds line up">` +
    [['start', 'From round start'], ['hit', `Sync when ${WORD.replace(/^the /, '')}`]].map(([k, w]) => `<button type="button" data-ovsync="${k}" class="${k === S.sync ? 'on' : ''}">${w}</button>`).join('') +
    `</span><span class="seg ov-col" role="group" aria-label="Colour">` +
    [['round', 'Colour by round'], ['buy', 'By buy'], ['end', 'By ending']].map(([k, w]) => `<button type="button" data-ovcol="${k}" class="${k === 'round' ? 'on' : ''}">${w}</button>`).join('') +
    `</span><span class="ov-range"><label>From <input type="number" data-ovrange="lo" step="1"> s</label>` +
    `<label>to <input type="number" data-ovrange="hi" step="1"> s</label></span></div><div class="ov-opts ov-show">` +
    grp('Players', toggle('team', '<span data-ovlab="team">Team</span>', 'the scouted team in each shown round: numbered dots in its colour') +
      toggle('mates', 'Teammates', 'his teammates: small grey dots') +
      toggle('opp', 'Opponents', 'the other side in each shown round: rings')) +
    grp('Events', toggle('kills', 'Kills', 'a line from the killer to the victim as he falls') +
      toggle('bomb', 'Bomb', 'its carrier ringed, where it was dropped, the plant, the defuse or the explosion')) +
    grp('Grenades', NADES.map(([k, w]) => toggle(k, w, `${w.toLowerCase()} as the replay draws them`)).join('')) +
    grp('View', toggle('fit', 'Zoom to the players', 'the map cropped to where the players go in this time range; off: the whole map') +
      `<label class="chk ov-fade" title="how strongly the other rounds show while you hover or click one">Others <input type="range" min="0.05" max="1" step="0.05" data-ovopt="fade" value="${S.fade}" aria-label="Opacity of the other rounds"></label>` +
      `${document.getElementById('cv-regions') ? '<span data-cv-regions></span>' : ''}`) + '</div>' +
    `<p class="ov-legend faint"></p></div><div class="ov-list"></div></div>`;
  const q = s => root.querySelector(s);
  if (window.CV_REGIONS) window.CV_REGIONS.mount(root);           // else regions_layer.js mounts it when it loads
  const repaint = () => paint();
  document.addEventListener('cv-regions', repaint);
  const cv = q('.ov-map'), list = q('.ov-list'), scrub = q('.ov-scrub input');
  const view = ovCanvas(cv, T, { trail: +root.dataset.trail, death: +root.dataset.death, ring: +root.dataset.ring, kill: +root.dataset.kill });
  const clk = q('.ov-ctl .clk'), pp = q('.ov-ctl .pp'), pickTag = q('.ov-pick'), legend = q('.ov-legend');

  // ── a frame ──────────────────────────────────────────────────────────────────────────────────────────────────
  const drawn = () => (S.solo != null ? [M.rows[S.solo]] : M.shown());
  function paint() {
    if (!M || root.hidden) return;
    const focus = S.solo != null ? null : S.hover != null ? S.hover : S.pick;
    // the focused round last (on top), the medoid over the rest
    const rows = drawn(), order = rows.slice().sort((a, b) => (a.n === focus) - (b.n === focus) || !!a.medoid - !!b.medoid);
    view.draw({ M, rows: order, t: S.t, view: S.view, areas, col: S.col, opp: S.opp, kills: S.kills, bomb: S.bomb,
      team: S.team, mates: S.mates, nades: nades(), fade: S.fade, focus, calm: !!(spec && spec.calm) });
    dots = view.dots; hits = view.hits;
    placePick();
    clk.textContent = clockText(rows);
    scrub.value = S.t;
    pp.textContent = S.playing ? 'Pause' : 'Play'; pp.classList.toggle('playing', S.playing);
    S.frames += 1;
  }
  // the round clock (src/clock.py: time left, after the plant the time since it) of the round in focus, else the
  // medoid, else the first drawn; synced at the hit, the seconds from it
  function clockText(rows) {
    const t = S.t;
    if (S.sync === 'hit') return Math.abs(t) < 0.05 ? `as ${WORD}` : `${Math.floor(Math.abs(t))} s ${t < 0 ? 'before' : 'after'} ${WORD}`;
    const f = S.solo != null ? S.solo : S.hover != null ? S.hover : S.pick;
    const ref = (f != null && M.rows[f]) || rows.find(r => r.medoid) || rows[0], R = ref && decoded(ref.key);
    const pt = R && R.plant ? R.plant.t : null;
    return pt != null && t - pt > D.plant_tol ? `${window.CV ? window.CV.since(t - pt) : mmss(t - pt)} after the plant in round ${ref.n + 1}` : window.CV ? window.CV.moment(t) : `${mmss(D.round_time - t)} left`;
  }
  function placePick() {
    const d = S.pick != null && hits.find(o => o.n === S.pick);
    pickTag.hidden = !d;
    if (!d) return;
    const r = M.rows[S.pick];
    pickTag.innerHTML = `<b>${r.n + 1} ${esc(r.label)}</b> <span>${esc(r.buy || '')}, ${esc(endWords(r))}</span>`;
    pickTag.style.left = `${d.x}px`; pickTag.style.top = `${d.y}px`;
    pickTag.classList.toggle('flip', d.x > cv.clientWidth * 0.6);    // left of the dot near the right edge
  }
  const endWords = r => (r.end === 'A' || r.end === 'B' ? `${r.end} plant` : 'no plant');

  // ── time ─────────────────────────────────────────────────────────────────────────────────────────────────────
  function tick(now) {
    if (!S.playing) return;
    S.t = Math.min(S.hi, S.t + (now - S.last) / 1000 * S.rate);
    S.last = now;
    if (S.t >= S.hi) S.playing = false;
    paint();
    if (S.playing) requestAnimationFrame(tick);
  }
  function play() {
    if (S.t >= S.hi) S.t = S.lo;
    S.playing = true; S.last = performance.now(); S.frames = 0; S.since = S.last;
    requestAnimationFrame(tick);
  }
  function pause() { S.playing = false; paint(); }
  // the axis of the sync mode: round start, freeze end to past the latest setup; at the hit, the hit's window
  function axis() {
    M.sync = S.sync;
    [S.lo, S.hi] = M.axis(S.before, S.after);
    S.t = S.sync === 'hit' ? Math.max(S.lo, S.before) : S.lo;     // synced: it still starts `before` the moment
    range();
  }
  function range() {
    scrub.min = S.lo; scrub.max = S.hi;
    q('[data-ovrange="lo"]').value = S.lo; q('[data-ovrange="hi"]').value = S.hi;
    q('.ov-range').title = S.sync === 'start' ? 'seconds since freeze end' : `seconds from ${WORD}`;
    q('.ov-zero').style.left = `${((0 - S.lo) / (S.hi - S.lo)) * 100}%`;
    q('.ov-zero').hidden = S.sync !== 'hit' || S.lo > 0 || S.hi < 0;
    S.view = S.fit ? M.box(S.lo, S.hi, RPX) : [0, 0, RPX];      // the whole radar unless zoomed to the players
    S.t = Math.max(S.lo, Math.min(S.hi, S.t));
    ticks();
  }
  // from round start: each shown round's setup moment on the seek bar, a tick in its colour
  // and each drawn round's own moment (`x`, the sign) as a dot above the bar, in both modes
  function ticks() {
    const at = t => ((t - S.lo) / (S.hi - S.lo) * 100).toFixed(2), inside = t => t >= S.lo && t <= S.hi, out = [];
    drawn().forEach(r => {
      const c = M.colour(r, S.col), x = r.x == null ? null : r.x - (S.sync === 'hit' ? r.st : 0);
      if (S.sync === 'start' && inside(r.st)) out.push(`<span class="ov-tick" style="left:${at(r.st)}%;--c:${c}" title="${esc(r.label)}: ${esc(WORD)} at ${window.CV ? window.CV.moment(r.st) : mmss(D.round_time - r.st)}"></span>`);
      if (x != null && inside(x)) out.push(`<span class="ov-tick x" style="left:${at(x)}%;--c:${c}" title="${esc(r.label)}: ${esc(spec.xword || 'its moment')} at ${window.CV ? window.CV.moment(r.x) : mmss(D.round_time - r.x)}"></span>`);
    });
    q('.ov-ticks').innerHTML = out.join('');
  }

  // ── the checklist ────────────────────────────────────────────────────────────────────────────────────────────
  function drawList() {
    list.innerHTML = M.groups.map((gr, gi) => {
      const rows = M.rows.filter(r => r.group === gi);
      if (!rows.length) return '';
      const on = rows.filter(r => M.on.has(r.n)).length;
      const acts = gr.field ? [['all', 'All'], ['none', 'None']] : [['all', 'All'], ['medoid', 'Only the example round'], ['invert', 'Invert']];
      return `<section class="ov-grp${gr.field ? ' fld' : ''}"><header><h3>${esc(gr.name)} <span class="num faint">${on} of ${rows.length} shown</span></h3>` +
        `<span class="ov-acts">${acts.map(([k, w]) => `<button type="button" class="lr" data-ovact="${k}" data-g="${gi}">${w}</button>`).join('')}</span></header>` +
        `<ul>${rows.map(r => `<li class="ov-row${r.medoid ? ' med' : ''}${S.pick === r.n ? ' pick' : ''}${S.solo === r.n ? ' solo' : ''}" data-n="${r.n}">` +
          `<input type="checkbox" id="ov-cb-${r.n}" ${M.on.has(r.n) ? 'checked' : ''} aria-label="Show ${esc(r.label)}">` +
          `<button type="button" class="sw no" data-solo="${r.n}" style="--c:${M.colour(r, S.col)}" aria-pressed="${S.solo === r.n}" ` +
          `title="${S.solo === r.n ? 'Show every checked round again' : 'Show only this round'}">${r.n + 1}</button>` +
          `<label for="ov-cb-${r.n}" class="nm">${esc(r.label)}${r.medoid ? ' <span class="tag">example round</span>' : ''}</label>` +
          `<span class="faint">${esc(r.buy || '')}</span><span class="dim">${esc(endWords(r))}</span>` +
          `<span class="num faint" title="how far from the example round (0: the same)">${r.medoid ? '' : r.d == null ? '' : (+r.d).toFixed(2)}</span></li>`).join('')}</ul></section>`;
    }).join('');
    const n = drawn().length;
    q('.ov-count').textContent = `${n} round${n === 1 ? '' : 's'} on the radar${S.solo != null ? ` (round ${S.solo + 1} alone: click its number again for all)` : ''}`;
    ticks();
    const one = M.rows.some(r => r.who);
    legend.innerHTML = S.col === 'round' ? `Each round its own colour and number: ${one ? 'he is filled, his teammates small grey dots, the opponents small rings in their side\'s colour' : 'the team filled, the opponents as rings'}; the example round ringed in white; click a number to show that round alone; drag a box over players to keep only their rounds (Ctrl adds). ` + (S.sync === 'start' ?
      `Every round whole from its freeze end; a tick on the seek bar where each reaches ${esc(WORD)}, its dots ringed then.` :
      `t = 0 is ${esc(WORD)} in every round.`) :
      Object.values(OV_BY[S.col]).map(([c, w]) => `<span class="key"><span class="sw" style="--c:${c}"></span>${esc(w)}</span>`).join('');
  }
  list.addEventListener('change', e => {
    const li = e.target.closest('li.ov-row');
    if (li) { M.show(+li.dataset.n, e.target.checked); drawList(); paint(); }
  });
  list.addEventListener('click', e => {
    const so = e.target.closest('[data-solo]');
    if (so) { const n = +so.dataset.solo; S.solo = S.solo === n ? null : n; drawList(); paint(); return; }
    const b = e.target.closest('[data-ovact]');
    if (!b) return;
    const gi = +b.dataset.g, k = b.dataset.ovact;
    if (k === 'medoid') M.onlyMedoid(); else M[k](gi);
    drawList(); paint();
  });
  list.addEventListener('mouseover', e => { const li = e.target.closest('li.ov-row'); const n = li ? +li.dataset.n : null; if (n !== S.hover) { S.hover = n; paint(); } });
  list.addEventListener('mouseleave', () => { S.hover = null; paint(); });
  list.addEventListener('focusin', e => { const li = e.target.closest('li.ov-row'); S.hover = li ? +li.dataset.n : null; paint(); });
  list.addEventListener('focusout', () => { S.hover = null; paint(); });

  // a box dragged on the radar (as on a desktop): the rounds with a player of the team inside it stay shown, the rest
  // are unticked; Ctrl or Shift held adds them to the rounds already shown. The list's All brings every round back.
  const box = q('.ov-box');
  let dragged = false;
  cv.addEventListener('pointerdown', e => {
    if (e.button !== 0 || !M) return;
    const r = cv.getBoundingClientRect(), x0 = e.clientX - r.left, y0 = e.clientY - r.top, add = e.ctrlKey || e.metaKey || e.shiftKey;
    let rect = null;
    dragged = false;
    const move = ev => {
      const x1 = Math.max(0, Math.min(r.width, ev.clientX - r.left)), y1 = Math.max(0, Math.min(r.height, ev.clientY - r.top));
      if (!dragged && Math.hypot(x1 - x0, y1 - y0) < 5) return;          // a small move is still a click
      dragged = true;
      rect = [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)];
      Object.assign(box.style, { left: `${rect[0]}px`, top: `${rect[1]}px`, width: `${rect[2] - rect[0]}px`, height: `${rect[3] - rect[1]}px` });
      box.hidden = false;
    };
    const up = () => {
      window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
      box.hidden = true;
      if (!rect) return;
      const inside = new Set(dots.filter(d => d.x >= rect[0] && d.x <= rect[2] && d.y >= rect[1] && d.y <= rect[3]).map(d => d.n));
      if (!inside.size) return;
      S.solo = null; S.pick = null;
      M.rows.forEach(row => { if (inside.has(row.n)) M.show(row.n, true); else if (!add) M.show(row.n, false); });
      drawList(); paint();
    };
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
  });
  // a click on the radar names the round of the nearest dot
  cv.addEventListener('click', e => {
    if (dragged) { dragged = false; return; }
    const r = cv.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    let best = null, bd = 14 * 14;
    hits.forEach(d => { const dd = (d.x - x) ** 2 + (d.y - y) ** 2; if (dd < bd) { bd = dd; best = d; } });
    S.pick = best ? best.n : null;
    drawList(); paint();
    const li = best && list.querySelector(`li[data-n="${best.n}"]`);
    if (li) li.scrollIntoView({ block: 'nearest' });
  });

  // ── controls ─────────────────────────────────────────────────────────────────────────────────────────────────
  pp.onclick = () => (S.playing ? pause() : play());
  scrub.oninput = () => { S.t = +scrub.value; paint(); };
  root.querySelectorAll('[data-ovrate]').forEach(b => b.addEventListener('click', () => {
    S.rate = +b.dataset.ovrate;
    root.querySelectorAll('[data-ovrate]').forEach(x => x.classList.toggle('on', x === b));
  }));
  root.querySelectorAll('[data-ovcol]').forEach(b => b.addEventListener('click', () => {
    S.col = b.dataset.ovcol;
    root.querySelectorAll('[data-ovcol]').forEach(x => x.classList.toggle('on', x === b));
    drawList(); paint();
  }));
  root.querySelectorAll('[data-ovsync]').forEach(b => b.addEventListener('click', () => {
    if (S.sync === b.dataset.ovsync) return;
    S.sync = b.dataset.ovsync;
    root.querySelectorAll('[data-ovsync]').forEach(x => x.classList.toggle('on', x === b));
    const going = S.playing;
    axis(); drawList();
    if (going) play(); else paint();
  }));
  root.querySelectorAll('input[type="checkbox"][data-ovopt]').forEach(c => c.addEventListener('change', () => { S[c.dataset.ovopt] = c.checked; if (c.dataset.ovopt === 'fit') range(); paint(); }));
  q('[data-ovopt="fade"]').addEventListener('input', e => { S.fade = +e.target.value; paint(); });
  root.querySelectorAll('[data-ovrange]').forEach(el => el.addEventListener('change', () => {
    const [a, b] = S.sync === 'start' ? [0, D.round_time] : M.axis(S.before, S.after);
    const lo = Math.max(a, Math.min(b - 1, +q('[data-ovrange="lo"]').value || 0));
    const hi = Math.max(lo + 1, Math.min(b, +q('[data-ovrange="hi"]').value || 0));
    S.lo = lo; S.hi = hi;
    if (S.sync === 'hit') { S.before = lo; S.after = hi; }
    range(); paint();
  }));
  q('.ov-x').onclick = () => close();
  const onKey = e => {
    if (root.hidden) return;
    if (e.key === 'Escape') { close(); return; }
    if (e.key === ' ' && !e.target.closest('input, button, select')) { e.preventDefault(); pp.click(); }
  };
  document.addEventListener('keydown', onKey);

  function open(sp) {
    spec = sp;
    areas = sp.areas || [];
    M = overlayModel(sp.groups, decoded, D.hz, getComputedStyle(document.documentElement).getPropertyValue('--accent').trim() || undefined);
    (window.BRIEF_PLAYERS || []).forEach(p => { if (p !== API && p.playing) p.pause(); });
    q('.ov-title').textContent = sp.title;
    S.hover = S.solo = null; S.pick = sp.pick != null ? sp.pick : null; view.reset();
    S.sync = sp.sync || 'start';
    root.querySelectorAll('[data-ovsync]').forEach(x => x.classList.toggle('on', x.dataset.ovsync === S.sync));
    if (sp.utils != null) NADES.forEach(([k]) => { S[k] = !!sp.utils; q(`[data-ovopt="${k}"]`).checked = S[k]; });
    // one player followed (a row's `who`): the Team toggle is him, Teammates offered when the rows draw them
    const rows = (sp.groups || []).flatMap(gr => gr.rows || []), who = rows.find(r => r.who);
    q('[data-ovlab="team"]').textContent = who ? String(who.who) : 'Team';
    q('[data-ovchk="mates"]').hidden = !rows.some(r => r.who && r.mates);
    opener = document.activeElement;
    root.hidden = false;
    if (!opt.embedded) document.body.classList.add('ov-open');
    axis();
    if (sp.t != null) S.t = Math.max(S.lo, Math.min(S.hi, sp.t));
    drawList();
    paint();
    q('.ov-x').focus();
    if (!sp.paused) play();
  }
  function close() {
    S.playing = false;
    root.hidden = true;
    if (opt.embedded) { if (opt.onClose) opt.onClose(); return; }
    document.body.classList.remove('ov-open');
    if (opener && opener.focus) opener.focus();
  }
  const API = {
    open, close, play, pause, paint, reset: () => {},
    seek: t => { S.t = Math.max(S.lo, Math.min(S.hi, t)); paint(); },
    // more rounds' tracks have arrived (the app loads them as they come): the axis, the view and the list again
    refresh: () => {
      if (!M) return;
      const t = S.t;
      M.sync = S.sync; [S.lo, S.hi] = M.axis(S.before, S.after);
      range();
      S.t = Math.max(S.lo, Math.min(S.hi, t));
      drawList(); paint();
    },
    rows: () => (M ? M.rows : []),
    colours: () => (M ? M.rows.map(r => M.colour(r, S.col)) : []),
    dots: () => dots.slice(),
    show: (n, v) => { M.show(n, v); drawList(); paint(); },
    // the headless check: where it is, how many rounds and dots are on the radar, frames per second while playing
    state: () => ({ sync: S.sync, solo: S.solo, drawn: M ? drawn().length : 0, opp: hits.length - dots.length, ticks: root.querySelectorAll('.ov-tick').length, t: S.t, lo: S.lo, hi: S.hi, playing: S.playing, shown: M ? M.on.size : 0, dots: dots.length,
      open: !root.hidden, fps: S.frames / Math.max(1e-3, (performance.now() - S.since) / 1000) }),
  };
  const onImg = () => { view.reset(); paint(); };
  window.addEventListener('resize', repaint);
  img.addEventListener('load', onImg);
  API.destroy = () => {
    S.playing = false;
    window.removeEventListener('resize', repaint); img.removeEventListener('load', onImg);
    document.removeEventListener('keydown', onKey); document.removeEventListener('cv-regions', repaint);
  };
  return API;
}

// the formation, indicator and scouting pages: their one sheet, over the tracks they embed
(function () {
  'use strict';
  if (typeof document === 'undefined') return;
  const root = document.getElementById('ov'), T = window.BRIEF_TRACKS;
  if (!root || !T) return;
  window.OVERLAY = makeOverlay(root, T);
})();
