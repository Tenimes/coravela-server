// The Formations view (route #/team/<id>/map/<map>/<side>/formations): the formation page's reading
// (src/report/formation_page.py + formation_page.js + ct_cards.js) inside the app. Two tabs. Setups: on the left the
// setups at the How alike setting as one table by family (name, rounds, where they ended); on the right the picked
// setup (or family): its name, three facts (won, set by, the other teams) and its example round's setup on the map,
// Play all; its rounds and the other teams' rounds like it folded under it. Players: one line per player (name, role,
// main spot); a click opens his card under the line. The replay mounts under the setup or the card on the first
// click (ctx.replay.mount): Play puts a round beside the example round, synced when set (each from its own setup
// moment less the sync lead, marked) or from the round start; Setup opens both at their setup moments, paused; Play
// all puts every round of the setup on one radar (the overlay).
// The data: the unchanged formation result (GET results/<map>/formation?side=) and the view's meta
// (src/app/api/formations.py: areas at radar pixels, round labels, families, the shared words script).

import { setupMap, teamMap } from '../components/setup_map.js';
import { ROLE, byRole, cardsLede, home, playerCard, request as cardRequest } from '../components/player_card.js';
import * as Y from '../components/symbol.js';
import { visible } from '../components/roster_shown.js';

const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const pct = x => `${Math.round(x * 100)}%`;
// a setup's name with each count kept on the line of its area ("1 Cave" never breaks)
const keep = s => esc(s).replace(/(\d) /g, '$1&nbsp;');
const split = key => { const i = key.lastIndexOf(':'); return [key.slice(0, i), +key.slice(i + 1)]; };
const STORE = 'cv.formations.';
let live = null;                       // the mounted view: {el, handle, onKey}

// ── the model: the result's rounds as rows, the meta's words ───────────────────────────────────────────────────────

function row(meta, p) {
  const died = p.setup_died || 0, suffix = died ? ` (${died} dead before ${meta.dead_before})` : '';
  return { key: p.key, label: meta.labels[p.key] || p.key, buy: p.buy, rp: p.round_plant, won: p.won, pt: p.plant_t,
    setup: p.setup, dead: p.setup_dead || [], sw: p.setup_words, st: p.setup_t, rule: p.rule, seq: p.seq_words || [],
    n: p.setup_n == null ? meta.size : p.setup_n, died, sp: p.setup_words.endsWith(suffix) ? p.setup_words.slice(0, p.setup_words.length - suffix.length) : p.setup_words };
}

// result + meta (+ the words API, window.CV) -> the view's model M
export function model(result, meta, CV, teamId) {
  const fr = result.field_rounds || {};
  const plays = result.plays.map(p => row(meta, p));
  const k0 = Math.max(0, result.lambdas.findIndex(x => Math.abs(x - result.lambda) < 1e-9));
  const cards = result.cards && result.cards.cards && result.cards.cards.length ? result.cards : null;
  return { result, meta, CV, teamId, plays, fr: Object.fromEntries(Object.entries(fr).map(([k, p]) => [k, row(meta, p)])),
    k0, cards, team: meta.team, side: result.side, rpx: meta.rpx, radar: meta.radar || '',
    byKey: Object.fromEntries(plays.map(q => [q.key, q])) };
}

export const typesAt = (M, k) => M.result.types[k] || [];
const ids = t => t.members.map(([i]) => i);

// how the rounds end: per plant site (none: no plant), its rounds won and lost, biggest first
export function endings(M, list) {
  const c = new Map();
  list.forEach(i => {
    const p = M.plays[i], key = p.rp || 'none', e = c.get(key) || c.set(key, { n: 0, w: 0, l: 0 }).get(key);
    e.n += 1; e.w += p.won === true; e.l += p.won === false;
  });
  return [...c].sort((a, b) => b[1].n - a[1].n).map(([site, e]) => ({ site, ...e }));
}

const median = xs => { const s = xs.slice().sort((a, b) => a - b); return s.length ? s[Math.floor((s.length - 1) / 2)] : null; };

// ── the sidebar: the setups as one table (name, rounds, where it ends), by family ───────────────────────────────

// where a list of rounds ended: each plant site's letter (an empty box: no plant) and its rounds
export const plants = (M, list) => endings(M, list).map(x => `<span class="sym-in">${x.site === 'none' ? Y.noPlant() : Y.site(x.site, `planted ${x.site}`)}` +
  `<span class="num">${x.n}</span></span>`).join(' ');

