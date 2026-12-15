// What the three Indicators views share (indicators_plays.js, indicators_pushing.js, indicators_plan_changes.js):
// the result read from /api/indicators (src/app/api/indicators.py), the head (title, one line, the level selector, the
// record on a new match folded), the filter sidebar (components/filter_sidebar.js), one block per play or class with
// its top signs (components/sign_row.js; the rest behind All signs), a row opened with its rounds in the embedded
// replay (ctx.replay), the coach's comments and round labels (components/sign_comments.js), the coach's ideas and the
// tendencies folded. A view adds its own section above the plays (`cfg.section`): every push, every plan change.
import { model, defaults, words, pct, plural, grades, WEAK } from './indicators_model.js';
import { esc, badgeCell } from '../components/badge.js';
import { signRow, signDetail } from '../components/sign_row.js';
import { filterSidebar } from '../components/filter_sidebar.js';
import { comments } from '../components/sign_comments.js';
import * as Y from '../components/symbol.js';
import { mountQuestions } from './indicators_questions.js';
import { visible } from '../components/roster_shown.js';

const CSS_HREF = new URL('../components/indicators.css', import.meta.url).href;
const PLAY_LEVELS = [['site', 'Site'], ['coarse', 'Plan'], ['fine', 'Setup']];   // the Plays tab's levels, general first
const TOP_SIGNS = 3;          // a play shows its best signs only; the rest behind All signs

export function ensureCss() {
  if (document.querySelector(`link[href="${CSS_HREF}"]`)) return;
  document.head.appendChild(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: CSS_HREF }));
}

// the route's team, map and side (the shell's params)
export const where = ctx => ({ team: ctx.params.id, map: ctx.params.map, side: ctx.params.side === 'CT' ? 'CT' : 'T' });

export function stateBox(el, title, text) {
  el.innerHTML = `<div class="iv"><div class="iv-state"><h2>${esc(title)}</h2><p>${text}</p></div></div>`;
}

// the matches behind a result: its rounds' demos
export const matchCount = D => new Set(D.rounds.map(r => r.key.slice(0, r.key.lastIndexOf(':')))).size;

// the replay into `host` (components/replay.js: mount(el, opts) -> {open, close, destroy, state, reviewer}); the
// shell's stub has only open(), which shows the rounds over the page
export function playInto(ctx, host, spec) {
  const R = ctx.replay;
  if (R && typeof R.mount === 'function') return R.mount(host, spec) || null;
  if (R && typeof R.open === 'function') { R.open(spec); host.innerHTML = '<p class="rp-note">The replay opened over the page.</p>'; return null; }
  host.innerHTML = '<p class="rp-note">The replay is not available in this build of the app.</p>';
  return null;
}

// one replay that moves with its list as the page redraws: mounted once per list, its node re-attached after a draw;
// `onRound(j)` after it shows round j, also when the coach steps through the replay's own strip
export function replaySlot(ctx, team, regions) {
  let node = null, handle = null, key = '', spec = null, last = -1, said = null;
  const current = () => { const st = handle && handle.state && handle.state(); return st && st.round ? st.round.j : last; };
  const watch = () => setTimeout(() => { const j = current(); if (j !== last && j >= 0) { last = j; said(j); } }, 60);
  return {
    show(listKey, rounds, j, meta, onRound) {
      said = onRound;
      if (!node) {
        node = Object.assign(document.createElement('div'), { className: 'rp-host' });
        ['click', 'keyup'].forEach(t => node.addEventListener(t, watch));
      }
      last = j;
      if (listKey === key && handle) {
        const rv = handle.reviewer && handle.reviewer();
        if (rv && rv.go) rv.go(j); else handle.open(Object.assign({}, spec, { j }));
        onRound(j);
        return;
      }
      if (handle && handle.destroy) handle.destroy();
      node.innerHTML = '';
      key = listKey;
      spec = Object.assign({ team, rounds, j, mode: 'round', regions: !!regions }, meta);
      handle = playInto(ctx, node, spec);
      onRound(j);
    },
    attach(placeholder) { if (node && placeholder && node.parentNode !== placeholder) placeholder.appendChild(node); },
    clear() { if (handle && handle.destroy) handle.destroy(); handle = null; key = ''; node = null; },
  };
}

