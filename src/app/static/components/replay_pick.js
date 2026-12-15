// The replay's dropdowns (replay.js's round, views/replay.js's match and its round filter): one look and one behaviour
// for all. The item on screen is a button; its list opens OVER the page (the browser's top layer, a popover placed
// under the button), never in the sidebar's flow, so opening one moves nothing. Each item may carry its result on its
// left edge (won green, lost red). Up / Down move through the list, Escape folds it, a click anywhere else, a scroll
// of the page under it or a resize folds it. `multi`: a checkbox per item, a click ticks it and the list stays open;
// the button then names the ticked items (none: `empty`, e.g. "All maps"), or says what summary(ticked, items) says;
// `all`: a first item with those words ticks every item, or none when all are. `inline`: no button, the list always
// open in the page's flow (the replay's sidebar: the rounds fill its height); one item: the item on screen lit and
// scrolled into view when it changes; multi: summary()'s words over the list. Its keys are the page's.
//
//   makePick(box, {label, onPick(key | keys), multi, all, summary, inline}) -> {set(items, key | keys, empty), open(on), destroy()}
//   items: [{key, html, cls, text}]: html the item's lines (escaped by the caller: <b> its name, .rp-dd-score, <small>
//   its facts), cls its classes ('won', 'lost', ...), text its name in a multi button; key the item on screen (multi:
//   the ticked keys); empty: the button's words without items (multi: with none ticked)
//   float(panel, anchor, {align}) -> {open(on), destroy()}: the same top-layer placement for any panel (the Replay
//   tab's Several rounds), under `anchor`, its right edges lined up with align 'right'

const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const GAP = 4;              // CSS px between a button and its list
const EDGE = 8;             // CSS px a list keeps from the window's edges

// a panel shown over everything under its anchor: the top layer escapes the sidebar's scroll box and the replay's
// containment (a list inside them was clipped, or pushed the rest down); without the Popover API, in place
export function float(panel, anchor, { align = 'left', onClose = null } = {}) {
  const top = typeof panel.showPopover === 'function';
  if (top) panel.setAttribute('popover', 'manual');
  let on = false;
  function place() {
    if (!top) return;
    const r = anchor.getBoundingClientRect(), vw = document.documentElement.clientWidth, vh = window.innerHeight;
    panel.style.minWidth = `${r.width}px`;
    const w = panel.offsetWidth, left = align === 'right' ? Math.min(vw - EDGE, r.right) - w : Math.min(r.left, vw - EDGE - w);
    const below = vh - r.bottom - GAP - EDGE, above = r.top - GAP - EDGE, up = below < 200 && above > below;
    // the room left on the window: the panel's CSS caps its height by --rp-room too
    panel.style.setProperty('--rp-room', `${Math.floor(up ? above : below)}px`);
    Object.assign(panel.style, { left: `${Math.max(EDGE, left)}px`, top: up ? 'auto' : `${r.bottom + GAP}px`, bottom: up ? `${vh - r.top + GAP}px` : 'auto' });
  }
  // the page moving under an open list (a scroll of the page or of a box holding its button, a resize) folds it: it
  // would float off; a scroll elsewhere (the list's own, the sidebar's open round list beside it) leaves it open
  const off = e => {
    const t = e && e.target, box = t && t.nodeType === 1;
    if (on && !(box && (panel.contains(t) || !t.contains(anchor)))) open(false);
  };
  function open(want) {
    if (want === on) return;
    on = want;
    panel.hidden = !want;
    if (top) { if (want) { panel.showPopover(); place(); } else if (panel.matches(':popover-open')) panel.hidePopover(); }
    if (want) { window.addEventListener('scroll', off, true); window.addEventListener('resize', off); }
    else { window.removeEventListener('scroll', off, true); window.removeEventListener('resize', off); if (onClose) onClose(); }
  }
  return { open, place, isOpen: () => on, destroy: () => open(false) };
}

