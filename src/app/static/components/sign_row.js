// One sign as a row of the Indicators tabs. Closed, it is one line: the badge, the sign in words, k of n and the
// warning (a comment slot at the end). Opened, the row grows a second line with the rate to expect against normally,
// a dot per match it showed in (a click plays that match's rounds), the other teams and the captions; below the row
// its full sentence and facts, the lists of its rounds with the replay (the view mounts it into `.iv-rp`) and the
// round's labels, then why behind a fold: the luck check, the general-to-specific tree, what tells its rounds apart,
// the other teams. `M` is the view's model (views/indicators_model.js).
import { esc, badgeCell, absenceTag, verdictTag } from './badge.js';
import { buy, ending, iconize } from './symbol.js';

function others(M, r) {
  if (r.f_label == null) return '';
  const tip = r.f_nx ? `The other teams: ${r.f_k} of ${r.f_nx} rounds with the sign were this play (${Math.round((r.f_pyx || 0) * 100)}%). ${M.CV.rule}` : M.CV.rule;
  return `<span class="sr__o">${esc(r.f_nx ? `Other teams ${r.f_k} of ${r.f_nx}` : 'The other teams never show it')}` +
    `${verdictTag(M.CV.verdict(r.f_label), M.CV.verdictClass(r.f_label), tip)}</span>`;
}
function meter(M, r) {
  const e = Math.round(r.s_hat * 100), b = Math.round(r.base * 100);
  return `<div class="sr__m" title="${esc(M.expectTip(r))}"><div class="meter" style="--e:${e}%;--b:${b}%" role="img" aria-label="expect ${e}% in new matches, normally ${b}%"><i></i><u></u></div>` +
    `<span class="cap">expect ${e}%, normally ${b}%${M.thin(r) ? `; its own ${Math.round(r.p_yx * 100)}% overstates it` : ''}</span></div>`;
}
function held(M, r) {
  const h = M.heldWords(r), d = M.dots(r), again = M.foundAgain(r);
  const dots = d.map(e => `<button type="button" class="o${e.o}${e.lean ? ' lean' : ''}" data-dot="${e.m}" title="${esc(`${e.words} Click to watch them.`)}" aria-label="${esc(e.words)}"></button>`).join('');
  return `<div class="sr__h${h.shaky ? ' shaky' : ''}" title="${esc(h.tip)}">${dots ? `<div class="held">${dots}</div>` : ''}` +
    `<span class="cap">showed in ${r.ho_up} of ${r.ho_m} match${r.ho_m === 1 ? '' : 'es'}${again ? `, ${esc(again)}` : ''}${h.lean ? `; ${esc(h.lean)}` : ''}</span></div>`;
}
function warn(M, r) {
  return M.D.x[r.x].pre ? '<span class="sr__t" title="known before the round starts">before the round</span>'
    : `<span class="sr__t" title="${esc(`before ${M.D.moment.word}`)}">${Math.round(r.lead)}&nbsp;s</span>`;
}

export function signRow(M, r, open) {
  const x = M.D.x[r.x], noun = M.D.levels[r.level].ys[r.y].noun;
  const more = open ? `<div class="sr__more">${meter(M, r)}${held(M, r)}${others(M, r)}</div>` : '';
  return `<div class="sr t${M.shownTrust(r)}${r.parent >= 0 ? ' narrow' : ''}" data-id="${esc(r.id)}" role="button" tabindex="0" aria-expanded="${open}">` +
    `<span class="sr__b">${badgeCell(r.trust, M.coachOf(r), open ? M.record(r) : null, M.D.badge_tips)}</span>` +
    `<span class="sr__w">${iconize(esc(M.cap(x.w)))}${x.ng ? absenceTag() : ''}</span>` +
    `<span class="sr__k num" title="${esc(`then ${noun}; it had the sign in ${r.k} of ${r.ny}`)}">${r.k}<span>&nbsp;of&nbsp;${r.nx}</span></span>` +
    `${warn(M, r)}<span class="cm-slot" data-cm="${esc(r.id)}"></span>${more}</div>`;
}

