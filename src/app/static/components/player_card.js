// A player card of the Formations view (views/formations.js; the data is the formation result's "cards",
// src/report/ct_cards.py page_data over layer 3's ct_cards.py / t_cards.py, read as the formation page's ct_cards.js
// reads it). The view lists each player as one line (name, role, main spot); opened, the card: his spots (each one
// opens those rounds in the replay), one dot per match on a 0-100% strip (the share of that match's rounds at his
// main area; hollow: too few rounds to read), on CT his pushes (taking the spot vs pushing off it), on T his roles in
// the attempts and his routes, his first duels, his holds on a mini-map (his main area marked, his other holds ash,
// his teammates' spots in his rounds dim); folded, the splits by lineup and buy, the other teams' players at his spot
// and the signs for this spot (card_signs.py). Every comparison carries its verdict (words.js: CV.verdict).
// `F`: {cards, plays (by key: {label, st}), team, rpx, radar, CV}. Clicks: data-pc="<card>" (+ data-area) asks for
// his rounds in the replay (`request`).

import { holdMap } from './setup_map.js';
import { buy } from './symbol.js';
import { visible } from '../components/roster_shown.js';

const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const pct = x => (x == null || Number.isNaN(x) ? '-' : `${Math.round(x * 100)}%`);
export const ROLE = { B: 'B side', Mid: 'Mid', A: 'A side' };
const ORDER = ['B', 'Mid', 'A'];
const MAX_SPOTS = 5, MAX_DUELS = 3, BADGE = ['Weak', 'Maybe', 'Strong'], SIGN_AREAS = 3, SIGNS_PER_AREA = 2;

// where he stands: the map group (A, Mid, B) holding most of his rounds, ties in ORDER. The card's `role` is another
// question (the group he stands in MORE than other teams' players: on Ancient every T waits on Ramp, so a player on
// Ramp in half his rounds can lean A); it is said on his row, never used as his band
export function home(c) {
  const g = Object.entries(c.groups || {});
  if (!g.length) return c.role;
  const rank = r => (ORDER.includes(r) ? ORDER.indexOf(r) : 9);
  return g.sort((a, b) => b[1] - a[1] || rank(a[0]) - rank(b[0]))[0][0];
}

// the cards by where they stand (B, Mid, A, then any other), each [card, index]
export function byRole(cards) {
  const keep = new Set(visible(cards));   // the players the Demos page hides stay out
  const all = cards.map((c, n) => [c, n]).filter(([c]) => keep.has(c));
  const roles = [...ORDER, ...new Set(all.map(([c]) => home(c)).filter(r => !ORDER.includes(r)))];
  return roles.map(r => ({ role: r, name: ROLE[r] || r, cards: all.filter(([c]) => home(c) === r) })).filter(g => g.cards.length);
}

function strip(F, c) {
  const read = c.matches.filter(m => m.read && m.share != null);
  const lo = read.length ? Math.min(...read.map(m => m.share)) : null, hi = read.length ? Math.max(...read.map(m => m.share)) : null;
  const dots = c.matches.map(m => `<i class="${m.read ? '' : 'few'}" style="left:${(m.share * 100).toFixed(1)}%;--s:${(7 + Math.min(m.n, 16) * 0.45).toFixed(1)}px" ` +
    `title="${esc(m.label)}: ${Math.round(m.share * m.n)} of ${m.n} rounds at ${esc(c.main)}${m.read ? '' : ' (too few to read)'}"></i>`).join('');
  const band = read.length > 1 ? `<b class="band" style="left:${(lo * 100).toFixed(1)}%;width:${((hi - lo) * 100).toFixed(1)}%"></b>` : '';
  const few = read.length < c.matches.length ? `, ${c.matches.length - read.length} with fewer than ${F.cards.config.PLAYER_CARD_MIN_ROUNDS} rounds hollow` : '';
  return `<div class="pc-strip"><div class="track" role="img" aria-label="His share at ${esc(c.main)} in each match">${band}${dots}` +
    `<span class="ax a0">0</span><span class="ax a1">100%</span></div><p>${read.length ? `${pct(lo)} to ${pct(hi)} at ${esc(c.main)} across ` +
    `${read.length} match${read.length > 1 ? 'es' : ''}` : 'No match with enough rounds'}${few}</p></div>`;
}

