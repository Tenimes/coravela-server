// Team overview (#/team/<id>): what a coach takes in at a glance, in this order: who does what (a card a player,
// results/general/roles.json, src/app/compute/roles.py), pace (results/general/pace.json, src/app/compute/pace.py), then
// economy, movement and saves (components/economy_panel.js, movement_panel.js, saves_panel.js). Each section is its
// title with a "?" (how it is read), one visual on 8 columns with its key numbers on the other 4, a finding of a few
// words only where the visual cannot show it, and one Details fold. A number appears once; the other teams are their
// opponents in the same matches, on the same side.

import { NB, bandKey, details, esc, few, head, kpi, kpis, meter, missing, of, pct, rateText, result, secs, split, style, sub } from './overview_parts.js';
import { movementPanel } from '../components/movement_panel.js';
import { economyPanel } from '../components/economy_panel.js';
import { savesPanel } from '../components/saves_panel.js';
import * as Y from '../components/symbol.js';
import { visible } from '../components/roster_shown.js';
import { teamSummary } from '../components/team_summary.js';

const ROLE_ROWS = [
  // [the card's label, value of a player, the role it backs, what it counts]
  ['AWP', (c) => c.awp.rounds, 'AWPer', 'an AWP'],
  ['Entry', (c) => c.entry.entries, 'Entry', 'first onto the site'],
  ['Lurk', (c) => c.lurk.rounds, 'Lurker', 'lurking'],
];
const MIN_RATE_N = 20;          // under this many rounds a share is shown as its count (designs/visual_language.md section 5)

export async function render(el, ctx) {
  style();
  const id = ctx.params.id;
  const base = `/teams/${encodeURIComponent(id)}/results/general`;
  const [roles, pace, saves, economy, movement] = await Promise.all(
    ['roles', 'pace', 'saves', 'economy', 'movement'].map((k) => result(ctx, `${base}/${k}`)));
  el.innerHTML = `<div class="ovw">
    ${roles ? shortSection(teamSummary({ roles, pace, saves, economy, movement }, ctx.team?.played)) : ''}
    ${roles ? rolesSection(roles, ctx.team?.played) : missing('Who does what', id)}
    ${pace ? paceSection(pace) : missing('Pace', id)}
    ${await economyPanel(ctx)}
    ${await movementPanel(el, ctx)}
    ${await savesPanel(ctx, el)}
  </div>`;
}

// ── roles ────────────────────────────────────────────────────────────────────

// `played`: the team's matches and maps (GET /teams/<id>); the result's `matches` counts demo files (a map in parts twice)
/** "Summary": the team in a paragraph (components/team_summary.js) */
function shortSection(text) {
  return text ? `<section class="ovw-sec ovw-short" aria-labelledby="ovw-short">
    ${head('ovw-short', 'Summary', '', `Read from every map's results below. A trait is said only when the team differs from the
      teams they played and the difference holds up in these rounds; the exact counts are in each section.`)}
    ${text}
  </section>` : '';
}

function rolesSection(r, played) {
  const n = r.rounds.T + r.rounds.CT;
  const from = played ? `${played.matches} matches, ${played.maps} maps` : `${r.matches} demos`;
  return `<section class="ovw-sec" aria-labelledby="ovw-roles">
    ${head('ovw-roles', 'Who does what', '', `${n} rounds from ${from} (${r.rounds.T} on T, ${r.rounds.CT} on CT). A role is
      named for the player who leads ${esc(r.team)} in it, when he clears the bar; its bar is solid. The in-game leader is not named:
      ${esc(r.igl)}. Entry: first onto the site. Duels: opening duels won on T. Grenades: a T round.`)}
    ${playerCards(r)}
    ${details('', versus(r))}
  </section>`;
}

/** a share as the card prints it: the percentage, or the count when the rounds are few */
const rate = (x) => (x && x.n >= MIN_RATE_N ? pct(x.share) : of(x));

/** a card a player: his name, his roles as symbols (the only ones on the card), then his numbers as small bars in
 *  words, the role's leader solid. No spot on the map: the overview reads every map together */
