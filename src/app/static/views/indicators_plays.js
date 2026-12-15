// Indicators, Plays (#/team/<id>/map/<map>/<side>/indicators/plays): what the other side can see, hear or know
// before the team is set that gives each play away, read at the site, the plan, the exact setup or each player
// (indicators_common.js draws it all from the indicators result).
import { mountIndicators, matchCount } from './indicators_common.js';

let view = null;

export async function render(el, ctx) {
  view = await mountIndicators(el, ctx, {
    kind: 'plays',
    title: D => `What the ${D.side === 'T' ? 'CTs' : 'Ts'} see coming`,
    lede: D => `${D.counts.rounds} ${D.side} rounds from ${matchCount(D)} matches.`,
  });
}

export function dispose() {
  if (view) view.dispose();
  view = null;
}
