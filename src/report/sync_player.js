// Panes synced at the hit, for the formation page's pair player (inlined after playmatch_player.js): `paneStarts`
// gives each pane's start on the player's one clock, `seekMarks` draws marks on the player's seek bar (the setup
// moment).

// synced at the hit, the clock's 0 is every pane's setup moment (each pane from its own setup less `sync` s); from the
// round start, every pane from freeze end less the page's lead. rows: [{key, st}] (st: the setup moment)
function paneStarts(rows, mode, sync, lead) {
  const hit = mode !== 'start';
  return { occ: rows.map(p => ({ key: p.key, start: hit ? p.st : 0 })), lead: hit ? sync : lead };
}

// marks on the seek bar of `duo` at clock times: [{t, cls, title}], one per distinct time and class
function seekMarks(duo, player, marks) {
  const ctl = duo && duo.querySelector('.ctl'), scrub = ctl && ctl.querySelector('input');
  if (!ctl || !player) return;
  ctl.querySelectorAll('.smark').forEach(x => x.remove());
  const span = player.hi - player.lo, seen = new Set();
  if (!span) return;
  marks.forEach(m => {
    const id = `${m.cls || ''}|${m.t.toFixed(2)}`;
    if (seen.has(id)) return;
    seen.add(id);
    const f = Math.max(0, Math.min(1, (m.t - player.lo) / span));
    const mk = Object.assign(document.createElement('span'), { className: `smark ${m.cls || ''}`.trim(), title: m.title || '' });
    mk.style.left = `${scrub.offsetLeft + f * scrub.offsetWidth}px`;
    mk.dataset.t = m.t.toFixed(2);
    ctl.appendChild(mk);
  });
}
if (typeof module !== 'undefined') module.exports = { paneStarts };      // src/tests/test_formation.py runs it in node