function verdict(M, t) {
  if (!t.label) return '';
  const exp = t.expected != null ? ` Chance alone gives about ${(+t.expected).toFixed(0)}${+t.expected >= t.members.length ? ': not a pattern' : ''}.` : '';
  const fr = t.field_rate == null ? 'no rounds' : `${pct(t.field_rate)} (${t.field_hits} of ${t.field_rounds})`;
  return `<span class="vt v-${M.CV.verdictClass(t.label)}" title="${esc(`${M.team} ${pct(t.team_rate)} of its rounds, other teams ${fr}. ${M.CV.rule}${exp}`)}">${esc(M.CV.verdict(t.label))}</span>`;
}

export function sidebarPlays(M, k, sel) {
  const types = typesAt(M, k), fams = M.meta.families[k] || [];
  // two setups shown under the same name (their counts alike, only the dead before the setup apart) are told apart
  // by their example round
  const seen = new Map();
  types.forEach(t => seen.set(M.plays[t.medoid].sp, (seen.get(M.plays[t.medoid].sp) || 0) + 1));
  const N = M.plays.length;
  const item = ti => {
    const t = types[ti], list = ids(t), mp = M.plays[t.medoid], on = sel.type === ti && sel.family == null;
    const name = seen.get(mp.sp) > 1 ? `${mp.sp} (like ${mp.label})` : mp.sp;
    return `<tr class="fm-row${on ? ' on' : ''}"><td class="nm"><button type="button" class="fm-pick" data-type="${ti}" aria-pressed="${on}">${keep(name)}</button>` +
      `${M.CV.verdictClass(t.label) === 'own' ? ` ${verdict(M, t)}` : ''}</td><td class="n num">${list.length}<span>&nbsp;${pct(list.length / N)}</span></td><td class="pt">${plants(M, list)}</td></tr>`;
  };
  const fam = (f, fi) => {
    const list = familyRounds(M, k, fi), on = sel.family === fi;
    return `<tbody><tr class="fm-famr${on ? ' on' : ''}"><th class="nm" scope="rowgroup"><button type="button" class="fm-pick" data-family="${fi}" aria-pressed="${on}">${esc(f.name)}</button></th>` +
      `<td class="n num">${list.length}</td><td class="pt"></td></tr>${f.types.map(item).join('')}` +
      (f.loose.length ? `<tr class="fm-loose"><td colspan="3">${f.loose.length} round${f.loose.length > 1 ? 's' : ''} in no setup</td></tr>` : '') + '</tbody>';
  };
  return `<table class="fm-tbl"><thead><tr><th>Setup</th><th class="num">Rounds</th><th>Ends</th></tr></thead>${fams.map(fam).join('')}</table>`;
}

// the players by role band (each under its name, the site's symbol leading it), one line each: name, his main spot
// with its share as a meter and the count, his matches; the opened one with his card under it
export function sidebarPlayers(M, sel) {
  if (!M.cards) return '<p class="fm-empty">No player cards in this result.</p>';
  const [f1, f2] = FIGS[M.cards.side] || FIGS.T;
  const head = `<div class="pc-head" aria-hidden="true"><span>Player</span><span>Main spot</span><span>His spots</span><span class="r">Rounds there</span>` +
    `<span class="r">${f1.head}</span><span class="r">${f2.head}</span><span></span></div>`;
  const band = g => `<section class="pc-band" aria-label="${esc(g.name)}"><h3 class="pc-gh">${g.role === 'A' || g.role === 'B' ? `${Y.site(g.role, g.name)} ` : ''}${esc(g.name)}` +
    `<span class="num">${g.cards.length}</span><span class="pc-why">where he stands in most of his rounds</span></h3>${g.cards.map(([c, n]) => (sel.card === n ? playerMain(M, n) : playerRow(M, c, n, false))).join('')}</section>`;
  const map = teamMap({ players: M.cards.cards.map((c, n) => ({ n, id: c.id, name: c.name, heat: c.heat, main: c.main, on: sel.card === n })).filter((p) => visible([p]).length),
    rpx: M.rpx, radar: M.radar, label: `Where each ${M.cards.side} usually stands: his main spot` });
  return `<div class="pc-wrap"><div class="pc-list">${head}${byRole(M.cards.cards).map(band).join('')}</div>` +
    `<figure class="pc-team"><figcaption>Where each player usually stands</figcaption>${map}</figure></div>`;
}

