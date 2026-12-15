// The replay's zoom (replay.js) on the reviewer's view rectangle (review.js view() / baseView(): the part of the map on
// the radar, in radar px): the mouse wheel zooms round the pointer, + and - round the radar's centre, a drag pans while
// zoomed, Fit goes back to the round's own view (a new round starts there). The buttons sit flush in the radar's
// lower left corner.
//
//   makeZoom(stage, rv, {on, pans}) -> {by(f, cx?, cy?), step(+1 | -1), reset(), sync(), zoomed(), destroy()}; `on()` false leaves the
//   radar alone (the Ask chat's inline map); `pans(event)` false leaves a press to something else (several rounds: a
//   plain drag draws a box, replay_band.js; Shift + drag pans)

const RPX = 1024;
const STEP = 1.25;          // one press of + or -
const WHEEL = 1.0015;       // per wheel pixel (a notch is about 100: 14 %)
const MIN_W = 128;          // the closest view, radar px across (an eighth of the map)
const DRAG = 4;             // CSS px a press moves before it pans (less is a click: a player picked)

export function makeZoom(stage, rv, { on = () => true, pans = () => true } = {}) {
  const cv = stage.querySelector('canvas.rv-cv');
  const box = Object.assign(document.createElement('div'), { className: 'rp-zoom' });
  box.setAttribute('role', 'group');
  box.setAttribute('aria-label', 'Zoom');
  box.innerHTML = '<button type="button" data-rpz="in" aria-label="Zoom in (+)" title="Zoom in (+, or the mouse wheel)">+</button>' +
    '<button type="button" data-rpz="out" aria-label="Zoom out (-)" title="Zoom out (-)">&minus;</button>' +
    '<button type="button" data-rpz="fit" aria-label="Fit the round (0)" title="Back to the round\'s own view (0)">Fit</button>';
  cv.parentElement.appendChild(box);     // the radar's own box: the stage around it may be wider (it fills its column)
  const clamp = (x, y, w) => [Math.max(0, Math.min(RPX - w, x)), Math.max(0, Math.min(RPX - w, y)), w];
  const zoomed = () => rv.view().some((v, i) => Math.abs(v - rv.baseView()[i]) > 0.5);
  function sync() {
    stage.toggleAttribute('data-zoomed', zoomed());
    stage.toggleAttribute('data-pan', rv.view()[2] < RPX - 0.5);
  }
  function set(v) { rv.view(v); sync(); }
  // f > 1 zooms in, round the window point (cx, cy) when it is on the radar, else round the view's centre
  function by(f, cx, cy) {
    const [x0, y0, w0] = rv.view(), p = cx != null ? rv.at(cx, cy) : null;
    const px = p ? p.x : x0 + w0 / 2, py = p ? p.y : y0 + w0 / 2;
    const w = Math.max(MIN_W, Math.min(RPX, w0 / f));
    if (Math.abs(w - w0) < 0.01) return;
    set(clamp(px - (px - x0) * w / w0, py - (py - y0) * w / w0, w));
  }
  const step = d => by(d > 0 ? STEP : 1 / STEP);       // + (1) or - (-1), round the view's centre
  box.addEventListener('click', e => {
    const b = e.target.closest('[data-rpz]');
    if (!b) return;
    if (b.dataset.rpz === 'fit') set(null); else step(b.dataset.rpz === 'in' ? 1 : -1);
  });
  cv.addEventListener('wheel', e => {
    if (!on()) return;
    e.preventDefault();
    by(Math.pow(WHEEL, -e.deltaY * (e.deltaMode === 1 ? 33 : 1)), e.clientX, e.clientY);
  }, { passive: false });
  // a drag pans the view (only while some of the map is off the radar); the click that ends it picks no player
  let drag = null, eat = false;
  cv.addEventListener('pointerdown', e => {
    if (!on() || e.button !== 0 || !pans(e) || rv.view()[2] >= RPX - 0.5) return;
    const p = rv.at(e.clientX, e.clientY);
    if (p) drag = { x: e.clientX, y: e.clientY, v: rv.view(), k: p.k, moved: false, id: e.pointerId };
  });
  const move = e => {
    if (!drag || e.pointerId !== drag.id) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < DRAG) return;
    if (!drag.moved) { drag.moved = true; stage.setAttribute('data-panning', ''); }
    set(clamp(drag.v[0] - dx * drag.k, drag.v[1] - dy * drag.k, drag.v[2]));
  };
  const end = () => { if (drag) { eat = drag.moved; drag = null; stage.removeAttribute('data-panning'); } };
  window.addEventListener('pointermove', move);
  window.addEventListener('pointerup', end);
  window.addEventListener('pointercancel', end);
  cv.addEventListener('click', e => { if (eat) { eat = false; e.stopImmediatePropagation(); } }, true);
  const destroy = () => {
    window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', end); window.removeEventListener('pointercancel', end);
  };
  return { by, step, reset: () => set(null), sync, zoomed, destroy };
}
