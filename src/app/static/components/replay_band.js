// The replay's box select (replay.js) while several rounds are on the radar: a drag across the radar draws a box, as on
// a desktop, and the rounds with a player inside it are handed on (the replay then shows only those). The click that
// ends a drag picks no player. Shift + drag is left to the zoom (it pans).
//
//   makeBand(stage, rv, {on, onSelect(keys)}) -> {destroy()}; `on()` false leaves the radar alone; rv.within(box) names
//   the rounds inside a rectangle of the window (review.js)

const DRAG = 4;             // CSS px a press moves before it draws a box (less is a click: a player picked)

export function makeBand(stage, rv, { on, onSelect }) {
  const cv = stage.querySelector('canvas.rv-cv'), host = cv.parentElement;
  const band = Object.assign(document.createElement('div'), { className: 'rp-band', hidden: true });
  host.appendChild(band);
  let d = null, eat = false;
  const rect = e => ({ left: Math.min(d.x, e.clientX), top: Math.min(d.y, e.clientY), right: Math.max(d.x, e.clientX), bottom: Math.max(d.y, e.clientY) });
  cv.addEventListener('pointerdown', e => {
    if (on() && e.button === 0 && !e.shiftKey) d = { x: e.clientX, y: e.clientY, id: e.pointerId, moved: false };
  });
  const move = e => {
    if (!d || e.pointerId !== d.id) return;
    if (!d.moved && Math.hypot(e.clientX - d.x, e.clientY - d.y) < DRAG) return;
    d.moved = true;
    const r = rect(e), h = host.getBoundingClientRect();
    Object.assign(band.style, { left: `${r.left - h.left}px`, top: `${r.top - h.top}px`, width: `${r.right - r.left}px`, height: `${r.bottom - r.top}px` });
    band.hidden = false;
  };
  const end = e => {
    if (!d || e.pointerId !== d.id) return;
    const box = d.moved ? rect(e) : null;
    eat = d.moved; d = null; band.hidden = true;
    if (box) { const keys = rv.within(box); if (keys.length) onSelect(keys); }
  };
  window.addEventListener('pointermove', move);
  window.addEventListener('pointerup', end);
  window.addEventListener('pointercancel', end);
  cv.addEventListener('click', e => { if (eat) { eat = false; e.stopImmediatePropagation(); } }, true);
  return {
    destroy() {
      window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', end); window.removeEventListener('pointercancel', end);
      band.remove();
    },
  };
}