function playerCards(r) {
  const top = Math.max(...r.players.map((x) => x.support.grenades || 0), 1);
  const row = (label, value, share, hot, aria, few_ = false) => `<li class="${hot ? 'is-hot' : ''}${few_ ? ' is-few' : ''}">
      <span>${label}</span><b>${value}</b>${meter(share, { hot, label: aria })}</li>`;
  const shown = visible(r.players);
  const cards = shown.map((c) => {
    const roles = new Set(c.roles.map((x) => x.role));
    const op = c.opening.T, g = c.support.grenades;
    const tags = [...c.roles.map((x) => Y.role(x.role, x.why)), ...(c.standin ? ['<span>stand-in</span>'] : [])].join('');
    const about = `${c.rounds.T} T and ${c.rounds.CT} CT rounds, ${c.kills.T + c.kills.CT} kills, ${pct(c.traded.share)} of his deaths traded`;
    const duel = { k: op.won, n: op.taken, share: op.taken ? op.won / op.taken : null };
    return `<li class="ovw-pc${c.standin ? ' is-standin' : ''}" title="${esc(about)}">
      <h3 class="ovw-pc__name">${esc(c.name)}</h3>
      <p class="ovw-pc__role">${tags || '&nbsp;'}</p>
      <ul class="ovw-pc__bars">
        ${ROLE_ROWS.map(([label, get, role, what]) => {
          const x = get(c);
          return row(label, rate(x), x.share, roles.has(role), `${what}: ${rateText(x)}`, few(x.n));
        }).join('')}
        ${row('Duels', op.taken ? rate(duel) : '–', duel.share, false, `opening duels on T: won ${op.won} of ${op.taken}`, few(op.taken))}
        ${row('Grenades', g ?? '–', g == null ? null : g / top, roles.has('Support'), `${g} grenades a T round`)}
      </ul>
    </li>`;
  }).join('');
  return `<ol class="ovw-pcs" style="--n: ${shown.length}" aria-label="The players">${cards}</ol>`;
}

function versus(r) {
  const v = r.versus;
  // a hidden player (a stand-in) who leads a role is not named: the line says a stand-in instead
  const leader = (role) => {
    const c = r.players.find((p) => p.roles.some((x) => x.role === role));
    return c && !visible([c]).length ? { ...c, name: 'a stand-in' } : c;
  };
  const row = (name, who, team, others, note) => `<li class="ovw-vs${few(team && team.n) ? ' is-few' : ''}">
      <b class="num">${pct(team && team.share)}</b>
      <span class="ovw-vs__name">${esc(name)}<small>${who}</small></span>
      <span class="ovw-vs__bar">${meter(team && team.share, { mark: others, hot: true, label: `${name}: ${rateText(team)}, other teams ${pct(others)}` })}
      <small>${note}</small></span>
    </li>`;
  const role = (key, roleName, what) => {
    const x = v[key];
    const who = leader(roleName);
    return row(roleName, who ? `${esc(who.name)}, ${what} in ${of(x.team)}` : `nobody clears the bar; best ${rateText(x.team)}`,
      x.team, x.median, `other teams ${pct(x.median)}, the median of ${x.others.length}`);
  };
  const duel = (side) => {
    const x = v[`opening_${side}`];
    return row(`Opening duels won on ${side}`, `${of(x.team)} rounds' first kill`, x.team, x.others.share, `other teams ${rateText(x.others)}`);
  };
  return `<div class="ovw-versus">
    ${sub('Against the other teams', `${v.teams} teams, ${v.rounds.T}${NB}T and ${v.rounds.CT}${NB}CT rounds`)}
    <ol>
      ${role('awp', 'AWPer', 'an AWP')}
      ${role('entry', 'Entry', 'first onto the site')}
      ${role('lurk', 'Lurker', 'lurking')}
      ${duel('T')}
      ${duel('CT')}
      ${row('Deaths traded', `${of(v.traded.team)} deaths`, v.traded.team, v.traded.others.share, `other teams ${rateText(v.traded.others)}`)}
    </ol>
  </div>`;
}

// ── pace ─────────────────────────────────────────────────────────────────────

function paceSection(p) {
  const team = esc(p.team);
  const T = p.all.T, R = p.rule.round_sec;
  const tm = T.team, ot = T.others, ct = p.all.CT;
  const tempoBars = ['fast', 'normal', 'slow', 'no hit'].map((k) => {
    const a = tm.n ? tm.tempo[k] / tm.n : null, b = ot.n ? ot.tempo[k] / ot.n : null;
    return `<div><span>${k === 'no hit' ? 'No hit' : k[0].toUpperCase() + k.slice(1)}</span>${meter(a, { mark: b, hot: true, label: `${k}: ${pct(a)}, other teams ${pct(b)}` })}<b>${pct(a)}</b></div>`;
  }).join('');
  return `<section class="ovw-sec" aria-labelledby="ovw-pace">
    ${head('ovw-pace', 'Pace', '', `Seconds from the end of the freeze time, medians, on T over ${tm.n} rounds (the other teams: ${ot.n}). A band
      is the middle half of the rounds, its dot the median; the line under it and a bar's tick are the other teams. The hit: the move onto a
      site (${tm.hit.n} of ${tm.n} rounds). First contact: the first firearm damage or kill. Set on CT: ${team} on CT, the last of them holding his spot
      (${ct.team.set.n} of ${ct.team.n} CT rounds). Fast: the hit by ${p.rule.fast_until}${NB}s; slow: from ${p.rule.slow_from}${NB}s.`)}
    ${split(`${roundLine(T, R, team)}<div class="ovw-ct ovw-tempo--steps">${sub('Tempo of the hit')}<div class="ovw-tempo">${tempoBars}</div></div>`, kpis([
      kpi(whole(tm.hit.median), 's', 'T hit', `other teams ${secs(ot.hit.median)}`),
      kpi(whole(tm.contact.median), 's', 'First contact', `other teams ${secs(ot.contact.median)}`),
      kpi(whole(ct.team.set.median), 's', 'Set on CT', `their own CT rounds, other teams ${secs(ct.others.set.median)}`),
    ]))}
    ${details('', `<p class="ovw-plain"><b class="num">${secs(ct.team.contact.median)}</b>First contact on CT, other teams ${secs(ct.others.contact.median)}</p>
      ${byPlan(T, team)}${perMatch(T, R, team)}`)}
  </section>`;
}

