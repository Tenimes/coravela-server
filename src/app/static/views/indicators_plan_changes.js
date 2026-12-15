// Indicators, Change of plan (#/team/<id>/map/<map>/T/indicators/plan-changes; a CT result reads the same):
// on top every plan change of the side (the plan changes page's section, src/report/plan_changes_page.py), each
// playable in the replay from its moment, the change shaded; under it what comes before a change
// (indicators_common.js) in two lists: what the other side can see, and what the changing side knew, the other side's
// own moves among them (a CT grenade, a CT seen or heard on their site, the fog of war, an area lost): the triggers.
import { mountIndicators, matchCount } from './indicators_common.js';
import { esc } from '../components/badge.js';

const HOW = { setup: 'stacked there', 'set up': 'set up there', hit: 'hit there', worked: 'worked there' };
const BY = { team: '3 together', 'bomb carrier': 'the bomb carrier', hit: 'at the hit' };
const OTHER = { T: 'CT', CT: 'T' };
let view = null;

function section(D, { CV, slot }) {
  const P = D.section, rd = i => D.rounds[i], c = D.counts, T = P.side === 'T';
  const when = t => CV.moment(t);
  const say = ch => `${rd(ch.i).label}: ${ch.src} to ${ch.dst} at ${when(ch.t)} (${ch.kind})${ch.players.length ? `, ${ch.players.join(', ')}` : ''}`;
  let box = null, on = -1;
  const cols = T ? ['Round', 'Moment', 'From, to', 'Plan', 'How', 'Moved', 'Then', ''] : ['Round', 'Moment', 'From, to', 'Setup (A-Mid-B)', 'When', 'Players', 'The T hit', ''];
  const row = (ch, j) => {
    const mid = T ? `<td>${esc(ch.src)}, ${esc(HOW[ch.how] || ch.how)} ${ch.plan_t != null ? when(ch.plan_t) : ''}</td><td>${esc(ch.kind)}${ch.losses ? `, ${ch.losses} lost there` : ''}</td>` +
      `<td>${esc(BY[ch.by] || ch.by)}${ch.players.length ? ` (${esc(ch.players.join(', '))})` : ''}</td><td>${esc(ch.outcome)}</td>`
      : `<td class="num">${esc(ch.setup)}</td><td>${esc(ch.kind)}</td><td>${esc(ch.players.join(', '))}</td><td>${ch.hit_t != null ? `${esc(ch.hit_site)} at ${when(ch.hit_t)}` : 'no hit'}</td>`;
    return `<tr${j === on ? ' class="on"' : ''}><td>${esc(rd(ch.i).label)}</td><td class="num">${when(ch.t)}</td><td><b>${esc(ch.src)} to ${esc(ch.dst)}</b></td>${mid}` +
      `<td><button type="button" class="iv-play" data-cj="${j}">Play</button></td></tr>`;
  };
  // the finding and each kind of change against the other teams (plan_changes_page.versus_line: "words k of n v fk of
  // fn (verdict)", parted by semicolons), then every change folded
  const vs = String(P.versus || '').split('; ').map(x => x.match(/^(.*) (\d+) of (\d+) v (\d+) of (\d+) \((.*)\)$/)).filter(Boolean)
    .map(m => ({ words: m[1], k: +m[2], n: +m[3], fk: +m[4], fn: +m[5], verdict: m[6] }));
  const own = w => (w.verdict === 'more than other teams' ? ' own' : '');   // a finding above them (the questions' rule, plan_changes_page.versus_line)
  const all = vs[0];
  const finding = all ? `${esc(D.team)}'s plan changed in <b class="num">${all.k}</b>&nbsp;of&nbsp;${all.n} ${P.side} rounds, the other teams' in ` +
    `${all.fk}&nbsp;of&nbsp;${all.fn}: <span class="iv-vt${own(all)}">${esc(all.verdict)}</span>.` : `${esc(D.team)}'s plan changed in <b class="num">${c.changed}</b>&nbsp;of&nbsp;${c.rounds} ${P.side} rounds.`;
  const fig = w => `<tr><td>${esc(w.words.charAt(0).toUpperCase() + w.words.slice(1))}<span class="iv-vt${own(w)}">${esc(w.verdict)}</span></td><td class="num"><b>${w.k}</b></td><td class="num faint">${w.fk}</td></tr>`;
  const kinds = vs.slice(1).filter(w => w.k || w.fk);
  const html = `<section class="iv-sec" data-changes><h2 class="iv-find" title="${esc(P.lede)}">${finding}</h2>` +
    (kinds.length ? `<table class="iv-figs"><thead><tr><th>Kind</th><th class="num">${esc(D.team)} <span class="faint">of ${all ? all.n : c.rounds}</span></th><th class="num">Other teams <span class="faint">of ${all ? all.fn : c.field_rounds}</span></th></tr></thead><tbody>${kinds.map(fig).join('')}</tbody></table>` : '') +
    `<details class="iv-fold" data-fold="every"><summary>Every change<span>${P.changes.length}</span></summary>` +
    `<div class="tbl"><table><thead><tr>${cols.map(x => `<th${x === 'Moment' ? ' class="num"' : ''}>${esc(x)}</th>`).join('')}</tr></thead><tbody data-crows></tbody></table></div></details>` +
    '<div class="sec-rp"><div class="iv-rp" data-rp></div></div></section>';
  const draw = () => { box.querySelector('[data-crows]').innerHTML = P.changes.length ? P.changes.map(row).join('') : '<tr><td colspan="8" class="faint">No plan change found.</td></tr>'; };
  const rounds = P.changes.map(ch => { const key = rd(ch.i).key, at = key.lastIndexOf(':');
    return { demo: key.slice(0, at), round: +key.slice(at + 1), key, label: rd(ch.i).label, x: null, t0: ch.t, buy: rd(ch.i).buy, end: rd(ch.i).plant || 'none', won: rd(ch.i).won, marks: [{ t: ch.t, label: 'the change' }],
      highlights: ch.hl || [], span: [ch.t, Math.max(ch.t, ch.t1)], spanLabel: say(ch) }; });
  function play(j) {
    slot.show('changes', rounds, j, { title: 'Plan changes', sign: 'Plan changes', sentence: say(P.changes[j]), moment: 'the change' }, i => {
      on = i;
      box.querySelectorAll('[data-crows] tr').forEach((tr, k) => tr.classList.toggle('on', k === i));
    });
    slot.attach(box.querySelector('[data-rp]'));
  }
  return {
    html,
    bind(el) {
      box = el;
      draw();
      el.addEventListener('click', e => { const b = e.target.closest('[data-cj]'); if (b) play(+b.dataset.cj); });
      el.__changes = { count: () => P.changes.length, play };
    },
    dispose: () => slot.clear(),
  };
}

export async function render(el, ctx) {
  view = await mountIndicators(el, ctx, {
    kind: 'plan-changes', section,
    missing: 'The plan changes have not been computed for this team and map yet.',
    title: () => 'When the plan changes',
    lede: D => `${D.counts.rounds} ${D.side} rounds from ${matchCount(D)} matches.`,
    // the changing side's own list holds the other side's actions as triggers: its name says so, its tip lists them
    listName: (l, D) => (l.key === D.side.toLowerCase() ? `${l.name}, ${OTHER[D.side]} moves included` : l.name),
    listTip: (l, D) => (l.key === D.side.toLowerCase() ? `${OTHER[D.side]} moves they saw or heard, their fog of war, areas lost` : ''),
  });
}

export function dispose() {
  if (view) view.dispose();
  view = null;
}
