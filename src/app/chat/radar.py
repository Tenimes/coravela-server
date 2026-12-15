"""The Ask chat's `radar` show (designs/chat_design.md section 5b): a result's rounds in the app's own replay
(src/app/static/components/replay.js), at the moments the result counted. The model asks for it in `answer.show`
as {"result": "r3", "as": "radar"}; the loop attaches the replay's open() options (src/app/chat/llm.py) and the page
mounts the replay inline (components/chat_board.js, as a board's). Nothing here draws or counts: each round is one
the result counted, opened at its first counted event, which the replay marks on its seek bar and points at with its
own highlight (src/report/highlights.py's items: a kill's line, a grenade's ring, else its player ringed).

The replay opens in its round mode, one round at a time, the players named and armed as the replay shows them; the
rounds are its list (its bar's strip, Up / Down). Its View menu has the overlay of them all, synced at the event
(grenades drawn when the events are grenades). The overlay is not the default: inline in a chat, a hundred rounds of
dots with their checklist was a page of noise.

Two sources: a query result on the events table (its rows re-selected with the query engine's own filter and
groups, so the rounds are exactly what it counted), or a replay moment's result (src/app/chat/moment.py: its round at
its second, an interval's from its start with the interval shaded). Also the events' spots for the board (`AT`,
`group_rows`, `_spot`: src/app/chat/board.py). Imports nothing from the engine."""
from __future__ import annotations

from collections import Counter

import numpy as np

from src import config
from src.app.chat import query

AT = {"place": "px", "other": "opx"}       # the facts' spots beside the events table (the board's positions)
WORDS = {"he": "HE", "kill": "kill", "plant": "plant", "defuse": "defuse"}


class NoRadar(ValueError):
    """The result cannot be shown in the replay; the message is the model's fix."""


def replay(facts: query.Facts, res: dict) -> dict:
    """The replay's open() options for one successful result: {title, mode, rounds: [{demo, round, label, t0, marks,
    highlights}], moment, and for its overlay sync, utils}. Raises NoRadar with a reason the model can act on."""
    if isinstance(res.get("points"), dict):
        return _moment(facts, res)
    q = res.get("query") or {}
    if res.get("measure") == "list" or q.get("table") != "events":
        raise NoRadar(f"{res.get('id')} is not a query on the events table: the replay opens the events a result "
                      f"counted (grenades, kills, the plant...) at their moment; run one on events, or show it as a "
                      f"table")
    col = {c: facts.column("events", c).raw for c in ("t", "kind", "detail", "player", "other_player", "map")}
    codes = facts.key_codes["events"]
    first: dict[str, int] = {}          # a round's key -> its earliest counted event, the rows' order kept
    for rows in group_rows(facts, res).values():
        for i in rows:
            k = facts.keys[int(codes[i])]
            if k not in first or _t(col["t"][i]) < _t(col["t"][first[k]]):
                first[k] = i
    by_map = Counter(str(col["map"][i]) for i in first.values())
    if not by_map:
        raise NoRadar(f"{res.get('id')} counted no event: nothing to open in the replay")
    on_map = by_map.most_common(1)[0][0]
    events = [i for i in first.values() if str(col["map"][i]) == on_map]
    kinds = {str(col["kind"][i]) for i in events}
    details = {str(col["detail"][i]) for i in events}
    word = _word(kinds, details)
    rounds = [_round(facts, facts.keys[int(codes[i])], _t(col["t"][i]), word, _item(col, i, word)) for i in events]
    return {"title": res.get("title") or "", "mode": "round", "rounds": rounds, "moment": f"the {word}",
            "sync": "hit", "utils": kinds == {"grenade"}}


def _moment(facts: query.Facts, res: dict) -> dict:
    """A replay moment's result: its round at its second (every point of a moment is the same key and t). An
    interval's (the points' `span`): its round from the interval's start, the interval shaded on the seek bar."""
    pts = res["points"].get("points") or []
    if not pts:
        raise NoRadar(f"{res.get('id')} has nobody on the map at this moment: show it as a table")
    key, t = str(pts[0][3]), _t(pts[0][4])
    span = res["points"].get("span")
    if span:
        row = _round(facts, key, _t(span[0]), "interval", None)
        # the reviewer starts its lead before a row's `op`: an interval plays from its own start
        row |= {"op": _t(span[0]) + config.INDICATOR_REVIEW_LEAD_SEC, "span": [_t(span[0]), _t(span[1])],
                "spanLabel": "the interval", "marks": []}
        return {"title": res.get("title") or "", "mode": "round", "moment": "the interval", "rounds": [row]}
    return {"title": res.get("title") or "", "mode": "round", "moment": "the moment",
            "rounds": [_round(facts, key, t, "moment", None)]}


def _round(facts: query.Facts, key: str, t: float, word: str, item: dict | None) -> dict:
    info = facts.index.get(key) or {}
    stem, n = key.rsplit(":", 1)
    return {"demo": info.get("match", stem), "round": int(info.get("round", n)),
            **({"label": info["label"]} if info.get("label") else {}),
            "t0": t, "marks": [{"t": t, "label": f"the {word}"}], **({"highlights": [item]} if item else {})}


def _item(col: dict, i: int, word: str) -> dict | None:
    """The replay's own highlight of one event (src/report/highlights.py's items), None without a player."""
    t, kind, who, other = _t(col["t"][i]), str(col["kind"][i]), col["player"][i], col["other_player"][i]
    if not isinstance(who, str) or not who:
        return None
    if kind == "kill" and isinstance(other, str) and other:
        return {"k": "kill", "t": t, "label": word, "by": [who], "to": [other]}
    if kind == "grenade":
        return {"k": "nade", "t": t, "label": word, "by": [who], "nade": str(col["detail"][i]), "land": t}
    return {"k": "who", "t": t, "label": word, "to": [who]}


def _t(v: object) -> float:
    return round(float(v), 2) if v is not None and np.isfinite(float(v)) else 0.0


def _word(kinds: set[str], details: set[str]) -> str:
    """What every round is synced at, in words: "the smoke", "the kill", "the grenade", "the moment"."""
    if kinds == {"grenade"}:
        return WORDS.get(next(iter(details)), next(iter(details))) if len(details) == 1 else "grenade"
    return WORDS.get(next(iter(kinds)), "moment") if len(kinds) == 1 else "moment"


def group_rows(facts: query.Facts, res: dict) -> dict[str, list[int]]:
    """The events-table rows a query result counted, per row label, in the result's row order (re-selected with the
    query engine's own filter and groups). Also the board's positions (src/app/chat/board.py)."""
    q = res.get("query") or {}
    mask = query._select(facts, q)
    groups = query._groups(facts, q, mask)
    query._show_values(groups)
    found = {query._label(g.shown): g.rows.tolist() for g in groups}
    return {lab: found[lab] for lab in _ordered(list(found), res)}


def _ordered(labels: list[str], res: dict) -> list[str]:
    """The groups in the result's row order (the legend reads as its table), the ones past its limit after."""
    shown = [lab for lab in (res.get("rounds") or {}) if lab in labels]
    return shown + [lab for lab in labels if lab not in shown]


def _spot(v: object) -> list[float] | None:
    if not isinstance(v, (list, tuple)) or len(v) < 2:
        return None
    x, y = v[0], v[1]
    if not all(isinstance(c, (int, float)) and not isinstance(c, bool) and np.isfinite(c) for c in (x, y)):
        return None
    return [round(float(x), 1), round(float(y), 1)]
