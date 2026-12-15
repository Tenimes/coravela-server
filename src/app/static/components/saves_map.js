// After the plant, on the map overview (views/map_overview.js calls savesMap once): three key numbers a side, the CT
// side's retakes (went in, won, how soon) and the T side's post-plant (won, the CTs came, held), then in Details the
// rest: retakes by the men alive at the plant, through which entrances, together or one by one, grenades; where the Ts
// stand APP_POSTPLANT_LOOK_SEC after the plant, per site; and every save round of both sides. From results/<map>/saves_<side>.json (src/app/compute/saves.py); each against the other
// teams (their opponents in the same matches, same side). Every count opens its rounds in the replay. Its maps are
// overview_parts.js regionMap canvases, painted on the radar by the view (regionMaps).

import { bar, callClock, css, esc, kn, knBig, match, opener, opp, pct, plantRows, results, saveRows, secs, share, who } from './saves_common.js';
import { details, head, kpi, kpis, regionMap, sub, vsText } from '../views/overview_parts.js';

const SITES = ['A', 'B'];
const PLACE = { site: 'On the site', door: 'At its entrances', away: 'Away' };
const SHAPE = { together: 'Together', 'one by one': 'One by one', alone: 'One CT alone' };
const BUY = { pistol: 'pistol', eco: 'eco', force: 'force buy', full: 'full buy' };
// the men alive at the plant: "short" would read as the map's Short, so the count is said as more or less
const ODDS = { up: 'More CTs', even: 'Even numbers', down1: 'One CT less', down2: 'Two or more CTs less' };
const oddsWords = (b) => ODDS[b.odds] || b.label;
// the other teams as a percentage of their rounds ('–' without any)
const rate = (x) => (x && x.n ? pct(x.k / x.n) : '–');

/** The section's HTML; `root` is the view's element (its clicks open the replay). */
export async function savesMap(ctx, root) {
  css();
  const map = ctx.params.map;
  const found = await results(ctx, [map]);
  if (!found.length) {
    return `<section class="ovw-sec sv" aria-labelledby="sv-map-head">${head('sv-map-head', 'After the plant',
      'Retakes, post-plants and saves are not computed yet for this team; press Read again on the Demos tab.')}</section>`;
  }
  const { T, CT } = found[0];
  const num = opener(ctx, root, 'svm');
  const team = esc(CT.team);
  return `<section class="ovw-sec sv sv-after" aria-labelledby="sv-map-head">
    ${head('sv-map-head', 'After the plant', retakeSentence(CT, team))}
    <div class="ovw-sides">${retakeKeys(CT, num, team)}${postplantKeys(T, num, team)}</div>
    ${details(`Retakes on CT, the post-plant on T and every save round, each next to the other teams: ${team}'s opponents in the same
      matches, on the same side. A retake: a CT stepped onto the site after the plant, or fought from it. An underlined count opens its
      rounds in the replay.`, `${retakes(CT, num, team)}${postplant(T, num, team)}${saveList(CT, T, num, team)}`,
      'retakes by the men alive and by entrance, where the Ts hold, every save round')}
  </section>`;
}

function retakeSentence(CT, team) {
  const up = CT.retakes.team.by_odds.find((x) => x.odds === 'up');
  const short = CT.retakes.team.by_odds.find((x) => x.odds === 'down1');
  const oshort = CT.retakes.others.by_odds.find((x) => x.odds === 'down1');
  return `With one CT less than the Ts at the plant, ${team} went in ${short.retake} of ${short.n} times (other teams
    ${rate({ k: oshort.retake, n: oshort.n })}); with more CTs alive they won ${up.won} of ${up.retake}.`;
}

// ── the key numbers, a side ──────────────────────────────────────────────────