// what he does from his spot, two figures a side (the card's own numbers): T his roles in the attempts, CT his pushes
const FIGS = {
  T: [{ head: 'Enters first', of: c => [c.roles.entry, c.roles.attempts] }, { head: 'Lurks', of: c => [c.roles.lurk, c.roles.attempts] }],
  CT: [{ head: 'Takes by push', of: c => [c.pushes.take, c.pushes.n] }, { head: 'Pushes off', of: c => [c.pushes.off, c.pushes.n] }],
};
const fig = ([k, n]) => (n ? `<span class="pc-fig"><span class="num">${k}</span>&nbsp;of&nbsp;<span class="num">${n}</span></span>` : '<span class="pc-fig faint">-</span>');

// his top spots as one split bar (the main one in ink, the next two lighter), each segment its share of his rounds
function spotsBar(c) {
  const top = (c.areas || []).slice(0, 3).filter(a => a.share > 0);
  if (!top.length) return '<span></span>';
  const title = top.map(a => `${a.area} ${a.k}`).join(', ');
  return `<span class="pc-meter" title="${esc(title)}">${top.map((a, k) => `<i class="s${k}" style="width:${(a.share * 100).toFixed(1)}%"></i>`).join('')}</span>`;
}

function playerRow(M, c, n, open) {
  const share = c.main && c.n ? c.main_k / c.n : null;
  const spot = c.main ? esc(c.main) : '<span class="faint">no spot held</span>';
  const meter = spotsBar(c);
  const figs = (FIGS[M.cards.side] || FIGS.T).map(f => fig(f.of(c))).join('');
  const count = c.main ? `<span class="num">${c.main_k}</span>&nbsp;of&nbsp;<span class="num">${c.n}</span> <span class="pc-pct num">${pct(share)}</span>` : `<span class="num">${c.n}</span>&nbsp;rounds`;
  const m = c.matches.length;
  // the group he stands in more than other teams' players, when it is not where he stands most
  const lean = c.role && c.role !== home(c) && ROLE[c.role] ? `more on ${ROLE[c.role]} than other teams' ${M.cards.side}s` : '';
  const note = [c.standin ? 'stand-in' : '', lean, m <= 2 || c.n < 30 ? 'few rounds: read as examples' : ''].filter(Boolean).join(', ');
  return `<button type="button" class="pc-row" data-card="${n}" aria-expanded="${open}"><span class="pc-nm">${esc(c.name)}</span>` +
    `<span class="pc-spot">${spot}</span>${meter}<span class="pc-k">${count}</span>${figs}` +
    `<span class="pc-note"><span class="num">${m}</span>&nbsp;match${m === 1 ? '' : 'es'}</span><span class="pc-chev" aria-hidden="true"></span>` +
    `${note ? `<span class="pc-warn">${esc(note)}</span>` : ''}</button>`;
}

// ── the main area: a setup ──────────────────────────────────────────────────────────────────────────────────────────

// the three facts a coach reads first: how often it wins, when they are set, whether other teams play it too
function facts(M, list, t) {
  const won = list.filter(i => M.plays[i].won === true).length;
  const set = median(list.map(i => M.plays[i].st));
  const cell = (dt, dd, title) => `<div${title ? ` title="${esc(title)}"` : ''}><dt>${dt}</dt><dd>${dd}</dd></div>`;
  const others = t && t.label ? cell('Other teams', `${t.field_rate == null ? 'no rounds' : `<span class="num">${t.field_hits}</span>&nbsp;of&nbsp;<span class="num">${t.field_rounds}</span>`} ${verdict(M, t)}`) : '';
  return `<dl class="fm-facts">${cell('Won', `<span class="num">${won}</span>&nbsp;of&nbsp;<span class="num">${list.length}</span>`)}` +
    `${set == null ? '' : cell('Set by', `<span class="num">${esc(M.CV.moment(set).replace(/ \(.*\)$/, ''))}</span>`, `the middle round's moment they are set: ${M.CV.moment(set)}`)}${others}</dl>`;
}

