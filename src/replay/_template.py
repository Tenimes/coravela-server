"""HTML/CSS/JS template for the enhanced 2D macrostate test replay.

Self-contained single-file HTML with:
- radar canvas with a map-layer bar (macro / micro states, utility, shots, spotted, HUD, kill feed; the
  legend follows the layers that are on) | one side column with tabs: Debug, State log, Parameters
- player rendering: state ring(s), view line, held weapon, crouch, jump
- player info bar on click, playback controls
"""

TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Macrostate Replay — {{DEMO}} — {{MAP}}</title>
<style>{{THEME}}</style>
<style>
* { box-sizing: border-box; margin: 0; padding: 0; }
:root {
  /* the Coravela theme's tokens (src/theme/theme.css) under this page's names */
  --bg-color: var(--bg);
  --surface-color: var(--surface);
  --accent-color: var(--accent);
  --text-main: var(--text);
  --text-dim: rgba(255, 255, 255, 0.5);
  --border-color: var(--line);
  --font-main: var(--font);
  --font-mono: var(--font-display);
}
body { font-variant-numeric: tabular-nums; font-family: var(--font-main); background: var(--bg-color); color: var(--text-main); overflow: hidden; height: 100vh; display: flex; flex-direction: column; font-size: 12px; }

/* Header */
.header { display: flex; align-items: center; gap: 16px; padding: 0 16px; height: 52px; background: var(--bg-color); border-bottom: 1px solid var(--border-color); flex-shrink: 0; }
.header .ctx { display: flex; align-items: baseline; gap: 8px; min-width: 0; padding-left: 16px; border-left: 1px solid var(--border-color); }
.header .ctx b { font-family: var(--font-mono); font-size: 15px; font-weight: 700; }
.header h1 { font-size: 11.5px; font-weight: 400; color: var(--text-3); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 26vw; }
.header .spacer { flex: 1; }
#sideTabs button .n { color: var(--text-3); }
.header label { display: flex; align-items: center; gap: 6px; font-size: 11px; color: var(--text-dim); }
.header select, .header input { background: var(--bg-color); color: var(--text-main); border: 1px solid var(--border-color); border-radius: 4px; padding: 4px 8px; font-size: 12px; font-family: var(--font-mono); outline: none; }
.controls .clock { font-family: var(--font-mono); font-size: 20px; font-weight: 600; color: var(--text-main); min-width: 56px; }
.controls .zoom { font-family: var(--font-mono); color: var(--text-main); min-width: 34px; }

/* Legend */
.layers-wrap { position: relative; }
.map-bar { position: absolute; bottom: calc(100% + 12px); right: 0; z-index: 40; display: grid; grid-template-columns: repeat(3, minmax(160px, 1fr)); gap: 0 12px; padding: 10px 12px 12px; width: max-content; }
.map-bar .grp { display: flex; flex-direction: column; gap: 1px; }
.map-bar .grp-title { padding: 4px 6px 6px; }
.layer { display: flex; align-items: center; gap: 8px; padding: 5px 6px; border-radius: var(--r-sm); color: var(--text-2); font-size: 12px; cursor: pointer; user-select: none; white-space: nowrap; }
.layer:hover { color: var(--text-main); background: rgba(255, 255, 255, 0.05); }
.layer.on { color: var(--text-main); }
.layer .box { width: 10px; height: 10px; border: 1px solid var(--line-strong); border-radius: 2px; flex: none; }
.layer.on .box { background: var(--accent-color); border-color: var(--accent-color); }
.layer.unbuilt { color: var(--text-3); cursor: default; }
.layer.unbuilt:hover { color: var(--text-3); background: none; }
.layer.unbuilt.lazy { cursor: pointer; }
.layer.unbuilt.lazy:hover { color: var(--text-main); background: rgba(255, 255, 255, 0.05); }
.layer .why { margin-left: auto; padding-left: 8px; font-size: 10px; color: var(--text-dim); }
.legend { display: flex; gap: 4px 16px; flex-wrap: wrap; width: 100%; min-height: 16px; flex-shrink: 0; }   /* two rows of legend must push the radar down, not hide under it */
.legend-group { display: flex; gap: 4px 10px; flex-wrap: wrap; align-items: center; }
.legend-title { font-size: 10px; color: var(--text-dim); text-transform: uppercase; letter-spacing: 0.08em; }
.legend-item { display: flex; align-items: center; gap: 5px; font-size: 11px; font-family: var(--font-mono); color: var(--text-main); }
.legend-dot { width: 9px; height: 9px; border-radius: 50%; }

/* Main panels */
.main { display: flex; flex: 1; overflow: hidden; }
.radar-panel { flex: 1; min-width: 0; padding: 10px 16px; display: flex; flex-direction: column; gap: 8px; align-items: center; background: var(--bg-color); position: relative; }
canvas { background: var(--bg-deep); border: 1px solid var(--border-color); border-radius: var(--r); }
.radar-square { position: relative; display: inline-block; line-height: 0; }

