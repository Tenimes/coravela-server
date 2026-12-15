// What the two saves components share (saves_panel.js on the team overview, saves_map.js on the map overview): the
// stylesheet, the results (results/<map>/saves_<side>.json, src/app/compute/saves.py), the words, and the numbers that
// open their rounds in the shared replay (ctx.replay). A number is a button carrying a set id; one click listener on the
// view's root opens the set, so the components return HTML (they also render under node, where there is no DOM).

import { esc, pct } from '../views/overview_parts.js';

export { esc, pct };

const CSS = new URL('./saves.css', import.meta.url).href;
const ROOTS = new WeakMap();          // the view's root element -> {ctx, sets: Map(id -> replay spec)}

export function css() {
  if (typeof document === 'undefined' || document.querySelector(`link[href="${CSS}"]`)) return;
  document.head.append(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: CSS }));
}

/** The opener of one component on one root: `num(text, rows, title)` is a button opening `rows` in the replay (plain
 *  text when there are none). `prefix` keeps two components' sets apart; each render starts its own sets afresh. */
export function opener(ctx, root, prefix) {
  let st = root && ROOTS.get(root);
  if (root && !st) {
    st = { ctx, sets: new Map() };
    ROOTS.set(root, st);
    if (typeof root.addEventListener === 'function') {
      root.addEventListener('click', (e) => {
        const b = e.target && e.target.closest ? e.target.closest('[data-sv]') : null;
        const spec = b && st.sets.get(b.dataset.sv);
        if (!spec || !st.ctx.replay || typeof st.ctx.replay.open !== 'function') return;
        e.preventDefault();
        st.ctx.replay.open(spec);
      });
    }
  }
  const sets = st ? st.sets : new Map();
  if (st) st.ctx = ctx;
  for (const k of [...sets.keys()]) if (k.startsWith(prefix)) sets.delete(k);
  let n = 0;
  return function num(text, rows, title, cls = '') {
    if (!rows || !rows.length) return `<span class="sv-n is-off ${cls}">${text}</span>`;
    const id = `${prefix}${n++}`;
    sets.set(id, { team: ctx.params.id, mode: 'round', regions: true, title, moment: rows[0].moment || 'the moment',
      rounds: rows.map((r) => ({ demo: r.demo, round: r.round, t0: r.t0, marks: r.marks || [] })) });
    const what = `${rows.length} round${rows.length > 1 ? 's' : ''}`;
    return `<button type="button" class="sv-n ${cls}" data-sv="${id}" title="Open ${what} in the replay: ${esc(title)}"
      aria-label="${esc(text.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim())}: open ${what} in the replay">${text}</button>`;
  };
}

/** The team's maps that have the saves results: [{map, label, T, CT}] (a map without them is left out). */
export async function results(ctx, maps) {
  const team = encodeURIComponent(ctx.params.id);
  const get = (m, side) => ctx.api.get(`/teams/${team}/results/${encodeURIComponent(m)}/saves?side=${side}`, { signal: ctx.signal })
    .catch((e) => { if (e && e.missing) return null; throw e; });
  const out = [];
  for (const m of maps) {
    const [T, CT] = await Promise.all([get(m, 'T'), get(m, 'CT')]);
    if (T && CT) out.push({ map: m, label: m[0].toUpperCase() + m.slice(1), T, CT });
  }
  return out;
}

const mmss = (s) => { s = Math.max(0, Math.floor(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
export const secs = (t) => (t == null ? '–' : `${Math.round(t)}\u00a0s`);
export const money = (v) => `$${Math.round(v).toLocaleString('en-US')}`;
export const who = (res, id) => esc((res.names && res.names[id]) || id);
export const opp = (res, demo) => esc((res.opponents && res.opponents[demo]) || demo);
/** which match a demo is, when the opponent alone does not say: "ewc-2026 m1" from "<event>_<a>-vs-<b>-m1-<map>" */
export function match(res, demo) {
  const name = (res.opponents && res.opponents[demo]) || demo;
  const twice = Object.values(res.opponents || {}).filter((o) => o === name).length > 1;
  const m = /^(?:(.+)_)?.+-(m\d+)-[a-z0-9]+$/.exec(demo);
  return twice && m ? `${esc(m[1] || '')} ${m[2]}`.trim() : '';
}
/** "9 of 14" as a key number: the "of" small (overview.css .ovw-of) */
export const knBig = (r) => (r && r.n ? `${r.k}<span class="ovw-of">of</span>${r.n}` : 'none');
/** "9 of 14" */
export const kn = (r) => (r && r.n ? `${r.k}\u00a0of\u00a0${r.n}` : 'none');

/** The moment of a call: "24 s left on the bomb" once it is down, else "0:45 left". */
export function callClock(c) {
  return c.planted ? `${Math.round(c.left)} s left on the bomb` : `${mmss(c.left)} left`;
}

/** The replay rows of save rounds: from the call, with a mark at each saver's start and each hunted death. */
export function saveRows(res, rows) {
  return rows.map((x) => ({ demo: x.demo, round: x.round, t0: x.t0, moment: 'the call',
    marks: [...x.savers.map((s) => ({ t: s.t, label: `${who(res, s.id)} saves` })),
      ...x.caught.map((c) => ({ t: c.died, label: `${who(res, c.id)} hunted down` }))] }));
}

/** The replay rows of retakes (CT) or post-plants (T): from the plant, with each CT stepping on the site. */
export function plantRows(res, rows) {
  return rows.map((x) => ({ demo: x.demo, round: x.round, t0: x.t, moment: 'the plant',
    marks: [{ t: x.t, label: `Plant ${x.site}` }, ...(x.came || []).map((c) => ({ t: x.t + c.t, label: `${who(res, c.id)} on the site` }))] }));
}

/** a share bar, the other teams as a tick (the overview's meter, in this component's own classes) */
export function bar(share, mark, label) {
  const w = share == null ? 0 : Math.max(0, Math.min(1, share));
  const tick = mark == null ? '' : `<u style="--m:${(Math.max(0, Math.min(1, mark)) * 100).toFixed(1)}%"></u>`;
  return `<span class="sv-bar" role="img" aria-label="${esc(label)}"><i style="--w:${(w * 100).toFixed(1)}%"></i>${tick}</span>`;
}

export const share = (k, n) => (n ? k / n : null);
