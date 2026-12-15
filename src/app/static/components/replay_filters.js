// The replay's filters (replay.js): what the radar draws, always in view: a small box of checkboxes at the radar's
// lower left corner under the left team's panel, just above the transport. Two columns: the layers (kill feed, bomb,
// names, opponents, regions) and the grenades by kind under Utility (its own checkbox turns every kind on or off, half
// ticked when some are on). Remembered in localStorage, one set per way of watching: 'round' (one round at a time) and
// 'many' (several rounds at once), so each keeps its own choices. By default every filter is on except Regions; with
// several rounds the kill feed, the bomb and the grenades are off too (the founder: a radar of many rounds is read by
// where the players go). Teammates: the followed player's teammates (off: hidden), usable only while one is followed.
//
//   makeFilters(box, {apply(f), regions(on)}) builds the row in `box`; use(set) switches to a set (loaded from storage
//   and applied), regionsShown(has, on) shows the Regions button when the map has regions, enable(k, on, why) greys a
//   checkbox out (why: its tooltip), state() the set's filters

const KEY = 'coravela.replay.filters.';      // + the set's name
export const UTIL_KINDS = [['smoke', 'Smoke'], ['flash', 'Flash'], ['molotov', 'Molotov'], ['he', 'HE'], ['decoy', 'Decoy']];
const LAYERS = [['kills', 'Kill feed'], ['bomb', 'Bomb'], ['names', 'Names'], ['opp', 'Opponents'], ['mates', 'Teammates']];
// the grenade types each kind covers (the game's incendiary is the CTs' molotov)
const TYPES = { molotov: ['molotov', 'incendiary'] };

export function defaults(set = 'round') {
  const on = set !== 'many';
  return { kills: on, bomb: on, names: true, opp: true, mates: true, regions: false, utils: Object.fromEntries(UTIL_KINDS.map(([k]) => [k, on])) };
}
export function load(set) {
  const f = defaults(set);
  try {
    const got = JSON.parse(localStorage.getItem(KEY + set) || 'null');
    if (got && typeof got === 'object') {
      LAYERS.concat([['regions']]).forEach(([k]) => { if (typeof got[k] === 'boolean') f[k] = got[k]; });
      UTIL_KINDS.forEach(([k]) => { if (got.utils && typeof got.utils[k] === 'boolean') f.utils[k] = got.utils[k]; });
    }
  } catch (e) { /* storage off or a bad entry: the defaults */ }
  return f;
}
function save(set, f) {
  try { localStorage.setItem(KEY + set, JSON.stringify(f)); } catch (e) { /* storage off: not remembered */ }
}
// the grenade types the radar leaves out for these filters
export const hidden = f => UTIL_KINDS.filter(([k]) => !f.utils[k]).flatMap(([k]) => TYPES[k] || [k]);

export function makeFilters(box, { apply, regions }) {
  const chk = (attr, k, w, cls = '') => `<label class="rp-f${cls}"><input type="checkbox" ${attr}="${k}" checked><span>${w}</span></label>`;
  box.innerHTML = `<div class="rp-fg" role="group" aria-label="Layers"><span class="rp-fl">Layers</span>${LAYERS.map(([k, w]) => chk('data-rpf', k, w)).join('')}` +
    `${chk('data-rpf', 'regions', 'Regions')}</div>` +
    `<div class="rp-fg rp-fu" role="group" aria-label="Utility">${chk('data-rpf', 'utils', 'Utility', ' rp-fh')}` +
    `${UTIL_KINDS.map(([k, w]) => chk('data-rpu', k, w)).join('')}</div>`;
  let set = null, f = defaults();
  const reg = box.querySelector('[data-rpf="regions"]').parentElement;
  reg.hidden = true;
  function draw() {
    box.querySelectorAll('[data-rpf]').forEach(c => {
      const k = c.dataset.rpf, on = k === 'utils' ? UTIL_KINDS.filter(([u]) => f.utils[u]).length : f[k];
      c.checked = k === 'utils' ? on === UTIL_KINDS.length : !!on;
      c.indeterminate = k === 'utils' && on > 0 && on < UTIL_KINDS.length;
    });
    box.querySelectorAll('[data-rpu]').forEach(c => { c.checked = !!f.utils[c.dataset.rpu]; });
  }
  box.addEventListener('change', e => {
    const c = e.target.closest('[data-rpf], [data-rpu]');
    if (!c || !set) return;
    const k = c.dataset.rpf;
    if (c.dataset.rpu) f.utils[c.dataset.rpu] = c.checked;
    else if (k === 'utils') UTIL_KINDS.forEach(([u]) => { f.utils[u] = c.checked; });
    else if (k === 'regions') { f.regions = c.checked; regions(f.regions); }
    else f[k] = c.checked;
    save(set, f);
    draw();
    if (k !== 'regions') apply(f);
  });
  return {
    use(name) {
      if (name === set) return;
      set = name; f = load(name);
      draw(); apply(f);
      if (!reg.hidden) regions(f.regions);
    },
    // the Regions checkbox: shown when the map has regions; `on` what the radar shows now (another replay, a view's own
    // regions: true)
    enable(k, on, why = '') {
      const c = box.querySelector(`[data-rpf="${k}"]`);
      if (!c || c.disabled === !on) return;
      c.disabled = !on;
      c.parentElement.title = on ? '' : why;
    },
    regionsShown(has, on) {
      reg.hidden = !has;
      if (has && on != null && on !== f.regions) { f.regions = on; draw(); }
    },
    state: () => JSON.parse(JSON.stringify(Object.assign({ set }, f))),
  };
}
