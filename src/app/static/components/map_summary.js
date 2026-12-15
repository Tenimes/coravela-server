// "Summary" on a map page (views/map_overview.js): the team on this map in a paragraph, as the team overview's
// (components/team_summary.js, whose test and wording rules it shares): no numbers. Weighed: each side's rounds won
// against the other teams on this map and against the team's own rounds on its other maps, the T plants and their
// site; said only when the difference holds up (Fisher's exact test, Benjamini-Hochberg over all of them). Then plain
// facts: how the map has gone for them (maps won), their most common T play and CT setup here.

import { esc } from '../views/overview_parts.js';
import { WIDE, a, fisher, holding, low } from './team_summary.js';

const MAX_TRAITS = 4;          // comparisons said at most

/** the paragraph's HTML; `t`, `ct` this map's map_overview results, `others` [{T, CT}] the team's other maps' */
export function mapSummary(t, ct, others) {
  const team = esc(t.team), name = esc(t.map[0].toUpperCase() + t.map.slice(1));
  const said = holding(traits(t, ct, others, name)).slice(0, MAX_TRAITS).map((c) => c.text);
  const rest = said.map((s) => `They ${s}`);
  if (!rest.length) rest.push('Against the teams they faced here, neither side stands out clearly yet.');
  return `<p class="ovw-summary">${[record(t, team, name), sides(t, ct), rank(t, ct, others, name), ...rest, plays(t, ct)].filter(Boolean).join(' ')}</p>`;
}

/** how the map has gone: maps won, in words */
function record(t, team, name) {
  const { k, n } = t.maps_won || {};
  if (!n) return '';
  if (n === 1) return k ? `${team} won the one ${name} they played.` : `${team} lost the one ${name} they played.`;
  if (k === n) return `${name} has been a strong map for ${team}: they have won it every time.`;
  if (!k) return `${name} has been a hard map for ${team}: they have not won it yet.`;
  if (2 * k > n) return `${name} has gone well for ${team}: they win it more often than they lose it.`;
  if (2 * k < n) return `${name} has been a tough map for ${team}: they lose it more often than they win it.`;
  return `${name} has been an even map for ${team}, won as often as lost.`;
}

function traits(t, ct, others, name) {
  const out = [];
  const add = (x, y, say) => {
    if (!x || !y || !x.n || !y.n || !(x.k + y.k)) return;
    const p = x.k / x.n, q = y.k / y.n;
    out.push({ p: fisher(x.k, x.n - x.k, y.k, y.n - y.k), text: say(p > q, Math.max(p, q) >= WIDE * Math.max(Math.min(p, q), 1e-9)) });
  };
  const far = (w) => (w ? 'far ' : '');
  for (const [side, R] of [['T', t], ['CT', ct]]) {
    add(R.rounds.team, R.rounds.others, (more, w) => (more
      ? `win ${far(w)}more ${side} rounds here than the teams they faced.`
      : `win ${far(w)}fewer ${side} rounds here than the teams they faced.`));
    const rest = pool(others.map((o) => o[side]).filter(Boolean));
    add(R.rounds.team, rest, (more) => (more
      ? `are a better ${side} side on ${name} than on their other maps.`
      : `are a weaker ${side} side on ${name} than on their other maps.`));
  }
  const P = t.plants;
  add(P.team.planted, P.others.planted, (more, w) => (more
    ? `get the bomb down ${far(w)}more often than the teams they faced.`
    : `struggle to plant here, getting the bomb down ${far(w)}less often than the teams they faced.`));
  const atA = (s) => ({ k: (s.sites.A || {}).n || 0, n: ((s.sites.A || {}).n || 0) + ((s.sites.B || {}).n || 0) });
  add(atA(P.team), atA(P.others), (more, w) => `plant on ${more ? 'A' : 'B'} ${far(w)}more than the teams they faced.`);
  return out;
}

/** which side carries them here (a fact about their own rounds: won most or fewer than half) */
function sides(t, ct) {
  const T = t.rounds.team, C = ct.rounds.team;
  if (!T.n || !C.n) return '';
  const tw = 2 * T.k > T.n, cw = 2 * C.k > C.n;
  if (tw && cw) return 'They win most of their rounds on both sides.';
  if (!tw && !cw) return 'They win fewer than half their rounds on either side.';
  return cw ? 'Their CT side carries them here, while the T side wins fewer than half its rounds.'
    : 'Their T side carries them here, while the CT side wins fewer than half its rounds.';
}

/** the map's place among their maps by rounds won (a fact; only with at least two other maps) */
function rank(t, ct, others, name) {
  const won = (T, C) => (T.rounds.team.k + C.rounds.team.k) / Math.max(1, T.rounds.team.n + C.rounds.team.n);
  const rest = others.filter((o) => o.T && o.CT).map((o) => won(o.T, o.CT));
  if (rest.length < 2) return '';
  const me = won(t, ct);
  if (rest.every((x) => me > x)) return `By rounds won, ${name} is their best map.`;
  if (rest.every((x) => me < x)) return `By rounds won, ${name} is their weakest map.`;
  return '';
}

/** the side's rounds won summed over maps */
function pool(rs) {
  return rs.reduce((s, r) => ({ k: s.k + r.rounds.team.k, n: s.n + r.rounds.team.n }), { k: 0, n: 0 });
}

/** their most common T play and CT setup here (plain facts, the largest share of their rounds) */
function plays(t, ct) {
  const top = (R) => [...(R.plans || [])].sort((x, y) => y.team.k - x.team.k)[0];
  const T = top(t), C = top(ct);
  const tPlay = T && (/^default/i.test(T.label) ? 'a default' : a(low(T.label)));
  const ctSet = C && `${a(low(C.label))} setup`;
  if (T && C) return `Their most common T play here is ${tPlay}, and on CT they most often go for ${ctSet}.`;
  if (T) return `Their most common T play here is ${tPlay}.`;
  return C ? `On CT they most often go for ${ctSet}.` : '';
}
