// Map overview (#/team/<id>/map/<map>): the team on one map, both sides (results/<map>/map_overview_T.json and _CT,
// src/app/compute/map_overview.py). The scores; each side's three key numbers and where the bomb went down; after the
// plant (components/saves_map.js); each against the other teams (their opponents in the same matches, same side).
// Plans and buys are each side's Details, where they move (components/movement_map.js) is folded. Each side's
// formations and indicators are the header's links.

import { NB, details, head, esc, few, kpi, kpis, meter, missing, of, pct, rateText, regionMap, regionMaps, result, style, sub } from './overview_parts.js';
import { mapSummary } from '../components/map_summary.js';
import { movementMap } from '../components/movement_map.js';
import { savesMap } from '../components/saves_map.js';
import * as Y from '../components/symbol.js';

const SIDES = ['T', 'CT'];
// the round's four buy classes (layer 2): its eco holds what the Economy tab splits into eco and half buy
const BUY = { pistol: 'Pistol', eco: 'Eco or half buy', force: 'Force buy', full: 'Full buy' };

export async function render(el, ctx) {
  style();
  const { id, map } = ctx.params;
  const team = ctx.team && ctx.team.id === id ? ctx.team : null;
  if (team && !(team.demos || []).some((d) => d.map === map)) {
    const name = ((ctx.maps || []).find((m) => m.key === map) || { name: map }).name;
    el.innerHTML = `<div class="ovw"><section class="ovw-sec ovw-missing">
      <header class="ovw-head"><h2 class="ovw-title">${esc(name)}</h2>
      <p class="ovw-lede">${esc(team.name || id)} has no ${esc(name)} demos yet. Add them on the Demos tab and this page fills in.</p></header>
      <p><a class="pill" href="#/team/${encodeURIComponent(id)}/demos">Open the demos</a></p></section></div>`;
    return;
  }
  const base = `/teams/${encodeURIComponent(id)}/results/${encodeURIComponent(map)}/map_overview`;
  const [t, ct, regions] = await Promise.all([result(ctx, `${base}?side=T`), result(ctx, `${base}?side=CT`),
    result(ctx, `/regions/${encodeURIComponent(map)}`).catch(() => null)]);
  if (!t || !ct) {
    el.innerHTML = `<div class="ovw">${missing('Map overview', id)}</div>`;
    return;
  }
  // the team's other maps, for the summary's "than on their other maps"
  const rest = [...new Set((team?.demos || []).map((d) => d.map))].filter((m) => m !== map);
  const others = await Promise.all(rest.map(async (m) => {
    const b = `/teams/${encodeURIComponent(id)}/results/${encodeURIComponent(m)}/map_overview`;
    const [T, CT] = await Promise.all([result(ctx, `${b}?side=T`), result(ctx, `${b}?side=CT`)]);
    return { T, CT };
  }));
  el.innerHTML = `<div class="ovw">
    ${summarySection(mapSummary(t, ct, others))}
    ${hero(t, ct)}
    <div class="ovw-sides">${SIDES.map((s) => sideSection(s === 'T' ? t : ct)).join('')}</div>
    ${await savesMap(ctx, el)}
    ${await movementMap(el, ctx)}
  </div>`;
  regionMaps(el, ctx, map, regions);
}

function summarySection(text) {
  return `<section class="ovw-sec ovw-short" aria-labelledby="ovw-short">
    ${head('ovw-short', 'Summary', '', `Read from this map's results below and the team's other maps. A trait is said only when the
      difference holds up in these rounds; the exact counts are in each section.`)}
    ${text}
  </section>`;
}

const mapName = (r) => r.map[0].toUpperCase() + r.map.slice(1);

