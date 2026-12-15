// The Indicators tabs' filter sidebar: the badges with their counts (Strong, Maybe, and Weak in three grades by the
// sign's rate: indicators_model.js grades()); the sign types (Utility, Player positions, Round
// history, Seen and heard, Fights, Before the round) with theirs, any number of them at once (none ticked: every type;
// a type without a sign at this level is left out until ticked); behind "More" the warning, a search, the counts, the
// other teams' verdict, near-constant signs, a player, only commented and the comments' tools. It
// owns no data: `state` is the view's filter state (mutated here), `onChange()` redraws, `update(counts)` repaints the
// counts after each draw. On a narrow screen it folds behind a Filters button.
import { esc } from './badge.js';
import { visible } from './roster_shown.js';

export function filterSidebar(host, { types, state, defaults, verdicts, players, grades, onChange, tools }) {
  const opt = (group, key, label, on, tip) => `<label class="opt" data-group="${group}" data-key="${esc(key)}" title="${esc(tip || '')}">` +
    `<input type="checkbox" data-f="${group}" value="${esc(key)}"${on ? ' checked' : ''}><span>${esc(label)}</span><span class="n" data-n></span></label>`;
  const num = (id, label, value, tip) => `<label class="row" title="${esc(tip)}"><span>${label}</span><input type="number" min="0" step="1" data-f="${id}" value="${value}"></label>`;
  host.classList.add('fs');
  host.setAttribute('aria-label', 'Filters');
  // the filters a coach moves: the badge and the sign type; the rest (warning, search, counts, the other teams'
  // verdict, a player, the comments' tools) behind More
  host.innerHTML = '<button type="button" class="iv-pill fs-toggle" aria-expanded="false">Filters</button>' +
    `<section><h3>Badge</h3>${grades.map(([k, label, tip]) => opt('badge', k, label, state.badges.has(k), tip)).join('')}</section>` +
    `<section><h3>Sign type</h3>${types.map(t => opt('type', t.key, t.label, state.types.has(t.key), t.tip)).join('')}` +
    '<button type="button" class="clear" data-clear="type">Every type</button></section>' +
    `<details><summary>More</summary>${num('minWarn', 'Warning at least (s)', state.minWarn, 'seconds from the sign to the moment; signs known before the round always pass')}` +
    '<input type="search" data-f="query" placeholder="Find a sign or a play" aria-label="Find a sign or a play">' +
    `${num('minRounds', 'Min rounds', state.minRounds, 'rounds with the sign and the play')}` +
    `${num('minPyx', 'Min sign to play (%)', state.minPyx, 'how often the sign must be followed by the play')}` +
    `<label class="row"><select data-f="field" aria-label="Against the other teams"><option value="">Against the other teams: any</option>` +
    `${[2, 1, 0].map(v => `<option value="${v}">${esc(verdicts[v].charAt(0).toUpperCase() + verdicts[v].slice(1))}</option>`).join('')}</select></label>` +
    (players && players.length ? `<label class="row"><select data-f="player" aria-label="Player"><option value="-1">Every player</option>` +
      `${visible(players).map(p => `<option value="${p.j}">${esc(p.name)}${p.standin ? ' (stand-in)' : ''}</option>`).join('')}</select></label>` : '') +
    '<label class="opt"><input type="checkbox" data-f="common"><span>Include near-constant signs</span><span></span></label>' +
    '<label class="opt"><input type="checkbox" data-f="only"><span>Only commented</span><span></span></label>' +
    '<button type="button" class="clear" data-clear="all">Back to the first filters</button>' +
    `<h3>Comments <span data-cm-count></span></h3><div class="tools">${tools || ''}</div></details>`;

  const read = el => {
    const f = el.dataset.f;
    if (f === 'type' || f === 'badge') {
      const set = f === 'type' ? state.types : state.badges, v = el.value;
      el.checked ? set.add(v) : set.delete(v);
    } else if (f === 'common' || f === 'only') state[f] = el.checked;
    else if (f === 'query' || f === 'field') state[f] = el.value;
    else if (f === 'player') state.player = +el.value;
    else state[f] = el.value === '' ? 0 : +el.value;
  };
  host.addEventListener('input', e => { if (e.target.dataset.f) { read(e.target); onChange(); } });
  host.addEventListener('click', e => {
    const tg = e.target.closest('.fs-toggle');
    if (tg) { const on = host.classList.toggle('open'); tg.setAttribute('aria-expanded', String(on)); return; }
    const c = e.target.closest('[data-clear]');
    if (!c) return;
    if (c.dataset.clear === 'type') state.types.clear();
    else Object.assign(state, defaults(), { level: state.level });
    sync();
    onChange();
  });
  // the inputs from the state (after a reset)
  function sync() {
    host.querySelectorAll('[data-f]').forEach(el => {
      const f = el.dataset.f;
      if (f === 'type') el.checked = state.types.has(el.value);
      else if (f === 'badge') el.checked = state.badges.has(el.value);
      else if (el.type === 'checkbox') el.checked = !!state[f];
      else el.value = state[f];
    });
  }
  return {
    // counts: {types: {key: n}, badges: {grade: n}}
    update(counts) {
      host.querySelectorAll('label.opt[data-group]').forEach(l => {
        const n = l.dataset.group === 'type' ? counts.types[l.dataset.key] || 0 : counts.badges[l.dataset.key] || 0;
        l.querySelector('[data-n]').textContent = String(n);
        l.classList.toggle('zero', !n);
      });
    },
    comments(text) { const c = host.querySelector('[data-cm-count]'); if (c) c.textContent = text; },
    sync,
  };
}
