// What the two movement components share (movement_panel.js on the Team overview, movement_map.js on the Map
// overview): their stylesheet, the results they read (results/<map>/movement_<side>.json, src/app/compute/movement.py)
// and the rounds behind a number, opened in the shared replay (ctx.replay). A number that has rounds is a button;
// `rounds(list, text, what)` registers its list ([[round key, moment], ...]) and the section's one click handler
// (`wire`) opens it, each round at its moment.

import { esc, result } from '../views/overview_parts.js';

let styled = false;
export function movementStyle() {
  if (styled || typeof document === 'undefined') return;
  styled = true;
  const link = document.createElement('link');
  link.rel = 'stylesheet';
  link.href = new URL('./movement.css', import.meta.url).href;
  document.head.append(link);
}

export const SIDES = ['T', 'CT'];

/** The team's movement results: {map: {T, CT}} for every map that has both, from the results listing. */
export async function movementResults(ctx, id, only = null) {
  const base = `/teams/${encodeURIComponent(id)}/results`;
  let maps = only ? [only] : [];
  if (!only) {
    const listing = await result(ctx, base);
    maps = Object.entries((listing && listing.maps) || {}).filter(([, k]) => k.movement_T && k.movement_CT).map(([m]) => m).sort();
  }
  const out = {};
  for (const m of maps) {
    const [t, ct] = await Promise.all(SIDES.map((s) => result(ctx, `${base}/${encodeURIComponent(m)}/movement?side=${s}`)));
    if (t && ct) out[m] = { T: t, CT: ct };
  }
  return out;
}

export const mapName = (m) => m.charAt(0).toUpperCase() + m.slice(1);

/** A registry of round lists for one section: rounds() writes the button, open(i) plays the list. */
export function roundLists() {
  const lists = [];
  return {
    lists,
    /** `list`: [[key, t], ...]; `text`: the button's words (a count); `what`: the replay's title */
    rounds(list, text, what, moment = 'the moment') {
      if (!list || !list.length) return `<span class="mv-n">${text}</span>`;
      lists.push({ list, what, moment });
      return `<button type="button" class="mv-r" data-mvr="${lists.length - 1}" title="Watch the ${list.length} round${list.length === 1 ? '' : 's'}">${text}</button>`;
    },
  };
}

/** Opens a registered list in the shared replay: each round at its moment, earliest first. */
export function openList(ctx, team, item) {
  if (!item || !ctx.replay || typeof ctx.replay.open !== 'function') return;
  const rows = item.list.map(([key, t]) => {
    const i = key.lastIndexOf(':');
    return { demo: key.slice(0, i), round: +key.slice(i + 1), t0: t == null ? undefined : t };
  });
  ctx.replay.open({ team, rounds: rows, mode: 'round', title: item.what, moment: item.moment });
}

/** One click handler on the section: a round button opens its list; `extra(e)` handles the section's own controls. */
export function wire(root, ctx, team, reg, extra = null) {
  root.addEventListener('click', (e) => {
    const b = e.target.closest('[data-mvr]');
    if (b && root.contains(b)) { openList(ctx, team, reg.lists[+b.dataset.mvr]); return; }
    if (extra) extra(e);
  });
}

/** after the view has written its HTML: fn(node) once the node with `sel` is in `el` (never under node.js tests) */
export function afterRender(el, sel, fn) {
  if (typeof document === 'undefined' || !el || typeof el.querySelector !== 'function') return;
  const go = (tries) => {
    const node = el.querySelector(sel);
    if (node) fn(node);
    else if (tries > 0) setTimeout(() => go(tries - 1), 30);
  };
  setTimeout(() => go(20), 0);
}

export { esc };
