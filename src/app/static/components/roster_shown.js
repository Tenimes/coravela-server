// Who the report shows: the Demos page's "Show in the report" switch per player (team.json's roster `shown`), by
// default the regulars shown and the stand-ins hidden. A view drops the hidden ones from its player lists; nothing is
// computed again (a hidden player's rounds still count in every team figure). Results name a player by steamid
// (`id`, `steamid`) or only by name, so both are matched. app.js sets the team before each view renders.

let current = null;

export const shown = (p) => (p.shown != null ? !!p.shown : !p.stand_in);

export function setTeam(team) { current = team || null; }

function hidden() {
  const out = new Set();
  ((current && current.roster) || []).filter((p) => !shown(p)).forEach((p) => {
    out.add(String(p.steamid));
    if (p.name) out.add(p.name);
  });
  return out;
}

/** `list` without the players the team hides; `key(x)`: the ids and names an item is known by */
export function visible(list, key = (x) => [x.id, x.steamid, x.sid, x.name]) {
  const h = hidden();
  if (!h.size || !Array.isArray(list)) return list;
  return list.filter((x) => !key(x).some((k) => k != null && h.has(String(k))));
}
