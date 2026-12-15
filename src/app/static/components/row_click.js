// A row that lights up whole on hover answers a click anywhere on it, as its first button does: the lists below
// lit the row but only their button (often a word in one cell) took the click. A click on any other control of the
// row (a checkbox, a second button, a link) keeps its own meaning. Not the Demos table: its one button deletes.
const ROWS = [
  '.fm-row', '.fm-famr',          // Setups: each setup and plan
  '.fm-mem tbody tr',             // a setup's rounds, the other teams' rounds like it, rounds in no setup
  '.rp-r',                        // the replay's Rounds list
  '.rpv__tbl tbody tr',           // the Replay tab's rounds
  '.tbl tbody tr',                // the indicator tabs' tables (pushes, plan changes)
].join(', ');
const OWN = 'button, a, input, select, textarea, label, summary, [role="button"], [contenteditable]';

export function listen(root) {
  root.addEventListener('click', (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.target.closest(OWN)) return;
    if (String(window.getSelection() || '')) return;      // selecting a row's text is not a click on it
    const row = e.target.closest(ROWS);
    const b = row && row.querySelector('button:not([disabled])');
    if (b) b.click();
  });
}
