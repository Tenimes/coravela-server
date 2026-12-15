// Real playback (inlined by playmatch_page.py after the replay's renderer, src/viewer/static/radar_host.js's
// makeRadar around src/replay/radar.js): rounds as they happened, from the page's data block (playmatch_tracks.py):
// players every 1/hz s, interpolated between samples, grenades thrown, flying and going off at their real times, the
// round clock as in the game (src/clock.py). 1x by default, 2x on the button.
//   .live  (the archived coach brief's) a play's card: its canonical round on the round's own clock; its evidence rounds' Play buttons
//          ([data-watch]) load another round; it first shows the moment the play commits, and print shows that frame
//   .duo   two rounds side by side on one control, synced at where each one's play starts;
//          a repeat row ([data-pair]) loads its occurrences
(function () {
  'use strict';
  const el = document.getElementById('brief-tracks');
  if (!el) return;
  const D = JSON.parse(el.textContent);
  const RPX = 1024, MARGIN = 70, MIN_BOX = 360, LEAD = 2;      // a repeat starts this long before its play does
  const DPR = Math.max(window.devicePixelRatio || 1, 2);       // print needs the resolution a screen may not
  const players = [];

  // src/clock.py clock(): the time left, truncated to the second; after the plant, the time since it
  const mmss = s => { s = Math.max(0, Math.floor(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
  const clock = (t, plant) => plant != null && t - plant > D.plant_tol ? `${mmss(t - plant)} after plant` : mmss(D.round_time - t);

  const b64 = (s, T) => { const b = atob(s), u = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) u[i] = b.charCodeAt(i); return new T(u.buffer); };
  function decoded(key) {
    const r = D.rounds[key];
    if (!r || r.dec) return r;
    r.players.forEach(p => {
      p.X = Float32Array.from(b64(p.x, Int16Array), v => v / D.pos_scale);
      p.Y = Float32Array.from(b64(p.y, Int16Array), v => v / D.pos_scale);
      p.A = b64(p.a, Uint8Array);
      p.last = new Int32Array(p.A.length);                    // the last sample he was alive at (where he lies once dead)
      let k = -1; p.A.forEach((a, i) => { if (a) k = i; p.last[i] = k; });
    });
    const und = v => v == null ? undefined : v;
    r.utils = r.utils.map(u => ({ ...u, t0: und(u.t0), x0: und(u.x0), y0: und(u.y0), life: und(u.life),
      bounces: u.path.map(([x, y, t]) => ({ x, y, t })) }));
    r.dec = true;
    return r;
  }
  // the view: a square around where the team went in these rounds (between t0 and t1 of each), kept while it plays
  function box(spans) {
    let x0 = RPX, y0 = RPX, x1 = 0, y1 = 0;
    spans.forEach(([r, t0, t1]) => r.players.filter(p => p.team).forEach(p => p.A.forEach((a, i) => {
      if (!a || i / D.hz < t0 || i / D.hz > t1) return;
      x0 = Math.min(x0, p.X[i]); x1 = Math.max(x1, p.X[i]); y0 = Math.min(y0, p.Y[i]); y1 = Math.max(y1, p.Y[i]);
    })));
    if (x1 < x0) return [0, 0, RPX];
    const w = Math.min(RPX, Math.max(MIN_BOX, x1 - x0 + 2 * MARGIN, y1 - y0 + 2 * MARGIN));
    const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    return [Math.max(0, Math.min(RPX - w, cx - w / 2)), Math.max(0, Math.min(RPX - w, cy - w / 2)), w];
  }

  const img = new Image();
  const RADAR = makeRadar({ ctx: document.createElement('canvas').getContext('2d'), img, draw: () => players.forEach(p => p.paint()),
    icons: { util: D.icons || {} }, kind: {} });
  img.onload = () => players.forEach(p => p.paint());
  img.src = document.getElementById('radar').getAttribute('href');

  // a marker at a constant size on screen whatever the zoom: drawn around (0, 0) at 1/k of the world scale
  function at(g, px, py, k, fn) { g.save(); g.translate(px, py); g.scale(1 / k, 1 / k); fn(); g.restore(); }

  function drawPlayers(g, r, t, k) {
    const S = RADAR.SCALE, i = Math.max(0, Math.min(Math.floor(t * D.hz), r.n - 1)), f = Math.max(0, Math.min(1, t * D.hz - i));
    [...r.players].sort((a, b) => a.team - b.team).forEach(p => {      // the team on top
      const col = RADAR.SIDE_COL[p.side] || '#ccc';
      if (!p.A[i]) {
        const j = p.last[i];
        if (j >= 0 && t > 0) at(g, p.X[j] * S, p.Y[j] * S, k, () => RADAR.drawDead(0, 0, col));
        return;
      }
      const j = p.A[i + 1] ? i + 1 : i;
      const x = (p.X[i] + (p.X[j] - p.X[i]) * f) * S, y = (p.Y[i] + (p.Y[j] - p.Y[i]) * f) * S;
      at(g, x, y, k, () => {
        g.globalAlpha = p.team ? 1 : 0.75;
        RADAR.drawDisc(0, 0, col, '', { r: p.team ? 6 : 5, shadow: false });
        if (p.team) { g.save(); g.scale(0.85, 0.85); RADAR.drawNameTag({ name: p.name }, { wep: null }, 0, 8, col); g.restore(); }
        g.globalAlpha = 1;
      });
    });
  }
  // one round on one canvas at round time t, in the view [bx, by, bw] (radar px)
  function paintRound(cv, r, t, view) {
    const g = cv.getContext('2d'), w = cv.clientWidth || 300;
    if (cv.width !== Math.round(w * DPR)) { cv.width = Math.round(w * DPR); cv.height = Math.round(w * DPR); }
    const [bx, by, bw] = view, s = w / bw, k = s / RADAR.SCALE, S = RADAR.SCALE;
    g.setTransform(DPR, 0, 0, DPR, 0, 0);
    g.fillStyle = '#050505'; g.fillRect(0, 0, w, w);
    if (img.complete && img.naturalWidth) {
      const f = img.naturalWidth / RPX;
      g.drawImage(RADAR.mapTone(), bx * f, by * f, bw * f, bw * f, 0, 0, w, w);
    }
    g.setTransform(DPR * k, 0, 0, DPR * k, -bx * s * DPR, -by * s * DPR);
    RADAR.into(g, () => {
      RADAR.frame({ utils: r.utils, shots: [], tracks: [], wshort: [] }, t);
      RADAR.drawUtils();
      if (r.plant && t >= r.plant.t) at(g, r.plant.x * S, r.plant.y * S, k, () => RADAR.drawUtilMark('c4', 0, 0, RADAR.SIDE_COL.T, 8));
      drawPlayers(g, r, t, k);
    });
  }

  // the controls on an axis [lo, hi]; `paint(t)` draws the moment, `ready()` says what to show first
  function Controls(root, self) {
    const btn = root.querySelector('.pp'), speed = root.querySelector('.spd'), scrub = root.querySelector('input');
    Object.assign(self, { root, t: 0, lo: 0, hi: 1, playing: false, started: false, rate: 1, last: 0 });
    const tick = now => {
      if (!self.playing) return;
      self.t = Math.min(self.hi, self.t + (now - self.last) / 1000 * self.rate);
      self.last = now;
      if (self.t >= self.hi) self.playing = false;
      self.paint();
      if (self.playing) requestAnimationFrame(tick);
    };
    self.axis = (lo, hi, t) => { self.lo = lo; self.hi = hi; self.t = t; scrub.min = lo; scrub.max = hi; scrub.step = 1 / D.hz; };
    self.paint = () => { self.draw(self.t); scrub.value = self.t; btn.textContent = self.playing ? 'Pause' : 'Play'; btn.classList.toggle('playing', self.playing); };
    self.play = from => {
      self.t = from != null ? from : (self.t >= self.hi || !self.started ? self.lo : self.t);
      self.started = true; self.playing = true; self.last = performance.now(); requestAnimationFrame(tick);
    };
    self.pause = () => { self.playing = false; self.paint(); };
    btn.onclick = () => (self.playing ? self.pause() : self.play());
    speed.onclick = () => { self.rate = self.rate === 1 ? 2 : 1; speed.textContent = `${self.rate}x`; };
    scrub.oninput = () => { self.t = +scrub.value; self.started = true; self.paint(); };
    return self;
  }

  // the view a player draws: the user's pan and zoom over `base()` (radar px). Wheel zooms around the cursor, a drag
  // pans, double-click or the .fit button goes back to the whole view
  function Navigable(self, canvases, base) {
    self.user = null;
    self.view = () => self.user || base();
    const set = v => { const w = Math.max(64, Math.min(RPX, v[2])), m = w / 2;
      self.user = [Math.max(-m, Math.min(RPX - m, v[0])), Math.max(-m, Math.min(RPX - m, v[1])), w]; self.paint(); };
    canvases.forEach(cv => {
      cv.style.cursor = 'grab'; cv.style.touchAction = 'none';
      cv.addEventListener('wheel', e => {
        e.preventDefault();
        const [bx, by, bw] = self.view(), fx = e.offsetX / cv.clientWidth, fy = e.offsetY / cv.clientHeight;
        const w = Math.max(64, Math.min(RPX, bw * Math.exp(e.deltaY * 0.0015)));
        set([bx + fx * (bw - w), by + fy * (bw - w), w]);
      }, { passive: false });
      cv.addEventListener('pointerdown', e => {
        const x0 = e.clientX, y0 = e.clientY, v0 = self.view(), k = v0[2] / cv.clientWidth;
        cv.setPointerCapture(e.pointerId); cv.style.cursor = 'grabbing';
        const move = m => set([v0[0] - (m.clientX - x0) * k, v0[1] - (m.clientY - y0) * k, v0[2]]);
        const up = () => { cv.removeEventListener('pointermove', move); cv.style.cursor = 'grab'; };
        cv.addEventListener('pointermove', move);
        cv.addEventListener('pointerup', up, { once: true });
      });
      cv.addEventListener('dblclick', () => { self.user = null; self.paint(); });
    });
    const fit = self.root.querySelector('.fit');
    if (fit) fit.onclick = () => { self.user = null; self.paint(); };
    return self;
  }

  // a play's card: one round on its own clock
  function Card(root) {
    const self = Controls(root, {}), cv = root.querySelector('canvas');
    const clk = root.querySelector('.clk'), which = root.querySelector('.which'), canon = root.dataset.key;
    const at0 = +root.dataset.at || 0, c = decoded(canon), view = box([[c, 0, c.end]]);
    const buttons = root.closest('article').querySelectorAll('[data-watch]');
    const load = (key, t) => {
      self.r = decoded(key); self.axis(0, self.r.end, t);
      which.textContent = self.r.label + (key === canon ? '' : ' (evidence)');
      buttons.forEach(b => b.classList.toggle('on', b.dataset.watch === key));
    };
    self.draw = t => { paintRound(cv, self.r, t, view); clk.textContent = window.CV ? window.CV.moment(t, self.r.plant ? self.r.plant.t : null) : clock(t, self.r.plant ? self.r.plant.t : null); };
    buttons.forEach(b => { if (D.rounds[b.dataset.watch]) b.onclick = () => { load(b.dataset.watch, 0); self.play(0); }; });
    self.reset = () => { self.playing = false; self.started = false; load(canon, at0); self.paint(); };
    load(canon, at0);
    return self;
  }

  // the repeats: two rounds side by side, time counted from each one's play start
  function Duo(root) {
    const self = Controls(root, {}), panes = [...root.querySelectorAll('.pane')];
    const base = root.dataset.lead != null ? +root.dataset.lead : LEAD;    // a page may start its panes earlier
    let lead = base;                                                       // setPanes may start them earlier still
    const clk = root.querySelector('.ctl .clk'), rows = root.closest('section').querySelectorAll('[data-pair]');
    let occ = [], view = [0, 0, RPX], first = null;
    self.zero = root.dataset.zero || 'the start of the opening';     // what the shared clock's 0 is (a page sets it)
    const whole = root.dataset.fit === 'map';                 // the review page: the whole map, the user pans and zooms
    if (whole) Navigable(self, panes.map(p => p.querySelector('canvas')), () => view);
    const span = t => self.axis(-lead, Math.max(...occ.map(o => o.r.end - o.start)), t);
    const load = (row, t) => {
      lead = base;
      occ = JSON.parse(row.dataset.pair).filter(o => D.rounds[o.key]).slice(0, panes.length).map(o => ({ ...o, r: decoded(o.key) }));
      if (!occ.length) return false;
      const dur = Math.max(...occ.map(o => (o.end != null ? o.end : o.r.end) - o.start));
      view = whole ? [0, 0, RPX] : box(occ.map(o => [o.r, o.start, o.start + dur]));
      span(t == null ? 0 : t);
      rows.forEach(x => x.classList.toggle('on', x === row));
      return true;
    };
    self.draw = t => {
      panes.forEach((pane, n) => {
        const o = occ[n], cv = pane.querySelector('canvas');
        pane.style.visibility = o ? '' : 'hidden';
        if (!o) return;
        const rt = Math.max(0, Math.min(o.r.end, o.start + t));
        paintRound(cv, o.r, rt, self.view ? self.view() : view);
        pane.querySelector('.clk').textContent = window.CV ? window.CV.moment(rt, o.r.plant ? o.r.plant.t : null) : clock(rt, o.r.plant ? o.r.plant.t : null);
        pane.querySelector('.which').textContent = o.r.label;
      });
      clk.textContent = Math.abs(t) < 0.5 ? `at ${self.zero}` : `${window.CV ? window.CV.since(Math.abs(t)) : mmss(Math.abs(t))} ${t < 0 ? 'before' : 'after'} ${self.zero}`;
    };
    // pane n plays another round from `start` (s since freeze end), on the shared clock from each pane's start
    self.setPane = (n, key, start) => {
      if (!D.rounds[key] || !occ.length) return;
      occ[n] = { key, start, r: decoded(key) };
      lead = base;
      rows.forEach(x => x.classList.remove('on'));
      span(-lead); self.play(-lead);
    };
    // every pane at once ([{key, start}], as many as there are panes; the rest stay empty), each from `start` less
    // `from` s (default: the page's lead), all on the one clock: at 0 every pane is at its own start
    self.setPanes = (list, from) => {
      const next = list.filter(o => D.rounds[o.key]).slice(0, panes.length).map(o => ({ key: o.key, start: o.start, r: decoded(o.key) }));
      if (!next.length) return;
      occ = next; lead = from != null ? from : base;
      rows.forEach(x => x.classList.remove('on'));
      span(-lead); self.play(-lead);
    };
    self.occ = () => occ.map(o => ({ key: o.key, start: o.start }));
    self.has = key => !!D.rounds[key];                     // whether the page carries this round's track
    rows.forEach(row => { row.onclick = e => { if (e.target.closest('a')) return; if (load(row, -lead)) self.play(-lead); }; });
    first = [...rows].find(row => JSON.parse(row.dataset.pair).some(o => D.rounds[o.key]));
    self.reset = () => { self.playing = false; self.started = false; if (first) load(first, 0); self.paint(); };
    if (!first) { root.hidden = true; self.paint = () => {}; self.reset = () => {}; return self; }
    load(first, 0);
    return self;
  }

  document.querySelectorAll('.live').forEach(root => { if (D.rounds[root.dataset.key]) players.push(Card(root)); });
  document.querySelectorAll('.duo').forEach(root => players.push(Duo(root)));
  players.forEach(p => p.paint());
  window.addEventListener('resize', () => players.forEach(p => p.paint()));
  window.addEventListener('beforeprint', () => players.forEach(p => p.reset()));
  if (document.fonts) document.fonts.ready.then(() => players.forEach(p => p.paint()));
  window.BRIEF_PLAYERS = players;              // the headless check drives them
  // overlay.js draws many rounds on one radar with the same tracks and renderer (it joins `players` to be repainted)
  window.BRIEF_TRACKS = { D, decoded, radar: RADAR, img, RPX };
})();
