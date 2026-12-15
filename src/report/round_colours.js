// The rounds' colours, shared by the overlay (overlay.js, the offline pages) and the round reviewer's several rounds
// at once (review.js, the app's replay): a colour per round, or per buy, or per ending. Inlined before either one
// (src/report/overlay.py overlay_js(), src/app/api/rounds.py renderer_js()).

// ── the rounds' colours: OKLCH hues a golden angle (137.5 deg) apart, two lightness tiers taking turns (each tier its
// own run of hues, the second half a step round), chroma clipped into sRGB; a colour too near the medoid's accent is
// skipped. Deterministic: round k of a type is always the same colour. Tiers, chroma and the first hue were chosen for
// the widest gap between the first 14 and the first 24 (OKLab distance 0.08 and 0.04) on the dark radar.
const OV_HUE0 = 65, OV_TIERS = [0.76, 0.62], OV_CHROMA = 0.15, OV_GOLDEN = 137.508, OV_NEAR = 0.12, OV_N = 24;
const ovLin = v => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
const ovGam = v => (v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055);
// a #rrggbb colour in OKLab [L, a, b]
function ovOklab(hex) {
  const [r, g, b] = [1, 3, 5].map(i => ovLin(parseInt(hex.slice(i, i + 2), 16) / 255));
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s, 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s];
}
const ovDist = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]);
// OKLCH as #rrggbb, its chroma lowered until it fits sRGB
function ovHex(L, C, h) {
  const rad = h * Math.PI / 180;
  for (let c = C; c >= 0; c -= 0.004) {
    const a = c * Math.cos(rad), b = c * Math.sin(rad);
    const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3, m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3;
    const s = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3;
    const rgb = [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
      -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s];
    if (rgb.every(v => v >= -1e-4 && v <= 1 + 1e-4)) {
      return '#' + rgb.map(v => Math.round(ovGam(Math.min(1, Math.max(0, v))) * 255).toString(16).padStart(2, '0')).join('');
    }
  }
  return '#808080';
}
// the OV_N round colours, none within OV_NEAR of the accent
function ovPalette(accent) {
  const acc = ovOklab(accent), out = [], k = [0, 0];
  while (out.length < OV_N) {
    const t = out.length % 2, hex = ovHex(OV_TIERS[t], OV_CHROMA, (OV_HUE0 + t * OV_GOLDEN / 2 + k[t]++ * OV_GOLDEN) % 360);
    if (ovDist(ovOklab(hex), acc) >= OV_NEAR) out.push(hex);
  }
  return out;
}
const OV_BY = {
  buy: { full: ['#4fc3f7', 'full buy'], force: ['#ff9f43', 'force'], eco: ['#9aa3ad', 'eco'], pistol: ['#c08cff', 'pistol'] },
  end: { A: ['#7ee081', 'A plant'], B: ['#ff6e8a', 'B plant'], none: ['#9aa3ad', 'no plant'] },
};
