// The Map overview's movement section (views/map_overview.js): where the side spends its time in each phase of the
// round (the first 30 s, 30 to 60 s, after; up to the plant), the team's, the other teams', or the difference, as heat
// over the replay's own map (src/replay/radar.js's toned radar, through makeRadar from the app's renderer script), a
// plain map (a region's name on hover), and the regions with the largest gaps, each opening the team's rounds there in
// the shared replay. Shown open, sized to the window so the controls, the map and its colour bar fit on one screen. Data: results/<map>/movement_<side>.json's `heat`
// (src/app/compute/movement_heat.py: cells of radar pixels, seconds a round summed over the players).
//
//   movementMap(el, ctx) -> the section's HTML; it draws itself once written.

import { esc, head, radarOf, result, style, sub } from '../views/overview_parts.js';
import { SIDES, afterRender, movementResults, movementStyle, roundLists, wire } from './movement_common.js';

const SHOW = [['team', null], ['others', 'Other teams'], ['diff', 'Difference']];
/** a theme colour (theme.css's --flame, --ink, ...) as [r, g, b], for the canvas, which cannot read CSS variables */
function rgbOf(name) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const h = /^#([0-9a-f]{6})$/i.exec(v) ? v.slice(1) : /^#([0-9a-f]{3})$/i.exec(v) ? v.slice(1).replace(/./g, '$&$&') : '808080';
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
}
const rgba = (rgb, a) => `rgba(${rgb.join(', ')}, ${a})`;
/** the radar toned as the replay tones it (radar.js mapTone, kept by the renderer), or null when it cannot be had */
const tone = (ctx, map) => radarOf(ctx, map).then((radar) => radar && radar.mapTone());

const phaseLabel = (p) => (p.t0 === 0 ? `First ${p.t1} s` : p.t1 == null ? `After ${p.t0} s` : `${p.t0} to ${p.t1} s`);