const whole = (t) => (t == null ? '–' : Math.round(t));
const at = (t, R) => `${(Math.max(0, Math.min(R, t)) / R * 100).toFixed(2)}%`;

function band(s, R, cls) {
  if (!s || !s.n) return '';
  return `<span class="ovw-band ${cls}" style="--a:${at(s.q1, R)};--b:${at(s.q3, R)};--m:${at(s.median, R)}"><i></i></span>`;
}

function axis(R) {
  const ticks = [];
  for (let t = 0; t <= R; t += 15) ticks.push(`<span style="--x:${at(t, R)}">${t}${t + 15 > R ? `${NB}s` : ''}</span>`);
  return `<div class="ovw-axis" aria-hidden="true">${ticks.join('')}</div>`;
}

function roundLine(T, R, team) {
  const rows = T.steps.map((s) => {
    const a = T.team[s.id], b = T.others[s.id];
    return `<li class="${few(a.n) ? 'is-few' : ''}" title="${esc(s.label)}: ${secs(a.median)}, ${a.n} rounds; other teams ${secs(b.median)}">
      <span class="ovw-line__label">${esc(s.label)}</span>
      <span class="ovw-line__track" role="img" aria-label="${esc(s.label)}: ${team} ${secs(a.median)} (middle half ${secs(a.q1)} to ${secs(a.q3)}), other teams ${secs(b.median)}">
        ${band(b, R, 'is-others')}${band(a, R, 'is-team')}</span></li>`;
  }).join('');
  return `<div class="ovw-line ovw-line--steps">
    ${sub('The T round, step by step')}
    <ol>${rows}</ol>${axis(R)}${bandKey(team)}
  </div>`;
}

function byPlan(T, team) {
  const tr = (label, x) => `<tr class="${few(x.team.n) ? 'is-few' : ''}">
      <th scope="row">${esc(label)}</th><td>${x.team.n}</td><td>${secs(x.team.hit.median)}</td><td>${secs(x.others.hit.median)}<small> (${x.others.n})</small></td>
      <td>${secs(x.team.plant.median)}</td><td>${x.team.n ? pct(x.team.tempo.fast / x.team.n) : '–'}</td></tr>`;
  const rows = T.by_plan.filter((x) => x.team.n).map((x) => tr(x.label, x)).join('');
  // the round's four buy classes (layer 2): its eco holds the economy's eco and half buys
  const buys = T.by_buy.map((x) => tr(x.buy === 'eco' ? 'Eco or half buy' : x.buy[0].toUpperCase() + x.buy.slice(1), x)).join('');
  const thead = (what) => `<thead><tr><th scope="col">${what}</th><th scope="col">Rounds</th><th scope="col">Hit</th><th scope="col">Others' hit</th><th scope="col">Plant</th><th scope="col">Fast</th></tr></thead>`;
  return `<div class="ovw-ct">${sub('By plan and by buy', `medians; a plan is read from the round's setup, the buy is ${team}'s`)}<div class="ovw-tables">
    <div class="ovw-scroll"><table class="ovw-table">${thead('Plan')}<tbody>${rows}</tbody></table></div>
    <div class="ovw-scroll"><table class="ovw-table">${thead('Buy')}<tbody>${buys}</tbody></table></div>
  </div></div>`;
}

function perMatch(T, R, team) {
  const rows = T.matches.map((m) => `<li class="${few(m.team.hit.n) ? 'is-few' : ''}">
      <span class="ovw-line__label">${esc(m.opponent || m.demo)}<small>${m.team.hit.n ? `hit ${secs(m.team.hit.median)}, ${m.team.hit.n}${NB}hits` : 'no hits'}</small></span>
      <span class="ovw-line__track" role="img" aria-label="against ${esc(m.opponent || m.demo)}: ${team} hit ${secs(m.team.hit.median)}, the opponent ${secs(m.others.hit.median)}">
        ${band(m.others.hit, R, 'is-others')}${band(m.team.hit, R, 'is-team')}</span></li>`).join('');
  return `<div class="ovw-line ovw-line--matches">${sub('The hit, match by match', 'under each, the opponent\'s own T hits')}<ol>${rows}</ol>${axis(R)}</div>`;
}