function spots(n, c) {
  const top = c.areas.slice(0, MAX_SPOTS);
  const rest = c.areas.slice(MAX_SPOTS);
  return `<ul class="pc-spots">${top.map((a, k) => `<li><button type="button" class="pc-sp${k ? '' : ' main'}" data-pc="${n}" data-area="${esc(a.area)}" ` +
    `title="Play his ${a.k} rounds at ${esc(a.area)}"><span class="sa">${esc(a.area)}</span><span class="sb" aria-hidden="true">` +
    `<span style="width:${(a.share * 100).toFixed(1)}%"></span></span><span class="num" title="${pct(a.time)} of his time before contact held here">${a.k}</span></button>` +
    `<span class="pc-sr">${esc(a.regions.slice(0, 3).map(([r, x]) => `${r} ${x}`).join(', '))}</span></li>`).join('')}</ul>` +
    (rest.length ? `<p class="pc-more">${rest.length} more areas, ${rest.reduce((s, a) => s + a.k, 0)} rounds</p>` : '');
}

// `label`: a row's first cell (the buys as the weapon each shows)
function split(title, rows, c, label = s => esc(s.label)) {
  const body = rows.map(s => `<tr class="${s.read ? '' : 'few'}"><td>${label(s)}</td><td class="num">${s.n}</td>` +
    `<td class="num"><b>${pct(s.main_share)}</b></td><td class="else">${s.top && s.top !== c.main ? `${esc(s.top)} ${s.top_k}` : ''}</td></tr>`).join('');
  return `<table class="pc-split"><caption>${title}</caption><colgroup><col class="c0"><col><col><col></colgroup><thead><tr><th></th><th>rounds</th><th>at ${esc(c.main)}</th><th>else, most</th></tr></thead><tbody>${body}</tbody></table>`;
}

// a comparison with the other teams: both rates with their counts and the verdict; a gap the luck check alone would
// pass but the page's many comparisons do not says why it is not proven
function vs(F, t, who, others) {
  if (!t) return '';
  const CV = F.CV;
  const test = t.p == null ? 'not compared (no other-team rounds in his matches)' :
    `compared within each of ${t.matches} match${t.matches === 1 ? '' : 'es'} (the team and the other team of the same match), allowing for every comparison on this page. ${CV.rule}`;
  const why = t.tag === 0 && t.p != null && t.p < 0.05 ? ' <span class="faint">not yet proven: one of many comparisons</span>' : '';
  return `<span class="pc-vs">${who ? `${who} ` : ''}${pct(t.rate)} <span class="faint">(${t.k} of ${t.n})</span>, ${others} ${pct(t.f_rate)} <span class="faint">(${t.fk} of ${t.fn})</span> ` +
    `<span class="vt v${t.tag}" title="${esc(test)}">${esc(CV.verdict(t.tag))}</span>${why}</span>`;
}

// a figure row: the share, then on the same line its count and what it is
function big(label, value, sub) {
  return `<div class="pk"><b class="num">${value}</b><span>${label} <span class="faint">${sub}</span></span></div>`;
}

function ctSide(F, c) {
  const p = c.pushes;
  const kd = p.off_pushes ? `, ${p.off_kills} kills and ${p.off_deaths} deaths in ${p.off_pushes} pushes` : '';
  return `<div class="pc-push">${big('takes his spot by pushing', pct(p.take / p.n), `${p.take} of ${p.n} rounds`)}` +
    `${big('pushes off a held spot', pct(p.off / p.n), `${p.off} of ${p.n} rounds${kd}`)}</div>`;
}

