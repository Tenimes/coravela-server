// The Team overview's movement panel (views/team_overview.js): how the five move over every map, per side, each number
// next to the other teams' (their opponents in the same matches, same side), from results/general/movement.json
// (src/app/compute/movement.py; one map's is its map overview's). Per side: when they reach the key areas as the visual, the largest gap to the other
// teams marked on it (a sentence only when the chart cannot show it), three key numbers beside it (T: the stop, default
// then the hit, a lurker; CT: help on the hit site, before the plant, a rotation on foot), and in Details the rest: the
// other gaps, pack or split, each player's lane, how far apart they play and how much ground they cover. Every count
// with rounds opens them in the shared replay (ctx.replay).
//
//   movementPanel(el, ctx) -> the section's HTML (a note when not computed yet); it wires itself once written.

import { NB, bandKey, details, esc, few, head, kpi, kpis, missing, pct, secs, split, style, sub, vsText } from '../views/overview_parts.js';
import { SIDES, afterRender, movementStyle, roundLists, wire } from './movement_common.js';
import { visible } from './roster_shown.js';

const SHAPES = [['pack', 'Pack'], ['split', 'Split in two'], ['loose', 'Spread out']];
const LANES = [['Spawn', 'Spawn'], ['A', 'A side'], ['Mid', 'Mid'], ['B', 'B side']];
const M = 0.0254;      // a game unit in metres (src/report/glossary.py UNIT_M)

