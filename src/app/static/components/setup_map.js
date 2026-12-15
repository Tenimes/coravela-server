// The mini-maps of the Formations view (views/formations.js, components/player_card.js): the radar in grey, cropped to
// what it shows. `setupMap`: a setup as counts on the map's formation areas (a flat disc per area with players, sized
// by how many, its name and count beside it; a dead player's area marked). `holdMap`: a player's holds (his main area
// in ink, his other holds ash) over his teammates' spots in his rounds (small, dim). Both return an SVG string; the
// radar is one image URL (GET /api/formations/radar/<map>), its pixels the areas' and the holds' `px`.

let uid = 0;
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

// the square crop around points [x, y] (radar pixels): their box plus `pad`, at least `min` wide, inside the radar
export function crop(points, rpx, pad, min) {
  if (!points.length) return [0, 0, rpx];
  const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
  const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2;
  const w = Math.min(rpx, Math.max(min, Math.max(...xs) - Math.min(...xs) + 2 * pad, Math.max(...ys) - Math.min(...ys) + 2 * pad));
  return [Math.min(Math.max(0, cx - w / 2), rpx - w), Math.min(Math.max(0, cy - w / 2), rpx - w), w];
}

// the radar in grey: a picture under the data, never a colour of its own
function defs(id) {
  return `<defs><filter id="${id}-tint" color-interpolation-filters="sRGB"><feColorMatrix type="matrix" values="` +
    '0.3 0.4 0.1 0 0  0.3 0.4 0.1 0 0  0.3 0.4 0.1 0 0  0 0 0 1 0"/></filter></defs>';
}

function frame(id, [x0, y0, w], radar, rpx, label, body) {
  return `<svg class="smap" viewBox="${x0.toFixed(0)} ${y0.toFixed(0)} ${w.toFixed(0)} ${w.toFixed(0)}" role="img" aria-label="${esc(label)}">` +
    `${defs(id)}${radar ? `<image href="${esc(radar)}" x="0" y="0" width="${rpx}" height="${rpx}" filter="url(#${id}-tint)"/>` : ''}${body}</svg>`;
}

// a name pill beside a spot: left of it when the spot sits in the crop's right half
function pill(x, y, text, num, k, right) {
  const { w, h } = pillSize(text, num, k);
  return pillAt(right ? x - 14 * k - w : x + 14 * k, y - h / 2, text, num, k);
}

const pillSize = (text, num, k) => {
  const fs = 15 * k;
  return { fs, w: (text.length * 0.6 + String(num).length * 0.75 + 1.6) * fs, h: 1.7 * fs };
};

// a pill with its top-left corner at (px, py)
function pillAt(px, py, text, num, k) {
  const { fs, w, h } = pillSize(text, num, k);
  return `<g class="pl"><rect x="${px.toFixed(1)}" y="${py.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" rx="${(h / 2).toFixed(1)}"/>` +
    `<text x="${(px + 0.8 * fs).toFixed(1)}" y="${(py + h / 2).toFixed(1)}" dy="0.35em" style="font-size:${fs.toFixed(1)}px">${esc(text)} <tspan>${esc(num)}</tspan></text></g>`;
}

/** Each spot's pill placed so no two pills (nor a pill and another spot's dot) overlap: beside the dot first (the side
 *  facing the crop's middle), then above or below it, then further out; the first free place wins, in the order given.
 *  Returns per spot {px, py, w, h, moved} (moved: not beside its dot, so a thin line leads back to it). */
function placePills(pts, k, box) {
  const placed = [], gap = 3 * k, dot = 14 * k;
  const hits = (a, b) => a.x < b.x + b.w + gap && b.x < a.x + a.w + gap && a.y < b.y + b.h + gap && b.y < a.y + a.h + gap;
  const inBox = (r) => r.x >= box[0] && r.y >= box[1] && r.x + r.w <= box[0] + box[2] && r.y + r.h <= box[1] + box[2];
  const dots = pts.map((p) => ({ x: p.x - 5 * k, y: p.y - 5 * k, w: 10 * k, h: 10 * k }));
  return pts.map((p, i) => {
    const { w, h } = pillSize(p.name, p.main, k);
    const right = p.x > box[0] + box[2] * 0.62, beside = right ? p.x - dot - w : p.x + dot, other = right ? p.x + dot : p.x - dot - w;
    const tries = [[beside, 0], [other, 0]];
    for (const step of [1, 2, 3, 4]) {
      for (const dy of [-step, step]) tries.push([beside, dy * (h + gap)], [other, dy * (h + gap)]);
    }
    const rect = ([x, dy]) => ({ x, y: p.y - h / 2 + dy, w, h, moved: dy !== 0 });
    const free = (r) => inBox(r) && !placed.some((q) => hits(r, q)) && !dots.some((d, j) => j !== i && hits(r, d));
    const r = tries.map(rect).find(free) || rect(tries[0]);
    placed.push(r);
    return { px: r.x, py: r.y, w, h, moved: r.moved };
  });
}