function retakeKeys(CT, num, team) {
  const R = CT.retakes, r = R.team, o = R.others;
  const went = R.rounds.filter((x) => x.decision === 'retake'), fwent = R.field_rounds.filter((x) => x.decision === 'retake');
  const d = r.delay.median;
  return `<div class="sv-side">${sub('On CT: the retake')}${kpis([
    kpi(num(knBig(r.retake), plantRows(CT, went), `${team}: retakes`), '', 'Went for the bomb',
      vsText(r.retake.share, num(rate(o.retake), plantRows(CT, fwent), 'Other teams: retakes'))),
    kpi(num(knBig(r.won), plantRows(CT, went.filter((x) => x.won)), `${team}: retakes won`), '', 'Retakes won', vsText(r.won.share, rate(o.won))),
    kpi(d == null ? '–' : String(Math.round(d)), 's', 'First CT on the site', `after the plant, other teams ${secs(o.delay.median)}`),
  ])}</div>`;
}

function postplantKeys(T, num, team) {
  const P = T.postplant, rows = P.rounds;
  return `<div class="sv-side">${sub('On T: the post-plant')}${kpis([
    kpi(num(knBig(P.team.won), plantRows(T, rows.filter((x) => x.won)), `${team}: post-plants won`), '', 'Won after the plant', vsText(P.team.won.share, rate(P.others.won))),
    kpi(num(knBig(P.team.faced_retake), plantRows(T, rows.filter((x) => x.retake)), `${team}: post-plants the CTs retook`), '', 'The CTs came', vsText(P.team.faced_retake.share, rate(P.others.faced_retake))),
    kpi(num(knBig(P.team.won_vs_retake), plantRows(T, rows.filter((x) => x.retake && x.won)), `${team}: retakes beaten`), '', 'Held against a retake', vsText(P.team.won_vs_retake.share, rate(P.others.won_vs_retake))),
  ])}</div>`;
}

// ── CT: retakes ──────────────────────────────────────────────────────────────

function retakes(CT, num, team) {
  const R = CT.retakes, rows = R.rounds, field = R.field_rounds;
  const odds = R.team.by_odds.map((b, i) => {
    const o = R.others.by_odds[i];
    const mine = rows.filter((x) => x.odds === b.odds), theirs = field.filter((x) => x.odds === b.odds);
    const went = mine.filter((x) => x.decision === 'retake'), owent = theirs.filter((x) => x.decision === 'retake');
    const label = oddsWords(b);
    return `<tr class="${b.n < 5 ? 'is-few' : ''}"><th scope="row">${esc(label)}</th>
      <td>${num(String(b.n), plantRows(CT, mine), `${team}: plants, ${label.toLowerCase()}`)}</td>
      <td>${num(String(b.retake), plantRows(CT, went), `${team}: retakes, ${label.toLowerCase()}`)}</td>
      <td>${num(String(b.won), plantRows(CT, went.filter((x) => x.won)), `${team}: retakes won, ${label.toLowerCase()}`)}</td>
      <td class="sv-o">${num(rate({ k: o.retake, n: o.n }), plantRows(CT, owent), `Other teams: retakes, ${label.toLowerCase()}`)}</td>
      <td class="sv-o">${rate({ k: o.won, n: o.retake })}</td></tr>`;
  }).join('');
  return `<div class="sv-block">
    <h3 class="sv-block__title">On CT: retake or not</h3>
    <div class="sv-two">
      <div>${sub('By the men alive at the plant', 'CTs against Ts; a retake: a CT stepped onto the site after the plant, or fought from it')}
        <table class="sv-table"><thead><tr><th scope="col">At the plant</th><th scope="col">Plants</th><th scope="col">Went in</th>
        <th scope="col">Won</th><th scope="col">Other teams went in</th><th scope="col">and won</th></tr></thead><tbody>${odds}</tbody></table></div>
      ${retakeHow(CT, num, team)}
    </div>
    <div class="sv-sites">${SITES.map((s) => doorSite(CT, s, num, team)).join('')}</div>
  </div>`;
}

