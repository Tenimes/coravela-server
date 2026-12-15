// A small loading mark for a part of a page that waits on the server: three amber dots that rise in turn beside a
// short line of words, so the page reads as working and not frozen (components/loading.css, the theme's tokens;
// with reduced motion the dots stand still). Its stylesheet is linked when the module is first imported.
//
//   loadingHtml(label = 'Loading', {block}) -> the markup, a status for screen readers; block: centred in its box

import { esc } from './badge.js';

const CSS = new URL('./loading.css', import.meta.url).href;
if (typeof document !== 'undefined' && !document.querySelector(`link[href="${CSS}"]`)) {
  document.head.append(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: CSS }));
}

export function loadingHtml(label = 'Loading', { block = false } = {}) {
  return `<span class="cv-loading${block ? ' cv-loading--block' : ''}" role="status">`
    + `<span class="cv-loading__dots" aria-hidden="true"><i></i><i></i><i></i></span><span class="cv-loading__l">${esc(label)}</span></span>`;
}
