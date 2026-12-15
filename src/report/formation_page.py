"""The page of formation matching (designs/formation_design.md, section 7): one self-contained HTML file that opens
offline, in the Coravela theme, beside play matching's page (same player, same look).

A slider ("How alike") sets lambda, how far a round may lie from its type's medoid (the combined distance); the page
shows the types ("setups"; the medoid is the "example round", src/report/glossary.py) at it biggest first
(formation_types.py: k-medoids with a novelty threshold), or, on the analyst's build only (`analyst`), the average-
linkage clusters cut at the same lambda for comparison and the distance columns. Each type: the medoid's setup formation drawn as counts on
the map's areas, in words, its core above chance (k of n), the rounds chance alone would put that close, the round
endings and buys, its badge against the field; its members from the medoid out with their setup, sequence and
combined distances, a round with players dead before its setup flagged ("1 died": they count at their role's spot,
at PLAYMATCH_SETUP_DEAD_WEIGHT; the type's name says so too). Play puts a member beside the medoid (play matching's player,
src/report/playmatch_player.js, on the round tracks), synced at the hit by default: each pane from its own setup moment
less PLAYMATCH_SYNC_LEAD_SEC, so both reach their setup moments at the same instant (marked on the seek bar), or from
freeze end on the toggle; Setup shows each pane at its own setup moment, paused; Play all opens the overlay
(overlay.py): every round of the type on one radar, both sides, the whole round.
"""
from __future__ import annotations

import json
from html import escape
from pathlib import Path

from src import config, theme
from src.replay.builder import RADAR_PX, icon_map, radar_data_uri
from src.layer3_reads.indicators.result import team
from src.layer3_reads.playmatch.formation_result import dead_before, dead_suffix
from src.report import playmatch_tracks
from src.report.ct_cards import CARDS_CSS, CARDS_JS
from src.report.glossary import other_teams_line, verdict_rule, words_js
from src.report.overlay import MOMENT, OVERLAY_CSS, area_labels, overlay_js, sheet
from src.report.regions_layer import REGIONS_JS, blob as regions_blob
from src.report.playmatch_page import PAGE_CSS, PLAYER_JS, SYNC_JS, duo, help_pop, round_labels
from src.viewer.page import renderer

HERE = Path(__file__).parent
FORMATION_JS = HERE / "formation_page.js"
FORMATION_CSS = HERE / "formation_page.css"
PLAYERS_JS = HERE / "formation_players.js"        # the Players view (src/layer3_reads/players/setups.py)
PLAYERS_CSS = HERE / "formation_players.css"


