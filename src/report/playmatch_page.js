// The review page of play matching (inlined by playmatch_page.py after words.js, the replay's renderer and
// playmatch_player.js, which plays two occurrences side by side). A coach reads "openings" (a group), each named by
// where its players are when it ends (P.names), its "example round" (the centre) and its verdict against the other
// teams (words.js). v7: a node is a round's OPENING (freeze end to its split with the others); the slider
// picks a cut c (a minimum S) and the page shows Python's groups at it (group.py: centre groups, merged, above the
// chance threshold c(n)); the Plays view draws every group at the cut, biggest first, each with its statistic, c(n) and
// the chance groups expected: the plays above c(n), and greyed the groups under it (could be chance; "Only above
// chance" hides them); the Pairs view marks where the cut falls; the Rounds view lists a round's play;
// the Tree view draws each play's branches (tree.py: when its rounds part, the branch points). Two rounds are always
// played from their own match (an edge's alignment: both from freeze end, each shaded to its split); two rounds never
// matched are said to be so, not played as a match. Each play carries its badge against the field (field.py) and up
// to three field occurrences, each playable beside the play's centre.

// The groups at cut k (G: the result's groups) as one id per node: group g's nodes get g, every other node an id of
// its own after them.
function groupLabels(G, n, k) {
  const out = Int32Array.from({ length: n }, () => -1), at = (G.at || [])[k] || [];
  at.forEach(([c, members], g) => { out[c] = g; members.forEach(([j]) => { out[j] = g; }); });
  let next = at.length;
  for (let i = 0; i < n; i++) if (out[i] < 0) out[i] = next++;
  return out;
}

