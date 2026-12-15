// Saves on the team overview (views/team_overview.js calls savesPanel once): every map's lost rounds together
// (results/general/saves.json, src/app/compute/saves.py; one map's are its map overview's): whether a save pays (a full buy next round) as the
// visual, how often the team gives up a lost round on each side and what it keeps as the key numbers beside it, how early
// it gives up as the finding and when it calls it (CTs against Ts at the call) under them; who saves in Details. Each against the other teams (their opponents
// in the same matches, same side). Every count opens its rounds. The retakes and the post-plant are the map overview's
// (components/saves_map.js), not repeated here.

import { bar, css, esc, kn, knBig, money, opener, pct, saveRows, secs } from './saves_common.js';
import { details, head, kpi, kpis, missing, split, sub, vsText } from '../views/overview_parts.js';
import * as Y from './symbol.js';
import { visible } from './roster_shown.js';

const SHOW_CALLS = 6;           // the most frequent counts at the call as cards; the rest in one line

/** The section's HTML; `root` is the view's element (its clicks open the replay). */
export async function savesPanel(ctx, root) {
  css();
  let G = null;
  try {
    G = await ctx.api.get(`/teams/${encodeURIComponent(ctx.params.id)}/results/general/saves`, { signal: ctx.signal });
  } catch (e) {
    if (!(e && e.missing)) throw e;
  }
  if (!G || !G.sides || !G.sides.T || !G.sides.CT) return missing('Saves', ctx.params.id);
  // each side as a map's result reads (names and opponents for the replay's lists)
  const side = (x) => ({ ...x, team: G.team, names: G.names, opponents: G.opponents });
  return block(side(G.sides.T), side(G.sides.CT), G.maps, opener(ctx, root, 'svp'));
}

function block(T, CT, maps, num) {
  const team = esc(CT.team);
  const s = CT.saves.team, o = CT.saves.others;
  const share = s.save_rounds.share;
  return `<section class="ovw-sec sv" aria-labelledby="sv-head">
    ${head('sv-head', 'Saves', lede(CT), `A save: alive at the
      end of a lost round after a last stretch with no damage dealt and no move back towards the bomb or the sites; a player hunted down
      in such a stretch, once the round looked lost, tried to save. Every map together (${maps.length}), ${CT.rounds_on_side.team} CT and
      ${T.rounds_on_side.team} T rounds. Full buy next round: after a CT save with a gun carried, against after their other lost rounds;
      the tick is the other teams. On T a lost round is nearly always played out. Retakes and the post-plant are each map's: its
      map overview.`)}
    ${split(nextBuy(CT, num, team) + calls(CT, num), kpis([
      kpi(num(knBig(s.save_rounds), saveRows(CT, CT.rounds), `${team}: CT saves`), '', 'Lost CT rounds saved',
        vsText(share, `${num(kn(o.save_rounds), saveRows(CT, CT.field_rounds), 'Other teams: CT saves')}`)),
      carryCard(CT, num, team),
      tCard(T, num, team),
    ]))}
    ${details('', players(CT, T, num))}
  </section>`;
}

/** the finding the figures cannot show: how early they give up, when it differs from the other teams */
function lede(CT) {
  const a = CT.saves.team.call.left.median, b = CT.saves.others.call.left.median;
  if (a == null || b == null || Math.abs(a - b) < 5) return '';
  return `CT give up with ${secs(a)} left on the bomb, other teams ${secs(b)}.`;
}

/** what their CT saves carry into the next round: guns (with their value), armour, grenades; each "of" what was kept
 *  at the round's end. Results built before armour and grenades were read show the guns alone. */
function carryCard(CT, num, team) {
  const t = CT.saves.team, g = t.guns, a = t.armour, u = t.utility;
  const rounds = (has) => CT.rounds.filter((x) => x.savers.some(has));
  const line = (icon, n, what, rest) => `<li>${icon}<b>${n}</b><span>${what}${rest ? ` <small>${rest}</small>` : ''}</span></li>`;
  const kinds = u ? Object.entries(u.by || {}).map(([k, n]) => `${Y.util(k)}${n}`).join(' ') : '';
  const lines = [
    line(Y.weapon(Object.keys(g.by_gun || {})[0] || 'AK', 'guns'),
      num(String(g.carried), saveRows(CT, rounds((s) => s.carried)), `${team}: CT saves with a gun carried into the next round`),
      `gun${g.carried === 1 ? '' : 's'}`, `of ${g.kept} kept, ${money(g.value)}`),
    a ? line(Y.sym('gear', 'helmet', 'armour'),
      num(String(a.carried), saveRows(CT, rounds((s) => s.armour_carried)), `${team}: CT saves with armour carried into the next round`),
      'armour', `of ${a.kept} kept, ${a.helmet} with a helmet`) : '',
    u ? line(Y.grenades(),
      num(String(u.carried), saveRows(CT, rounds((s) => s.nades_carried)), `${team}: CT saves with grenades carried into the next round`),
      `grenade${u.carried === 1 ? '' : 's'}`, `of ${u.kept} kept`) : '',
  ].join('');
  return `<li class="ovw-kpi sv-carry">
    <span class="ovw-kpi__label">Carried into the next round</span>
    <ul>${lines}</ul>
    ${kinds ? `<span class="ovw-kpi__note sv-carry__kinds" aria-label="grenades kept by kind">${kinds}</span>` : ''}
  </li>`;
}

