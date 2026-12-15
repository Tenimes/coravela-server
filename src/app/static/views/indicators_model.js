// The Indicators tabs' model: which signs are rows and what they say, with no DOM (node runs it in
// src/tests/test_app_indicators.py). The logic and the words are the HTML page's (src/report/indicators_page.js):
// a row raises the play over normal and passes the filters, a narrower sign must beat its parent by `tree_gain`, of a
// sign's times the best one, the badge's record on a new match, the stability dots, the three round lists. New here:
// the filter sidebar's sign types (`x.ty`, src/app/api/indicators.py) and the counts beside each type and badge.

export const BADGE = ['Weak', 'Maybe', 'Strong'];
// the badge filter's grades: Strong, Maybe and Weak split by the sign's own rate at D.weak_grades (config
// INDICATOR_WEAK_GRADES): high, mid, low. [key, label, tip], in the sidebar's order
export function grades(D) {
  const [lo, hi] = (D.weak_grades || [0.6, 0.8]).map(v => Math.round(v * 100));
  const tips = D.badge_tips || {};
  return [['S', 'Strong', tips.Strong], ['M', 'Maybe', tips.Maybe],
    ['W3', `Weak, ${hi}%+`, `Weak, followed by the play in ${hi}% or more of its rounds (a 6 of 6, a 13 of 15): it missed another check`],
    ['W2', `Weak, ${lo}-${hi - 1}%`, `Weak, followed by the play in ${lo}% to ${hi - 1}% of its rounds`],
    ['W1', `Weak, under ${lo}%`, `Weak, followed by the play in under ${lo}% of its rounds (a 4 of 8)`]];
}
export const WEAK = ['W3', 'W2', 'W1'];
const VERDICT = { Strong: 2, Maybe: 1, Weak: 0, Wrong: 0 };
const HELD_WEAK = 0.15;          // a badge that held by under this over a guess on a new match is a hint
const THIN = 0.15;               // a row whose own rate is this far over the rate to expect says so
export const RULER = 60;         // the warning bar's full width, in seconds
const CHILD = { coarse: 'fine', fine: 'variant' }, NARROW = 5;
const OUTCOME = ['a miss: no more often than normal', 'mixed: more often than normal, not in most', 'a hit: the play in most of them'];

export const pct = x => `${Math.round(x * 100)}%`;
export const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
const matchWord = n => `${n} match${n === 1 ? '' : 'es'}`;

// the words of the pages (src/report/words.js, served in the payload with this team's verdicts): window.CV
export function words(src) {
  const w = {};
  new Function('window', 'module', src)(w, undefined);   // eslint-disable-line no-new-func
  return w.CV;
}

// a narrower sign shows under its parent only when it beats it for the same play by `gain` with `minK` rounds or more
export function beatsParent(r, p, gain, minK) {
  return r.k >= minK && (!p || r.p_yx - p.p_yx >= gain - 1e-9);
}

// the filter state a view starts from: the page's defaults
export function defaults(D) {
  return { level: D.base_levels[0], badges: new Set(['S', 'M']), types: new Set(), minWarn: D.min_lead, minRounds: D.min_k,
    minPyx: Math.round(D.min_pyx * 100), query: '', field: '', common: false, only: false, player: -1, sortKey: 'trust', dir: -1 };
}