/** the map's result first: maps won, rounds won, each match's score and pistols */
function hero(t, ct) {
  const team = esc(t.team);
  return `<section class="ovw-hero" aria-labelledby="ovw-map">
    <h2 class="ovw-hero__title" id="ovw-map"><span class="num">${t.maps_won.k}<span class="ovw-of">of</span>${t.maps_won.n}</span> ${esc(mapName(t))} maps won</h2>
    <p class="ovw-lede">${team} won ${of(t.all_rounds)} rounds here (${pct(t.all_rounds.share)}).</p>
    ${matchList(t, ct)}
  </section>`;
}

// each site's share of the plants ("70% on A, 30% on B")
const plantShare = (p, s) => {
  const a = (p.sites.A || { n: 0 }).n, b = (p.sites.B || { n: 0 }).n;
  return a + b ? (p.sites[s] || { n: 0 }).n / (a + b) : 0;
};
const siteWords = (p) => ['A', 'B'].map((s) => `${pct(plantShare(p, s))}${NB}on${NB}${s}`).join(', ');

/** The radar with each site's regions washed in its site colour (A lilac, B teal) by its share of the plants (`who`:
 *  team or others), the site named. */
function siteMap(r, who) {
  const p = r.plants[who];
  const planted = (p.sites.A || { n: 0 }).n + (p.sites.B || { n: 0 }).n || 1;
  const spots = ['A', 'B'].flatMap((s) => {
    const names = r.site_regions[s] || [], n = (p.sites[s] || { n: 0 }).n, named = names.find((x) => x === `Bombsite ${s}`) || names[0];
    return names.map((x) => ({ n: x, rgb: `site-${s.toLowerCase()}`, a: 0.15 + 0.55 * (n / planted), label: x === named ? `${s} ${pct(plantShare(p, s))}` : undefined }));
  });
  return regionMap('ovw-map', `${r.side === 'T' ? 'Their plants' : "The Ts' plants against them"}: ${siteWords(p)}`, spots);
}

/** how the side's rounds ended, a row per outcome (on CT: where the Ts planted against them, or no plant): its share of
 *  the rounds as a bar, the part won green and the part lost red; the other teams' shares under it */
function ends(r) {
  const p = r.plants.team, P = r.plants.others, T = r.side === 'T';
  const segs = [['A', T ? 'A plant' : 'Ts planted A'], ['B', T ? 'B plant' : 'Ts planted B'], ['none', 'No plant']]
    .filter(([k]) => p.sites[k] && p.sites[k].n);
  const mark = (k, label) => (k === 'none' ? Y.noPlant(label) : Y.site(k, label));
  const share = (x, n) => (n ? x / n : 0);
  const top = Math.max(0.01, ...segs.map(([k]) => share(p.sites[k].n, p.n)));
  const rows = segs.map(([k, label]) => {
    const x = p.sites[k], o = P.sites[k] || { k: 0, n: 0 };
    const sh = share(x.n, p.n), won = share(x.k, x.n);
    return `<li class="is-${k}"><span>${mark(k, label)}</span>
      <span class="ovw-ends__bar" style="--n:${(sh / top * 100).toFixed(1)}%;--won:${(sh * won / top * 100).toFixed(1)}%" role="img" aria-label="${label}: ${pct(sh)} of their rounds, ${pct(won)} of them won"><i></i><b></b></span>
      <span class="ovw-ends__n"><b>${pct(sh)}</b> <small>${pct(won)}${NB}won</small></span>
      <small class="ovw-ends__o">other teams ${pct(share(o.n, P.n))}, ${pct(share(o.k, o.n))}${NB}won</small></li>`;
  }).join('');
  return `<div class="ovw-ends">${sub(`How their ${r.side} rounds ended`, 'share of their rounds; green won, red lost')}<ol>${rows}</ol></div>`;
}