function hero(M, o) {
  return `<article class="fm-play" data-n="${o.n}"><div class="fm-top"><div class="fm-copy">${o.up || ''}<h2>${keep(o.name)}</h2>${o.facts}` +
    `<div class="fm-actions">${o.actions}</div></div><figure class="fm-map">${o.map}</figure></div></article>`;
}

function syncSeg(sync) {
  return `<div class="fm-seg" role="group" aria-label="How the rounds start"><button type="button" data-sync="set" aria-pressed="${sync === 'set'}">Sync when set</button>` +
    `<button type="button" data-sync="start" aria-pressed="${sync === 'start'}">From round start</button></div>`;
}

const ending = p => `${p.rp ? `planted ${p.rp}` : 'no plant'}${p.won === true ? ', won' : p.won === false ? ', lost' : ''}`;
// the buy and the end after the moment, for a phone, where their own columns fold away (formations.css)
const more = p => `, ${p.buy}, ${ending(p)}`;
const men = (M, p) => (p.died ? ` <span class="tag" title="dead before they were set: counted where his role stood, at a lower weight">${p.died} dead before ${esc(M.meta.dead_before)}</span>` : '') +
  (p.n < M.meta.size ? ` <span class="tag" title="players missing from the round">${p.n}-man</span>` : '');

function members(M, t, lam) {
  const m = t.medoid;
  const rows = t.members.map(([i, x], k) => {
    const p = M.plays[i], fit = k ? Math.max(0, 1 - x / lam) : 1;
    const btn = k ? `<button type="button" class="lr" data-a="${m}" data-b="${i}">Play</button><button type="button" class="lr" data-a="${m}" data-b="${i}" data-setup="1">Setup</button>` :
      `<button type="button" class="lr" data-a="${m}" data-b="${m}" data-setup="1">Setup</button>`;
    return `<tr class="${k ? '' : 'med'}"><td class="rd">${esc(p.label)}${k ? '' : ' <span class="ex" title="the others are compared with it">example</span>'}</td><td class="su">${esc(p.sp)}${men(M, p)}</td>` +
      `<td class="fit" title="How close to the example round at this How alike setting: full is the same"><i style="--f:${(fit * 100).toFixed(0)}%"></i></td>` +
      `<td class="at num" title="${esc(p.rule)}" data-more="${esc(more(p))}">${esc(M.CV.moment(p.st, p.pt))}</td><td class="by">${Y.buy(p.buy, M.side)}</td><td class="en">${Y.ending({ plant: p.rp, won: p.won })}</td><td class="bt">${btn}</td></tr>`;
  }).join('');
  return `<details class="fm-fold" data-fold="rounds"><summary>Its rounds<span class="num">${t.members.length}</span></summary><div class="fm-tablewrap"><table class="fm-mem"><thead><tr><th>Round</th><th>Setup</th>` +
    `<th title="how close to the example round">Fit</th><th class="num" title="the moment they are set">Set at</th><th>Buy</th><th>End</th><th></th></tr></thead><tbody>${rows}</tbody></table></div></details>`;
}

function others(M, t) {
  const chips = (t.examples || []).map(([f]) => {
    const key = M.result.field_keys[f], p = M.fr[key];
    return p ? `<tr><td class="rd">${esc(p.label)}</td><td class="su">${esc(p.sw)}</td><td class="bt"><button type="button" class="lr" data-a="${t.medoid}" data-f="${esc(key)}">Play</button></td></tr>` : '';
  }).join('');
  // the examples are a few of the other teams' rounds like it (the facts above count them all)
  const n = (t.examples || []).length, all = t.field_hits || 0;
  return chips ? `<details class="fm-fold" data-fold="others"><summary>Other teams' rounds like it<span class="num">${n}${all > n ? `&nbsp;of&nbsp;${all}` : ''}</span></summary>` +
    `<table class="fm-mem"><tbody>${chips}</tbody></table></details>` : '';
}

const playAll = (what, sync) => `<button type="button" class="pill solid" data-all="${what}"><span>Play all</span><i class="play" aria-hidden="true"></i></button>${syncSeg(sync)}`;