/** whether a save pays: a full buy next round after a save against after other losses */
function nextBuy(CT, num, team) {
  const nx = CT.saves.team.next, on = CT.saves.others.next;
  const after = CT.rounds.filter((x) => x.savers.some((s) => s.carried) && x.next_buy);
  const row = (label, r, other, count) => `<div><span>${label}</span>${bar(r.full.share, other.full.share, `${label}: full buy ${kn(r.full)}, other teams ${pct(other.full.share)}`)}<b>${count}</b></div>`;
  return `<div class="sv-next">${sub('Full buy next round')}
    <div class="ovw-tempo is-ruled">${row('After a save', nx.carried, on.carried, num(kn(nx.carried.full), saveRows(CT, after.filter((x) => x.next_buy === 'full')), `${team}: full buy after a save`))}${row('Other losses', nx.other, on.other, kn(nx.other.full))}</div></div>`;
}

function tCard(T, num, team) {
  const s = T.saves.team, o = T.saves.others;
  return kpi(`${num(String(s.save_rounds.k), saveRows(T, T.rounds), `${team}: T saves`)}<span class="ovw-of">of</span>${s.lost}`, '',
    'Lost T rounds they tried to save', `other teams ${num(kn(o.save_rounds), saveRows(T, T.field_rounds), 'Other teams: T saves')}`);
}

function calls(CT, num) {
  const men = (rows) => {
    const by = new Map();
    for (const x of rows) {
      const k = `${x.call.us}v${x.call.them}`;
      by.set(k, [...(by.get(k) || []), x]);
    }
    return [...by.entries()].sort((a, b) => b[1].length - a[1].length);
  };
  const others = new Map(men(CT.field_rounds));
  const all = men(CT.rounds);
  const rare = all.slice(SHOW_CALLS);
  const items = all.slice(0, SHOW_CALLS).map(([k, rows]) => {
    const [us, them] = k.split('v');
    const left = rows.map((x) => x.call.left).sort((a, b) => a - b);
    const med = left[Math.floor((left.length - 1) / 2)];
    return `<li>${num(`<b>${us}</b><i>v</i><b>${them}</b>`, saveRows(CT, rows), `CT saves at ${us} against ${them}`, 'sv-chip')}
      <span>${rows.length} round${rows.length > 1 ? 's' : ''}, ${secs(med)} on the bomb<small>other teams ${(others.get(k) || []).length}</small></span></li>`;
  }).join('');
  return `<div class="sv-calls">${sub('When they give up on CT', 'CTs against Ts alive at the call, in their CT save rounds')}
    <ol>${items || '<li class="sv-none">No CT saves.</li>'}</ol>
    ${rare.length ? `<p class="sv-note">Also ${rare.map(([k, rows]) => `${num(k.replace('v', ' v '), saveRows(CT, rows), `CT saves at ${k.replace('v', ' against ')}`)}${rows.length > 1 ? ` (${rows.length})` : ''}`).join(', ')}.</p>` : ''}</div>`;
}

/** the gun he carries out of a save most often, as its icon: the AWP saved reads at a glance */
function carriedGun(CT, p) {
  const n = {};
  CT.rounds.forEach((x) => x.savers.forEach((s) => { if (s.id === p.id && s.carried && s.gun) n[s.gun] = (n[s.gun] || 0) + 1; }));
  const [gun, k] = Object.entries(n).sort((a, b) => b[1] - a[1])[0] || [];
  return gun ? ` ${Y.weapon(gun, `carried most: ${gun}, ${k} of ${p.carried}`)}` : '';
}

function players(CT, T, num) {
  const ts = new Map(T.players.map((p) => [p.id, p]));
  const rows = visible(CT.players).map((p) => {
    const t = ts.get(p.id) || { saved: 0, caught: 0, lost: 0, rounds: [] };
    const mine = (res, keys) => res.rounds.filter((x) => keys.includes(x.key));
    return `<tr><th scope="row">${esc(p.name)}${p.standin ? ' <small>stand-in</small>' : ''}</th>
      <td>${num(String(p.saved), saveRows(CT, mine(CT, p.rounds)), `${p.name}: CT saves`)} <small>of ${p.lost}</small></td>
      <td>${p.caught}</td><td>${p.carried}${carriedGun(CT, p)}</td>
      <td>${num(String(t.saved + t.caught), saveRows(T, mine(T, t.rounds)), `${p.name}: T saves`)} <small>of ${t.lost}</small></td></tr>`;
  }).join('');
  return `<div class="sv-who">${sub('Who saves', 'lost rounds he saved in (alive at the end) out of the lost rounds he played')}
    <table class="sv-table"><thead><tr><th scope="col">Player</th><th scope="col">CT saves</th><th scope="col">Hunted down</th>
    <th scope="col">Guns carried</th><th scope="col">T saves tried</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}
