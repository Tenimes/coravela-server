// The page of the indicator search, for a coach (inlined by indicators_page.py after the replay's renderer,
// round_decode.js, review.js and words.js: window.CV, the pages' one vocabulary). One view: one section per
// plan of the level (most frequent first; a plan's eco rounds under it, as a part of it, from `split_min` rounds): a
// header (how often, how it ends, the buys) and a table of its signs (badge, sign, sign then play, normally, play had
// sign, matches it showed in, warning), sorted by any column (default: badge, then score); then the coach's ideas,
// each judged alone. A narrower sign is a row only when it beats its
// parent by `tree_gain` (beatsParent). A row opens its full sentence, the score's breakdown, its place in the tree
// (the general versions above, the narrower ones under it, each with its numbers) and its rounds; Play opens a round
// in the reviewer (review.js: one round, both teams, the sign marked on the seek bar and its people ringed).

// a narrower sign shows under its parent only when it beats it for the same play by `gain` with `minK` rounds or more
// (no parent row: nothing to beat); src/tests/test_indicators.py runs it in node
function beatsParent(r, p, gain, minK) {
  return r.k >= minK && (!p || r.p_yx - p.p_yx >= gain - 1e-9);
}
if (typeof module !== 'undefined') module.exports = { beatsParent };

(function () {
  'use strict';
  if (typeof document === 'undefined') return;
  const D = JSON.parse(document.getElementById('in-data').textContent);
  const $ = id => document.getElementById(id);
  const plays = $('plays'), note = $('in-note'), shown = $('shown'), kind = $('kind'), query = $('q');
  const minRounds = $('minr'), minWarn = $('minw'), common = $('common');
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const pct = x => `${Math.round(x * 100)}%`;
  const BADGE = ['Weak', 'Maybe', 'Strong'], RULER = 60;
  const COLS = [['trust', 'Badge', 'Strong, Maybe or Weak: how far the sign can be trusted (click a row for why)'],
    ['x', 'Sign', 'what the other side can see or hear before they are set'],
    ['p_yx', 'Sign, then play', 'of the rounds with the sign, how many were this play; under it the rate to expect in new matches (the count pulled towards normal: few rounds prove little)'],
    ['base', 'Normally', 'how often they run this play over all their rounds'],
    ['p_xy', 'Play had sign', 'of the play\'s rounds, how many had the sign before they were set'],
    ['ho_up', 'Matches it showed in', 'of the matches where the sign came up: in how many the play then came more often than normal (the rounds with the sign in brackets). A dot per match: amber, the play in most of its rounds with the sign; half, more often than normal but not most; grey, no more than normal. Ringed: without that match the search would not list it. Found again: checked on a new match, each of those matches left out in turn'],
    ['lead', 'Warning', `typical seconds from the sign to the moment ${D.moment.word}`]];
  // against the other teams (field.py): their opponents' rounds on the side, read with the same signs and placed in this team's plays
  const FLABEL = [0, 1, 2].map(v => CV.verdict(v));
  const FCOLS = [['f_px', 'Sign shows', 'how often the sign shows in the other teams\' rounds on this side'],
    ['f_pyx', 'Then play', 'of the other teams\' rounds with the sign, how many were this play'],
    ['f_label', 'Verdict', `${CV.rule} Checked only on the rows listed at first, which were picked on ${D.team}'s own numbers: a hint.`]];
  const fieldSel = $('field');
  let level = D.base_levels[0], open = '', sortKey = 'trust', dir = -1;
  const more = new Set(), badges = new Set([1, 2]);
  const minPyx = $('minp');
  minRounds.value = D.min_k; minWarn.value = D.min_lead; minPyx.value = Math.round(D.min_pyx * 100);
  D.x.forEach(x => { x.pre = x.occ.every(o => o[1] < 0); });
  // the players' levels and the Player filter (indicators_players.js), on a page with players
  const PL = window.INDICATOR_PLAYERS ? window.INDICATOR_PLAYERS.init(D, section) : null;

  // a level's rows as objects keyed "level|x|y", with the row of the parent sign for the same play
  const cache = {};
  function rowsOf(name) {
    if (cache[name]) return cache[name];
    const L = D.levels[name];
    if (!L) return (cache[name] = { rows: [], by: new Map(), kids: new Map() });
    const rows = L.rows.map(a => Object.fromEntries(D.cols.map((c, i) => [c, a[i]])));
    rows.forEach(r => { r.level = name; r.id = `${name}|${r.x}|${r.y}`; r.pid = r.parent >= 0 ? `${name}|${r.parent}|${r.y}` : ''; });
    const kids = new Map();
    rows.forEach(r => { if (r.pid) (kids.get(r.pid) || kids.set(r.pid, []).get(r.pid)).push(r); });
    return (cache[name] = { rows, by: new Map(rows.map(r => [r.id, r])), kids });
  }
  const hyps = (D.hypotheses || []).map((h, i) => Object.assign({}, h, { id: `hyp|${i}`, pid: '' }));
  // the coach's verdict on a sign (coach_verdicts.json, or set here with the comment's verdict buttons, which win):
  // it replaces the badge shown and filtered on; the data's badge and every count stay next to it
  const VERDICT = { Strong: 2, Maybe: 1, Weak: 0, Wrong: 0 };
  const coachFile = new Map((D.coach || []).filter(c => c.x >= 0 && c.y >= 0).map(c => [`${c.level}|${c.x}|${c.y}`, c]));
  function coachOf(r) {
    const L = D.levels[r.level], C = window.INDICATOR_COMMENTS;
    const here = C && C.coach && L && L.ys[r.y] ? C.coach(`${r.level}|${D.x[r.x].k}|${L.ys[r.y].name}`) : '';
    if (here) return { verdict: here, note: '', from: 'set on this page' };
    const f = coachFile.get(`${r.level}|${r.x}|${r.y}`);
    return f ? { verdict: f.verdict, note: f.note, from: 'the coach\'s verdicts file' } : null;
  }
  const shownTrust = r => { const c = coachOf(r); return c ? VERDICT[c.verdict] : r.trust; };
  // what tells the rounds of a sign apart (apart.py): a second sign splitting them into the play and not, by the row's
  // sign, else by the same sign at another time (a table lists the best of a sign's times); the split of the sign itself first
  function apart(name) {
    const R = rowsOf(name);
    if (!R.apart) {
      R.apart = new Map();
      ((D.levels[name] || {}).apart || []).forEach(a => { R.apart.set(`${a.x}|${a.y}`, a); const g = `g${D.x[a.x].g}|${a.y}`; if (!R.apart.has(g)) R.apart.set(g, a); });
    }
    return R.apart;
  }
  const find = id => (id.startsWith('hyp|') ? hyps[+id.split('|')[1]] : rowsOf(id.split('|')[0]).by.get(id));

  // ── which signs are rows ───────────────────────────────────────────────────────────────────────────────────────
  const num = (el, d) => (el.value === '' ? d : +el.value);
  // `o`: a filter lifted to see what it hides (an empty play says which one): any warning, any badge, any count
  function passes(r, o) {
    const q = query.value.trim().toLowerCase(), L = D.levels[r.level];
    o = o || {};
    return (o.badge || badges.has(shownTrust(r))) && (o.count || (r.k >= num(minRounds, 0) && r.p_yx >= num(minPyx, 0) / 100 - 1e-9)) &&
      (o.warn || D.x[r.x].pre || r.lead >= num(minWarn, 0)) &&
      (common.checked || r.px < D.max_px) && (!kind.value || D.x[r.x].f === kind.value) &&
      (!q || `${D.x[r.x].w} ${L.ys[r.y].noun}`.toLowerCase().includes(q)) &&
      (!fieldSel || fieldSel.value === '' || r.f_label === +fieldSel.value) &&
      (!window.INDICATOR_COMMENTS || window.INDICATOR_COMMENTS.keep(r.id)) && (!PL || PL.keep(r));
  }
  // a row raises the play over normal and passes the filters; a narrower sign must also beat its parent
  function qualifies(r, o) {
    if (!(r.p_yx > r.base && passes(r, o))) return false;
    return r.parent < 0 || beatsParent(r, find(r.pid), D.tree_gain, D.min_k);
  }
  // of signs that differ only by their time ("by 1:15", "by 1:05", ...) the best: badge, then score
  const rank = r => shownTrust(r) + Math.min(r.score, 0.999);
  function bestOfTimes(rows) {
    const best = new Map();
    rows.forEach(r => { const g = D.x[r.x].g, b = best.get(g); if (!b || rank(r) > rank(b)) best.set(g, r); });
    return [...best.values()];
  }
  const value = (r, k) => (k === 'x' ? D.x[r.x].w : k === 'lead' && D.x[r.x].pre ? 1e9 : k === 'trust' || k === 'score' ? rank(r) : r[k] == null ? -1 : r[k]);
  const order = list => list.sort((a, b) => {
    const x = value(a, sortKey), y = value(b, sortKey);
    return (typeof x === 'string' ? x.localeCompare(y) : x - y) * dir || rank(b) - rank(a) || value(b, 'lead') - value(a, 'lead');
  });

  // ── words ──────────────────────────────────────────────────────────────────────────────────────────────────────
  // capitalised, unless it starts with a player's name ("dem0n is the round's first kill")
  const cap = s => ((D.players || []).some(p => s.startsWith(p.name)) ? s : s.charAt(0).toUpperCase() + s.slice(1));
  const warning = r => (D.x[r.x].pre ? 'Known before the round starts.' : `Warning: about ${Math.round(r.lead)} s before ${D.moment.word}` +
    `${D.moment.hit ? ` (about ${Math.round(r.lead + D.moment.hit)} s before the hit)` : ''}.`);
  const matchWord = n => `${n} match${n === 1 ? '' : 'es'}`;
  // proven: a Strong badge whose record on a new match holds; anything else never reads as a rule ("5 of 5" bare)
  const proven = r => r.trust === 2 && !String(r.id).startsWith('hyp|') && !((record(r) || {}).tag);
  function sentence(r) {
    const y = D.levels[r.level].ys[r.y], noun = y.noun, every = r.f_label === 1;
    const lead = every ? `When ${D.x[r.x].w}, ${noun} follows` : `When ${D.x[r.x].w}, ${D.team} ${y.verb}`;
    const count = proven(r) ? `in ${r.k} of ${r.nx} rounds (normally ${pct(r.base)}). Seen in ${matchWord(r.matches)}.`
      : `in ${r.k} of ${r.nx} rounds, in ${matchWord(r.matches)}: ${r.k === r.nx || r.nx < 10 ? 'too few to trust' : 'not proven'} ` +
        `(expect about ${pct(r.s_hat)}, normally ${pct(r.base)}; could be chance).`;
    const others = every ? ` Every team does this (other teams: ${r.f_k} of ${r.f_nx}).` : '';
    return `${lead} ${count}${others} ${warning(r)}`;
  }
  const badge = t => `<span class="trust t${t}" title="${esc(CV.badges[BADGE[t]] || '')}">${BADGE[t]}</span>`;
  function badgeCell(r) {
    const c = coachOf(r);
    if (!c) return badge(r.trust) + recordTag(r);
    const tip = `The coach's verdict (${c.from})${c.note ? `: ${c.note}` : ''}. It replaces the data's badge, which stays next to it.`;
    return `<span class="trust t${VERDICT[c.verdict]} coach${c.verdict === 'Wrong' ? ' wrong' : ''}" title="${esc(tip)}">${c.verdict}</span>` +
      `<span class="cv-by">coach</span><span class="cv-data" title="${esc(`The data's own badge: ${CV.badges[BADGE[r.trust]] || BADGE[r.trust]}`)}">data: ${BADGE[r.trust]}</span>`;
  }
  // a sign that did NOT happen by a time (tree.absences): marked, its words already say what did not happen
  const negTag = r => (D.x[r.x].ng ? '<span class="neg" title="This sign is something that did NOT happen by that time: its absence is the sign">when this does NOT happen</span>' : '');
  function apartRow(r, span) {
    const m = apart(r.level), a = m.get(`${r.x}|${r.y}`) || m.get(`g${D.x[r.x].g}|${r.y}`);
    if (!a) return '';
    const noun = D.levels[r.level].ys[r.y].noun, z = D.x[a.z].w, other = a.x !== r.x ? ` (read on ${D.x[a.x].w})` : '';
    const held = `On matches left out (the second sign picked without each, then checked on it): ${a.hk_hi} of ${a.hn_hi} ` +
      `on the side it said, ${a.hk_lo} of ${a.hn_lo} on the other; the same second sign picked in ${a.same} of ${a.folds}.`;
    return `<tr class="apart"><td></td><td colspan="${span - 1}"><b>What tells them apart${esc(other)}:</b> when also ${esc(z)}: ${esc(noun)} in ` +
      `${a.k1} of ${a.n1}; without it: ${a.k2} of ${a.n2}. <span class="faint">${esc(held)}</span></td></tr>`;
  }
  // how the row's badge held up on matches the search never saw: the record of the signs listed at first for a row
  // the first filters would list, else of every sign with the badge. '' when it held up; "unproven" when too few
  // rounds could be checked, "hint" when it held up by under HELD_WEAK points over a guess: such a row is toned down
  const HELD_WEAK = 0.15;
  const firstListed = r => r.k >= D.min_k && r.px < D.max_px && (D.x[r.x].pre || r.lead >= D.min_lead);
  function record(r) {
    const L = D.levels[r.level], H = (L && L.player != null ? D.held_p : D.held) || {}, name = BADGE[r.trust];
    if (!r.trust || !H.all || String(r.id).startsWith('hyp|')) return null;
    const first = H.shown && firstListed(r), c = ((first ? H.shown : H.all) || {})[name] || {};
    const of = `${name}${H === D.held_p ? ' player' : ''} signs${first ? ' listed at first' : ''}`;
    if (!c.rounds) return { tag: 'unproven', tip: `${of} could not be checked on a new match: too few rounds. Unproven.` };
    const tip = `${of}: ${pct(c.claimed)} on paper, ${pct(c.held)} on a new match (a guess: ${pct(c.base)}).`;
    return { tag: c.held - c.base < HELD_WEAK ? 'hint' : '', tip };
  }
  const recordTag = r => { const c = record(r); return c && c.tag ? `<span class="rec" title="${esc(c.tip)}">${c.tag}</span>` : ''; };
  // the matches left out (heldout.py): the folds that still gave the row a badge without the match, and that match's rounds
  const heldOut = r => (r.ho_n ? ` Found again without the match in ${r.ho_keep} of those ${r.ho_m}; those matches then showed ${r.ho_k} of ${r.ho_n}.`
    : r.ho_m ? ' Without any one of those matches it would not have had a badge.' : '');
  // the row's own count against what to expect of it: the count overstates (it was picked for being high), the more so
  // with few rounds; THIN: from this many points of gap the row says so in colour
  const THIN = 0.15;
  const expectTip = r => `${pct(r.p_yx)} in these ${r.nx} rounds. In new matches expect about ${pct(r.s_hat)}, at least ${pct(r.s_low)}: ` +
    `a sign found by searching looks better than it is, the more so with few rounds.`;
  // the matches a row with a badge leans on: without any one of them the search would not have listed it (heldout.
  // leans_on: the matches whose fold lost the badge); null on a page without per-match outcomes, which has the count
  const leanOn = r => (r.trust > 0 && !String(r.id).startsWith('hyp|') && r.ho_by != null ? byOf(r).filter(e => e[4] < 1).map(e => e[0]) : null);
  const leanCount = r => { const l = leanOn(r); return l ? l.length : r.trust > 0 && !String(r.id).startsWith('hyp|') ? r.ho_m - r.ho_keep : 0; };
  const matchName = m => (D.matches[m] || {}).label || 'one match';
  function leanWords(r) {
    const l = leanOn(r), n = leanCount(r);
    return !n ? '' : n === 1 && l ? `leans on ${matchName(l[0])}` : `leans on ${n} match${n === 1 ? '' : 'es'}`;
  }
  // the stability dots (heldout.by_match): per match with the sign [match, k, n, the other matches' prediction, the
  // fold's badge, outcome], as that match showed it when it was left out; a click plays its rounds. Packed six
  // characters a match (heldout.pack): match, k, n in base 36, the prediction in percent, (badge + 1) * 3 + outcome
  const unpack = s => Array.from({ length: (s || '').length / 6 }, (_, i) => { const c = s.slice(6 * i, 6 * i + 6), b = parseInt(c[5], 36);
    return [parseInt(c[0], 36), parseInt(c[1], 36), parseInt(c[2], 36), +c.slice(3, 5) / 100, Math.floor(b / 3) - 1, b % 3]; });
  const byOf = r => (r.dots || (r.dots = unpack(r.ho_by)));
  const OUTCOME = ['a miss: no more often than normal', 'mixed: more often than normal, not in most', 'a hit: the play in most of them'];
  function dotWords(e, lean) {
    const [m, k, n, p, , o] = e;
    return `${matchName(m)}: the play in ${k} of its ${n} round${n === 1 ? '' : 's'} with the sign (the other matches predicted ${pct(p)}), ` +
      `${OUTCOME[o]}.${lean ? ' Without this match the search would not list the sign.' : ''}`;
  }
  function dots(r) {
    if (!byOf(r).length) return '';
    const lean = new Set(leanOn(r) || []);
    return `<span class="dots">${byOf(r).slice(0, 10).map(e => { const w = esc(`${dotWords(e, lean.has(e[0]))} Click to watch them.`);
      return `<button type="button" class="dot d${e[5]}${lean.has(e[0]) ? ' lean' : ''}" data-dot="${e[0]}" title="${w}" aria-label="${w}"></button>`; }).join('')}</span>`;
  }
  // matches it showed in: the matches where the play then came more often than normal (with the rounds that had
  // the sign); shaky under two thirds. Under it the real new-match check: with each of those matches left out, in how
  // many the search still listed the sign ("found again"), and the match it leans on when only one
  const isHyp = r => String(r.id).startsWith('hyp|');
  const foundAgain = r => (!isHyp(r) && r.trust > 0 && r.ho_m ? `found again in ${r.ho_keep} of ${r.ho_m}` : '');
  function heldCell(r) {
    const shaky = r.ho_m > 0 && r.ho_up / r.ho_m < 2 / 3, again = foundAgain(r), l = leanOn(r), one = l && l.length === 1 ? ` (leans on ${matchName(l[0])})` : '';
    const tip = `The play came more often than normal in ${r.ho_up} of the ${r.ho_m} matches where the sign came up (${r.nx} rounds with the sign).${heldOut(r)}${leanWords(r) ? ` It ${leanWords(r)}.` : ''}`;
    return `<td class="num mt${shaky ? ' shaky' : ''}" title="${esc(tip)}">` +
      `${r.ho_up} of ${matchWord(r.ho_m)} <span class="faint">(${r.nx} rounds)</span>${dots(r)}${again ? `<span class="frag">${esc(again + one)}</span>` : ''}</td>`;
  }
  function ruler(r) {
    const pre = D.x[r.x].pre, w = pre ? 100 : Math.min(r.lead, RULER) / RULER * 100;
    return `<span class="ruler${pre ? ' pre' : ''}" aria-hidden="true"><span style="width:${w.toFixed(1)}%"></span></span>`;
  }
  const warnText = r => (D.x[r.x].pre ? '<span class="pre" title="known before the round starts">pre-round</span>' : `${Math.round(r.lead)} s`);

  // ── a play's section ───────────────────────────────────────────────────────────────────────────────────────────
  function ending(ids) {
    const n = { A: 0, B: 0, none: 0 }, won = ids.filter(i => D.rounds[i].won === true).length;
    ids.forEach(i => { const p = D.rounds[i].plant; n[p === 'A' || p === 'B' ? p : 'none'] += 1; });
    const parts = [];
    if (n.B) parts.push(`a B plant ${n.B === 1 ? 'once' : n.B + ' times'}`);
    if (n.A) parts.push(`an A plant ${n.A}`);
    if (n.none) parts.push(`no plant ${n.none}`);
    const list = parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0];
    return `It ends in ${list}; they win ${won}.`;
  }
  function buys(ids) {
    const n = {};
    ids.forEach(i => { const b = D.rounds[i].buy || 'unknown'; n[b] = (n[b] || 0) + 1; });
    return Object.entries(n).sort((a, b) => b[1] - a[1]).map(([b, k]) => `${k} ${b}`).join(', ');
  }
  // how the play's rounds end, as chips: a plant site (none: no plant), its rounds, won and lost
  function endChips(ids) {
    const c = new Map();
    ids.forEach(i => {
      const rd = D.rounds[i], k = rd.plant === 'A' || rd.plant === 'B' ? rd.plant : 'none', e = c.get(k) || c.set(k, { n: 0, w: 0, l: 0 }).get(k);
      e.n += 1; e.w += rd.won === true; e.l += rd.won === false;
    });
    return [...c].sort((a, b) => b[1].n - a[1].n).map(([k, e]) => `<span class="ec" title="${k === 'none' ? 'no plant' : `planted ${k}`}: ` +
      `${e.n} rounds, ${e.w} won, ${e.l} lost"><b>${k}</b><span class="num">${e.n}</span><span class="wl num"><i class="w">${e.w}W</i><i class="l">${e.l}L</i></span></span>`).join('');
  }
  const chip = (word, n, tip) => (n ? `<span class="ec x" title="${esc(tip)}"><b>${word}</b><span class="num">${n}</span></span>` : '');
  // a plan's header; its eco rounds (a `_eco` level) are a part of it, so they count out of the plan's rounds, never
  // out of every round (a coach would add the two)
  function header(name, y, rows, late) {
    const L = D.levels[name], ids = L.y.map((v, i) => (v === y ? i : -1)).filter(i => i >= 0), N = L.n || D.rounds.length;
    const fast = ids.filter(i => D.rounds[i].fast).length, eco = ids.filter(i => D.rounds[i].eco).length;
    const part = name.endsWith('_eco') && D.levels[name.slice(0, -4)] ? D.levels[name.slice(0, -4)].ys[y].size : 0;
    const of = part || N, title = part ? `Of these ${part} rounds, ${ids.length} on an eco` : cap(L.ys[y].noun);
    const extra = name.endsWith('_eco') ? '' : chip('fast', D.side === 'T' ? fast : 0, `set up fast (set within ${D.fast_sec} s of the start)`) +
      chip('pistols', eco, 'only pistols shown');
    return `<header class="ph"><div class="ph-n" title="${part ? `${ids.length} of this plan's ${part} rounds were on an eco` : `Happens in ${ids.length} of ${N} rounds`}"><b class="num">${ids.length}</b><span class="num">of ${of}</span><span class="num pc">${pct(ids.length / of)}</span></div>` +
      `<div class="ph-main"><div class="hl"><h3>${esc(title)}</h3><span data-cm="play|${name}|${y}"></span></div>${part ? `<p class="faint ph-sub">${esc(cap(L.ys[y].noun))}: part of the plan above, not extra rounds</p>` : ''}</div></header>` +
      `<div class="ph-body">${miniMap(ids)}<div class="ph-facts"><div class="chips" title="${esc(`${ending(ids)} Their buys: ${buys(ids)}.`)}">${endChips(ids)}${extra}` +
      `<span class="ph-buys faint">${esc(buys(ids))}</span></div>${rows ? lane(rows, late || []) : ''}</div></div>`;
  }
  // where they stand at the setup moment, over the play's rounds: a disc per area, its size and number the average
  // players there (areas under MAP_MIN of a player are left out); the whole map, so two plays compare at a glance
  const MAP_MIN = 0.25;
  function miniMap(ids) {
    const sets = ids.map(i => D.rounds[i].su).filter(Boolean);
    if (!D.areas || !D.areas.length || !sets.length) return '';
    const mean = D.areas.map((a, j) => sets.reduce((n, su) => n + su[j], 0) / sets.length);
    const held = D.areas.map((a, j) => sets.filter(su => su[j] > 0).length);
    const xs = D.areas.map(a => a.px[0]), ys = D.areas.map(a => a.px[1]), pad = 0.09 * D.rpx;
    const side = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)) + 2 * pad;
    const x0 = (Math.max(...xs) + Math.min(...xs) - side) / 2, y0 = (Math.max(...ys) + Math.min(...ys) - side) / 2;
    const u = side / 760, show = v => (Math.abs(v - Math.round(v)) < 0.05 ? String(Math.round(v)) : v.toFixed(1));
    const dots = D.areas.map((a, j) => [a, mean[j], held[j]]).filter(([, m]) => m >= MAP_MIN).sort((p, q) => q[1] - p[1]).map(([a, m, h]) =>
      `<g><title>${esc(`${a.name}: ${show(m)} players on average, someone there in ${h} of ${sets.length} rounds`)}</title>` +
      `<circle cx="${a.px[0]}" cy="${a.px[1]}" r="${((26 + 22 * Math.sqrt(m)) * u).toFixed(1)}"></circle>` +
      `<text x="${a.px[0]}" y="${a.px[1]}" dy="0.36em" font-size="${(m >= 1 ? 58 : 44) * u}">${show(m)}</text></g>`).join('');
    const words = D.areas.map((a, j) => [a.name, mean[j]]).filter(([, m]) => m >= 0.5).sort((p, q) => q[1] - p[1]).slice(0, 3).map(([n, m]) => `${show(m)} ${n}`).join(', ');
    return `<figure class="pmap" title="Average players per area at the moment ${esc(D.moment.word)}, over its ${sets.length} rounds">` +
      `<svg viewBox="${x0.toFixed(0)} ${y0.toFixed(0)} ${side.toFixed(0)} ${side.toFixed(0)}" role="img" aria-label="${esc(`Where they stand: ${words}`)}"><use href="#radar"></use>${dots}</svg><figcaption>${esc(words)}</figcaption></figure>`;
  }
  const th = ([k, n, t]) => `<th data-sort="${k}" title="${esc(t)}" scope="col" class="${k === sortKey ? 'on' : ''}">${n}</th>`;
  // a table whose rows were never compared with the other teams (a player's level: other teams, other players) has no
  // Other teams columns; `field` is set by each table before its rows are drawn
  let field = true;
  const head = () => (field ? `<thead><tr class="grp"><th colspan="${COLS.length}"></th><th colspan="${FCOLS.length}" scope="colgroup" class="fg">Other teams</th><th></th></tr>` : '<thead>') +
    `<tr>${COLS.map(th).join('')}${field ? FCOLS.map(th).join('') : ''}<th scope="col" class="cmh">Comment</th></tr></thead>`;
  const fcells = r => (!field ? '' : r.f_label == null ? `<td class="fc faint" colspan="${FCOLS.length}">not compared</td>` : `<td class="num fc">${pct(r.f_px)}</td><td class="num fc">${r.f_nx ? `${r.f_k} of ${r.f_nx} <span class="faint">(${pct(r.f_pyx)})</span>` : '<span class="faint">never</span>'}</td>` +
    `<td class="fc"><span class="fl f${r.f_label}" title="${esc(r.f_q == null ? 'not checked: only the rows listed at first are' : CV.rule)}">${FLABEL[r.f_label]}</span></td>`);
  // the Y tree, the mirror of the signs': under a family its exact setups, under an exact setup its variants. A
  // narrower play is named under the play only when a sign predicts it clearly better: X -> it at least `min_pyx` with
  // `min_k` rounds, its badge passing the filters, and the sign's score for it above its score for the broader play;
  // the best sign per narrower play and sign (of a sign's times, the best), at most NARROW of them
  const CHILD = { coarse: 'fine', fine: 'variant' }, NARROW = 5;
  function narrowerPlays(name, y) {
    const c = CHILD[name], L = c && D.levels[c];
    if (!L) return [];
    const kids = L.ys.map((v, i) => i).filter(i => L.ys[i].parent === y), best = new Map();
    rowsOf(name).rows.filter(o => o.y === y).forEach(o => kids.forEach(i => {
      const cr = rowsOf(c).by.get(`${c}|${o.x}|${i}`), key = `${i}|${D.x[o.x].g}`;
      if (cr && cr.k >= D.min_k && cr.p_yx >= Math.max(D.min_pyx, num(minPyx, 0) / 100) - 1e-9 && cr.score > o.score &&
          badges.has(cr.trust) && (D.x[o.x].pre || cr.lead >= num(minWarn, 0)) && (!best.has(key) || rank(cr) > rank(best.get(key)[1]))) best.set(key, [o, cr]);
    }));
    return [...best.values()].sort((a, b) => rank(b[1]) - rank(a[1])).slice(0, NARROW);
  }
  const narrowerBox = list => (list.length ? `<div class="ych"><h4>Narrower setups a sign singles out</h4><ul>${list.map(([o, cr]) =>
    `<li>${badge(cr.trust)} When ${esc(D.x[o.x].w)}, it's specifically ${esc(D.levels[cr.level].ys[cr.y].noun)} in ${cr.k} of ${cr.nx} rounds ` +
    `(${pct(cr.p_yx)}, normally ${pct(cr.base)}; a better sign for it than for the broader plan${proven(cr) ? '' : ', not proven'}).</li>`).join('')}</ul></div>` : '');
  function row(r) {
    const on = open === r.id;
    return `<tr class="fr t${r.trust}${on ? ' on' : ''}${r.parent >= 0 ? ' narrow' : ''}" data-id="${r.id}" tabindex="0" aria-expanded="${on}">` +
      `<td class="bd">${badgeCell(r)}</td><td class="xw">${negTag(r)}${esc(cap(D.x[r.x].w))}</td>` +
      `<td class="num hero" title="${esc(expectTip(r))}"><b>${r.k} of ${r.nx}</b><span class="exp${r.p_yx - r.s_hat >= THIN || (record(r) || {}).tag ? ' thin' : ''}">expect ${pct(r.s_hat)}</span></td><td class="num base">${pct(r.base)}</td>` +
      `<td class="num yx">${r.k} of ${r.ny} <span class="faint">(${pct(r.p_xy)})</span></td>${heldCell(r)}` +
      `<td class="num wt">${warnText(r)}${ruler(r)}</td>${fcells(r)}<td class="cmc"><span data-cm="${r.id}"></span></td></tr>` +
      apartRow(r, COLS.length + (field ? FCOLS.length : 0) + 1) +
      (on ? `<tr class="det"><td colspan="${COLS.length + (field ? FCOLS.length : 0) + 1}">${detail(r)}</td></tr>` : '');
  }
  function table(rows, key) {
    const all = more.has(key), list = all ? rows : rows.slice(0, D.card_max), rest = rows.length - list.length;
    const tail = rows.length > D.card_max ? `<button type="button" class="lr more" data-more="${key}">${all ? 'Fewer signs' : `More signs (${rest})`}</button>` : '';
    field = rows.some(r => r.f_label != null);
    return `<div class="tablewrap"><table class="finds">${head()}<tbody>${list.map(row).join('')}</tbody></table></div>${tail}`;
  }
  function section(name, y, cls) {
    const mine = rowsOf(name).rows.filter(r => r.y === y);
    const rows = order(bestOfTimes(mine.filter(r => qualifies(r))));
    const got = new Set(rows.map(r => D.x[r.x].g));
    const late = num(minWarn, 0) > 0 ? bestOfTimes(mine.filter(r => !got.has(D.x[r.x].g) && qualifies(r, { warn: true }))) : [];
    const all = more.has(`${name}|${y}`), top = (all ? rows : rows.slice(0, D.card_max));
    const foot = late.length ? lateLine(late, rows.length) : rows.length ? '' : emptyLine(hidden(name, y, mine), name);
    return { n: top.length,
      html: `<section class="play ${cls}${rows.length ? '' : ' none'}">${header(name, y, top, late)}${rows.length ? table(rows, `${name}|${y}`) : ''}${foot}${narrowerBox(narrowerPlays(name, y))}</section>` };
  }
  // the signs only the warning filter hides: how many, how late, and the click that lists them
  function lateLine(late, some) {
    const w = num(minWarn, 0), strong = late.filter(r => r.trust === 2).length, to = Math.floor(Math.min(...late.map(r => r.lead)));
    return `<p class="empty">${some ? `${plural(late.length, 'more sign')} ${late.length === 1 ? 'warns' : 'warn'} under ${w} s` : `No sign gives ${w} s of warning: ${plural(late.length, 'sign')} ${late.length === 1 ? 'comes' : 'come'} later`} ` +
      `(${strong ? `${strong} Strong, ` : ''}at most ${Math.round(Math.max(...late.map(r => r.lead)))} s before ${D.moment.word}). ` +
      `<button type="button" class="lr" data-setwarn="${to}">Lower the warning to ${to} s</button></p>`;
  }
  // a play with no row and none hidden by the warning: the filter that hides its signs (the badge, then the counts)
  // and how many signs lifting it alone would list
  function hidden(name, y, mine) {
    const L = D.levels[name], size = L.ys[y].size, need = num(minRounds, 0);
    if (size < need) return { kind: 'small', size, need };
    for (const kind of ['badge', 'count']) {
      const got = bestOfTimes(mine.filter(r => qualifies(r, { [kind]: true })));
      if (got.length) return { kind, n: got.length };
    }
    return { kind: 'none' };
  }
  const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
  function emptyLine(h, name) {
    const knew = /knew/i.test((D.levels[name] || {}).label || '');       // a list of what the side itself knew
    const who = D.side === 'T' ? 'the CTs' : 'the Ts', own = D.side === 'T' ? 'the Ts' : 'the CTs';
    const say = h.kind === 'small' ? `Played ${h.size === 1 ? 'once' : `${h.size} times`}: too few rounds for a sign (a sign needs ${h.need} rounds with the play).`
      : h.kind === 'badge' ? `Only weak hints (${h.n}): nothing ${who} see or hear reliably gives this play away. <button type="button" class="lr" data-weak>Show Weak</button>`
      : h.kind === 'count' ? `${plural(h.n, 'sign')} under the Min rounds or Min sign to play filters (More filters).`
      : knew ? `Nothing ${own} knew before ${D.moment.word} sets it apart.`
      : `Nothing ${who} can see or hear before ${D.moment.word} sets this play apart from the others.`;
    return `<p class="empty">${say}</p>`;
  }
  // when the play's signs come: a tick per sign on a lane from a minute before the moment to it, the signs known
  // before the round in a box on its left; a tick opens its row
  function lane(rows, late) {
    if (!rows.length && !late.length) return '';
    const dim = late.map(r => `<i class="tk late t${r.trust}" style="right:${(Math.min(r.lead, RULER) / RULER * 100).toFixed(1)}%" title="${esc(`Hidden by the warning filter: ${cap(D.x[r.x].w)} (${Math.round(r.lead)} s)`)}"></i>`).join('');
    const tick = r => {
      const at = D.x[r.x].pre ? '' : `right:${(Math.min(r.lead, RULER) / RULER * 100).toFixed(1)}%`;
      return `<button type="button" class="tk t${r.trust}" data-tick="${r.id}" style="${at}" title="${esc(`${BADGE[r.trust]}: ${cap(D.x[r.x].w)} (${warnText(r).replace(/<[^>]+>/g, '')})`)}" aria-label="${esc(cap(D.x[r.x].w))}"></button>`;
    };
    const pre = rows.filter(r => D.x[r.x].pre), live = rows.filter(r => !D.x[r.x].pre);
    return `<div class="lane" aria-label="When the signs come"><span class="ln-pre" title="known before the round">${pre.map(tick).join('')}</span>` +
      `<span class="ln-live">${dim}${live.map(tick).join('')}<i class="ln-l">${RULER} s</i><i class="ln-r">${esc(D.moment.word)}</i></span></div>`;
  }
  function drawPlays() {
    if (PL && PL.owns(level)) { const out = PL.plays(); plays.innerHTML = out.html; shown.textContent = `${out.n} sign${out.n === 1 ? '' : 's'} shown`; return; }
    const L = D.levels[level], eco = D.levels[`${level}_eco`];
    const ys = L.ys.map((y, i) => i).filter(i => L.ys[i].size).sort((a, b) => L.ys[b].size - L.ys[a].size);
    let n = 0;
    plays.innerHTML = ys.map(y => {
      const main = section(level, y, `side-${D.side}`);
      const split = eco && eco.ys[y] && eco.ys[y].size >= D.split_min ? section(`${level}_eco`, y, 'eco') : null;
      n += main.n + (split ? split.n : 0);
      return main.html + (split ? split.html : '');
    }).join('');
    shown.textContent = `${n} sign${n === 1 ? '' : 's'} shown`;
  }
  // the filters behind "More filters" that are not at their first value, counted on its button
  function moreCount() {
    const n = (+minRounds.value !== D.min_k) + (+minPyx.value !== Math.round(D.min_pyx * 100)) + (kind.value !== '') + common.checked +
      (fieldSel && fieldSel.value !== '' ? 1 : 0) + ($('cm-only') && $('cm-only').checked ? 1 : 0);
    $('more-n').textContent = n ? String(n) : '';
  }
  // the coach's ideas: each tested on its own, in the same table, whatever the level, under the tested signs; a few
  // rounds (often one a match) prove nothing, and the line over the table says so
  function hypLine(h) {
    const one = h.matches === h.nx ? ' (one per match)' : `, in ${matchWord(h.matches)}`;
    return `<p class="dim">${esc(`${cap(h.words)}: ${h.k} of ${h.nx} rounds${one}. ` +
      (h.nx < 10 || h.k === h.nx ? `Too few to count on: expect about ${pct(h.s_hat != null ? h.s_hat : h.p_yx)} at best.` : 'Not yet checked on a new match.'))}</p>`;
  }
  function drawHyps() {
    const box = $('hyps');
    box.hidden = !hyps.length;
    if (!hyps.length) return;
    const found = hyps.filter(h => h.found), missing = hyps.filter(h => !h.found);
    box.innerHTML = `<h2>Ideas to check on new demos <span class="tip faint" tabindex="0" title="${esc(D.hyp_note)}">each judged alone</span></h2>` +
      found.map(hypLine).join('') +
      (found.length ? `<div class="tablewrap"><table class="finds">${(field = found.some(r => r.f_label != null), head())}<tbody>${order(found.slice()).map(row).join('')}</tbody></table></div>` : '') +
      missing.map(h => `<p class="faint">When ${esc(h.words)}: too few rounds to test.</p>`).join('');
  }

  // ── a sign opened: its sentence, the score's breakdown, its tree, its rounds ───────────────────────────────────
  // a timed-event level (events_y.py: a T rotation) carries per Y per round its cut; a sign counts strictly before it
  const counts = (r, i, o) => { const c = D.levels[r.level].cuts; return !!o && (!c || o[0] < c[r.y][i]); };
  function lists(r) {
    const occ = new Map(D.x[r.x].occ.map(([i, t, ev, hl]) => [i, [t, ev, hl]])), y = D.levels[r.level].y;
    const both = [], xOnly = [], yOnly = [];
    D.rounds.forEach((_, i) => {
      if (y[i] === -2) return;      // a player's level: a round he did not play
      const hx = counts(r, i, occ.get(i)), hy = y[i] === r.y;
      if (hx && hy) both.push(i); else if (hx) xOnly.push(i); else if (hy) yOnly.push(i);
    });
    return { occ, parts: [['With the sign: the play', both], ['With the sign: another play', xOnly], ['The play without the sign', yOnly]] };
  }
  const roundEnd = rd => `${rd.plant ? `planted ${rd.plant}` : 'no plant'}${rd.won === true ? ', won' : rd.won === false ? ', lost' : ''}`;
  const when = t => CV.moment(t);
  const labelOf = new Map(D.rounds.map(rd => [rd.key, rd.label]));
  const evidence = ev => Object.entries(ev || {}).filter(([, v]) => v != null && v !== '' && !(Array.isArray(v) && !v.length))
    .map(([k, v]) => `${k.replace(/_/g, ' ')}: ${Array.isArray(v) ? v.join(', ') : typeof v === 'number' ? +v.toFixed(2) : labelOf.get(v) || v}`).join('; ');
  const short = r => `${r.k} of ${r.nx} (${pct(r.p_yx)}), normally ${pct(r.base)}`;
  function treeOf(r) {
    if (r.id.startsWith('hyp|')) return '';
    const up = [];
    for (let p = r.pid && find(r.pid); p; p = p.pid && find(p.pid)) up.unshift(p);
    const kids = order((rowsOf(r.level).kids.get(r.id) || []).slice());
    if (!up.length && !kids.length) return '';
    const item = (x, cls, label) => `<li class="${cls}">${label ? `<span class="faint">${label}</span> ` : ''}${badge(x.trust)} ` +
      `${esc(cap(D.x[x.x].w))} <span class="num faint">${short(x)}</span></li>`;
    return `<h4>From the general to the specific</h4><ul class="tree">${up.map((p, i) => item(p, `anc d${i}`, 'More general:')).join('')}` +
      `<li class="self d${up.length}">${esc(cap(D.x[r.x].w))} <span class="num faint">${short(r)}</span></li>` +
      kids.map(k => item(k, `kid d${up.length + 1}${beatsParent(k, r, D.tree_gain, D.min_k) ? '' : ' faded'}`, 'Narrower:')).join('') + '</ul>';
  }
  function luck(r) {
    const how = r.id.startsWith('hyp|') ? 'tested on its own (a coach\'s idea)' : r.order_null
      ? 'against their rounds reshuffled within each half' : 'against the plays dealt at random within each match, allowing for how many signs were tried';
    const odds = r.q < 0.01 ? 'under 1 in 100' : `about ${Math.max(1, Math.round(r.q * 100))} in 100`;
    return `Could be chance: ${odds} (${how}); ${r.chance_pred.toFixed(1)} sign${r.chance_pred === 1 ? '' : 's'} this good turn up by chance alone. ` +
      `The sign is there in ${pct(r.px)} of their rounds.`;
  }
  // what a coach takes from the row, before any statistics: the rate to expect, the normal rate, the matches, and how
  // signs with its badge did on matches the search never saw
  function facts(r) {
    const rec = record(r), lean = leanCount(r), one = lean === 1 && leanOn(r);
    const fact = (k, v, sub, bad) => `<div${bad ? ' class="bad"' : ''}><dt>${k}</dt><dd><b class="num">${v}</b>${sub ? ` <span>${esc(sub)}</span>` : ''}</dd></div>`;
    return `<dl class="facts">${fact('Expect in new matches', `about ${pct(r.s_hat)}`, `at least ${pct(r.s_low)}; its own ${r.k} of ${r.nx} is ${pct(r.p_yx)}`)}` +
      fact('Normally', pct(r.base), `${r.s_pts >= 0 ? '+' : ''}${Math.round(r.s_pts * 100)} points with the sign`) +
      fact('Matches it showed in', `${r.ho_up} of ${matchWord(r.ho_m)}`, `${r.nx} rounds with the sign; ` + (one ? `without ${matchName(one[0])} the search would not list it` : lean ? `without any one of ${lean} of them the search would not list it` : 'the play came more often than normal'), lean > 0 || (r.ho_m > 0 && r.ho_up / r.ho_m < 2 / 3)) +
      (foundAgain(r) ? fact('Checked on a new match', foundAgain(r), 'each of those matches left out in turn, the search run on the others', r.ho_keep < r.ho_m) : '') +
      (rec ? fact('Its badge on a new match', rec.tag || 'holds', rec.tip, !!rec.tag) : '') + '</dl>';
  }
  function detail(r) {
    const { occ, parts } = lists(r), L = D.levels[r.level];
    const block = ([title, ids], n) => `<h4>${esc(title)} <span class="num faint">${ids.length}</span></h4>` + (ids.length ?
      `<table class="rounds"><tbody>${ids.map((i, j) => {
        const o = counts(r, i, occ.get(i)) ? occ.get(i) : null, rd = D.rounds[i], y = L.y[i];
        return `<tr><td>${esc(rd.label)}</td><td class="num">${esc(o ? when(o[0]) : 'no sign')}</td>` +
          `<td>${esc(y >= 0 ? L.ys[y].noun : 'another play')}</td><td class="faint">${esc(rd.buy)}</td><td class="dim">${esc(roundEnd(rd))}</td>` +
          `<td class="faint ev">${esc(o ? evidence(o[1]) : '')}</td><td class="bt"><button type="button" class="lr" data-list="${n}" data-j="${j}">Play</button></td></tr>`;
      }).join('')}</tbody></table>` : '<p class="faint">none</p>');
    return `<div class="fold"><p class="full">${esc(sentence(r))}</p>${facts(r)}<p class="faint">${esc(luck(r))}</p>` +
      `${treeOf(r)}${fieldPart(r)}${parts.map(block).join('')}</div>`;
  }

  function draw() {
    const pl = !!(PL && PL.owns(level));      // the Players level has its own record on unseen matches
    document.querySelectorAll('.heldstrip').forEach(el => { el.hidden = (el.dataset.held === 'players') !== pl; });
    drawHyps();
    drawPlays();
    moreCount();
    if (window.INDICATOR_COMMENTS) window.INDICATOR_COMMENTS.paint();
  }
  // what a comment records of a row (indicators_comments.js): the play, the sign and the numbers shown
  function info(id) {
    if (id.startsWith('play|')) {
      const [, name, y] = id.split('|'), L = D.levels[name], p = L && L.ys[+y];
      return p ? { kind: 'play', side: D.side, level: name, level_label: L.label, play: p.noun, play_raw: p.name, sign: null, sentence: '', numbers: {} } : null;
    }
    const r = find(id);
    if (!r) return null;
    const L = D.levels[r.level], p = L.ys[r.y];
    return { kind: id.startsWith('hyp|') ? 'hypothesis' : 'sign', side: D.side, level: r.level, level_label: L.label, play: p.noun,
      play_raw: p.name, sign: D.x[r.x].k, sentence: sentence(r), numbers: { k: r.k, n_X: r.nx, n_Y: r.ny, p0: +r.base.toFixed(4),
        matches: r.matches, showed_in: [r.ho_up, r.ho_m], found_again: [r.ho_keep, r.ho_m], held_out: [r.ho_k, r.ho_n], expect: r.s_hat, warning: D.x[r.x].pre ? 'before the round' : Math.round(r.lead), score: Math.round(r.score * 100), badge: BADGE[r.trust],
        field: { n: r.f_n, n_X: r.f_nx, k: r.f_k, n_Y: r.f_ny, p_X: r.f_px, p_Y: r.f_py, p_Y_given_X: r.f_pyx,
          p_X_given_Y: r.f_pxy, q: r.f_q, verdict: FLABEL[r.f_label] } } };
  }

  // ── against the other teams: the numbers and up to `field_examples` of their rounds with the sign ────────────
  function fieldList(r) {
    // each other team's occurrence as the team's: [time, evidence, highlight items] (older results: time alone)
    const occ = new Map((D.x[r.x].fo || []).map(([i, t, ev, hl]) => [i, [t, ev, hl]])), fy = D.field.y[r.level] || [];
    const ids = [...occ.keys()].sort((a, b) => (fy[b] === r.y) - (fy[a] === r.y) || a - b).slice(0, D.field.examples);
    return { occ, ids };
  }
  function fieldPart(r) {
    if (!D.field.rounds.length || r.f_label == null) return '';
    const L = D.levels[r.level], { occ, ids } = fieldList(r), fy = D.field.y[r.level] || [];
    const share = (k, n) => (n ? `${k} of ${n} (${pct(k / n)})` : 'none');
    const nums = `In the other teams' ${r.f_n} rounds on this side the sign shows in ${share(r.f_nx, r.f_n)}; ` +
      `${share(r.f_k, r.f_nx)} of those were ${L.ys[r.y].noun} (${D.team}: ${share(r.k, r.nx)}). They play it in ` +
      `${pct(r.f_py)} of their rounds (${D.team}: ${pct(r.base)}); it showed the sign in ${share(r.f_k, r.f_ny)}. ` +
      `Verdict: ${FLABEL[r.f_label]}${r.f_q == null ? ' (not checked: only the rows listed at first are)' : ''}. ` +
      `A hint only: the rows were picked on ${D.team}'s own numbers, so the gap looks bigger than it is.`;
    const list = ids.length ? `<table class="rounds"><tbody>${ids.map((i, j) => {
      const rd = D.field.rounds[i], y = fy[i];
      return `<tr><td>${esc(rd.label)}</td><td class="num">${esc(when(occ.get(i)[0]))}</td><td>${esc(y >= 0 ? L.ys[y].noun : 'none of their plays')}</td>` +
        `<td class="faint">${esc(rd.buy)}</td><td class="dim">${esc(roundEnd(rd))}</td><td class="bt"><button type="button" class="lr" data-flist="${j}">Play</button></td></tr>`;
    }).join('')}</tbody></table>` : '<p class="faint">The other teams never show it.</p>';
    return `<h4>Against the other teams</h4><p class="dim">${esc(nums)}</p>${list}`;
  }
  function reviewField(r, j) {
    if (!window.REVIEW) { note.textContent = 'This page carries no round tracks.'; return; }
    const { occ, ids } = fieldList(r);
    // their rounds marked and ringed as the team's are: the sign's moment, who perceived it, who gave it away, what it points at
    const rows = ids.map(i => { const rd = D.field.rounds[i], [t, ev, hl] = occ.get(i), at = t >= 0;
      return { key: rd.key, label: rd.label, st: rd.st, buy: rd.buy, end: rd.plant || 'none', won: rd.won, x: at ? t : null, ...people(ev),
        hl: at ? hl || [] : [], span: rd.sp, op: rd.op }; });
    window.REVIEW.open({ sign: cap(D.x[r.x].w), sentence: `The other teams: ${sentence(r)}`, tab: 0, j,
      ctx: Object.assign(info(r.id), { field: true }),
      lists: [{ name: 'Other teams with the sign', rows }] });
  }

  // ── the round reviewer (review.js): one round at a time, the sign marked and its people ringed ─────────────────
  const TABS = ['Sign and play', 'Sign, other play', 'Play without the sign'];
  const names = v => (Array.isArray(v) ? v : [v]).filter(x => typeof x === 'string');
  // who perceived the sign (the CTs who heard or saw it) and who gave it away, from its evidence
  const people = ev => ({ obs: ['heard_by', 'seen_by'].flatMap(k => names(ev && ev[k])),
    subj: ['player', 'players', 'thrower', 'attacker', 'victim', 'killer'].flatMap(k => names(ev && ev[k])) });
  // a round-history sign's earlier rounds (the last one, the one before, ...: `back` of them, along `prev`), each with
  // a one-line summary; a round of the other half is not on the page
  const byKey = new Map(D.rounds.map((rd, i) => [rd.key, i]));
  const playOf = i => { const L = D.levels.fine || D.levels[level], y = L && L.y[i]; return y >= 0 ? L.ys[y].noun : 'no type'; };
  function summary(i) {
    const rd = D.rounds[i];
    return `${rd.won === true ? 'won' : rd.won === false ? 'lost' : 'result unknown'}${rd.how ? ` by ${rd.how}` : ''}, ` +
      `kills ${rd.kf != null ? rd.kf : '?'} for ${rd.ka != null ? rd.ka : '?'} against, buys ${rd.buy || '?'} v ${rd.ob || '?'}, ` +
      `${playOf(i)}, ${rd.plant ? `planted ${rd.plant}` : 'no plant'}`;
  }
  function causes(i, back) {
    const out = [];
    for (let k = D.rounds[i].prev, n = 0; k && n < back; n++) {
      const j = byKey.get(k), when = n === 0 ? 'Last round' : n === 1 ? 'Two rounds ago' : 'Three rounds ago';
      if (j == null) { out.push({ key: k, label: `${when}: ${k}`, summary: 'not on this page' }); break; }
      const rd = D.rounds[j];
      out.push({ key: rd.key, label: `${when}: ${rd.label}`, summary: summary(j), st: rd.st, buy: rd.buy, end: rd.plant || 'none', won: rd.won });
      k = rd.prev;
    }
    return out;
  }
  // `only`: the rounds to list (a match's, from its stability dot), `said`: the line over the reviewer then
  function review(r, n, j, paused, only, said) {
    if (!window.REVIEW) { note.textContent = 'This page carries no round tracks.'; return; }
    const { occ, parts } = lists(r), sign = D.x[r.x];
    const item = i => {
      const rd = D.rounds[i], o = occ.get(i);
      return { key: rd.key, label: rd.label, st: rd.st, buy: rd.buy, end: rd.plant || 'none', won: rd.won, span: rd.sp, op: rd.op,
        x: counts(r, i, o) && o[0] >= 0 ? o[0] : null, ...people(o && o[1]), causes: sign.back ? causes(i, sign.back) : [],
        hl: counts(r, i, o) && o[0] >= 0 ? o[2] || [] : [],      // what the sign points at (highlight.js draws it)
        board: sign.f === 'before' ? rd.board : null };
    };
    window.REVIEW.open({ sign: cap(D.x[r.x].w), sentence: said || sentence(r), tab: n, j, paused, ctx: info(r.id),
      lists: parts.map(([, ids], k) => ({ name: TABS[k], rows: (only ? ids.filter(only) : ids).map(item) })) });
  }
  // a stability dot: the rounds of that match, the sign's rounds first (those with the play, else the others)
  function reviewMatch(r, m) {
    const e = byOf(r).find(x => x[0] === m), key = (D.matches[m] || {}).key;
    if (!e || !key) return;
    const mine = i => D.rounds[i].key.slice(0, D.rounds[i].key.lastIndexOf(':')) === key;
    review(r, e[1] ? 0 : 1, 0, false, mine, dotWords(e, (leanOn(r) || []).includes(m)));
    const rv = $('rv');
    if (rv && innerWidth <= 900) rv.scrollIntoView({ block: 'nearest' });
  }
  function toggle(id) {
    open = open === id ? '' : id;
    draw();
    const back = document.querySelector(`tr.fr[data-id="${CSS.escape(id)}"]`);   // the keyboard stays on the row
    if (back && document.activeElement === document.body) back.focus({ preventScroll: true });
    if (open) {
      const r = find(open);
      if (r && lists(r).parts[0][1].length) review(r, 0, 0, true);
    }
  }

  // ── events ─────────────────────────────────────────────────────────────────────────────────────────────────────
  function click(e) {
    const dt = e.target.closest('button[data-dot]');
    if (dt) { reviewMatch(find(dt.closest('tr.fr').dataset.id), +dt.dataset.dot); return; }
    const tk = e.target.closest('button[data-tick]');
    if (tk) { toggle(tk.dataset.tick); const tr = document.querySelector(`tr.fr[data-id="${CSS.escape(tk.dataset.tick)}"]`); if (tr) { tr.focus({ preventScroll: true }); tr.scrollIntoView({ block: 'nearest' }); } return; }
    const fb = e.target.closest('button.lr[data-flist]');
    if (fb) { reviewField(find(open), +fb.dataset.flist); return; }
    const btn = e.target.closest('button.lr[data-list]'), m = e.target.closest('[data-more]'), th = e.target.closest('th[data-sort]');
    if (btn) { review(find(open), +btn.dataset.list, +btn.dataset.j); const rv = $('rv'); if (rv && innerWidth <= 900) rv.scrollIntoView({ block: 'nearest' }); return; }
    if (m) { const k = m.dataset.more; more.has(k) ? more.delete(k) : more.add(k); draw(); return; }
    if (th) {
      dir = sortKey === th.dataset.sort ? -dir : (['x', 'base'].includes(th.dataset.sort) ? 1 : -1);
      sortKey = th.dataset.sort;
      draw();
      return;
    }
    const tr = e.target.closest('tr.fr');
    if (tr) toggle(tr.dataset.id);
  }
  document.addEventListener('click', e => {
    const sw = e.target.closest('[data-setwarn]'), wk = e.target.closest('[data-weak]'), mf = $('moref');
    if (sw) { minWarn.value = sw.dataset.setwarn; draw(); }
    if (wk) window.INDICATOR_PAGE.badge(0, true);
    if (mf && mf.open && !e.target.closest('#moref')) mf.open = false;     // a click elsewhere closes the popover
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && $('moref')) $('moref').open = false; });
  [plays, $('hyps')].forEach(el => {
    el.addEventListener('click', click);
    el.addEventListener('keydown', e => {
      const tr = e.target.closest('tr.fr');
      if (tr && !e.target.closest('button') && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); toggle(tr.dataset.id); }
      // up and down (or k and j) walk the rows of every play
      const step = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 }[e.key];
      if (tr && step) {
        const all = [...document.querySelectorAll('tr.fr')], next = all[all.indexOf(tr) + step];
        if (next) { e.preventDefault(); next.focus(); next.scrollIntoView({ block: 'nearest' }); }
      }
    });
  });
  document.querySelectorAll('[data-level]').forEach(b => b.addEventListener('click', () => {
    level = b.dataset.level; open = '';
    document.querySelectorAll('[data-level]').forEach(x => x.classList.toggle('on', x === b));
    draw();
  }));
  document.querySelectorAll('[data-badge]').forEach(c => c.addEventListener('change', () => {
    c.checked ? badges.add(+c.dataset.badge) : badges.delete(+c.dataset.badge);
    draw();
  }));
  [kind, query, minRounds, minWarn, minPyx, common, fieldSel].filter(Boolean).forEach(el => el.addEventListener('input', draw));

  // the guide's example and the round the page opens on: the best sign of the biggest plan of the default level (a
  // sign on a small plan, however strong, is not the page's first word); without one the line goes
  const L0 = D.levels[level], big = L0 ? L0.ys.map((v, i) => i).filter(i => L0.ys[i].size).sort((a, b) => L0.ys[b].size - L0.ys[a].size)[0] : -1;
  const cands = bestOfTimes(rowsOf(level).rows.filter(r => qualifies(r))).sort((a, b) => rank(b) - rank(a));
  const best = cands.find(r => proven(r) && r.y === big) || cands.find(proven);
  const bigIds = big >= 0 ? L0.y.map((v, i) => (v === big ? i : -1)).filter(i => i >= 0) : [];
  const bigLine = big >= 0 ? `${cap(L0.ys[big].noun)}: ${bigIds.length} of ${D.rounds.length} rounds, their most played. No sign for it is proven yet.` : '';
  if (best) $('example').textContent = sentence(best); else if (bigLine) $('example').textContent = bigLine; else $('example').remove();
  // a CT round whose setup reads a transit area (walked through, not held) is one the setup name gets wrong: the page
  // never opens on one
  const transit = D.side === 'CT' && D.ct_holds ? (D.areas || []).map((a, j) => (D.ct_holds.transit.includes(a.name) ? j : -1)).filter(j => j >= 0) : [];
  const clean = i => !transit.length || !D.rounds[i].su || transit.every(j => !D.rounds[i].su[j]);
  window.INDICATOR_PAGE = { level: k => document.querySelector(`[data-level="${k}"]`).click(),
    badge: (t, v) => { const c = document.querySelector(`[data-badge="${t}"]`); c.checked = v; c.dispatchEvent(new Event('change')); },
    open: id => toggle(id), review: (id, n, j) => review(find(id), n, j), rows: () => rowsOf(level).rows.length,
    info, build: () => D.build, redraw: draw };   // the headless check, the comments
  draw();
  // without a proven sign the reviewer opens on the biggest plan's rounds, not on a sign
  const first = best && lists(best).parts[0][1];
  if (first && first.length) review(best, 0, Math.max(0, first.findIndex(clean)), true);
  else if (bigIds.length && window.REVIEW) {
    const rows = bigIds.map(i => { const rd = D.rounds[i];
      return { key: rd.key, label: rd.label, st: rd.st, buy: rd.buy, end: rd.plant || 'none', won: rd.won, x: null, obs: [], subj: [], span: rd.sp, op: rd.op }; });
    window.REVIEW.open({ sign: cap(L0.ys[big].noun), sentence: bigLine, tab: 0, j: Math.max(0, bigIds.findIndex(clean)), paused: true,
      lists: [{ name: 'Its rounds', rows }] });
  }
})();