export function playMain(M, k, ti, sync) {
  const t = typesAt(M, k)[ti];
  if (!t) return '<p class="fm-empty">No two rounds this close. Move How alike to the right.</p>';
  const list = ids(t), mp = M.plays[t.medoid], fams = M.meta.families[k] || [];
  const fi = fams.findIndex(f => f.types.includes(ti));
  const up = fi >= 0 ? `<button type="button" class="fm-up" data-family="${fi}">${esc(fams[fi].name)}</button>` : '';
  const map = setupMap({ areas: M.meta.areas, counts: mp.setup, dead: mp.dead, rpx: M.rpx, radar: M.radar, label: `The example round's setup: ${mp.sw}` });
  return hero(M, { n: list.length, name: mp.sp, up, facts: facts(M, list, t), map, actions: playAll('type', sync) }) +
    `<div class="fm-replay" data-slot="replay"></div>${members(M, t, M.result.lambdas[k])}${others(M, t)}`;
}

// ── the main area: a family ─────────────────────────────────────────────────────────────────────────────────────────

export function familyRounds(M, k, fi) {
  const f = (M.meta.families[k] || [])[fi], types = typesAt(M, k);
  return f ? [...f.types.flatMap(ti => ids(types[ti])), ...f.loose] : [];
}

export function familyMain(M, k, fi, sync) {
  const f = (M.meta.families[k] || [])[fi];
  if (!f) return '<p class="fm-empty">No such plan at this setting.</p>';
  const list = familyRounds(M, k, fi);
  const avg = M.meta.areas.map((_, a) => Math.round(list.reduce((s, i) => s + M.plays[i].setup[a], 0) / list.length * 10) / 10);
  const map = setupMap({ areas: M.meta.areas, counts: avg.map(x => (x >= 0.2 ? x : 0)), rpx: M.rpx, radar: M.radar, label: `${f.name}: players in each area once set, on average` });
  const loose = f.loose.map(i => { const p = M.plays[i];
    return `<tr><td class="rd">${esc(p.label)}</td><td class="su">${esc(p.sp)}${men(M, p)}</td><td class="at num" data-more="${esc(more(p))}">${esc(M.CV.moment(p.st, p.pt))}</td><td class="by">${Y.buy(p.buy, M.side)}</td><td class="en">${Y.ending({ plant: p.rp, won: p.won })}</td><td class="bt"><button type="button" class="lr" data-one="${i}">Play</button></td></tr>`; }).join('');
  return hero(M, { n: list.length, name: f.name, facts: facts(M, list, null), map, actions: playAll('family', sync) }) +
    `<div class="fm-replay" data-slot="replay"></div>` +
    (loose ? `<details class="fm-fold" data-fold="loose"><summary>Rounds in no setup<span class="num">${f.loose.length}</span></summary><div class="fm-tablewrap"><table class="fm-mem"><tbody>${loose}</tbody></table></div></details>` : '');
}

// ── the main area: a player ─────────────────────────────────────────────────────────────────────────────────────────

const cardsF = M => ({ cards: M.cards, plays: M.byKey, team: M.team, rpx: M.rpx, radar: M.radar, CV: M.CV, teamId: M.teamId });

export function playerMain(M, n) {
  const c = M.cards && M.cards.cards[n];
  if (!c) return '<p class="fm-empty">No player cards in this result.</p>';
  return `<div class="pc-open">${playerRow(M, c, n, true)}${playerCard(cardsF(M), c, n)}<div class="fm-replay" data-slot="replay"></div></div>`;
}

// ── what the replay is asked to show ───────────────────────────────────────────────────────────────────────────────

// a round for the replay (components/replay.js): t0 is its moment (the setup moment: the overlay syncs at it, the
// reviewer marks it); `op` where the reviewer opens (it starts its lead before it): the moment when synced or for
// Setup, the round start otherwise; the overlay's own fields (buy, end, won, medoid, on) ride along
function round(M, p, sync, setup, extra = {}) {
  const [demo, r] = split(p.key);
  return { demo, round: r, t0: p.st, op: setup || sync === 'set' ? p.st : 0, label: p.label, buy: p.buy, end: p.rp || 'none',
    won: p.won, marks: [{ t: p.st, label: `the moment ${M.meta.moment}` }], ...extra };
}
const overlaySync = sync => (sync === 'set' ? 'hit' : 'start');      // overlay.js's names for the two

