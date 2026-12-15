// The app's routes (hash URLs) and the view module of each: the one table the router, the tabs and the tests read.
// Pure: no DOM, so `node` can import it (src/tests/test_app_shell.py checks the table).
//
// A route's path uses :name for a part of the URL; `side` limits it to one side; `redirect` sends a bare level to
// its first tab. The pushing tab is CT only and the change-of-plan tab T only: on the other side each one sends you
// to its counterpart, so switching sides keeps your place.

export const SIDES = ['T', 'CT'];
// the change-of-plan tab is switched off for now: no tab, its address and the CT side's switch go to Findings. Its
// view (views/indicators_plan_changes.js) and results stay; true brings it back
export const PLAN_CHANGES = false;

export const ROUTES = [
  { name: 'welcome', path: '', view: 'welcome', title: 'Add a team' },
  { name: 'team', path: 'team/:id', view: 'team_overview', title: 'Overview' },
  { name: 'demos', path: 'team/:id/demos', view: 'demos', title: 'Demos' },
  { name: 'ask', path: 'team/:id/ask', view: 'ask', title: 'Ask' },
  { name: 'replay', path: 'team/:id/replay', view: 'replay', title: 'Replay' },
  { name: 'map', path: 'team/:id/map/:map', view: 'map_overview', title: 'Map overview' },
  { name: 'side', path: 'team/:id/map/:map/:side', redirect: 'formations' },
  { name: 'formations', path: 'team/:id/map/:map/:side/formations', view: 'formations', title: 'Formations' },
  { name: 'indicators', path: 'team/:id/map/:map/:side/indicators', redirect: 'findings' },
  { name: 'findings', path: 'team/:id/map/:map/:side/indicators/findings', view: 'indicators_findings', title: 'Findings' },
  { name: 'plays', path: 'team/:id/map/:map/:side/indicators/plays', view: 'indicators_plays', title: 'All signs' },
  { name: 'economy', path: 'team/:id/map/:map/:side/indicators/economy', view: 'indicators_economy', title: 'Economy' },
  { name: 'pushing', path: 'team/:id/map/:map/:side/indicators/pushing', view: 'indicators_pushing', title: 'Pushing',
    side: 'CT', counterpart: PLAN_CHANGES ? 'plan-changes' : 'findings' },
  PLAN_CHANGES
    ? { name: 'plan-changes', path: 'team/:id/map/:map/:side/indicators/plan-changes', view: 'indicators_plan_changes',
      title: 'Change of plan', side: 'T', counterpart: 'pushing' }
    : { name: 'plan-changes', path: 'team/:id/map/:map/:side/indicators/plan-changes', redirect: 'findings' },
];

const BY_NAME = Object.fromEntries(ROUTES.map((r) => [r.name, r]));
// the indicators' tabs, in order (the findings first, the old search behind All signs); the fourth depends on the side
export const INDICATOR_TABS = { T: ['findings', 'plays', 'economy', ...(PLAN_CHANGES ? ['plan-changes'] : [])], CT: ['findings', 'plays', 'economy', 'pushing'] };
export const SECTION_OF = { formations: 'formations', findings: 'indicators', plays: 'indicators', economy: 'indicators',
  pushing: 'indicators', 'plan-changes': 'indicators' };

export function route(name) {
  const r = BY_NAME[name];
  if (!r) throw new Error(`no route ${name}`);
  return r;
}

/** '#/team/fut/map/ancient' -> parts after '#/', without empty ones and without a query. */
function parts(hash) {
  const h = (hash || '').replace(/^#?\/?/, '').split('?')[0];
  return h.split('/').filter(Boolean).map((p) => {
    try { return decodeURIComponent(p); } catch { return p; }
  });
}

/** The route a hash shows: {name, view, params, title}, {redirect: hash} for a bare level or a tab the side does
 *  not have, or {name: 'not-found'}. */
export function match(hash) {
  const got = parts(hash);
  for (const r of ROUTES) {
    const want = r.path ? r.path.split('/') : [];
    if (want.length !== got.length) continue;
    const params = {};
    let ok = true;
    for (let i = 0; i < want.length && ok; i++) {
      if (want[i].startsWith(':')) params[want[i].slice(1)] = got[i];
      else ok = want[i] === got[i];
    }
    if (!ok) continue;
    if ('side' in params && !SIDES.includes(params.side)) {
      const up = SIDES.find((s) => s.toLowerCase() === String(params.side).toLowerCase());
      if (!up) return { name: 'not-found', params };
      return { redirect: href(r.name, { ...params, side: up }, r.redirect) };
    }
    if (r.redirect) return { redirect: href(r.redirect, params) };
    if (r.side && params.side !== r.side) return { redirect: href(r.counterpart, params) };
    return { name: r.name, view: r.view, title: r.title, params };
  }
  return { name: 'not-found', params: {} };
}

/** The hash of a route with these params ('#/team/fut/map/ancient/T/formations'). */
export function href(name, params = {}, then = null) {
  const r = route(name);
  const path = r.path.split('/').filter(Boolean).map((p) => {
    if (!p.startsWith(':')) return p;
    const v = params[p.slice(1)];
    if (v == null || v === '') throw new Error(`route ${name} needs ${p.slice(1)}`);
    return encodeURIComponent(v);
  }).join('/');
  const out = `#/${path}`;
  return then ? href(then, params) : out;
}

/** The same place on the other side (a tab that side does not have goes to its counterpart). */
export function onSide(name, params, side) {
  const r = route(name);
  if (!('side' in params) && !r.path.includes(':side')) return href('formations', { ...params, side });
  const target = r.side && r.side !== side ? r.counterpart : name;
  return href(target, { ...params, side });
}
