// "Summary": the team in a paragraph, the first section of the team overview (views/team_overview.js), written as a
// scout would put it, without numbers (the counts are in each section below). Read from the general results the
// overview already loads (roles, pace, saves, economy, movement). A comparison with the other teams (their opponents,
// same side) is said only when it holds up (Fisher's exact test, Benjamini-Hochberg over every comparison weighed),
// strongest first, with "far" / "much" when the gap is wide; worded as a comparison, never as more than it is. Then
// plain facts: their most common play on a full buy, who does what, a stand-in.

import { esc } from '../views/overview_parts.js';
import { visible } from './roster_shown.js';

const FDR = 0.1;               // Benjamini-Hochberg false discovery rate over the comparisons
const MAX_TRAITS = 4;          // comparisons said at most
export const WIDE = 1.5;              // one share at least this many times the other: "far" / "much"
const MIN_PLAY_N = 6;          // a play by buy is weighed only with this many rounds of that buy
const AWP_MIN_SHARE = 0.25;    // the AWPer is named when he holds it in at least this share of his rounds

/** the paragraph's HTML, '' without data */
export function teamSummary({ roles, pace, saves, economy, movement }, played) {
  if (!roles || !roles.players) return '';
  const team = esc(roles.team);
  const said = holding(traits({ roles, pace, saves, economy, movement })).slice(0, MAX_TRAITS).map((c) => c.text);
  const opening = said.length ? `${team} ${said[0]}` : `${team} play much like the teams they faced, with nothing in their pace, duels or saves that stands apart.`;
  const rest = said.slice(1).map((t) => `They ${t}`);
  return `<p class="ovw-summary">${[opening, ...rest, goTo(economy), people(roles)].filter(Boolean).join(' ')}</p>`;
}

/** every comparison weighed: { p, text }; `say(more, wide)` words it, the subject ("They") added by the caller */
function traits(R) {
  const out = [];
  const add = (k, n, k2, n2, say) => {
    if (!n || !n2 || !(k + k2)) return;
    const a = k / n, b = k2 / n2;
    const wide = Math.max(a, b) >= WIDE * Math.max(Math.min(a, b), 1e-9);
    out.push({ p: fisher(k, n - k, k2, n2 - k2), text: say(a > b, wide) });
  };
  paceTraits(R.pace, add);
  rolesTraits(R.roles, add);
  savesTraits(R.saves, add);
  playTraits(R.economy, add);
  moveTraits(R.movement, add);
  return out;
}

const far = (wide) => (wide ? 'far ' : '');
const much = (wide) => (wide ? 'much ' : '');

function paceTraits(pace, add) {
  const T = pace && pace.all && pace.all.T;
  if (!T) return;
  const n = T.team.n, m = T.others.n, tt = T.team.tempo, ot = T.others.tempo;
  add(T.team.plant.n, n, T.others.plant.n, m, (more, w) => (more
    ? `get the bomb down on T ${much(w)}more often than the teams they faced.`
    : `struggle to get the bomb down on T, planting ${far(w)}less often than the teams they faced.`));
  add(tt.slow, n, ot.slow, m, (more, w) => (more
    ? `are a patient T side who like to play for a late hit.`
    : `wait for a late hit on T less than most teams.`));
  add(tt.fast, n, ot.fast, m, (more, w) => (more
    ? `like to go early on T, hitting fast ${much(w)}more than most teams.`
    : `hit fast on T less than most teams.`));
}

function rolesTraits(r, add) {
  const v = r.versus || {};
  const pool = (x) => (x.others || []).filter(Boolean).reduce((s, o) => ({ k: s.k + o.k, n: s.n + o.n }), { k: 0, n: 0 });
  // a part of the comparison can be missing (no AWP rounds, a side never played): weighed only when whole
  const whole = (x) => x && x.team && x.others;
  for (const side of ['T', 'CT']) {
    const o = v[`opening_${side}`];
    if (whole(o)) add(o.team.k, o.team.n, o.others.k, o.others.n, (more) => (more
      ? `tend to win the first duel of the round on ${side}.`
      : `often lose the first duel of the round on ${side}, so they play many rounds a man down.`));
  }
  if (whole(v.traded)) add(v.traded.team.k, v.traded.team.n, v.traded.others.k, v.traded.others.n, (more) => (more
    ? `play closer together than most, so their fallen teammates get traded more often.`
    : `play more spread out than most, and their deaths go untraded more often.`));
  if (v.awp && v.awp.team) {
    const o = pool(v.awp);
    add(v.awp.team.k, v.awp.team.n, o.k, o.n, (more) => (more
      ? `build much of their game around the AWP.`
      : `lean on the AWP less than most teams.`));
  }
  if (v.lurk && v.lurk.team) {
    const o = pool(v.lurk);
    add(v.lurk.team.k, v.lurk.team.n, o.k, o.n, (more, w) => (more
      ? `like to send a lurker on T.`
      : `seldom play with a lurker on T, keeping the five together.`));
  }
}

function savesTraits(s, add) {
  const CT = s && s.sides && s.sides.CT;
  if (!CT) return;
  const t = CT.saves.team.save_rounds, o = CT.saves.others.save_rounds;
  add(t.k, t.n, o.k, o.n, (more, w) => (more
    ? `are quick to save on CT once a round turns against them, keeping their guns for the next one.`
    : `fight lost CT rounds to the end rather than save.`));
}

