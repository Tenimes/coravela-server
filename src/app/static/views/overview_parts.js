// Shared parts of the two overview views (team_overview.js, map_overview.js): their stylesheet, the words for counts
// and moments, the results they read (a result not computed yet becomes a note, not an error) and the bars.

export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

let styled = false;
/** the views' stylesheet, linked once next to this module */
export function style() {
  if (styled || typeof document === 'undefined') return;
  styled = true;
  const link = document.createElement('link');
  link.rel = 'stylesheet';
  link.href = new URL('./overview.css', import.meta.url).href;
  document.head.append(link);
  // an open "?" (ask) closes on a click elsewhere or on Escape, as a popover does
  const shut = (keep) => document.querySelectorAll('details.ovw-ask[open]').forEach((d) => { if (d !== keep) d.open = false; });
  document.addEventListener('click', (e) => shut(e.target.closest && e.target.closest('details.ovw-ask')));
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') shut(null); });
}

/** a non-breaking space: a number never wraps away from its unit ("41 s", "8 of 33") */
export const NB = '\u00a0';
/** a share as a whole percentage ("36%"), a dash when there is no count */
export const pct = (share) => (share == null ? '–' : `${Math.round(share * 100)}%`);
/** "81 of 226" */
export const of = (r) => (r && r.n ? `${r.k}${NB}of${NB}${r.n}` : 'no rounds');
/** a share and its count: "36% (81 of 226)" */
export const rateText = (r) => (r && r.n ? `${pct(r.share)} (${of(r)})` : 'no rounds');

export const secs = (t) => (t == null ? '–' : `${Math.round(t)}${NB}s`);

/** A result the view reads: its JSON, or null when it is not computed yet (any other error is thrown). */
export async function result(ctx, path) {
  try {
    return await ctx.api.get(path, { signal: ctx.signal });
  } catch (e) {
    if (e && e.missing) return null;
    throw e;
  }
}

/** the note a view shows for a result not computed yet */
export function missing(what, teamId) {
  return `<section class="ovw-sec ovw-missing">
    <header class="ovw-head"><h2 class="ovw-title">${esc(what)}</h2>
    <p class="ovw-lede">Not computed yet for this team. It is computed with the team's demos.</p></header>
    <p><a class="pill" href="#/team/${encodeURIComponent(teamId)}/demos">Open the demos</a></p>
  </section>`;
}

/** A section's head, the same on every overview section: the title, its "?" (`how`, HTML: how the numbers are read,
 *  see ask()), a control at the row's end (`aside`, HTML) and at most one short finding (`lede`). `id` labels the
 *  section. */
export function head(id, title, lede, how = '', aside = '') {
  return `<header class="ovw-head">
    <div class="ovw-head__row"><h2 class="ovw-title" id="${id}">${title}</h2>${ask(how)}${aside ? `<div class="ovw-head__aside">${aside}</div>` : ''}</div>
    ${lede ? `<p class="ovw-lede">${lede}</p>` : ''}
  </header>`;
}

/** How a section is read, folded into one small "?" beside its title: open, a floating note (HTML). */
export const ask = (how) => (how ? `<details class="ovw-ask"><summary title="How it is read" aria-label="How it is read">?</summary>
  <div class="ovw-ask__pop">${how}</div></details>` : '');

/** A section's body on the page's 12 columns: its visual over 8, its key numbers (and their small parts) over 4. */
export const split = (main, side) => `<div class="ovw-split"><div class="ovw-split__main">${main}</div><div class="ovw-split__side">${side}</div></div>`;

/** A section's one fold: everything past its key numbers, with how it is read (`how`, HTML) at the top. */
export function details(how, body, note = '') {
  return fold('Details', note, `${how ? `<p class="ovw-method">${how}</p>` : ''}${body}`, 'ovw-details');
}

/** A sub-heading inside a section: its words and an optional short note in grey. */
export const sub = (title, note = '') => `<h3 class="ovw-sub">${title}${note ? ` <span>${note}</span>` : ''}</h3>`;

/** One key number as a figure row (designs/visual_language.md section 5): the figure (HTML, may be a button) with
 *  its unit, on the same baseline what it is, then the comparison (HTML: the team's rate in ink, the other teams'). */
export function kpi(n, unit, label, note) {
  return `<li class="ovw-kpi">
    <span class="ovw-kpi__n">${n}${unit && n !== '–' ? `<small>${NB}${unit}</small>` : ''}</span>
    <span class="ovw-kpi__label">${label}</span>
    ${note ? `<span class="ovw-kpi__note">${note}</span>` : '<span></span>'}
  </li>`;
}

/** A section's key numbers (at most three), rows of a list with hairlines between. */
export const kpis = (items) => `<ul class="ovw-kpis">${items.filter(Boolean).join('')}</ul>`;

/** a count as a figure: "13 of 17", the "of" small */
export const ofFig = (r) => (r && r.n ? `${r.k}<span class="ovw-of">of</span>${r.n}` : '–');

/** a comparison after a count: the team's rate in ink, then the other teams' ("76%, other teams 68%") */
export const vsText = (share, others) => `<b>${pct(share)}</b>, other teams ${others}`;

/** Details folded away under a one-line summary (what it holds, in grey after the title). */
export function fold(title, note, body, cls = '') {
  return `<details class="ovw-fold${cls ? ` ${cls}` : ''}"><summary><b>${title}</b>${note ? ` <span>${note}</span>` : ''}</summary>
    <div class="ovw-fold__body">${body}</div></details>`;
}