// areas: [{name, px:[x, y]}]; counts per area (dead: per area, those dead before the setup moment, counted there)
export function setupMap({ areas, counts, dead = [], rpx, radar, label, pad = 120, min = 340 }) {
  const id = `sm${++uid}`;
  const pts = areas.map((a, i) => [a, counts[i] || 0, dead[i] || 0]).filter(([, n]) => n > 0);
  const box = crop(pts.map(([a]) => a.px), rpx, pad, min), k = box[2] / 420;
  const spots = pts.map(([a, n, d]) => {
    const [x, y] = a.px, r = (16 + 9 * n) * k;
    return `<g class="sp"><circle class="halo" cx="${x}" cy="${y}" r="${r.toFixed(1)}"/>` +
      `<circle class="core${d ? ' dead' : ''}" cx="${x}" cy="${y}" r="${(4.5 * k).toFixed(1)}"/>` +
      `${pill(x, y, a.name, d ? `${n}, ${d} dead` : n, k, x > box[0] + box[2] * 0.62)}</g>`;
  }).join('');
  return frame(id, box, radar, rpx, label || 'The setup on the map', spots);
}

// players: [{name, heat, main, on}]: each player once, at the time-weighted middle of his holds in his main area
// (his usual spot), named; `on` (the opened one) gets the orange "this one" mark. A player without holds is left out.
export function teamMap({ players, rpx, radar, label, pad = 90, min = 360 }) {
  const id = `tm${++uid}`;
  const pts = players.map(p => {
    const hs = (p.heat || []).filter(h => h[3] === p.main), w = hs.reduce((s, h) => s + Math.max(h[2], 1), 0);
    return w ? { ...p, x: hs.reduce((s, h) => s + h[0] * Math.max(h[2], 1), 0) / w, y: hs.reduce((s, h) => s + h[1] * Math.max(h[2], 1), 0) / w } : null;
  }).filter(Boolean);
  const box = crop(pts.map(p => [p.x, p.y]), rpx, pad, min), k = box[2] / 420;
  pts.sort((a, b) => a.on - b.on);
  // players often share a spot: their names are laid out together so none covers another (placePills)
  const at = placePills(pts, k, box);
  const spots = pts.map((p, i) => {
    const L = at[i], ex = L.px + (L.px > p.x ? 0 : L.w), ey = L.py + L.h / 2;
    const lead = L.moved ? `<line class="ld" x1="${p.x.toFixed(1)}" y1="${p.y.toFixed(1)}" x2="${ex.toFixed(1)}" y2="${ey.toFixed(1)}" stroke-width="${(1.2 * k).toFixed(2)}"/>` : '';
    return `<g class="sp${p.on ? ' on' : ''}" data-card="${p.n}">` +
      `<circle class="halo" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${(14 * k).toFixed(1)}"/>` +
      `<circle class="core" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${(5 * k).toFixed(1)}"/>` +
      `${lead}${pillAt(L.px, L.py, p.name, p.main, k)}<title>${esc(p.name)}: usually ${esc(p.main)}</title></g>`;
  }).join('');
  return frame(id, box, radar, rpx, label || 'Where each player usually stands', spots);
}

// heat: [[x, y, seconds, area]], mates: [[x, y, area]], main: his main area
export function holdMap({ heat, mates = [], main, rpx, radar, label, pad = 60, min = 300 }) {
  const id = `hm${++uid}`;
  const box = crop(heat.map(h => h), rpx, pad, min), k = box[2] / 132;
  const dim = mates.map(([x, y]) => `<circle class="mt" cx="${x}" cy="${y}" r="${(1.1 * k).toFixed(1)}"/>`).join('');
  const dots = heat.slice().sort((a, b) => (a[3] === main) - (b[3] === main)).map(([x, y, d, a]) => a === main
    ? `<circle class="mn" cx="${x}" cy="${y}" r="${(k * (2 + Math.min(d, 30) * 0.08)).toFixed(1)}"><title>${esc(a)}, held ${d} s</title></circle>`
    : `<circle class="o" cx="${x}" cy="${y}" r="${(k * (1.6 + Math.min(d, 30) * 0.06)).toFixed(1)}"><title>${esc(a)}, held ${d} s</title></circle>`).join('');
  return frame(id, box, radar, rpx, label || 'His holds on the map', `<g class="mts">${dim}</g>${dots}`);
}