function sideSection(r) {
  const T = r.side === 'T';
  const p = r.plants.team, o = r.plants.others;
  return `<section class="ovw-sec ovw-side" aria-labelledby="ovw-side-${r.side}">
    <h2 class="ovw-title" id="ovw-side-${r.side}">On ${r.side}</h2>
    ${kpis([
      kpi(pct(r.rounds.team.share), '', 'Rounds won', `other teams ${pct(r.rounds.others.share)}`),
      kpi(pct(p.planted.share), '', T ? 'Planted' : 'Ts planted against them', `other teams ${pct(o.planted.share)}`),
      kpi(pct(r.pistol.team.share), '', 'Pistols won', `${r.pistol.team.n} pistol rounds; other teams ${pct(r.pistol.others.share)}`),
    ])}
    <div class="ovw-side__plants">${siteMap(r, 'team')}${ends(r)}</div>
    ${details(`The other teams: ${esc(r.team)}'s opponents in the same matches, on ${r.side}. A plan is read from where the five stood once set.`,
      `${planList(r)}${buyList(r)}`, `their ${r.side} plans and the rounds won by buy`)}
  </section>`;
}

function planList(r) {
  const top = Math.max(...r.plans.map((x) => x.team.k), 1);
  const rows = r.plans.filter((x) => x.team.k || x.others.k).map((x, i) => `<li class="ovw-plan${i === 0 ? ' is-main' : ''}${few(x.team.k) ? ' is-few' : ''}">
      <b class="num">${pct(x.team.k / x.team.n)}</b>
      <span class="ovw-plan__name">${esc(x.label)}<small>of their rounds; other teams ${pct(x.others.k / (x.others.n || 1))}</small></span>
      <span class="ovw-plan__meta">won ${pct(x.team.won.share)}<small>other teams ${x.others.won.n ? pct(x.others.won.share) : '–'}</small></span>
      <span class="ovw-plan__bar" style="--w:${(x.team.k / top * 100).toFixed(1)}%;--won:${(x.team.won.k / top * 100).toFixed(1)}%" role="img" aria-label="${x.team.k} rounds, ${x.team.won.k} won"><i></i><b></b></span>
    </li>`).join('');
  return `<div>${sub(`Their plans on ${r.side}`, 'share of their rounds, by where the five stood once set; green won, red lost')}<ol class="ovw-plans">${rows}</ol></div>`;
}

function buyList(r) {
  const rows = r.by_buy.map((x) => `<li class="ovw-plan ovw-buy${few(x.team.n) ? ' is-few' : ''}">
      <b class="num">${pct(x.team.share)}</b>
      <span class="ovw-plan__name">${x.buy === 'eco' ? BUY.eco : Y.buyIcon(x.buy, r.side) || BUY[x.buy] || esc(x.buy)}<small>won, of ${x.team.n} rounds</small></span>
      <span class="ovw-plan__meta">other teams ${pct(x.others.share)}</span>
      ${meter(x.team.share, { mark: x.others.share, hot: true, label: `${x.buy}: ${rateText(x.team)}, other teams ${rateText(x.others)}` })}
    </li>`).join('');
  return `<div>${sub('Rounds won by buy', "the side's buy; the tick is the other teams")}<ol class="ovw-plans">${rows}</ol></div>`;
}

function matchList(t, ct) {
  const pistols = {};
  for (const r of [t, ct]) for (const x of r.pistol.rounds) (pistols[x.demo] = pistols[x.demo] || []).push(`${Y.side(r.side)} ${x.won ? 'won' : 'lost'}`);
  const rows = t.matches.map((m) => `<li class="is-${m.result}">
      <span class="ovw-match__opp">${esc(m.opponent || m.demo)}<small>${m.result === 'won' ? 'won' : m.result === 'lost' ? 'lost' : 'draw'}</small></span>
      <b class="num">${m.won}<span>–</span>${m.lost}</b>
      <small class="ovw-match__pistols">pistols: ${(pistols[m.demo] || []).join(', ') || '–'}</small>
    </li>`).join('');
  return `<ol class="ovw-matches" aria-label="The matches">${rows}</ol>`;
}