def render(result: dict, analyst: bool = False) -> str:
    """The page for one side's result (formation_<side>.json, with its tracks); `analyst`: the average-linkage tab,
    the distance columns and the CT page's setup-moment reading under the cards (a coach's page has none)."""
    side, plays = result["side"], result["plays"]
    fr = result.get("field_rounds") or {}
    labels = round_labels([p["key"] for p in plays] + list(fr))
    lead = float(config.PLAYMATCH_PAGE_LEAD_SEC)
    sync = float(result["config"].get("PLAYMATCH_SYNC_LEAD_SEC", config.PLAYMATCH_SYNC_LEAD_SEC))
    areas = area_labels(result["map"], result["areas"])
    row = lambda p: {"label": labels[p["key"]], "key": p["key"], "buy": p["buy"], "rp": p.get("round_plant"),
                     "won": p.get("won"), "pt": p.get("plant_t"), "setup": p["setup"], "sw": p["setup_words"],
                     "st": p["setup_t"], "rule": p["rule"], "et": p["end_t"], "seq": p["seq_words"],
                     "n": p.get("setup_n", config.TEAM_SIZE), "died": p.get("setup_died", 0),
                     "sp": p["setup_words"].removesuffix(dead_suffix(p.get("setup_died", 0), result["side"]))}
    data = {"side": side, "dead_before": dead_before(side), "areas": areas, "rpx": RADAR_PX, "plays": [row(p) for p in plays],
            "fr": {k: row(p) for k, p in fr.items()}, "field_keys": result.get("field_keys", []),
            "lambdas": result["lambdas"], "lambda0": result["lambda"], "types": result["types"],
            "linkage": result["linkage"], "dist": result["dist"], "chance": result.get("chance") or {},
            "w": weights(result), "lead": lead, "sync": sync, "size": config.TEAM_SIZE,
            "round_time": config.GAME_ROUND_TIME_SEC, "plant_tol": 1.0 / config.TACTICS_SAMPLE_HZ,
            "analyst": analyst, "team": _team(result), "moment": MOMENT[side]}
    data |= players_data(result)
    if result.get("cards"):
        data["cards"] = result["cards"]       # the player cards open the Players view, its tab first (ct_cards.js)
    tracks = result.get("tracks") or {}
    first = _first_pair(result)
    seed = f'<ol hidden><li data-pair="{escape(json.dumps(first))}"></li></ol>' if first else ""
    player = (f"Play: a round beside the setup's example round. Sync when set: each pane from {sync:g} s before the "
              f"moment {MOMENT[side]} in its own round, so both get there at the same instant (the mark on the seek "
              f"bar); from round start: both from the start of the round. Setup: each pane at the moment {MOMENT[side]}, "
              f"paused (Play goes on from there). Play all: every round of the setup on one radar.")
    rule = verdict_rule(_team(result))
    body = (f'{_top(result, help_pop(f"<p>{escape(lede(result))}</p><p>{escape(rule)}</p><p>{escape(player)}</p>"))}<section class="main">'
            f'<aside class="left">{_bar()}{synced_player(lead, MOMENT[side]) if tracks and first else ""}{seed}<p id="fm-note" '
            f'class="hint" role="status"></p>{_areas_note(result)}</aside><div class="right"><div class="seg" role="tablist">'
            f'{_tabs(data)}</div><ol id="types" class="groups"></ol></div></section>{sheet(MOMENT[side]) if tracks else ""}')
    panes = labels | {k: f"{labels[k]} (field)" for k in fr}
    script = (f'<script type="application/json" id="fm-data">{_json(data)}</script>\n'
              f'<script type="application/json" id="brief-tracks">'
              f'{playmatch_tracks.payload(tracks, panes, icon_map(config.UTIL_ICON_FILE))}</script>\n'
              f'{regions_blob(result["map"]) if tracks else ""}\n'
              f'<script>\n{words_js(_team(result), side)}\n{renderer()}\n{PLAYER_JS.read_text(encoding="utf-8")}\n{SYNC_JS.read_text(encoding="utf-8")}\n'
              f'{REGIONS_JS.read_text(encoding="utf-8")}\n{overlay_js()}\n{PLAYERS_JS.read_text(encoding="utf-8")}\n'
              f'{CARDS_JS.read_text(encoding="utf-8")}\n'
              f'{FORMATION_JS.read_text(encoding="utf-8")}</script>')
    title = escape(f"{_team(result)} setups: {side} on {result.get('map', '')}")
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>'
            f'<style>\n{theme.css()}\n{PAGE_CSS.read_text(encoding="utf-8")}\n{FORMATION_CSS.read_text(encoding="utf-8")}'
            f'\n{OVERLAY_CSS.read_text(encoding="utf-8")}\n{PLAYERS_CSS.read_text(encoding="utf-8")}'
            f'\n{CARDS_CSS.read_text(encoding="utf-8")}'
            f'</style></head><body class="fm-{escape(side)}"><svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>'
            f'<image id="radar" href="{radar_data_uri(result["map"])}" x="0" y="0" width="{RADAR_PX}" '
            f'height="{RADAR_PX}"/></defs></svg>{body}\n{script}\n</body></html>\n')


def players_data(result: dict) -> dict:
    """The Players view's data (the result's "players", src/report/formation.py): each player's record and each type's
    players at the page's lambda; nothing when the result has none."""
    pl = result.get("players") or {}
    if not pl.get("players"):
        return {}
    return {"players": pl["players"], "roles": pl["roles"], "roles_lambda": pl["lambda"],
            "forward_sec": config.PLAYER_SETUP_FORWARD_SEC, "setup_min": config.SETUP_MIN_ROUNDS}


def _team(result: dict) -> str:
    """The result's team name (--name), else the short name from the demos' names (the indicators' rule), else "this
    team"."""
    name = result.get("team") or team([Path(d).stem for d in result.get("demos", [])])
    return "this team" if name == "they" else name


def _tabs(data: dict) -> str:
    """Setups, (analyst: Average linkage), Players; with the player cards the Players view comes first and opens."""
    cards = bool(data.get("cards"))
    on = lambda first: ' class="on"' if first else ""
    types = (f'<button type="button"{on(not cards)} data-view="types">Setups <span class="num" id="n-types"></span></button>'
             + (f'<button type="button" data-view="linkage">Average linkage <span class="num" id="n-linkage"></span>'
                f'</button>' if data.get("analyst") else ""))
    players = _players_button(data, on(cards))
    return players + types if cards else types + players