/** The key under a band chart: the team's band and dot, the other teams' line (what a band is: the section's "?"). */
export const bandKey = (team) => `<p class="ovw-key" aria-hidden="true"><span class="ovw-key__team"></span>${team}
  <span class="ovw-key__others"></span>other teams</p>`;

/** A horizontal meter: the bar at `share`, an optional tick at `mark` (the other teams), muted when few rounds. */
export function meter(share, { mark = null, hot = false, label = '' } = {}) {
  const w = share == null ? 0 : Math.max(0, Math.min(1, share));
  const tick = mark == null ? '' : `<u style="--m:${(Math.max(0, Math.min(1, mark)) * 100).toFixed(1)}%"></u>`;
  return `<span class="ovw-meter${hot ? ' is-hot' : ''}" role="img" aria-label="${esc(label)}"><i style="--w:${(w * 100).toFixed(1)}%"></i>${tick}</span>`;
}

/** few rounds behind a number: shown, but quieter (FEW is the views' one cut, not a statistic) */
export const FEW = 5;
export const few = (n) => n != null && n < FEW;

// ── the map: the replay's own radar ───────────────────────────────────────────────────────────────────────────────
let LIB = null;               // the renderer script, once per page
const RADARS = new Map();     // map -> promise of its makeRadar, or null when it cannot be had

/** The replay's renderer (src/replay/radar.js through makeRadar, GET /api/rounds/lib/renderer.js) on `map`'s radar
 *  image, or null when either cannot be had. */
export function radarOf(ctx, map) {
  if (!RADARS.has(map)) {
    RADARS.set(map, (async () => {
      if (typeof window.makeRadar !== 'function') {
        LIB = LIB || new Promise((res, rej) => {
          const s = document.createElement('script');
          s.src = ctx.api.url('/rounds/lib/renderer.js'); s.onload = () => res(); s.onerror = () => rej(new Error('no renderer'));
          document.head.appendChild(s);
        });
        await LIB;
      }
      const img = new Image();
      img.src = ctx.api.url(`/rounds/radar/${encodeURIComponent(map)}`);
      await img.decode();
      return window.makeRadar({ ctx: document.createElement('canvas').getContext('2d'), img, draw: () => {}, icons: {}, kind: {} });
    })().catch(() => null));
  }
  return RADARS.get(map);
}

/** A small map: the toned radar with only the regions in `spots` washed in and named, drawn by the renderer as every
 *  page draws regions (regionWash: cut to the floor; regionLabels). spots: [{n: the region, rgb: a theme colour's
 *  name ('accent' is --accent-rgb), a: its strength, label?: its name on the map}]. regionMaps paints it. */
export const regionMap = (cls, label, spots) =>
  `<canvas class="rmap ${cls}" role="img" aria-label="${esc(label)}" data-rmap="${esc(JSON.stringify(spots))}"></canvas>`;

/** Paint every regionMap under `root` on `map`'s radar, cropped to the regions (the region editor's, GET /regions),
 *  again when its width changes. */
export async function regionMaps(root, ctx, map, regions) {
  if (typeof document === 'undefined' || !root || typeof root.querySelectorAll !== 'function') return;
  const cvs = [...root.querySelectorAll('canvas[data-rmap]')];
  const radar = cvs.length && regions && regions.regions && regions.regions.length ? await radarOf(ctx, map) : null;
  if (!radar) { cvs.forEach((cv) => { cv.hidden = true; }); return; }      // no map rather than a made-up one
  const by = new Map(regions.regions.map((r) => [r.n, r])), pts = regions.regions.flatMap((r) => r.p);
  const PX = 56, PY = 16;      // radar px around the regions, so a name at the map's edge is not cut
  const x0 = Math.min(...pts.map((p) => p[0])) - PX, y0 = Math.min(...pts.map((p) => p[1])) - PY;
  const bw = Math.max(...pts.map((p) => p[0])) + PX - x0, bh = Math.max(...pts.map((p) => p[1])) + PY - y0;
  const rgb = (name) => getComputedStyle(document.documentElement).getPropertyValue(`--${name}-rgb`).trim();
  const paint = (cv, slot) => {
    const spots = JSON.parse(cv.dataset.rmap).filter((s) => by.has(s.n)), W = cv.clientWidth, dpr = window.devicePixelRatio || 1;
    if (!W) return;
    cv.width = Math.round(W * dpr); cv.height = Math.round(W * bh / bw * dpr);
    const k = W / bw, g = cv.getContext('2d'), u = radar.SCALE / k;     // u: logical units per CSS pixel
    g.setTransform(dpr / u, 0, 0, dpr / u, -x0 * k * dpr, -y0 * k * dpr);
    g.drawImage(radar.mapTone(), 0, 0, radar.SIZE, radar.SIZE);
    const shape = (s) => ({ k: s.n, name: s.label, poly: by.get(s.n).p, at: by.get(s.n).c, rgb: rgb(s.rgb), a: s.a });
    radar.into(g, () => {
      radar.regionWash(spots.map(shape), slot);
      radar.regionLabels(spots.filter((s) => s.label).map(shape), u);
    });
  };
  cvs.forEach((cv, i) => {
    const go = () => paint(cv, `rmap${i}`);
    go();
    if (typeof ResizeObserver === 'function') new ResizeObserver(go).observe(cv);
  });
}
