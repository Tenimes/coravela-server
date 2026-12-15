// The economy on the Team overview (views/team_overview.js): results/general/economy.json
// (src/app/compute/economy.py), every map pooled per side. Its visual is the lines that stand out, each a bar against
// the other teams' tick, the largest marked, every map together (each map's rounds: its Economy tab);
// beside it three key numbers (their full buys on T and on CT, how often the other side calls their buy); in Details the
// Economy tab's buy split of each side. A result not computed yet is a note, as for the overview's other parts.
import * as W from './economy_words.js';
import * as Y from './symbol.js';
import { NB, details, head, kpi, kpis, meter, missing, split, sub } from '../views/overview_parts.js';

const { esc, pct } = W;
const CSS_HREF = new URL('./economy.css', import.meta.url).href;
const MAX_LINES = 5;

function ensureCss() {
  if (typeof document === 'undefined' || document.querySelector(`link[href="${CSS_HREF}"]`)) return;
  document.head.appendChild(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: CSS_HREF }));
}

const n = (buys, b) => (buys[b] || []).length;


function buyCard(S, side) {
  const t = S.buys.team, o = S.buys.others, full = n(t.buys, 'full'), ofull = n(o.buys, 'full');
  return kpi(`${full}<span class="ovw-of">of</span>${t.n}`, '', `Full buys on ${side}`, `<b>${pct(full, t.n)}</b>, other teams ${pct(ofull, o.n)}`);
}

/** each side's buys as one bar, the other teams' thin under it */
function buys(G, team) {
  const rows = ['T', 'CT'].filter(s => G.sides[s]).map(s => {
    const B = G.sides[s].buys;
    return `<div class="ecp-buy"><b>${Y.side(s)}</b><span>${W.split(B.team.buys)}${W.split(B.others.buys, true)}</span></div>`;
  }).join('');
  return `<div class="ecp-buys" aria-label="${team}'s buys on each side, the other teams' thin under them">${sub('The buys')}${rows}
    ${W.buyKey(`<span class="ecp-thin"><i></i>other teams</span>`)}</div>`;
}

/** the lines that stand out as bars against the other teams' tick, the largest marked; a count opens the Economy tab */
function standOut(all) {
  const rows = all.map((l, i) => `<li class="${[W.few(l.n) ? 'is-few' : '', i ? '' : 'is-mark'].filter(Boolean).join(' ')}" title="${esc(l.sub)}">
      <span class="ecp-what">${l.html}</span><b class="num">${l.k}${NB}out${NB}of${NB}${l.n}</b>
      ${meter(l.n ? l.k / l.n : null, { mark: l.on ? l.ok / l.on : null, hot: true, label: `${l.text}: ${l.k} of ${l.n}; ${l.sub}` })}</li>`).join('');
  return `<div class="ecp">${sub('What stands out')}<ol class="ecp-list">${rows}</ol></div>`;
}

const rest = (S, side) => `${side}: ${esc(W.splitWords(Object.fromEntries(['eco', 'half', 'force'].map(b => [b, S.buys.team.buys[b] || []]))))}`;

function callCard(G) {
  const sides = ['T', 'CT'].filter(s => G.sides[s]).map(s => G.sides[s].predict);
  const k = sides.reduce((a, p) => a + p.held.k, 0), m = sides.reduce((a, p) => a + p.held.n, 0);
  const base = sides.reduce((a, p) => a + p.base.k, 0);
  return kpi(`${k}<span class="ovw-of">of</span>${m}`, '', 'Can the other side call their buy?', `<b>${pct(k, m)}</b>, always guessing a full buy ${pct(base, m)}`);
}

const callWords = (G) => ['T', 'CT'].filter(s => G.sides[s]).map(s => {
  const p = G.sides[s].predict;
  return `${s} ${p.held.k}${NB}of${NB}${p.held.n} (always guessing a full buy: ${p.base.k})`;
}).join('; ');