def _players_button(data: dict, on: str = "") -> str:
    n = len(data["cards"]["cards"]) if data.get("cards") else len(data.get("players") or [])
    words = ("Each CT: where he holds, by lineup, buy and match, his pushes against the other teams"
             if data.get("side") == "CT" else "Each T: where he stands before his duel or the hit, his routes and roles")
    title = (words if data.get("cards") else
             "Each player by steamid: his usual spot, how consistent he is, his rounds off it")
    return (f'<button type="button"{on} data-view="players" title="{title}">Players <span class="num">{n}</span>'
            f'</button>' if n else "")


def weights(result: dict) -> list[float]:
    """The run's (setup, sequence, route) weights (a result from before the routes: its two, route 0)."""
    cfg = result["config"]
    return cfg.get("weights") or [cfg.get("FORMATION_W_SETUP"), cfg.get("FORMATION_W_SEQ"), 0.0]


def synced_player(lead: float, moment: str) -> str:
    """Play matching's player with two panes (a member beside the medoid) and the sync toggle (sync_player.js);
    `moment`: what the synced clock's 0 is ("they are set")."""
    return (duo(fit=True, lead=lead).replace('class="duo', f'data-zero="the moment {escape(moment)}" class="duo', 1) +
            f'<div class="seg sync" role="group" aria-label="How the panes start"><button type="button" class="on" '
            f'data-sync="hit">Sync when set</button><button type="button" data-sync="start">From round start</button>'
            '</div>')


def lede(result: dict) -> str:
    """The page's reading guide in a coach's words (the method's terms stay in designs/formation_design.md)."""
    cfg = result["config"]
    n, side = len(result["plays"]), result["side"]
    when = (f"{cfg['FORMATION_SETUP_LEAD_SEC']:g} s before the first of them goes onto the site" if side == "T" else
            "when the last CT holds his spot")
    return (f"{n} rounds read by where the team stands: how many living players are in each of the map's "
            f"{len(result['areas'])} areas, whoever they are and whichever way they came. A setup is read the moment "
            f"they are set ({when}), together with the places they held on the way and each player's route. A player "
            f"who died before that still counts, at the spot his role held, at a lower weight; the round says so "
            f"(\"3 Ramp, 2 Cave{dead_suffix(1, side)}\"). Two rounds are alike when their players would not have to move "
            f"far to swap. A setup is one example round and every round alike enough to it (the How alike slider: "
            f"stricter to the left). Under each setup: how many of its rounds chance alone would put this close (five "
            f"of the team's players taken from five different rounds: habits without a call); a setup no bigger than "
            f"that is not a pattern. Then the verdict against the other teams.")


def _first_pair(result: dict) -> list[dict] | None:
    """The pair the player opens with: the default lambda's first type, its medoid and nearest member."""
    k = min(range(len(result["lambdas"])), key=lambda i: abs(result["lambdas"][i] - result["lambda"]))
    types = result["types"][k] or next((t for t in result["types"] if t), [])
    if not types:
        return None
    (m, _), (x, _) = types[0]["members"][:2]
    return [{"key": result["plays"][m]["key"], "start": 0}, {"key": result["plays"][x]["key"], "start": 0}]


def _top(result: dict, extra: str = "") -> str:
    side, team = result["side"], _team(result)
    matches = len({k.rsplit(":", 1)[0] for k in [p["key"] for p in result["plays"]]})
    others = other_teams_line(team, len(result["plays"]), len(result.get("field_keys") or []), matches)
    return (f'<header class="top"><span class="brand-logo">{theme.logo_svg()}</span><span class="what">{escape(team)} '
            f'setups</span><span class="side side-{escape(side)}">{escape(side)}</span><span class="dim">'
            f'{escape(result.get("map", ""))}</span><span class="faint facts">{escape(others)}</span>{extra}'
            f'<p id="fm-verdict" class="fm-verdict"></p></header>')


def _bar() -> str:
    return ('<div class="cutbar"><label for="lam" class="label">How alike</label><span class="faint">stricter</span>'
            '<input id="lam" type="range" min="0" step="1" value="0" aria-label="How alike the rounds of a setup must be: '
            'stricter to the left, looser to the right"><span class="faint">looser</span><span id="lam-value" '
            'class="num val" hidden></span><span id="lam-summary" class="dim"></span></div>')


def _areas_note(result: dict) -> str:
    rows = "".join(f'<tr><td>{escape(a["name"])}</td><td class="faint">{escape(", ".join(a["regions"]))}</td></tr>'
                   for a in result["areas"])
    return (f'<details class="chance-table"><summary class="faint">The {len(result["areas"])} areas</summary>'
            f'<table class="ctab"><tbody>{rows}</tbody></table></details>')


def _json(data) -> str:
    return json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
