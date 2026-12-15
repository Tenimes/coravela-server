// A sign's badge (Strong / Maybe / Weak), the coach's verdict that replaces it, the badge's record on a new match
// ("hint", "unproven"), an absence tag and a verdict against the other teams: small inline HTML, styled by
// components/indicators.css. Used by sign_row.js and the views.

export const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const NAMES = ['Weak', 'Maybe', 'Strong'];
const VERDICT = { Strong: 2, Maybe: 1, Weak: 0, Wrong: 0 };

// the plain badge; `tips`: the badge tips (glossary.badge_tips) shown on hover
export function badge(t, tips = {}) {
  return `<span class="ib t${t}" title="${esc(tips[NAMES[t]] || '')}">${NAMES[t]}</span>`;
}

// a row's badge cell: the coach's verdict when there is one (the data's badge kept beside it), else the data's badge
// with its record on a new match when that record is weak
export function badgeCell(trust, coach, record, tips = {}) {
  if (!coach) {
    const rec = record && record.tag ? `<span class="ib-rec" title="${esc(record.tip)}">${record.tag}</span>` : '';
    return badge(trust, tips) + rec;
  }
  const tip = `The coach's verdict (${coach.from})${coach.note ? `: ${coach.note}` : ''}. It replaces the data's badge, which stays next to it.`;
  return `<span class="ib t${VERDICT[coach.verdict]} coach${coach.verdict === 'Wrong' ? ' wrong' : ''}" title="${esc(tip)}">${esc(coach.verdict)}</span>` +
    `<span class="ib-by">coach</span><span class="ib-data" title="${esc(`The data's own badge: ${tips[NAMES[trust]] || NAMES[trust]}`)}">data: ${NAMES[trust]}</span>`;
}

// a sign that did NOT happen by a time: its words already say what did not happen
export const absenceTag = () => '<span class="ib-neg" title="This sign is something that did NOT happen by that time: its absence is the sign">when this does NOT happen</span>';

// a verdict against the other teams; `cls` from CV.verdictClass (own / every / unsure)
export const verdictTag = (label, cls, tip = '') => `<span class="iv-vt ${esc(cls)}" title="${esc(tip)}">${esc(label)}</span>`;
