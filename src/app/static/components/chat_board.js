// The Ask chat's one visual is the shared replay (components/replay.js) as an inline map (its chrome: 'map': the radar
// with the replay's own players, names, weapons and grenades, a slim seek bar, no panels or round chips), mounted in
// its card: a tactical board (designs/chat_design.md section 5d: the server made the board a packed round,
// src/app/chat/board_round.py), the coach's own board (section 5e) or a result's rounds (section 5b:
// src/app/chat/radar.py, each round at the event it counted). Either way the server sends the replay's open() options
// as `replay` (the rounds with their marks and highlights, a board's badge as the replay's sign). This card only
// holds the inline map; its buttons are in the replay's own row: Edit (a board: the view takes it into the editor,
// components/chat_edit.js) and Full (the same rounds in the full replay over the app).
//
//   boardHtml(held, uid) -> the card (the view mounts the replay into its .chat-board__replay); held: a show entry's
//                           board or radar, {replay, caption?, ranked?}
//   markRanked(card, j)   -> the ranked list's round j marked as the one on the map
//
// A situation search's rounds (`ranked`, src/app/chat/analyst_tools.replay: closest first, each opened at its matched
// moment) are listed under the map, each with its clock, its closeness in words and what happened next; a click
// steps the map to that round (the view: the list's buttons carry data-rank), as Previous / Next do.
//   boardOpts(held, team, paused, {onFull, onEdit}) -> the inline map's open() options
//   fullOpts(held, team) -> the full replay's

import { esc } from './chat_text.js';

export function boardHtml(held, uid) {
  if (!held || !held.replay) return '';
  const label = held.caption || held.replay.title || 'The rounds in the replay';
  const ranked = Array.isArray(held.ranked) && held.ranked.length > 1 ? rankedHtml(held.ranked) : '';
  return `<section class="chat-card chat-card--visual chat-board" data-board="${esc(uid)}" aria-label="${esc(label)}">
    <div class="chat-board__replay"></div>${ranked}</section>`;
}

function rankedHtml(ranked) {
  return `<ol class="chat-ranked" aria-label="The closest rounds, closest first">${ranked.map((r, j) => `<li>
    <button type="button" class="chat-ranked__b" data-rank="${j}"${j === 0 ? ' aria-current="true"' : ''} title="Show this round on the map">
      <span class="chat-ranked__n">${j + 1}</span><span class="chat-ranked__l">${esc(r.label || r.key)}</span>
      <span class="chat-ranked__a">${esc([r.alike, r.clock].filter(Boolean).join(' · '))}</span>
      ${r.next || r.won ? `<span class="chat-ranked__x">${esc([r.next, r.won].filter(Boolean).join('; '))}</span>` : ''}</button></li>`).join('')}</ol>`;
}

export function markRanked(card, j) {
  card?.querySelectorAll('.chat-ranked__b').forEach((b) => {
    if (+b.dataset.rank === j) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current');
  });
}

// a search over the coach's own team's rounds names that team (held.replay.team): its rounds are fetched from it
export const fullOpts = (held, team) => ({ mode: 'round', j: 0, team, ...held.replay });

export function boardOpts(held, team, paused = false, { onFull = null, onEdit = null } = {}) {
  const actions = [
    ...(onEdit && held.edit ? [{ label: 'Edit', title: 'Move, add or remove pieces, then ask about it', onClick: onEdit }] : []),
    ...(onFull ? [{ label: 'Full', title: 'Open it in the full replay', onClick: onFull }] : [])];
  return { ...fullOpts(held, team), chrome: 'map', paused, ...(actions.length ? { actions } : {}) };
}
