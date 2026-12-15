# Served by app.py until the replay HTML is built. Polls GET /status (real backend state).
# Stage ids map to the status steps emitted by pipeline.load_demo_bundle, PreparedData and server/app.py.
# The Coravela theme (src/theme) is inlined: fonts embedded, nothing fetched from the web.
from src import theme

_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Coravela CS Analyzer</title>
<style>{{THEME}}</style>
<style>
  :root {
    --dim: var(--text-3);
    --ok: var(--good);
    --error: var(--bad);
    --font-main: var(--font);
    --font-mono: var(--font-display);
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; min-height: 100vh; background: var(--bg); color: var(--text); font-family: var(--font-main);
    display: flex; justify-content: center; align-items: center; padding: 24px 16px;
  }
  main { width: 100%; max-width: 640px; background: var(--surface); border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
  .top { display: flex; align-items: center; justify-content: space-between; padding: 14px 22px; border-bottom: 1px solid var(--line); }
  .brand { display: flex; align-items: center; gap: 10px; } .brand .label { margin: 0; }
  .clock { font-family: var(--font-mono); font-size: 13px; color: var(--dim); }
  .head { padding: 22px 22px 18px; }
  .label { font-size: 11px; color: var(--dim); margin-bottom: 6px; }
  h1 { margin: 0; font-size: clamp(18px, 3.6vw, 24px); font-weight: 700; line-height: 1.25; overflow-wrap: anywhere; }
  .facts { display: flex; gap: 22px; margin-top: 12px; font-size: 12px; color: var(--dim); flex-wrap: wrap; }
  .facts b { color: var(--text); font-family: var(--font-mono); font-weight: 500; margin-left: 6px; }
  .overall { height: 3px; background: var(--line); }
  .overall i { display: block; height: 100%; width: 0; background: var(--accent); transition: width 0.3s ease; }
  ol { list-style: none; margin: 0; padding: 6px 0; }
  li { display: grid; grid-template-columns: 22px minmax(0, 1fr) auto; column-gap: 12px; align-items: start; padding: 10px 22px; }
  .dot { width: 16px; height: 16px; margin-top: 2px; border-radius: 50%; border: 2px solid var(--line); position: relative; }
  li.active .dot { border-color: var(--accent); border-top-color: transparent; animation: spin 0.9s linear infinite; }
  li.done .dot { border-color: var(--ok); background: var(--ok); }
  li.done .dot::after { content: ""; position: absolute; left: 4px; top: 1px; width: 4px; height: 8px; border: solid var(--surface);
                        border-width: 0 2px 2px 0; transform: rotate(45deg); }
  .name { font-size: 14px; font-weight: 600; color: var(--dim); }
  li.active .name, li.done .name { color: var(--text); }
  .detail { font-size: 12px; color: var(--dim); margin-top: 3px; line-height: 1.4; }
  .state { font-family: var(--font-mono); font-size: 12px; color: var(--dim); white-space: nowrap; padding-top: 2px; }
  li.active .state { color: var(--accent); }
  .track { grid-column: 2 / 4; height: 4px; background: var(--line); border-radius: 2px; margin-top: 8px; overflow: hidden; }
  .fill { height: 100%; width: 0; background: var(--accent); border-radius: 2px; transition: width 0.25s linear; }
  .fill.indeterminate { width: 30%; animation: slide 1.4s ease-in-out infinite; }
  .note { padding: 12px 22px 16px; border-top: 1px solid var(--line); font-size: 12px; color: var(--dim); line-height: 1.5; }
  .error { display: none; padding: 14px 22px; border-top: 1px solid var(--error); color: var(--error);
           font-family: var(--font-mono); font-size: 12px; overflow-wrap: anywhere; }
  .error.show { display: block; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @keyframes slide { 0% { margin-left: 0; } 50% { margin-left: 70%; } 100% { margin-left: 0; } }
  @media (prefers-reduced-motion: reduce) {
    li.active .dot { animation: none; border-top-color: var(--accent); }
    .fill.indeterminate { animation: none; width: 100%; opacity: .4; }
  }
</style>
</head>
<body>
<main>
  <div class="top"><div class="brand"><span class="brand-logo" title="Coravela">{{LOGO}}</span><span class="label">CS Analyzer</span></div><div class="clock" id="elapsed">0.0 s</div></div>
  <div class="head">
    <div class="label">Loading demo</div>
    <h1 id="demo">&mdash;</h1>
    <div class="facts"><span>Map<b id="map">&mdash;</b></span><span>Rounds<b id="rounds">&mdash;</b></span><span>Samples<b id="samples">&mdash;</b></span></div>
  </div>
  <div class="overall"><i id="overall"></i></div>
  <ol id="stages"></ol>
  <div class="note">The first load of a demo parses it and traces every player's view once; later loads read both from
    the cache in <code>output/.cache</code> and take seconds.</div>
  <div class="error" id="error"></div>
</main>
<script>
  // Order matches the backend. `ids` = status steps belonging to the stage.
  const STAGES = [
    { name: "Parse demo",            detail: "Player positions at 8 Hz, round boundaries", ids: ["booting", "parsing_demo"] },
    { name: "Extract events",        detail: "Utility, C4, kills, shots, who spots whom, damage, flash blinds, sounds, transfers, timeouts", ids: ["parsing_utils", "parsing_c4", "parsing_kills", "parsing_shots", "parsing_spotted", "parsing_hurt", "parsing_blind", "parsing_sounds", "parsing_transfers", "parsing_timeouts", "events_cached"] },
    { name: "Prepare player data",   detail: "Subregion mapping, per-player arrays", ids: ["preparing_data"] },
    { name: "Trace player views",    detail: "How far each player can see, from the map's collision mesh", ids: ["tracing_views"] },
    { name: "Build layers (--layers)", detail: "Area control, fog, side maps, Tactics: only those asked for; the page builds the rest on request", ids: ["building_control", "building_fog", "building_sidemap", "building_tactics"] },
    { name: "Classify states",       detail: "Macro- and microstates for every player-round", ids: ["computing_states"] },
    { name: "Build replay",          detail: "Radar player, timeline, state log", ids: ["building_html"] },
  ];
  const SUBSTEP = { parsing_utils: "utility", parsing_c4: "C4", parsing_kills: "kills", parsing_shots: "shots", parsing_spotted: "spotted-by", parsing_hurt: "damage", parsing_blind: "flash blinds", parsing_sounds: "sounds", parsing_transfers: "transfers", parsing_timeouts: "timeouts" };
  const $ = id => document.getElementById(id);
  const startedAt = {};   // stage index -> backend elapsed seconds when it became active
  const tookSecs = {};    // stage index -> seconds it took

  function render(s) {
    const now = s.elapsed || 0;
    $("demo").textContent = s.demo || "\\u2014";
    $("map").textContent = s.map || "\\u2014";
    $("rounds").textContent = s.rounds != null ? s.rounds : "\\u2014";
    $("samples").textContent = s.samples != null ? s.samples.toLocaleString() : "\\u2014";
    $("elapsed").textContent = now.toFixed(1) + " s";

    let cur = STAGES.findIndex(g => g.ids.includes(s.step));
    if (cur < 0) cur = 0;
    if (startedAt[cur] == null) startedAt[cur] = now;
    for (let i = 0; i < cur; i++) {
      if (tookSecs[i] == null) tookSecs[i] = Math.max(0, (startedAt[i + 1] ?? now) - (startedAt[i] ?? now));
    }
    const hasProg = s.prog_tot > 0 && s.prog_cur != null;
    const frac = hasProg ? Math.min(1, s.prog_cur / s.prog_tot) : 0;
    $("overall").style.width = Math.round((cur + frac) / STAGES.length * 100) + "%";

    $("stages").innerHTML = STAGES.map((g, i) => {
      const cls = i < cur ? "done" : i === cur ? "active" : "";
      let state = "", detail = g.detail, bar = "";
      if (i < cur) state = (i === 1 && s.events_cached) ? "cached" : tookSecs[i].toFixed(1) + " s";
      if (i === cur) {
        state = hasProg ? (s.prog_unit || "Step") + " " + s.prog_cur + " / " + s.prog_tot : (now - startedAt[i]).toFixed(0) + " s";
        if (SUBSTEP[s.step]) detail = "Reading " + SUBSTEP[s.step];
        if (s.step === "events_cached") detail = "Loaded from cache";
        bar = '<div class="track"><div class="fill' + (hasProg ? '' : ' indeterminate') + '" style="width:' +
              (hasProg ? Math.round(frac * 100) + '%' : '') + '"></div></div>';
      }
      return '<li class="' + cls + '"><span class="dot"></span><div><div class="name">' + g.name + '</div>' +
             '<div class="detail">' + detail + '</div></div><span class="state">' + state + '</span>' + bar + '</li>';
    }).join("");

    if (s.error) { $("error").textContent = "Failed: " + s.error + " (see the server console)"; $("error").classList.add("show"); }
  }

  let timer = setInterval(() => {
    fetch("/status").then(r => r.json()).then(s => {
      if (s.ready) { clearInterval(timer); location.reload(); return; }
      render(s);
      if (s.error) clearInterval(timer);
    }).catch(() => {});
  }, 500);
  render({ step: "booting" });
</script>
</body>
</html>
"""

LOADING_HTML = _TEMPLATE.replace("{{THEME}}", theme.css()).replace("{{LOGO}}", theme.logo_svg())