// a: the example round, b: a round of the setup or another team's (its key); `setup`: both at the moment, paused.
// The reviewer steps through the two, opened on b. No title of its own when playing: the replay's bar then names the
// round on screen (a fixed "Beside the example round <a>" read as the name of b while b played)
export function pairRequest(M, a, b, sync, setup) {
  const rows = (a === b ? [a] : [a, b]).map((p, n) => round(M, p, sync, setup, { medoid: !n }));
  return { team: M.teamId, rounds: rows, mode: 'round', j: rows.length - 1, paused: !!setup, sync: setup ? 'set' : sync,
    group: 'The example round and this round', ...(setup ? { title: `At the moment ${M.meta.moment}` } : {}) };
}

// every round of `list` (the example round first) on one radar; `others`: other teams' rounds, unchecked at first
export function allRequest(M, list, title, sync, first, otherKeys = []) {
  const order = first == null ? list : [first, ...list.filter(i => i !== first)];
  const rows = order.map(i => round(M, M.plays[i], sync, false, { medoid: i === first, on: true }));
  const extra = otherKeys.filter(k => M.fr[k]).map(k => round(M, M.fr[k], sync, false, { other: true, on: false, label: `${M.fr[k].label} (other team)` }));
  return { team: M.teamId, rounds: [...rows, ...extra], mode: 'overlay', sync: overlaySync(sync), areas: M.meta.areas,
    xword: `the moment ${M.meta.moment}`, group: `Its ${rows.length} rounds`, title };
}

export function typeAllRequest(M, k, ti, sync) {
  const t = typesAt(M, k)[ti];
  return allRequest(M, ids(t), `Setup: ${M.plays[t.medoid].sp}`, sync, t.medoid, (t.examples || []).map(([f]) => M.result.field_keys[f]));
}

// ── the DOM: render, state, events ─────────────────────────────────────────────────────────────────────────────────

function installWords(src) {
  if (typeof document === 'undefined') return globalThis.CV;
  if (!globalThis.CV || globalThis.__cvWordsSrc !== src) {
    const s = document.createElement('script');
    s.textContent = src;
    document.head.appendChild(s);
    s.remove();
    globalThis.__cvWordsSrc = src;
  }
  return globalThis.CV;
}

const load = key => { try { return JSON.parse(localStorage.getItem(STORE + key) || 'null'); } catch (e) { return null; } };
const save = (key, v) => { try { localStorage.setItem(STORE + key, JSON.stringify(v)); } catch (e) { /* private window */ } };
const url = (ctx, path) => (ctx.api && ctx.api.url ? ctx.api.url(path) : `/api${path}`);

function shell(M, S) {
  return `<div class="fm" data-side="${esc(M.side)}" data-view="${S.tab}"><aside class="fm-side"><div class="fm-tabs" role="tablist">` +
    `<button type="button" role="tab" data-tab="plays" aria-selected="${S.tab === 'plays'}">Setups <span class="num">${typesAt(M, S.k).length}</span></button>` +
    `<button type="button" role="tab" data-tab="players" aria-selected="${S.tab === 'players'}"${M.cards ? '' : ' disabled'}>Players <span class="num">${M.cards ? visible(M.cards.cards).length : 0}</span></button></div>` +
    `<div class="fm-alike"><label for="fm-lam">How alike</label><span class="faint">stricter</span>` +
    `<input id="fm-lam" type="range" min="0" max="${M.result.lambdas.length - 1}" step="1" value="${S.k}" aria-label="How alike the rounds of a setup must be: stricter to the left, looser to the right">` +
    `<span class="faint">looser</span></div><nav class="fm-list" aria-label="Setups"></nav>` +
    `<details class="fm-help"><summary>How to read this</summary><p>${esc(M.meta.lede)}</p><p>${esc(M.meta.rule)}</p><p>${esc(M.meta.others)}</p>` +
    `<p>Play: a round beside the setup's example round. Sync when set: each from ${M.meta.sync} s before the moment ${esc(M.meta.moment)} in its own round, so both get there at the same instant (marked on the seek bar); from round start: both from the start of the round. Setup: each at the moment ${esc(M.meta.moment)}, paused. Play all: every round of the setup on one radar.</p>` +
    `${M.cards ? `<p>${esc(cardsLede(cardsF(M)))}</p>` : ''}</details></aside>` +
    `<main class="fm-main" aria-live="polite"></main></div>`;
}