function tSide(F, c) {
  const ro = c.roles, n = ro.attempts;
  const routes = c.routes.length ? `<p class="pc-route"><span class="dim">Routes to his spot</span> ${c.routes.map(([w, k]) =>
    `<span class="rt">${esc(w)} <span class="faint num">${k}</span></span>`).join('')}</p>` : '';
  return `<div class="pc-push">${big('enters the site first', pct(n ? ro.entry / n : null), `${ro.entry} of ${n} attempts`)}` +
    `${big('lurks, away from the pack', pct(n ? ro.lurk / n : null), `${ro.lurk} of ${n} attempts`)}${routes}</div>`;
}

// his spot against the other teams' players there (CT: also taking it by pushing and pushing off it)
function versus(F, c) {
  const v = c.vs || {};
  const own = F.cards.side === 'CT' && c.main ? `<p class="faint">At ${esc(c.main)} he takes it by pushing ${vs(F, v.take, '', 'other teams\' CTs there')}; pushes off ${vs(F, v.off, '', 'other teams\' CTs there')}.</p>` : '';
  return own + teamLine(F, c);
}

function duels(F, c) {
  if (!c.duels.length) return '';
  return `<p class="pc-duel"><span class="dim">First duels</span> ${c.duels.slice(0, MAX_DUELS).map(d =>
    `<span class="dl" title="his kills and deaths within ${F.cards.config.PLAYER_DUEL_SEC} s of his first duel">in ${esc(d.area)}: <b class="num">${d.kills}</b> kills, <b class="num">${d.deaths}</b> deaths <span class="faint">(${d.n} duels)</span></span>`).join('; ')}</p>`;
}

function teamLine(F, c) {
  const v = (F.cards.team.areas[c.main] || {}).vs;
  if (!v) return '';
  if (F.cards.side === 'T') return `<p class="pc-team faint">Rounds someone stands at ${esc(c.main)}: ${vs(F, v.share, F.team, 'other teams')}.</p>`;
  return `<p class="pc-team faint">Rounds someone holds ${esc(c.main)}: ${vs(F, v.share, F.team, 'other teams')}. ` +
    `${esc(F.team)}'s ${esc(c.main)} holders take it ${vs(F, v.take, 'by pushing', 'other teams')}; push off ${vs(F, v.off, '', 'other teams')}.</p>`;
}

// "Signs for this spot" (card_signs.py): per spot of his, the signs before he takes it that raise it over his
// normal, Maybe or Strong (the indicator page's badges and matches-left-out check), best first
function signs(F, c) {
  if (!F.cards.signs) return '';
  const S = F.cards.signs.by_player[c.id];
  if (!S) return '<div class="pc-signs"><p class="faint">Too few rounds to search.</p></div>';
  const when = w => (w.pre ? 'before the round' : `${Math.round(w.lead)} s before he takes it`);
  const one = (a, w) => `<li><span class="sg t${w.trust}" title="${esc(F.CV.badges[BADGE[w.trust]] || '')}">${BADGE[w.trust]}</span>` +
    `<span>When ${esc(w.words)}, ${esc(c.name)} is at <b>${esc(a)}</b> in <b class="num">${w.k}</b> of ${w.nx} rounds ` +
    `<span class="faint">(normally ${pct(w.base)}; ${when(w)}; ${w.ho_m ? `found again in ${w.ho_keep} of ${w.ho_m} matches left out` : 'not checked by match'})</span></span></li>`;
  const areas = c.areas.slice(0, SIGN_AREAS).map(a => a.area).filter(a => S.areas[a]);
  const list = areas.flatMap(a => S.areas[a].slice(0, SIGNS_PER_AREA).map(w => one(a, w))).join('');
  const none = c.main && !S.areas[c.main] ? `<p class="faint">No sign before he takes ${esc(c.main)} is found again yet.</p>` : '';
  return `<div class="pc-signs">${none}${list ? `<ul>${list}</ul>` : ''}</div>`;
}

