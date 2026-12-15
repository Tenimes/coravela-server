// The app's symbols: the game's own icons (config.ICONS_DIR, the files the replay draws, listed by the manifest's
// `icons` and served under /lib/icons/) where the game already says it with a picture: a weapon, a grenade, a buy as
// the weapon it shows, the bomb, the kit; and three plain marks where the game has no icon (the entry, a round lost to
// elimination or to time). A symbol is drawn in the text's own colour (the icon is a mask over currentColor), one
// height, its word in the tooltip and for a screen reader; an icon the folder does not hold is written as its word.
// Rules: designs/visual_language.md section 7. Pure (no DOM): node imports it in the tests.

import { BUY } from './economy_words.js';

let ICONS = { wep: {}, gear: {}, util: {}, app: {} };
/** the manifest's icons ({wep, gear, util, app}: key -> URL); the shell calls it once at boot. The ones every page
 *  draws (grenades, gear, the buys' guns) are fetched now, so a fold opened later does not draw its symbols late. */
export function useIcons(icons) {
  if (!icons) return;
  ICONS = { ...ICONS, ...icons };
  if (typeof Image === 'undefined') return;
  const guns = Object.values(SIDE_GUNS).flatMap(Object.values).concat('Deagle', 'AWP');
  [...Object.values(ICONS.util), ...Object.values(ICONS.gear), ...Object.values(ICONS.app), ...guns.map(g => ICONS.wep[g])]
    .filter(Boolean).forEach(u => { new Image().src = u; });
}

const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const label = word => `role="img" aria-label="${esc(word)}" title="${esc(word)}"`;
// one icon: a mask in currentColor; the hidden img gives the span the icon's own width at the symbol's height
const icon = (url, word) => `<span class="sym" ${word ? label(word) : 'aria-hidden="true"'} style="--i:url('${url}')"><img src="${url}" alt=""></span>`;
const url = (group, key) => (ICONS[group] || {})[key];
const word = w => `<span class="sym-word">${esc(w)}</span>`;

/** a game icon by its group and key (wep: short name, gear: armor/helmet/kit, util: utility type, app: grenades,
 *  exploded); its word when the icon is not there */
export function sym(group, key, w) {
  const u = url(group, key);
  return u ? icon(u, w) : word(w);
}

/** two icons read as one thing (a full buy: rifle and armour), one tooltip */
function pair(parts, w) {
  const urls = parts.map(([g, k]) => url(g, k));
  return urls.every(Boolean) ? `<span class="sym-set" ${label(w)}>${urls.map(u => icon(u, '')).join('')}</span>` : word(w);
}

// ── the marks the game has no icon for: filled shapes on a 16-unit square, the weight of the game's icons ───────────
const MARKS = {
  // into the site: a wedge entering a square
  entry: '<path d="M6.5 2.5h7a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1h-7v-1.6h6.4V4.1H6.5Z"/><path d="M1 6.9h4.6V4.3L10 8l-4.4 3.7V9.1H1Z"/>',
  // the round won by killing everyone: the scoreboard's skull
  elimination: '<path fill-rule="evenodd" d="M8 1.5c-3.4 0-5.8 2.3-5.8 5.4 0 1.8.8 3.2 2 4V14h1.9v-1.6h1v1.6h1.8v-1.6h1V14h1.9v-3.1c1.2-.8 2-2.2 2-4 0-3.1-2.4-5.4-5.8-5.4Zm-2.4 4.6a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3Zm4.8 0a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3Z"/>',
  // the clock ran out
  time: '<path fill-rule="evenodd" d="M6.4 1h3.2v1.5H6.4ZM8 3a6 6 0 1 0 0 12A6 6 0 0 0 8 3Zm0 1.6a4.4 4.4 0 1 1 0 8.8 4.4 4.4 0 0 1 0-8.8Z"/><path d="M7.25 5.6h1.5v3.3l2 1.2-.75 1.3-2.75-1.6Z"/>',
};
export function mark(name, w) {
  return `<span class="sym sym--mark" ${label(w)}><svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">${MARKS[name]}</svg></span>`;
}