const BUY = { eco: 'eco', force: 'force buy', half: 'half buy', full: 'full buy' };

function playTraits(e, add) {
  for (const side of ['T', 'CT']) {
    for (const p of plays(e, side)) {
      if (p.n < MIN_PLAY_N || !p.others_n || !BUY[p.buy]) continue;
      const what = low(p.label);
      add(p.k, p.n, p.others_k, p.others_n, (more) => (more
        ? `like ${a(what)} on a ${side} ${BUY[p.buy]}, which other teams rarely show there.`
        : `avoid ${a(what)} on a ${side} ${BUY[p.buy]}.`));
    }
  }
}

function moveTraits(m, add) {
  const T = m && m.sides && m.sides.T;
  const sh = T && T.shapes && T.shapes[0];
  if (!sh || !sh.others) return;
  const t = sh.team, o = sh.others;
  if (t.split && o.split) add(t.split.k, t.split.n, o.split.k, o.split.n, (more) => (more
    ? `like to split into two groups early on T.`
    : `split into two groups early on T less than most teams.`));
  if (t.pack && o.pack) add(t.pack.k, t.pack.n, o.pack.k, o.pack.n, (more) => (more
    ? `often move as one pack early on T.`
    : `move as one pack early on T less than most teams.`));
}

/** the economy's plays by buy over every map, on one side */
const plays = (e, side) => (e && e.sides && e.sides[side] && e.sides[side].plays_all) || [];
export const a = (what) => (/^[aeiouAEIO]/.test(what) ? `an ${what}` : `a ${what}`);
/** a play's name inside a sentence: 'Spread' -> 'spread', a site letter kept ('A stack') */
export const low = (label) => label.replace(/^[A-Z](?=[a-z])/, (c) => c.toLowerCase());

/** their most common play on a full buy, each side (a fact, no comparison) */
function goTo(e) {
  const pick = (side) => plays(e, side).filter((p) => p.buy === 'full' && p.n >= MIN_PLAY_N).sort((x, y) => y.k - x.k)[0];
  const t = pick('T'), ct = pick('CT');
  const tPlay = t && a(low(t.label)), ctSet = ct && `${a(low(ct.label))} setup`;
  if (t && ct) return `On a full buy, their most common T play is ${tPlay}, and on CT they most often go for ${ctSet}.`;
  if (t) return `On a full buy, their most common T play is ${tPlay}.`;
  if (ct) return `On a full buy on CT, they most often go for ${ctSet}.`;
  return '';
}

/** who does what, as facts: the top fragger, the AWPer, the entry, a stand-in */
function people(r) {
  const ps = visible(r.players).filter((p) => p.rounds.T + p.rounds.CT > 0);
  if (!ps.length) return '';
  const kpr = (p) => (p.kills.T + p.kills.CT) / (p.rounds.T + p.rounds.CT);
  const top = ps.reduce((x, y) => (kpr(y) > kpr(x) ? y : x));
  const awp = ps.filter((p) => p.awp.rounds.share >= AWP_MIN_SHARE).sort((x, y) => y.awp.rounds.share - x.awp.rounds.share)[0];
  const entry = ps.find((p) => p.roles.some((x) => x.role === 'Entry'));
  const bits = [`${esc(top.name)} is their top fragger${awp === top ? ' and their AWPer' : ''}`];
  if (awp && awp !== top) bits.push(`${esc(awp.name)} carries the AWP`);
  if (entry && entry !== top && entry !== awp) bits.push(`${esc(entry.name)} is usually first onto the site`);
  const list = bits.length > 1 ? `${bits.slice(0, -1).join(', ')} and ${bits[bits.length - 1]}` : bits[0];
  const stand = r.players.filter((p) => p.standin).map((p) => esc(p.name));
  return `${list}.${stand.length ? ` ${stand.join(' and ')} filled in as a stand-in in some of these matches.` : ''}`;
}

/** Benjamini-Hochberg: the comparisons whose difference holds up at FDR, by p */
export function holding(cands) {
  const s = [...cands].sort((x, y) => x.p - y.p);
  let cut = -1;
  s.forEach((c, i) => { if (c.p <= FDR * (i + 1) / s.length) cut = i; });
  return s.slice(0, cut + 1);
}

/** two-sided Fisher's exact test on [[a, b], [c, d]] */
export function fisher(a, b, c, d) {
  const n = a + b + c + d, r1 = a + b, c1 = a + c;
  const lf = (x) => { let s = 0; for (let i = 2; i <= x; i++) s += Math.log(i); return s; };
  const base = lf(r1) + lf(n - r1) + lf(c1) + lf(n - c1) - lf(n);
  const prob = (x) => Math.exp(base - lf(x) - lf(r1 - x) - lf(c1 - x) - lf(n - r1 - c1 + x));
  const lo = Math.max(0, r1 + c1 - n), hi = Math.min(r1, c1);
  const p0 = prob(a);
  let p = 0;
  for (let x = lo; x <= hi; x++) { const q = prob(x); if (q <= p0 * (1 + 1e-7)) p += q; }
  return Math.min(1, p);
}
