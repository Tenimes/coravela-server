// The app's replay's own parts around the round reviewer (replay.js): the team panels (the scouted team's and the
// opponents', a compact row per player: name, kills / deaths / assists in the match so far, a thin health bar, money,
// his main weapon, grenades, armour, kit or bomb; dead: greyed), the match's rounds as the sidebar's round picker's
// items (roundItem: number, score, won or lost, how it ended), the whole match as one timeline at the bottom (matchLine)
// and the event timeline under the seek bar (lanes: the view's marks, the round's moments, kills, each side's
// grenades). They read the decoded round (round_decode.js) and the renderer's helpers (radar_host.js: sampleTrack,
// findIdx, gearAt); nothing here draws on the radar.

import { how as howSym, buyIcon, side as sideSym } from './symbol.js';
import { BUY } from './economy_words.js';

const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const mmss = s => { s = Math.max(0, Math.floor(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
const money = v => `$${Math.round(v || 0).toLocaleString('en-US')}`;
const pct = (t, hi) => `${Math.max(0, Math.min(100, t / Math.max(hi, 1e-6) * 100)).toFixed(3)}%`;
const SIDES = ['CT', 'T'];

// the round clock, short ("1:42", "+0:12" after the plant)
export const clockShort = (C, R, t) => (R && R.plant != null && t - R.plant > C.plant_tol ? `+${mmss(t - R.plant)}` : mmss(C.round_time - t));

// how a round ended (the game's reason), for the team that played it
export const HOW = { t_killed: 'the Ts were eliminated', ct_killed: 'the CTs were eliminated', bomb_exploded: 'the bomb exploded',
  bomb_defused: 'the bomb was defused', target_saved: 'the time ran out', time_ran_out: 'the time ran out', target_bombed: 'the bomb exploded' };
// a kill's weapon icon: the kill feed's (the game's name), else the team lists' (a short name the demo gave)

// how a round ended in a word or two, for the picker's line and the timeline's segments
const HOW_SHORT = { t_killed: 'elimination', ct_killed: 'elimination', bomb_exploded: 'bomb exploded', target_bombed: 'bomb exploded',
  bomb_defused: 'defused', target_saved: 'time ran out', time_ran_out: 'time ran out' };
const result = m => (m.won === true ? 'won' : m.won === false ? 'lost' : 'unknown');

// ── a round of the match as the round picker's item (replay_pick.js): its number, the score before it (the team's
// first), won or lost, its side, how it ended, the plant's site and the team's buy; `in`: one of the view's rounds ──
// match row: the rounds API's {n, side, won, how, buy, end, score}; demo: the match's demo; inList(key) -> index or -1
export function roundItem(m, demo, inList) {
  // the buy's icon beside its word; a buy without one (the pistol round) only the word, not the word twice
  const key = `${demo}:${m.n}`, res = result(m), kit = m.buy && m.side ? buyIcon(m.buy, m.side) : '';
  const facts = [m.side && sideSym(m.side), m.won != null && `<span class="${res}">${res}</span>`,
    HOW_SHORT[m.how] && `${howSym(m.how)}${esc(HOW_SHORT[m.how])}`, m.end && esc(`planted ${m.end}`), m.buy && esc(BUY[m.buy] || m.buy)].filter(Boolean);
  return { key, cls: `${res}${inList(key) >= 0 ? ' in' : ''}`,
    html: `<b>Round ${m.n}</b><span class="rp-dd-score" title="the score before it">${m.score ? `${m.score[0]}-${m.score[1]}` : ''}</span>` +
      `<small>${facts.join('<i class="rp-dot"></i>')}${kit ? `<span class="rp-dd-buy">${kit}</span>` : ''}</small>` };
}

// ── the whole match as one timeline at the bottom: a segment per round, won green, lost red, its number, how it ended
// (an icon: elimination, the bomb, the defuse, the time) and the plant's site on it, a gap where the sides change (the
// half, overtime), the round on the radar outlined in flame, the view's rounds topped in flame, the rounds a filter
// leaves out faint (ok(m) false); a segment opens its round (data-rpkey)
const SITE = { A: 'planted A', B: 'planted B' };
export function matchLine(match, demo, onKey, inList, ok = null) {
  return match.map((m, i) => {
    const key = `${demo}:${m.n}`, res = result(m);
    const turn = i > 0 && m.side && match[i - 1].side && m.side !== match[i - 1].side;
    const tip = [`Round ${m.n}`, m.side && `on ${m.side}`, m.won != null && res, HOW[m.how], SITE[m.end], m.score && `${m.score[0]}-${m.score[1]} before it`]
      .filter(Boolean).join(', ');
    return `<button type="button" data-rpkey="${esc(key)}" class="rp-mts ${res}${turn ? ' turn' : ''}${inList(key) >= 0 ? ' in' : ''}` +
      `${key === onKey ? ' on' : ''}${ok && key !== onKey && !ok(m) ? ' out' : ''}" aria-current="${key === onKey}" aria-label="${esc(tip)}" title="${esc(tip)}">` +
      `<b>${m.n}</b>${m.how ? howSym(m.how) : ''}${SITE[m.end] ? `<i>${m.end}</i>` : ''}</button>`;
  }).join('');
}

// an item as the game draws it (else its short name); a player's main weapon (his gun, else his pistol), grenades and
// kit or bomb
function itemIcon(C, name, cls = '') {
  const uri = (C.icons.wep || {})[name] || (C.icons.gear || {})[name];
  return uri ? `<img class="rp-it${cls}" src="${uri}" alt="${esc(name)}" title="${esc(name)}">` : `<em class="rp-it${cls}">${esc(name)}</em>`;
}
function gearHtml(C, g, held) {
  const kind = w => (C.kind || {})[w] || 'other', other = ['pistol', 'grenade', 'zeus', 'c4', 'knife'], icon = w => itemIcon(C, w, w === held ? ' held' : '');
  const pri = g.items.filter(w => !other.includes(kind(w))), sec = g.items.filter(w => kind(w) === 'pistol');
  const nades = g.items.filter(w => kind(w) === 'grenade' || kind(w) === 'zeus');
  const bomb = g.items.some(w => kind(w) === 'c4');
  return [[...pri, ...sec].slice(0, 1).map(icon).join(''), nades.map(icon).join(''),
    bomb ? `<span class="rp-c4" title="the bomb">${(C.icons.util || {}).c4 ? `<img src="${C.icons.util.c4}" alt="the bomb">` : 'C4'}</span>`
      : g.kit ? itemIcon(C, 'kit') : ''];
}
export function makePanels(hosts, { C, radar, onPick }) {
  let R = null, rows = {}, keys = {}, base = {};
  // hosts.L: the scouted team (its side in this round), hosts.R: the opponents; kda: {steamid: [k, d, a]} before it
  function build(round, side, kda) {
    R = round; rows = {}; keys = {}; base = kda || {};
    const sides = side === 'T' ? ['T', 'CT'] : ['CT', 'T'];
    ['L', 'R'].forEach((at, n) => {
      const s = sides[n], host = hosts[at], list = R.players.filter(p => p.side === s && !p.slot.endsWith('_6'));
      host.className = `rp-team rp-team${at} s-${s}`;
      host.setAttribute('aria-label', `${(R.teams && R.teams[s]) || s} players`);
      host.innerHTML = `<header class="rp-th"><span class="rp-sd">${s}</span><b class="rp-tn"></b><span class="rp-alive"></span></header>` +
        `<ol class="rp-pls">${list.map(p => `<li><button type="button" class="rp-pl${p.hp_known ? ' hpk' : ''}" data-steamid="${esc(p.steamid)}" aria-pressed="false" ` +
          `title="Follow ${esc(p.name)}"><span class="rp-l1"><b class="rp-nm">${esc(p.name)}</b>` +
          `<span class="rp-kda" title="kills / deaths / assists in the match so far"></span><span class="rp-cash"></span></span>` +
          `<span class="rp-l2"><span class="rp-hpn"></span><span class="rp-guns"></span><span class="rp-nades"></span>` +
          `<span class="rp-ar"></span><span class="rp-kit"></span></span><span class="rp-dead"></span><i class="rp-hp"><u></u></i></button></li>`).join('')}</ol>`;
      host.querySelector('.rp-tn').textContent = (R.teams && R.teams[s]) || s;
      list.forEach(p => { rows[p.slot] = host.querySelector(`[data-steamid="${CSS.escape(String(p.steamid))}"]`); });
      host.onclick = e => { const b = e.target.closest('.rp-pl'); if (b) onPick(b.dataset.steamid); };
    });
  }
  // his kills, deaths and assists: the match's earlier rounds, then this round's up to t
  function kdaAt(tr, t) {
    const p = R.bySlot[tr.slot], [k, d, a] = base[p.steamid] || [0, 0, 0], now = [k, d, a];
    (R.kills || []).forEach(x => {
      if (x.t > t + 1e-6) return;
      const enemy = x.attacker_side && x.victim_side && x.attacker_side !== x.victim_side;
      if (x.victim === tr.slot) now[1] += 1;
      if (enemy && x.attacker === tr.slot) now[0] += 1;
      if (enemy && x.assister === tr.slot) now[2] += 1;
    });
    return now;
  }
  // one part of a player's row, written only when it changes (a row is redrawn many times a second while its round
  // plays; an icon set again is parsed, decoded and laid out again)
  function put(slot, part, value, write) {
    const k = `${slot}|${part}`;
    if (keys[k] === value) return;
    keys[k] = value;
    write(rows[slot], value);
  }
  const text = sel => (el, v) => { el.querySelector(sel).textContent = v; };
  const html = sel => (el, v) => { el.querySelector(sel).innerHTML = v; };
  function update(round, t, follow, side, kda) {
    if (round !== R) build(round, side, kda);
    const alive = { CT: 0, T: 0 };
    R.tracks.forEach(tr => {
      if (!rows[tr.slot]) return;
      const s = radar.sampleTrack(tr, t), i = t <= tr.t[0] ? 0 : radar.findIdx(tr.t, t), g = radar.gearAt(tr, i), p = R.bySlot[tr.slot];
      if (s.alive) alive[tr.side] += 1;
      const on = follow != null && (follow === p.steamid || follow === p.name), held = R.wshort[s.wep];
      put(tr.slot, 'state', `${s.alive}|${s.alive && s.hp < 30}|${on}`, el => {
        el.classList.toggle('dead', !s.alive); el.classList.toggle('low', s.alive && s.hp < 30); el.classList.toggle('on', on);
        el.setAttribute('aria-pressed', String(on));
        el.querySelector('.rp-dead').textContent = s.alive ? '' : 'dead';
      });
      put(tr.slot, 'hp', s.alive ? s.hp : 0, (el, v) => {
        el.querySelector('.rp-hp u').style.width = `${v}%`;
        el.querySelector('.rp-hpn').textContent = s.alive && s.hp < 100 ? s.hp : '';     // the bar says full
      });
      put(tr.slot, 'kda', kdaAt(tr, t).join(' / '), text('.rp-kda'));
      put(tr.slot, 'cash', g ? g.cash : null, (el, v) => { el.querySelector('.rp-cash').textContent = v == null ? '' : money(v); });
      const [guns, nades, kit] = s.alive && g ? gearHtml(C, g, held) : s.alive ? [itemIcon(C, held, ' held'), '', ''] : ['', '', ''];
      put(tr.slot, 'guns', guns, html('.rp-guns')); put(tr.slot, 'nades', nades, html('.rp-nades')); put(tr.slot, 'kit', kit, html('.rp-kit'));
      put(tr.slot, 'ar', s.alive && g && g.arm > 0 ? (g.helm ? 'helmet' : 'armor') : '', (el, v) => { el.querySelector('.rp-ar').innerHTML = v ? itemIcon(C, v) : ''; });
    });
    ['L', 'R'].forEach(at => {
      const s = hosts[at].classList.contains('s-T') ? 'T' : 'CT';
      put(at, 'alive', `${alive[s]} alive`, (_, v) => { hosts[at].querySelector('.rp-alive').textContent = v; });
    });
  }
  return { update, reset: () => { R = null; } };
}

// ── the round's events: one list for the timeline's lanes, the event list and the jumps ─────────────────────────────
// lane: marks (the view's: its sign, marks, highlights, span), round (the setup moment, first contact, the bomb),
// kills, CT / T (grenades); `key`: the jumps stop at it (grenades are too many to step through)
export function roundEvents(C, R, row, spec, word) {
  const out = [], name = s => (R.bySlot[s] || {}).name || 'someone', side = s => (R.bySlot[s] || {}).side;
  const add = (lane, t, kind, text, extra = {}) => { if (t != null && t >= 0 && t <= R.t1 + 0.5) out.push({ lane, t, kind, text, key: lane !== 'CT' && lane !== 'T', ...extra }); };
  if (row) {
    if (row.st != null) add('round', row.st, 'setup', word || 'the moment');
    if (row.x != null && row.x >= 0) add('marks', row.x, 'sign', spec.sign || 'the sign', { title: spec.sentence });
    (row.marks || []).forEach(m => add('marks', m.t, 'mark', m.label || 'a mark'));
    (row.hl || []).forEach(h => add('marks', h.t, 'hl', [h.label, (h.by || []).join(', ') && `by ${(h.by || []).join(', ')}`,
      (h.to || []).join(', ') && `on ${(h.to || []).join(', ')}`].filter(Boolean).join(' '), { title: (h.signs || []).join('; ') }));
    if (row.span && row.span[1] >= 0) add('marks', Math.max(0, row.span[0]), 'span', row.spanLabel || 'the span', { t1: row.span[1] });
  }
  const hurt = (R.hurt || []).find(h => side(h[1]) && side(h[2]) && side(h[1]) !== side(h[2]));
  const k0 = (R.kills || [])[0];
  if (hurt || k0) {
    const [t, by, to] = hurt && (!k0 || hurt[0] <= k0.t) ? [hurt[0], hurt[2], hurt[1]] : [k0.t, k0.attacker, k0.victim];
    add('round', t, 'contact', `First contact: ${name(by)} hits ${name(to)}`, { side: side(by) });
  }
  (R.kills || []).forEach(k => add('kills', k.t, 'kill', `${k.attacker_name || 'the world'} killed ${k.victim_name}`,
    { side: k.attacker_side || k.victim_side, weapon: k.weapon, hs: !!k.headshot, k }));
  const pl = (R.c4 || []).find(c => c.type === 'planted');
  if (pl) {
    add('round', pl.t0, 'plant', `The bomb is planted${pl.slot ? ` by ${name(pl.slot)}` : ''}`, { side: 'T' });
    if (pl.t1 != null && R.winner === 'CT') add('round', pl.t1, 'defuse', 'The bomb is defused', { side: 'CT' });
    else if (pl.t1 != null && pl.t1 - pl.t0 >= C.bomb_sec - 1) add('round', pl.t1, 'explode', 'The bomb explodes', { side: 'T' });
  }
  (R.grenades || []).forEach(g => {
    if (g.t == null || !SIDES.includes(g.side)) return;
    add(g.side, g.t, g.kind, `${NADE[g.kind] || g.kind} by ${name(g.slot)}`, { side: g.side, t1: g.t1 != null && g.t1 > g.t ? g.t1 : null, t0: g.t0 });
  });
  return out.sort((a, b) => a.t - b.t);
}

// what the timeline's marks mean (the Keys panel lists them): [class, words]
export const LEGEND = [['k-kill s-T', 'a kill, in the killer\'s colour'], ['k-contact', 'first contact'], ['k-setup', 'the setup moment'],
  ['k-plant', 'the plant'], ['k-defuse', 'the defuse'], ['k-sign', 'the sign'], ['k-hl', 'a highlight'], ['k-smoke', 'smoke'],
  ['k-flash', 'flash'], ['k-he', 'HE'], ['k-molotov', 'molotov or incendiary'], ['k-decoy', 'decoy']];
const NADE = { smoke: 'smoke', flash: 'flash', he: 'HE', molotov: 'molotov', incendiary: 'incendiary', decoy: 'decoy' };

// ── the timeline: lanes under the seek bar, on the seek bar's scale ──────────────────────────────────────────────
const LANES = [['marks', 'Marks', 'Marks'], ['round', 'Round', 'Round'], ['kills', 'Kills', 'Kills'], ['CT', 'CT utility', 'CT'], ['T', 'T utility', 'T']];
export function makeTimeline(host, { C, onSeek, tip }) {
  host.innerHTML = `<div class="tl-lanes">${LANES.map(([k, w, short]) => `<div class="tl-lane" data-lane="${k}"><span class="tl-name" data-short="${short}">${w}</span>` +
    `<div class="tl-track"></div></div>`).join('')}<div class="tl-axis"><span class="tl-name"></span><div class="tl-track"></div></div>` +
    `<div class="tl-play" aria-hidden="true"></div><div class="tl-ghost" aria-hidden="true"></div></div>`;
  const lanes = Object.fromEntries(LANES.map(([k]) => [k, host.querySelector(`[data-lane="${k}"] .tl-track`)]));
  const play = host.querySelector('.tl-play'), ghost = host.querySelector('.tl-ghost'), axis = host.querySelector('.tl-axis .tl-track');
  let hi = 1, R = null, evs = [], box = null, at = 0;
  // `end`: the scale's end when it is not the round's (a longer round on the same radar)
  function build(round, events, end) {
    R = round; hi = end || round.t1; evs = events;
    Object.values(lanes).forEach(l => { l.innerHTML = ''; });
    events.forEach((e, n) => {
      const el = document.createElement('button');
      el.type = 'button'; el.dataset.n = n;
      el.className = `tl-ev k-${e.kind}${e.side ? ` s-${e.side}` : ''}${e.hs ? ' hs' : ''}`;
      el.style.left = pct(e.t, hi);
      el.setAttribute('aria-label', `${clockShort(C, R, e.t)} ${e.text}`);
      if (e.t1 != null && e.t1 > e.t) {             // how long it lasts (a smoke, a fire, a span): a bar behind it
        const bar = document.createElement('i');
        bar.className = `tl-bar k-${e.kind}`;
        Object.assign(bar.style, { left: pct(e.t, hi), width: `${(Math.min(e.t1, hi) - e.t) / hi * 100}%` });
        lanes[e.lane].appendChild(bar);
      }
      lanes[e.lane].appendChild(el);
      // the view's sign and moments named on their lane, not only in the tooltip: they are why the round is open
      if (e.lane === 'marks' && (e.kind === 'sign' || e.kind === 'mark') && e.text) {
        const lab = document.createElement('span');
        lab.className = `tl-evlab${e.t / hi > 0.7 ? ' r' : ''}`;
        lab.textContent = e.text; lab.style.left = pct(e.t, hi);
        lanes[e.lane].appendChild(lab);
      }
    });
    LANES.forEach(([k]) => { lanes[k].parentElement.hidden = k === 'marks' && !events.some(e => e.lane === 'marks'); });
    const step = hi > 150 ? 30 : 15;
    axis.innerHTML = Array.from({ length: Math.floor(hi / step) + 1 }, (_, k) => k * step).filter(t => t > 0 && t < hi - 3)
      .map(t => `<span style="left:${pct(t, hi)}">${clockShort(C, R, t)}</span>`).join('');
  }
  const timeAt = x => { const r = axis.getBoundingClientRect(); return Math.max(0, Math.min(hi, (x - r.left) / Math.max(1, r.width) * hi)); };
  // a line over the lanes at time t: the track's place in the host is measured once per size, not per frame, and the
  // line moved by a transform (no layout)
  const lineAt = (node, t) => {
    if (!box || !box.w) { const r = axis.getBoundingClientRect(), o = host.getBoundingClientRect(); box = { x: r.left - o.left, w: r.width }; }
    node.style.transform = `translateX(${(box.x + t / hi * box.w).toFixed(1)}px)`;
  };
  if (typeof ResizeObserver === 'function') new ResizeObserver(() => { box = null; if (R) lineAt(play, at); }).observe(host);
  host.addEventListener('click', e => {
    const ev = e.target.closest('.tl-ev');
    if (ev) { onSeek(evs[+ev.dataset.n].t, evs[+ev.dataset.n]); return; }
    if (e.target.closest('.tl-track') && R) onSeek(timeAt(e.clientX), null, true);
  });
  host.addEventListener('pointermove', e => {
    const ev = e.target.closest('.tl-ev');
    if (!R) return;
    if (ev) {
      const x = evs[+ev.dataset.n];
      tip.show(ev, `<b>${esc(clockShort(C, R, x.t))}</b> ${esc(x.text)}${x.weapon ? ` <span class="faint">${esc(x.weapon)}${x.hs ? ', headshot' : ''}</span>` : ''}` +
        (x.title ? `<br><span class="faint">${esc(x.title)}</span>` : ''));
    } else tip.hide();
    const inTrack = !!e.target.closest('.tl-track');
    ghost.hidden = !inTrack;
    if (inTrack) { const t = timeAt(e.clientX); lineAt(ghost, t); ghost.dataset.t = clockShort(C, R, t); }
  });
  host.addEventListener('pointerleave', () => { tip.hide(); ghost.hidden = true; });
  return { build, update: t => { at = t; if (R) lineAt(play, t); }, events: () => evs };
}

// one tooltip for the replay (the timeline's events), placed above what it describes
export function makeTip(root) {
  const el = document.createElement('div');
  el.className = 'rp-tip'; el.hidden = true; el.setAttribute('role', 'tooltip');
  root.appendChild(el);
  return {
    show(target, html) {
      el.innerHTML = html; el.hidden = false;
      const r = target.getBoundingClientRect(), o = root.getBoundingClientRect(), w = el.offsetWidth;
      el.style.left = `${Math.max(4, Math.min(o.width - w - 4, r.left - o.left + r.width / 2 - w / 2))}px`;
      el.style.top = `${r.top - o.top - el.offsetHeight - 8}px`;
    },
    hide() { el.hidden = true; },
  };
}