// a guess's bar on the record's card: the ink, faded
export const GUESS = 'color-mix(in srgb, var(--ink) 30%, transparent)';

// the record on a new match (heldout.py's calibration), folded: how far a badge can be trusted is method, not a finding
function heldCard(H, label) {
  if (!H || !H.all) return '';
  const groups = [[2, 'Strong'], [1, 'Maybe']].map(([, name]) => {
    const c = H.all[name];
    if (!c || !c.rounds) return '';
    const gain = c.held - c.base;
    const say = gain < 0 ? 'worse than guessing: ignore' : gain === 0 ? 'no better than a guess' : gain < 0.15 ? 'a hint, not a read' : '';
    const bar = (k, v, col) => `<div class="iv-bar"><span>${k}</span><i style="--w:${(v * 100).toFixed(1)}%${col ? `;--c:${col}` : ''}"></i><span class="num">${pct(v)}</span></div>`;
    return `<div class="grp" title="${esc(`The page says ${pct(c.claimed)}; hiding one match at a time and re-checking on it, the sign was right ${pct(c.held)} of the time (a guess: ${pct(c.base)}). ${c.tested} signs, checked ${c.rounds} times.`)}">` +
      `<b>${name} signs${say ? ` <em>${say}</em>` : ''}${c.rounds < 30 ? ` <em>only ${c.rounds} rounds checked</em>` : ''}</b>` +
      `${bar('On paper', c.claimed, 'var(--ash)')}${bar('New match', c.held, 'var(--ink)')}${bar('A guess', c.base, GUESS)}</div>`;
  }).join('');
  if (!groups) return '';
  const s = H.shown, first = s ? ['Strong', 'Maybe'].map(n => (s[n] && s[n].rounds ? `${n} ${pct(s[n].claimed)} on paper, ${pct(s[n].held)} on a new match`
    : s[n] && s[n].rows ? `${n}: too few rounds to check, unproven` : '')).filter(Boolean).join('; ') : '';
  return `<details class="iv-held"><summary>How the badges hold up on a new match${label ? `: ${esc(label)}` : ''}</summary>` +
    `<p class="sub">Each of the ${H.matches} matches left out in turn, the search run on the others, then checked on it. Expect these numbers, not a row's own.</p>` +
    `${groups}${first ? `<p class="first"><b>The signs listed at first:</b> ${esc(first)}.</p>` : ''}</details>`;
}

// the tendencies (tendencies.py): general statements over every play, most sure first, what goes with each under it
const TEND_TIPS = ['The difference could well be chance (or too few rounds to say).', 'The matches left out agree on the direction, but it could still be chance.',
  'Unlikely to be chance, and the matches left out showed it too.'];
function tendencies(t, team) {
  const rows = (t && t.rows) || [];
  if (!rows.length) return '';
  const when = Object.fromEntries(t.contexts.map(c => [c.id, c.when]));
  const factsOf = w => {
    const held = w.hn_hi && w.hn_lo ? `on matches left out (the direction read on the others) ${w.hk_hi} of ${w.hn_hi} vs ${w.hk_lo} of ${w.hn_lo}` : 'too few rounds to check on a match left out';
    const by = w.by ? ` Mostly because ${when[w.by]}: with that held fixed, this alone no longer matters.` : '';
    return `In ${w.m} matches; could be chance: ${w.q < 0.01 ? 'under 1 in 100' : `about ${Math.max(1, Math.round(w.q * 100))} in 100`}; ${held}.${by}`;
  };
  const tag = w => `<span class="tl l${w.label}" title="${esc(TEND_TIPS[w.label])}">${esc(t.labels[w.label])}</span>`;
  const taken = new Set(), items = [];
  rows.forEach((w, i) => {
    if (taken.has(i)) return;
    const mates = (w.with || []).filter(([j]) => !taken.has(j) && j !== i).map(([j]) => rows[j]);
    taken.add(i); (w.with || []).forEach(([j]) => taken.add(j));
    items.push(`<li>${tag(w)}<b>${esc(w.words)}</b><span class="faint">${esc(factsOf(w))}</span>` +
      (mates.length ? `<ul>${mates.map(m => `<li><span class="faint">Goes with it:</span> ${tag(m)}${esc(m.words)}</li>`).join('')}</ul>` : '') + '</li>');
  });
  const n = [0, 1, 2].map(i => rows.filter(w => w.label === i).length);
  return `<details class="iv-fold" data-tend><summary title="${esc(`What ${team} do more or less often in a situation (the score, a streak, last round, the half, the buy), over every plan; pistol rounds left out.`)}">` +
    `Tendencies<span>${n[2]} hold, ${n[1]} lean, ${n[0]} could be chance</span></summary><ol>${items.join('')}</ol></details>`;
}

