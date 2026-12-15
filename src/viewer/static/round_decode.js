// One packed round (src/viewer/pack.py pack_round) decoded for drawing, shared by the coach viewer (viewer.js) and
// the indicator page's round reviewer (src/report/review.js): typed arrays per player on the round's grid, and the
// replay renderer's view of the round (radar.js): tracks on the same arrays with the gear runs its team lists read,
// the weapons by short name (its icons' keys), the grenades as its utils, the kills with the names and sides its kill
// feed writes, the bomb records as its c4. A two-floor map's round (floors 2) has each player's floor per sample (LV,
// the track's lv) and each grenade's and bomb record's (lv); any other round reads as all upper floor. posScale: pack.POS_SCALE; wshort: config.WEAPON_SHORT.
function decodeRound(r, posScale, wshort) {
  const b64 = (s, T) => { const bin = atob(s), u = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i); return new T(u.buffer); };
  r.T = Array.from(b64(r.t, Int32Array), v => v / 1000);
  r.players.forEach(p => {
    p.X = Float32Array.from(b64(p.x, Int16Array), v => v / posScale);
    p.Y = Float32Array.from(b64(p.y, Int16Array), v => v / posScale);
    p.YAW = Float32Array.from(b64(p.yaw, Uint8Array), v => v * 360 / 256);
    p.HP = b64(p.hp, Uint8Array); p.WEP = b64(p.wep, Uint8Array);
    p.ST = b64(p.st, Uint8Array); p.MS = b64(p.ms, Uint8Array); p.FL = b64(p.fl, Uint8Array);
    p.LV = p.lv ? b64(p.lv, Uint8Array) : null;      // a two-floor map's floor per sample (0 upper, 1 lower)
  });
  r.floors = r.floors || 1;
  r.bySlot = Object.fromEntries(r.players.map(p => [p.slot, p]));
  r.wshort = r.weapons.map(w => wshort[w] || w);
  r.shots.sort((a, b) => a[0] - b[0]);
  const none = new Uint8Array(r.T.length);           // lanes the viewer does not pack: radar.js reads them as 0
  r.tracks = r.players.map(p => ({ slot: p.slot, side: p.side, name: p.name, t: r.T, x: p.X, y: p.Y, a: p.FL.map(f => f & 1),
    h: p.HP, yaw: p.YAW, wep: p.WEP, st: p.ST, ms: p.MS, spd: none, duck: p.FL.map(f => (f & 2) >> 1), walk: none,
    spot: none, jump: none, zn: none, inv: p.inv, arm: p.arm, helm: p.helm, kit: p.kit, cash: p.cash, lv: p.LV || none }));
  const num = v => v == null ? undefined : v;
  r.utils = r.grenades.filter(g => g.t != null && g.to[0] != null).map(g => ({ type: g.kind, side: g.side, t0: num(g.t0), t: g.t,
    x0: num(g.from[0]), y0: num(g.from[1]), x: g.to[0], y: g.to[1], bounces: g.path.map(([x, y, t]) => ({ x, y, t })),
    life: g.t1 != null && g.t1 > g.t ? g.t1 - g.t : undefined, lv: g.lv || 0 }));
  const who = s => r.bySlot[s] || {};
  r.kills.forEach(k => Object.assign(k, { attacker_name: who(k.attacker).name, attacker_side: who(k.attacker).side,
    victim_name: who(k.victim).name, victim_side: who(k.victim).side }));
  r.c4 = r.bomb; r.t1 = r.T[r.T.length - 1];
  return r;
}
if (typeof module !== 'undefined') module.exports = { decodeRound };