(function () {
  'use strict';
  if (typeof document === 'undefined') return;
  const P = JSON.parse(document.getElementById('pm-data').textContent);
  const $ = id => document.getElementById(id);
  const slider = $('cut'), value = $('cut-value'), copy = $('copy-cut'), summary = $('cut-summary');
  const groupsEl = $('groups'), mark = $('cutmark'), list = $('pairs'), seqEl = $('sequence'), roundPick = $('round-pick');
  const rows = [...list.querySelectorAll('li[data-s]')];
  const N = P.nodes.length;
  const node = i => ({ play: P.nodes[i][0], phase: P.nodes[i][1], t0: P.nodes[i][2], t1: P.nodes[i][3], n: P.nodes[i][4] });
  const fmt = s => s.toFixed(2);
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const duo = document.querySelector('.duo'), player = duo && (window.BRIEF_PLAYERS || []).find(p => p.setPane);
  const index = new Map(P.plays.map((p, i) => [p.key, i]));
  const FR = P.fr || {};
  const info = key => (index.has(key) ? P.plays[index.get(key)] : FR[key]);     // a team round, or a field example's
  const clock = (t, plant) => CV.moment(t, plant);                  // words.js: "1:42 left (13 s in)"
  const span = i => { const x = node(i), p = P.plays[x.play]; return `from ${clock(x.t0, p.pt)} for ${Math.max(0, x.t1 - x.t0).toFixed(0)} s`; };
  let picks = [], shade = [null, null];
  let minS = 0, labels = new Int32Array(N), cutK = -1;

  // the cuts the groups were built at, loosest first: the slider runs from the loosest to the tightest
  const H = P.G.cuts || [];
  const nearest = s => H.reduce((best, c, i) => (Math.abs(c - s) < Math.abs(H[best] - s) ? i : best), 0);
  let at = [];             // the groups at the cut: [centre, [[member, S to the centre, share], ...]]
  const fromHash = key => { const m = new RegExp(`${key}=([0-9a-z.]+)`).exec(location.hash); return m ? m[1] : null; };
  // any two nodes' best match: S (0 when never matched), q's shift against p, the reported utility distance
  const E = new Map(P.E.map(([p, q, s, sh, u]) => [p * N + q, [s, sh, u]]));
  const edge = (i, j) => (i < j ? E.get(i * N + j) : E.get(j * N + i));
  const sc = (i, j) => { const e = edge(i, j); return e ? e[0] : 0; };
  // the two rounds' occurrences of their match (the edge's alignment: from freeze end, each to its own split), or null
  const matchOcc = (i, j) => {
    const e = edge(i, j);
    if (!e) return null;
    const [ti, tj] = i < j ? [e[3], e[4]] : [e[4], e[3]];
    return [{ key: P.plays[node(i).play].key, start: 0, end: ti }, { key: P.plays[node(j).play].key, start: 0, end: tj }];
  };
  const shiftOf = (i, j) => { const e = edge(i, j); return !e ? null : i < j ? e[1] : -e[1]; };
  const signed = v => (Math.round(v) ? `${v > 0 ? '+' : '-'}${Math.abs(v).toFixed(0)} s` : '0 s');
  const median = v => { const s = [...v].sort((a, b) => a - b); return s.length ? s[(s.length - 1) >> 1] : null; };
  const nodesOf = new Map();
  for (let i = 0; i < N; i++) { const k = P.nodes[i][0]; if (!nodesOf.has(k)) nodesOf.set(k, []); nodesOf.get(k).push(i); }
  nodesOf.forEach(m => m.sort((i, j) => P.nodes[i][2] - P.nodes[j][2]));

  // "B 3 · A 1 · no plant 2": a count per value, most first
  function counts(vals) {
    const c = new Map();
    vals.forEach(v => c.set(v, (c.get(v) || 0) + 1));
    return [...c].sort((x, y) => y[1] - x[1]).map(([k, v]) => `${esc(k)} ${v}`).join(' · ');
  }
  const roundEnd = p => `round: ${p.rp ? `planted ${p.rp}` : 'no plant'}${p.won === true ? ', won' : p.won === false ? ', lost' : ''}`;
  function chip(i) {
    const p = P.plays[node(i).play];
    const tag = p.theirs ? ' <span class="tag" title="Its opening is closer to one of the other teams\' rounds than to any of this team\'s">like another team\'s</span>' : '';
    const title = esc(`${p.buy}; ${roundEnd(p)}`);
    const name = p.href ? `<a href="${esc(p.href)}" target="_blank" title="${title}">${esc(p.label)}</a>` : `<span title="${title}">${esc(p.label)}</span>`;
    return `${name} <span class="num faint">${span(i)}</span>${tag}`;
  }
  // a group from its centre (Python's, listed first; the members by S to it) out: its lowest and best pairs, the
  // members' shifts against the centre, the typical span (median start and end, on the round clock or since the plant)
  function spread(m) {
    const centre = m[0];
    // the weakest member (lowest S to the centre: listed last) with the centre; the best matched pair of the group
    const low = [centre, m[m.length - 1]];
    let best = [m[0], m[1]];
    m.forEach((i, x) => m.slice(x + 1).forEach(j => { if (sc(i, j) > sc(...best)) best = [i, j]; }));
    const others = m.filter(i => i !== centre);
    const rel = (i, k) => node(i)[k];
    const util = others.map(i => edge(centre, i)[2]).filter(u => u != null);
    return { centre, low, best, shifts: others.map(i => shiftOf(centre, i)), util,
      from: median(m.map(i => rel(i, 't0'))), to: median(m.map(i => rel(i, 't1'))),
      sorted: m };
  }
  function spanText(sp) {
    const lo = Math.round(Math.min(...sp.shifts)), hi = Math.round(Math.max(...sp.shifts));
    const when = `from ${clock(sp.from)} for ${Math.max(0, sp.to - sp.from).toFixed(0)} s`;
    return `<b>Typically ${when}</b> · timing against the example round ${lo === hi ? signed(lo) : `${signed(lo)} to ${signed(hi)}`}`;
  }
  const utilText = sp => (sp.util.length ? `grenades alike ${Math.round(100 * (1 - median(sp.util)))}% (typical, with the example round)` : 'no grenades');

  // the player: pane n gets node i, from its own start, its occurrence shaded
  const members = new Map(), stepAt = new Map();
  const lr = i => (player ? ['L', 'R'].map((s, n) => `<button type="button" class="lr" data-load="${i}" data-pane="${n}" ` +
    `title="Play it in the ${n ? 'right' : 'left'} pane">${s}</button>`).join('') : '');
  const occOf = i => { const x = node(i); return { key: P.plays[x.play].key, start: x.t0, end: x.t1 }; };
  function loadNode(n, i) {
    const o = occOf(i);
    shade[n] = o;
    player.setPane(n, o.key, o.start);
    sync();
    duo.scrollIntoView({ block: 'nearest' });
  }
  const loadOccs = (a, b) => { shade = [a, b]; player.setPane(0, a.key, a.start); player.setPane(1, b.key, b.start); sync(); duo.scrollIntoView({ block: 'nearest' }); };
  // two nodes from their own match; never matched: both from freeze end, unshaded, and the page says so
  const note = $('pm-note');
  function loadTwo(i, j) {
    const occ = matchOcc(i, j);
    if (note) note.textContent = occ ? '' : `${P.plays[node(i).play].label} and ${P.plays[node(j).play].label} were never matched (not alike enough to list): played from the start, not as a match.`;
    if (occ) { loadOccs(occ[0], occ[1]); return; }
    shade = [null, null];
    player.setPane(0, P.plays[node(i).play].key, 0); player.setPane(1, P.plays[node(j).play].key, 0);
    sync(); duo.scrollIntoView({ block: 'nearest' });
  }
  // each pane's occurrence, shaded on the seek bar (top: the left pane, bottom: the right); the shared clock counts
  // from each pane's own start, so both start at 0
  const bars = duo ? [0, 1].map(n => { const b = Object.assign(document.createElement('span'), { className: `segbar s${n}` }); duo.querySelector('.ctl').appendChild(b); return b; }) : [];
  function markSeg() {
    if (!bars.length || !player) return;
    const occ = player.occ(), scrub = duo.querySelector('.ctl input'), thumb = 8, w = scrub.offsetWidth - 2 * thumb;
    const x = t => scrub.offsetLeft + thumb + Math.max(0, Math.min(1, (t - player.lo) / Math.max(player.hi - player.lo, 1e-9))) * w;
    bars.forEach((b, n) => {
      const s = shade[n], o = occ[n];
      const on = s && o && o.key === s.key && Math.abs(o.start - s.start) < 0.05 && player.hi > player.lo;
      b.hidden = !on;
      if (!on) return;
      const len = s.end - s.start, p = info(s.key);
      Object.assign(b.style, { left: `${x(0)}px`, width: `${Math.max(2, x(len) - x(0))}px` });
      b.title = `${n ? 'Right' : 'Left'} pane's opening: from ${clock(s.start, p.pt)} for ${len.toFixed(0)} s`;
    });
  }
  // which nodes are in the panes now (after a pair, a pick or a play is loaded)
  function sync() {
    if (!player) return;
    const occ = player.occ();
    document.querySelectorAll('.chip[data-i]').forEach(c => {
      const o = occOf(+c.dataset.i);
      [0, 1].forEach(n => c.classList.toggle(`in-${n}`, !!occ[n] && occ[n].key === o.key && Math.abs(occ[n].start - o.start) < 0.05));
    });
    picks.forEach((sel, n) => { if (occ[n] && [...sel.options].some(x => x.value === occ[n].key)) sel.value = occ[n].key; });
    markSeg();
  }

  const share = new Map();     // a member's share of the group's other members it matches at the cut
  const toCentre = (sp, i) => (i === sp.centre ? '<span class="tag cen" title="The round with the most matches at this ' +
    'setting; every other round matches it">example round</span>' : `<span class="num dc" title="How alike it is to the example round (its match score); its timing ` +
    `against it; the share of the other rounds it matches at this setting">${fmt(sc(sp.centre, i))} ` +
    `${signed(shiftOf(sp.centre, i))} · ${Math.round(100 * share.get(i))}%</span>`);
  // group id -> its nodes, the centre first, then the members by S to it (alone: one node)
  function groupsAt() {
    const by = new Map();
    at.forEach(([c, members], g) => by.set(g, [c, ...members.map(([j]) => j)]));
    for (let i = 0; i < N; i++) if (!by.has(labels[i])) by.set(labels[i], [i]);
    return by;
  }
  // the group's badge against the field (field.py) at this cut, its two rates, and its field examples
  // a card's key: 'p' and its play (spans.ordered's order), or 'b' and its index among the groups under c(n)
  const fieldOf = key => (((P.G[key[0] === 'p' ? 'field' : 'field_below'] || [])[cutK] || [])[+key.slice(1)]) || null;
  const TIP = { theirs: `${P.team} does it clearly more often than the other teams did in the same matches, and that is unlikely to be chance`,
    standard: 'The other teams do it as often or more', shared: 'The other teams do it too, less often, but the gap could be chance',
    unclear: 'No other team does it, but it is too rare to tell from chance' };
  const pct = (k, n) => (n ? `${Math.round(100 * k / n)}% (${k} of ${n})` : '-');
  // how bunched an opening's rounds are: its matches, and how many of its rounds the two biggest hold
  function bunched(m) {
    const c = new Map();
    m.forEach(i => { const k = P.plays[node(i).play].key, d = k.slice(0, k.lastIndexOf(':')); c.set(d, (c.get(d) || 0) + 1); });
    const top = [...c.values()].sort((a, b) => b - a), two = (top[0] || 0) + (top[1] || 0);
    return `${m.length} rounds in ${c.size} match${c.size === 1 ? '' : 'es'}` + (c.size > 2 && two * 2 >= m.length ? `; ${two} of them in two matches` : '');
  }
  function fieldText(key) {
    const f = fieldOf(key);
    if (!f) return '';
    const ex = f.examples.map((e, n) => {
      const r = FR[e.key] || { label: e.key }, title = esc(`${r.buy}; ${roundEnd(r)}`);
      const name = r.href ? `<a href="${esc(r.href)}" target="_blank" title="${title}">${esc(r.label)}</a>` : `<span title="${title}">${esc(r.label)}</span>`;
      return `<span class="chip fld"><span class="tag">other team</span> ${name} <span class="num faint">from ${clock(e.t0, r.pt)} for ${Math.max(0, e.t1 - e.t0).toFixed(0)} s</span>` +
        `<span class="num dc" title="How alike it is to the example round (its match score); its timing against it; the share of the opening's other rounds it matches">${fmt(e.S)} ${signed(e.shift)} · ${Math.round(100 * e.share)}%</span>` +
        (player && player.has(e.key) ? `<button type="button" class="lr" data-field="${key},${n}" title="Play it beside the example round">Play</button>` : '') + '</span>';
    }).join('');
    return `<div class="field"><span class="badge b-${CV.verdictClass(f.label)}" title="${esc(`${TIP[f.label] || ''}. Checked within each match.`)}">${esc(CV.verdict(f.label))}</span> ` +
      `<span class="dim">${esc(P.team)} ${pct(f.team_hits, f.team_rounds)} · other teams ${pct(f.field_hits, f.field_rounds)}</span>` +
      `${ex ? `<div class="chips">${ex}</div>` : ''}</div>`;
  }
  // the play's chance test (null.py): its members' mean S to the centre against c(n), and the chance groups expected
  const statOf = g => (((P.G.stats || [])[cutK] || [])[g]) || null;
  const chanceText = (st, n) => (!st ? '' : `<p class="say chance" title="Rounds of the team that share no plan, matched the same way, give the line for ${n} rounds; fewer than ${P.chance_groups} groups that alike are expected by chance over all the rounds">` +
    `More alike than chance: by chance alone about <span class="num">${st.expected.toFixed(1)}</span> group${st.expected.toFixed(1) === '1.0' ? '' : 's'} of ${n} rounds this alike would turn up at this setting` +
    `${st.merged ? ` · takes in ${st.merged} smaller group${st.merged > 1 ? 's' : ''}` : ''}</p>`);
  const below = () => ((P.G.below || [])[cutK] || []);
  // every group at the cut, biggest first (of equal size the plays first): the plays above c(n) in play order
  // (Python's spans.ordered: by size, then earliest occurrence; group g is Play g + 1, as in the coach viewer and the
  // replay's spans), and greyed the groups under c(n), which could be chance
  function drawGroups(by) {
    const groups = [...by].filter(([, m]) => m.length > 1).sort((x, y) => x[0] - y[0]);
    const cards = [...groups.map(([g, m]) => ({ key: `p${g}`, m, st: statOf(g), name: `Opening ${g + 1}` })),
      ...below().map(([c, mem, st], j) => ({ key: `b${j}`, m: [c, ...mem.map(([y]) => y)], st, name: null }))];
    cards.sort((x, y) => y.m.length - x.m.length || (x.name ? 0 : 1) - (y.name ? 0 : 1));
    const covered = groups.reduce((s, [, m]) => s + m.length, 0), under = below();
    const t = median(rows.filter(r => +r.dataset.s >= minS - 1e-6).map(r => +r.dataset.len));
    const badges = new Map();
    groups.forEach(([g]) => { const f = fieldOf(`p${g}`); if (f) badges.set(f.label, (badges.get(f.label) || 0) + 1); });
    const many = groups.filter(([, m]) => m.length >= 3).length, pairs = groups.length - many;
    summary.textContent = (groups.length ? `${many} repeated opening${many === 1 ? '' : 's'} (3+ rounds) and ${pairs} look-alike pair${pairs === 1 ? '' : 's'}, ${covered} rounds` : 'No opening more alike than chance') +
      (under.length ? `; ${under.length} more group${under.length > 1 ? 's' : ''} over ${under.reduce((s, [, mem]) => s + 1 + mem.length, 0)} rounds could be chance` : '') +
      (t != null ? `; openings this alike part after about ${t.toFixed(0)} s` : '');
    const own = badges.get('theirs') || 0, vEl = $('pm-verdict');
    if (vEl) vEl.textContent = !groups.length ? '' : own ? `${own} of them ${own === 1 ? 'is' : 'are'} ${CV.verdict(2)} at this setting; every other one is also run by the other teams, or can't be told apart from them yet.`
      : `None is ${CV.verdict(2)}: every one is also run by the other teams, or can't be told apart from them yet.`;
    $('n-plays').textContent = groups.length;
    groupsEl.innerHTML = (cards.length ? '' : '<li class="empty faint">No two rounds this alike at this setting.</li>') +
      (cards.length && !groups.length ? '<li class="empty faint above-only">At this setting every group could be chance.</li>' : '') +
      cards.map(card).join('');
    bindButtons(groupsEl);
  }
  function card({ key, m: m0, st, name }) {
    const sp = spread(m0), m = sp.sorted, pl = m.map(i => P.plays[node(i).play]);
    const won = pl.filter(p => p.won === true).length, lost = pl.filter(p => p.won === false).length;
    const buttons = !player ? '' : `<button type="button" class="btn" data-two="${sp.low.join(',')}" title="Play the example round ` +
      `with the round least like it">Check weakest</button>` +
      `<button type="button" class="btn" data-two="${sp.best.join(',')}">Play best two</button>` +
      (m.length > 2 ? `<button type="button" class="btn" data-step="${key}" title="Play the example round with the next round, from the closest out">Next round</button>` : '');
    members.set(key, m);
    const route = (P.names || [])[sp.centre] || '';
    const title = name ? `<b class="pn">${esc(route || name)}</b> <span class="faint">(${name})</span>` : `<b class="pn">${esc(route || 'Group')}</b> <span class="chance-tag faint" title="Its rounds are not more alike than chance would make them at this setting">could be chance</span>`;
    return `<li class="grp${name ? '' : ' below'}" data-g="${key}"><div class="gh"><span class="k num">${m.length}</span><span class="facts">` +
      `${title} <span class="tag">${m.length === 2 ? 'look-alike pair' : 'opening'}</span> ${spanText(sp)}<br>` +
      `<span class="faint">${esc(bunched(m))}</span><br>` +
      `Rounds ended: ${counts(pl.map(p => p.rp || 'no plant'))} · won ${won}, lost ${lost} · ` +
      `<span class="faint">${counts(pl.map(p => p.buy))} · ${utilText(sp)} (not scored)</span></span>${buttons}</div>` +
      `${chanceText(st, m.length)}${fieldText(key)}<div class="chips">${m.map(i => `<span class="chip" data-i="${i}">${chip(i)}${toCentre(sp, i)}${lr(i)}</span>`).join('')}</div></li>`;
  }
  function bindButtons(root) {
    root.querySelectorAll('[data-load]').forEach(b => { b.onclick = () => loadNode(+b.dataset.pane, +b.dataset.load); });
    root.querySelectorAll('[data-two]').forEach(b => { b.onclick = () => loadTwo(...b.dataset.two.split(',').map(Number)); });
    root.querySelectorAll('[data-field]').forEach(b => {
      b.onclick = () => {
        const [g, n] = b.dataset.field.split(','), e = fieldOf(g).examples[+n];
        loadOccs(occOf(members.get(g)[0]), { key: e.key, start: e.t0, end: e.t1 });
      };
    });
    root.querySelectorAll('[data-step]').forEach(b => {
      b.onclick = () => {
        const g = b.dataset.step, m = members.get(g), k = (stepAt.get(g) || 0) % (m.length - 1);
        stepAt.set(g, k + 1);
        loadTwo(m[0], m[k + 1]);             // the centre with each member in turn: every member has its match with it
      };
    });
  }
  // a round's own view: its sequence of plays, the stretches in a play at this cut in time order, each with the
  // play's other rounds; under them the round's other matched stretches (alone at this cut), each with its best match
  function drawRound(by) {
    const k = index.get(roundPick.value), mine = nodesOf.get(k) || [];
    const head = i => { const x = node(i); return `<span class="chip" data-i="${i}"><span class="tag">opening</span> ` +
      `<b class="num">${span(i)}</b> <span class="faint">(${(x.t1 - x.t0).toFixed(0)} s, matched ${x.n} time${x.n > 1 ? 's' : ''})</span>${lr(i)}</span>`; };
    const grouped = mine.filter(i => by.get(labels[i]).length > 1), alone = mine.filter(i => by.get(labels[i]).length === 1);
    const inPlay = grouped.map(i => {
      const others = by.get(labels[i]).filter(j => j !== i).sort((a, b) => sc(i, b) - sc(i, a));
      return `<li class="grp"><div class="gh">${head(i)}</div><p class="say">In Opening ${labels[i] + 1} (${others.length + 1}) at this setting with ` +
        `${others.map(j => `<span class="chip" data-i="${j}">${chip(j)}<span class="num dc">${fmt(sc(i, j))} ${signed(shiftOf(i, j))}</span>${lr(j)}</span>`).join(' ')}` +
        `${player ? ` <button type="button" class="btn" data-two="${i},${others[0]}">Play with its closest</button>` : ''}</p></li>`;
    });
    const rest = alone.map(i => {
      const best = bestMatch(i);
      return `<li class="grp"><div class="gh">${head(i)}</div><p class="say faint">Most alike (score ${fmt(sc(i, best))}): ` +
        `<span class="chip" data-i="${best}">${chip(best)}${lr(best)}</span>${player ? ` <button type="button" class="btn" data-two="${i},${best}">Play the two</button>` : ''}</p></li>`;
    });
    $('n-rounds').textContent = grouped.length;
    seqEl.innerHTML = !mine.length ? '<li class="empty faint">No other round has an opening like this one.</li>'
      : `<li class="faint seqhead">${grouped.length ? `In ${grouped.length} opening${grouped.length > 1 ? 's' : ''} at this setting, in time order.` : 'In no repeated opening at this setting.'}</li>` +
        inPlay.join('') + (rest.length ? `<li><details class="rest"><summary class="faint">${rest.length} more look-alike${rest.length > 1 ? 's' : ''}, alone at this setting</summary>` +
        `<ol class="groups">${rest.join('')}</ol></details></li>` : '');
    bindButtons(seqEl);
    sync();
  }
  // a node's best match (every node has one: it comes from a match)
  const partners = new Map();
  E.forEach((_, key) => { const p = Math.floor(key / N), q = key % N; [[p, q], [q, p]].forEach(([x, y]) => { if (!partners.has(x)) partners.set(x, []); partners.get(x).push(y); }); });
  const bestMatch = i => (partners.get(i) || []).reduce((b, j) => (b == null || sc(i, j) > sc(i, b) ? j : b), null);

  // the Tree view (tree.py): per play its branches, when the rounds part and how they ended; a branch point plays a
  // round of each of its first two branches side by side from freeze end
  const nodeOfRound = new Map();
  for (let i = 0; i < N; i++) nodeOfRound.set(P.nodes[i][0], i);
  const roundChip = r => { const i = nodeOfRound.get(r); return i == null ? esc(P.plays[r].label) : chip(i); };
  function drawTree() {
    const el = $('tree'), T = ((P.G.tree || [])[cutK] || []);
    $('n-tree').textContent = T.filter(x => x.children.length).length;
    if (!T.length) { el.innerHTML = '<li class="empty faint">No opening more alike than chance at this setting: nothing to branch.</li>'; return; }
    const at = t => clock(t);
    const ended = rs => counts(rs.map(r => P.plays[r].rp || 'no plant'));
    const draw = x => {
      const kids = x.children.map(c => T[c]);
      const head = kids.length ? `together until <b class="num">${at(x.t)}</b>, then ${kids.length} branches` : `together until <b class="num">${at(x.t)}</b>`;
      const left = x.left.length ? `<p class="say faint">Leave on their own: ${x.left.map(([r, t]) => `<span class="chip">${roundChip(r)} <span class="num faint">at ${Math.floor(t)} s in</span></span>`).join(' ')}</p>` : '';
      const play = kids.length > 1 && player ? ` <button type="button" class="btn" data-branch="${x.id}" title="A round of each of the first two branches, side by side from the start">Play the branches</button>` : '';
      return `<li class="br${x.parent == null ? ' root' : ''}"><div class="gh"><span class="k num">${x.rounds.length}</span><span class="facts">` +
        `${x.parent == null ? `<b class="pn">Opening ${x.group + 1}</b> ` : ''}${head} · rounds ended: ${ended(x.rounds)}</span>${play}</div>${left}` +
        `${kids.length ? `<ol class="tree">${kids.map(draw).join('')}</ol>` : ''}</li>`;
    };
    el.innerHTML = T.filter(x => x.parent == null).map(draw).join('');
    el.querySelectorAll('[data-branch]').forEach(b => { b.onclick = () => playBranch(T[+b.dataset.branch], T); });
  }
  // the pair of rounds from the first two branches with the best match between them (its alignment); none matched:
  // their first rounds from freeze end, said so
  function playBranch(x, T) {
    const [A, B] = x.children.slice(0, 2).map(c => T[c].rounds.map(r => nodeOfRound.get(r)).filter(i => i != null));
    let best = null;
    A.forEach(i => B.forEach(j => { if (edge(i, j) && (!best || sc(i, j) > sc(...best))) best = [i, j]; }));
    loadTwo(...(best || [A[0], B[0]]));
  }

  function update() {
    const k = +slider.value, c = H[k];
    minS = c != null ? c : Infinity;
    value.textContent = c != null ? fmt(minS) : '-';
    at = c != null ? P.G.at[k] : [];
    cutK = c != null ? k : -1;
    labels = groupLabels(P.G, N, c != null ? k : -1);
    share.clear();
    [...at, ...below()].forEach(([, members]) => members.forEach(([j, , f]) => share.set(j, f)));
    const by = groupsAt();
    drawGroups(by);
    drawRound(by);
    drawTree();
    const at0 = rows.findIndex(r => +r.dataset.s < minS - 1e-6);
    list.insertBefore(mark, at0 < 0 ? null : rows[at0]);
    const above = at0 < 0 ? rows.length : at0;
    $('n-pairs').textContent = rows.length;
    mark.querySelector('span').textContent = `At this setting: ${above} pair${above === 1 ? '' : 's'} above count as alike`;
    rows.forEach(r => r.classList.toggle('joined', +r.dataset.na >= 0 && labels[+r.dataset.na] === labels[+r.dataset.nb]));
    history.replaceState(null, '', `#cut=${value.textContent}`);
  }
  // "Only above chance": hide the greyed groups (a class on the list, so the slider keeps it)
  const onlyAbove = $('only-above');
  if (onlyAbove) onlyAbove.onchange = () => groupsEl.classList.toggle('only-above', onlyAbove.checked);
  slider.max = Math.max(0, H.length - 1);
  slider.disabled = H.length < 2;
  slider.oninput = update;

  function copyText(text, done, what) {
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(done, () => fallback(text, done, what));
    else fallback(text, done, what);
  }
  copy.onclick = () => copyText(fmt(minS), () => { copy.textContent = 'Copied'; setTimeout(() => { copy.textContent = 'Copy setting'; }, 1200); }, 'The setting');
  function fallback(text, done, what) {      // file:// pages have no clipboard API in some browsers
    const ta = document.createElement('textarea');
    ta.value = text; document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); done(); } catch (e) { prompt(what, text); }
    ta.remove();
  }

  document.querySelectorAll('[data-tab]').forEach(b => {
    b.onclick = () => document.querySelectorAll('[data-tab]').forEach(x => {
      x.classList.toggle('on', x === b);
      $(`${x.dataset.tab}-view`).hidden = x !== b;
    });
  });
  // the rounds (demo, then round): the Rounds view's picker, and one under each pane (a round from freeze end)
  const num = k => +k.slice(k.lastIndexOf(':') + 1);
  const keys = [...index.keys()].sort((a, b) => a.slice(0, a.lastIndexOf(':')).localeCompare(b.slice(0, b.lastIndexOf(':'))) || num(a) - num(b));
  const demos = new Map();
  keys.forEach(k => { const d = P.plays[index.get(k)].label.replace(/ R\d+$/, ''); if (!demos.has(d)) demos.set(d, []); demos.get(d).push(k); });
  const opts = [...demos].map(([d, ks]) => `<optgroup label="${esc(d)}">${ks.map(k => `<option value="${esc(k)}">R${num(k)} (${(nodesOf.get(index.get(k)) || []).length})</option>`).join('')}</optgroup>`).join('');
  roundPick.innerHTML = opts;
  roundPick.value = keys.reduce((b, k) => ((nodesOf.get(index.get(k)) || []).length > (nodesOf.get(index.get(b)) || []).length ? k : b), keys[0]);
  roundPick.onchange = () => drawRound(groupsAt());
  if (duo && player) {
    picks = [...duo.querySelectorAll('.pane')].map((pane, n) => {
      const sel = document.createElement('select');
      sel.className = 'pick'; sel.setAttribute('aria-label', `Round in pane ${n + 1}`);
      sel.innerHTML = opts;
      sel.onchange = () => {
        const k = index.get(sel.value);
        shade[n] = null;
        player.setPane(n, sel.value, P.plays[k].t0);
        roundPick.value = sel.value;
        drawRound(groupsAt());
      };
      pane.appendChild(sel);
      return sel;
    });
    rows.forEach(r => r.addEventListener('click', () => { const occ = JSON.parse(r.dataset.pair); shade = [occ[0], occ[1]]; setTimeout(sync); }));
    const first = rows.find(r => r.classList.contains('playable'));
    if (first) { const occ = JSON.parse(first.dataset.pair); shade = [occ[0], occ[1]]; }
    window.addEventListener('resize', markSeg);
  }

  const hashCut = fromHash('cut');
  slider.value = nearest(hashCut !== null && !isNaN(+hashCut) ? +hashCut : P.cut0);
  update();
  // the headless check reads them
  // the Label view (playmatch_label.js) shades its pair's occurrences and copies its labels through these
  window.PLAYMATCH = { minS: () => minS, labels: () => [...labels], groupLabels, score: sc, shift: shiftOf, node, copyText, matchOcc,
    shade: occ => { shade = [occ[0], occ[1]]; setTimeout(sync); } };
})();
