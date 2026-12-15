// The indicator page's round reviewer (review_rounds.py; inlined after the replay's renderer, radar_host.js around
// src/replay/radar.js, and round_decode.js): ONE round as the replay draws it: both teams with their view, health,
// name and weapon in hand, the grenades, shots, the bomb, the kill feed, the scorebug and the team lists with their
// gear. Its job is to check one round's sign and play, not to compare rounds. The rounds are embedded packed
// (#rv-rounds: gzip + base64 per round) and decoded only when shown. The page opens it with REVIEW.open({sign,
// sentence, lists: [{name, rows: [{key, label, st, buy, end, won, x, obs, subj, causes, board, span, spanLabel, op, places}]}], tab, j, paused}):
// the round starts INDICATOR_REVIEW_LEAD_SEC before its sign `x` (round seconds; without one, before its setup moment
// `st`; at `op` instead when the row has it); the sign (labelled with its words) and the setup moment are marked on the
// seek bar (a row's `span`, [t0, t1]: a timed event's span, a CT push or a T rotation's move, shaded under the bar,
// `spanLabel` its title); from the sign for
// INDICATOR_REVIEW_MARK_SEC the sign's people are ringed (obs: who perceived it, dashed white; subj: who gave it away,
// amber; by name). Previous / Next step through the list, the tabs switch lists. A round-history sign (a row's
// `causes`: the earlier rounds it is about, each {key, label, summary}) lists them above the radar, each with Play this
// round (it opens near its decisive moment: the plant, else the last kill) and Back; a sign from before the round (a
// row's `board`: {for, against, last: [[won, how]]}) shows the scoreboard line instead, and neither marks the seek bar.
// A page that includes the regions component (regions_layer.py: #cv-regions and regions_layer.js) gets its Regions
// toggle among the options: the region under the pointer and a row's `places` (region names: what the row is about,
// e.g. a push's from and to) shaded on the map's floor and named, under the players.
// A row's `hl` (src/report/highlights.py's items: the sign's grenade, kill, sighting, sound, a push's move) is drawn by
// highlight.js (makeHighlights, inlined before this script) and listed under the sign with jumps and Focus.
// A row's `marks` ([{t, label}], round seconds) are more labelled ticks on the seek bar (the app's replay); its `who`
// (a player's name or steamid) keeps him in his colours and draws his teammates grey. A row's `still` (the Ask chat's
// board on its inline map: a round of held frames, not of play) shows the map's whole floor (the square round its
// regions when the page has them, else the whole radar) instead of the box round the players, and keeps a flash's or an HE's landing marked (the replay's landing mark) from when it goes off to the next
// mark, since its burst is over in a moment and a held frame would show nothing.
// The markers (discs, names, rings, grenade and bomb marks) are drawn at the scale `mk` the replay page and the viewer
// zoom them by, here set by two custom properties on the reviewer's root: `--radar-marks` (times their size, default 1)
// and `--radar-label-min` (CSS px: they grow further while a name would be drawn smaller; default none). The theme
// sets the minimum for every page (config.RADAR_LABEL_MIN_PX); the Ask chat's inline map, the whole floor on a small
// canvas, also sets the scale (components/replay.css). `--radar-tags` (default 1) draws the name tags that many times
// the markers' size: the app's replay, its radar large, sets it under 1 for smaller names beside the same discs.
//
// Several rounds at once: open()'s `together` ({rows, sync, utils}) or together(rows, opt) draws those rows' rounds on
// the same radar as the round being checked, with the same markers, on its clock and seek bar: each on the round clock
// (sync 'start'), or shifted so its own setup moment `st` falls on the checked round's (sync 'hit'). Their discs are
// smaller, the scouted team's numbered 1-5 by name, the opponents grey (players()); colour() tells the rounds apart by colour (a colour
// per round, per buy or per ending: round_colours.js, the opponents dimmer) instead of the sides' colours. Only the
// checked round has name tags, kill feed, shots and highlights; another round's player is named under the pointer,
// and a click on a player calls onPick(row) (on nothing: onPick(null)); solo(keys) draws only some rounds of the set,
// within(box) names the rounds with a player inside a rectangle. Past config.REVIEW_LIGHT_ROUNDS rounds the markers are drawn light (radar.js
// drawBody's look) and without trails. The map (and the regions, when on) is painted once per view and size on a
// canvas of its own under the players' canvas, not every frame.
//
// makeReviewer(root, {config, source, radar, radarLower, rates, onFrame, onPick, hud}) builds one reviewer in `root` (its data-* as reviewer()
// writes them): `config` is page_config(), `source` where the rounds come from ({has(key), blob(key) -> its gzip +
// base64, or a promise of it, names(key)? -> {side: name} over the demo's team names}), `radar` the radar image's URL, `radarLower` the lower floor's of a two-floor map (without it such a map is one radar, as before); `rates` the speeds offered (default 0.5, 1, 2),
// `onFrame(round, t)` called after every frame drawn (the app's replay draws its team panels and timeline from it); `hud: false` leaves the team lists under the radar unbuilt (the app has its own panels). This page boots one from #rv / #rv-rounds as window.REVIEW; the app's
// replay (src/app/static/components/replay.js) builds its own over rounds it fetches.
function makeReviewer(root, opt) {
  'use strict';
  const C = opt.config, SRC = opt.source;
  const LEAD = +root.dataset.lead, MARK = +root.dataset.mark, TRAIL = +root.dataset.trail, WORD = root.dataset.moment;
  const DPR = Math.min(Math.max(window.devicePixelRatio || 1, 1), 2), RPX = 1024;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const mmss = s => { s = Math.max(0, Math.floor(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };   // src/clock.py
  const ACCENT = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim() || '#ffc107';
  const S = { spec: null, tab: 0, j: 0, t: 0, hi: 1, playing: false, rate: 1, last: 0, kills: true, bomb: true, utils: true, opp: true,
    names: true, mates: true, solo: null, uhide: null, view: [0, 0, RPX], base: [0, 0, RPX], frames: 0, since: 0, detour: null, token: 0, mk: 1, tog: null, co: [], col: 'side', light: null, shown: {},
    lv: null, panes: 1 };      // lv: the floor of the radar being drawn (null: one radar); panes: the radars side by side
  let row = null, cur = null, R = null, drawn = 0;      // row: the round being checked; cur: the one on the radar (R)
  // several rounds at once (module comment): past LIGHT rounds the light markers; a round not lit, or the other side
  // when the rounds are told apart by colour, at these opacities; the palette's colour of a row
  const LIGHT = +root.dataset.light || 4, FADE = +root.dataset.fade || 0.25, OPP_ALPHA = 0.5, FROM = +root.dataset.from || -LEAD;
  const PAL_ACCENT = /^#[0-9a-f]{6}$/i.test(ACCENT) ? ACCENT : '#ffc107', PAL = typeof ovPalette === 'function' ? ovPalette(PAL_ACCENT) : [];

  const toggle = (k, w) => `<label class="chk"><input type="checkbox" data-rvopt="${k}" ${S[k] ? 'checked' : ''}>${w}</label>`;
  root.innerHTML = `<div class="seg rv-tabs" role="tablist" aria-label="Which rounds"></div>` +
    `<div class="rv-head"><button type="button" class="lr" data-rvstep="-1">Previous</button><div class="rv-what">` +
    `<b class="rv-round"></b> <span class="rv-facts dim"></span> <span class="rv-pos faint"></span></div>` +
    `<button type="button" class="lr" data-rvstep="1">Next</button></div><p class="rv-sign"></p><div class="rv-cause" hidden></div><div class="rh" hidden></div>` +
    `<div class="rv-map radar-square"><div class="scorebug" id="scorebug"><span class="sb-team ct"></span><b class="sb-score ct"></b>` +
    `<span class="sb-mid"><b class="sb-clock"></b><small class="sb-round"></small></span><b class="sb-score t"></b><span class="sb-team t"></span></div>` +
    `<canvas class="rv-cv" role="img" aria-label="The round on the radar"></canvas><div class="kill-feed" id="killFeed"></div>` +
    `<span class="rv-floor" hidden>Upper</span><span class="rv-floor rv-floor-r" hidden>Lower</span></div>` +
    `<div class="ov-ctl"><button type="button" class="pp">Play</button><span class="clk num"></span>` +
    `<span class="ov-scrub"><input type="range" step="0.05" aria-label="Round time"><span class="ov-ticks"></span></span>` +
    `<span class="seg" role="group" aria-label="Speed">` +
    (opt.rates || [0.5, 1, 2]).map(String).map(r => `<button type="button" data-rvrate="${r}" class="${r === '1' ? 'on' : ''}">${r}x</button>`).join('') +
    `</span></div><div class="ov-opts">${toggle('kills', 'Kill feed')}${toggle('bomb', 'Bomb')}${toggle('utils', 'Grenades')}${toggle('opp', 'Opponents')}` +
    `${document.getElementById('cv-regions') ? '<span data-cv-regions></span>' : ''}</div>` +
    `<div class="rv-label" hidden></div><div class="rv-teams"><div class="hud" id="hudCT"></div><div class="hud" id="hudT"></div></div>` +
    `<p class="rv-legend faint">At the sign, a dashed white ring marks who noticed it and an amber ring who gave it away.</p>`;
  const q = s => root.querySelector(s);
  if (window.CV_REGIONS) window.CV_REGIONS.mount(root);           // else regions_layer.js mounts it when it loads
  const repaint = () => { S.bgKey = ''; paint(); };
  document.addEventListener('cv-regions', repaint);
  // the names on the radar are drawn in the page's font: a paused radar drawn before it loaded is drawn again with it
  if (document.fonts) document.fonts.addEventListener('loadingdone', repaint);
  const cv = q('canvas.rv-cv'), g = cv.getContext('2d'), bg = document.createElement('canvas'), b2 = bg.getContext('2d'), scrub = q('.ov-scrub input'), clk = q('.ov-ctl .clk'), pp = q('.ov-ctl .pp');
  // held, not looked up: a page may move the seek bar out of the root (the app's replay docks it under the radar), and a
  // lookup that then found nothing threw in marks() and left a new round undrawn until the next paint
  const ticks = q('.ov-scrub .ov-ticks');
  const img = new Image();
  // a two-floor map's lower radar (opt.radarLower), fetched when the first round with two floors is shown
  const lower = opt.radarLower ? new Image() : null;
  const RADAR = makeRadar({ ctx: g, img, lower, root, draw: () => paint(), icons: C.icons || {}, kind: C.kind || {}, bombSec: C.bomb_sec,
    fmtClock: t => mmss(C.round_time - t) });
  img.onload = repaint;
  if (lower) lower.onload = () => { S.lowTone = null; repaint(); };
  const HL = typeof makeHighlights === 'function' ? makeHighlights(Object.assign({ radar: RADAR, ctx: () => g, accent: ACCENT,
    clock: t => (window.CV ? window.CV.moment(t, R && R.plant) : `${mmss(C.round_time - t)} left`), seek: t => seek(t),
    redraw: () => paint(), level: () => S.lv }, C.hl || {})) : null;
  img.src = opt.radar;

  // ── the rounds, decoded once each when first shown ────────────────────────────────────────────────────────────
  const decoded = new Map();
  async function getRound(key) {
    if (decoded.has(key)) return decoded.get(key);
    const blob = SRC.has(key) ? await SRC.blob(key) : null;
    if (!blob) return null;
    if (decoded.has(key)) return decoded.get(key);
    const bin = Uint8Array.from(atob(blob), c => c.charCodeAt(0));
    const text = await new Response(new Blob([bin]).stream().pipeThrough(new DecompressionStream('gzip'))).text();
    const r = decodeRound(JSON.parse(text), C.pos_scale, C.wshort);
    if (SRC.names) Object.assign(r.teams || (r.teams = {}), SRC.names(key) || {});   // the app's name for its team, not the demo's clan name
    const roster = SRC.roster && SRC.roster(key);      // the team's own players' steamids (the app's roster), when known
    if (roster && roster.length) r.roster = new Set(roster.map(String));
    r.players.forEach(p => { p.LAST = new Int32Array(p.FL.length); let k = -1; p.FL.forEach((f, i) => { if (f & 1) k = i; p.LAST[i] = k; }); });
    decoded.set(key, r);
    return r;
  }
  // a square around where both teams went (radar px)
  function box(r) {
    let x0 = RPX, y0 = RPX, x1 = 0, y1 = 0;
    r.players.forEach(p => p.FL.forEach((f, i) => {
      if (!(f & 1)) return;
      x0 = Math.min(x0, p.X[i]); x1 = Math.max(x1, p.X[i]); y0 = Math.min(y0, p.Y[i]); y1 = Math.max(y1, p.Y[i]);
    }));
    if (x1 < x0) return [0, 0, RPX];
    const w = Math.min(RPX, Math.max(480, x1 - x0 + 120, y1 - y0 + 120)), cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    return [Math.max(0, Math.min(RPX - w, cx - w / 2)), Math.max(0, Math.min(RPX - w, cy - w / 2)), w];
  }
  // a square round the map's floor: its regions (regions_layer.js), with a margin; the whole radar without them
  const FLOOR_MARGIN = 28;
  function floor() {
    const rs = (window.CV_REGIONS && window.CV_REGIONS.regions) || [];
    let x0 = RPX, y0 = RPX, x1 = 0, y1 = 0;
    rs.forEach(r => (r.p || []).forEach(([x, y]) => { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }));
    if (x1 <= x0) return [0, 0, RPX];
    const w = Math.min(RPX, Math.max(x1 - x0, y1 - y0) + 2 * FLOOR_MARGIN), cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    return [Math.max(0, Math.min(RPX - w, cx - w / 2)), Math.max(0, Math.min(RPX - w, cy - w / 2)), w];
  }
  // the sign's people as player slots of the round: obs (perceived it), subj (gave it away)
  function people(r) {
    const by = new Map(R.players.map(p => [p.name, p.slot])), out = new Map();
    (r.subj || []).forEach(n => { if (by.has(n)) out.set(by.get(n), 'subj'); });
    (r.obs || []).forEach(n => { if (by.has(n)) out.set(by.get(n), 'obs'); });
    return out;
  }
  const lit = () => cur && cur.x != null && S.t >= cur.x - 0.5 && S.t <= cur.x + MARK;   // the sign's people ringed now

  // ── a frame: the map once (backdrop), over it the replay's renderer, then the reviewer's rings ────────────────
  // A two-floor map (the round's `floors` 2, with the page's lower radar) is two radars side by side, the upper floor
  // left and the lower right, on one view: each player, grenade, bomb and highlight is drawn on the radar of his floor
  // at that moment (S.lv while one is drawn), so a player who changes floor moves from one to the other.
  const levels = () => (R && R.floors === 2 && lower ? [0, 1] : [null]);
  const onFloor = (p, i) => S.lv == null || (p.LV ? p.LV[i] : 0) === S.lv;
  // round Rx as the radar of floor lv sees it (radar.js draws R's utils and shots): built once per round and floor
  function floorView(Rx, lv) {
    if (lv == null || Rx.floors !== 2) return Rx;
    if (!Rx._floor) {
      const shotLv = ([t, slot]) => { const p = Rx.bySlot[slot]; return p && p.LV ? p.LV[RADAR.findIdx(Rx.T, t)] : 0; };
      Rx._floor = [0, 1].map(l => Object.assign({}, Rx, { utils: Rx.utils.filter(u => (u.lv || 0) === l),
        shots: Rx.shots.filter(s => shotLv(s) === l) }));
    }
    return Rx._floor[lv];
  }
  // the canvas as wide as its box, as high as one radar; the floors' captions shown with two
  function size(n) {
    const w = S.w || (S.w = cv.clientWidth || 300), pw = w / n;
    if (S.panes !== n) {
      S.panes = n; S.bgKey = '';
      q('.rv-map').classList.toggle('rv-two', n === 2);
      root.querySelectorAll('.rv-floor').forEach(el => { el.hidden = n !== 2; });
    }
    if (cv.width !== Math.round(w * DPR) || cv.height !== Math.round(pw * DPR)) { cv.width = Math.round(w * DPR); cv.height = Math.round(pw * DPR); }
    return pw;
  }
  // the toned radar of a floor (null while its image is not in)
  function tone(lv) {
    if (lv !== 1) return img.complete && img.naturalWidth ? RADAR.mapTone() : null;
    if (!lower.src) lower.src = opt.radarLower;
    if (!(lower.complete && lower.naturalWidth)) return null;
    return S.lowTone || (S.lowTone = RADAR.toneImage(lower));
  }
  // the toned radars, the view's area names (spec.areas: [{name, px}], on the upper floor) and, when on, the regions:
  // painted when the size, the view, the images or the regions change, never per frame
  function backdrop(w, k, lvs) {
    const reg = !!(window.CV_REGIONS && window.CV_REGIONS.on), names = (S.spec && S.spec.areas) || [];
    const tones = lvs.map(tone);
    const key = `${w}|${S.view}|${tones.map(x => !!x)}|${reg ? `${S.regV || 0}|${(cur && cur.places) || ''}` : ''}|${names.length}`;
    if (key === S.bgKey) return;
    S.bgKey = key;
    if (bg.width !== cv.width || bg.height !== cv.height) { bg.width = cv.width; bg.height = cv.height; }
    b2.setTransform(1, 0, 0, 1, 0, 0);
    b2.fillStyle = '#050505'; b2.fillRect(0, 0, bg.width, bg.height);
    lvs.forEach((lv, j) => {
      b2.save();
      b2.beginPath(); b2.rect(j * w * DPR, 0, w * DPR, w * DPR); b2.clip();
      backPane(w, k, lv, j, tones[j], lv ? [] : names, reg);
      b2.restore();
    });
  }
  // one radar of the backdrop, at x = j * w
  function backPane(w, k, lv, j, toned, names, reg) {
    const [bx, by, bw] = S.view, s = w / bw, x0 = j * w;
    b2.setTransform(DPR, 0, 0, DPR, x0 * DPR, 0);
    if (toned) { const f = toned.width / RPX; b2.drawImage(toned, bx * f, by * f, bw * f, bw * f, 0, 0, w, w); }
    b2.font = `600 ${Math.round(Math.max(10, Math.min(13, w / 60)))}px Inter, system-ui, sans-serif`;
    b2.textAlign = 'center'; b2.textBaseline = 'middle'; b2.lineJoin = 'round';
    names.forEach(a => {
      const x = (a.px[0] - bx) * s, y = (a.px[1] - by) * s;
      if (x < 0 || y < 0 || x > w || y > w) return;
      b2.lineWidth = 3; b2.strokeStyle = 'rgba(0, 0, 0, 0.85)'; b2.strokeText(a.name, x, y);
      b2.fillStyle = 'rgba(255, 255, 255, 0.62)'; b2.fillText(a.name, x, y);
    });
    b2.setTransform(DPR * k, 0, 0, DPR * k, (x0 - bx * s) * DPR, -by * s * DPR);       // radar.js's logical units
    if (!toned) RADAR.into(b2, () => RADAR.mapMissing(1 / k));
    if (reg) window.CV_REGIONS.draw(RADAR, b2, 1 / k, cur && cur.places, lv);
  }
  function paint() {
    if (!R) return;
    const lvs = levels(), w = size(lvs.length), [, , bw] = S.view, s = w / bw, k = s / RADAR.SCALE, t = S.t;
    S.mk = markScale(k); S.k = k;
    S.tagMk = tagScale(k);
    backdrop(w, k, lvs);
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.drawImage(bg, 0, 0);
    drawn = 0; S.others = 0; S.bodies = []; S.hidden = 0;
    lvs.forEach((lv, j) => pane(lv, j, w, k, t));
    S.lv = null;
    RADAR.frame(R, t);                 // the kill feed, scorebug and team lists read the whole round
    hud(t);
    S.frames += 1;
    if (opt.onFrame) opt.onFrame(R, t);
  }
  // one radar (floor lv, at x = j * w, cut to its square): the other rounds, then the checked one, then the names
  function pane(lv, j, w, k, t) {
    const [bx, by, bw] = S.view, s = w / bw;
    S.lv = lv; S.pane = j;
    g.save();
    g.setTransform(1, 0, 0, 1, 0, 0); g.beginPath(); g.rect(j * w * DPR, 0, w * DPR, w * DPR); g.clip();
    g.setTransform(DPR * k, 0, 0, DPR * k, (j * w - bx * s) * DPR, -by * s * DPR);
    const co = S.solo ? S.co.filter(c => S.solo.has(c.row.key)) : S.co, many = co.length > 0, light = co.length + 1 > LIGHT;
    S.flat = co.length + 1 >= FLAT;
    let named = null;
    co.forEach(c => { if (t + c.off <= c.R.t1 + 0.5) named = other(c, Math.max(0, t + c.off), light) || named; });
    RADAR.frame(floorView(R, lv), t);
    if (S.utils) RADAR.drawUtils(S.uhide);
    if (S.bomb) bombMarks(R, t);
    if (S.utils && cur && cur.still) landed(t);
    RADAR.drawShots();
    if (HL) HL.under(t, S.mk);
    g.globalAlpha = dim(cur);
    const { tags, bodies, hover } = players(R, cur, t, { ringed: lit() ? people(cur) : null, tags: true, num: many && cur.n != null ? cur.n + 1 : null });
    named = named || hover;
    g.globalAlpha = 1;
    if (HL) HL.over(t, S.mk);
    // names off: only the player under the pointer is named
    if (S.names) names(tags, bodies, named); else names([], [], named || tags.find(x => x.id === S.hover));
    g.restore();
  }
  // another round of the set at its own time, under the checked one: its bomb, players and (on request) grenades,
  // the players its highlights name ringed; returns the name tag of its player under the pointer
  function other(c, tc, light) {
    RADAR.frame(floorView(c.R, S.lv), tc);
    g.globalAlpha = dim(c.row);
    if (S.utils && S.tog && S.tog.utils) RADAR.drawUtils(S.uhide);
    if (S.bomb) bombMarks(c.R, tc);
    const on = new Set((c.row.lit || []).filter(h => tc >= h.t0 - 0.5 && tc <= h.t1 + MARK).flatMap(h => h.names));
    const ringed = on.size ? new Map(c.R.players.filter(p => on.has(p.name)).map(p => [p.slot, 'obs'])) : null;
    const tag = players(c.R, c.row, tc, { ringed, light, num: c.row.n + 1, flat: S.flat }).hover;
    g.globalAlpha = 1;
    return tag;
  }
  // what the page shows beside the radar: written when it changes, not every frame (a text set again is laid out again)
  function hud(t) {
    const D = S.shown, tick = `${Math.floor(t * 2)}|${t >= R.t1}`;
    if (D.kills !== S.kills) { q('#killFeed').hidden = !S.kills; D.kills = S.kills; }
    if (S.kills) RADAR.updateKillFeed();
    if (D.tick !== tick || D.R !== R) {
      D.tick = tick; D.R = R;
      RADAR.updateScorebug();
      const pt = R.plant != null ? R.plant : null;
      clk.textContent = window.CV ? window.CV.moment(t, pt) : pt != null && t - pt > C.plant_tol ? `${mmss(t - pt)} after the plant` : `${mmss(C.round_time - t)} left`;
    }
    if (opt.hud !== false) RADAR.updateRoster();
    if (D.t == null || Math.abs(D.t - t) >= Math.max(0.04, S.hi / 1000)) { scrub.value = t; D.t = t; }
    if (D.playing !== S.playing) { D.playing = S.playing; pp.textContent = S.playing ? 'Pause' : 'Play'; pp.classList.toggle('playing', S.playing); }
  }
  // the markers' scale (module comment): `--radar-marks`. The names' scale: `--radar-tags` times it, or more while a
  // name (radar.js draws it TAG_UNITS high, in logical units, each `k` CSS px on screen) would be under
  // `--radar-label-min` CSS px. Only the names grow on a small radar: grown discs covered a small map
  const TAG_UNITS = 10, UTIL_MARK = 13;     // radar.js nameTagSize's font, drawUtilMark's default radius
  function markScale(k) {
    if (!S.markVars) {         // read once per round shown (a page sets them before it opens one), not every frame
      const cs = getComputedStyle(root), num = (v, d) => { const x = parseFloat(cs.getPropertyValue(v)); return Number.isFinite(x) ? x : d; };
      S.markVars = [num('--radar-marks', 1), num('--radar-label-min', 0), num('--radar-tags', 1)];
    }
    return S.markVars[0];
  }
  function tagScale(k) {
    return Math.max(S.mk * S.markVars[2], S.markVars[1] / (TAG_UNITS * k));
  }
  // draw fn's marker round (x, y) at the markers' scale
  function around(x, y, fn) { g.save(); g.translate(x, y); g.scale(S.mk, S.mk); g.translate(-x, -y); fn(); g.restore(); }
  // the name tags, after every marker and ring so none hides one: a tag that has no clear spot (players stacked) is
  // left out, and shown while the pointer is on its player; `extra`: another round's player under the pointer
  const NAME_CLEAR = 15;          // logical units kept clear round a marker (its disc and rim)
  function names(tags, bodies, extra) {
    // the tags at their own scale (tagScale); the square kept clear round each marker stays the markers'
    const mk = S.tagMk || S.mk;
    const left = RADAR.placeTags(tags, bodies, mk, NAME_CLEAR * S.mk / mk), t = left.find(x => x.id === S.hover) || extra;
    if (t) {
      if (t.R) RADAR.frame(t.R, t.t);           // its weapon's icon is its own round's
      g.save(); g.translate(t.px + t.spots[0][0] * mk, t.py + t.spots[0][1] * mk); g.scale(mk, mk); t.draw(0, 0); g.restore();
      if (t.R) RADAR.frame(R, S.t);
    }
    S.hidden += left.length;
  }
  // a round not lit while another is (light(): the pointer on a round of the list) is drawn faint
  const dim = rx => (S.light != null && (!rx || rx.key !== S.light) ? FADE : 1);
  // the rounds told apart by colour (colour(): 'round', 'buy', 'end'; null: the sides' colours, the default); a round
  // shown alone (solo) is drawn in the sides' colours, as one round, but keeps its colour in the page's lists
  const tint = rx => (S.solo && S.solo.size === 1 ? null : hueOf(rx));
  function hueOf(rx) {
    if (!rx || S.col === 'side' || !S.co.length) return null;
    if (S.col === 'round') return rx.medoid ? PAL_ACCENT : PAL[(rx.n || 0) % PAL.length] || null;
    const by = typeof OV_BY === 'object' && OV_BY[S.col];
    return by ? (by[S.col === 'end' ? (rx.end === 'A' || rx.end === 'B' ? rx.end : 'none') : rx.buy] || ['#e6e8eb'])[0] : null;
  }
  // every player of round Rx (row rx) at t as the replay draws him (view cone, disc with health, his number or with
  // o.num the round's; o.tags: a name tag with the weapon in hand), the bomb carrier in the bomb's colour, the dead
  // where they fell, a short trail (not with o.light). A row's `who` (a name or steamid): he keeps his colours, his
  // teammates are drawn grey (not at all with the row's `mates: false`); follow() sets another player (null:
  // nobody) over the row's until the next list
  const MATE = '#9aa3ad';
  // several rounds at once (o.num set): smaller discs; the scouted team's players numbered 1-5 by NAME, the same in
  // every round (PNUM: first seen, in name order; numbers() for the page's legend), the round told by the colour; the
  // opponents (other people each round, so a number would mean nothing) small grey dots without a number. A player
  // followed (`who`) stands out: a larger disc, ringed white; his teammates small, grey, unnumbered (none with the
  // `mates` layer off)
  // no view cones all at once (dozens of them hid the map); a followed player's teammates faint (MATE_ALPHA), so he stands out
  const MANY_R = 6, OPP_R = 3.5, WHO_R = 8.5, OPP_COL = '#8a9099', MATE_ALPHA = 0.3;
  // many rounds at once (FLAT or more on the radar) the discs are flat (no health shade, no rim) and numbered only where
  // the number is readable (NUM_MIN_PX CSS px of radius) or for the player followed: ~1,400 full discs a frame lagged
  const FLAT = +root.dataset.flat || 12, NUM_MIN_PX = 5;
  const PNUM = new Map();
  let NUMBERED = new WeakSet();
  // every player of the team in round Rx numbered as soon as the round joins the set, not when first drawn (one dead or
  // on the other floor is still in the Players list); with the team's roster known only its players: a coach or
  // caster the demo lists with the team (xDizz, on both teams in turn) is no player of theirs
  function numberTeam(Rx, rx) {
    if (!Rx || !rx || !rx.side || NUMBERED.has(Rx)) return;
    NUMBERED.add(Rx);
    Rx.players.filter(q => q.side === rx.side && (!Rx.roster || Rx.roster.has(String(q.steamid)))).map(q => q.name).sort((a, b) => String(a).localeCompare(String(b)))
      .forEach(n => { if (!PNUM.has(n)) PNUM.set(n, PNUM.size + 1); });
  }
  function pnum(Rx, rx, p) {
    numberTeam(Rx, rx);
    return PNUM.has(p.name) ? String(PNUM.get(p.name)) : '';
  }
  function players(Rx, rx, t, o) {
    if (o.num != null) numberTeam(Rx, rx);
    const dots = [];
    const SC = RADAR.SCALE, tags = [], bodies = [], base = g.globalAlpha, hue = tint(rx);
    const w = S.follow !== undefined ? S.follow : rx && rx.who;
    const who = w != null ? Rx.players.find(p => p.name === w || p.steamid === w) : null;
    let hover = null;
    Rx.tracks.forEach((tr, n) => {
      const p = Rx.players[n], opp = !!(rx && rx.side) && p.side !== rx.side, mate = !!who && p !== who && p.side === who.side;
      if ((opp && !S.opp) || (mate && (rx.mates === false || !S.mates))) return;
      // several rounds: a followed player's teammates keep their round's colour (only their size and number go)
      const i = RADAR.findIdx(tr.t, t), sm = RADAR.sampleTrack(tr, t), side = mate && !(o.num != null && hue) ? MATE : hue || RADAR.SIDE_COL[p.side];
      const col = S.bomb && (p.FL[i] & 16) ? RADAR.BOMB_COL : side;
      g.globalAlpha = base * (hue && opp ? OPP_ALPHA : o.num != null && mate ? MATE_ALPHA : 1);
      if (!sm.alive) {
        const j = p.LAST[i];
        // where he fell is part of the kills: the Kill feed filter off leaves out the crosses too
        if (S.kills && j >= 0 && t > 0 && onFloor(p, j)) { const x = p.X[j] * SC, y = p.Y[j] * SC; around(x, y, () => RADAR.drawDead(x, y, o.num != null && opp ? OPP_COL : side)); }
        return;
      }
      if (!onFloor(p, i)) return;
      // several rounds: the opponents are bare grey dots, no trail (it was drawn in their round's colour)
      if (!o.light && !(o.num != null && opp)) trail(Rx, p, i, sm, t, side);
      const px = sm.x * SC, py = sm.y * SC, id = o.tags ? p.slot : `${rx.key}|${p.slot}`;
      if (o.num != null && opp) dots.push(px, py);       // drawn together after the loop (one path, one fill)
      else if (o.num != null && o.flat) flatDisc(px, py, col, mate ? '' : pnum(Rx, rx, p), mate ? OPP_R + 1 : p === who ? WHO_R : MANY_R, p === who);
      else if (o.num != null) around(px, py, () => {
        RADAR.drawDisc(px, py, col, mate ? '' : pnum(Rx, rx, p), { r: mate ? OPP_R + 1 : p === who ? WHO_R : MANY_R, hp: sm.hp || 0,
          duck: sm.duck, rad: -sm.yaw * Math.PI / 180, shadow: !o.light });
        if (p === who) { g.beginPath(); g.arc(px, py, WHO_R + 2, 0, Math.PI * 2); g.strokeStyle = '#ffffff'; g.lineWidth = 1.6; g.stroke(); }
      });
      else around(px, py, () => RADAR.drawBody(px, py, sm, col, p.slot.replace(/^(CT_|T_)/, ''), 36, { light: !!o.light }));
      if (o.ringed && o.ringed.has(p.slot)) ring(px, py, o.ringed.get(p.slot));
      S.bodies.push({ id, x: px, y: py, row: rx, pane: S.pane });
      drawn += 1; S.others += opp ? 1 : 0;
      // several rounds: name tags for the scouted team only (an opponent, or a followed player's teammate, under the pointer)
      const tagged = o.tags && !(o.num != null && (opp || mate));
      if (!tagged && id !== S.hover) return;
      const held = { wep: sm.wep }, sz = RADAR.nameTagSize(tr, held);
      const tag = { id, px, py, w: sz.w, h: sz.h, spots: RADAR.spots(sz.w, sz.h), draw: (cx, top) => RADAR.drawNameTag(tr, held, cx, top, col) };
      if (tagged) { tags.push(tag); bodies.push([px, py]); } else hover = Object.assign(tag, { R: Rx, t });
    });
    g.globalAlpha = base * (hue ? OPP_ALPHA : 1);
    oppDots(dots);
    g.globalAlpha = base;
    return { tags, bodies, hover };
  }
  // the opponents' grey dots of one round as one path: one fill for all of them, not a save / fill / restore each
  function oppDots(xy) {
    if (!xy.length) return;
    const r = OPP_R * S.mk;
    g.beginPath();
    for (let i = 0; i < xy.length; i += 2) { g.moveTo(xy[i] + r, xy[i + 1]); g.arc(xy[i], xy[i + 1], r, 0, Math.PI * 2); }
    g.fillStyle = OPP_COL; g.fill();
    g.lineWidth = 0.9 * S.mk; g.strokeStyle = '#0b0d10'; g.stroke();     // a dark rim: grey on the grey map
  }
  // a flat disc (many rounds): its colour, the number only where readable or for the followed player (white ring)
  function flatDisc(px, py, col, num, r0, who) {
    const r = r0 * S.mk;
    g.beginPath(); g.arc(px, py, r, 0, Math.PI * 2); g.fillStyle = col; g.fill();
    if (who) { g.beginPath(); g.arc(px, py, r + 2 * S.mk, 0, Math.PI * 2); g.strokeStyle = '#ffffff'; g.lineWidth = 1.6 * S.mk; g.stroke(); }
    if (!num || (!who && r * S.k < NUM_MIN_PX)) return;
    g.fillStyle = '#0b0d10'; g.font = `800 ${Math.round(r * 10 / 9)}px ${RADAR.THEME_FONT}`;
    g.textAlign = 'center'; g.textBaseline = 'middle';
    g.fillText(num, px, py + 0.5);
  }
  function trail(Rx, p, i, sm, t, col) {
    const SC = RADAR.SCALE, i0 = RADAR.findIdx(Rx.T, t - TRAIL);
    g.beginPath();
    let on = false;
    for (let k = i0; k <= i; k++) {
      if (!(p.FL[k] & 1) || !onFloor(p, k)) { on = false; continue; }     // the other floor's part is on its radar
      if (on) g.lineTo(p.X[k] * SC, p.Y[k] * SC); else { g.moveTo(p.X[k] * SC, p.Y[k] * SC); on = true; }
    }
    if (!on) return;
    g.lineTo(sm.x * SC, sm.y * SC);
    g.strokeStyle = RADAR.hexA(col, 0.45); g.lineWidth = 2; g.lineJoin = g.lineCap = 'round'; g.stroke();
  }
  // who perceived the sign (dashed white) or gave it away (amber), round his marker
  function ring(px, py, kind) {
    g.save();
    g.lineWidth = 2.4 * S.mk; g.strokeStyle = kind === 'obs' ? '#ffffff' : ACCENT;
    if (kind === 'obs') g.setLineDash([4 * S.mk, 3 * S.mk]);
    g.beginPath(); g.arc(px, py, 21 * S.mk, 0, Math.PI * 2); g.stroke();
    g.restore();
  }
  // the bomb of round Rx lying dropped, planted (T colour) or defused (CT colour), as the replay marks it
  function bombMarks(Rx, t) {
    const SC = RADAR.SCALE;
    (Rx.c4 || []).forEach(c => {
      if (!c.at || t < c.t0 || (c.t1 != null && t > c.t1 && c.type !== 'planted') || (S.lv != null && (c.lv || 0) !== S.lv)) return;
      const defused = c.type === 'planted' && c.t1 != null && t >= c.t1 && Rx.winner === 'CT';
      const col = c.type === 'dropped' ? RADAR.BOMB_COL : defused ? RADAR.SIDE_COL.CT : RADAR.SIDE_COL.T;
      RADAR.drawUtilMark('c4', c.at[0] * SC, c.at[1] * SC, col, (c.type === 'planted' ? 10 : 8) * S.mk);
    });
  }

  // a still row's flashes and HEs: each landing marked from its burst to the next mark of the row (module comment)
  function landed(t) {
    const SC = RADAR.SCALE, ends = (cur.marks || []).map(m => m.t).sort((a, b) => a - b);
    (floorView(R, S.lv).utils || []).forEach(u => {
      if ((u.type !== 'flash' && u.type !== 'he') || t < u.t || (S.uhide && S.uhide.has(u.type))) return;
      const until = ends.find(x => x > u.t + 1e-6);
      if (until == null || t < until) RADAR.drawUtilMark(u.type, u.x * SC, u.y * SC, RADAR.SIDE_COL[u.side] || RADAR.UTIL_TRAIL[u.type], UTIL_MARK * S.mk);
    });
  }

  // ── time ─────────────────────────────────────────────────────────────────────────────────────────────────────
  // with SLOW_AT or more rounds on the radar a frame is drawn at most every SLOW_MS (~30 a second): the motion stays
  // smooth and the drawing halves
  const SLOW_AT = +root.dataset.slow || 50, SLOW_MS = 1000 / 30 - 2;
  function tick(now) {
    if (!S.playing) return;
    if (S.co.length + 1 >= SLOW_AT && now - S.last < SLOW_MS) { requestAnimationFrame(tick); return; }
    S.t = Math.min(S.hi, S.t + (now - S.last) / 1000 * S.rate);
    S.last = now;
    if (S.t >= S.hi) S.playing = false;
    paint();
    if (S.playing) requestAnimationFrame(tick);
  }
  function play() {
    if (!R) return;
    if (S.t >= S.hi) S.t = 0;
    S.playing = true; S.last = performance.now(); S.frames = 0; S.since = S.last;
    requestAnimationFrame(tick);
  }
  function pause() { S.playing = false; paint(); }
  function seek(t) { S.t = Math.max(0, Math.min(S.hi, t)); RADAR.resetKillFeedFlags(); paint(); }

  // ── a round ──────────────────────────────────────────────────────────────────────────────────────────────────
  // the seek bar's marks: the setup moment and the sign (only one inside the round), each labelled
  const MARK_ROOM = 0.16;        // the share of the seek bar a mark's label needs to itself
  function marks() {
    const at = t => `${(t / S.hi * 100).toFixed(2)}%`, out = [];
    const side = t => (t / S.hi < 0.3 ? ' l' : t / S.hi > 0.7 ? ' r' : '');      // a label near an end runs inward
    if (cur.span && cur.span[1] >= 0 && cur.span[0] <= S.hi) {       // an event's span (a CT push, a T rotation): a band under the bar
      const [a, b] = [Math.max(0, cur.span[0]), Math.min(S.hi, cur.span[1])];
      out.push(`<span class="rv-span" style="left:${at(a)};width:${((b - a) / S.hi * 100).toFixed(2)}%" title="${esc(cur.spanLabel || '')}"></span>`);
    }
    if (cur.st != null && cur.st >= 0 && cur.st <= S.hi) out.push(`<span class="ov-tick rv-set" style="left:${at(cur.st)}"><span class="rv-lab${side(cur.st)}">${esc(WORD)}</span></span>`);
    if (cur.x != null && cur.x <= S.hi) {
      out.push(`<span class="ov-tick x rv-x" style="left:${at(cur.x)}" title="${esc(S.spec.sentence)}"><span class="rv-lab${side(cur.x)}">${esc(S.spec.sign)}</span></span>`);
    }
    // several marks close together (a retake: the plant, then each CT on the site): a label only where it has room,
    // the others keep theirs as the tick's title
    const shown = [cur.st, cur.x].filter(t => t != null && t >= 0 && t <= S.hi);
    (cur.marks || []).filter(m => m.t != null && m.t >= 0 && m.t <= S.hi).sort((a, b) => a.t - b.t).forEach(m => {
      const room = shown.every(t => Math.abs(m.t - t) / S.hi >= MARK_ROOM);
      if (room) shown.push(m.t);
      out.push(`<span class="ov-tick rv-set rv-mk" style="left:${at(m.t)}" title="${esc(m.label || '')}">` +
               (room ? `<span class="rv-lab${side(m.t)}">${esc(m.label || '')}</span>` : '') + '</span>');
    });
    // the other rounds of the set: each one's setup moment (on the round clock) and own moment `x`, in its colour
    const when = t => (window.CV ? window.CV.moment(t) : `${mmss(C.round_time - t)} left`), inside = t => t >= 0 && t <= S.hi;
    S.co.forEach(c => {
      const r = c.row, col = colourOf(r);
      if (S.tog.sync !== 'hit' && r.st != null && inside(r.st)) out.push(`<span class="ov-tick rv-co" style="left:${at(r.st)};--c:${col}" title="${esc(r.label)}: ${esc(WORD)} at ${when(r.st)}"></span>`);
      if (r.x != null && inside(r.x - c.off)) out.push(`<span class="ov-tick x rv-co" style="left:${at(r.x - c.off)};--c:${col}" title="${esc(r.label)}: ${esc(S.spec.xword || 'its moment')} at ${when(r.x)}"></span>`);
    });
    ticks.innerHTML = out.join('');
  }
  const colourOf = rx => hueOf(rx) || RADAR.SIDE_COL[rx.side] || '#e6e8eb';
  // the other rounds of the set (S.tog) on the checked round's clock, shifted for sync 'hit'; each decoded and drawn as
  // it comes. With others the view is the map's whole floor (it stays put as rounds are shown and hidden)
  function reco() {
    const set = S.tog && !S.visit && S.detour == null ? S.tog.rows.filter(r => r.key !== cur.key) : [];
    const off = r => (S.tog.sync === 'hit' ? (r.st || 0) - (cur.st || 0) : 0);
    const fit = () => { S.hi = Math.max(R.t1, ...S.co.map(c => c.R.t1 - c.off)); scrub.max = S.hi; S.t = Math.min(S.t, S.hi); marks(); };
    S.co = S.co.filter(c => set.includes(c.row));
    S.co.forEach(c => { c.off = off(c.row); });
    S.base = cur.still || set.length ? floor() : box(R);
    S.view = S.base.slice();
    S.bgKey = '';
    fit();
    const token = S.token;
    set.filter(r => !S.co.some(c => c.row === r)).forEach(async r => {
      const Rx = await getRound(r.key);
      if (token !== S.token || !Rx || !S.tog || !S.tog.rows.includes(r) || S.co.some(c => c.row === r)) return;
      S.co.push({ row: r, R: Rx, off: off(r) });
      numberTeam(Rx, r);
      S.co.sort((a, b) => a.row.n - b.row.n);
      fit();
      if (!S.playing) paint();
    });
  }
  // above the radar, for a sign that is not in the round: the earlier rounds it is about (Play this round, Back), or
  // for a sign from before the round the scoreboard (the score, the last results as chips)
  function context() {
    const c = (row && row.causes) || [], b = row && row.board, el = q('.rv-cause');
    if (c.length) {
      el.innerHTML = (S.detour != null ? `<button type="button" class="lr" data-rvback="1">Back to the round being checked</button>` : '') +
        `<p class="faint">The sign is about ${c.length > 1 ? 'earlier rounds' : 'the round before'}:</p><ul>${c.map((x, k) =>
          `<li class="${S.detour === k ? 'on' : ''}"><b>${esc(x.label)}</b> <span class="dim">${esc(x.summary)}</span>` +
          (SRC.has(x.key) && S.detour !== k ? ` <button type="button" class="lr" data-rvcause="${k}">Play this round</button>` : '') + '</li>').join('')}</ul>`;
    } else if (b) {
      el.innerHTML = `<p><span class="faint">Before the round:</span> <b class="num">${b.for} - ${b.against}</b>` +
        (b.last.length ? ` <span class="faint">last ${b.last.length}:</span> ` + b.last.map(([w, how]) =>
          `<span class="chip rv-wl ${w === true ? 'w' : w === false ? 'l' : ''}" title="${w === true ? 'won' : w === false ? 'lost' : 'unknown'} by ${esc(how)}">${w === true ? 'W' : w === false ? 'L' : '?'}</span>`).join('') : '') + '</p>';
    } else el.innerHTML = '';
    el.hidden = !el.innerHTML;
  }
  const ending = r => `${r.end === 'A' || r.end === 'B' ? `planted ${r.end}` : 'no plant'}${r.won === true ? ', won' : r.won === false ? ', lost' : ''}`;
  const list = () => (S.spec ? S.spec.lists[S.tab].rows : []);
  // the round on the radar: the row being checked, or one of its earlier rounds (S.detour), which opens near its
  // decisive moment (the plant, else the last kill)
  async function show(paused) {
    const token = ++S.token, rows = list(), keep = S.keepT;
    S.keepT = null;
    S.playing = false;
    cur = S.visit || (row && S.detour != null ? row.causes[S.detour] : row);
    context();
    if (window.REVIEW_LABELS) window.REVIEW_LABELS.show(q('.rv-label'), S.spec, S.detour != null ? null : row);   // the founder's labels
    q('.rv-round').textContent = !rows.length ? 'No round in this list.' : cur ? 'Loading the round...' : '';
    const r = cur && await getRound(cur.key);
    if (token !== S.token) return;                        // another round was asked for meanwhile
    if (!r) {
      R = null;
      if (HL) HL.bind(null, [], q('.rh'));
      q('.rv-round').textContent = rows.length ? 'This round is not on the page.' : 'No round in this list.';
      q('.rv-facts').textContent = q('.rv-pos').textContent = '';
      ticks.innerHTML = '';
      return;
    }
    R = r;
    R.plant = ((R.c4 || []).find(c => c.type === 'planted') || {}).t0;
    if (HL) HL.bind(R, S.detour != null ? [] : cur.hl || [], q('.rh'));
    S.markVars = null; S.co = []; S.shown = {};
    scrub.min = 0;
    const kills = R.kills || [], decisive = R.plant != null ? R.plant : kills.length ? kills[kills.length - 1].t : R.t1;
    // several rounds at once start together: at freeze end, or (sync 'hit') FROM s before the moment they share
    const set = !!S.tog && S.detour == null && !S.visit && S.tog.rows.some(r => r.key !== cur.key);
    S.t = keep != null ? keep : set ? (S.tog.sync === 'hit' ? Math.max(0, (cur.st || 0) + FROM) : 0)
      : Math.max(0, (S.detour != null ? decisive : cur.op != null ? cur.op : cur.x != null && cur.x >= 0 ? cur.x : cur.st) - LEAD);
    reco();
    q('.rv-round').textContent = S.detour != null ? `${cur.label} (an earlier round)` : cur.label;
    q('.rv-facts').textContent = `${cur.buy || ''}, ${ending(cur)}`;
    q('.rv-pos').textContent = S.detour != null ? '' : `${S.j + 1} of ${rows.length}`;
    RADAR.frame(R, S.t);
    if (opt.hud !== false) RADAR.buildRoster();
    RADAR.resetKillFeedFlags();
    if (paused) pause(); else play();
  }
  function load(paused) {
    const rows = list();
    S.j = Math.max(0, Math.min(rows.length - 1, S.j));
    row = rows[S.j]; S.detour = null; S.visit = null;
    q('.rv-tabs').innerHTML = S.spec.lists.map((l, i) => `<button type="button" role="tab" data-rvtab="${i}" class="${i === S.tab ? 'on' : ''}" ` +
      `aria-selected="${i === S.tab}">${esc(l.name)} <span class="num faint">${l.rows.length}</span></button>`).join('');
    q('.rv-sign').textContent = S.spec.sentence;
    root.querySelectorAll('[data-rvstep]').forEach(b => { b.disabled = rows.length < 2; });
    return show(paused);
  }
  function open(spec) {
    S.spec = spec; S.tab = spec.tab || 0; S.j = spec.j || 0; S.follow = undefined; S.light = null; S.solo = null;
    PNUM.clear(); NUMBERED = new WeakSet();     // another list (another team): numbered afresh
    S.tog = spec.together && spec.together.rows.length ? spec.together : null;
    root.hidden = false;
    return load(!!spec.paused);
  }

  // ── controls ─────────────────────────────────────────────────────────────────────────────────────────────────
  pp.onclick = () => (S.playing ? pause() : play());
  // the pointer on a player: his name tag even where it had no room (stacked players)
  // the marker under the pointer ({id, row}), and the pointer in logical units
  // the radar under a window point: its index j (two floors: 0 upper, 1 lower), its floor and its CSS width
  function paneAt(r, cx) {
    const w = r.width / S.panes, j = Math.max(0, Math.min(S.panes - 1, Math.floor((cx - r.left) / (w || 1))));
    return { j, w, lv: S.panes === 2 ? j : null };
  }
  function under(e) {
    const r = cv.getBoundingClientRect(), { j, w, lv } = paneAt(r, e.clientX), [bx, by, bw] = S.view, s = w / bw, k = s / RADAR.SCALE;
    const lx = (e.clientX - r.left - j * w + bx * s) / k, ly = (e.clientY - r.top + by * s) / k;
    let best = null, near = NAME_CLEAR * S.mk;
    (S.bodies || []).forEach(b => { const d = Math.hypot(b.x - lx, b.y - ly); if (b.pane === j && d < near) { near = d; best = b; } });
    return { best, lx, ly, lv };
  }
  cv.addEventListener('mousemove', e => {
    if (!R || !S.bodies) return;
    const { best, lx, ly, lv } = under(e), id = best ? best.id : null;
    const region = window.CV_REGIONS ? window.CV_REGIONS.hover(RADAR, lx / RADAR.SCALE, ly / RADAR.SCALE, lv) : false;
    if (region) { S.regV = (S.regV || 0) + 1; }
    if (id !== (S.hover || null) || region) {
      S.hover = id;
      cv.title = best && best.row && S.co.length ? `${best.row.label || ''}: click to show only this round` : '';
      if (!S.playing) paint();
    }
  });
  cv.addEventListener('mouseleave', () => {
    const region = window.CV_REGIONS ? window.CV_REGIONS.hover(RADAR, null) : false;
    if (region) S.regV = (S.regV || 0) + 1;
    if (S.hover || region) { S.hover = null; if (!S.playing) paint(); }
  });
  // several rounds on the radar: a click on a player gives the page his round (it shows only that one), a click on
  // nothing null (the page shows them all again)
  cv.addEventListener('click', e => {
    if (!R || !S.co.length || !opt.onPick) return;
    const b = S.bodies ? under(e).best : null;
    opt.onPick(b && b.row ? b.row : null);
  });
  const sized = typeof ResizeObserver === 'function' ? new ResizeObserver(() => { S.w = 0; paint(); }) : null;
  if (sized) sized.observe(cv);
  scrub.oninput = () => seek(+scrub.value);
  root.addEventListener('click', e => {
    const tab = e.target.closest('[data-rvtab]'), step = e.target.closest('[data-rvstep]'), rate = e.target.closest('[data-rvrate]');
    const cause = e.target.closest('[data-rvcause]'), back = e.target.closest('[data-rvback]');
    if (cause) { S.visit = null; S.detour = +cause.dataset.rvcause; show(false); }
    else if (back) { S.visit = null; S.detour = null; show(true); }
    else if (tab) { S.tab = +tab.dataset.rvtab; S.j = 0; load(!S.playing); }
    else if (step) { const n = list().length; S.j = (S.j + +step.dataset.rvstep + n) % n; load(!S.playing); }
    else if (rate) rate_(+rate.dataset.rvrate);
  });
  root.querySelectorAll('[data-rvopt]').forEach(c => c.addEventListener('change', () => { S[c.dataset.rvopt] = c.checked; paint(); }));
  const resized = () => { S.w = 0; repaint(); };
  window.addEventListener('resize', resized);
  // one sample of the round's grid back or on (dir -1 / 1), paused
  function step(dir) {
    if (!R) return;
    const i = RADAR.findIdx(R.T, S.t), at = R.T[i];
    const k = dir < 0 ? (at < S.t - 1e-6 ? i : i - 1) : i + 1;
    S.playing = false;
    seek(R.T[Math.max(0, Math.min(R.T.length - 1, k))]);
  }
  function rate_(r) {
    S.rate = r;
    root.querySelectorAll('[data-rvrate]').forEach(x => x.classList.toggle('on', +x.dataset.rvrate === r));
  }
  return { open, play, pause, paint, seek, step, rate: rate_,
    // a point of the window on the radar: {x, y} in radar px, `k`, the radar px one CSS px covers, and `lv`, the floor
    // of the radar it is on (null: one radar) (null off it)
    at: (cx, cy) => {
      const r = cv.getBoundingClientRect(), { j, w, lv } = paneAt(r, cx), [bx, by, bw] = S.view, k = bw / (w || 1);
      const x = bx + (cx - r.left - j * w) * k, y = by + (cy - r.top) * k;
      return x < 0 || y < 0 || x > RPX || y > RPX || cx < r.left || cy < r.top || cx > r.right || cy > r.bottom ? null : { x, y, k, lv };
    },
    // a span of the round on the radar ([t0, t1], null: none) shaded under the seek bar as a row's own `span` is
    span: (span, label) => { if (cur && R) { cur.span = span || undefined; cur.spanLabel = label; marks(); } },
    // the decoded round on the radar and its row (a detour's earlier round too); the player to follow (null: nobody)
    round: () => R, row: () => cur, follow: w => { S.follow = w; paint(); }, radar: RADAR,
    // the radars side by side in the last frame: 2 for a two-floor map's round (the page lays the radar out wider)
    floors: () => S.panes,
    // another round on the radar (a row {key, label, op}) while the list stays on row j (the app's whole-match strip)
    visit: (r, paused) => { S.visit = r; return show(paused != null ? paused : !S.playing); },
    // the row `j` of the current list (the app's round strip; `keep`: at the time on the radar, not its own opening
    // time), and the end of this reviewer (its listeners)
    go: (j, paused, keep) => { S.j = j; S.keepT = keep ? S.t : null; return load(paused != null ? paused : !S.playing); },
    destroy: () => { S.playing = false; S.token += 1; window.removeEventListener('resize', resized); document.removeEventListener('cv-regions', repaint);
      if (document.fonts) document.fonts.removeEventListener('loadingdone', repaint); if (sized) sized.disconnect(); },
    // several rounds at once (module comment): the rows drawn beside the checked one (null: none), how the rounds are
    // told apart ('side', 'round', 'buy', 'end') and a row's colour then, the round lit (a row's key; null: all), an
    // option of the radar (kills, bomb, utils, opp), whether a round is decoded
    together: (rows, o) => {
      S.tog = rows && rows.length ? { rows, sync: (o && o.sync) || 'start', utils: !!(o && o.utils) } : null;
      if (R && cur) { reco(); paint(); }
    },
    colour: m => { S.col = m; if (R && cur) { marks(); paint(); } }, colourOf,
    // a layer of the radar on or off (kills, bomb, utils, opp, names), and the grenade types left out (null: none)
    opt: (k, on) => { S[k] = !!on; const c = q(`[data-rvopt="${k}"]`); if (c) c.checked = !!on; paint(); },
    hideUtils: types => { S.uhide = types && types.length ? new Set(types) : null; paint(); },
    // the part of the map on the radar ([x, y, w] in radar px; null: the round's own, which a new round resets to),
    // and that own view: the app's replay zooms and pans with it
    view: v => { if (v !== undefined) { S.view = v ? v.slice() : S.base.slice(); S.bgKey = ''; paint(); } return S.view.slice(); },
    baseView: () => S.base.slice(),
    light: key => { if (S.light !== key) { S.light = key; if (!S.playing) paint(); } },
    // only these rounds of the set drawn (row keys; null: all of them), the view and the set kept
    solo: keys => { S.solo = keys && keys.length ? new Set(keys) : null; paint(); },
    // the rounds with a player drawn inside a rectangle of the window ({left, top, right, bottom}, CSS px): row keys
    within: box => {
      const r = cv.getBoundingClientRect(), w = r.width / S.panes, [bx, by, bw] = S.view, s = w / bw, k = s / RADAR.SCALE, out = new Set();
      (S.bodies || []).forEach(b => {
        const x = r.left + b.pane * w + b.x * k - bx * s, y = r.top + b.y * k - by * s;
        if (b.row && x >= box.left && x <= box.right && y >= box.top && y <= box.bottom) out.add(b.row.key);
      });
      return [...out];
    },
    // the scouted team's numbers on the radar with several rounds: [[name, n]] (module comment above MANY_R)
    numbers: () => [...PNUM.entries()],
    has: key => decoded.has(key),
    // every frame's few numbers (state() counts DOM nodes: too heavy for a frame)
    now: () => ({ t: S.t, hi: S.hi, playing: S.playing, rate: S.rate, co: S.co.length }), focus: on => { if (HL) { HL.setFocus(on); paint(); } },
    pick: k => { if (HL) { HL.pick(k); paint(); } }, all: on => { if (HL) { HL.setAll(on); paint(); } },
    // the headless check: the round, the time, the players drawn, the sign's people ringed, frames per second
    state: () => ({ tab: S.tab, j: S.j, key: cur && cur.key, checked: row && row.key, detour: S.detour, loaded: !!R && R === decoded.get(cur && cur.key),
      causes: row && row.causes ? row.causes.length : 0, board: !!(row && row.board), t: S.t, hi: S.hi, playing: S.playing,
      x: cur ? cur.x : null, st: cur ? cur.st : null, drawn, open: !root.hidden, marks: ticks.querySelectorAll('.ov-tick').length,
      ringed: R && lit() ? people(cur).size : 0, rate: S.rate, follow: S.follow, visit: S.visit ? S.visit.key : null,
      hidden: S.hidden || 0, hover: S.hover || null, co: S.co.length, solo: S.solo ? S.solo.size : 0, opp: S.others || 0, col: S.col, sync: S.tog ? S.tog.sync : null, roster: root.querySelectorAll('.hud .hr').length, hl: HL && R ? HL.state(S.t) : null,
      fps: S.frames / Math.max(1e-3, (performance.now() - S.since) / 1000) }) };
}

// the indicator and scouting pages: their one reviewer, over the rounds they embed
(function () {
  'use strict';
  if (typeof document === 'undefined') return;
  const root = document.getElementById('rv'), blobs = document.getElementById('rv-rounds');
  if (!root || !blobs) return;
  const BLOB = JSON.parse(blobs.textContent);
  window.REVIEW = makeReviewer(root, { config: JSON.parse(document.getElementById('rv-config').textContent),
    source: { has: key => !!BLOB[key], blob: key => BLOB[key] }, radar: document.getElementById('radar').getAttribute('href') });
})();