export function makePick(box, { label, onPick, multi = false, all = '', summary = null, inline = false }) {
  box.classList.add('rp-dd');
  if (multi) box.classList.add('rp-dd-multi');
  if (inline) box.classList.add('rp-dd-inline');
  box.innerHTML = (inline ? `<p class="rp-dd-cur"${multi ? '' : ' hidden'}></p>` : `<button type="button" class="rp-dd-cur" aria-haspopup="listbox" aria-expanded="false" disabled></button>`) +
    `<div class="rp-dd-list" role="listbox" aria-label="${esc(label)}"${multi ? ' aria-multiselectable="true"' : ''}${inline ? '' : ' hidden'}></div>`;
  const cur = box.firstChild, list = box.lastChild;
  // inline: always open, nothing to float or fold
  const pop = inline ? { open() {}, isOpen: () => false } : float(list, cur, { onClose: () => cur.setAttribute('aria-expanded', 'false') });
  let ticked = new Set(), shown = [], none = '', lit = null;
  function open(on) {
    if (inline) return;
    pop.open(on);
    cur.setAttribute('aria-expanded', String(on));
    if (on) {
      const at = list.querySelector('[aria-selected="true"]') || list.firstElementChild;
      if (at) { at.focus({ preventScroll: true }); at.scrollIntoView({ block: 'nearest' }); }
    }
  }
  // the button: the item on screen, or (multi) the ticked items' names
  function face() {
    if (!multi) return;
    const on = shown.filter(i => ticked.has(i.key));
    cur.classList.toggle('is-set', on.length > 0);
    cur.innerHTML = `<b>${esc(summary ? summary(on, shown) : on.length ? on.map(i => i.text || i.key).join(', ') : none)}</b>`;
    list.querySelectorAll('[data-key]').forEach(o => o.setAttribute('aria-selected', String(ticked.has(o.dataset.key))));
    const a = list.querySelector('[data-all]');
    if (a) { a.setAttribute('aria-selected', String(on.length === shown.length)); a.classList.toggle('some', on.length > 0 && on.length < shown.length); }
  }
  function set(items, key, empty = '') {
    shown = items; none = empty;
    cur.disabled = !items.length;
    if (multi) {
      ticked = new Set(Array.isArray(key) ? key : []);
      list.innerHTML = (all && items.length > 1 ? `<button type="button" role="option" class="rp-dd-opt rp-dd-all" data-all="1"><i class="rp-dd-box" ` +
        `aria-hidden="true"></i><b>${esc(all)}</b></button>` : '') + items.map(i => `<button type="button" role="option" class="rp-dd-opt ${i.cls || ''}" ` +
        `data-key="${esc(i.key)}" aria-selected="${ticked.has(i.key)}"><i class="rp-dd-box" aria-hidden="true"></i>${i.html}</button>`).join('');
      face();
    } else {
      const now = items.find(i => i.key === key);
      if (!inline) {
        cur.className = `rp-dd-cur ${now ? now.cls || '' : ''}`;
        cur.innerHTML = now ? now.html : `<b>${esc(empty)}</b>`;
      }
      list.innerHTML = items.map(i => `<button type="button" role="option" class="rp-dd-opt ${i.cls || ''}" data-key="${esc(i.key)}" ` +
        `aria-selected="${i.key === key}">${i.html}</button>`).join('') || (inline && empty ? `<p class="rp-dd-none">${esc(empty)}</p>` : '');
      if (inline) reveal(key);
    }
    if (!items.length) open(false);
  }
  // inline, one item: a new item on screen scrolled into view in the list alone (never the page or the sidebar under
  // it), once it can be seen; the reader's own scrolling is left alone otherwise
  function reveal(key) {
    const o = list.querySelector('[aria-selected="true"]');
    if (key === lit || !o || !list.clientHeight) return;
    lit = key;
    const top = o.offsetTop, h = list.clientHeight;      // the inline list is the options' offset parent (CSS)
    if (top < list.scrollTop || top + o.offsetHeight > list.scrollTop + h) list.scrollTop = Math.max(0, top - (h - o.offsetHeight) / 2);
  }
  if (!inline) cur.addEventListener('click', () => open(!pop.isOpen()));
  list.addEventListener('click', e => {
    if (multi && e.target.closest('[data-all]')) {
      ticked = ticked.size === shown.length ? new Set() : new Set(shown.map(i => i.key));
      face();
      onPick([...ticked]);
      return;
    }
    const o = e.target.closest('[data-key]');
    if (!o) return;
    if (multi) {
      if (ticked.has(o.dataset.key)) ticked.delete(o.dataset.key); else ticked.add(o.dataset.key);
      face();
      onPick([...ticked]);
      return;
    }
    if (!inline) { open(false); cur.focus({ preventScroll: true }); }
    onPick(o.dataset.key);
  });
  // the list's own keys stop here: the replay's (Up / Down the list's rounds, Escape closes) wait until it is folded
  box.addEventListener('keydown', e => {
    if (!pop.isOpen()) return;
    const a = document.activeElement;
    const to = e.key === 'Escape' ? cur : e.key === 'ArrowDown' ? (a === cur ? list.firstElementChild : a.nextElementSibling)
      : e.key === 'ArrowUp' ? a.previousElementSibling : null;
    if (e.key === 'Escape' || e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); e.stopPropagation(); }
    if (e.key === 'Escape') open(false);
    if (to) to.focus({ preventScroll: true });
  });
  const onDoc = e => { if (pop.isOpen() && !box.contains(e.target)) open(false); };
  document.addEventListener('click', onDoc, true);
  return { set, open, destroy: () => { open(false); document.removeEventListener('click', onDoc, true); } };
}
