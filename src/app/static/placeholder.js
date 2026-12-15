// A view that is not built yet: its title, what it will show, and which of the results it reads are computed.
// The router uses it for a view module that does not exist; the placeholder views call it until their owner
// replaces them.

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const size = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} kB`);

/** reads: the result files the view needs, as [map or 'general', 'kind_side' or 'kind'] */
export async function placeholder(el, ctx, { title, lines = [], reads = [] }) {
  el.innerHTML = `<section class="note-panel" aria-labelledby="ph-title">
    <h2 class="display" id="ph-title">${esc(title)}</h2>
    ${lines.map((l) => `<p>${esc(l)}</p>`).join('')}
    <div class="facts" data-reads></div>
  </section>`;
  const id = ctx.params && ctx.params.id;
  if (!reads.length || !id) return;
  let have = { maps: {}, general: {} };
  try { have = await ctx.api.get(`/teams/${encodeURIComponent(id)}/results`, { signal: ctx.signal }); } catch { /* shown as not computed */ }
  const box = el.querySelector('[data-reads]');
  box.innerHTML = reads.map(([where, kind]) => {
    const n = where === 'general' ? have.general[kind] : (have.maps[where] || {})[kind];
    return `<span class="chip${n ? ' ok' : ''}"><i></i>${esc(kind.replace(/_/g, ' '))}: ${n ? `computed, ${size(n)}` : 'not computed yet'}</span>`;
  }).join('');
}
