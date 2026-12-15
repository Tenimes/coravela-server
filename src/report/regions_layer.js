// The regions on the radar (regions_layer.py), a shared component behind a "Regions" toggle. Reads #cv-regions
// ({map, regions: [{n, s, p: [[x, y]], c: [x, y], f?}]}, radar pixels; f: 1 on a two-floor map's lower floor). The region editor's polygons are hand drawn, so
// they are never drawn as outlines: each is one soft fill in its side's colour (the theme's --ct / --t / --contested),
// cut to the radar's floor, with its name; the region under the pointer and the regions the view names (a row's
// `places`: a push's from and to, a sign's area) at full strength. The drawing is
// the replay's renderer's (src/replay/radar.js regionWash / regionLabels, through makeRadar), so every page draws
// regions one way. With the toggle on, every region is washed and named; the one under the pointer and the ones the
// view names stand out, the rest at half strength. On a radar under LABEL_MIN_PX wide (a phone) only those are named.
// A radar puts `<span data-cv-regions></span>` where the toggle goes and calls CV_REGIONS.mount(root) once it exists
// (this script also mounts every slot already on the page, so the order of the two scripts does not matter); every
// toggle on the page is one state, `CV_REGIONS.on`, and a change fires the document's "cv-regions" event (repaint).
// `hover(radar, x, y, level)`: the pointer at radar pixel (x, y), or null for off the radar; true when the region under
// it changed (repaint). `draw(radar, g, unit, places, level)`: `radar` a makeRadar, `g` the context in its logical units
// (radar px times radar.SCALE), `unit` logical units per CSS pixel (names keep their screen size at any zoom).
// `level` (0 upper, 1 lower; omitted: every region): only that floor's regions, for a two-floor map's two radars.
(function () {
  'use strict';
  if (typeof document === 'undefined') return;
  const el = document.getElementById('cv-regions');
  if (!el) return;
  let DATA = JSON.parse(el.textContent);
  const css = getComputedStyle(document.documentElement);
  const RGB = { CT: '--ct-rgb', T: '--t-rgb', contested: '--contested-rgb' };
  const rgb = s => css.getPropertyValue(RGB[s] || RGB.contested).trim() || '230, 232, 235';
  const WORD = { CT: 'CT side', T: 'T side', contested: 'contested' };
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const shapes = () => DATA.regions.map(r => ({ name: r.n, side: r.s, poly: r.p, at: r.c, lv: r.f || 0 }));    // radar.js's region shape
  let SHAPES = shapes();
  const onLevel = level => (level == null ? SHAPES : SHAPES.filter(r => r.lv === level));
  let under = -1;
  const API = { on: false, map: DATA.map, regions: DATA.regions, mount, draw, hover, use, side: n => (DATA.regions.find(r => r.n === n) || {}).s };

  // another map's regions (the app opens one map after another in the same page; the toggle stays as it is)
  function use(data) {
    DATA = data;
    SHAPES = shapes();
    under = -1;
    API.map = data.map;
    API.regions = data.regions;
    document.dispatchEvent(new CustomEvent('cv-regions', { detail: { on: API.on } }));
  }

  function mount(root) {
    if (!document.getElementById('cvr-style')) {
      document.head.insertAdjacentHTML('beforeend', '<style id="cvr-style">.cvr-key { font-size: var(--fs-xs); } ' +
        '.cvr-sw { display: inline-block; width: 9px; height: 9px; margin: 0 3px 0 6px; border-radius: 2px; ' +
        'background: rgba(var(--sw), 0.45); vertical-align: -1px; }</style>');
    }
    (root || document).querySelectorAll('[data-cv-regions]').forEach(slot => {
      if (slot.dataset.mounted) return;
      slot.dataset.mounted = '1';
      const swatch = s => `<span class="cvr-sw" style="--sw:${rgb(s)}"></span>${WORD[s]}`;
      slot.innerHTML = `<label class="chk" title="Every region named and shaded on the map in its side's colour (the region editor's labels); the one under the pointer and the ones this view is about stand out">` +
        `<input type="checkbox" data-cvr${API.on ? ' checked' : ''}>Regions</label>` +
        `<span class="cvr-key faint" ${API.on ? '' : 'hidden'}>${['CT', 'T', 'contested'].map(swatch).join(' ')}</span>`;
    });
  }
  function set(on) {
    API.on = on;
    document.querySelectorAll('[data-cvr]').forEach(c => { c.checked = on; });
    document.querySelectorAll('[data-cv-regions] .cvr-key').forEach(k => { k.hidden = !on; });
    document.dispatchEvent(new CustomEvent('cv-regions', { detail: { on } }));
  }
  document.addEventListener('change', e => { if (e.target.matches && e.target.matches('[data-cvr]')) set(e.target.checked); });

  function hover(radar, x, y, level) {
    const list = onLevel(level), j = API.on && x != null ? radar.regionUnder(list, x, y) : -1, k = j < 0 ? -1 : SHAPES.indexOf(list[j]);
    if (k === under) return false;
    under = k;
    return true;
  }
  // a radar narrower than this on screen (a phone) names only the regions that stand out: forty names at their
  // screen size pile up on a 350-pixel map
  const LABEL_MIN_PX = 480;
  function draw(radar, g, unit, places, level) {
    const want = new Set(places || []), lit = r => SHAPES.indexOf(r) === under || want.has(r.name), list = onLevel(level);
    const narrow = g.canvas && g.canvas.clientWidth && g.canvas.clientWidth < LABEL_MIN_PX;
    radar.into(g, () => {
      radar.regionWash(list.map(r => ({ k: r.name, poly: r.poly, rgb: rgb(r.side), a: radar.REGION.alpha * (lit(r) ? 1 : 0.5) })), `regions${level == null ? '' : level}`,
        radar.floorImg ? radar.floorImg(level) : undefined);
      radar.regionLabels(narrow ? list.filter(lit) : list, unit);
    });
  }
  API.legend = () => ['CT', 'T', 'contested'].map(s => `${esc(WORD[s])}: ${DATA.regions.filter(r => r.s === s).map(r => esc(r.n)).join(', ')}`).join('. ');
  window.CV_REGIONS = API;
  mount(document);
})();
