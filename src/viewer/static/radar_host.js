// Not strict, like the replay page radar.js was written for.
// The replay's renderer (src/replay/radar.js, inlined by page.py where the marker below is) in a closure of its own:
// the viewer draws the toned map, grenades (flights, smoke / fire / flash particles), shots and the player markers
// with the replay's own code, so the two never drift apart. The closure gives radar.js the globals its host page
// defines (radar.js's header lists them); its top-level names stay out of the viewer's scope.
//
// Units, as in the replay: a logical square of SIZE units holds the 1024 px radar, SCALE = SIZE / 1024. The viewer
// sets the canvas transform so a logical unit lands where it belongs on screen, then calls the drawing functions.
function makeRadar(host) {
  const SIZE = 760, SCALE = SIZE / 1024;
  // host.root: radar.js finds its HUD (#hudCT, #hudT, #scorebug, #killFeed) inside it, so a page can carry several
  // replays (the app's); without it, the page's own elements
  const document = host.root ? { documentElement: window.document.documentElement,
    createElement: (...a) => window.document.createElement(...a),
    getElementById: id => host.root.querySelector(`#${id}`) } : window.document;
  let ctx = host.ctx;                  // where radar.js draws: the map canvas, or for a while another canvas (into)
  const img = host.img, draw = host.draw;
  const UTIL_ICONS = host.icons.util || {}, WEP_ICONS = host.icons.wep || {}, WEP_KIND = host.kind || {};
  // the HUD's (team lists, scorebug, kill feed: the indicator page's reviewer draws them; the viewer has its own)
  const GEAR_ICONS = host.icons.gear || {}, KILL_ICONS = host.icons.kill || {}, LAYERS = { hud: true };
  const BOMB_SEC = host.bombSec || 40, fmtClock = host.fmtClock || (() => ''), applyLogFilter = () => {};
  let R = null, curT = 0, WEP_LIST = [], selectedSlot = null;

/*{{RADAR_JS}}*/

  return {
    SIZE, SCALE,
    // the round (needs utils, shots, tracks, wshort) and the moment the next drawing calls show
    frame(round, t) { R = round; curT = t; WEP_LIST = round ? round.wshort : []; },
    // draw with radar.js into another canvas's context `g` while fn runs (the viewer's cached stamps)
    into(g, fn) { const keep = ctx; ctx = g; try { fn(); } finally { ctx = keep; } },
    // the particle textures and grenade icons have loaded (what is drawn from them before is not worth keeping)
    imagesReady: () => [...Object.values(PARTICLE_TEXTURES), ...Object.values(OFFICIAL_ICONS)].every(t => !(t instanceof Image) || t.complete),
    // a two-floor map: any radar image toned as the map is, and the radar of a floor (host.lower: the lower one's
    // Image, when the page has it)
    toneImage, floorImg: lv => (lv === 1 && host.lower) || img,
    mapTone, drawUtils, drawShots, drawBody, drawDisc, drawDead, nameTagSize, drawNameTag, chipWidth, drawStateChip, placeTags,
    drawLineup, drawUtilMark, spots: _spots, hexA, SIDE_COL, UTIL_TRAIL, BOMB_COL, sampleTrack, findIdx, THEME_FONT,
    // the regions on the map (a wash cut to the radar's floor, names on it, the region under a point, the area control
    // and fog layers' regions at a moment) and the note drawn when the radar image is missing
    REGION, regionWash, regionLabels, regionUnder, controlItems, fogItems, mapMissing,
    // the HUD in the host's #hudCT / #hudT, #scorebug and #killFeed, for the round of the last frame()
    buildRoster, updateRoster, updateScorebug, updateKillFeed, resetKillFeedFlags,
    // what a player carries at sample i (armour, helmet, kit, money, items) for the round of the last frame()
    gearAt,
  };
}