// ── the view ──────────────────────────────────────────────────────────────────────────────────────────────────────
// cfg: {kind: plays | pushing | plan-changes, title(D), lede(D), section(D, ui)?: {html, bind(root)}, regions?,
//   listName(l, D)? / listTip(l, D)?: a list pill's words and its tip}
export async function mountIndicators(el, ctx, cfg) {
  ensureCss();
  const at = where(ctx), side = cfg.kind === 'pushing' ? 'CT' : at.side;
  stateBox(el, 'Reading', 'Loading the signs...');
  let D;
  try { D = await ctx.api.get(`/indicators/${encodeURIComponent(at.team)}/${encodeURIComponent(at.map)}/${cfg.kind}?side=${side}`); } catch (e) {
    if (e.status && e.status !== 404) stateBox(el, 'Could not read it', esc(e.message));
    else stateBox(el, 'Not ready yet', `${esc(cfg.missing || 'This reading has not been computed for this team and map yet.')} Add its demos, or press Read again, on the <a href="#/team/${esc(at.team)}/demos">Demos</a> tab.`);
    return { dispose() {} };
  }
  const CV = words(D.words);
  const S = defaults(D);
  let C = null;
  const M = model(D, CV, S, { coach: k => (C ? C.coach(k) : ''), commented: id => (C ? C.has(id) : true) });
  const ui = { open: '', tab: 0, j: 0, only: null, said: '', more: new Set(), pick: -1 };
  // the signs listed under a play (by level, sign and play, any of its times): the ideas list leaves them out
  const underPlays = new Set();
  const slot = replaySlot(ctx, at.team, cfg.regions);
  const playLevels = cfg.kind === 'plays';
  const levelSets = playLevels ? null : groupLevels(D);
  if (playLevels) S.level = D.base_levels.includes('coarse') ? 'coarse' : D.base_levels[0];
  else if (D.start_level) S.level = D.start_level;   // a push or change result opens on its first level with a sign to show

  // with a view's own section (every push, every change) on top, the Signs / Read at switch sits under it, right above
  // the signs it changes; else in the header
  const levels = '<div data-levels></div>';
  el.innerHTML = `<div class="iv iv-${cfg.kind}"><header class="iv-head"><div><h1 class="iv-title">${esc(cfg.title(D))}</h1>` +
    `<p class="iv-lede" title="${esc(D.others)}">${cfg.lede(D)}</p>${cfg.section ? '' : levels}</div><div data-held></div></header>` +
    `${cfg.section ? `<div data-section></div><div class="iv-under">${levels}</div>` : ''}<div class="iv-body"><aside data-fs></aside><div class="iv-main">` +
    '<p class="iv-shown" role="status" data-shown></p><div data-plays class="iv-plays"></div>' +
    `<section data-hyps class="iv-plays" hidden></section>${tendencies(D.tendencies, D.team)}</div></div><div data-cq></div></div>`;
  const root = el.firstElementChild, $ = s => root.querySelector(s);
  const cq = mountQuestions($('[data-cq]'), ctx, cfg.kind);   // the coach's questions, under the level's own content
  C = await comments(ctx.api, `/indicators-comments/${encodeURIComponent(at.team)}/${encodeURIComponent(at.map)}/${cfg.kind}?side=${side}`,
    D.build, { info: id => (id.startsWith('round|') ? null : cfg.info && cfg.info(id) || M.info(id)), redraw: () => draw(), paint: () => paintComments() });
  const fs = filterSidebar($('[data-fs]'), { types: D.types, state: S, defaults: () => defaults(D), verdicts: D.verdicts,
    players: playLevels ? D.players : null, grades: grades(D), onChange: () => draw(), tools: C.tools });
  const sec = cfg.section ? cfg.section(D, { M, CV, C, ctx, team: at.team, slot: replaySlot(ctx, at.team, cfg.regions) }) : null;
  if (sec) { $('[data-section]').innerHTML = sec.html; sec.bind($('[data-section]')); }

  // ── the levels ──
  function drawLevels() {
    const pill = (attr, v, label, on, tip) => `<button type="button" class="iv-pill" ${attr}="${esc(v)}" aria-pressed="${on}" title="${esc(tip || '')}">${esc(label)}</button>`;
    if (playLevels) {
      const items = PLAY_LEVELS.filter(([k]) => D.levels[k]).map(([k, n]) => pill('data-level', k, n, S.level === k, D.levels[k].label));
      if (D.players && D.players.length) items.push(pill('data-level', 'players', 'Players', S.level === 'players', 'Each player\'s spot as the play: where he stands, which side, the setup with him'));
      $('[data-levels]').innerHTML = `<div class="iv-levels" role="group" aria-label="What a play is"><span class="lab">Read at</span>${items.join('')}</div>`;
    } else {
      const [list, depth] = levelSets.split(S.level);
      $('[data-levels]').innerHTML = `<div class="iv-levels" role="group" aria-label="Whose knowledge"><span class="lab">Signs</span>` +
        levelSets.lists.map(l => pill('data-list', l.key, cfg.listName ? cfg.listName(l, D) : l.name, l.key === list, cfg.listTip ? cfg.listTip(l, D) : l.tip || '')).join('') + '</div>' +
        `<div class="iv-levels" role="group" aria-label="How narrow"><span class="lab">Read at</span>` +
        levelSets.depths(list).map(d => pill('data-level', d.level, d.name, d.depth === depth, D.levels[d.level].label)).join('') + '</div>';
    }
    const H = playLevels ? (S.level === 'players' ? D.held_p : D.held) : (D.heldout_lists || {})[levelSets.split(S.level)[0]];
    $('[data-held]').innerHTML = heldCard(H, S.level === 'players' ? 'player signs' : '');
  }

  // ── the plays ──
  // the Players level counts only the players the report shows
  const shownJ = () => new Set(visible(D.players || []).map(p => p.j));
  const levelsShown = () => (S.level === 'players' ? Object.keys(D.levels).filter(k => D.levels[k].player != null && shownJ().has(D.levels[k].player) && (S.player < 0 || D.levels[k].player === S.player))
    : [S.level, `${S.level}_eco`].filter(k => D.levels[k]));
  function section(name, y, cls) {
    const L = D.levels[name], ids = M.idsOf(name, y), N = L.n || D.rounds.length, rows = M.playRows(name, y);
    const eco = name.endsWith('_eco'), part = eco && D.levels[name.slice(0, -4)] ? D.levels[name.slice(0, -4)].ys[y].size : 0, of = part || N;
    const key = `${name}|${y}`, all = ui.more.has(key), top = all ? rows : rows.slice(0, TOP_SIGNS);
    rows.forEach(r => underPlays.add(`${name}|${D.x[r.x].g}|${y}`));
    const won = ids.filter(i => D.rounds[i].won === true).length;
    // one line of facts: rounds, won, where it ended (each plant site's letter, an empty box no plant); the buys on hover
    const ends = M.ends(ids).map(e => `<span class="sym-in">${e.site === 'none' ? Y.noPlant() : Y.site(e.site, `${e.site} plant`)}<b class="num">${e.n}</b></span>`).join(' ');
    const buys = M.buys(ids).map(([b, k]) => `${k} ${b}`).join(', ');
    // a view whose section above already counts its plays (pushes, plan changes) leaves the count out here
    const count = cfg.section ? '' : `<b class="num">${ids.length}</b>&nbsp;of&nbsp;${of} rounds, `;
    const line = `<p class="pl-line" title="${esc(`${ids.length} of ${of} rounds; their buys: ${buys}`)}">${count}won&nbsp;<b class="num">${won}</b>${ends ? `, ${ends}` : ''}</p>`;
    const late = !rows.length ? M.hidden(name, y) : null;
    const empty = late ? `<p class="empty">${esc(M.emptyLine(late, name))}${late.kind === 'warn' ? ` <button type="button" data-setwarn="${Math.floor(Math.min(...late.late.map(r => r.lead)))}">Lower the warning to ${Math.floor(Math.min(...late.late.map(r => r.lead)))} s</button>`
      : late.kind === 'badge' ? ' <button type="button" data-weak>Show Weak</button>' : late.kind === 'type' ? ' <button type="button" data-alltypes>Every sign type</button>' : ''}</p>` : '';
    const narrow = all ? M.narrower(name, y) : [];
    const sortSel = all ? `<select data-sort aria-label="Sort the signs">${[['trust', 'Badge first'], ['lead', 'Most warning first'], ['p_yx', 'Sign, then play'], ['p_xy', 'Play had sign'], ['ho_up', 'Matches it showed in'], ['base', 'Normally']]
      .map(([k, n]) => `<option value="${k}"${S.sortKey === k ? ' selected' : ''}>${n}</option>`).join('')}</select>` : '';
    const signs = `<div class="signs">${sortSel}` + top.map(r => signRow(M, r, ui.open === r.id) + (ui.open === r.id ? signDetail(M, r, ui) : '')).join('') +
      (rows.length > TOP_SIGNS ? `<button type="button" class="iv-link more-signs" data-more="${esc(key)}" aria-expanded="${all}">${all ? 'Top signs only' : `All signs (${rows.length})`}</button>` : '') + empty +
      (narrow.length ? `<div class="narrow-box"><h4>Narrower setups a sign singles out</h4><ul>${narrow.map(n => `<li>${badgeCell(n.r.trust, null, null, D.badge_tips)} ${esc(n.text)}</li>`).join('')}</ul></div>` : '') + '</div>';
    const head = `<header class="pl-top"><div class="pl-id"><h3>${esc(part ? 'On an eco' : M.cap(L.ys[y].noun))}</h3>${line}</div>` +
      `<div class="pl-cm" data-cm="play|${esc(name)}|${y}"></div>${miniMap(M.standing(ids))}</header>`;
    return { n: top.length, html: `<section class="pl ${cls}" data-play="${esc(key)}">${head}${signs}</section>` };
  }
  function miniMap(st) {
    if (!st || !st.spots.length || !D.rpx) return '';
    const img = `url('/api/indicators-radar/${encodeURIComponent(D.map)}')`, show = v => (Math.abs(v - Math.round(v)) < 0.05 ? String(Math.round(v)) : v.toFixed(1));
    const top = st.spots.slice(0, 6);
    // a label goes left of its spot near the map's right edge, or when another spot sits close on its right, so a label
    // is neither cut off nor over another
    const left = s => s.px[0] > 0.62 * D.rpx || top.some(o => o !== s && o.px[0] > s.px[0] && o.px[0] - s.px[0] < 0.22 * D.rpx && Math.abs(o.px[1] - s.px[1]) < 0.06 * D.rpx);
    const spots = top.map(s => `<span class="spot${left(s) ? ' left' : ''}" style="--x:${(s.px[0] / D.rpx * 100).toFixed(1)}%;--y:${(s.px[1] / D.rpx * 100).toFixed(1)}%;--m:${Math.min(s.mean, 4).toFixed(2)}" ` +
      `title="${esc(`${s.name}: ${show(s.mean)} players on average, someone there in ${s.held} of ${st.n} rounds`)}"><span>${esc(s.name)} <b>${show(s.mean)}</b></span></span>`).join('');
    return `<figure class="mm" aria-label="${esc(`Where they stand when set: ${st.spots.slice(0, 3).map(s => `${show(s.mean)} ${s.name}`).join(', ')}`)}">` +
      `<div class="mm__heat" style="-webkit-mask-image:${img};mask-image:${img}"></div>${spots}</figure>`;
  }
  // where he stood when the team was set: his spots as short bars, the small ones counted, not listed
  function spotBars(areas) {
    const big = areas.filter(a => a.share >= 0.05), rest = areas.length - big.length;
    if (!big.length) return '';
    return `<ol class="pl-spots" aria-label="Where he stood when the team was set">${big.map(a => `<li><span>${esc(a.area)}</span>` +
      `<i style="--w:${(a.share * 100).toFixed(1)}%"></i><b class="num">${pct(a.share)}</b></li>`).join('')}` +
      `${rest ? `<li class="pl-spots__rest">${rest} more under 5%</li>` : ''}</ol>`;
  }
  function drawPlayers() {
    let n = 0;
    const kinds = D.player_kinds || [];
    const html = visible(D.players).filter(p => S.player < 0 || p.j === S.player).map(p => {
      const s = p.summary || {}, h = D.side === 'CT' && D.ct_holds ? D.ct_holds.players[p.id] : null;
      const main = h ? h.main : s.main, share = h ? (h.n ? h.main_k / h.n : 0) : (s.share || 0);
      const lede = h ? `${p.n} rounds · holds <b>${esc(main || '?')}</b> most, ${pct(share)} of his holds${h.main_k * 2 >= h.n ? '' : ', no fixed spot'}`
        : `${p.n} rounds · set up most in <b>${esc(main || '?')}</b>, ${pct(share)} of his rounds`;
      const empty = [];
      const body = kinds.map(([kind, title]) => {
        const name = `${kind}:${p.j}`, L = D.levels[name];
        if (!L) return '';
        const parts = M.plays(name).map(y => { const sct = section(name, y, 'quiet'); if (!sct.n) { empty.push(L.ys[y].noun); return ''; } n += sct.n; return sct.html; }).join('');
        return parts ? `<h3 class="pl-kind">${esc(title)}</h3>${parts}` : '';
      }).join('');
      // what was checked without a sign is a count, not a list (the list named every spot and setup he was in)
      const what = empty.length === 1 ? 'spot or setup' : `${empty.length} spots and setups`;
      const none = empty.length ? `<p class="empty">${body ? `No sign for his other ${what}.`
        : `No sign tells where he stands: none of his ${what} passes the filters.`}</p>` : '';
      return `<section class="pl-player"><header><h2>${esc(p.name)}${p.standin ? ' <span class="side-tag">stand-in</span>' : ''}</h2>` +
        `<p>${lede}${s.forward ? ` · up on the T side early in ${esc(s.forward)}` : ''}</p>${spotBars(s.areas || [])}</header>${body}${none}</section>`;
    }).join('');
    return { html, n };
  }
  function drawPlays() {
    underPlays.clear();
    if (S.level === 'players') return drawPlayers();
    const L = D.levels[S.level], eco = D.levels[`${S.level}_eco`];
    let n = 0;
    const ys = M.plays(S.level);
    const html = ys.map((y, i) => {
      const main = section(S.level, y, i === 0 && !cfg.section ? 'main' : L.ys[y].size * 10 < D.rounds.length ? 'quiet' : '');
      const split = eco && eco.ys[y] && eco.ys[y].size >= D.split_min ? section(`${S.level}_eco`, y, 'sub') : null;
      n += main.n + (split ? split.n : 0);
      return main.html + (split ? split.html : '');
    }).join('');
    return { html, n };
  }
  function drawHyps() {
    const box = $('[data-hyps]'), found = M.hyps.filter(h => h.found && M.passes(h, { badge: true, count: true, warn: true }) && !underPlays.has(`${h.level}|${D.x[h.x].g}|${h.y}`)), missing = M.hyps.filter(h => !h.found);
    box.hidden = !playLevels || !(found.length || missing.length);
    if (box.hidden) return;
    box.innerHTML = `<section class="pl quiet"><header class="pl-top"><div class="pl-id"><h3 title="${esc(D.hyp_note || '')}">Ideas to check on new demos</h3></div></header><div class="signs">` +
      M.order(found.slice()).map(r => signRow(M, r, ui.open === r.id) + (ui.open === r.id ? signDetail(M, r, ui) : '')).join('') +
      missing.map(h => `<p class="empty">When ${esc(h.words)}: too few rounds to test.</p>`).join('') + '</div></section>';
  }
  function paintComments() { C.paint(root); fs.comments(`(${C.count()})`); }
  function draw() {
    const out = drawPlays();
    $('[data-plays]').innerHTML = out.html;
    drawHyps();
    $('[data-shown]').textContent = `${plural(out.n, 'sign')} shown`;
    fs.update(M.counts(levelsShown()));
    paintComments();
    const ph = ui.open && root.querySelector(`[data-det="${CSS.escape(ui.open)}"] [data-rp]`);
    if (ph) slot.attach(ph);
    if (ui.open && !ph) { slot.clear(); }
    if (ui.open && ph) labelRound(ui.j);
  }
  // the opened sign's list in the replay, at round j
  function listOf(r) {
    if (ui.tab === 3) { const f = M.field(r); return f ? f.rounds : []; }
    return M.roundsOf(r, ui.tab, ui.only);
  }
  function labelRound(j) {
    const r = M.find(ui.open), box = root.querySelector(`[data-det="${CSS.escape(ui.open)}"] [data-rlab]`);
    if (!r || !box) return;
    const list = listOf(r), rd = list[j];
    C.label(box, rd ? Object.assign(M.info(r.id), ui.tab === 3 ? { field: true } : {}) : null, rd ? { key: rd.key, label: rd.label, x: rd.x } : null);
    root.querySelectorAll(`[data-det="${CSS.escape(ui.open)}"] table.rl tr`).forEach((tr, k) => tr.classList.toggle('on', k === j));
  }
  function play(j) {
    const r = M.find(ui.open);
    if (!r) return;
    ui.j = j;
    const list = listOf(r);
    if (!list.length) return;
    slot.show(`${r.id}|${ui.tab}|${ui.only ? ui.said : ''}`, list, Math.min(j, list.length - 1),
      { title: M.cap(D.x[r.x].w), sign: M.cap(D.x[r.x].w), sentence: ui.said || M.sentence(r), moment: D.moment.word }, i => { ui.j = i; labelRound(i); });
    const ph = root.querySelector(`[data-det="${CSS.escape(ui.open)}"] [data-rp]`);
    slot.attach(ph);
  }
  function openRow(id, tab = 0, only = null, said = '') {
    if (ui.open === id && !only && tab === ui.tab) { ui.open = ''; slot.clear(); draw(); return; }
    Object.assign(ui, { open: id, tab, j: 0, only, said });
    slot.clear();
    const r = M.find(id);
    if (r && !listOf(r).length && !only && tab === 0) ui.tab = M.lists(r).parts[1][1].length ? 1 : 2;
    draw();
    play(0);
    const row = root.querySelector(`.sr[data-id="${CSS.escape(id)}"]`);
    if (row) row.scrollIntoView({ block: 'nearest' });
  }

  // ── events ──
  const onClick = e => {
    if (C.onClick(e) || C.onLabelEvent(e)) return;
    const t = e.target;
    const q = s => t.closest(s);
    if (q('[data-level]')) { S.level = q('[data-level]').dataset.level; ui.open = ''; slot.clear(); drawLevels(); draw(); return; }
    if (q('[data-list]')) { S.level = levelSets.move(S.level, q('[data-list]').dataset.list); ui.open = ''; slot.clear(); drawLevels(); draw(); return; }
    if (q('[data-cm-dl]')) { C.download(q('[data-cm-dl]').dataset.cmDl); return; }
    if (q('[data-more]')) { const k = q('[data-more]').dataset.more; ui.more.has(k) ? ui.more.delete(k) : ui.more.add(k); draw(); return; }
    if (q('[data-setwarn]')) { S.minWarn = +q('[data-setwarn]').dataset.setwarn; fs.sync(); draw(); return; }
    if (q('[data-weak]')) { WEAK.forEach(g => S.badges.add(g)); fs.sync(); draw(); return; }
    if (q('[data-alltypes]')) { S.types.clear(); fs.sync(); draw(); return; }
    const dot = q('button[data-dot]');
    if (dot) {
      const r = M.find(dot.closest('.sr').dataset.id), m = +dot.dataset.dot, e2 = M.dots(r).find(d => d.m === m), mk = (D.matches[m] || {}).key;
      if (e2 && mk) openRow(r.id, e2.k ? 0 : 1, i => D.rounds[i].key.slice(0, D.rounds[i].key.lastIndexOf(':')) === mk, e2.words);
      return;
    }
    if (q('[data-tab]')) { ui.tab = +q('[data-tab]').dataset.tab; ui.only = null; ui.said = ''; draw(); play(0); return; }
    if (q('.det .iv-play')) { play(+q('.iv-play').dataset.j); return; }
    if (q('.det')) return;
    const row = q('.sr[data-id]');
    if (row) openRow(row.dataset.id);
  };
  const onKey = e => {
    const row = e.target.closest && e.target.closest('.sr[data-id]');
    if (row && (e.key === 'Enter' || e.key === ' ') && !e.target.closest('button')) { e.preventDefault(); openRow(row.dataset.id); return; }
    if (C.onKey(e)) { e.preventDefault(); return; }
    if (ui.open && e.key.toLowerCase() === 'n' && !e.target.closest('input, textarea, select')) { e.preventDefault(); play(ui.j + 1); }
  };
  const onChange = e => {
    if (e.target.matches('[data-sort]')) { S.sortKey = e.target.value; S.dir = e.target.value === 'base' ? 1 : -1; draw(); }
    if (e.target.matches('[data-cm-file]') && e.target.files[0]) { C.load(e.target.files[0]).then(msg => { $('[data-shown]').textContent = msg; }); e.target.value = ''; }
  };
  root.addEventListener('click', onClick);
  root.addEventListener('keydown', onKey);
  root.addEventListener('change', onChange);
  root.addEventListener('input', e => { if (C.onLabelEvent(e)) e.stopPropagation(); });
  document.addEventListener('click', C.onClick, true);

  drawLevels();
  draw();
  // the headless checks (Playwright): the view's state and model
  root.__iv = { M, S, ui, openRow, play, draw, C };
  return { dispose() { document.removeEventListener('click', C.onClick, true); C.close(); slot.clear(); if (sec && sec.dispose) sec.dispose(); cq.then(q => q.dispose()); } };
}

// the levels of a push or plan-change result as two choices: the list (whose knowledge) and the depth
function groupLevels(D) {
  const order = D.base_levels;
  const parse = k => { const m = k.match(/^(.*)_d(\d+)$/); return m ? [m[1], +m[2]] : [k, 0]; };
  const lists = [...new Set(order.map(k => parse(k)[0]))].map(key => ({ key, name: D.lists[key] || key }));
  const depths = list => order.filter(k => parse(k)[0] === list).map(k => ({ level: k, depth: parse(k)[1], name: (D.levels[k].label.split(': ')[1] || k).replace(/^./, c => c.toUpperCase()) }));
  return { lists, depths, split: parse,
    move: (level, list) => { const d = parse(level)[1], to = depths(list); return (to.find(x => x.depth === d) || to[0]).level; } };
}