// the opened card (its row, in views/formations.js, already says his name, role and main spot): his spots (each one
// plays those rounds), how steady he is across matches, his pushes or roles, his first duels, his holds on the map;
// behind folds the splits by lineup and buy, the other teams and the signs for his spot
export function playerCard(F, c, n) {
  const tags = [c.moving ? `<span title="rounds he never stopped ${F.cards.config.PLAYER_HOLD_MIN_SEC} s before his first duel or the hit: counted where he was when it came">${c.moving} on the move</span>` : '',
    c.no_spot ? `<span title="rounds he was only ever in the walk-through areas before his first duel or the hit">${c.no_spot} without a spot</span>` : ''].filter(Boolean).join(', ');
  const map = c.heat.length ? holdMap({ heat: c.heat, mates: c.mates, main: c.main, rpx: F.rpx, radar: F.radar,
    label: `${c.name}'s holds on the map: his main area marked, his teammates' spots dim` }) : '<div class="smap is-empty">no holds</div>';
  const fold = (id, title, body) => (body ? `<details class="fm-fold" data-fold="${id}"><summary>${title}</summary>${body}</details>` : '');
  return `<article class="pc"><div class="pc-top"><div class="pc-l"><h4>His spots</h4>${spots(n, c)}${c.main ? strip(F, c) : ''}` +
    `${tags ? `<p class="pc-tags faint">${tags}</p>` : ''}${F.cards.side === 'T' ? tSide(F, c) : ctSide(F, c)}${duels(F, c)}` +
    `<div class="pc-act"><button type="button" class="pill solid" data-pc="${n}"><span>His rounds</span><i class="play" aria-hidden="true"></i></button>` +
    `<span class="faint">all ${c.n} on one radar, his teammates dimmed</span></div></div><figure class="pc-map">${map}</figure></div>` +
    fold('split', 'By lineup and buy', `<div class="pc-splits">${split('By lineup', c.lineups, c)}${split('By buy', c.buys, c, s => buy(s.label, F.cards.side))}</div>`) +
    fold('vs', 'Against the other teams', versus(F, c)) + fold('signs', 'Signs for his spot', signs(F, c)) + '</article>';
}

// the reading of every card, once, above the list (how a spot is read)
export function cardsLede(F) {
  const K = F.cards, s = K.transit_stats, cfg = K.config;
  const tr = K.transit.map(a => `${a} (held in ${pct((s[a] || {}).held)} of visits)`).join(' and ');
  const who = K.side === 'T' ? 'Where each T stands' : 'Where each CT holds';
  const hit = K.side === 'T' ? "the team's hit" : "the Ts' hit";
  return `${who}: his longest stop of ${cfg.PLAYER_HOLD_MIN_SEC} s or more (within ${cfg.CT_SETUP_HOLD_RADIUS_U} u) before his first duel or ${hit}; ` +
    `a round he never stops counts where he was when it came. ${tr} are mostly walked through, so a stop there counts only from ${cfg.PLAYER_TRANSIT_SPOT_SEC} s. ` +
    `${K.rounds} rounds; other teams = the opponents' ${K.field_rounds} ${K.side} rounds in the same matches, compared by spot, not by name.`;
}

// his rounds (at `area`, or all) for the replay's overlay, from the round start, his hold start marked; `highlights`
// and `who` ask for only him in colour, his teammates dimmed
export function request(F, c, area) {
  const rows = c.rounds.filter(r => !area || r.area === area).map(r => {
    const [demo, round] = r.key.split(/:(?=[^:]+$)/);
    const q = F.plays[r.key] || {};
    return { demo, round: +round, op: 0, x: r.t0, label: q.label || r.key, buy: r.buy, won: r.won, end: q.rp || 'none', on: true,
      marks: [{ t: r.t0, label: 'his hold' }], highlights: [c.id], who: c.name, mates: true };
  });
  return { team: F.teamId, rounds: rows, mode: 'overlay', sync: 'start', xword: 'his hold', calm: true,
    focus: { players: [c.id], dim: 'teammates' }, group: area || 'His rounds',
    title: `${c.name}: ${area ? `his rounds at ${area}` : `his ${c.n} rounds`}, his teammates dimmed` };
}