export async function movementMap(el, ctx) {
  style();
  movementStyle();
  const { id, map } = ctx.params;
  const all = await movementResults(ctx, id, map);
  const both = all[map];
  if (!both) {
    return `<section class="ovw-sec mvm" aria-labelledby="ovw-move-map">${head('ovw-move-map', 'Where they move',
      'Not computed yet for this map. It is computed with the team\'s demos; press Read again on the Demos tab.')}</section>`;
  }
  const team = both.T.team;
  const state = { side: 'T', phase: 0, show: 'team', reg: roundLists() };
  afterRender(el, '[data-mv-map]', (root) => init(root, ctx, both, state, map));
  const pills = (key, items) => items.map(([v, label]) => `<button type="button" data-mvm-${key}="${v}" aria-pressed="${String(state[key]) === String(v)}">${esc(label)}</button>`).join('');
  return `<section class="ovw-sec mvm" aria-labelledby="ovw-move-map" data-mv-map>
    ${head('ovw-move-map', 'Where they move', `Where ${esc(team)}'s players spend each part of the round, up to the plant, as heat on the map.`,
      `The brighter, the more seconds a round the five spend there together. Difference: brighter where ${esc(team)} spend more
      time than the other teams (their opponents in the same matches, same side), pale where less.`)}
    <div class="mvm-ctl">
      <div class="mv-seg" role="group" aria-label="Side">${pills('side', SIDES.map((s) => [s, `On ${s}`]))}</div>
      <div class="mv-seg" role="group" aria-label="When">${pills('phase', both.T.heat.phases.map((p, i) => [i, phaseLabel(p)]))}</div>
      <div class="mv-seg" role="group" aria-label="Show">${pills('show', SHOW.map(([k, l]) => [k, l || team]))}</div>
    </div>
    <div class="mvm-grid">
      <figure class="mvm-fig"><div class="mvm-stage"><canvas role="img" aria-label="Heat map"></canvas><div class="mvm-tip" hidden></div></div>
        <figcaption class="mvm-legend"></figcaption></figure>
      <div class="mvm-regions"></div>
    </div>
  </section>`;
}

function init(root, ctx, both, state, map) {
  const canvas = root.querySelector('canvas'), tip = root.querySelector('.mvm-tip');
  let toned = null, regions = [];
  const R = () => both[state.side];
  const draw = () => {
    paint(canvas, R(), state, toned);
    root.querySelector('.mvm-legend').innerHTML = legend(R(), state);
    state.reg = roundLists();
    root.querySelector('.mvm-regions').innerHTML = gaps(R(), state);
    for (const key of ['side', 'phase', 'show']) {
      root.querySelectorAll(`[data-mvm-${key}]`).forEach((b) => b.setAttribute('aria-pressed', String(b.dataset[`mvm${key[0].toUpperCase()}${key.slice(1)}`] === String(state[key]))));
    }
  };
  wire(root, ctx, ctx.params.id, { get lists() { return state.reg.lists; } }, (e) => {
    const b = e.target.closest('[data-mvm-side], [data-mvm-phase], [data-mvm-show]');
    if (!b) return;
    if (b.dataset.mvmSide) state.side = b.dataset.mvmSide;
    if (b.dataset.mvmPhase) state.phase = +b.dataset.mvmPhase;
    if (b.dataset.mvmShow) state.show = b.dataset.mvmShow;
    draw();
  });
  canvas.addEventListener('mousemove', (e) => hover(e, canvas, tip, R(), state, regions));
  canvas.addEventListener('mouseleave', () => { tip.hidden = true; });
  if (typeof ResizeObserver === 'function') new ResizeObserver(() => paint(canvas, R(), state, toned)).observe(canvas.parentElement);
  draw();
  Promise.all([tone(ctx, map), result(ctx, `/regions/${encodeURIComponent(map)}`).catch(() => null)]).then(([t, rg]) => {
    toned = t;
    regions = (rg && rg.regions) || [];
    draw();
  });
}

// ── the picture ───────────────────────────────────────────────────────────────────────────────────────────────────
function scaleOf(ph) {
  const v = ph.cells.flatMap((c) => [c[2], c[3]]).sort((a, b) => a - b);
  const d = ph.cells.map((c) => Math.abs(c[2] - c[3])).sort((a, b) => a - b);
  const q = (a, f) => (a.length ? a[Math.min(a.length - 1, Math.floor(f * a.length))] : 1);
  return { v: Math.max(q(v, 0.97), 0.05), d: Math.max(q(d, 0.97), 0.05) };
}

const mix = (a, b, f) => a.map((x, i) => Math.round(x + (b[i] - x) * f));

function heatLayer(H, ph, show) {
  const FLAME = rgbOf('--flame'), EMBER = rgbOf('--ember'), HOT = rgbOf('--hot'), COOL = rgbOf('--cool');
  const g = H.rpx / H.cell, sc = scaleOf(ph);
  const off = document.createElement('canvas');
  off.width = off.height = g;
  const gx = off.getContext('2d'), im = gx.createImageData(g, g);
  for (const c of ph.cells) {
    let rgb, a;
    if (show === 'diff') {
      const d = (c[2] - c[3]) / sc.d;
      // less in a cold colour: white read as the radar's light floor, so "less" and "no colour" looked alike
      rgb = d >= 0 ? FLAME : COOL;
      a = Math.min(1, Math.abs(d)) * 0.95;
    } else {
      const f = Math.min(1, (show === 'team' ? c[2] : c[3]) / sc.v);
      rgb = mix(EMBER, HOT, f * f);
      a = Math.pow(f, 0.6) * 0.92;
    }
    const k = (c[1] * g + c[0]) * 4;
    im.data.set([...rgb, Math.round(a * 255)], k);
  }
  gx.putImageData(im, 0, 0);
  return off;
}

function paint(canvas, R, state, toned) {
  const box = canvas.parentElement.getBoundingClientRect();
  const S = Math.max(240, Math.round(box.width)), dpr = window.devicePixelRatio || 1;
  canvas.width = canvas.height = Math.round(S * dpr);
  canvas.style.width = canvas.style.height = `${S}px`;
  const g = canvas.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, S, S);
  const H = R.heat, ph = H.phases[state.phase], k = S / H.rpx;
  // the floor dimmer under the difference, so a faint tint is not lost in its light grey
  if (toned) { g.globalAlpha = state.show === 'diff' ? 0.3 : 0.55; g.drawImage(toned, 0, 0, S, S); g.globalAlpha = 1; }
  const layer = document.createElement('canvas');
  layer.width = layer.height = S;
  const lg = layer.getContext('2d');
  lg.imageSmoothingEnabled = true;
  lg.imageSmoothingQuality = 'high';
  lg.drawImage(heatLayer(H, ph, state.show), 0, 0, S, S);
  if (toned) { lg.globalCompositeOperation = 'destination-in'; lg.drawImage(toned, 0, 0, S, S); }
  g.drawImage(layer, 0, 0);
  canvas.setAttribute('aria-label', `${R.team} on ${R.side}, ${phaseLabel(ph)}: ${ph.regions.filter((r) => r.gap > 0).map((r) => r.region).join(', ') || 'no region'} more than the other teams`);
}

// ── the words around it ───────────────────────────────────────────────────────────────────────────────────────────
function legend(R, state) {
  const ph = R.heat.phases[state.phase], sc = scaleOf(ph);
  if (state.show === 'diff') {
    return `<span class="mvm-ramp is-diff" aria-hidden="true"></span><span>${esc(R.team)} less</span><span>about the same</span><span>${esc(R.team)} more</span>
      <small>time spent in each spot, ${esc(R.team)} against the other teams (${R.n.team} and ${R.n.others} rounds); full colour at ${sc.d.toFixed(1)} s a round apart</small>`;
  }
  const who = state.show === 'team' ? esc(R.team) : 'The other teams';
  return `<span class="mvm-ramp" aria-hidden="true"></span><span>a moment</span><span></span><span>${sc.v.toFixed(1)} s a round or more</span>
    <small>${who}: seconds a round in each spot, the five summed, ${phaseLabel(ph).toLowerCase()} (${state.show === 'team' ? R.n.team : R.n.others} rounds)</small>`;
}

function gaps(R, state) {
  const ph = R.heat.phases[state.phase], reg = state.reg;
  const row = (r) => `<li><span class="mvm-reg">${esc(r.region)}<small>${esc(R.team)} ${r.team.toFixed(1)} s a round, other teams ${r.others.toFixed(1)} s</small></span>
    ${reg.rounds(r.rounds, `${r.rounds.length} rounds`, `${R.team} in ${r.region}, ${phaseLabel(ph).toLowerCase()}`, `they reach ${r.region}`)}</li>`;
  const more = ph.regions.filter((r) => r.gap > 0), less = ph.regions.filter((r) => r.gap < 0);
  return `${sub(`${phaseLabel(ph)} on ${R.side}`, `the largest gaps in time spent; a count opens ${esc(R.team)}'s rounds that spent a second or more there`)}
    <h4>More time than the other teams</h4><ol>${more.map(row).join('') || '<li class="muted">none</li>'}</ol>
    <h4>Less time</h4><ol>${less.map(row).join('') || '<li class="muted">none</li>'}</ol>`;
}

function hover(e, canvas, tip, R, state, regions) {
  const box = canvas.getBoundingClientRect(), H = R.heat, ph = H.phases[state.phase];
  const px = ((e.clientX - box.left) / box.width) * H.rpx, py = ((e.clientY - box.top) / box.height) * H.rpx;
  const ix = Math.floor(px / H.cell), iy = Math.floor(py / H.cell);
  const c = ph.cells.find((x) => x[0] === ix && x[1] === iy);
  const reg = regions.find((r) => inside(px, py, r.p));
  if (!c && !reg) { tip.hidden = true; return; }
  tip.hidden = false;
  const a = c ? c[2] : 0, b = c ? c[3] : 0;
  // "about the same" where the colour is under a tenth of full: the words say what the map shows
  const lean = state.show !== 'diff' ? '' : Math.abs(a - b) < 0.1 * scaleOf(ph).d ? 'about the same'
    : a > b ? `${esc(R.team)} more` : `${esc(R.team)} less`;
  tip.innerHTML = `${reg ? `<b>${esc(reg.n)}</b>` : ''}<span>${esc(R.team)} ${a.toFixed(1)} s a round, other teams ${b.toFixed(1)} s</span>` +
    (lean ? `<span class="mvm-tip__lean${lean === 'about the same' ? '' : a > b ? ' is-more' : ' is-less'}">${lean}</span>` : '');
  // kept inside the map: past the middle it opens to the left of the pointer, near the bottom above it
  const x = e.clientX - box.left, y = e.clientY - box.top, w = tip.offsetWidth, h = tip.offsetHeight;
  tip.style.left = `${Math.max(4, x + 14 + w > box.width ? x - 14 - w : x + 14)}px`;
  tip.style.top = `${Math.max(4, y + 14 + h > box.height ? y - 14 - h : y + 14)}px`;
}

function inside(x, y, poly) {
  let ok = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) ok = !ok;
  }
  return ok;
}