// ── what the pages name ─────────────────────────────────────────────────────────────────────────────────────────────
export const UTIL_WORD = { smoke: 'smoke', flash: 'flash', he: 'HE grenade', molotov: 'molotov', incendiary: 'incendiary', decoy: 'decoy' };
export const util = type => sym('util', type, UTIL_WORD[type] || type);
export const weapon = (short, w = short) => sym('wep', short, w);
export const grenades = (w = 'grenades') => sym('app', 'grenades', w);

/** a buy as the kit it shows, a ladder a coach tells apart at a glance: an eco the side's starting pistol, a half buy
 *  a Deagle and a vest, a force an SMG and a vest, a full buy a rifle with vest and helmet; the pistol round stays a
 *  word (every buy then is a pistol) */
const SIDE_GUNS = { T: { pistol: 'Glock', smg: 'MAC10', rifle: 'AK' }, CT: { pistol: 'USP', smg: 'MP9', rifle: 'M4A4' } };
export function buy(b, side) {
  return buyIcon(b, side) || word(BUY[b] || b || '');
}
/** the buy's icon alone, '' for a buy without one (the pistol round): beside the word, as a filter's key */
export function buyIcon(b, side) {
  const g = SIDE_GUNS[side] || SIDE_GUNS.T, w = BUY[b] || b || '';
  const kit = { eco: [['wep', g.pistol]], half: [['wep', 'Deagle'], ['gear', 'armor']], force: [['wep', g.smg], ['gear', 'armor']],
    full: [['wep', g.rifle], ['gear', 'helmet']] }[b];
  if (!kit || !kit.every(([gr, k]) => url(gr, k))) return '';
  return kit.length === 1 ? sym(...kit[0], w) : pair(kit, w);
}

/** a site as its letter, in a box as the radar marks it; anything else (Mid) as its word */
export const site = (s, w = `${s} site`) => (s === 'A' || s === 'B' ? `<span class="sym-site sym-site--${s}" ${label(w)}>${s}</span>` : word(w));
/** no plant: the site's box, empty and dashed */
export const noPlant = (w = 'no plant') => `<span class="sym-site is-none" ${label(w)}></span>`;

/** a side: its word after a dot in the side's colour */
export const side = s => (s === 'T' || s === 'CT' ? `<span class="sym-side sym-side--${s}">${s}</span>` : esc(s));

/** how a round ended, the result's words (src/layer3_reads/indicators/public.py HOW) or the game's reason */
const HOW = { elimination: 'elimination', t_killed: 'elimination', ct_killed: 'elimination', 'the bomb': 'exploded',
  bomb_exploded: 'exploded', 'the defuse': 'defused', bomb_defused: 'defused', time: 'time', target_saved: 'time', time_ran_out: 'time' };
export function how(h) {
  const k = HOW[h];
  if (k === 'exploded') return sym('app', 'exploded', 'the bomb went off');
  if (k === 'defused') return sym('gear', 'kit', 'defused');
  if (k === 'elimination') return mark('elimination', 'everyone killed');
  if (k === 'time') return mark('time', 'the time ran out');
  return '';
}

/** a round's end in a column: the plant site's letter (a dash: no plant), how it ended when known, won or lost */
export function ending({ plant, how: h, won }) {
  const where = plant === 'A' || plant === 'B' ? site(plant, `planted ${plant}`) : noPlant();
  const res = won === true ? 'won' : won === false ? 'lost' : '';
  return `<span class="sym-end">${where}${h ? how(h) : ''}${res ? `<span class="${won ? 'won' : 'lost'}">${res}</span>` : ''}</span>`;
}

/** a role a coach knows by its tool: the AWPer his rifle, the support his grenades, the entry the mark; a site's
 *  anchor its letter; any other role its word */
