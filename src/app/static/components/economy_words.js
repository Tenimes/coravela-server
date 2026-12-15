// The economy's words, shared by the Economy tab (views/indicators_economy.js) and the overview's panel
// (components/economy_panel.js): the buys, the situations, the money bands, the patterns the money sets, the verdicts
// against the other teams and the sentences built from the result (src/app/compute/economy.py).

export const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
export const pct = (k, n) => (n ? `${Math.round(k / n * 100)}%` : '–');
export const cap = s => (s ? s.charAt(0).toUpperCase() + s.slice(1) : '');

export const BUYS = ['eco', 'half', 'force', 'full'];
export const BUY = { pistol: 'pistol round', eco: 'eco', half: 'half buy', force: 'force buy', full: 'full buy' };
export const aBuy = b => (b === 'eco' ? 'an eco' : `a ${BUY[b] || b}`);
export const BUY_TIP = {
  pistol: 'The half\'s first round: everyone on the starting pistol.',
  eco: 'They kept their money: pistols, at most a little armour.',
  half: 'An eco on which they still spent a part of their money (armour, a gun or two) and kept the rest.',
  force: 'They spent nearly everything without reaching a full buy.',
  full: 'Rifles and armour for (nearly) everyone.',
};
// the buy split's segment colours: the cheaper the buy, the darker
export const BUY_TONE = { eco: 'b-eco', half: 'b-half', force: 'b-force', full: 'b-full', pistol: 'b-pistol' };

// a buy split: one flat bar, a segment per buy (thin: the other teams'), and its key; the Economy tab's and the overview's
export const count = (buys, b) => (Array.isArray(buys[b]) ? buys[b].length : buys[b] || 0);
export function split(buys, thin = false) {
  const segs = ['eco', 'half', 'force', 'full', 'pistol'].filter(b => count(buys, b));
  const label = splitWords(buys);
  return `<span class="ec-split${thin ? ' thin' : ''}" role="img" aria-label="${esc(label)}" title="${esc(label)}">` +
    segs.map(b => `<i class="${BUY_TONE[b]}" style="--n:${count(buys, b)}"></i>`).join('') + '</span>';
}
export const buyKey = (extra = '') => `<p class="ec-key">${BUYS.map(b => `<span title="${esc(BUY_TIP[b])}"><i class="${BUY_TONE[b]}"></i>${esc(BUY[b])}</span>`).join('')}${extra}</p>`;

export const SITUATION = {
  after_pistol_loss: ['After a lost pistol', 'the second round of a half they lost the pistol of'],
  after_pistol_win: ['After a won pistol', 'the second round of a half they won the pistol of'],
  after_lost_full: ['After a lost full buy', 'the round after they lost with rifles'],
  after_lost_force: ['After a lost force or half buy', 'the round after they spent short of a full buy and lost'],
  after_lost_eco: ['After a lost eco', 'the round after a save they lost'],
  money_save: ['When the money says save', 'the money the other side can work out says: save now and full buy next round'],
  match_point: ['On match point', 'either side one round from winning the map'],
  last: ['The half\'s last round', 'money is reset after it, so nothing is worth keeping'],
};

export const BREAK = {
  save_forced: 'Force or full buy when the money says save',
  pistol_loss_forced: 'Buy guns after a lost pistol (force, half or full buy)',
  full_short: 'No full buy when the money says full buy',
  broken_forced: 'Force when even a save would not give a full buy',
  last_saved: 'Save on the half\'s last round',
};

export const BAND = {
  poor: 'less than half a full buy',
  part: 'half to three quarters of a full buy',
  near: 'nearly a full buy',
  full: 'a full buy or more',
  last: 'the half\'s last round',
};
export const OPTION = { full: 'a full buy', save: 'save, then a full buy', broken: 'short even after a save', last: 'the half\'s last round' };

export function verdict(v, team) {
  return { more: `more often than the other teams`, less: `less often than the other teams`,
    same: 'about as often as the other teams', few: 'too few rounds to compare' }[v] || '';
}
export const verdictClass = v => (v === 'more' || v === 'less' ? 'own' : v === 'same' ? 'every' : '');

// "won last round" / "lost last round" / "" for a situation's result
export const lastRound = w => (w === true ? 'won the round before' : w === false ? 'lost the round before' : 'no round before');

// a situation of the table in words: "With nearly a full buy, after a lost round"
export function cellWords(when) {
  const money = BAND[when.band] || when.band;
  const prev = when.prev_won === true ? 'after a won round' : when.prev_won === false ? 'after a lost round' : '';
  return when.band === 'last' ? cap(`${money}${prev ? `, ${prev}` : ''}`) : cap(`with ${money}${prev ? `, ${prev}` : ''}`);
}

// a buy split "4 eco, 3 force, 2 full" from {buy: [keys] or count}
export function splitWords(buys) {
  const n = b => (Array.isArray(buys[b]) ? buys[b].length : buys[b] || 0);
  return ['eco', 'half', 'force', 'full', 'pistol'].filter(b => n(b)).map(b => `${n(b)} ${BUY[b]}`).join(', ') || 'none';
}

// the money the other side could work out, and the real money, in thousands: "$18.4k"
export const money = v => (v == null ? '–' : `$${(v / 1000).toFixed(1)}k`);

// how sure a count is: few rounds behind it are said so
export const FEW = 5;
export const few = n => n != null && n < FEW;

// the prediction's record in one sentence
export function heldSentence(p, team, side) {
  if (!p || !p.held || !p.held.n) return `Too few ${side} rounds to check a prediction of ${team}'s buy.`;
  const gain = p.held.k - p.base.k;
  const how = gain > 0 ? `${gain} more than always guessing their usual buy (${p.base.k})`
    : gain === 0 ? `no better than always guessing their usual buy (${p.base.k})` : `worse than always guessing their usual buy (${p.base.k})`;
  return `From what the other side can know before the buy, their buy was called right in ${p.held.k} of ${p.held.n} ${side} rounds on matches it was not fitted on: ${how}.`;
}
