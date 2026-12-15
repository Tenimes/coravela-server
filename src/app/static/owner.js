// Whose the browser's copies are. The page keeps the open conversations in sessionStorage and the view settings in
// localStorage, both by team only: without this the next login in the same browser would see, and save as his own, the
// last one's chat. claim(user) runs before the first view; an app without users never calls it.

const OURS = /^(coravela\.|cv\.)/;
const OWNER = 'coravela-owner';            // outside OURS: never cleared or put away with the rest
const AWAY = 'coravela-kept.';             // + user: his view settings while another login uses the browser

const ours = (store) => Object.keys(store).filter((k) => OURS.test(k));
const clear = (store) => ours(store).forEach((k) => store.removeItem(k));

/** The tab's conversations go (at a logout, or when another login takes the tab); the server has each user's own. */
export function forgetTab() {
  try { clear(sessionStorage); sessionStorage.removeItem(OWNER); } catch { /* storage off: nothing kept */ }
}

/** The browser's copies become `user`'s: another login's chats are dropped, his view settings put away, `user`'s put back. */
export function claim(user) {
  try {
    if (sessionStorage.getItem(OWNER) !== user) {
      forgetTab();
      sessionStorage.setItem(OWNER, user);
    }
  } catch { /* storage off */ }
  try {
    const last = localStorage.getItem(OWNER);
    if (last === user) return;
    if (last) localStorage.setItem(AWAY + last, JSON.stringify(Object.fromEntries(ours(localStorage).map((k) => [k, localStorage.getItem(k)]))));
    clear(localStorage);
    Object.entries(JSON.parse(localStorage.getItem(AWAY + user) || '{}')).forEach(([k, v]) => localStorage.setItem(k, v));
    localStorage.setItem(OWNER, user);
  } catch { /* storage off or full */ }
}