export async function movementPanel(el, ctx) {
  style();
  movementStyle();
  const id = ctx.params.id;
  let G = null;
  try { G = await ctx.api.get(`/teams/${encodeURIComponent(id)}/results/general/movement`, { signal: ctx.signal }); } catch (e) {
    if (!(e && e.missing)) throw e;
  }
  if (!G || !G.sides || !G.sides.T || !G.sides.CT) return missing('Movement', id);
  // each side as a map's result reads it (the team's name and the rules are the file's)
  const all = Object.fromEntries(SIDES.map((s) => [s, { ...G.sides[s], team: G.team, rule: G.rule }]));
  const state = { side: 'T', reg: null };
  afterRender(el, '[data-mv-panel]', (root) => {
    const body = root.querySelector('.mv-body');
    const draw = () => {
      const open = !!body.querySelector('details[open]');       // a side switch keeps Details as it was
      state.reg = roundLists();
      body.innerHTML = sideBody(all[state.side], state.reg);
      if (open) body.querySelector('details').open = true;
      root.querySelector('.ovw-ask__pop').innerHTML = how(all, G.maps);
      root.querySelectorAll('[data-mvside]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.mvside === state.side)));
    };
    wire(root, ctx, id, { get lists() { return state.reg ? state.reg.lists : []; } }, (e) => {
      const s = e.target.closest('[data-mvside]');
      if (s) { state.side = s.dataset.mvside; draw(); }
    });
  });
  state.reg = roundLists();
  const first = all[state.side];
  const switches = `<div class="mv-switch">
      <div class="mv-seg" role="group" aria-label="Side">${SIDES.map((s) => `<button type="button" data-mvside="${s}" aria-pressed="${s === state.side}">On ${s}</button>`).join('')}</div>
    </div>`;
  return `<section class="ovw-sec mv" aria-labelledby="ovw-move" data-mv-panel>
    ${head('ovw-move', 'Movement', '', how(all, G.maps), switches)}
    <div class="mv-body">${sideBody(first, state.reg)}</div>
  </section>`;
}

/** the "?": how both sides are read, every map together */
function how(both, maps) {
  return `Every map together (${maps.length}); each map on its own: its map overview. Read up to the plant, living players only. A band is the middle half of the rounds they got there, its dot the median; the
    line under it is the other teams. The marked area is the largest gap to the other teams. On T: ${tMethod(both.T)} On CT:
    ${ctMethod(both.CT)} An underlined count opens its rounds in the replay.`;
}

/** the largest gap: marked on the key areas' chart when it is about one, else said in a sentence */
function sideBody(R, reg) {
  const f = R.findings[0];
  const mark = f && /^(reach|early|reached):/.test(f.id) ? f.id.split(':')[1] : null;
  const lede = f && !mark ? `<p class="ovw-lede mv-lede">${esc(f.text)} ${reg.rounds(f.rounds, `Watch ${f.rounds.length}`, f.text, 'the moment')}</p>` : '';
  return `${lede}
    ${split(`${reach(R, reg, mark)}${R.side === 'CT' ? holding(R) : ''}`, R.side === 'T' ? tFacts(R, reg) : ctFacts(R, reg))}
    ${details('', `${findings(R, reg)}
      ${lanes(R, reg)}
      <div class="mv-two">${shapes(R, reg)}${clockCharts(R)}</div>`)}`;
}

// ── the gaps ──────────────────────────────────────────────────────────────────────────────────────────────────────
function findings(R, reg) {
  const more = R.findings.slice(1);       // the largest is the section's sentence
  if (!more.length) return '';
  const rows = more.map((f, i) => `<li><b class="num">${i + 2}</b><p>${esc(f.text)}</p>
    ${reg.rounds(f.rounds, `Watch ${f.rounds.length}`, f.text, 'the moment')}</li>`).join('');
  return `<div class="mv-finds">${sub(`The other gaps on ${R.side}`, 'large for their counts, largest first')}<ol>${rows}</ol></div>`;
}

// ── time to the key areas ─────────────────────────────────────────────────────────────────────────────────────────
const at = (t, X) => `${(Math.max(0, Math.min(X, t)) / X * 100).toFixed(2)}%`;
function band(s, X, cls) {
  if (!s || !s.n) return '';
  return `<span class="ovw-band ${cls}" style="--a:${at(s.q1, X)};--b:${at(s.q3, X)};--m:${at(s.median, X)}"><i></i></span>`;
}
/** the seconds under the bars: in reach() it is the list's last row, so it sits in the bars' own column */
function axis(X) {
  const ticks = [];
  for (let t = 0; t <= X; t += 15) ticks.push(`<span style="--x:${at(t, X)}">${t}${t + 15 > X ? `${NB}s` : ''}</span>`);
  return `<div class="ovw-axis mv-axis" aria-hidden="true">${ticks.join('')}</div>`;
}

function reach(R, reg, mark = null) {
  const X = R.rule.clock_sec, who = R.side;
  // on CT the regions by the sites are where a normal setup stands (reached nearly every round): holding() says it
  const rows = R.reach.filter((a) => !(R.side === 'CT' && /_entrance$/.test(a.id))).map((a) => {
    const tm = a.team, ot = a.others;
    const count = reg.rounds(tm.rounds, `${tm.reached.k} of ${tm.reached.n}`, `${R.team}'s first ${who} in ${a.label}`, `they reach ${a.label}`);
    const cls = [few(tm.time.n) ? 'is-few' : '', a.id === mark ? 'is-mark' : ''].filter(Boolean).join(' ');
    return `<li class="${cls}" title="${esc(a.label)}: ${tm.time.n ? `${secs(tm.time.median)} in` : 'never'}; other teams ${secs(ot.time.median)}"><span class="ovw-line__label">${esc(a.label)}</span>
      <span class="mv-n">${count}</span><span class="mv-n is-others">${ot.reached.k}${NB}of${NB}${ot.reached.n}</span>
      <span class="ovw-line__track" role="img" aria-label="${esc(a.label)}: ${esc(R.team)} ${secs(tm.time.median)}, other teams ${secs(ot.time.median)}">${band(ot.time, X, 'is-others')}${band(tm.time, X, 'is-team')}</span></li>`;
  }).join('');
  return `<div class="ovw-line mv-reach">${sub(`The first ${who} in each key area`)}
    <ol><li class="mv-reach__head" aria-hidden="true"><span></span><span>${esc(R.team)}</span><span>other teams</span></li>${rows}
    <li class="mv-reach__axis" aria-hidden="true"><span></span><span></span><span></span>${axis(X)}</li></ol>${bandKey(esc(R.team))}</div>`;
}

/** CT: how many players hold each site, on average, at the lanes' moment, against the other teams */
function holding(R) {
  const L = R.lanes, n = R.n;
  if (!L || !n || !n.team || !n.others) return '';
  const avg = (w, k) => (L[w][k] ? L[w][k].k / n[w] : 0);
  const rows = [['A', 'A site'], ['Mid', 'Mid'], ['B', 'B site']].map(([k, label]) => {
    const a = avg('team', k), b = avg('others', k);
    return `<li><span class="ovw-line__label">${label}</span><span class="mv-n">${a.toFixed(1)}</span><span class="mv-n is-others">${b.toFixed(1)}</span>
      <span class="mv-hold" role="img" aria-label="${label}: ${esc(R.team)} ${a.toFixed(1)} players, other teams ${b.toFixed(1)}">
      <i class="is-team" style="--w:${(a / 5 * 100).toFixed(1)}%"></i><i class="is-others" style="--w:${(b / 5 * 100).toFixed(1)}%"></i></span></li>`;
  }).join('');
  return `<div class="ovw-line mv-reach mv-holding">${sub('Players holding each site', `on average, ${Math.round(L.t)}${NB}s in`)}
    <ol><li class="mv-reach__head" aria-hidden="true"><span></span><span>${esc(R.team)}</span><span>other teams</span></li>${rows}</ol></div>`;
}

// ── pack or split ─────────────────────────────────────────────────────────────────────────────────────────────────
function stack(block, cls) {
  return `<span class="mv-stack ${cls}">${SHAPES.map(([k]) => `<i class="is-${k}" style="--w:${((block[k].share || 0) * 100).toFixed(1)}%"></i>`).join('')}</span>`;
}

function shapes(R, reg) {
  const rows = R.shapes.map((row) => {
    const tm = row.team, n = tm.pack.n;
    const counts = SHAPES.map(([k, label]) => `<span class="mv-key is-${k}"><i aria-hidden="true"></i>${label} ${reg.rounds(tm.rounds[k], `${tm[k].k}`, `${R.team}: ${label.toLowerCase()} ${row.t} s in`, `${row.t} s in`)}<small> ${pct(row.others[k].share)}</small></span>`).join('');
    return `<li class="${few(n) ? 'is-few' : ''}"><span class="mv-shape__t"><b class="num">${row.t}<small>${NB}s</small></b><small>${n}${NB}rounds</small></span>
      <div class="mv-shape__bars" role="img" aria-label="${row.t} s in: ${SHAPES.map(([k, l]) => `${l} ${pct(tm[k].share)}, other teams ${pct(row.others[k].share)}`).join('; ')}">${stack(tm, 'is-team')}${stack(row.others, 'is-others')}</div>
      <p class="mv-shape__keys">${counts}</p></li>`;
  }).join('');
  return `<div class="mv-shapes">${sub('Pack or split', `with ${R.rule.min_alive} or more alive; a pack: all but one within ${Math.round(R.rule.pack_u * M)}${NB}m on foot of each other. The thin bar and the grey numbers are the other teams`)}
    <ol>${rows}</ol></div>`;
}

// ── spread and ground over the round ──────────────────────────────────────────────────────────────────────────────
/** a round number above `v` for the y axis: 1, 2 or 5 times a power of ten */
function nice(v) {
  const p = 10 ** Math.floor(Math.log10(Math.max(v, 1e-9)));
  return [1, 2, 5, 10].map((m) => m * p).find((x) => x >= v);
}

function chart(R, key, label, unit, scale) {
  const c = R.clock, W = 320, H = 150, X = c.t[c.t.length - 1];
  const pts = (w) => c.t.map((t, j) => [t, c[w][key][j]]).filter(([, s]) => s && s.n >= 5);
  const tm = pts('team'), ot = pts('others');
  const top = nice(Math.max(1, ...tm.map(([, s]) => s.q3 * scale), ...ot.map(([, s]) => s.median * scale)) * 1.05);
  const x = (t) => 30 + (t / X) * (W - 40), y = (v) => H - 22 - (v / top) * (H - 34);
  const line = (p, f) => p.map(([t, s], i) => `${i ? 'L' : 'M'}${x(t).toFixed(1)},${y(f(s) * scale).toFixed(1)}`).join('');
  const area = tm.length ? `${line(tm, (s) => s.q3)}${tm.slice().reverse().map(([t, s]) => `L${x(t).toFixed(1)},${y(s.q1 * scale).toFixed(1)}`).join('')}Z` : '';
  const ticks = [0, 30, 60, 90].filter((t) => t <= X).map((t) => `<text x="${x(t)}" y="${H - 6}" class="mv-tick">${t}</text>`).join('');
  const ylab = [top / 2, top].map((v) => `<line x1="30" x2="${W - 10}" y1="${y(v)}" y2="${y(v)}" class="mv-grid"/><text x="26" y="${y(v) + 3}" class="mv-tick mv-tick--y">${Math.round(v)}</text>`).join('');
  const last = (p) => p[p.length - 1];
  // the two end labels, pushed apart when their lines end close together (the team's above when higher)
  const ends = [tm, ot].map((p) => (p.length ? y(last(p)[1].median * scale) : null));
  if (ends[0] != null && ends[1] != null && Math.abs(ends[0] - ends[1]) < 13) {
    const up = ends[0] <= ends[1] ? 0 : 1, mid = (ends[0] + ends[1]) / 2;
    ends[up] = mid - 6.5; ends[1 - up] = mid + 6.5;
  }
  const tag = (p, cls, words, j) => (p.length ? `<text x="${x(last(p)[0]) + 6}" y="${ends[j] + 3}" class="mv-tag ${cls}">${words}</text>` : '');
  const mid = tm.find(([t]) => t === R.rule.spread_at_sec), om = ot.find(([t]) => t === R.rule.spread_at_sec);
  return `<figure class="mv-chart"><figcaption><b>${label}</b> <span>${unit}; ${R.rule.spread_at_sec}${NB}s in: ${esc(R.team)} ${mid ? Math.round(mid[1].median * scale) : '–'}, other teams ${om ? Math.round(om[1].median * scale) : '–'}</span></figcaption>
    <svg viewBox="0 0 ${W + 60} ${H}" role="img" aria-label="${label}, ${esc(R.team)} against the other teams, every ${R.rule.bin_sec} s">
      ${ylab}<line x1="30" x2="${W - 10}" y1="${y(0)}" y2="${y(0)}" class="mv-base"/>${ticks}<text x="26" y="${y(0) + 3}" class="mv-tick mv-tick--y">0</text>
      <path d="${area}" class="mv-area"/><path d="${line(ot, (s) => s.median)}" class="mv-line is-others"/><path d="${line(tm, (s) => s.median)}" class="mv-line is-team"/>
      ${tag(tm, 'is-team', esc(R.team), 0)}${tag(ot, 'is-others', 'others', 1)}
    </svg></figure>`;
}

function clockCharts(R) {
  return `<div class="mv-clock">${sub('Over the round: how far apart, ground covered', `the median every ${R.rule.bin_sec}${NB}s while 5 or more rounds are left before the plant; the shaded band is the middle half of ${esc(R.team)}'s rounds`)}
    <div class="mv-charts">${chart(R, 'spread', 'How far apart', 'metres on foot between the living players', M)}${chart(R, 'ground', 'Ground covered', 'regions outside their spawn one of them stood in', 1)}</div></div>`;
}

// ── lanes ─────────────────────────────────────────────────────────────────────────────────────────────────────────
function laneBar(shares, reg, list, who, t) {
  return `<span class="mv-lanes__bar">${LANES.map(([k, label]) => {
    const s = shares[k] || { share: 0, k: 0 };
    if (!s.share) return '';
    const inner = reg && list && list[k] ? reg.rounds(list[k], `${s.k}`, `${who}: ${label} ${t} s in`, `${t} s in`) : `<span class="mv-n">${pct(s.share)}</span>`;
    return `<i class="is-${k}" style="--w:${(s.share * 100).toFixed(1)}%" title="${label}: ${pct(s.share)}">${s.share >= 0.09 ? inner : ''}</i>`;
  }).join('')}</span>`;
}

function lanes(R, reg) {
  const L = R.lanes, t = L.t;
  const rows = visible(L.players).map((p) => {
    const shares = Object.fromEntries(p.lanes.map((x) => [x.lane, x]));
    return `<li class="${few(p.n) ? 'is-few' : ''}"><span class="mv-lanes__who">${esc(p.name)}${p.standin ? ' <small class="ovw-standin">stand-in</small>' : ''}<small>${p.n} rounds; ${p.regions.map((r) => `${esc(r.region)} ${r.k}`).join(', ')}</small></span>
      ${laneBar(shares, reg, p.rounds, p.name, t)}</li>`;
  }).join('');
  const sum = (who, s, list) => `<li class="mv-lanes__all"><span class="mv-lanes__who">${who}<small>every living player</small></span>${laneBar(s, list ? reg : null, list, who, t)}</li>`;
  const legend = LANES.map(([k, label]) => `<span class="mv-key is-${k}"><i aria-hidden="true"></i>${label}</span>`).join('');
  return `<div class="mv-lanes">${sub(`Where each player is ${t}${NB}s in`, 'his three regions then; a number opens his rounds')}
    <p class="mv-legend">${legend}</p>
    <ol>${rows}${sum(`All of ${esc(R.team)}`, L.team, L.rounds)}${sum('Other teams', L.others, null)}</ol></div>`;
}

// ── the side's own key numbers ────────────────────────────────────────────────────────────────────────────────────
function tFacts(R, reg) {
  const s = R.stop.team, o = R.stop.others;
  const lk = R.lurk.team, lo = R.lurk.others;
  return kpis([
    kpi(whole(s.stop.median), 's', 'They stop', `in ${reg.rounds(s.stopped.rounds, `${s.stop.n} of ${s.n}`, `${R.team}: the stop`, 'they stop')} rounds, other teams ${secs(o.stop.median)}`),
    kpi(reg.rounds(s.rounds.default, fig(s.default), `${R.team}: default, then the hit`, 'they stop'), '', 'Default, then the hit', `${vsText(s.default.share, pct(o.default.share))}; of the rounds with a hit`),
    kpi(reg.rounds(lk.rounds, fig(lk), `${R.team}: a lurker`, 'the attempt'), '', 'Site attempts with a lurker', vsText(lk.share, pct(lo.share))),
  ]);
}

function tMethod(R) {
  const s = R.stop.team, o = R.stop.others, lk = R.lurk.team;
  return `The stop: no more than ${R.rule.still_moving} of them running for ${R.rule.still_sec}${NB}s after leaving spawn; a default: the
    hit ${R.rule.default_wait_sec}${NB}s or more after it. From the stop to the hit they wait ${secs(s.wait.median)} (median; other teams
    ${secs(o.wait.median)}); they hit straight away in ${s.straight.k} of ${s.straight.n} rounds with a hit (other teams ${pct(o.straight.share)}).
    The lurker's places: ${lk.regions.map((r) => esc(r.region)).join(', ') || 'none'}; who lurks: ${visible(lk.players || []).slice(0, 3).map((x) => `${esc(x.name)} ${x.k}`).join(', ') || 'nobody'}.`;
}

function ctFacts(R, reg) {
  const a = R.rotations.team, b = R.rotations.others;
  const when = (g) => (g == null ? '–' : g >= 0.5 ? `${Math.round(g)}${NB}s after` : g <= -0.5 ? `${Math.round(-g)}${NB}s before` : 'with it');
  const help = a.help.median;
  return kpis([
    kpi(help == null ? '–' : Math.abs(Math.round(help)), help == null ? '' : 's', `Help arrives ${help == null ? '' : help >= 0.5 ? 'after the hit' : help <= -0.5 ? 'before the hit' : 'with the hit'}`,
      `in ${reg.rounds(a.help_rounds, `${a.help.n} of ${a.hits}`, `${R.team}: help on the hit site`, 'the hit')} hits, other teams ${when(b.help.median)}`),
    kpi(fig(a.before_plant), '', 'Help before the plant', vsText(a.before_plant.share, pct(b.before_plant.share))),
    kpi(whole(a.trip.median), 's', 'A rotation on foot', `${a.trip.n} rotations, other teams ${secs(b.trip.median)}`),
  ]);
}

function ctMethod(R) {
  const s = R.stop.team, o = R.stop.others;
  return `Help: in the rounds the Ts hit a site, the first CT who was elsewhere at the hit reaching it. They stop at
    ${secs(s.stop.median)} in ${s.stop.n} of ${s.n} rounds (other teams ${secs(o.stop.median)}).`;
}

const whole = (t) => (t == null ? '–' : Math.round(t));
const fig = (r) => `${r.k}<span class="ovw-of">of</span>${r.n}`;