// the opened sign; `ui`: {tab, j} the list and round the replay shows
export function signDetail(M, r, ui) {
  // the sentence already says k of n and normally: the facts add only what it does not
  const facts = M.facts(r).filter(([k]) => k !== 'Normally').map(([k, v, sub, bad]) => `<div${bad ? ' class="bad"' : ''}><dt>${esc(k)}</dt><dd><b>${esc(v)}</b>${esc(sub)}</dd></div>`).join('');
  const t = M.tree(r), apart = M.apart(r), fld = M.field(r), parts = M.lists(r).parts;
  const item = (x, cls, lvl) => `<li class="${cls}">${lvl ? `<span class="lvl">${lvl}</span>` : ''}${badgeCell(x.trust, null, null, M.D.badge_tips)} ` +
    `${iconize(esc(M.cap(M.D.x[x.x].w)))} <span class="faint">${x.k} of ${x.nx} (${Math.round(x.p_yx * 100)}%), normally ${Math.round(x.base * 100)}%</span></li>`;
  const tree = t ? `<div><h4>From the general to the specific</h4><ul class="tree">${t.up.map(p => item(p, 'anc', 'More general')).join('')}` +
    `<li class="self">${iconize(esc(M.cap(M.D.x[r.x].w)))} <span class="faint">${r.k} of ${r.nx}, normally ${Math.round(r.base * 100)}%</span></li>` +
    `${t.kids.map(k => item(k.r, k.faded ? 'kid faded' : 'kid', 'Narrower')).join('')}</ul></div>` : '';
  const tabs = parts.map(([name, ids], k) => `<button type="button" class="iv-pill${ui.tab === k ? ' on' : ''}" data-tab="${k}" aria-pressed="${ui.tab === k}">${esc(name)} <b class="num">${ids.length}</b></button>`).join('') +
    (fld && fld.rounds.length ? `<button type="button" class="iv-pill${ui.tab === 3 ? ' on' : ''}" data-tab="3" aria-pressed="${ui.tab === 3}">Other teams with the sign <b class="num">${fld.rounds.length}</b></button>` : '');
  const list = ui.tab === 3 ? (fld ? fld.rounds : []) : M.roundsOf(r, ui.tab);
  const rows = list.length ? `<div class="rl-wrap"><table class="rl"><tbody>${list.map((x, j) => `<tr${j === ui.j ? ' class="on"' : ''}><td>${esc(x.label)}</td><td class="num">${esc(x.when)}</td>` +
    `<td>${esc(x.play)}</td><td class="faint">${buy(x.buy, M.D.side)}</td><td class="faint">${ending({ plant: x.end === 'none' ? null : x.end, how: x.how, won: x.won })}</td><td class="ev">${esc(x.ev)}</td>` +
    `<td><button type="button" class="iv-play" data-j="${j}">Play</button></td></tr>`).join('')}</tbody></table></div>` : '<p class="faint">No round in this list.</p>';
  return `<div class="det" data-det="${esc(r.id)}"><p class="full">${iconize(esc(M.sentence(r)))}</p><dl class="facts">${facts}</dl>` +
    `<div class="iv-tabs" role="tablist" aria-label="Its rounds">${tabs}</div><div class="iv-rp" data-rp></div><div class="rlab" data-rlab hidden></div>${rows}` +
    `<details class="why"><summary>Why it counts</summary><p class="faint">${esc(M.luck(r))}</p>${tree}` +
    (apart ? `<div><h4>${esc(apart.head)}</h4><p>${esc(apart.text)} <span class="faint">${esc(apart.faint)}</span></p></div>` : '') +
    (fld ? `<div><h4>Against the other teams</h4><p class="faint">${esc(fld.text)}</p></div>` : '') + '</details></div>';
}