export function role(r, why = '') {
  const tip = why ? `${r}: ${why}` : r;
  const badge = (kind, html) => `<span class="sym-role sym-role--${kind}">${html}</span>`;   // in its role's colour (theme.css)
  if (r === 'AWPer') return badge('awp', weapon('AWP', tip));
  if (r === 'Support') return badge('support', grenades(tip));
  if (r === 'Entry') return badge('entry', mark('entry', tip));
  const m = /^([AB]) anchor$/.exec(r || '');
  if (m) return badge('anchor', `<span class="sym-in">${site(m[1], tip)}<span>anchor</span></span>`);
  if (r === 'Lurker' || r === 'Lurk') return badge('lurk', `<span title="${esc(why)}">${esc(r)}</span>`);
  return `<span title="${esc(why)}">${esc(r)}</span>`;
}

// ── prose: the icon goes before the word it names, so a line still reads as a sentence ─────────────────────────────
const PROSE = [
  [/\b(smokes?)\b/g, () => ['util', 'smoke']],
  [/\b(flash(?:es|bangs?)?)\b/g, () => ['util', 'flash']],
  [/\b(molotovs?|molly|mollies)\b/gi, () => ['util', 'molotov']],
  [/\b(incendiar(?:y|ies)(?: grenades?)?)\b/gi, () => ['util', 'incendiary']],
  [/\b(HE(?: grenades?)?|HEs)\b/g, () => ['util', 'he']],
  [/\b(decoys?)\b/g, () => ['util', 'decoy']],
  [/\b(AWPs?)\b/g, () => ['wep', 'AWP']],
  [/\b(AK(?:-47)?s?)\b/g, () => ['wep', 'AK']],
  [/\b(M4A1-S|M4A1S)\b/g, () => ['wep', 'M4A1S']],
  [/\b(M4A4|M4A1|M4s?)\b/g, () => ['wep', 'M4A4']],
  [/\b(Deagles?|Desert Eagles?)\b/gi, () => ['wep', 'Deagle']],
  [/\b(SSG 08|Scout)\b/g, () => ['wep', 'Scout']],
  [/\b(P250|P2000|P90|MP9|MP7|MP5-SD|MAC-10|MAC10|UMP-45|Galil(?: AR)?|FAMAS|Tec-9|Five-SeveN|CZ75(?:-Auto)?|USP-S|Glock(?:-18)?|AUG|SG 553|XM1014|MAG-7)\b/g,
    m => ['wep', WEP_SPELL[m.replace(/-/g, '').toUpperCase()] || m]],
];
const WEP_SPELL = { MAC10: 'MAC10', 'UMP45': 'UMP', 'GALIL': 'Galil', 'GALIL AR': 'Galil', TEC9: 'Tec9', FIVESEVEN: 'Five7',
  CZ75: 'CZ75', CZ75AUTO: 'CZ75', USPS: 'USP', GLOCK: 'Glock', GLOCK18: 'Glock', 'SG 553': 'SG', XM1014: 'XM', MAG7: 'MAG7',
  MP5SD: 'MP5', P250: 'P250', P2000: 'P2000', P90: 'P90', MP9: 'MP9', MP7: 'MP7', FAMAS: 'FAMAS', AUG: 'AUG' };

/** escaped text (no tags) with each grenade or weapon it names led by its icon; the word stays */
export function iconize(html) {
  const hits = [];
  PROSE.forEach(([re, key]) => {
    re.lastIndex = 0;
    for (let m; (m = re.exec(html));) {
      const [g, k] = key(m[1]);
      if (url(g, k) && !hits.some(h => m.index < h.end && h.at < m.index + m[1].length)) hits.push({ at: m.index, end: m.index + m[1].length, g, k });
    }
  });
  hits.sort((a, b) => a.at - b.at);
  let out = '', from = 0;
  hits.forEach(h => {
    out += `${html.slice(from, h.at)}<span class="sym-in">${icon(url(h.g, h.k), '')}${html.slice(h.at, h.end)}</span>`;
    from = h.end;
  });
  return out + html.slice(from);
}
