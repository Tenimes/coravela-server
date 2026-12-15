// The Findings tab's short forms (views/indicators_findings.js): a card's sentence and action as the page shows them,
// and a "Checked, and not there" line as what was asked. Presentation only: names, places and numbers stay, the
// producer's full words (src/layer3_reads/findings/) go to the card's "Why it counts" fold. Pure (no DOM).

const NUM = { one: 1, two: 2, three: 3, four: 4, five: 5 };
const N = '(one|two|three|four|five|\\d+)';
const n = w => NUM[w] || w;

// a card's sentence: counts as numerals, "3+" for "three or more", no aside in brackets unless it holds a number
const TERSE = [
  [/\s*\((?![^)]*\d)[^)]*\)/g, ''],
  [/\(in (\d+) of the (\d+)\)/g, '($1 of $2)'],
  [/, most often from /g, ', mostly from '],
  [/^Count the CTs you hear /, 'CTs heard '],
  [new RegExp(`\\b${N} or more\\b`, 'g'), (m, w) => `${n(w)}+`],
  [new RegExp(`\\b${N} at most\\b`, 'g'), (m, w) => `at most ${n(w)}`],
  [new RegExp(`\\bat most ${N}\\b`, 'g'), (m, w) => `at most ${n(w)}`],
  [/\b(\d+\+|at most \d+) of them (?:are )?on\b/g, '$1 on'],
];
export function terse(text) {
  return TERSE.reduce((s, [re, to]) => s.replace(re, to), String(text || '')).replace(/\s{2,}/g, ' ');
}

// a card's action: one imperative, about 8 words, from the producer's templates (habits.py, reads.py, situations.py)
const ACT = [
  [/^Expect (.+?)'s early push from .+? into (.+?), about .*?as late as (\d+) s in: keep a second player on it to trade/,
    (m, who, into, late) => `Trade ${who}'s push into ${into} until ${late} s.`],
  [/^Plan for it: (.+?)\.?$/, (m, what) => `Plan for ${terse(what)}.`],
  [/^Listen (.+?) before you choose:/, (m, where) => `Listen ${where} before you choose.`],
  [/^Expect it by .+? and (time .+?)(?:;.*)?\.?$/, (m, what) => `${cap(what)}.`],
  [/^Plan the utility and the first contact against these spots/, () => 'Plan utility and contact for these spots.'],
  [/^push for information early and keep the utility (?:until|for after) (.+?)\.?$/i,
    (m, t) => `Take info early, save utility until ${t.replace(/ s in$/, ' s')}.`],
];
const cap = s => (s ? s[0].toUpperCase() + s.slice(1) : '');
export function act(text) {
  const a = String(text || '').trim();
  for (const [re, to] of ACT) {
    const m = a.match(re);
    if (m) return to(...m);
  }
  const first = a.split(/[;:] /)[0].replace(/\.$/, '');     // anything else: its first clause
  return a ? `${cap(first)}.` : '';
}

/** a line of Checked, and not there: what was asked (before the first colon outside quotes) and what came of it */
export function checkedLine(words) {
  const w = String(words || '');
  let quoted = false, at = -1;
  for (let i = 0; i < w.length - 1; i++) {
    if (w[i] === '"') quoted = !quoted;
    else if (!quoted && w[i] === ':' && w[i + 1] === ' ') { at = i; break; }
  }
  let what = at < 0 ? w : w.slice(0, at);
  if (what === 'Your hypothesis') what = `${what}: ${w.slice(at + 2).split('. ')[0]}`;
  return { what, came: /to judge it by|too few/.test(w) ? 'too few rounds' : 'nothing' };
}
