// Indicators, Pushing (#/team/<id>/map/<map>/CT/indicators/pushing): the team's CT pushes into T territory. On top
// the pushes themselves (the ct_pushes page's section, src/report/ct_pushes_page.py): how often, where against the
// other teams (a row filters the list), every push playable in the replay from just before it, the push shaded and
// labelled there (did it really happen). Under it the signs before a push (indicators_common.js), in two lists: what
// the Ts can see before it, what the CTs knew right before; any push, the area, the exact region.
import { mountIndicators, matchCount } from './indicators_common.js';
import { esc } from '../components/badge.js';

const SPOT = { take: 'early take', off: 'off a held spot', both: 'both' };
let view = null;

function section(D, { CV, C, slot }) {
  const P = D.section, rd = i => D.rounds[i], c = D.counts, n = c.rounds || 1;
  const when = t => CV.moment(t), pc = (k, m) => (m ? `${Math.round(k / m * 100)}%` : '');
  const sideOf = r => { const s = P.regions[r] || 'contested'; return s === 'contested' ? s : `${s} ground`; };
  const place = (area, region) => `${esc(region)}${area !== region ? ` <span class="faint">${esc(area)}</span>` : ''}<span class="side-tag">${sideOf(region)}</span>`;
  const line = p => `${rd(p.i).label} ${when(p.t0)}: ${p.players.join(', ')} from ${p.from_region} into ${p.to_region} (${p.to}), ${p.kind}, ${p.outcome}${p.retreated ? ', retreated' : ''}`;
  const S = { filter: '', j: -1 };
  let shown = [], box = null;
  const areas = [...new Set(P.pushes.map(p => p.to))].sort();
  const options = '<option value="">Every push</option>' + areas.map(a => `<option value="a|${esc(a)}">Into the ${esc(a)} area</option>` +
    [...new Set(P.pushes.filter(p => p.to === a).map(p => p.to_region))].sort().map(r => `<option value="r|${esc(r)}">&nbsp;&nbsp;into ${esc(r)}</option>`).join('')).join('') +
    '<option value="k|solo">Solo</option><option value="k|group">Group</option><option value="s|take">Early takes</option><option value="s|off">Pushes off a held spot</option>';
  const keep = p => { const [k, v] = S.filter.split('|'); return !S.filter || (k === 'a' ? p.to === v : k === 'r' ? p.to_region === v : k === 'k' ? p.kind === v : p.sk === v || p.sk === 'both'); };
  // the finding (any push against the other teams), then each area they push into, most first; the regions inside
  // the areas and every push folded
  const any = P.versus.find(w => w.path.length === 1), areaRows = P.versus.filter(w => w.path.length === 2 && w.k).sort((x, y) => y.k - x.k);
  const own = w => (w.own ? ' own' : '');   // the coach's questions' rule (ct_pushes_page.versus_rows): a finding above the other teams
  const finding = any ? `${esc(D.team)} push into T territory in <b class="num">${any.k}</b>&nbsp;of&nbsp;${any.n} CT rounds, ` +
    `the other teams in ${any.fk}&nbsp;of&nbsp;${any.fn}: <span class="iv-vt${own(any)}">${esc(any.verdict)}</span>.` : `${esc(D.team)} never push into T territory.`;
  const fig = w => `<tr><td>${esc(w.path[1])}<span class="iv-vt${own(w)}">${esc(w.verdict)}</span></td><td class="num"><b>${w.k}</b>&nbsp;of&nbsp;${w.n}</td><td class="num faint">${w.fk}&nbsp;of&nbsp;${w.fn}</td>` +
    `<td><button type="button" class="iv-play" data-pf="a|${esc(w.path[1])}">Show</button></td></tr>`;
  const figs = areaRows;
  // a region the same as its area says nothing new
  const regionRows = () => P.versus.filter(w => w.path.length === 3 && w.k && !(w.path[2] === w.path[1] && areaRows.some(a => a.path[1] === w.path[1] && a.k === w.k)))
    .sort((x, y) => y.k - x.k);
  const html = `<section class="iv-sec" data-pushes><h2 class="iv-find" title="${esc(P.lede)}">${finding}</h2>` +
    (figs.length ? `<table class="iv-figs"><thead><tr><th>Into</th><th class="num">${esc(D.team)}</th><th class="num">Other teams</th><th></th></tr></thead><tbody>${figs.map(fig).join('')}</tbody></table>` : '') +
    `<details class="iv-fold" data-fold="where"><summary>Every region<span>${regionRows().length}</span></summary>` +
    '<div class="tbl"><table><thead><tr><th>Into</th><th class="num">' + esc(D.team) + '</th><th class="num">Other teams</th><th>Verdict</th><th></th></tr></thead><tbody data-vs></tbody></table></div></details>' +
    `<details class="iv-fold" data-fold="every"><summary>Every push<span data-pshown></span></summary>` +
    `<div class="sec-tools"><select data-pfilter aria-label="Which pushes">${options}</select></div>` +
    '<div class="tbl"><table><thead><tr><th>Round</th><th class="num">Start</th><th>Players</th><th>From</th><th>To</th><th>Kind</th><th>Spot</th><th>Outcome</th><th>Back</th><th class="num">Depth</th><th></th></tr></thead><tbody data-prows></tbody></table></div></details>' +
    '<div class="sec-rp"><div class="iv-rp" data-rp></div><div class="rlab" data-rlab hidden></div></div></section>';
  function draw() {
    shown = P.pushes.filter(keep);
    box.querySelector('[data-prows]').innerHTML = shown.length ? shown.map((p, j) => `<tr${j === S.j ? ' class="on"' : ''}><td>${esc(rd(p.i).label)}</td><td class="num">${when(p.t0)}</td>` +
      `<td>${esc(p.players.join(', '))}</td><td>${place(p.from, p.from_region)}</td><td><b>${place(p.to, p.to_region)}</b></td><td>${esc(p.kind)}</td>` +
      `<td>${esc(SPOT[p.sk] || '')}</td><td>${esc(p.outcome)}</td><td>${p.retreated ? 'yes' : 'no'}</td><td class="num">${CV.metres(p.depth)}</td>` +
      `<td><button type="button" class="iv-play" data-pj="${j}">Play</button></td></tr>`).join('') : '<tr><td colspan="11" class="faint">No push here.</td></tr>';
    box.querySelector('[data-pshown]').textContent = `${shown.length} pushes in ${new Set(shown.map(p => p.i)).size} rounds`;
    box.querySelector('[data-vs]').innerHTML = regionRows().map(w => {
      const d = w.path.length - 1, f = d === 1 ? `a|${w.path[1]}` : d === 2 ? `r|${w.path[2]}` : '';
      return `<tr class="${S.filter === f ? 'on' : ''}"><td>${esc(w.path[2])} <span class="faint">${esc(w.path[1])}</span></td>` +
        `<td class="num">${w.k}&nbsp;of&nbsp;${w.n} <span class="faint">${pc(w.k, w.n)}</span></td><td class="num">${w.fk}&nbsp;of&nbsp;${w.fn} <span class="faint">${pc(w.fk, w.fn)}</span></td>` +
        `<td class="vt${own(w)}">${esc(w.verdict)}</td><td>${w.k ? `<button type="button" class="iv-play" data-pf="${esc(f)}">Show</button>` : ''}</td></tr>`;
    }).join('');
  }
  // a push's round label asks of this push: one key per push (its region and start), as on the HTML page
  const info = p => ({ kind: 'round', side: 'CT', level: 'pushes', level_label: 'The pushes found', play: line(p), play_raw: `${p.to_region} @ ${p.t0}`,
    sign: 'the push', sentence: line(p), numbers: {} });
  function play(j) {
    S.j = j;
    const rounds = shown.map(q => { const key = rd(q.i).key, at = key.lastIndexOf(':');
      return { demo: key.slice(0, at), round: +key.slice(at + 1), key, label: rd(q.i).label, x: null, t0: q.t0, buy: rd(q.i).buy, end: rd(q.i).plant || 'none', won: rd(q.i).won, subj: q.players,
        marks: [{ t: q.t0, label: 'the push' }], highlights: q.hl || [], span: [q.t0, q.t1], spanLabel: line(q),
        places: [q.from_region, q.to_region] }; });
    slot.show(`pushes|${S.filter}`, rounds, j, { title: 'The push', sign: 'the push', sentence: line(shown[j]), moment: 'the push' }, i => {
      S.j = i;
      box.querySelectorAll('[data-prows] tr').forEach((tr, k) => tr.classList.toggle('on', k === i));
      if (shown[i]) C.label(box.querySelector('[data-rlab]'), info(shown[i]), { key: rounds[i].key, label: rounds[i].label, x: null });
    });
    slot.attach(box.querySelector('[data-rp]'));
  }
  return {
    html,
    bind(el) {
      box = el;
      draw();
      el.addEventListener('click', e => {
        const f = e.target.closest('[data-pf]'), b = e.target.closest('[data-pj]');
        if (f) { S.filter = f.dataset.pf; S.j = -1; el.querySelector('[data-pfilter]').value = S.filter; draw(); el.querySelector('[data-fold="every"]').open = true; return; }
        if (b) play(+b.dataset.pj);
      });
      el.addEventListener('input', e => { if (e.target.matches('[data-pfilter]')) { S.filter = e.target.value; S.j = -1; draw(); } });
      el.__pushes = { count: () => shown.length, play, filter: v => { S.filter = v; el.querySelector('[data-pfilter]').value = v; draw(); } };
    },
    dispose: () => slot.clear(),
  };
}

export async function render(el, ctx) {
  view = await mountIndicators(el, ctx, {
    kind: 'pushing', regions: true, section,
    missing: 'The CT pushes have not been computed for this team and map yet.',
    title: () => 'What comes before their pushes',
    lede: D => `${D.counts.rounds} CT rounds from ${matchCount(D)} matches.`,
  });
}

export function dispose() {
  if (view) view.dispose();
  view = null;
}