// a result read before the map's regions were renamed: its plans miss the players in the renamed areas
function stale(M) {
  const a = M.meta.stale_areas || [];
  return a.length ? `<p class="fm-empty" role="note">These setups were read before the map's regions were renamed (${esc(a.join(', '))}), ` +
    `so their plans may be grouped wrongly. Press Read again on the <a href="#/team/${encodeURIComponent(M.teamId)}/demos">Demos</a> tab.</p>` : '';
}

function paintSide(el, M, S) {
  el.firstElementChild.dataset.view = S.tab;
  el.querySelector('.fm-list').innerHTML = S.tab === 'plays' ? stale(M) + sidebarPlays(M, S.k, S) : '';
  el.querySelectorAll('[data-tab]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.tab === S.tab)));
  el.querySelector('[data-tab="plays"] .num').textContent = typesAt(M, S.k).length;
}

function mainHtml(M, S) {
  if (S.tab === 'players') return sidebarPlayers(M, S);
  return S.family != null ? familyMain(M, S.k, S.family, S.sync) : playMain(M, S.k, S.type, S.sync);
}

function firstPair(M, S) {
  if (S.tab === 'players' || S.family != null) return null;
  const t = typesAt(M, S.k)[S.type];
  return t && t.members.length > 1 ? pairRequest(M, M.plays[t.members[0][0]], M.plays[t.members[1][0]], S.sync, false) : null;
}

// the replay under the main area: mounted once per drawing of it (ctx.replay.mount), then opened again on each
// request; without mount (the shell's stub) the replay over the app, on a click only
function showReplay(ctx, el, req, opened) {
  if (!ctx.replay || !req) return;
  const slot = el.querySelector('[data-slot="replay"]');
  const opts = { ...req, paused: req.paused || !opened };
  if (ctx.replay.mount && slot) {
    if (live.handle && live.slot === slot && live.handle.open) live.handle.open(opts);
    else { drop(); live.handle = ctx.replay.mount(slot, opts); live.slot = slot; }
  } else if (opened && ctx.replay.open) ctx.replay.open(opts);
  live.last = req;
  if (opened && slot && slot.scrollIntoView) slot.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

function drop() {
  const h = live && live.handle;
  if (h) (h.destroy || h.dispose || (() => {})).call(h);
  if (live) { live.handle = null; live.slot = null; }
}

function paintMain(ctx, el, M, S) {
  const main = el.querySelector('.fm-main');
  drop();
  main.innerHTML = mainHtml(M, S);
  if (live) { live.last = null; live.again = sync => firstPair(M, { ...S, sync }); }
  save(`${M.teamId}.${M.result.map}.${M.side}`, { tab: S.tab, k: S.k, medoid: S.medoid, family: S.family, sync: S.sync });
}

// a new How alike setting keeps the picked setup when one at the new setting holds its example round
function retarget(M, S) {
  const types = typesAt(M, S.k);
  const at = types.findIndex(t => t.medoid === S.medoid);
  const holds = types.findIndex(t => t.members.some(([i]) => i === S.medoid));
  S.type = at >= 0 ? at : holds >= 0 ? holds : 0;
  S.medoid = types[S.type] ? types[S.type].medoid : null;
  if (S.family != null && S.family >= (M.meta.families[S.k] || []).length) S.family = null;
}

function onClick(ctx, el, M, S, e) {
  const dot = e.target.closest('g[data-card]');          // a player on the team map opens him as his row does
  if (dot && el.contains(dot)) { S.card = S.card === +dot.dataset.card ? -1 : +dot.dataset.card; paintMain(ctx, el, M, S); return; }
  const b = e.target.closest('button');
  if (!b || !el.contains(b)) return;
  const d = b.dataset, types = typesAt(M, S.k);
  if (d.tab && d.tab !== S.tab) { S.tab = d.tab; paintSide(el, M, S); paintMain(ctx, el, M, S); return; }
  if (d.type != null) { S.type = +d.type; S.medoid = types[S.type].medoid; S.family = null; paintSide(el, M, S); paintMain(ctx, el, M, S); focusMain(el); return; }
  if (d.family != null && !b.classList.contains('static')) { S.family = +d.family; paintSide(el, M, S); paintMain(ctx, el, M, S); focusMain(el); return; }
  if (d.card != null) { S.card = S.card === +d.card ? -1 : +d.card; paintMain(ctx, el, M, S); return; }
  if (d.sync) {
    S.sync = d.sync;
    el.querySelectorAll('[data-sync]').forEach(x => x.setAttribute('aria-pressed', String(x.dataset.sync === S.sync)));
    if (live.last && live.again) showReplay(ctx, el, { ...live.again(S.sync) }, true);
    return;
  }
  const req = request(M, S, d);
  if (req) { live.again = sync => request(M, { ...S, sync }, d); showReplay(ctx, el, req, true); }
}

// the replay request a button stands for (null: not a replay button)
export function request(M, S, d) {
  if (d.pc != null) return cardRequest(cardsF(M), M.cards.cards[+d.pc], d.area || null);
  if (d.all === 'type') return typeAllRequest(M, S.k, S.type, S.sync);
  if (d.all === 'family') { const f = M.meta.families[S.k][S.family]; return allRequest(M, familyRounds(M, S.k, S.family), `Plan: ${f.name}`, S.sync, null); }
  if (d.one != null) return allRequest(M, [+d.one], M.plays[+d.one].label, S.sync, +d.one);
  if (d.f) return pairRequest(M, M.plays[+d.a], M.fr[d.f], S.sync, false);
  if (d.a != null) return pairRequest(M, M.plays[+d.a], M.plays[+d.b], S.sync, !!d.setup);
  return null;
}

function focusMain(el) {
  if (typeof window !== 'undefined' && window.matchMedia && window.matchMedia('(max-width: 760px)').matches) {
    el.querySelector('.fm-main').scrollIntoView({ block: 'start', behavior: 'smooth' });
  }
}

function initial(M, saved) {
  const S = { tab: 'plays', k: M.k0, type: 0, medoid: null, family: null, sync: 'set', ...(saved || {}), card: -1 };
  if (S.tab === 'players' && !M.cards) S.tab = 'plays';
  S.k = Math.min(Math.max(0, S.k | 0), M.result.lambdas.length - 1);
  retarget(M, S);
  return S;
}

function styles() {
  if (typeof document === 'undefined' || document.querySelector('link[data-view="formations"]')) return;
  const l = Object.assign(document.createElement('link'), { rel: 'stylesheet', href: new URL('./formations.css', import.meta.url).href });
  l.dataset.view = 'formations';
  document.head.appendChild(l);
}

export async function render(el, ctx) {
  dispose();
  styles();
  const p = ctx.params || {}, teamId = p.team || p.id, map = p.map, side = String(p.side || 'T').toUpperCase();
  el.innerHTML = '<div class="fm fm-loading"><p>Reading the setups...</p></div>';
  let result, meta;
  try {
    [result, meta] = await Promise.all([ctx.api.get(`/teams/${encodeURIComponent(teamId)}/results/${encodeURIComponent(map)}/formation?side=${side}`),
      ctx.api.get(`/formations/${encodeURIComponent(teamId)}/${encodeURIComponent(map)}/${side}`)]);
  } catch (err) {
    if (err && err.name === 'AbortError') return;
    const name = ((ctx.maps || []).find(m => m.key === map) || { name: map }).name;
    el.innerHTML = err && err.status && err.status !== 404
      ? `<div class="fm fm-loading"><p>The setups for ${esc(side)} on ${esc(name)} could not be read: ${esc(err.message)}</p></div>`
      : `<div class="fm fm-loading"><p>No setups for ${esc(side)} on ${esc(name)} yet: they are read once this map's demos are processed. ` +
        `<a href="#/team/${encodeURIComponent(teamId)}/demos">Open the demos</a></p></div>`;
    return;
  }
  meta.radar = url(ctx, `/formations/radar/${encodeURIComponent(result.map)}`);
  const M = model(result, meta, installWords(meta.words_js), teamId);
  const S = initial(M, load(`${teamId}.${result.map}.${side}`));
  el.innerHTML = shell(M, S);
  live = { el, handle: null, last: null, again: null };
  const click = e => onClick(ctx, el, M, S, e);
  const slide = e => { S.k = +e.target.value; retarget(M, S); paintSide(el, M, S); paintMain(ctx, el, M, S); };
  el.addEventListener('click', click);
  el.querySelector('#fm-lam').addEventListener('input', slide);
  live.off = () => el.removeEventListener('click', click);
  live.again = sync => firstPair(M, { ...S, sync });
  paintSide(el, M, S);
  paintMain(ctx, el, M, S);
}

export function dispose() {
  if (!live) return;
  drop();
  if (live.off) live.off();
  live = null;
}