function retakeHow(CT, num, team) {
  const R = CT.retakes, went = R.rounds.filter((x) => x.decision === 'retake');
  const fwent = R.field_rounds.filter((x) => x.decision === 'retake');
  const shapes = Object.entries(SHAPE).map(([k, label]) => {
    const a = R.team.shape[k] || 0, b = R.others.shape[k] || 0;
    const na = went.filter((x) => x.shape).length, nb = fwent.filter((x) => x.shape).length;
    return `<div><span>${label}</span>${bar(share(a, na), share(b, nb), `${label}: ${a} of ${na}, other teams ${b} of ${nb}`)}
      <b>${num(String(a), plantRows(CT, went.filter((x) => x.shape === k)), `${team}: retakes, ${label.toLowerCase()}`)}</b></div>`;
  }).join('');
  const u = R.team.utility, ou = R.others.utility;
  const kinds = Object.entries(u.kinds).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${k === 'he' ? 'HE' : k} ${n}`).join(', ');
  return `<div class="sv-how">${sub('How they come', 'retakes where a CT stepped onto the site')}
    <p class="sv-note">Grenades on the site in ${num(kn(u.rounds), plantRows(CT, went.filter((x) => Object.keys(x.utility).length)), `${team}: retakes with grenades on the site`)}
      retakes, ${u.per_retake ?? '–'} a retake (${esc(kinds || 'none')}); other teams in ${rate(ou.rounds)} of their retakes, ${ou.per_retake ?? '–'} a retake.</p>
    <div class="ovw-tempo sv-shapes">${shapes}</div>
    <p class="sv-note">Together: every CT stepped on within ${CT.rule.APP_RETAKE_TOGETHER_SEC} s of the first. The tick is the other teams.</p>
  </div>`;
}

function doorSite(CT, site, num, team) {
  const s = CT.retakes.team.by_site[site], o = CT.retakes.others.by_site[site];
  const went = CT.retakes.rounds.filter((x) => x.site === site && x.decision === 'retake');
  const counts = Object.fromEntries(s.doors.map((d) => [d.region, d.n]));
  const total = s.doors.reduce((a, d) => a + d.n, 0) || 1;
  const other = Object.fromEntries(o.doors.map((d) => [d.region, d.n]));
  const otherTotal = o.doors.reduce((a, d) => a + d.n, 0);
  const list = s.doors.map((d) => `<li>${num(String(d.n), plantRows(CT, went.filter((x) => x.came.some((c) => c.door === d.region))), `${team}: retakes of ${site} through ${d.region}`)}
    <span>${esc(d.region)}<small>${d.side === 'CT' ? 'CT side' : d.side === 'T' ? 'from the T side' : 'other way'}; other teams ${rate({ k: other[d.region] || 0, n: otherTotal })}</small></span></li>`).join('');
  return `<article class="sv-site">
    <header><h3>${site} retakes <span>${num(kn(s.retake), plantRows(CT, went), `${team}: retakes of ${site}`)} plants, won ${kn(s.won)};
      other teams ${rate(o.retake)}, won ${rate(o.won)}</span></h3></header>
    ${siteRegions(CT.zones[site], (n) => share(counts[n] || 0, total), `${site} retakes: entrances used`, counts)}
    <ol class="sv-doors">${list || '<li class="sv-none">No retake of this site.</li>'}</ol>
  </article>`;
}

// ── T: post-plant ────────────────────────────────────────────────────────────

function postplant(T, num, team) {
  const P = T.postplant;
  const rows = P.rounds;
  const lost = rows.filter((x) => !x.won);
  return `<div class="sv-block">
    <h3 class="sv-block__title">On T: the post-plant</h3>
    <p class="sv-note">Saves in a lost post-plant: ${num(kn(P.team.lost_with_save), plantRows(T, lost.filter((x) => x.saved.length || x.caught.length)), `${team}: saves after their plant`)};
      other teams ${rate(P.others.lost_with_save)}.</p>
    <div class="sv-sites">${SITES.map((s) => holdSite(T, s, num, team)).join('')}</div>
    <p class="sv-note">Where each living T stood ${T.rule.APP_POSTPLANT_LOOK_SEC} s after the plant. The tick is the other teams.</p>
  </div>`;
}

function holdSite(T, site, num, team) {
  const s = T.postplant.team.by_site[site], o = T.postplant.others.by_site[site];
  const rows = T.postplant.rounds.filter((x) => x.site === site);
  const counts = Object.fromEntries(s.regions.map((r) => [r.region, r.n]));
  const top = Math.max(1, ...s.regions.map((r) => r.n));
  const places = Object.entries(PLACE).map(([k, label]) => `<div><span>${label}</span>${bar(s.places[k].share, o.places[k].share,
    `${label}: ${kn(s.places[k])} T positions, other teams ${pct(o.places[k].share)}`)}<b>${pct(s.places[k].share)}</b></div>`).join('');
  const spots = s.regions.slice(0, 5).map((r) => `<li>${num(String(r.n), plantRows(T, rows.filter((x) => x.spots.some((p) => p.region === r.region))),
    `${team}: post-plants on ${site} with a T in ${r.region}`)}<span>${esc(r.region)}</span></li>`).join('');
  return `<article class="sv-site">
    <header><h3>${site} post-plant <span>${num(String(s.planted), plantRows(T, rows), `${team}: plants on ${site}`)} plants, won
      ${kn(s.won)}; other teams won ${rate(o.won)}. ${s.alive.median ?? '–'} Ts alive at the plant (median)</span></h3></header>
    ${siteRegions(T.zones[site], (n) => (counts[n] || 0) / top, `${site} post-plant: where the Ts stood`, Object.fromEntries(s.regions.slice(0, 5).map((r) => [r.region, r.n])))}
    <div class="ovw-tempo">${places}</div>
    <ol class="sv-doors">${spots}</ol>
  </article>`;
}

// ── the save rounds ──────────────────────────────────────────────────────────

function saveList(CT, T, num, team) {
  const rows = [...CT.rounds.map((x) => [CT, x]), ...T.rounds.map((x) => [T, x])]
    .sort((a, b) => a[1].demo.localeCompare(b[1].demo) || a[1].round - b[1].round);
  const body = rows.map(([res, x]) => {
    const names = x.savers.map((s) => `${who(res, s.id)}${s.gun ? ` <small>${esc(s.gun)}${s.carried === false ? ', not carried' : ''}</small>` : ''}`);
    const hunted = x.caught.map((c) => `${who(res, c.id)} <small>hunted down</small>`);
    return `<tr><th scope="row">${num(`${opp(res, x.demo)} <small>${match(res, x.demo)} round ${x.round}</small>`, saveRows(res, [x]), `${team} against ${opp(res, x.demo)}, round ${x.round}`, 'sv-row')}</th>
      <td>${res.side}</td><td>${x.call.us} v ${x.call.them}<small>${callClock(x.call)}</small></td>
      <td>${[...names, ...hunted].join(', ')}${x.partial ? ' <small>others played on</small>' : ''}</td>
      <td>${x.next_buy ? BUY[x.next_buy] || esc(x.next_buy) : '<small>half over</small>'}</td></tr>`;
  }).join('');
  return `<div class="sv-block">${sub('Every save round', `${CT.rounds.length} on CT, ${T.rounds.length} on T; open one to watch it from the call`)}
    <div class="sv-scroll"><table class="sv-table sv-list"><thead><tr><th scope="col">Match</th><th scope="col">Side</th><th scope="col">At the call</th>
      <th scope="col">Who saved</th><th scope="col">Next round</th></tr></thead><tbody>${body}</tbody></table></div></div>`;
}

// ── the map: the replay's radar, the site washed in, each region the list names lit by its share, its count on it ──

function siteRegions(zone, lit, label, counts) {
  const spots = [...zone.site.map((n) => ({ n, rgb: 'contested', a: 0.3 })),
    ...Object.keys(counts).filter((n) => counts[n]).map((n) => ({ n, rgb: 'accent', a: 0.2 + 0.5 * (lit(n) || 0), label: String(counts[n]) }))];
  return regionMap('sv-map', label, spots);
}