export function model(D, CV, S, hooks = {}) {
  const coachHere = hooks.coach || (() => '');          // the coach's verdict set in the app (comments), by key
  const commented = hooks.commented || (() => true);
  D.x.forEach(x => { x.pre = x.occ.every(o => o[1] < 0); });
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
  const isHyp = r => String(r.id).startsWith('hyp|');
  const find = id => (id.startsWith('hyp|') ? hyps[+id.split('|')[1]] : rowsOf(id.split('|')[0]).by.get(id));
  const keyOf = r => { const L = D.levels[r.level]; return L && L.ys[r.y] ? `${r.level}|${D.x[r.x].k}|${L.ys[r.y].name}` : ''; };
  const coachFile = new Map((D.coach || []).filter(c => c.x >= 0 && c.y >= 0).map(c => [`${c.level}|${c.x}|${c.y}`, c]));
  // the coach's verdict on a sign (set in the app, else the verdicts file): it replaces the badge shown and filtered on
  function coachOf(r) {
    const here = coachHere(keyOf(r));
    if (here) return { verdict: here, note: '', from: 'set here' };
    const f = coachFile.get(`${r.level}|${r.x}|${r.y}`);
    return f ? { verdict: f.verdict, note: f.note, from: 'the coach\'s verdicts file' } : null;
  }
  const shownTrust = r => { const c = coachOf(r); return c ? VERDICT[c.verdict] : r.trust; };
  // the filter's grade (grades()): the badge shown, a Weak one by its own rate
  const [weakLo, weakHi] = D.weak_grades || [0.6, 0.8];
  const grade = r => { const t = shownTrust(r); return t === 2 ? 'S' : t === 1 ? 'M' : r.p_yx >= weakHi - 1e-9 ? 'W3' : r.p_yx >= weakLo - 1e-9 ? 'W2' : 'W1'; };
  const rank = r => shownTrust(r) + Math.min(r.score, 0.999);

  // ── which signs are rows ──────────────────────────────────────────────────────────────────────────────────────
  // `o` lifts a filter: badge, count, warn, type (the sidebar's counts lift their own group)
  function passes(r, o) {
    o = o || {};
    const q = S.query.trim().toLowerCase(), L = D.levels[r.level], x = D.x[r.x];
    return (o.badge || S.badges.has(grade(r))) && (o.count || (r.k >= S.minRounds && r.p_yx >= S.minPyx / 100 - 1e-9)) &&
      (o.warn || x.pre || r.lead >= S.minWarn) && (S.common || r.px < D.max_px) &&
      (o.type || !S.types.size || S.types.has(x.ty)) &&
      (!q || `${x.w} ${L.ys[r.y].noun}`.toLowerCase().includes(q)) &&
      (S.field === '' || r.f_label === +S.field) && (!S.only || commented(r.id)) && keepPlayer(r);
  }
  function keepPlayer(r) {
    if (S.player < 0 || isHyp(r)) return true;
    const L = D.levels[r.level];
    if (L && L.player != null) return L.player === S.player;
    return (D.xp[r.x] || []).includes(S.player);
  }
  function qualifies(r, o) {
    if (!(r.p_yx > r.base && passes(r, o))) return false;
    return r.parent < 0 || beatsParent(r, find(r.pid), D.tree_gain, D.min_k);
  }
  function bestOfTimes(rows) {
    const best = new Map();
    rows.forEach(r => { const g = D.x[r.x].g, b = best.get(g); if (!b || rank(r) > rank(b)) best.set(g, r); });
    return [...best.values()];
  }
  const value = (r, k) => (k === 'x' ? D.x[r.x].w : k === 'lead' && D.x[r.x].pre ? 1e9 : k === 'trust' || k === 'score' ? rank(r) : r[k] == null ? -1 : r[k]);
  const order = list => list.sort((a, b) => {
    const x = value(a, S.sortKey), y = value(b, S.sortKey);
    return (typeof x === 'string' ? x.localeCompare(y) : x - y) * S.dir || rank(b) - rank(a) || value(b, 'lead') - value(a, 'lead');
  });
  // a play's rows: the best of each sign's times that qualifies, sorted
  const playRows = (name, y, o) => order(bestOfTimes(rowsOf(name).rows.filter(r => r.y === y && qualifies(r, o))));
  // the plays of a level, most frequent first
  const plays = name => { const L = D.levels[name]; return L ? L.ys.map((v, i) => i).filter(i => L.ys[i].size).sort((a, b) => L.ys[b].size - L.ys[a].size) : []; };
  // the sidebar's counts over the levels shown: for each type, the rows every other filter lets through; for each
  // badge, the same with the badge lifted
  function counts(levels) {
    const ty = {}, bd = {};
    levels.forEach(name => plays(name).forEach(y => {
      playRows(name, y, { type: true }).forEach(r => { ty[D.x[r.x].ty] = (ty[D.x[r.x].ty] || 0) + 1; });
      playRows(name, y, { badge: true }).forEach(r => { bd[grade(r)] = (bd[grade(r)] || 0) + 1; });
    }));
    return { types: ty, badges: bd };
  }

  // ── words ─────────────────────────────────────────────────────────────────────────────────────────────────────
  const cap = s => ((D.players || []).some(p => s.startsWith(p.name)) ? s : s.charAt(0).toUpperCase() + s.slice(1));
  const warning = r => (D.x[r.x].pre ? 'Known before the round starts.' : `Warning: about ${Math.round(r.lead)} s before ${D.moment.word}` +
    `${D.moment.hit ? ` (about ${Math.round(r.lead + D.moment.hit)} s before the hit)` : ''}.`);
  const proven = r => r.trust === 2 && !isHyp(r) && !((record(r) || {}).tag);
  function sentence(r) {
    const y = D.levels[r.level].ys[r.y], noun = y.noun, every = r.f_label === 1;
    const lead = every ? `When ${D.x[r.x].w}, ${noun} follows` : `When ${D.x[r.x].w}, ${D.team} ${y.verb}`;
    const count = proven(r) ? `in ${r.k} of ${r.nx} rounds (normally ${pct(r.base)}). Seen in ${matchWord(r.matches)}.`
      : `in ${r.k} of ${r.nx} rounds, in ${matchWord(r.matches)}: ${r.k === r.nx || r.nx < 10 ? 'too few to trust' : 'not proven'} ` +
        `(expect about ${pct(r.s_hat)}, normally ${pct(r.base)}; could be chance).`;
    const others = every ? ` Every team does this (other teams: ${r.f_k} of ${r.f_nx}).` : '';
    return `${lead} ${count}${others} ${warning(r)}`;
  }
  const firstListed = r => r.k >= D.min_k && r.px < D.max_px && (D.x[r.x].pre || r.lead >= D.min_lead);
  // how the row's badge did on matches the search never saw: '' tag when it holds, "unproven" or "hint" otherwise
  function record(r) {
    const L = D.levels[r.level], H = (L && L.player != null ? D.held_p : D.held) || {}, name = BADGE[r.trust];
    if (!r.trust || !H.all || isHyp(r)) return null;
    const first = H.shown && firstListed(r), c = ((first ? H.shown : H.all) || {})[name] || {};
    const of = `${name}${H === D.held_p ? ' player' : ''} signs${first ? ' listed at first' : ''}`;
    if (!c.rounds) return { tag: 'unproven', tip: `${of} could not be checked on a new match: too few rounds. Unproven.` };
    return { tag: c.held - c.base < HELD_WEAK ? 'hint' : '', tip: `${of}: ${pct(c.claimed)} on paper, ${pct(c.held)} on a new match (a guess: ${pct(c.base)}).` };
  }
  const thin = r => r.p_yx - r.s_hat >= THIN || !!(record(r) || {}).tag;
  const unpack = s => Array.from({ length: (s || '').length / 6 }, (_, i) => { const c = s.slice(6 * i, 6 * i + 6), b = parseInt(c[5], 36);
    return [parseInt(c[0], 36), parseInt(c[1], 36), parseInt(c[2], 36), +c.slice(3, 5) / 100, Math.floor(b / 3) - 1, b % 3]; });
  const byOf = r => (r.dots || (r.dots = unpack(r.ho_by)));
  const leanOn = r => (r.trust > 0 && !isHyp(r) && r.ho_by != null ? byOf(r).filter(e => e[4] < 1).map(e => e[0]) : null);
  const leanCount = r => { const l = leanOn(r); return l ? l.length : r.trust > 0 && !isHyp(r) ? r.ho_m - r.ho_keep : 0; };
  const matchName = m => (D.matches[m] || {}).label || 'one match';
  function dotWords(e, lean) {
    const [m, k, n, p, , o] = e;
    return `${matchName(m)}: the play in ${k} of its ${n} round${n === 1 ? '' : 's'} with the sign (the other matches predicted ${pct(p)}), ` +
      `${OUTCOME[o]}.${lean ? ' Without this match the search would not list the sign.' : ''}`;
  }
  // one dot per match with the sign: the match, its rounds with the play, the outcome 0..2, leans on it, its words
  function dots(r) {
    const lean = new Set(leanOn(r) || []);
    return byOf(r).slice(0, 10).map(e => ({ m: e[0], k: e[1], o: e[5], lean: lean.has(e[0]), words: dotWords(e, lean.has(e[0])) }));
  }
  const foundAgain = r => (!isHyp(r) && r.trust > 0 && r.ho_m ? `found again in ${r.ho_keep} of ${r.ho_m}` : '');
  function heldWords(r) {
    const l = leanOn(r), n = leanCount(r);
    const lean = !n ? '' : n === 1 && l ? `leans on ${matchName(l[0])}` : `leans on ${n} match${n === 1 ? '' : 'es'}`;
    const again = r.ho_n ? ` Found again without the match in ${r.ho_keep} of those ${r.ho_m}; those matches then showed ${r.ho_k} of ${r.ho_n}.`
      : r.ho_m ? ' Without any one of those matches it would not have had a badge.' : '';
    return { shaky: r.ho_m > 0 && r.ho_up / r.ho_m < 2 / 3, lean,
      tip: `The play came more often than normal in ${r.ho_up} of the ${r.ho_m} matches where the sign came up (${r.nx} rounds with the sign).${again}${lean ? ` It ${lean}.` : ''}` };
  }
  const expectTip = r => `${pct(r.p_yx)} in these ${r.nx} rounds. In new matches expect about ${pct(r.s_hat)}, at least ${pct(r.s_low)}: ` +
    'a sign found by searching looks better than it is, the more so with few rounds.';
  function luck(r) {
    const how = isHyp(r) ? 'tested on its own (a coach\'s idea)' : r.order_null
      ? 'against their rounds reshuffled within each half' : 'against the plays dealt at random within each match, allowing for how many signs were tried';
    const odds = r.q < 0.01 ? 'under 1 in 100' : `about ${Math.max(1, Math.round(r.q * 100))} in 100`;
    return `Could be chance: ${odds} (${how}); ${r.chance_pred.toFixed(1)} sign${r.chance_pred === 1 ? '' : 's'} this good turn up by chance alone. ` +
      `The sign is there in ${pct(r.px)} of their rounds.`;
  }
  // what a coach takes from the row before any statistics: [label, value, under it, is it a warning]
  function facts(r) {
    const rec = record(r), lean = leanCount(r), one = lean === 1 && leanOn(r);
    const out = [['Expect in new matches', `about ${pct(r.s_hat)}`, `at least ${pct(r.s_low)}; its own ${r.k} of ${r.nx} is ${pct(r.p_yx)}`, false],
      ['Normally', pct(r.base), `${r.s_pts >= 0 ? '+' : ''}${Math.round(r.s_pts * 100)} points with the sign`, false],
      ['Matches it showed in', `${r.ho_up} of ${matchWord(r.ho_m)}`, `${r.nx} rounds with the sign; ` + (one ? `without ${matchName(one[0])} the search would not list it`
        : lean ? `without any one of ${lean} of them the search would not list it` : 'the play came more often than normal'), lean > 0 || (r.ho_m > 0 && r.ho_up / r.ho_m < 2 / 3)]];
    if (foundAgain(r)) out.push(['Checked on a new match', foundAgain(r), 'each of those matches left out in turn, the search run on the others', r.ho_keep < r.ho_m]);
    if (rec) out.push(['Its badge on a new match', rec.tag || 'holds', rec.tip, !!rec.tag]);
    return out;
  }
  // what tells the rounds of a sign apart (apart.py): a second sign splitting them, by the row's sign, else its group
  function apart(r) {
    const R = rowsOf(r.level);
    if (!R.apart) {
      R.apart = new Map();
      ((D.levels[r.level] || {}).apart || []).forEach(a => { R.apart.set(`${a.x}|${a.y}`, a); const g = `g${D.x[a.x].g}|${a.y}`; if (!R.apart.has(g)) R.apart.set(g, a); });
    }
    const a = R.apart.get(`${r.x}|${r.y}`) || R.apart.get(`g${D.x[r.x].g}|${r.y}`);
    if (!a) return null;
    const noun = D.levels[r.level].ys[r.y].noun, other = a.x !== r.x ? ` (read on ${D.x[a.x].w})` : '';
    return { head: `What tells them apart${other}`, text: `when also ${D.x[a.z].w}: ${noun} in ${a.k1} of ${a.n1}; without it: ${a.k2} of ${a.n2}.`,
      faint: `On matches left out (the second sign picked without each, then checked on it): ${a.hk_hi} of ${a.hn_hi} on the side it said, ` +
        `${a.hk_lo} of ${a.hn_lo} on the other; the same second sign picked in ${a.same} of ${a.folds}.` };
  }
  // the general versions above the sign and the narrower ones under it
  function tree(r) {
    if (isHyp(r)) return null;
    const up = [];
    for (let p = r.pid && find(r.pid); p; p = p.pid && find(p.pid)) up.unshift(p);
    const kids = order((rowsOf(r.level).kids.get(r.id) || []).slice());
    if (!up.length && !kids.length) return null;
    return { up, kids: kids.map(k => ({ r: k, faded: !beatsParent(k, r, D.tree_gain, D.min_k) })) };
  }
  // narrower plays a sign singles out (the Y tree under a family or a setup)
  function narrower(name, y) {
    const c = CHILD[name], L = c && D.levels[c];
    if (!L) return [];
    const kids = L.ys.map((v, i) => i).filter(i => L.ys[i].parent === y), best = new Map();
    rowsOf(name).rows.filter(o => o.y === y).forEach(o => kids.forEach(i => {
      const cr = rowsOf(c).by.get(`${c}|${o.x}|${i}`), key = `${i}|${D.x[o.x].g}`;
      if (cr && cr.k >= D.min_k && cr.p_yx >= Math.max(D.min_pyx, S.minPyx / 100) - 1e-9 && cr.score > o.score &&
          S.badges.has(grade(cr)) && (S.types.size === 0 || S.types.has(D.x[o.x].ty)) &&
          (D.x[o.x].pre || cr.lead >= S.minWarn) && (!best.has(key) || rank(cr) > rank(best.get(key)[1]))) best.set(key, [o, cr]);
    }));
    return [...best.values()].sort((a, b) => rank(b[1]) - rank(a[1])).slice(0, NARROW)
      .map(([o, cr]) => ({ r: cr, text: `When ${D.x[o.x].w}, it's specifically ${D.levels[cr.level].ys[cr.y].noun} in ${cr.k} of ${cr.nx} rounds ` +
        `(${pct(cr.p_yx)}, normally ${pct(cr.base)}; a better sign for it than for the broader plan${proven(cr) ? '' : ', not proven'}).` }));
  }
  // why a play has no row: the filter that hides its signs
  function hidden(name, y) {
    const L = D.levels[name], size = L.ys[y].size;
    if (size < S.minRounds) return { kind: 'small', size, need: S.minRounds };
    for (const kind of ['warn', 'type', 'badge', 'count']) {
      const got = playRows(name, y, { [kind]: true });
      if (got.length) return { kind, n: got.length, late: kind === 'warn' ? got : null };
    }
    return { kind: 'none' };
  }
  function emptyLine(h, name) {
    const knew = /knew/i.test((D.levels[name] || {}).label || '');
    const who = D.side === 'T' ? 'the CTs' : 'the Ts', own = D.side === 'T' ? 'the Ts' : 'the CTs';
    if (h.kind === 'small') return `Played ${h.size === 1 ? 'once' : `${h.size} times`}: too few rounds for a sign (a sign needs ${h.need} rounds with the play).`;
    if (h.kind === 'warn') {
      const most = Math.max(...h.late.map(r => r.lead));
      return `No sign gives ${S.minWarn} s of warning: ${plural(h.n, 'sign')} ${h.n === 1 ? 'comes' : 'come'} later (${most < 1 ? 'under a second' : `at most ${Math.floor(most)} s`} before ${D.moment.word}).`;
    }
    if (h.kind === 'type') return `${plural(h.n, 'sign')} of the other sign types (the sign type filter hides them).`;
    if (h.kind === 'badge') return `Only weak hints (${h.n}): nothing ${who} see or hear reliably gives this away.`;
    if (h.kind === 'count') return `${plural(h.n, 'sign')} under the Min rounds or Min sign to play filters.`;
    return knew ? `Nothing ${own} knew before ${D.moment.word} tells it apart.` : `Nothing ${who} can see or hear before ${D.moment.word} tells this apart from the others.`;
  }

  // ── a play's rounds ───────────────────────────────────────────────────────────────────────────────────────────
  const idsOf = (name, y) => D.levels[name].y.map((v, i) => (v === y ? i : -1)).filter(i => i >= 0);
  function ends(ids) {
    const c = new Map();
    ids.forEach(i => {
      const rd = D.rounds[i], k = rd.plant === 'A' || rd.plant === 'B' ? rd.plant : 'none', e = c.get(k) || c.set(k, { n: 0, w: 0, l: 0 }).get(k);
      e.n += 1; e.w += rd.won === true; e.l += rd.won === false;
    });
    return [...c].sort((a, b) => b[1].n - a[1].n).map(([k, e]) => ({ site: k, ...e }));
  }
  function buys(ids) {
    const n = {};
    ids.forEach(i => { const b = D.rounds[i].buy || 'unknown'; n[b] = (n[b] || 0) + 1; });
    return Object.entries(n).sort((a, b) => b[1] - a[1]);
  }
  // where they stand at the setup moment: per area the average players there (areas under 0.25 left out)
  function standing(ids) {
    const sets = ids.map(i => D.rounds[i].su).filter(Boolean);
    if (!D.areas || !D.areas.length || !sets.length) return null;
    const spots = D.areas.map((a, j) => ({ name: a.name, px: a.px, mean: sets.reduce((n, su) => n + su[j], 0) / sets.length,
      held: sets.filter(su => su[j] > 0).length })).filter(s => s.mean >= 0.25).sort((p, q) => q.mean - p.mean);
    return { n: sets.length, spots };
  }

  // the three lists of a sign's rounds (a timed-event level counts a sign strictly before its cut)
  const countsAt = (r, i, o) => { const c = D.levels[r.level].cuts; return !!o && (!c || o[0] < c[r.y][i]); };
  function lists(r) {
    const occ = new Map(D.x[r.x].occ.map(([i, t, ev, hl]) => [i, [t, ev, hl]])), y = D.levels[r.level].y;
    const both = [], xOnly = [], yOnly = [];
    D.rounds.forEach((_, i) => {
      if (y[i] === -2) return;
      const hx = countsAt(r, i, occ.get(i)), hy = y[i] === r.y;
      if (hx && hy) both.push(i); else if (hx) xOnly.push(i); else if (hy) yOnly.push(i);
    });
    return { occ, parts: [['With the sign: the play', both], ['With the sign: another play', xOnly], ['The play without the sign', yOnly]] };
  }
  const labelOf = new Map(D.rounds.map(rd => [rd.key, rd.label]));
  const evidence = ev => Object.entries(ev || {}).filter(([, v]) => v != null && v !== '' && !(Array.isArray(v) && !v.length))
    .map(([k, v]) => `${k.replace(/_/g, ' ')}: ${Array.isArray(v) ? v.join(', ') : typeof v === 'number' ? +v.toFixed(2) : labelOf.get(v) || v}`).join('; ');
  const roundEnd = rd => `${rd.plant ? `planted ${rd.plant}` : 'no plant'}${rd.won === true ? ', won' : rd.won === false ? ', lost' : ''}`;
  // a round for the replay (components/replay.js): its demo and number, t0 the sign's moment (the replay starts a few
  // seconds before it), the setup moment marked, what the sign points at, who perceived it and who gave it away, a
  // history sign's earlier rounds, a scoreboard sign's board; the reviewer's own fields as the HTML page passed them
  const names = v => (Array.isArray(v) ? v : [v]).filter(n => typeof n === 'string');
  function replayRound(rd, o, sign) {
    const at = rd.key.lastIndexOf(':'), x = o && o[0] >= 0 ? o[0] : null, ev = o && o[1];
    return { demo: rd.key.slice(0, at), round: +rd.key.slice(at + 1), key: rd.key, label: rd.label, x, st: rd.st,
      t0: x != null ? x : rd.op != null ? rd.op : rd.st, op: rd.op, span: rd.sp, buy: rd.buy, end: rd.plant || 'none', won: rd.won,
      marks: [...(x != null ? [{ t: x, label: 'the sign' }] : []), ...(rd.st != null ? [{ t: rd.st, label: D.moment.word }] : [])],
      highlights: (x != null && o[2]) || [], obs: ['heard_by', 'seen_by'].flatMap(k => names(ev && ev[k])),
      subj: ['player', 'players', 'thrower', 'attacker', 'victim', 'killer'].flatMap(k => names(ev && ev[k])),
      causes: sign && sign.back ? causes(rd, sign.back) : [], board: sign && sign.f === 'before' ? rd.board : null };
  }
  // a round-history sign's earlier rounds (the last one, the one before, ...), each with a one-line summary
  const byKey = new Map(D.rounds.map((rd, i) => [rd.key, i]));
  const playOf = i => { const L = D.levels.fine || D.levels[S.level], y = L && L.y[i]; return y >= 0 ? L.ys[y].noun : 'no type'; };
  function causes(rd0, back) {
    const out = [];
    for (let k = rd0.prev, n = 0; k && n < back; n++) {
      const j = byKey.get(k), when = n === 0 ? 'Last round' : n === 1 ? 'Two rounds ago' : 'Three rounds ago';
      if (j == null) { out.push({ key: k, label: `${when}: ${k}`, summary: 'not on this page' }); break; }
      const rd = D.rounds[j];
      out.push({ key: rd.key, label: `${when}: ${rd.label}`, st: rd.st, buy: rd.buy, end: rd.plant || 'none', won: rd.won,
        summary: `${rd.won === true ? 'won' : rd.won === false ? 'lost' : 'result unknown'}${rd.how ? ` by ${rd.how}` : ''}, kills ${rd.kf != null ? rd.kf : '?'} for ` +
          `${rd.ka != null ? rd.ka : '?'} against, buys ${rd.buy || '?'} v ${rd.ob || '?'}, ${playOf(j)}, ${rd.plant ? `planted ${rd.plant}` : 'no plant'}` });
      k = rd.prev;
    }
    return out;
  }
  function roundsOf(r, part, only) {
    const { occ, parts } = lists(r);
    return parts[part][1].filter(i => !only || only(i)).map(i => {
      const o = countsAt(r, i, occ.get(i)) ? occ.get(i) : null, rd = D.rounds[i], y = D.levels[r.level].y[i];
      return Object.assign(replayRound(rd, o, D.x[r.x]), { when: o ? CV.moment(o[0]) : 'no sign', play: y >= 0 ? D.levels[r.level].ys[y].noun : 'another play',
        ending: roundEnd(rd), how: rd.how, ev: o ? evidence(o[1]) : '' });
    });
  }
  // the other teams' numbers and up to `examples` of their rounds with the sign
  function field(r) {
    if (!D.field.rounds.length || r.f_label == null) return null;
    // each other team's occurrence in the team's shape [time, evidence, highlight items] (older results: time alone),
    // so their rounds are marked and ringed in the replay as the team's are
    const L = D.levels[r.level], occ = new Map((D.x[r.x].fo || []).map(([i, t, ev, hl]) => [i, [t, ev, hl]])), fy = D.field.y[r.level] || [];
    const ids = [...occ.keys()].sort((a, b) => (fy[b] === r.y) - (fy[a] === r.y) || a - b).slice(0, D.field.examples);
    const share = (k, n) => (n ? `${k} of ${n} (${pct(k / n)})` : 'none');
    const text = `In the other teams' ${r.f_n} rounds on this side the sign shows in ${share(r.f_nx, r.f_n)}; ` +
      `${share(r.f_k, r.f_nx)} of those were ${L.ys[r.y].noun} (${D.team}: ${share(r.k, r.nx)}). They play it in ` +
      `${pct(r.f_py)} of their rounds (${D.team}: ${pct(r.base)}); it showed the sign in ${share(r.f_k, r.f_ny)}. ` +
      `Verdict: ${CV.verdict(r.f_label)}${r.f_q == null ? ' (not checked: only the rows listed at first are)' : ''}. ` +
      `A hint only: the rows were picked on ${D.team}'s own numbers, so the gap looks bigger than it is.`;
    const rounds = ids.map(i => { const rd = D.field.rounds[i], o = occ.get(i);
      return Object.assign(replayRound(rd, o), { when: CV.moment(o[0]), play: fy[i] >= 0 ? L.ys[fy[i]].noun : 'none of their plays', ending: roundEnd(rd), ev: evidence(o[1]) }); });
    return { text, rounds };
  }
  // what a comment records of a row: the play, the sign and the numbers shown (the HTML page's format)
  function info(id) {
    if (id.startsWith('play|')) {
      const [, name, y] = id.split('|'), L = D.levels[name], p = L && L.ys[+y];
      return p ? { kind: 'play', side: D.side, level: name, level_label: L.label, play: p.noun, play_raw: p.name, sign: null, sentence: '', numbers: {} } : null;
    }
    const r = find(id);
    if (!r) return null;
    const L = D.levels[r.level], p = L.ys[r.y];
    return { kind: isHyp(r) ? 'hypothesis' : 'sign', side: D.side, level: r.level, level_label: L.label, play: p.noun,
      play_raw: p.name, sign: D.x[r.x].k, sentence: sentence(r), numbers: { k: r.k, n_X: r.nx, n_Y: r.ny, p0: +r.base.toFixed(4),
        matches: r.matches, showed_in: [r.ho_up, r.ho_m], found_again: [r.ho_keep, r.ho_m], held_out: [r.ho_k, r.ho_n], expect: r.s_hat,
        warning: D.x[r.x].pre ? 'before the round' : Math.round(r.lead), score: Math.round(r.score * 100), badge: BADGE[r.trust],
        field: { n: r.f_n, n_X: r.f_nx, k: r.f_k, n_Y: r.f_ny, p_X: r.f_px, p_Y: r.f_py, p_Y_given_X: r.f_pyx,
          p_X_given_Y: r.f_pxy, q: r.f_q, verdict: CV.verdict(r.f_label) } } };
  }

  return { D, S, CV, rowsOf, find, hyps, isHyp, coachOf, shownTrust, grade, rank, passes, qualifies, bestOfTimes, order, playRows, plays,
    counts, cap, sentence, warning, proven, record, thin, dots, foundAgain, heldWords, expectTip, luck, facts, apart, tree,
    narrower, hidden, emptyLine, idsOf, ends, buys, standing, lists, roundsOf, field, info, keyOf, replayRound, matchName };
}