// the lines that stand out: a plan they keep to on a cheap buy, a situation they spend in more or less often than the
// other teams, a buy against what the money says
function lines(G) {
  const out = [];
  for (const side of ['T', 'CT']) {
    const S = G.sides[side];
    if (!S) continue;
    // every map pooled, as the rest of the overview (a family, A or B stack, spread, means the same on each map)
    for (const x of (S.plays_all || []).filter(b => b.buy !== 'full' && b.n >= W.FEW && b.k / b.n >= 0.6)) {
      out.push({ rank: 3 + x.k / x.n, side, k: x.k, n: x.n, ok: x.others_k, on: x.others_n,
        text: `${side}, ${W.BUY[x.buy]}: ${x.label}, every map`,
        html: `${Y.side(side)} ${Y.buy(x.buy, side)} ${esc(W.BUY[x.buy])}: ${esc(x.label)} <small>every map</small>`,
        sub: `their ${W.BUY[x.buy]}s on every map; the other teams on ${W.aBuy(x.buy)}: ${x.others_k} of ${x.others_n}` + (x.site ? `; ${x.site === 'no plant' ? 'no plant' : `${x.site} plant`} ${x.site_k} of ${x.n}` : '') });
    }
    for (const s of S.spend.filter(s => s.verdict === 'more' || s.verdict === 'less')) {
      out.push({ rank: 2.5, side, k: s.team.spent, n: s.team.n, ok: s.others.spent, on: s.others.n,
        text: `${side}, ${W.SITUATION[s.id][0].toLowerCase()}: spend, every map`, html: `${Y.side(side)} ${esc(`${W.SITUATION[s.id][0]}: spend`)} <small>every map</small>`, sub: `they spend ${W.verdict(s.verdict)}; the other teams ${s.others.spent} of ${s.others.n}` });
    }
    for (const b of S.breaks.filter(b => b.k >= Math.max(2, W.FEW - 2) && b.k / b.n >= 0.4)) {
      const kept = (b.real || {}).full || 0;
      const [what, of] = breakWords(b, side);
      out.push({ rank: 2 + b.k / b.n, side, k: b.k, n: b.n, ok: b.others_k, on: b.others_n, text: `${side}, ${what.toLowerCase()}: ${b.k} out of ${b.n} ${of}`, html: `${Y.side(side)} ${esc(what)} <small>${esc(of)}</small>`,
        sub: `the other teams ${b.others_k} of ${b.others_n}${b.id === 'save_forced' && kept ? `; ${kept} of the ${b.k} really had full-buy money` : ''}` });
    }
  }
  return out.sort((a, b) => b.rank - a.rank).slice(0, MAX_LINES);
}

// a break's line: what they bought (not "spend": a force, a half or a full buy) and what its count is out of
function breakWords(b, side) {
  if (b.id !== 'pistol_loss_forced') return [W.BREAK[b.id], 'every map'];
  const bought = ['force', 'half', 'full'].filter((x) => (b.buys || {})[x]).map((x) => W.BUY[x]);
  const buy = bought.length ? bought.join(' or ') : 'buy';
  return [`${buy[0].toUpperCase()}${buy.slice(1)} after a lost pistol`, `${side} pistols lost, every map`];
}

export async function economyPanel(ctx) {
  ensureCss();
  const id = ctx.params.id;
  let G = null;
  try { G = await ctx.api.get(`/teams/${encodeURIComponent(id)}/results/general/economy`, { signal: ctx.signal }); } catch (e) {
    if (!e || !e.missing) throw e;
  }
  if (!G || !Object.keys(G.sides || {}).length) {
    return missing('Economy', id);
  }
  const team = esc(G.team);
  const T = G.sides.T, CT = G.sides.CT;
  const all = lines(G);
  return `<section class="ovw-sec" aria-labelledby="ovw-economy">
    ${head('ovw-economy', 'Economy', '', `Read from ${ctx.team?.played ? `${ctx.team.played.matches} matches, ${ctx.team.played.maps} maps` : `${(T || CT).matches} demos`}: each round's buy from the players' kit at freeze end,
      the pistol rounds left out. The rest of the gun rounds: ${[T && rest(T, 'T'), CT && rest(CT, 'CT')].filter(Boolean).join('; ')}.
      What stands out: a plan they keep to on a cheap buy, a situation they spend in more or less often than the other teams, a buy
      against what the money says; the tick is the other teams, the marked line the largest. Whether the other side can call the buy:
      from what it can know before the buy (the money it can work out, last round's result), checked on matches the call was not
      fitted on; called right ${callWords(G)}. Every map together; each map's situations and their rounds: its Economy tab.`)}
    ${split(all.length ? standOut(all) : `<p class="ovw-plain">Nothing in their buys stands out from the other teams'.</p>`,
      kpis([T ? buyCard(T, 'T') : '', CT ? buyCard(CT, 'CT') : '', callCard(G)]))}
    ${details('', buys(G, team))}
  </section>`;
}