.side-panels { display: flex; flex-direction: column; width: 460px; flex-shrink: 0; min-width: 0; border-left: 1px solid var(--border-color); background: var(--surface-color); }
.main.side-closed .side-panels { display: none; }
.side-head { display: flex; align-items: center; justify-content: space-between; padding: 10px 12px 10px 14px; border-bottom: 1px solid var(--border-color); flex-shrink: 0; }
.side-head .close { width: 26px; padding: 2px 0; }
.panel { flex: 1; display: flex; flex-direction: column; min-height: 0; min-width: 0; }
.panel[hidden] { display: none; }
.panel-title { font-size: 11px; padding: 8px 14px; border-bottom: 1px solid var(--line-soft); color: var(--text-dim); flex-shrink: 0; display: flex; align-items: center; gap: 10px; }
.panel-body { flex: 1; overflow-y: auto; padding: 8px 12px; font-size: 11px; line-height: 1.6; }
.tac-body { padding: 14px 16px; font-size: 13px; line-height: 1.55; }
.cs-row { display: grid; grid-template-columns: 92px 1fr; align-items: center; gap: 8px; margin: 3px 0; cursor: pointer; }
.cs-row span { font-size: 11px; color: var(--text-dim); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cs-row canvas { width: 100%; height: 12px; border-radius: 3px; background: rgba(255,255,255,0.04); }
#controlStrips { position: relative; }
.cs-cursor { position: absolute; top: 0; bottom: 0; width: 1px; background: var(--accent-color); pointer-events: none; }
.cs-change { font-size: 12px; padding: 3px 0; border-top: 1px solid var(--border-color); cursor: pointer; }
.cs-change:hover { color: var(--text-main); background: rgba(255, 255, 255, 0.04); }
.cs-change b { font-family: var(--font-mono); font-weight: 600; margin-right: 6px; }
.tac-team { font-size: 11px; color: var(--text-dim); margin-bottom: 10px; }
.tac-team b { color: var(--text-main); font-weight: 600; }
.tac-line { margin: 0 0 12px; padding: 10px 12px; background: var(--surface-color); border: 1px solid var(--border-color); border-radius: 6px; }
.tac-story { margin: 0; padding-left: 18px; }
.tac-story li { margin: 0 0 4px; }
.tac-line .k { display: block; font-size: 10px; color: var(--text-dim); text-transform: uppercase; letter-spacing: 0.08em; margin-bottom: 4px; }
.tac-t { color: var(--text-main); cursor: pointer; font-family: var(--font-mono); text-decoration: underline dotted; text-underline-offset: 3px; }
.tac-t:hover { background: rgba(255, 255, 255, 0.08); }
.tac-marks { list-style: none; margin: 4px 0 0; padding: 0; }
.tac-marks li { display: flex; gap: 10px; align-items: center; padding: 6px 4px; border-bottom: 1px solid var(--border-color); cursor: pointer; font-size: 12px; }
.tac-marks li:hover { background: rgba(255, 255, 255, 0.04); }
.tac-marks .sw { width: 10px; height: 10px; border-radius: 2px; flex-shrink: 0; }
.tac-marks .when { font-family: var(--font-mono); color: var(--text-dim); min-width: 44px; }
.tac-none { color: var(--text-dim); }
.lab { margin-top: 18px; border-top: 1px solid var(--border-color); padding-top: 12px; }
.lab h3 { font-size: 12px; font-weight: 700; margin: 0 0 4px; }
.lab .hint { font-size: 11px; color: var(--text-dim); margin-bottom: 10px; }
.lab-row { display: grid; grid-template-columns: 104px minmax(0, 1fr) auto; gap: 4px 8px; align-items: center; padding: 6px 0; border-bottom: 1px solid var(--border-color); font-size: 12px; }
.lab-name { color: var(--text-dim); }
.lab-row.cur { background: rgba(255, 193, 7, 0.07); box-shadow: inset 2px 0 0 var(--accent-color); }
.lab-keys { font-size: 11px; color: var(--text-dim); margin: 2px 0 6px; }
.lab-keys kbd { font-family: var(--font-mono); border: 1px solid var(--border-color); border-radius: 3px; padding: 0 4px; }
.lab-engine { font-family: var(--font-mono); overflow-wrap: anywhere; }
.lab-btns { display: flex; gap: 4px; }
.lab-btns button { background: transparent; border: 1px solid var(--border-color); color: var(--text-dim); border-radius: 4px; padding: 2px 8px; font-size: 11px; cursor: pointer; }
.lab-btns button.on.ok { border-color: #44d68a; color: #44d68a; background: rgba(68, 214, 138, 0.1); }
.lab-btns button.on.no { border-color: #ff5c5c; color: #ff5c5c; background: rgba(255, 92, 92, 0.1); }
.lab-fix { grid-column: 2 / 4; display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.lab-fix select, .lab-fix input[type=text], .lab-foot input, .lab-foot textarea { background: var(--bg-color); color: var(--text-main); border: 1px solid var(--border-color); border-radius: 4px; padding: 3px 6px; font-size: 12px; font-family: var(--font-main); }
.lab-fix button, .lab-save { background: transparent; border: 1px solid var(--accent-color); color: var(--accent-color); border-radius: 4px; padding: 2px 8px; font-size: 11px; cursor: pointer; }
.lab-fix label { display: inline-flex; gap: 4px; align-items: center; font-size: 12px; }
.lab-foot { display: grid; gap: 8px; margin-top: 12px; }
.lab-foot textarea { min-height: 48px; resize: vertical; }
.lab-foot .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.lab-next { background: transparent; border: 1px solid var(--border-color); color: var(--text-main); border-radius: 4px; padding: 5px 12px; font-size: 12px; cursor: pointer; }
.lab-save { background: var(--accent-color); color: #000; font-weight: 700; padding: 5px 14px; font-size: 12px; }
.lab-status { font-size: 11px; color: var(--text-dim); }
.seek-wrap { position: relative; flex: 1; display: flex; align-items: center; }
.seek-wrap input[type=range] { width: 100%; position: relative; z-index: 1; -webkit-appearance: none; appearance: none; height: 4px;
  border-radius: 2px; background: #2a2f37; outline: none; }
.seek-wrap input[type=range]::-webkit-slider-thumb { -webkit-appearance: none; width: 12px; height: 12px; border-radius: 50%; background: #fff; box-shadow: 0 0 0 3px rgba(255,255,255,0.15); cursor: pointer; }
.seek-wrap input[type=range]::-moz-range-thumb { width: 12px; height: 12px; border: none; border-radius: 50%; background: #fff; cursor: pointer; }
.seek-marks { position: absolute; left: 8px; right: 8px; top: -9px; height: 8px; pointer-events: none; }
.seek-mark { position: absolute; top: 0; height: 8px; min-width: 3px; border-radius: 2px; pointer-events: auto; cursor: pointer; }
.seek-mark.extra { top: -8px; height: 6px; opacity: 0.85; }   /* --extra spans: a row above the Tactics marks */
.log-filter { background: var(--bg-color); color: var(--text-main); border: 1px solid var(--border-color); border-radius: 4px; padding: 3px 6px; font-size: 11px; outline: none; margin-left: auto; }

/* Debug panel (rendered from log.debug, see updateDebugPanel) */
.dbg-sub { font-size: 11px; font-weight: 400; color: var(--text-dim); }
.dbg-body { padding: 0; font-family: var(--font-mono); flex: 1 1 0; min-height: 0; }
.dbg-empty { padding: 16px; color: var(--text-dim); font-size: 11px; }
.dbg-head { padding: 12px 16px; border-bottom: 1px solid var(--border-color); position: sticky; top: 0; background: var(--bg-color); z-index: 2; }
.dbg-head .who { font-size: 14px; font-weight: 700; letter-spacing: 0.05em; }
.dbg-head .meta { display: flex; gap: 14px; align-items: center; margin-top: 6px; font-size: 10px; color: var(--text-dim); flex-wrap: wrap; }
.dbg-head .chip { border: 1px solid var(--c); color: var(--c); padding: 1px 6px; letter-spacing: 0.05em; }
.dbg-head .legend { display: flex; gap: 6px; align-items: center; margin: 8px 0 0; font-size: 9px; color: var(--text-dim); }
.dbg-head .legend .hint { margin-left: auto; }
.dbg-card { border-bottom: 1px solid var(--border-color); border-left: 3px solid var(--c); padding: 10px 16px 6px 13px; }
.dbg-card.current { background: rgba(255, 255, 255, 0.04); }
.dbg-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
.dbg-chip { background: transparent; color: var(--text-dim); border: 1px solid var(--border-color); font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.05em; padding: 3px 8px; cursor: pointer; border-radius: 0; text-transform: uppercase; position: relative; }
.dbg-chip:hover { color: var(--text-main); border-color: var(--text-dim); }
.dbg-chip.on { color: var(--text-main); border-color: var(--c); box-shadow: inset 0 -2px 0 var(--c); }
.dbg-chip.has::after { content: ""; position: absolute; top: 2px; right: 2px; width: 4px; height: 4px; background: var(--accent-color); }
.dbg-chip.util { margin-left: 0; border-style: dashed; }
.dbg-card.stale { opacity: .55; }
.dbg-card.empty { padding-top: 8px; padding-bottom: 8px; opacity: .6; }
.dbg-none { padding: 10px 16px; font-size: 10px; color: var(--text-dim); letter-spacing: 0.05em; }
.dbg-inline { margin-top: 6px; font-size: 10px; color: var(--text-dim); }
.dbg-inline .v { color: var(--text-main); }
.dbg-inline .sep { opacity: .4; }
.dbg-card-head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; cursor: pointer; user-select: none; }
.dbg-card-head .tog { width: 0; height: 0; border-left: 5px solid var(--text-dim); border-top: 4px solid transparent; border-bottom: 4px solid transparent; align-self: center; }
.dbg-card.open .dbg-card-head .tog { transform: rotate(90deg); }
.dbg-card-head .name { font-size: 11px; font-weight: 700; letter-spacing: 0.1em; color: var(--c); }
.dbg-card-head .badge { font-size: 10px; letter-spacing: 0.05em; padding: 1px 6px; border: 1px solid currentColor; }
.dbg-card.ok .badge { color: #44ff88; }
.dbg-card.no .badge { color: #ff5555; }
.dbg-card-head .range, .dbg-card-head .note { margin-left: auto; font-size: 10px; color: var(--text-dim); }
.dbg-msg { margin-top: 4px; font-size: 9px; color: var(--text-dim); text-transform: none; word-break: break-word; }
.dbg-sec { margin-top: 8px; }
.dbg-sec-title { font-size: 9px; letter-spacing: 0.1em; color: var(--text-dim); padding-bottom: 3px; border-bottom: 1px solid var(--border-color); }
.dbg-sec.live .dbg-sec-title { color: var(--text-main); }
.dbg-row { display: grid; grid-template-columns: minmax(0, 1fr) auto auto 18px; gap: 10px; align-items: center; padding: 4px 0; font-size: 11px; border-bottom: 1px solid rgba(255,255,255,0.05); }
.dbg-row .l { color: var(--text-dim); overflow-wrap: anywhere; }
.dbg-row .v { color: var(--text-main); text-align: right; white-space: nowrap; }
.dbg-row .req { color: var(--text-dim); font-size: 10px; white-space: nowrap; min-width: 70px; }
.dbg-row .u { color: var(--text-dim); font-size: 9px; }
.dbg-row.tunable { cursor: pointer; }
.dbg-row.tunable .l { text-decoration: underline dotted rgba(255,255,255,0.3); text-underline-offset: 3px; }
.dbg-row.tunable:hover { background: rgba(255,193,7,0.07); }
.dbg-row.is-no .v { color: #ff8a8a; }
.dbg-mark { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: square; stroke-linejoin: miter; vertical-align: middle; }
.dbg-mark.ok { color: #44ff88; }
.dbg-mark.no { color: #ff5555; }

{{RADAR_CSS}}

/* Parameters panel: one tab per algorithm, one control per number the Debug panel can show */
#paramsBody { padding: 0 !important; flex: 1 1 0; min-height: 0; }
.param-top { display: flex; align-items: center; gap: 10px; padding: 10px 12px; position: sticky; bottom: 0; background: var(--bg-color); border-top: 1px solid var(--border-color); }
.recompute-btn { padding: 6px 16px; background: var(--accent-color); color: #000; border: 1px solid var(--accent-color); cursor: pointer; font-size: 10px; font-weight: 800; letter-spacing: 0.1em; text-transform: uppercase; margin-left: auto; }
.recompute-btn:hover { background: transparent; color: var(--accent-color); }
.recompute-btn:disabled { opacity: 0.5; cursor: progress; }
.recompute-status { font-size: 10px; font-family: var(--font-mono); color: var(--text-dim); min-width: 0; overflow-wrap: anywhere; }
.recompute-status.ok { color: #44ff88; }
.recompute-status.bad { color: #ff7777; }
.param-tabs { display: flex; flex-wrap: wrap; gap: 4px; padding: 8px 12px; border-bottom: 1px solid var(--border-color); position: sticky; top: 0; background: var(--bg-color); z-index: 2; }
.param-tab { background: transparent; color: var(--text-dim); border: 1px solid var(--border-color); font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.03em; padding: 4px 6px; cursor: pointer; text-transform: uppercase; border-radius: 0; flex: 1 1 auto; }
.param-tab:hover { color: var(--text-main); }
.param-tab.on { color: var(--text-main); border-color: var(--c); box-shadow: inset 0 -2px 0 var(--c); }
.param-badge { margin-left: 4px; padding: 0 4px; background: var(--accent-color); color: #000; font-weight: 700; font-size: 9px; }
.param-badge[hidden] { display: none; }
.param-group { padding: 2px 12px 8px; }
.param-group[hidden] { display: none; }
.param-about { color: var(--text-dim); font-size: 10px; line-height: 1.4; padding: 6px 0 2px; }
.param-subtabs { display: flex; gap: 0; margin: 6px 0 4px; border-bottom: 1px solid var(--border-color); }
.param-subtab { background: transparent; color: var(--text-dim); border: none; border-bottom: 2px solid transparent; font-family: var(--font-mono); font-size: 10px; letter-spacing: 0.03em; padding: 4px 10px; cursor: pointer; text-transform: uppercase; margin-bottom: -1px; }
.param-subtab:hover { color: var(--text-main); }
.param-subtab.on { color: var(--accent-color); border-bottom-color: var(--accent-color); }
.param-subtab[data-changed]:not([data-changed=""])::after { content: " *"; color: var(--accent-color); }
.param-sec[hidden] { display: none; }
.param-row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(90px, 42%) auto; align-items: center; gap: 0 10px; padding: 4px 0 4px 8px; border-bottom: 1px solid rgba(255,255,255,0.05); border-left: 2px solid transparent; }
.param-row.changed { border-left-color: var(--accent-color); }
.param-row.flash { animation: param-flash 1.6s ease-out; }
@keyframes param-flash { 0%, 30% { background: rgba(255, 193, 7, 0.25); } 100% { background: transparent; } }
.param-head { display: contents; }
.param-head label { font-size: 11px; font-weight: 600; color: var(--text-main); cursor: help; line-height: 1.25; }
.param-readout { font-family: var(--font-mono); white-space: nowrap; text-align: right; min-width: 52px; grid-column: 3; grid-row: 1; }
.param-val { font-size: 12px; color: var(--text-main); font-weight: 700; }
.param-unit { font-size: 9px; color: var(--text-dim); margin-left: 3px; }
.param-row input[type=range] { width: 100%; margin: 0; accent-color: var(--accent-color); height: 14px; grid-column: 2; grid-row: 1; }
.param-row select { grid-column: 2 / 4; grid-row: 1; width: 100%; background: var(--bg-color); color: var(--text-main); border: 1px solid var(--border-color); padding: 3px 6px; font-family: var(--font-mono); font-size: 10px; border-radius: 0; outline: none; }
.param-switch { grid-column: 2 / 4; grid-row: 1; justify-self: end; display: flex; align-items: center; gap: 6px; cursor: pointer; }
.param-switch input { width: 14px; height: 14px; accent-color: var(--accent-color); }
.param-switch-text { font-family: var(--font-mono); font-size: 10px; color: var(--accent-color); min-width: 22px; }
.param-reset { grid-column: 1 / -1; justify-self: end; background: none; border: none; color: var(--accent-color); font-family: var(--font-mono); font-size: 10px; cursor: pointer; padding: 0; text-decoration: underline; }
.param-reset[hidden] { display: none; }

/* Event / log rows */
.ev-row { padding: 6px 0; border-bottom: 1px dashed var(--border-color); opacity: 0.4; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.log-meta { position: absolute; right: 4px; top: 6px; font-size: 9px; color: var(--text-dim); font-family: var(--font-mono); }
.ev-row.past { opacity: 0.8; }
.ev-row.active { opacity: 1; background: rgba(255, 193, 7, 0.05); border-left: 2px solid var(--accent-color); padding-left: 6px; }
.ev-row.interactive { cursor: pointer; transition: all 0.2s; }
.ev-row.interactive:hover { opacity: 1; background: var(--border-color); }
.ev-row .t { color: var(--text-2); font-family: var(--font-mono); margin-right: 8px; font-size: 10px; }
.ev-row.side-CT .slot-tag { color: var(--ct); }
.ev-row.side-T .slot-tag { color: var(--t); }

.log-row { position: relative; padding: 6px 90px 6px 0; border-bottom: 1px dashed var(--border-color); opacity: 0.4; }
.log-row.past { opacity: 0.8; }
.log-row.active { opacity: 1; background: rgba(255, 193, 7, 0.05); border-left: 2px solid var(--accent-color); padding-left: 6px; }
.log-row.interactive { cursor: pointer; transition: all 0.2s; }
.log-row.interactive:hover { opacity: 1; background: var(--border-color); }
.log-row .t { color: var(--text-2); font-family: var(--font-mono); margin-right: 8px; font-size: 10px; }
.log-row .slot-tag { font-weight: 800; margin-right: 6px; letter-spacing: 0.05em; }
.log-row.side-CT .slot-tag { color: var(--ct); }
.log-row.side-T .slot-tag { color: var(--t); }

/* Controls bar */
.controls { display: flex; align-items: center; gap: 14px; padding: 8px 16px; background: var(--bg-color); border-top: 1px solid var(--border-color); flex-shrink: 0; }
.controls #play { min-width: 92px; height: 32px; }
.controls input[type=range] { flex: 1; accent-color: var(--accent-color); }
.controls #timeLabel { font-size: 11px; font-family: var(--font-mono); color: var(--text-dim); min-width: 90px; text-align: right; }
.controls .opt { display: flex; align-items: center; gap: 6px; font-size: 11px; color: var(--text-dim); }
.controls select { background: var(--bg-color); color: var(--text-main); border: 1px solid var(--border-color); border-radius: var(--r); padding: 4px 6px; font-size: 12px; font-family: var(--font-mono); outline: none; }
.controls .tools { display: flex; align-items: center; gap: 8px; padding-left: 14px; border-left: 1px solid var(--border-color); }

/* Player info bar */
.info-bar { padding: 4px 16px; background: var(--bg-color); border-top: 1px solid var(--line-soft); font-size: 11px; font-family: var(--font-mono); color: var(--text-dim); min-height: 28px; flex-shrink: 0; display: flex; align-items: center; gap: 16px; }
.info-bar #infoBar { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.info-bar #radarCoords { white-space: nowrap; }

/* ─── CS2-style Kill Feed ─── */
</style>
</head>
<body>

<div class="header">
  <span class="brand-logo" title="Coravela">{{LOGO}}</span>
  <div class="ctx"><b>Replay</b><h1 title="{{DEMO}} — {{MAP}}">{{DEMO}} — {{MAP}}</h1></div>
  <label>Round <select id="roundSel"></select></label>
  <label>Follow <select id="followPlayer">
    <option value="NONE">None</option>
  </select></label>
  <div class="spacer"></div>
  <span class="label">Panels</span>
  <nav class="seg" id="sideTabs" aria-label="Side panel (click the open one to close it)">
    <button class="side-tab" data-tab="debug">Debug</button>
    <button class="side-tab" data-tab="tactics">Tactics</button>
    <button class="side-tab" data-tab="control">Control</button>
    <button class="side-tab" data-tab="log">State log</button>
    <button class="side-tab" data-tab="params">Parameters<span class="param-badge" id="paramsChanged" hidden></span></button>
  </nav>
</div>

<div class="main">
  <div class="radar-panel">
    <div class="legend" id="legend"></div>
    <div class="radar-square">
      <canvas id="radar" width="760" height="760"></canvas>
      <div class="kill-feed" id="killFeed"></div>
      <div class="scorebug" id="scorebug"><span class="sb-team ct"></span><b class="sb-score ct"></b>
        <span class="sb-mid"><b class="sb-clock"></b><small class="sb-round"></small></span>
        <b class="sb-score t"></b><span class="sb-team t"></span></div>
      <div class="hud" id="hudCT"></div>
      <div class="hud" id="hudT"></div>
    </div>
  </div>
  <div class="side-panels">
    <div class="side-head"><span class="label" id="sideTitle"></span><button class="btn btn-ghost close" id="sideClose" title="Close the panel">&#10005;</button></div>
    <div class="panel" data-tab="debug">
      <div class="panel-title"><span class="dbg-sub">Why each algorithm passed or failed for the selected player. Click an underlined criterion to open its slider.</span></div>
      <div class="panel-body dbg-body" id="telemetryContent"><div class="dbg-empty">Select a player on the radar.</div></div>
    </div>
    <div class="panel" data-tab="tactics">
      <div class="panel-title"><span class="dbg-sub">Layer 2: what the T side tried this round. Click a time to jump there.</span></div>
      <div class="panel-body tac-body"><div id="tacticsBody"></div><div class="lab" id="labelBox"></div></div>
    </div>
    <div class="panel" data-tab="control">
      <div class="panel-title"><span class="dbg-sub">Who held the key areas over the round, and each change with what caused it. Click to jump there.</span></div>
      <div class="panel-body tac-body"><div id="controlStrips"></div><div id="controlChanges"></div></div>
    </div>
    <div class="panel" data-tab="params">
      <div class="panel-title"><span class="dbg-sub">One tab per algorithm. A yellow bar marks a changed value.</span></div>
      <div class="panel-body" id="paramsBody">
        <div class="param-tabs" id="paramTabs"></div>
        <div id="paramGroups"></div>
        <div class="param-top">
          <span class="recompute-status" id="recomputeStatus"></span>
          <button class="recompute-btn" id="recomputeBtn">Recompute</button>
        </div>
      </div>
    </div>
    <div class="panel" data-tab="log">
      <div class="panel-title">
        <span class="dbg-sub">Segments of the round; click one to jump there.</span>
        <select id="stateFilter" class="log-filter">
            <option value="ALL">All</option>
            <option value="INITIAL_SETUP">SETUP</option>
            <option value="RUSHING">RUSH</option>
            <option value="LURKING">LURK</option>
            <option value="CONTACT">CNTCT</option>
            <option value="REPOSITION">REPO</option>
            <option value="ROTATING">ROTAT</option>
            <option value="WAITING">WAIT</option>
            <optgroup label="Micro" id="stateFilterMicro"></optgroup>
        </select>
      </div>
      <div class="panel-body" id="stateLog"></div>
    </div>
  </div>
</div>

<div class="controls">
  <button id="play" class="btn btn-primary" title="Play / pause (Space); arrows -/+1 s; wheel to zoom, drag to pan">&#9654; Play</button>
  <span class="clock" id="clock">0:00</span>
  <div class="seek-wrap"><div class="seek-marks" id="seekMarks"></div><input type="range" id="seek" min="0" max="1000" value="0"></div>
  <label id="timeLabel">0.0 / 0.0</label>
  <label class="opt">Speed <select id="speed">
    <option value="0.25">0.25x</option>
    <option value="0.5">0.5x</option>
    <option value="1" selected>1x</option>
    <option value="2">2x</option>
    <option value="4">4x</option>
  </select></label>
  <label class="opt">Zoom <span class="zoom" id="zoomLevelText">1.0x</span></label>
  <div class="tools layers-wrap">
    <button class="btn" id="btnLayers" aria-expanded="false" title="What the radar draws">Layers</button>
    <div class="map-bar pop" id="mapBar" hidden></div>
  </div>
</div>

<div class="info-bar"><span id="infoBar">Click a player on the radar for details</span><span id="radarCoords">x: -, y: -</span></div>

<script>
const DATA = {{DATA_JSON}};
const SAVED_PARAMS = {{SAVED_PARAMS_JSON}};
const MACRO_ZONES = {{MACRO_ZONES_JSON}};
const RADAR_SRC = "{{RADAR_SRC}}";
const RADAR_PX = {{RADAR_PX}};
const SIZE = 760;
const SCALE = SIZE / RADAR_PX;
const STATE_LIST = {{STATE_LIST_JSON}};
const STATE_COLORS = {{STATE_COLORS_JSON}};
const STATE_SHORT = {{STATE_SHORT_JSON}};
const MICROSTATE_LIST = {{MICROSTATE_LIST_JSON}};   // second lane (tr.ms), own index space; colours/short codes are merged into STATE_COLORS/STATE_SHORT
const WEP_LIST = {{WEP_LIST_JSON}};
const WEP_ICONS = {{WEP_ICONS_JSON}};     // short name -> the game's icon (config.ICONS_DIR); others are drawn
const KILL_ICONS = {{KILL_ICONS_JSON}};   // kill-feed weapon -> its game icon, when config.ICONS_DIR has it
const UTIL_ICONS = {{UTIL_ICONS_JSON}};   // utility type -> game icon (config.UTIL_ICON_FILE), over OFFICIAL_ICONS' set
const GEAR_ICONS = {{GEAR_ICONS_JSON}};   // armor / helmet / kit -> game icon (config.GEAR_ICON_FILE), for the team lists
const WEP_KIND = {{WEP_KIND_JSON}};   // short weapon name -> icon family
const SAMPLE_HZ = {{SAMPLE_HZ}};
const ROUND_TIME_SEC = {{ROUND_TIME_SEC}};
const BOMB_SEC = {{BOMB_SEC}};   // the bomb timer after the plant (config.GAME_BOMB_SEC)
const LABEL_FIELDS = {{LABEL_FIELDS_JSON}};    // key -> time / player / players / choice (src/layer2_round/labels.py)
const LABEL_CHOICES = {{LABEL_CHOICES_JSON}};   // the round clock counts down from this at freeze end
const STATE_CHIP_SEC = {{STATE_CHIP_SEC}};   // a state's chip shows this long after it begins (always for the selected player and in a fight)
const CONTROL_LABELS = {{CONTROL_LABELS_JSON}};   // area control codes (src/data/control.py)
const CONTROL_COLORS = {{CONTROL_COLORS_JSON}};
const SIDE_MAP_LABELS = {{SIDE_MAP_LABELS_JSON}};   // each side's map (src/layer2_round/side_map.py)
const SIDE_MAP_STYLE = {{SIDE_MAP_STYLE_JSON}};

const canvas = document.getElementById('radar');
const ctx = canvas.getContext('2d');
const img = new Image();

const els = {
  roundSel: document.getElementById('roundSel'),
  clock: document.getElementById('clock'),
  play: document.getElementById('play'),
  seek: document.getElementById('seek'),
  speed: document.getElementById('speed'),
  timeLabel: document.getElementById('timeLabel'),
  stateLog: document.getElementById('stateLog'),
  infoBar: document.getElementById('infoBar'),
  legend: document.getElementById('legend'),
};

let R = null;   // current round data
let curT = 0;
let playing = false;
let lastFrame = 0;
let selectedSlot = null;
let panX = 0, panY = 0;
let currentZoom = 1.0;
let isDragging = false, isPanMoved = false;
let dragStartX = 0, dragStartY = 0;
let lastPanX = 0, lastPanY = 0;

// Build round selector
DATA.rounds.forEach((r, i) => {
  const opt = document.createElement('option');
  opt.value = i; opt.textContent = `R${r.round + 1}`;   // in-game round numbers, as in the scouting report
  els.roundSel.appendChild(opt);
});

// ─── Map layers: what the radar draws. Remembered per browser; the legend shows only the state layers that are on ───
const LAYER_SPECS = [
  { sep: 'States' },
  { key: 'macro', label: 'Macrostates', on: true, needs: 'macro' },
  { key: 'micro', label: 'Microstates', on: false, needs: 'macro' },
  { key: 'statelabels', label: 'All state labels', on: false, needs: 'macro' },
  { sep: 'Round' },
  { key: 'utility', label: 'Utility', on: true },
  { key: 'shots', label: 'Shots', on: true },
  { key: 'names', label: 'Names', on: true },
  { key: 'spotted', label: 'Spotted', on: false },
  { key: 'hud', label: 'Team HUD', on: true },
  { key: 'feed', label: 'Kill feed', on: true },
  { key: 'tactics', label: 'Tactics roles', on: true, needs: 'tactics' },
  { key: 'lineups', label: 'Set play lineups', on: false, needs: 'tactics' },   // the set's usual lineups, not this round's throws
  { key: 'extra', label: 'Extra spans', on: true, needs: 'extra' },             // --extra files, on the seek bar
  { key: 'regions', label: 'Regions', on: false },
  { sep: 'Areas and views (one side at a time)' },
  { key: 'control', label: 'Area control', on: false, needs: 'control' },
  { key: 'infoT', label: 'T info', on: false, needs: 'control' },
  { key: 'infoCT', label: 'CT info', on: false, needs: 'control' },
  { key: 'fogT', label: 'T fog', on: false, needs: 'fog' },
  { key: 'fogCT', label: 'CT fog', on: false, needs: 'fog' },
  { key: 'fogTs', label: 'T fog (scouted)', on: false, needs: 'fog' },     // the fog plus scouting (built with --with demos)
  { key: 'fogCTs', label: 'CT fog (scouted)', on: false, needs: 'fog' },
  { key: 'mapT', label: 'T map', on: false, needs: 'sidemap' },
  { key: 'mapCT', label: 'CT map', on: false, needs: 'sidemap' },
];
// What this page was built with (--layers, src/replay/layers.py) and what the live server can still build (GET /layer).
// A switch whose layer is missing is greyed out and stays off; the side tabs of a missing layer are hidden.
const BUILT = new Set(DATA.built || ['radar', 'macro', 'control', 'fog', 'sidemap', 'tactics']);
if ((DATA.extra || []).length) BUILT.add('extra');
const LAZY = new Set(DATA.lazy || []);
const _building = new Set();
const isBuilt = l => !l.needs || BUILT.has(l.needs);
const LAYERS = {};
LAYER_SPECS.forEach(l => { if (!l.sep) LAYERS[l.key] = l.on; });
try {
  const saved = JSON.parse(localStorage.getItem('mapLayers') || 'null');
  if (saved) Object.keys(LAYERS).forEach(k => { if (typeof saved[k] === 'boolean') LAYERS[k] = saved[k]; });
} catch (e) { /* storage unavailable: keep defaults */ }
const _savedOn = { ...LAYERS };     // remembered choices: a page built without a layer does not forget them
const SPEC_OF = Object.fromEntries(LAYER_SPECS.filter(l => !l.sep).map(l => [l.key, l]));
LAYER_SPECS.forEach(l => { if (!l.sep && !isBuilt(l)) LAYERS[l.key] = false; });

function _legendGroup(title, names) {
  const items = names.filter(st => st !== 'NONE').map(st =>
    `<span class="legend-item"><span class="legend-dot" style="background:${STATE_COLORS[st]}"></span>${STATE_SHORT[st] || st}</span>`);
  return `<div class="legend-group"><span class="legend-title">${title}</span>${items.join('')}</div>`;
}

function buildLegend() {
  const control = CONTROL_LABELS.filter(l => l !== 'none').map(l =>
    `<span class="legend-item"><span class="legend-dot" style="background:${CONTROL_COLORS[l]};border-radius:2px"></span>${l}</span>`);
  els.legend.innerHTML = (LAYERS.macro ? _legendGroup('Macro', STATE_LIST) : '') +
                         (LAYERS.micro ? _legendGroup('Micro', MICROSTATE_LIST) : '') +
                         (LAYERS.control ? `<div class="legend-group"><span class="legend-title">Control</span>${control.join('')}</div>` : '') +
                         (LAYERS.mapT || LAYERS.mapCT ? sideMapLegend(LAYERS.mapT ? 'T' : 'CT') : '');
}

function applyLayers() {
  document.querySelectorAll('#mapBar .layer').forEach(b => b.classList.toggle('on', !!LAYERS[b.dataset.layer]));
  document.getElementById('hudCT').hidden = document.getElementById('hudT').hidden = !LAYERS.hud;
  document.getElementById('scorebug').hidden = !LAYERS.hud || !(R && R.score);
  document.getElementById('killFeed').hidden = !LAYERS.feed;
  buildLegend();
  if (typeof fitCanvas === 'function') fitCanvas();   // the legend's height changes with the layers: the radar makes room
  const keep = Object.fromEntries(Object.keys(LAYERS).map(k => [k, isBuilt(SPEC_OF[k]) ? LAYERS[k] : _savedOn[k]]));
  try { localStorage.setItem('mapLayers', JSON.stringify(keep)); } catch (e) { /* not persisted */ }
  if (R) { updateTactics(); draw(); }      // the seek-bar marks follow the Extra spans switch
}

// Why a switch is greyed out: built on request (live server), being built, or only with --layers.
function _unbuiltNote(l) {
  if (_building.has(l.needs)) return 'building...';
  if (LAZY.has(l.needs)) return 'click to build';
  return l.needs === 'extra' ? 'no --extra file' : `not built (use --layers ${l.needs})`;
}

// one column per group (a `sep` names the group that follows it)
function buildMapBar() {
  document.getElementById('mapBar').innerHTML = LAYER_SPECS.reduce((cols, l) => {
    if (l.sep) cols.push(`<div class="grp"><span class="label grp-title">${l.sep}</span>`);
    else if (isBuilt(l)) cols[cols.length - 1] += `<span class="layer" data-layer="${l.key}" role="switch"><span class="box"></span>${l.label}</span>`;
    else cols[cols.length - 1] += `<span class="layer unbuilt${LAZY.has(l.needs) ? ' lazy' : ''}" data-layer="${l.key}" role="switch"` +
                                  `${LAZY.has(l.needs) && !_building.has(l.needs) ? '' : ' aria-disabled="true"'}>` +
                                  `<span class="box"></span>${l.label}<span class="why">${_unbuiltNote(l)}</span></span>`;
    return cols;
  }, []).map(c => c + '</div>').join('');
}
buildMapBar();

// The side tabs of layers this page does not have are hidden (Debug, State log, Parameters: layer 1).
const TAB_NEEDS = { debug: 'macro', log: 'macro', params: 'macro', tactics: 'tactics', control: 'control' };
function applyTabs() {
  document.querySelectorAll('#sideTabs .side-tab').forEach(b => { b.hidden = !!TAB_NEEDS[b.dataset.tab] && !BUILT.has(TAB_NEEDS[b.dataset.tab]); });
}
applyTabs();

// GET /layer on the live server: build a missing layer once, merge it into DATA, then show it.
function buildLayer(name, key) {
  if (_building.has(name)) return;
  _building.add(name); buildMapBar(); applyLayers();
  fetch(`/layer?name=${encodeURIComponent(name)}`).then(r => r.json()).then(part => {
    if (part.error) throw new Error(part.error);
    DATA.rounds.forEach(r => Object.assign(r, (part.rounds || {})[r.round] || {}));
    Object.assign(DATA, part.data || {});
    BUILT.add(name); LAZY.delete(name);
    setLayer(key, true);
    if (R) { updateTactics(); buildControlPanel(); updateLabels(); }
  }).catch(err => {
    LAZY.delete(name);
    els.infoBar.textContent = `Could not build ${name}: ${err.message}`;
  }).finally(() => {
    _building.delete(name); buildMapBar(); applyTabs(); applyLayers();
  });
}
document.getElementById('btnLayers').addEventListener('click', ev => {
  ev.stopPropagation();
  const bar = document.getElementById('mapBar');
  bar.hidden = !bar.hidden; ev.currentTarget.setAttribute('aria-expanded', String(!bar.hidden));
});
document.getElementById('mapBar').addEventListener('click', ev => ev.stopPropagation());
document.addEventListener('click', () => { document.getElementById('mapBar').hidden = true; document.getElementById('btnLayers').setAttribute('aria-expanded', 'false'); });
document.getElementById('mapBar').addEventListener('click', ev => {
  const b = ev.target.closest('.layer');
  if (!b) return;
  const l = SPEC_OF[b.dataset.layer];
  if (!isBuilt(l)) {
    if (LAZY.has(l.needs)) buildLayer(l.needs, l.key);
    return;
  }
  setLayer(l.key, !LAYERS[l.key]);
  applyLayers();
});

function setLayer(key, on) {
  LAYERS[key] = on;
  const views = ['infoT', 'infoCT', 'fogT', 'fogCT', 'fogTs', 'fogCTs', 'mapT', 'mapCT'];    // one side's view at a time
  if (on && views.includes(key)) views.forEach(k => { if (k !== key) LAYERS[k] = false; });
}
if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { if (R) draw(); });   // canvas text in the web font

MICROSTATE_LIST.forEach(st => {   // state-log filter options for the micro lane
  if (st === 'NONE') return;
  const opt = document.createElement('option');
  opt.value = st; opt.textContent = STATE_SHORT[st] || st;
  document.getElementById('stateFilterMicro').appendChild(opt);
});

// ─── Side column: one panel at a time ───
function setSideTab(name) {
  const tab = document.querySelector(`#sideTabs .side-tab[data-tab="${name}"]`);
  if (!tab || tab.hidden) name = '';                    // '' closes the column (a hidden tab: layer not built)
  document.querySelectorAll('#sideTabs .side-tab').forEach(b => b.classList.toggle('on', b.dataset.tab === name));
  document.querySelectorAll('.side-panels .panel').forEach(p => { p.hidden = p.dataset.tab !== name; });
  document.querySelector('.main').classList.toggle('side-closed', !name);
  document.getElementById('sideTitle').textContent = name ? tab.firstChild.textContent : '';
  if (!(tab && tab.hidden)) try { localStorage.setItem('sideTab', name); } catch (e) { /* not persisted */ }
  if (typeof fitCanvas === 'function') fitCanvas();     // the radar takes the room the column leaves
  if (name === 'control' && typeof updateControlCursor === 'function') updateControlCursor();   // laid out only now
}
document.getElementById('sideTabs').addEventListener('click', ev => {
  const b = ev.target.closest('.side-tab');
  if (b) setSideTab(b.classList.contains('on') ? '' : b.dataset.tab);   // the open one again: close it
});
document.getElementById('sideClose').addEventListener('click', () => setSideTab(''));
setSideTab((() => { try { return localStorage.getItem('sideTab') || ''; } catch (e) { return ''; } })());

function fmtClock(sec) {
  const left = Math.max(0, ROUND_TIME_SEC - sec);
  const m = Math.floor(left / 60);
  const s = Math.floor(left % 60);
  return `${m}:${s.toString().padStart(2, '0')}`;
}

function loadRound(idx) {
  R = DATA.rounds[idx];
  R.tracks.forEach(tr => { if (!tr.ax) _buildAnchors(tr); });   // anchor lines are right before the first recompute too
  R.shots.sort((a, b) => a[0] - b[0]);   // the effects look events up by time
  buildRoster();
  fitCanvas();
  curT = R.t0;
  playing = false;
  els.play.textContent = '\u25b6 Play';
  if (typeof resetKillFeedFlags === 'function') resetKillFeedFlags();

  const followSel = document.getElementById('followPlayer');
  const oldFollow = followSel.value;
  followSel.innerHTML = '<option value="NONE">None</option>';
  // players by name, CTs then Ts, each side in slot order
  R.tracks.filter(tr => !tr.slot.endsWith('_6')).sort((a, b) => (a.side === b.side ? a.slot.localeCompare(b.slot) : a.side === 'CT' ? -1 : 1))
    .forEach(tr => {
      const opt = document.createElement('option');
      opt.value = tr.slot; opt.textContent = `${tr.name || tr.slot} (${tr.side})`;
      followSel.appendChild(opt);
    });
  if (Array.from(followSel.options).some(o => o.value === oldFollow)) {
    followSel.value = oldFollow;
  }

  // Build state log directly from the per-tick states (same source as the map)
  rebuildStateLog();
  updateTactics();
  buildControlPanel();
  resetLabelDraft();
  updateLabels();

  if (typeof applyLogFilter === 'function') applyLogFilter();
  setTime(curT);
}

// Every state name of both lanes except NONE (word-bounded, so BOOSTING never matches inside BOOSTING_TEAMMATE)
const STATE_NAME_RE = new RegExp('\\b(' + [...STATE_LIST, ...MICROSTATE_LIST].filter(s => s !== 'NONE').join('|') + ')\\b', 'g');
function colorizeLogMsg(msg) {
  return msg.replace(STATE_NAME_RE, (m) => {
    const c = STATE_COLORS[m] || '#ccc';
    return `<span style="color:${c};font-weight:bold">${m}</span>`;
  });
}

{{RADAR_JS}}
applyLayers();   // only after the renderer: a saved T / CT map's legend reads its side colours (SIDE_RGB)



// The clicked region's label and how long it has held; on the live server, the reasons behind it (GET /control).
let _controlAsk = 0;
function controlInfo(rx, ry) {
  const k = (DATA.regions || []).findIndex(g => g.poly.length && _inPoly(rx, ry, g.poly));
  const c = R.control;
  if (k < 0 || !c || !c.t.length) return 'Click a player on the radar for details';
  const runs = c.runs[k] || [], i = findIdx(c.t, curT);
  let start = 0;
  for (let j = 0; j < runs.length && runs[j] <= i; j += 2) start = runs[j];
  const name = DATA.regions[k].name, label = CONTROL_LABELS[runValue(runs, i)];
  const head = `${name}: ${label} for ${Math.max(0, curT - c.t[start]).toFixed(0)} s`;
  if (location.protocol === 'file:') return head;      // a saved page has no server to ask for the reasons
  const ask = ++_controlAsk, round = R.round, t = curT;
  fetch(`/control?round=${round}&t=${t.toFixed(3)}&area=${encodeURIComponent(name)}`)
    .then(r => r.ok ? r.json() : null).then(ex => {
      // a late answer must not overwrite a newer click, a selected player or another moment
      if (!ex || ex.error || ask !== _controlAsk || selectedSlot || !LAYERS.control || R.round !== round || curT !== t) return;
      els.infoBar.textContent = head + '. ' + controlReasons(ex);
    })
    .catch(() => {});
  return head;
}

function controlReasons(ex) {
  const side = s => {
    const x = ex[s], who = x.shooters.map(p => `${p.player} (${p.gun}) covers ${Math.round(p.covers * 100)}% from ${p.dist} u`);
    return `${s}: ` + [x.present.length ? `in it ${x.present.join(', ')}` : '', who.join('; '),
      x.arrive == null ? 'no way in without a fight' : `there in ${x.arrive} s`, `saw ${Math.round(x.known * 100)}% of it`]
      .filter(Boolean).join(', ');
  };
  return [side('T'), side('CT'), ex.burning > 0 ? `on fire ${Math.round(ex.burning * 100)}%` : ''].filter(Boolean).join('. ');
}

// Share of the key areas' floor (entrances, mid, sites: DATA.control_key) each side holds now (held or ground), the
// contested share, and the players alive, as a bar on the radar. Spawns and back corridors do not count.
function drawMapShare(i) {
  const area = DATA.control_area || [], c = R.control, keys = DATA.control_key || [];
  if (!area.length || !keys.length) return;
  const total = keys.reduce((n, k) => n + area[k], 0) || 1;
  const share = { T: 0, CT: 0, contested: 0 };
  keys.forEach(k => {
    const a = area[k] / total;
    const l = CONTROL_LABELS[runValue(c.runs[k] || [], i)];
    if (l === 'T' || l === 'T ground') share.T += a;
    else if (l === 'CT' || l === 'CT ground') share.CT += a;
    else if (l === 'contested') share.contested += a;
  });
  const x = 14, y = 14, w = 300, h = 8;
  ctx.save();
  ctx.setTransform(canvas.width / SIZE, 0, 0, canvas.width / SIZE, 0, 0);   // fixed on screen, whatever the zoom
  ctx.fillStyle = 'rgba(11, 13, 16, 0.8)'; ctx.beginPath(); ctx.roundRect(x - 8, y - 8, w + 16, h + 30, 8); ctx.fill();
  let at = x;
  const contested = CONTROL_COLORS['contested'].slice(0, 7);
  for (const [k, col] of [['T', CONTROL_COLORS['T']], ['contested', contested], ['CT', CONTROL_COLORS['CT']]]) {
    ctx.fillStyle = col; ctx.fillRect(at, y, w * share[k], h); at += w * share[k];
  }
  ctx.fillStyle = 'rgba(255, 255, 255, 0.08)'; ctx.fillRect(at, y, x + w - at, h);
  ctx.font = '600 10px Inter, Segoe UI, sans-serif'; ctx.textBaseline = 'top';
  const alive = side => R.tracks.filter(tr => tr.side === side && !tr.slot.endsWith('_6') && sampleTrack(tr, curT).alive).length;
  ctx.fillStyle = SIDE_COL.T; ctx.textAlign = 'left'; ctx.fillText(`T ${Math.round(share.T * 100)}% · ${alive('T')} alive`, x, y + h + 6);
  ctx.fillStyle = contested; ctx.textAlign = 'center'; ctx.fillText(`${Math.round(share.contested * 100)}% contested`, x + w / 2, y + h + 6);
  ctx.fillStyle = SIDE_COL.CT; ctx.textAlign = 'right'; ctx.fillText(`${alive('CT')} alive · CT ${Math.round(share.CT * 100)}%`, x + w, y + h + 6);
  ctx.restore();
}


// ─── Control tab: who held each key area over the round, and every change with its likely cause ───

function _controlRuns(runs, n) {
  const out = [];
  for (let k = 0; k < runs.length; k += 2) out.push([runs[k], k + 2 < runs.length ? runs[k + 2] : n, CONTROL_LABELS[runs[k + 1]]]);
  return out;
}

// The current moment on the strips.
function updateControlCursor() {
  const cur = document.getElementById('csCursor'), cv = document.querySelector('#controlStrips canvas');
  if (!cur || !cv || !R) return;
  const box = document.getElementById('controlStrips').getBoundingClientRect(), r = cv.getBoundingClientRect();
  cur.style.left = (r.left - box.left + (curT - R.t0) / Math.max(R.t1 - R.t0, 1) * r.width) + 'px';
}

function buildControlPanel() {
  const strips = document.getElementById('controlStrips'), list = document.getElementById('controlChanges');
  const c = R && R.control;
  if (!c || !c.t.length) { strips.innerHTML = '<div class="dbg-empty">No area control for this round.</div>'; list.innerHTML = ''; return; }
  const keys = DATA.control_key || [], n = c.t.length, span = Math.max(R.t1 - R.t0, 1);
  strips.innerHTML = keys.map(k => `<div class="cs-row" data-k="${k}"><span>${DATA.regions[k].name}</span><canvas width="300" height="12"></canvas></div>`).join('');
  strips.insertAdjacentHTML('beforeend', '<div class="cs-cursor" id="csCursor"></div>');
  strips.querySelectorAll('.cs-row').forEach(row => {
    const k = +row.dataset.k, cv = row.querySelector('canvas'), g = cv.getContext('2d');
    const runs = _controlRuns(c.runs[k] || [], n);
    for (const [a, b, label] of runs) {
      const x0 = (c.t[a] - R.t0) / span * cv.width, x1 = (c.t[Math.min(b, n - 1)] - R.t0) / span * cv.width;
      if (label !== 'none') { g.fillStyle = CONTROL_COLORS[label]; g.fillRect(x0, 0, Math.max(1, x1 - x0), cv.height); }
    }

    for (const kl of R.kills || []) {   // kills as white ticks
      g.fillStyle = 'rgba(255,255,255,0.7)'; g.fillRect((kl.t - R.t0) / span * cv.width, 0, 1, cv.height);
    }
    row.addEventListener('click', ev => {
      const r = cv.getBoundingClientRect();
      if (ev.clientX >= r.left) setTime(R.t0 + (ev.clientX - r.left) / r.width * span);
    });
  });
  const moves = c.moves || [];      // the round's control story, from src/layer2_round/control_story.py (changes)
  list.innerHTML = '<div class="muted" style="margin:12px 0 4px;font-size:11px;color:var(--text-dim)">Changes of hands in the key areas</div>' +
    moves.map(x => `<div class="cs-change" data-t="${x.t}"><b>${fmtClock(x.t)}</b>${x.text}: ${x.areas.join(', ')}` +
      `${x.cause ? ` <span style="color:var(--text-dim)">(${x.cause})</span>` : ''}</div>`).join('');
  list.insertAdjacentHTML('beforeend', sideMapSurprises());
  list.querySelectorAll('.cs-change').forEach(el => el.addEventListener('click', () => setTime(+el.dataset.t)));
  updateControlCursor();
}


// The round's surprises from the side maps (upper-case letters in R.sidemap): an enemy where that side did not expect
// him, a second or more in a row, as clickable lines under the control story.
function sideMapSurprises() {
  const f = R && R.sidemap;
  if (!f || !f.t.length) return '';
  const out = [];
  for (const side of ['T', 'CT']) {
    const rows = f[side] || [];
    (DATA.regions || []).forEach((g, k) => {
      let start = null;
      rows.forEach((row, i) => {
        const hit = row[k] && row[k] !== '?' && row[k] !== row[k].toLowerCase();
        if (hit && start === null) start = i;
        if ((!hit || i === rows.length - 1) && start !== null) {
          const end = hit ? i : i - 1;
          if (f.t[end] - f.t[start] >= 1) out.push({ t: f.t[start], dur: f.t[end] - f.t[start], side, region: g.name });
          start = null;
        }
      });
    });
  }
  out.sort((a, b) => a.t - b.t);
  return '<div class="muted" style="margin:12px 0 4px;font-size:11px;color:var(--text-dim)">Surprises (T map / CT map): an enemy where that side did not expect him</div>' +
    (out.length ? out.map(x => `<div class="cs-change" data-t="${x.t}"><b>${fmtClock(x.t)}</b>the ${x.side}s did not expect ` +
      `${x.side === 'T' ? 'a CT' : 'a T'} in ${x.region} (${Math.round(x.dur)} s)</div>`).join('')
      : '<div class="dbg-empty">None this round.</div>');
}

// ─── Drawing ───
// ─── Radar size: logical 760x760 coordinates, backing store at device resolution, CSS size fills the space ───
const SCOREBUG_BAND = 44;   // the scorebug's height (radar.css .scorebug) and its gap to the radar
function fitCanvas() {
  const panel = document.querySelector('.radar-panel');
  // the scorebug sits above the radar, not on it (on Ancient CT spawn is at the top): its band comes off the height
  const bug = LAYERS.hud && R && R.score ? SCOREBUG_BAND : 0;
  const bars = els.legend.offsetHeight + 16 + bug;
  const side = Math.max(360, Math.floor(Math.min(panel.clientHeight - bars - 20, panel.clientWidth - 32)));
  const dpr = window.devicePixelRatio || 1, room = (panel.clientWidth - side) / 2;
  canvas.style.width = canvas.style.height = side + 'px';
  canvas.width = canvas.height = Math.round(side * dpr);
  canvas.parentElement.style.marginTop = bug + 'px';
  canvas.parentElement.classList.toggle('hud-out', room >= 228);
  canvas.parentElement.classList.toggle('feed-out', room >= 316);   // the kill feed beside the radar, top right
  if (R) draw();
}
window.addEventListener('resize', fitCanvas);



function draw() {
  ctx.setTransform(canvas.width / SIZE, 0, 0, canvas.width / SIZE, 0, 0);   // logical SIZE x SIZE units
  ctx.clearRect(0, 0, SIZE, SIZE);

  ctx.save();
  const zoomLvl = currentZoom;
  let followId = document.getElementById('followPlayer').value;

  let c4Carrier = null;
  let c4Dropped = null;
  let c4Planted = null;
  if (R && R.c4) {
    const activeC4 = R.c4.find(c => curT >= c.t0 && curT < c.t1);
    if (activeC4) {
      if (activeC4.type === 'carried') c4Carrier = activeC4.slot;
      else if (activeC4.type === 'dropped') c4Dropped = {x: activeC4.x * SCALE, y: activeC4.y * SCALE};
      else if (activeC4.type === 'planted') c4Planted = {x: activeC4.x * SCALE, y: activeC4.y * SCALE, t0: activeC4.t0};
    }
  }

  if (followId && followId !== 'NONE' && R) {
    const tr = R.tracks.find(t => t.slot === followId);
    if (tr) {
      const s = sampleTrack(tr, curT);
      if (!s.alive) {
        document.getElementById('followPlayer').value = 'NONE';
        followId = 'NONE';
        selectedSlot = null;
        if (typeof applyLogFilter === 'function') applyLogFilter();
      }
    }
  }

  if (zoomLvl > 1.0 && R) {
    let camX = SIZE / 2 + panX;
    let camY = SIZE / 2 + panY;
    if (followId && followId !== 'NONE') {
      const tr = R.tracks.find(t => t.slot === followId);
      if (tr) {
        const s = sampleTrack(tr, curT);
        camX = s.x * SCALE;
        camY = s.y * SCALE;
        panX = camX - SIZE / 2;
        panY = camY - SIZE / 2;
      }
    }
    ctx.translate(SIZE / 2, SIZE / 2);
    ctx.scale(zoomLvl, zoomLvl);
    ctx.translate(-camX, -camY);
  }

  if (img.complete && img.naturalWidth) ctx.drawImage(mapTone(), 0, 0, SIZE, SIZE);
  else mapMissing(1 / currentZoom);
  if (R && LAYERS.control) drawControl();
  if (R && (LAYERS.infoT || LAYERS.infoCT)) drawInfo(LAYERS.infoT ? 'T' : 'CT');
  if (R && (LAYERS.fogT || LAYERS.fogCT)) drawFog(LAYERS.fogT ? 'T' : 'CT');
  if (R && (LAYERS.fogTs || LAYERS.fogCTs)) drawFog(LAYERS.fogTs ? 'T' : 'CT', 's');
  if (R && (LAYERS.mapT || LAYERS.mapCT)) drawSideMap(LAYERS.mapT ? 'T' : 'CT');
  
  // Site letters: quiet markers, so they never compete with the players' state rings
  for (const [letter, at] of [['A', DATA.a_site], ['B', DATA.b_site]]) {
    if (!at) continue;
    const x = at[0] * SCALE, y = at[1] * SCALE;
    ctx.beginPath(); ctx.arc(x, y, 13, 0, Math.PI*2);
    ctx.fillStyle = 'rgba(0, 0, 0, 0.45)'; ctx.fill();
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.55)'; ctx.lineWidth = 1.5; ctx.stroke();
    ctx.fillStyle = 'rgba(255, 255, 255, 0.85)'; ctx.font = 'bold 13px Inter, Segoe UI, sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(letter, x, y);
  }

  if (!R) { ctx.restore(); return; }

  if (LAYERS.regions) drawRegions(1 / currentZoom);
  if (LAYERS.utility) drawUtils();
  if (LAYERS.lineups) drawLineups();
  if (LAYERS.shots) drawShots();

  const tags = [], tagsFirst = [], bodies = [];
  // zoomed in, markers and labels grow only with the square root of the zoom: the map gets bigger, the players
  // stay readable instead of filling the radar
  const mk = currentZoom > 1 ? 1 / Math.sqrt(currentZoom) : 1;
  const around = (x, y) => { ctx.translate(x, y); ctx.scale(mk, mk); ctx.translate(-x, -y); };
  for (const tr of R.tracks) {
    const s = sampleTrack(tr, curT);
    const px = s.x * SCALE, py = s.y * SCALE;
    const teamCol = tr.slot === c4Carrier ? BOMB_COL : SIDE_COL[tr.side];
    const stName = STATE_LIST[s.st] || 'NONE';
    const stColor = STATE_COLORS[stName] || '#888888';
    const stShort = STATE_SHORT[stName] || '---';
    const msName = MICROSTATE_LIST[s.ms] || 'NONE';
    const msColor = STATE_COLORS[msName] || '#888888';
    const wepName = WEP_LIST[s.wep] || '?';

    if (!s.alive) {
      if (tr.slot === 'CT_6' || tr.slot === 'T_6' || tr.slot.endsWith('_6')) continue;
      ctx.save(); around(px, py);
      drawDead(px, py, teamCol);
      ctx.restore();
      continue;
    }

    // Anchor drawing
    if (LAYERS.macro && stName === 'WAITING') {
      const curI = findIdx(tr.t, curT);
      const anchorPx = (tr.ax && tr.ax[curI] ? tr.ax[curI] : tr.x[curI]) * SCALE;
      const anchorPy = (tr.ay && tr.ay[curI] ? tr.ay[curI] : tr.y[curI]) * SCALE;
      ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 1.5;
      ctx.save(); around(anchorPx, anchorPy);          // the anchor mark shrinks with the zoom like the markers
      ctx.beginPath();
      ctx.moveTo(anchorPx - 4, anchorPy - 4); ctx.lineTo(anchorPx + 4, anchorPy + 4);
      ctx.moveTo(anchorPx + 4, anchorPy - 4); ctx.lineTo(anchorPx - 4, anchorPy + 4);
      ctx.stroke();
      ctx.beginPath(); ctx.arc(anchorPx, anchorPy, 3, 0, Math.PI*2); ctx.stroke();
      ctx.restore();
      ctx.globalAlpha = 0.3;
      ctx.setLineDash([2, 4]);
      ctx.beginPath(); ctx.moveTo(px, py); ctx.lineTo(anchorPx, anchorPy); ctx.stroke();
      ctx.setLineDash([]);
      ctx.globalAlpha = 1;
    }

    ctx.save(); around(px, py);

    // Spotted glow
    if (LAYERS.spotted && s.spot) {
      const pulse = 0.4 + 0.3 * Math.sin(curT * 8);
      ctx.globalAlpha = pulse;
      ctx.beginPath(); ctx.arc(px, py, 17, 0, Math.PI*2);
      ctx.fillStyle = '#ffdd00'; ctx.fill();
      ctx.globalAlpha = 1;
    }

    // State rings from the layers that are on: the first is the main ring, a second (micro while macro is also on)
    // a thin outer ring. Their labels are chips placed with the other labels below.
    const rings = [];
    if (LAYERS.macro) rings.push({ name: stName, color: stColor, short: stShort, key: 'st' });
    if (LAYERS.micro && msName !== 'NONE') rings.push({ name: msName, color: msColor, short: STATE_SHORT[msName] || msName, key: 'ms' });
    if (rings[0]) {
      ctx.beginPath(); ctx.arc(px, py, 13, 0, Math.PI*2);
      ctx.strokeStyle = rings[0].color;
      ctx.lineWidth = rings[0].name === 'CONTACT' ? 3 + 1.2 * Math.sin(curT * 10) : 3;
      ctx.stroke();
    }
    if (rings[1]) {
      ctx.beginPath(); ctx.arc(px, py, 18, 0, Math.PI*2);
      ctx.strokeStyle = rings[1].color; ctx.lineWidth = 1.5; ctx.stroke();
    }
    if (LAYERS.shots && _recentShot(tr.slot, 0.25)) {       // firing: a red pulse around the shooter
      ctx.beginPath(); ctx.arc(px, py, 21 + 3 * Math.sin(curT * 40), 0, Math.PI*2);
      ctx.strokeStyle = '#ff4d4d'; ctx.lineWidth = 2; ctx.stroke();
    }
    if (tr.slot === selectedSlot) {
      ctx.setLineDash([4, 3]); ctx.beginPath(); ctx.arc(px, py, 25, 0, Math.PI*2);
      ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 1.2; ctx.stroke(); ctx.setLineDash([]);
    }

    // View cone (longer while he holds an angle), body, health and number (radar.js, shared with the viewer)
    drawBody(px, py, s, teamCol, tr.slot.replace(/^(CT_|T_)/, ''), LAYERS.macro && stName === 'WAITING' ? 58 : 36);

    // Jump arrow
    if (s.jump) {
      ctx.fillStyle = '#00ff88'; ctx.font = 'bold 10px Inter, Segoe UI, sans-serif';
      ctx.textAlign = 'center'; ctx.textBaseline = 'bottom';
      ctx.fillText('\u2191', px, py - 18);
    }

    ctx.restore();
    bodies.push([px, py]);
    const selected = tr.slot === selectedSlot;
    if (LAYERS.names) {
      const sz = nameTagSize(tr, s);
      (selected ? tagsFirst : tags).push({ px, py, w: sz.w, h: sz.h, spots: _spots(sz.w, sz.h), draw: (cx, top) => drawNameTag(tr, s, cx, top, teamCol) });
    }
    // A state chip shows when it matters: the selected player, a fight, a state that began within STATE_CHIP_SEC,
    // or always with the "All state labels" layer.
    const i0 = findIdx(tr.t, curT);
    for (const ring of rings) {
      const fresh = curT - stateSince(tr, ring.key, i0) <= STATE_CHIP_SEC;
      if (!(LAYERS.statelabels || selected || ring.name === 'CONTACT' || fresh)) continue;
      const w = chipWidth(ring.short);
      (selected ? tagsFirst : tags).push({ px, py, w, h: 15, spots: [[0, -14 - 15], ..._spots(w, 15)], draw: (cx, top) => drawStateChip(ring.short, ring.color, cx, top) });
    }
    const roles = LAYERS.tactics && R.tactics && R.tactics.roles[tr.slot];
    if (roles) {
      const text = roles.join(' '), w = roleWidth(text);
      tags.push({ px, py, w, h: 12, spots: _spots(w, 12), draw: (cx, top) => drawRoleTag(text, cx, top) });
    }
  }
  placeTags(tagsFirst.concat(tags), bodies, mk);

  // Draw dropped C4
  if (c4Dropped) {
    ctx.drawImage(OFFICIAL_ICONS.c4, c4Dropped.x - 9, c4Dropped.y - 9, 18, 18);
  }
  
  // Draw planted C4
  if (c4Planted) {
    // Slower blinking (dark red to light red) using brightness filter
    // 2x slower: changed multiplier from 15 to 7.5
    const pulse = 0.5 + 0.5 * Math.sin((curT - c4Planted.t0) * 7.5);
    // Pulse brightness between 40% and 100%
    ctx.filter = `brightness(${40 + 60 * pulse}%)`;
    ctx.drawImage(OFFICIAL_ICONS.c4, c4Planted.x - 9, c4Planted.y - 9, 18, 18);
    ctx.filter = 'none'; // reset filter
  }

  // Update info bar if a player is selected
  if (selectedSlot) {
    const tr = R.tracks.find(t => t.slot === selectedSlot);
    if (tr) {
      const s = sampleTrack(tr, curT);
      const stName = STATE_LIST[s.st] || 'NONE';
      const msName = MICROSTATE_LIST[s.ms] || 'NONE';
      const wepName = WEP_LIST[s.wep] || '?';
      const zoneName = R.zones ? (R.zones[s.zn] || '?') : '?';
      els.infoBar.textContent = `${tr.name || tr.slot} (${tr.slot}) | State: ${stName}${msName !== 'NONE' ? ' + ' + msName : ''} | Speed: ${Math.round(s.spd)} u/s | Weapon: ${wepName} | Zone: ${zoneName} | Duck: ${s.duck?'Yes':'No'} | Walk: ${s.walk?'Yes':'No'} | Spotted: ${s.spot?'Yes':'No'} | HP: ${s.hp}`;
    }
  }
  updateDebugPanel();
  updateRoster();

  ctx.restore();
  if (LAYERS.control && R.control && R.control.t.length) drawMapShare(findIdx(R.control.t, curT));
  updateControlCursor();

  // ─── Scale bar (fixed on screen) ───
  if (DATA.sx) {
    const scaleBarUnits = [100, 200, 500, 1000, 1500, 2000];
    const zoomLvl2 = currentZoom;
    let chosenUnits = 500;
    for (const u of scaleBarUnits) {
      const barPx = u * Math.abs(DATA.sx) * SCALE * zoomLvl2;
      if (barPx >= 40 && barPx <= 180) { chosenUnits = u; break; }
    }
    const barLen = chosenUnits * Math.abs(DATA.sx) * SCALE * zoomLvl2;
    const bx = (SIZE - barLen) / 2, by = SIZE - 18, bh = 6;
    ctx.fillStyle = 'rgba(0,0,0,0.55)';
    ctx.fillRect(bx - 4, by - 16, barLen + 8, 24);
    ctx.fillStyle = '#fff';
    ctx.fillRect(bx, by, barLen, 2);
    ctx.fillRect(bx, by - bh, 2, bh);
    ctx.fillRect(bx + barLen, by - bh, 2, bh);
    ctx.font = '11px Consolas, monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'bottom';
    ctx.fillText(chosenUnits + 'u', bx + barLen / 2, by - 2);
  }
}


// ─── Tactics (layer 2): the round's two lines, its key moments, and the same moments on the seek bar ───
const TAC_COLORS = { prior: '#9b7bff', mid: '#ff8a3d', setup: '#4dc3ff', commit: '#f5f5f5', hit: '#ff4d4d', plant: '#44d68a', ct: '#8ecae6', push: '#9ca3af' };   // commit and push off amber: amber is the brand's (play, selection)

// A printed clock back to the replay's time: "1:17" counts down from ROUND_TIME_SEC, "0:21 after plant" up from the plant
function _clockToT(text, plantT) {
  const m = text.match(/(\d+):(\d\d)/);
  const secs = +m[1] * 60 + +m[2];
  return / after plant/.test(text) && plantT != null ? plantT + secs : ROUND_TIME_SEC - secs;
}

function _tacLine(line, plantT) {
  return _escHtml(line).replace(/\b\d+:\d\d( after plant)?/g,
    c => `<span class="tac-t" data-t="${_clockToT(c, plantT).toFixed(2)}">${c}</span>`);
}

function updateTactics() {
  const tac = R && R.tactics, body = document.getElementById('tacticsBody');
  document.getElementById('seekMarks').innerHTML = '';
  if (!tac) {
    body.innerHTML = '<div class="tac-none">No layer-2 reading for this round.</div>';
    addExtraMarks();
    return;
  }
  const plant = tac.marks.find(m => m.kind === 'plant');
  const plantT = plant ? plant.t : null;
  body.innerHTML = `<div class="tac-team">T side: <b>${_escHtml(tac.team)}</b></div>` +
    `<div class="tac-line"><span class="k">What they tried</span>${_tacLine(tac.lines[0], plantT)}</div>` +
    (tac.lines[1] ? `<div class="tac-line"><span class="k">Utility and roles</span>${_tacLine(tac.lines[1], plantT)}</div>` : '') +
    (tac.lines[2] ? `<div class="tac-line"><span class="k">CT side</span>${_tacLine(tac.lines[2], plantT)}</div>` : '') +
    ((tac.story || []).length ? `<div class="tac-line"><span class="k">Round story</span><ol class="tac-story">` +
      tac.story.map(s => `<li>${_tacLine(s, plantT)}</li>`).join('') + '</ol></div>' : '') +
    '<ul class="tac-marks">' + tac.marks.map(m =>
      `<li data-t="${m.t.toFixed(2)}"><span class="sw" style="background:${TAC_COLORS[m.kind]}"></span>` +
      `<span class="when">${fmtClock(m.t)}</span>${_escHtml(m.label)}${m.t1 != null ? ' until ' + fmtClock(m.t1) : ''}</li>`).join('') +
    '</ul>';
  const span = Math.max(1e-6, R.t1 - R.t0);
  document.getElementById('seekMarks').innerHTML = tac.marks.map(m => {
    const a = (m.t - R.t0) / span * 100, b = ((m.t1 != null ? m.t1 : m.t) - R.t0) / span * 100;
    return `<span class="seek-mark" data-t="${m.t.toFixed(2)}" title="${_escHtml(m.label)} ${fmtClock(m.t)}" ` +
           `style="left:${a.toFixed(2)}%;width:calc(${Math.max(0, b - a).toFixed(2)}% + 3px);background:${TAC_COLORS[m.kind]}"></span>`;
  }).join('');
  addExtraMarks();
}

// --extra span files (src/replay/layers.py): each file's spans of this round, a row above the Tactics marks.
const EXTRA_COLORS = ['#4dc3ff', '#ff8a3d', '#44d68a', '#9b7bff', '#ff4d4d', '#f5f5f5'];
function addExtraMarks() {
  if (!R || !LAYERS.extra) return;
  const span = Math.max(1e-6, R.t1 - R.t0), files = DATA.extra || [];
  document.getElementById('seekMarks').insertAdjacentHTML('beforeend', (R.extra || []).map(s => {
    const a = (s.t0 - R.t0) / span * 100, b = (s.t1 - R.t0) / span * 100, f = files[s.layer] || {};
    const color = s.color || f.color || EXTRA_COLORS[s.layer % EXTRA_COLORS.length];
    return `<span class="seek-mark extra" data-t="${s.t0.toFixed(2)}" title="${_escHtml(f.name || '')}: ${_escHtml(s.label)} ` +
           `${fmtClock(s.t0)}-${fmtClock(s.t1)}" style="left:${a.toFixed(2)}%;width:calc(${Math.max(0, b - a).toFixed(2)}% + 3px);` +
           `background:${_escHtml(color)}"></span>`;
  }).join(''));
}

for (const id of ['tacticsBody', 'seekMarks']) {
  document.getElementById(id).addEventListener('click', ev => {
    const el = ev.target.closest('[data-t]');
    if (!el || !R) return;
    playing = false; els.play.textContent = '\u25b6 Play';
    setTime(parseFloat(el.dataset.t));
  });
}

// ─── Labelling (layer 2): right / wrong per engine claim, with the correction when wrong ───
// Saved per demo by the server (POST /labels, src/layer2_round/labels.py); a file:// copy keeps them in this browser.
const LABEL_NAMES = { primary_site: 'Primary site', set_up_t: 'Set up', commit_t: 'Commit', hit_t: 'Hit', entry: 'Entry',
                      lurkers: 'Lurkers', bomb: 'Bomb', set_play: 'Set play', other_first: 'Other site first' };
const LABEL_ONLINE = location.protocol.startsWith('http');
const LABEL_STORE = 'labels:' + DATA.demo;
let LABELS = { rounds: {} };
let labDraft = {};      // field -> {verdict, value} for the round on screen
let labCursor = 0;      // the claim the keyboard acts on
let labNotes = '';
let labSaving = false;  // a save is on its way to the server (a second one waits for it)

// empty stays empty and quotes are escaped: these strings also go into attribute values
function _labEsc(v) { return v == null ? '' : String(v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }

function _labeller() { try { return localStorage.getItem('labeller') || ''; } catch (e) { return ''; } }

function loadLabels() {
  if (LABEL_ONLINE) {
    // the round on screen may have loaded first: its draft must start from what was saved, or a save would replace it
    fetch('/labels').then(r => r.json()).then(d => { LABELS = d.rounds ? d : { rounds: {} }; if (R) resetLabelDraft(); updateLabels(); }).catch(() => {});
  } else {
    try { LABELS = JSON.parse(localStorage.getItem(LABEL_STORE) || 'null') || { demo: DATA.demo, rounds: {} }; } catch (e) { /* none */ }
    updateLabels();
  }
}

function _labPlayerName(steamid) {
  const p = Object.values((R.tactics && R.tactics.players) || {}).find(p => p.steamid === steamid);
  return p ? p.name : (steamid ? '?' : 'none');
}

function _labShow(kind, v) {
  if (kind === 'time') return v == null ? 'none' : fmtClock(v);
  if (kind === 'player') return _labPlayerName(v);
  if (kind === 'players') return v && v.length ? v.map(_labPlayerName).join(', ') : 'none';
  if (kind === 'set') return v && v.length ? v.join(' + ') : 'none';
  return v == null ? 'none' : String(v);
}

function _labFix(key, kind, d) {
  const players = Object.values(R.tactics.players || {});
  if (kind === 'time') {
    return `<button data-act="now">Set to now (${fmtClock(curT)})</button><button data-act="clear">None</button>` +
           `<span class="lab-engine">${_labShow('time', d.value)}</span>`;
  }
  if (kind === 'player') {
    return `<select data-act="pick"><option value="">none</option>` + players.map(p =>
      `<option value="${p.steamid}"${p.steamid === d.value ? ' selected' : ''}>${_labEsc(p.name)}</option>`).join('') + '</select>';
  }
  if (kind === 'players') {
    const on = new Set(d.value || []);
    return players.map(p => `<label><input type="checkbox" data-act="toggle" value="${p.steamid}"${on.has(p.steamid) ? ' checked' : ''}>` +
                            `${_labEsc(p.name)}</label>`).join('');
  }
  if (LABEL_CHOICES[key]) {
    return `<select data-act="pick">` + LABEL_CHOICES[key].map(c =>
      `<option${c === d.value ? ' selected' : ''}>${c}</option>`).join('') + '</select>';
  }
  return `<input type="text" data-act="text" value="${_labEsc(d.value || '')}" placeholder="none, or describe the set">`;
}

function updateLabels() {
  const box = document.getElementById('labelBox');
  const tac = R && R.tactics;
  _labRoundNames();
  if (!tac || !tac.fields) { box.innerHTML = ''; return; }
  const mine = _labMine(R), state = _labState(R);
  const readable = DATA.rounds.filter(r => r.tactics && r.tactics.fields);
  const done = readable.filter(r => _labState(r) === 'done').length;
  box.innerHTML = '<h3>Label this round</h3><div class="hint">Mark each claim right or wrong; when wrong, give the ' +
    'correct value (for a time: move the replay there and press "Set to now").</div>' +
    '<div class="lab-keys">Keys: <kbd>Up</kbd>/<kbd>Down</kbd> pick a claim, <kbd>R</kbd> right, <kbd>W</kbd> wrong, ' +
    '<kbd>T</kbd> time = now, <kbd>Enter</kbd> save, <kbd>Shift+Enter</kbd> save and next round.</div>' +
    Object.entries(LABEL_FIELDS).map(([key, kind], i) => {
      const d = labDraft[key] || {};
      const fix = d.verdict === 'wrong' ? `<div class="lab-fix">${_labFix(key, kind, d)}</div>` : '';
      return `<div class="lab-row${i === labCursor ? ' cur' : ''}" data-key="${key}"><span class="lab-name">${LABEL_NAMES[key] || key}</span>` +
        `<span class="lab-engine">${_labEsc(_labShow(kind, tac.fields[key]))}</span>` +
        `<span class="lab-btns"><button class="ok${d.verdict === 'right' ? ' on' : ''}" data-act="right">Right</button>` +
        `<button class="no${d.verdict === 'wrong' ? ' on' : ''}" data-act="wrong">Wrong</button></span>${fix}</div>`;
    }).join('') +
    `<div class="lab-foot"><textarea data-act="notes" placeholder="Notes (optional)">${_labEsc(labNotes)}</textarea>` +
    `<div class="row"><input type="text" data-act="labeller" value="${_labEsc(_labeller())}" placeholder="Your name" size="14">` +
    `<button class="lab-save" data-act="save">Save labels</button>` +
    `<button class="lab-save" data-act="savenext">Save and next</button>` +
    `<button class="lab-next" data-act="next">Next unlabelled</button>` +
    (LABEL_ONLINE ? '' : '<button class="lab-save" data-act="download">Download labels</button>') +
    `<span class="lab-status" id="labStatus">${mine ? (state === 'done' ? 'Saved ' : 'Partly labelled, saved ') + mine.updated : 'Not labelled yet'} · ` +
    `${done} of ${readable.length} rounds labelled by you</span></div></div>`;
}

function _labMine(r) { return (r && (LABELS.rounds[String(r.round)] || {})[_labeller()]) || null; }

// 'done' when every claim has a verdict, 'partial' when some have, '' when you saved nothing for the round.
function _labState(r) {
  const mine = _labMine(r);
  if (!mine) return '';
  return Object.keys(LABEL_FIELDS).every(k => mine.fields[k] && mine.fields[k].verdict) ? 'done' : 'partial';
}

// The round list says which rounds you have labelled and which still wait for you (only once you label).
function _labRoundNames() {
  const tags = { done: '  (labelled)', partial: '  (partly labelled)', '': '  (to label)' };
  DATA.rounds.forEach((r, i) => {
    const tag = _labeller() && r.tactics && r.tactics.fields ? tags[_labState(r)] : '';
    els.roundSel.options[i].textContent = `R${r.round + 1}${tag}`;
  });
}

// The next round after this one that has a reading and no labels of yours (wrapping around).
function nextUnlabelled() {
  const n = DATA.rounds.length, cur = DATA.rounds.indexOf(R);
  for (let k = 1; k <= n; k++) {
    const i = (cur + k) % n, r = DATA.rounds[i];
    if (r !== R && r.tactics && r.tactics.fields && _labState(r) !== 'done') { els.roundSel.value = i; loadRound(i); return; }
  }
  const st = document.getElementById('labStatus');
  if (st) st.textContent = 'Every round with a reading is labelled';
}

function resetLabelDraft() {
  const mine = _labMine(R);
  labDraft = mine ? JSON.parse(JSON.stringify(mine.fields)) : {};
  labNotes = mine ? (mine.notes || '') : '';
  labCursor = 0;
}

// Keyboard labelling while the Tactics tab is open; true when the key was used.
function labKey(e) {
  const panel = document.querySelector('.side-panels .panel[data-tab="tactics"]');
  if (!panel || panel.hidden || !R || !R.tactics || !R.tactics.fields || e.ctrlKey || e.altKey || e.metaKey) return false;
  const keys = Object.keys(LABEL_FIELDS), key = keys[labCursor];
  const row = document.querySelector(`#labelBox .lab-row[data-key="${key}"]`);
  if (e.code === 'Enter' || e.code === 'NumpadEnter') {
    if (e.target.closest && e.target.closest('button')) return false;   // Enter on a focused button presses it
    saveLabels(e.shiftKey ? nextUnlabelled : null);
    return true;
  }
  if (e.code === 'ArrowDown') labCursor = Math.min(keys.length - 1, labCursor + 1);
  else if (e.code === 'ArrowUp') labCursor = Math.max(0, labCursor - 1);
  else if (e.code === 'KeyR' && row) { _labEdit(row, 'right'); labCursor = Math.min(keys.length - 1, labCursor + 1); }
  else if (e.code === 'KeyW' && row) _labEdit(row, 'wrong');
  else if (e.code === 'KeyT' && row && LABEL_FIELDS[key] === 'time') { _labEdit(row, 'wrong'); _labEdit(row, 'now'); }
  else return false;
  updateLabels();
  return true;
}

function _labEdit(row, act, el) {
  const key = row.dataset.key, d = labDraft[key] = labDraft[key] || {};
  if (act === 'right' || act === 'wrong') { d.verdict = act; if (act === 'right') delete d.value; }
  else if (act === 'now') d.value = Math.round(curT * 100) / 100;
  else if (act === 'clear') d.value = null;
  else if (act === 'pick' || act === 'text') d.value = el.value === '' ? null : el.value;
  else if (act === 'toggle') {
    const on = new Set(d.value || []);
    el.checked ? on.add(el.value) : on.delete(el.value);
    d.value = [...on].sort();
  }
}

// `after` (go to the next round) runs only if the round on screen is still the one saved.
function saveLabels(after) {
  const labeller = _labeller(), status = t => { document.getElementById('labStatus').textContent = t; };
  if (!labeller) { status('Enter your name first'); return; }
  if (labSaving) { status('Still saving the last change...'); return; }
  const fields = {};
  for (const [key, d] of Object.entries(labDraft)) {
    if (d.verdict) fields[key] = { verdict: d.verdict, engine: R.tactics.fields[key], value: d.verdict === 'wrong' ? (d.value ?? null) : null };
  }
  if (!Object.keys(fields).length) { status('Mark at least one claim right or wrong first'); return; }
  const saved = R, body = { round: R.round, labeller, fields, notes: labNotes };
  const done = () => { updateLabels(); if (after && R === saved) after(); };
  if (!LABEL_ONLINE) {
    (LABELS.rounds[String(R.round)] = LABELS.rounds[String(R.round)] || {})[labeller] =
      { updated: new Date().toISOString().slice(0, 19), notes: labNotes, fields };
    try { localStorage.setItem(LABEL_STORE, JSON.stringify(LABELS)); } catch (e) { /* full or blocked */ }
    done();
    return;
  }
  labSaving = true;
  fetch('/labels', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    .then(r => r.json()).then(d => {
      if (d.error) { status(d.error); return; }
      LABELS = d; done();
    }).catch(() => status('Could not reach the server')).finally(() => { labSaving = false; });
}

function downloadLabels() {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(LABELS, null, 1)], { type: 'application/json' }));
  a.download = DATA.demo + '.json';
  a.click();
}

document.getElementById('labelBox').addEventListener('click', ev => {
  const el = ev.target.closest('[data-act]');
  if (!el || !R) return;
  const act = el.dataset.act;
  if (act === 'save') { saveLabels(); return; }
  if (act === 'savenext') { saveLabels(nextUnlabelled); return; }
  if (act === 'next') { nextUnlabelled(); return; }
  if (act === 'download') { downloadLabels(); return; }
  const row = el.closest('.lab-row');
  if (row) labCursor = Math.max(0, Object.keys(LABEL_FIELDS).indexOf(row.dataset.key));
  if (row && ['right', 'wrong', 'now', 'clear'].includes(act)) { _labEdit(row, act, el); updateLabels(); }
});
document.getElementById('labelBox').addEventListener('change', ev => {
  const el = ev.target.closest('[data-act]');
  if (!el || !R) return;
  const act = el.dataset.act;
  if (act === 'labeller') {
    _labSetName(el.value);
    if (_labMine(R)) resetLabelDraft();   // this name already labelled the round: show that; else keep the draft
    updateLabels(); return;
  }
  if (act === 'notes') { labNotes = el.value; return; }
  const row = el.closest('.lab-row');
  if (row) { _labEdit(row, act, el); el.blur(); }   // the keys work again right after a pick
});
// The name is kept as it is typed, so a save pressed before leaving the box already has it.
document.getElementById('labelBox').addEventListener('input', ev => {
  const el = ev.target.closest('[data-act="labeller"]');
  if (el) _labSetName(el.value);
});
function _labSetName(name) { try { localStorage.setItem('labeller', name.trim()); } catch (e) { /* not kept */ } }
loadLabels();

// ─── Debug panel ───
// Renders the uniform `log.debug` payload produced by every macrostate (src/layer1_states/debug.py).
// There is NO per-algorithm code here: a new algorithm only has to emit `debug`.
const DBG_MICRO = MICROSTATE_LIST.filter(n => n !== 'NONE');   // micro lane, in priority order
const DBG_ORDER = ['INITIAL_SETUP', 'WAITING', 'ROTATING', 'RUSHING', 'LURKING', 'CONTACT', ...DBG_MICRO];
const DBG_MARK_OK = '<svg class="dbg-mark ok" viewBox="0 0 16 16" role="img" aria-label="met"><path d="M3 8.5l3.2 3.2L13 4.5"/></svg>';
const DBG_MARK_NO = '<svg class="dbg-mark no" viewBox="0 0 16 16" role="img" aria-label="not met"><path d="M4 4l8 8M12 4l-8 8"/></svg>';
const DBG_OPS = { '>=': '&ge;', '<=': '&le;', '>': '&gt;', '<': '&lt;', '==': '=' };
let _dbgKey = null;
let _dbgSel = new Set(DBG_ORDER);   // algorithms whose card is shown; persisted per browser
try {
  const saved = JSON.parse(localStorage.getItem('dbgSel') || 'null');
  if (Array.isArray(saved)) {
    _dbgSel = new Set(saved.filter(n => DBG_ORDER.includes(n)));
    // A selection saved before the micro lane existed (no '*micro' marker) would hide the lane forever: add it once.
    if (!saved.includes('*micro')) DBG_MICRO.forEach(n => _dbgSel.add(n));
  }
} catch (e) { /* storage unavailable: keep default */ }

let _dbgOpenPref = {};   // algorithm -> true/false when the user forced a card open/closed
try { _dbgOpenPref = JSON.parse(localStorage.getItem('dbgOpen') || '{}') || {}; } catch (e) { /* default */ }

function _dbgToggleCard(name, wasOpen) {
  _dbgOpenPref[name] = !wasOpen;
  try { localStorage.setItem('dbgOpen', JSON.stringify(_dbgOpenPref)); } catch (e) { /* ignore */ }
  _dbgKey = null;
  updateDebugPanel();
}

function _dbgToggle(name) {
  if (name === '*all') _dbgSel = new Set(DBG_ORDER);
  else if (name === '*none') _dbgSel = new Set();
  else if (_dbgSel.has(name)) _dbgSel.delete(name);
  else _dbgSel.add(name);
  try { localStorage.setItem('dbgSel', JSON.stringify([..._dbgSel, '*micro'])); } catch (e) { /* ignore */ }
  _dbgKey = null;
  updateDebugPanel();
}
document.getElementById('telemetryContent').addEventListener('click', ev => {
  const b = ev.target.closest('[data-dbg]');
  if (b) { _dbgToggle(b.dataset.dbg); return; }
  const c = ev.target.closest('[data-card]');
  if (c) { _dbgToggleCard(c.dataset.card, c.dataset.open === '1'); return; }
  const row = ev.target.closest('[data-param]');
  if (row) focusParam(row.dataset.param);
});

function _dbgNum(v, unit) {
  const n = (typeof v === 'number') ? (Number.isInteger(v) ? String(v) : v.toFixed(1)) : _escHtml(String(v));
  return unit ? `${n}<span class="u"> ${_escHtml(unit)}</span>` : n;
}

function _dbgRow(r) {
  const label = `<span class="l">${_escHtml(r.label)}</span>`;
  const value = `<span class="v">${_dbgNum(r.value, r.unit)}</span>`;
  if (r.ok === undefined) return `<div class="dbg-row">${label}${value}<span class="req"></span><span class="m"></span></div>`;
  const op = DBG_OPS[r.op] !== undefined ? DBG_OPS[r.op] : _escHtml(r.op);
  const req = `<span class="req">${op} ${_dbgNum(r.limit, r.unit)}</span>`;
  const names = [r.param, ...(r.via || [])].filter(n => paramLabels([n]).length);
  const tune = names.length ? ` tunable" data-param="${_escHtml(names[0])}" title="Tuned by: ${_escHtml(paramLabels(names).join(', '))}` : '';
  return `<div class="dbg-row ${r.ok ? 'is-ok' : 'is-no'}${tune}">${label}${value}${req}<span class="m">${r.ok ? DBG_MARK_OK : DBG_MARK_NO}</span></div>`;
}

function _dbgSection(title, rows, cls, compact) {
  if (compact) {
    const bits = rows.map(r => `<span class="k">${_escHtml(r.label)}</span> <span class="v">${_dbgNum(r.value, r.unit)}</span>`);
    return `<div class="dbg-inline">${bits.join('<span class="sep"> / </span>')}</div>`;
  }
  return `<div class="dbg-sec ${cls || ''}"><div class="dbg-sec-title">${_escHtml(title)}</div>${rows.map(_dbgRow).join('')}</div>`;
}

// The log of one algorithm covering time t (latest start wins), or null.
function _dbgPick(logs, slot, state, t) {
  let best = null;
  for (const l of logs) {
    if (l.debug && l.debug.state === state && String(l.slot) === String(slot) && l.t0 <= t && t <= l.t1) {
      if (!best || l.t0 > best.t0) best = l;
    }
  }
  return best;
}

function _dbgNearest(live, t) {
  let best = null, bestD = Infinity;
  for (const p of live) {
    const d = Math.abs(p.t - t);
    if (d < bestD) { bestD = d; best = p; }
  }
  return best;
}

// Live explanations from the server (GET /explain): why each algorithm did or did not claim a tick.
// Absent in the static export (file://) or when the request fails; the panel then shows recorded segments only.
const _dbgExplainCache = new Map();    // "round:slot:tick" -> response
let _dbgExplainOK = location.protocol !== 'file:';
let _dbgExplainTimer = null;
let _dbgLastExplain = null;            // latest response, shown (dimmed) while the next one loads

function _dbgRequestExplain(key, round, slot, t) {
  clearTimeout(_dbgExplainTimer);
  _dbgExplainTimer = setTimeout(() => {
    fetch(`/explain?round=${round}&slot=${encodeURIComponent(slot)}&t=${t}`)
      .then(r => r.ok ? r.json() : Promise.reject(r.status))
      .then(j => { _dbgExplainCache.set(key, j); _dbgLastExplain = j; _dbgKey = null; updateDebugPanel(); })
      .catch(() => { _dbgExplainOK = false; _dbgKey = null; updateDebugPanel(); });
  }, 60);
}

// One algorithm's card. `seg` = recorded segment covering this tick (or null), `ex` = live explanation (or null).
function _dbgCard(state, seg, ex, t, isCurrent, stale) {
  const color = STATE_COLORS[state] || '#888';
  const d = ex || (seg ? seg.debug : null);
  if (!d) {
    return `<div class="dbg-card empty${isCurrent ? ' current' : ''}" style="--c:${color}"><div class="dbg-card-head"><span class="name">${state}</span><span class="note">No segment at this tick</span></div></div>`;
  }
  const sections = d.sections || [];
  let body = sections.filter(sec => sec.compact).map(sec => _dbgSection(sec.title, sec.rows, '', true)).join('');
  body += sections.filter(sec => !sec.compact).map(sec => _dbgSection(sec.title, sec.rows)).join('');
  if (!ex && seg) {                                   // recorded-only mode: show the 1 Hz series nearest to now
    const pt = d.live && d.live.length ? _dbgNearest(d.live, t) : null;
    if (pt) body += _dbgSection(`Live at ${pt.t.toFixed(1)}s`, pt.rows, 'live');
  }
  const range = seg ? `<span class="range">${seg.t0.toFixed(1)}s &ndash; ${seg.t1.toFixed(1)}s</span>` : '';
  const msg = seg ? `<div class="dbg-msg">${_escHtml(seg.msg || '')}</div>` : '';
  // Claiming cards open by default, the rest collapse to one line; a click overrides and is remembered.
  const open = (state in _dbgOpenPref) ? _dbgOpenPref[state] : !!d.ok;
  return `<div class="dbg-card ${d.ok ? 'ok' : 'no'}${isCurrent ? ' current' : ''}${stale ? ' stale' : ''}${open ? ' open' : ''}" style="--c:${color}">` +
    `<div class="dbg-card-head" data-card="${state}" data-open="${open ? 1 : 0}" title="Click to ${open ? 'collapse' : 'expand'}"><span class="tog"></span><span class="name">${state}</span><span class="badge">${_escHtml(d.verdict)}</span>${range}</div>` +
    (open ? `${msg}${body}` : '') + `</div>`;
}

function updateDebugPanel() {
  const host = paramEls.telemetryContent;
  if (!host) return;
  if (!selectedSlot || !R) {
    if (_dbgKey !== 'none') { host.innerHTML = '<div class="dbg-empty">Select a player on the radar.</div>'; _dbgKey = 'none'; }
    return;
  }
  const tr = R.tracks.find(t => t.slot === selectedSlot);
  if (!tr) return;

  const i = findIdx(tr.t, curT);
  const current = STATE_LIST[tr.st[i]];
  const currentMicro = MICROSTATE_LIST[tr.ms ? tr.ms[i] : 0] || 'NONE';   // second lane: both can be "current"
  const logs = R._logs || R.logs || [];

  // Live explanation for this exact tick (cached); until it arrives show the previous one dimmed.
  const exKey = `${R.round}:${tr.slot}:${i}`;
  let exResp = null, stale = false;
  if (_dbgExplainOK) {
    exResp = _dbgExplainCache.get(exKey) || null;
    if (!exResp) {
      _dbgRequestExplain(exKey, R.round, tr.slot, tr.t[i]);
      if (_dbgLastExplain && _dbgLastExplain.i !== undefined) { exResp = _dbgLastExplain; stale = true; }
    }
  }
  const exFor = st => (exResp && exResp.debug && exResp.debug[st]) || null;

  const picks = DBG_ORDER.map(st => _dbgPick(logs, tr.slot, st, curT));
  const spd = Math.round(tr.spd[i]);
  const key = [[..._dbgSel].join(','), tr.slot, current, currentMicro, spd, stale ? 'stale' : '',
    exResp ? exResp.t + ':' + exResp.i : 'noex',
    picks.map(l => l ? l.t0 + ':' + l.t1 + ':' + (l.msg || '') : '-').join('|'),
    picks.map(l => { const pt = !exResp && l && l.debug.live && l.debug.live.length ? _dbgNearest(l.debug.live, curT) : null; return pt ? pt.t : ''; }).join(','),
    R.round].join('#');
  if (key === _dbgKey) return;
  _dbgKey = key;

  const srIdx = tr.sr ? tr.sr[i] : 0;
  const srName = (R.subregions && R.subregions[srIdx] !== undefined) ? R.subregions[srIdx] : 'Unknown';
  const aff = (DATA.subregion_affinity && DATA.subregion_affinity[srName] !== undefined) ? DATA.subregion_affinity[srName] : 'unknown';

  let html = `<div class="dbg-head"><div class="who">${_escHtml(tr.name || tr.slot)} <span style="color:var(--text-dim)">${_escHtml(tr.slot)}</span></div>` +
    `<div class="meta"><span class="chip" style="--c:${STATE_COLORS[current] || '#888'}">${_escHtml(current)}</span>` +
    (currentMicro !== 'NONE' ? `<span class="chip" style="--c:${STATE_COLORS[currentMicro] || '#888'}">${_escHtml(currentMicro)}</span>` : '') +
    `<span>${spd} u/s</span><span>${_escHtml(srName)} (${_escHtml(aff)})</span></div>` +
    `<div class="legend">${DBG_MARK_OK}<span>criterion met</span>${DBG_MARK_NO}<span>not met</span>` +
    `<span class="hint">${_dbgExplainOK ? 'Live evaluation at this tick' : 'Recorded segments only (no server)'}</span></div>` +
    `<div class="dbg-chips">` +
    DBG_ORDER.map((st, k) => {
      const ex = exFor(st);
      const claims = ex ? ex.ok : !!picks[k];
      return `<button type="button" class="dbg-chip${_dbgSel.has(st) ? ' on' : ''}${claims ? ' has' : ''}" data-dbg="${st}" style="--c:${STATE_COLORS[st] || '#888'}" title="${claims ? 'Claims this tick' : 'Does not claim this tick'}">${STATE_SHORT[st] || st}</button>`;
    }).join('') +
    `<button type="button" class="dbg-chip util" data-dbg="*all">All</button><button type="button" class="dbg-chip util" data-dbg="*none">None</button></div></div>`;
  DBG_ORDER.forEach((st, k) => {
    if (_dbgSel.has(st)) html += _dbgCard(st, picks[k], exFor(st), curT, st === current || st === currentMicro, stale);
  });
  if (_dbgSel.size === 0) html += '<div class="dbg-none">No algorithm selected. Pick one above.</div>';
  host.innerHTML = html;
}

// ─── Feed/log scrolling ───
function updateFeeds() {
  updatePanel(els.stateLog, 'log-row');
}

function updatePanel(container, cls) {
  let activeEl = null;
  for (const el of container.children) {
    const t = parseFloat(el.dataset.t);
    el.classList.remove('active');
    if (t <= curT + 0.01) { 
      el.classList.add('past'); 
      if (el.style.display !== 'none') activeEl = el; 
    }
    else el.classList.remove('past');
  }
  if (activeEl) {
    activeEl.classList.add('active');
    activeEl.scrollIntoView({block: 'nearest', behavior: 'auto'});
  }
}


// ─── Time control ───
function setTime(t) {
  curT = Math.max(R.t0, Math.min(R.t1, t));
  els.clock.textContent = fmtClock(curT);
  updateScorebug();
  const frac = (R.t1 > R.t0) ? (curT - R.t0) / (R.t1 - R.t0) : 0;
  els.seek.value = Math.round(frac * 1000);
  els.seek.style.background = `linear-gradient(to right, #e8eaed ${frac * 100}%, #2a2f37 ${frac * 100}%)`;   // the played part
  els.timeLabel.textContent = `${curT.toFixed(1)} / ${R.t1.toFixed(1)}`;
  draw();
  updateFeeds();
  updateKillFeed();
}

function tick(ts) {
  if (playing) {
    const dt = (ts - lastFrame) / 1000;
    lastFrame = ts;
    const sp = parseFloat(els.speed.value);
    let nt = curT + dt * sp;
    if (nt >= R.t1) { nt = R.t1; playing = false; els.play.textContent = '\u25b6 Play'; }
    setTime(nt);
  } else { lastFrame = ts; }
  requestAnimationFrame(tick);
}

function applyLogFilter() {
  const followId = document.getElementById('followPlayer').value;
  const stateFilterEl = document.getElementById('stateFilter');
  const stateFilter = stateFilterEl ? stateFilterEl.value : 'ALL';
  const feeds = [els.stateLog];
  
  
  for (const feed of feeds) {
    if (!feed) continue;
    for (const r of feed.children) {
      let show = true;
      // Player filter
      if (followId !== 'NONE' && r.dataset.slot !== followId) show = false;   // rows show names: match on the slot
      // State filter (only applies to stateLog)
      if (show && feed === els.stateLog && stateFilter !== 'ALL') {
        const txt = r.textContent || '';
        if (!txt.includes(stateFilter)) show = false;
      }
      r.style.display = show ? '' : 'none';
    }
  }
}

document.getElementById('stateFilter').addEventListener('change', applyLogFilter);

// ─── Click & Drag & Scroll detection ───
canvas.addEventListener('wheel', (e) => {
  e.preventDefault();
  if (e.deltaY < 0) {
    currentZoom = Math.min(10.0, currentZoom + 0.2);
  } else {
    currentZoom = Math.max(1.0, currentZoom - 0.2);
  }
  document.getElementById('zoomLevelText').textContent = currentZoom.toFixed(1) + 'x';
  if (currentZoom === 1.0) { panX = 0; panY = 0; }
  draw();
}, { passive: false });

canvas.addEventListener('mousedown', (e) => {
  if (!R) return;
  isDragging = true; isPanMoved = false;
  dragStartX = e.clientX; dragStartY = e.clientY;
  lastPanX = panX; lastPanY = panY;
});

window.addEventListener('mouseup', () => { isDragging = false; });

canvas.addEventListener('mousemove', (e) => {
  const rect = canvas.getBoundingClientRect();
  const mx = (e.clientX - rect.left) * (SIZE / rect.width);
  const my = (e.clientY - rect.top) * (SIZE / rect.height);
  if (DATA.ox !== undefined && DATA.usx) {
    const rpx = mx / SCALE;
    const rpy = my / SCALE;
    const wx = Math.round((rpx - DATA.ox) / DATA.usx);
    const wy = Math.round((rpy - DATA.oy) / DATA.usy);
    document.getElementById('radarCoords').textContent = `x: ${wx}, y: ${wy}`;
  }

  if (LAYERS.regions && !isDragging) {          // the Regions layer names the region under the cursor
    const [lx, ly] = mapPoint(e), k = regionUnder(DATA.regions || [], lx / SCALE, ly / SCALE);
    if (k !== regionHover) { regionHover = k; draw(); }
  }

  if (isDragging) {
    const zoomLvl = currentZoom;
    if (zoomLvl <= 1.0) return;
    const rect = canvas.getBoundingClientRect();
    const dx = (e.clientX - dragStartX) / (rect.width / SIZE);
    const dy = (e.clientY - dragStartY) / (rect.height / SIZE);
    if (Math.abs(dx) > 3 || Math.abs(dy) > 3) isPanMoved = true;
    panX = lastPanX - dx / zoomLvl;
    panY = lastPanY - dy / zoomLvl;
    draw();
  }
});

// A mouse event's point on the map in logical units (radar px times SCALE), zoom, pan and follow undone.
function mapPoint(e) {
  const rect = canvas.getBoundingClientRect();
  let mx = (e.clientX - rect.left) / (rect.width / SIZE);
  let my = (e.clientY - rect.top) / (rect.height / SIZE);
  const zoomLvl = currentZoom;
  const followId = document.getElementById('followPlayer').value || 'NONE';
  if (zoomLvl > 1.0) {
    let camX = SIZE / 2 + panX, camY = SIZE / 2 + panY;
    if (R && followId && followId !== 'NONE') {
      const tr = R.tracks.find(t => t.slot === followId);
      if (tr) { const s = sampleTrack(tr, curT); camX = s.x * SCALE; camY = s.y * SCALE; }
    }
    mx = camX + (mx - SIZE/2) / zoomLvl;
    my = camY + (my - SIZE/2) / zoomLvl;
  }
  return [mx, my];
}

canvas.addEventListener('click', (e) => {
  if (!R || isPanMoved) return;
  const [mx, my] = mapPoint(e);
  const zoomLvl = currentZoom;

  let best = null, bestDist = 20 / zoomLvl;
  for (const tr of R.tracks) {
    const s = sampleTrack(tr, curT);
    if (!s.alive) continue;
    const px = s.x * SCALE, py = s.y * SCALE;
    const d = Math.hypot(mx - px, my - py);
    if (d < bestDist) { bestDist = d; best = tr.slot; }
  }
  selectedSlot = best;
  const followSel = document.getElementById('followPlayer');
  if (best) {
    followSel.value = best;
  } else {
    followSel.value = 'NONE';
    els.infoBar.textContent = LAYERS.control ? controlInfo(mx / SCALE, my / SCALE) : 'Click a player on the radar for details';
  }
  applyLogFilter();
  draw();
});

// ─── Event listeners ───
els.play.addEventListener('click', () => {
  if (curT >= R.t1) curT = R.t0;
  playing = !playing;
  els.play.textContent = playing ? '\u23f8 Pause' : '\u25b6 Play';
});

els.seek.addEventListener('input', (e) => {
  playing = false;
  els.play.textContent = '\u25b6 Play';
  const frac = e.target.value / 1000;
  setTime(R.t0 + frac * (R.t1 - R.t0));
});

// Removed zoomLevel change listener
document.getElementById('followPlayer').addEventListener('change', () => { applyLogFilter(); draw(); });

els.roundSel.addEventListener('change', () => { loadRound(parseInt(els.roundSel.value)); els.roundSel.blur(); });

document.addEventListener('keydown', (e) => {
  if (e.target.matches && e.target.matches('textarea, select, input[type=text], input:not([type])')) return;   // typing a name or a note
  if (labKey(e)) { e.preventDefault(); return; }
  if (e.code === 'Space') { e.preventDefault(); els.play.click(); }
  else if (e.code === 'ArrowRight') setTime(curT + 1);
  else if (e.code === 'ArrowLeft') setTime(curT - 1);
});


// ─── Parameters panel: one tab per algorithm, built from config.PARAM_UI (nothing is written per control) ───
// Every number the Debug panel shows as a limit is one of these controls; clicking that criterion opens it.
const PARAM_UI = {{PARAM_UI_JSON}};          // [{key, constant, group, section, label, help, kind, min, max, step, unit, options, value}]
const PARAM_GROUPS = {{PARAM_GROUPS_JSON}};  // {ALGORITHM: what it detects}, in priority order
const PARAM_NAMES = Object.keys(PARAM_GROUPS);
const PARAMS_KEY = 'macrostate_params';

const paramEls = {
  tabs: document.getElementById('paramTabs'),
  groups: document.getElementById('paramGroups'),
  recomputeBtn: document.getElementById('recomputeBtn'),
  recomputeStatus: document.getElementById('recomputeStatus'),
  telemetryContent: document.getElementById('telemetryContent'),
};
const paramInputs = {};   // key -> its <input> or <select>
let activeGroup = PARAM_NAMES[0];

function _decimals(step) {
  const s = String(step);
  return s.includes('.') ? s.split('.')[1].length : 0;
}

function _controlHtml(spec) {
  const id = 'p_' + spec.key;
  const head = (inner) => `<div class="param-head"><label for="${id}">${_escHtml(spec.label)}</label>${inner}</div>`;
  let control;
  if (spec.kind === 'range') {
    control = head(`<span class="param-readout"><b class="param-val"></b><span class="param-unit">${_escHtml(spec.unit || '')}</span></span>`) +
      `<input type="range" id="${id}" min="${spec.min}" max="${spec.max}" step="${spec.step}" value="${spec.value}">`;
  } else if (spec.kind === 'checkbox') {
    control = head(`<label class="param-switch"><input type="checkbox" id="${id}"${spec.value ? ' checked' : ''}><span class="param-switch-text"></span></label>`);
  } else {
    const options = spec.options.map(o => `<option value="${_escHtml(o[0])}"${o[0] === spec.value ? ' selected' : ''}>${_escHtml(o[1])}</option>`).join('');
    control = head('') + `<select id="${id}">${options}</select>`;
  }
  const tip = `${spec.help || ''} (${spec.constant})`;
  return `<div class="param-row" data-key="${spec.key}" title="${_escHtml(tip)}">${control}` +
    `<button type="button" class="param-reset" hidden></button></div>`;
}

function _groupHtml(name) {
  const specs = PARAM_UI.filter(s => s.group === name);
  const sections = [...new Set(specs.map(s => s.section).filter(Boolean))];
  const about = `<div class="param-about">${_escHtml(PARAM_GROUPS[name])}</div>`;
  if (sections.length < 2) return about + specs.map(_controlHtml).join('');
  const tabs = sections.map((sec, i) =>
    `<button type="button" class="param-subtab${i ? '' : ' on'}" data-section="${_escHtml(sec)}">${_escHtml(sec)}</button>`).join('');
  const panes = sections.map((sec, i) =>
    `<div class="param-sec" data-section="${_escHtml(sec)}"${i ? ' hidden' : ''}>` +
    `${specs.filter(s => s.section === sec).map(_controlHtml).join('')}</div>`).join('');
  return about + `<div class="param-subtabs">${tabs}</div>` + panes;
}

// Show one rule section of an algorithm tab (the small CT / T style tabs).
function showParamSection(groupEl, section) {
  groupEl.querySelectorAll('.param-subtab').forEach(b => b.classList.toggle('on', b.dataset.section === section));
  groupEl.querySelectorAll('.param-sec').forEach(p => { p.hidden = p.dataset.section !== section; });
}

function _isDefault(spec) {
  const v = _readParam(spec);
  return spec.kind === 'range' ? Math.abs(v - spec.value) < 1e-9 : v === spec.value;
}

function _defaultText(spec) {
  if (spec.kind === 'checkbox') return spec.value ? 'on' : 'off';
  if (spec.kind === 'select') return (spec.options.find(o => o[0] === spec.value) || [0, spec.value])[1];
  return Number(spec.value).toFixed(_decimals(spec.step)) + (spec.unit ? ' ' + spec.unit : '');
}

// Readout, "changed" marker and reset button of one control; the tab badges count the changed controls.
function _showValue(spec) {
  const el = paramInputs[spec.key];
  const row = el.closest('.param-row');
  if (spec.kind === 'range') row.querySelector('.param-val').textContent = Number(el.value).toFixed(_decimals(spec.step));
  if (spec.kind === 'checkbox') row.querySelector('.param-switch-text').textContent = el.checked ? 'On' : 'Off';
  const changed = !_isDefault(spec);
  row.classList.toggle('changed', changed);
  const reset = row.querySelector('.param-reset');
  reset.hidden = !changed;
  reset.textContent = `Reset to ${_defaultText(spec)}`;
}

function _showBadges() {
  for (const name of PARAM_NAMES) {
    const n = PARAM_UI.filter(s => s.group === name && !_isDefault(s)).length;
    const badge = paramEls.tabs.querySelector(`[data-group="${name}"] .param-badge`);
    badge.textContent = n ? String(n) : '';
    badge.hidden = !n;
  }
  const all = PARAM_UI.filter(s => !_isDefault(s)).length, head = document.getElementById('paramsChanged');   // seen with the panel closed
  head.textContent = all ? String(all) : ''; head.hidden = !all;
  paramEls.groups.querySelectorAll('.param-subtab').forEach(b => {
    const specs = PARAM_UI.filter(s => s.section === b.dataset.section && s.group === b.closest('.param-group').dataset.group);
    const n = specs.filter(s => !_isDefault(s)).length;
    b.dataset.changed = n ? String(n) : '';
  });
}

function setParamGroup(name) {
  activeGroup = name;
  paramEls.tabs.querySelectorAll('.param-tab').forEach(b => b.classList.toggle('on', b.dataset.group === name));
  paramEls.groups.querySelectorAll('.param-group').forEach(g => { g.hidden = g.dataset.group !== name; });
}

// Open the control behind a Debug criterion (config constant name) and flash it.
function focusParam(constant) {
  const spec = PARAM_UI.find(s => s.constant === constant);
  if (!spec) return;
  setSideTab('params');
  setParamGroup(spec.group);
  saveParams();
  const row = paramInputs[spec.key].closest('.param-row');
  const sec = row.closest('.param-sec');
  if (sec) showParamSection(sec.closest('.param-group'), sec.dataset.section);
  row.scrollIntoView({ block: 'center', behavior: 'smooth' });
  row.classList.remove('flash');
  void row.offsetWidth;   // restart the animation
  row.classList.add('flash');
}

function buildParamPanel() {
  paramEls.tabs.innerHTML = PARAM_NAMES.map(g =>
    `<button type="button" class="param-tab" data-group="${g}" style="--c:${STATE_COLORS[g] || '#888'}">` +
    `${STATE_SHORT[g] || g}<span class="param-badge" hidden></span></button>`).join('');
  paramEls.groups.innerHTML = PARAM_NAMES.map(g => `<div class="param-group" data-group="${g}" hidden>${_groupHtml(g)}</div>`).join('');
  for (const spec of PARAM_UI) {
    const el = document.getElementById('p_' + spec.key);
    paramInputs[spec.key] = el;
    el.addEventListener(spec.kind === 'range' ? 'input' : 'change', () => { _showValue(spec); _showBadges(); saveParams(); });
    el.closest('.param-row').querySelector('.param-reset').addEventListener('click', () => {
      _writeParam(spec, spec.value); _showBadges(); saveParams();
    });
    _showValue(spec);
  }
  paramEls.groups.addEventListener('click', ev => {
    const b = ev.target.closest('.param-subtab');
    if (b) showParamSection(b.closest('.param-group'), b.dataset.section);
  });
  paramEls.tabs.addEventListener('click', ev => {
    const b = ev.target.closest('.param-tab');
    if (b) { setParamGroup(b.dataset.group); saveParams(); }
  });
  _showBadges();
}

function _readParam(spec) {
  const el = paramInputs[spec.key];
  if (spec.kind === 'checkbox') return el.checked;
  return spec.kind === 'range' ? parseFloat(el.value) : el.value;
}

// Put a saved value into its control without ever changing it: a value outside the slider (or off its
// step) widens the slider instead of being clamped or snapped, and a dropdown value that is not offered
// is added as an option, so the next Recompute sends exactly what was saved.
function _writeParam(spec, v) {
  const el = paramInputs[spec.key];
  if (spec.kind === 'checkbox') { el.checked = !!v; _showValue(spec); return; }
  if (spec.kind === 'select') {
    if (![...el.options].some(o => o.value === String(v))) el.add(new Option(`${v} (not offered)`, String(v)));
    el.value = String(v);
    _showValue(spec);
    return;
  }
  const n = Number(v);
  if (!Number.isFinite(n)) return;
  if (n > Number(el.max)) el.max = n;
  if (n < Number(el.min)) el.min = n;
  el.value = n;
  if (Number(el.value) !== n) { el.step = 'any'; el.value = n; }
  _showValue(spec);
}

function _getParams() {
  const p = {};
  for (const spec of PARAM_UI) p[spec.key] = _readParam(spec);
  return p;
}

function saveParams() {
  const p = _getParams();
  p.algoSelect = activeGroup;
  try { localStorage.setItem(PARAMS_KEY, JSON.stringify(p)); } catch (e) { /* storage unavailable */ }
}

// Saved parameters from the server win (they are what the last recompute used); else this browser's copy.
function loadParams() {
  let p = null;
  if (typeof SAVED_PARAMS !== 'undefined' && SAVED_PARAMS && Object.keys(SAVED_PARAMS).length > 0) {
    p = SAVED_PARAMS;
    try { localStorage.setItem(PARAMS_KEY, JSON.stringify(p)); } catch (e) { /* storage unavailable */ }
  } else {
    try { p = JSON.parse(localStorage.getItem(PARAMS_KEY) || 'null'); } catch (e) { p = null; }
  }
  if (p) {
    for (const spec of PARAM_UI) {
      if (p[spec.key] !== undefined && p[spec.key] !== null) _writeParam(spec, p[spec.key]);
    }
  }
  _showBadges();
  setParamGroup(p && PARAM_NAMES.includes(p.algoSelect) ? p.algoSelect : activeGroup);
}

// Names of the controls behind a Debug criterion, for its tooltip.
function paramLabels(constants) {
  return constants.map(c => (PARAM_UI.find(s => s.constant === c) || {}).label).filter(Boolean);
}

buildParamPanel();
loadParams();

// ─── Recomputation (always on the server: the Python algorithms are the only implementation) ───

// Anchor of each WAITING stretch = where it started and stays (what the Waiting algorithm measures from).
function _buildAnchors(tr) {
  const waitIdx = STATE_LIST.indexOf('WAITING');
  tr.ax = new Float32Array(tr.st.length);
  tr.ay = new Float32Array(tr.st.length);
  let inWaiting = false, anchorX = 0, anchorY = 0;
  for (let k = 0; k < tr.st.length; k++) {
    if (tr.st[k] === waitIdx) {
      if (!inWaiting) { inWaiting = true; anchorX = tr.x[k]; anchorY = tr.y[k]; }
      tr.ax[k] = anchorX;
      tr.ay[k] = anchorY;
    } else {
      inWaiting = false;
    }
  }
}

function _applyServerResponse(resp) {
  let totalLogs = [];
  for (const rd of resp.rounds) {
    const rData = DATA.rounds.find(r => r.round === rd.round);
    if (!rData) continue;
    // Update state arrays and rebuild anchors
    for (const tResp of rd.tracks) {
      const tr = rData.tracks.find(t => t.slot === tResp.slot);
      if (tr && tResp.st.length === tr.st.length) {
        tr.st = tResp.st.slice();   // plain Array (no .set); a new array also refreshes stateSince's cache
        _buildAnchors(tr);
      }
      if (tr && tResp.ms && tResp.ms.length === tr.st.length) tr.ms = tResp.ms.slice();   // plain Array: no .set
    }
    // Update logs
    rData._logs = rd.logs;
    totalLogs = totalLogs.concat(rd.logs.map(l => ({...l, round: rd.round})));
  }
  _dbgExplainCache.clear(); _dbgLastExplain = null; _dbgKey = null;   // params changed: old explanations are stale
  rebuildStateLog();
  draw();
  const elapsed = resp.elapsed !== undefined ? ` [${resp.elapsed}s]` : '';
  paramEls.recomputeStatus.textContent = `Done: ${totalLogs.length} segments${elapsed}`;
  paramEls.recomputeStatus.className = 'recompute-status ok';
}

async function recomputeStates() {
  const params = _getParams();
  paramEls.recomputeStatus.textContent = 'Computing...';
  paramEls.recomputeStatus.className = 'recompute-status';
  paramEls.recomputeBtn.disabled = true;

  try {
    const resp = await fetch('/recompute', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(params),
    });
    if (resp.ok) {
      _applyServerResponse(await resp.json());
      saveParams();
      return;
    }
    paramEls.recomputeStatus.textContent = `Recompute failed (server answered ${resp.status})`;
  } catch (e) {
    paramEls.recomputeStatus.textContent = 'Recompute needs the live server: python -m src.server.app <demo.dem>';
  } finally {
    paramEls.recomputeBtn.disabled = false;
  }
  paramEls.recomputeStatus.className = 'recompute-status bad';
}

function rebuildStateLog() {
  if (!R) return;
  els.stateLog.innerHTML = '';

  // Derive the state timeline straight from each track's per-tick state array
  // (tr.st) — exactly what the radar uses to color players. This guarantees the
  // log panel always matches the map. LURKING is treated as a first-class state.
  const HIDDEN_STATES = new Set(['NONE', 'INITIAL_SETUP']);
  const rows = [];
  for (const tr of R.tracks) {
    const n = tr.st.length;
    let prev = null;
    for (let i = 0; i < n; i++) {
      const stName = STATE_LIST[tr.st[i]] || 'NONE';
      if (stName === prev) continue;
      prev = stName;
      if (HIDDEN_STATES.has(stName)) continue;
      rows.push({ t: tr.t[i], slot: tr.slot, state: stName });
    }
    // Micro lane: same run-length transitions from tr.ms (NONE = lane idle, not logged)
    if (!tr.ms) continue;
    prev = null;
    for (let i = 0; i < n; i++) {
      const msName = MICROSTATE_LIST[tr.ms[i]] || 'NONE';
      if (msName === prev) continue;
      prev = msName;
      if (msName === 'NONE') continue;
      rows.push({ t: tr.t[i], slot: tr.slot, state: msName, micro: true });
    }
  }
  rows.sort((a, b) => a.t - b.t);

  rows.forEach(r => {
    const row = document.createElement('div');
    row.className = 'log-row interactive';
    row.dataset.t = r.t;
    row.dataset.slot = r.slot;
    const slotSide = r.slot.startsWith('CT') ? 'side-CT' : 'side-T';
    row.className += ` ${slotSide}`;
    const lane = r.micro ? ' <span style="font-size:9px;color:var(--text-dim);letter-spacing:0.05em">micro</span>' : '';
    const who = (R.tracks.find(tr => tr.slot === r.slot) || {}).name || r.slot;
    row.innerHTML = `<span class="t">${r.t.toFixed(1)}s</span> <span class="slot-tag">${_escHtml(who)}</span> ${colorizeLogMsg(r.state)}${lane}`;
    row.addEventListener('click', () => {
      document.getElementById('followPlayer').value = r.slot;
      if (typeof applyLogFilter === 'function') applyLogFilter();
      setTime(Math.max(R.t0, r.t - 3));
      playing = false;
      els.play.textContent = '\u25b6 Play';
    });
    els.stateLog.appendChild(row);
  });
  if (typeof applyLogFilter === 'function') applyLogFilter();
}

paramEls.recomputeBtn.addEventListener('click', recomputeStates);

// deep link (the scouting report's "watch in the replay"): #round=<replay round>&t=<seconds since freeze end>
function openFromHash() {
  const h = new URLSearchParams(location.hash.slice(1));
  const i = DATA.rounds.findIndex(r => String(r.round) === h.get('round'));
  if (i < 0) return false;
  els.roundSel.value = i; loadRound(i);
  if (h.has('t')) setTime(parseFloat(h.get('t')));
  return true;
}
img.onload = () => { if (!openFromHash()) loadRound(0); requestAnimationFrame(tick); };
window.addEventListener('hashchange', openFromHash);
img.src = RADAR_SRC;
</script>
</body>
</html>
"""
