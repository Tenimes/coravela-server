// The pages' shared words (src/report/glossary.py writes window.CV_CONF before this script): one clock for a moment
// ("1:42 left (13 s in)", "12 s after the plant", src/clock.py's `moment`), durations ("for 34 s"), the three
// verdicts against the other teams and the badges in plain words.
(function () {
  'use strict';
  const C = (typeof window !== 'undefined' && window.CV_CONF) || { verdicts: ["can't tell yet", 'every team does it', "this team's own"], badges: {}, round_time: 115, plant_tol: 0.125 };
  const mmss = s => { s = Math.max(0, Math.floor(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
  const since = s => { s = Math.max(0, Math.floor(s)); return s < 60 ? `${s} s` : mmss(s); };
  const moment = (t, plant) => (t == null ? '' : t < 0 ? 'before the round'
    : plant != null && t - plant > C.plant_tol ? `${since(t - plant)} after the plant` : `${mmss(C.round_time - t)} left (${Math.floor(t)} s in)`);
  // a play-matching / formation label (theirs / standard / shared / unclear) as a verdict index
  const OLD = { theirs: 2, standard: 1, shared: 0, unclear: 0 };
  const verdict = v => C.verdicts[typeof v === 'number' ? v : OLD[v] != null ? OLD[v] : 0];
  const CLS = ['unsure', 'every', 'own'];
  const verdictClass = v => CLS[typeof v === 'number' ? v : OLD[v] != null ? OLD[v] : 0];
  const metres = u => `${Math.round(u * (C.unit_m || 0.0254))} m`;
  const api = { mmss, since, moment, metres, verdict, verdictClass, rule: C.rule || '', badges: C.badges || {}, team: C.team };
  if (typeof window !== 'undefined') window.CV = api;
  if (typeof module !== 'undefined') module.exports = api;
})();
