"""The lookup API (designs/analyst_design.md section 2): `cv`, what the model's code reads, read-only, for one team.
Every call returns a Table (src/app/analyst/table.py), a Round, or a plain value; a call the data cannot answer
raises APIError with what is valid, so the model fixes its code. Times are seconds since freeze end (`t`); places
are the region editor's regions, their areas and groups, named as the facts name them; never pixels or game units.

    cv.team, cv.opponents, cv.maps                  the scouted team's name, its opponents, the maps
    cv.players(team="us")                           the players' names (team "us", "them" or None for both)
    cv.rounds(side=None, opponent=None, buy=None, won=None, cols=None, **where) -> Table
        the facts' rounds, filtered by equality on any rounds column (a list: any of its values); a row per round,
        `key` first, ROUND_COLS (+ `cols`: more rounds columns, or "all")
    cv.round(key) -> Round
    cv.follow(key, t, seconds=None) -> Table        what happened from t (config.CHAT_FOLLOW_SEC by default): the
                                                    round's events in order, `after` = seconds after t, and the end
    cv.t_of("1:30") -> 25.0                         a round clock (time left, before any plant) as seconds since
                                                    freeze end; Round.clock(t) the other way
    cv.table(columns, rows, keys=None, units=None, title=None) -> Table   a table of computed values
    cv.similar_rounds(...) -> Table                 situation search (src/app/analyst/similar.py), section 4
    cv.similar_teams(...) -> Table                  opponent search (src/app/analyst/profiles.py), section 5

    Round: key, match, number, map, side, opponent, won, plant, plant_t, hit_site, hit_t, buy, opp_buy, score (us,
    them), score_us, score_them, setup_t, opp_setup_t, formation, family, end_t, end_reason; get(column) any
    rounds column; clock(t); players(team=None); alive(t, team=None)
    Round.at(t, team=None) -> Table       each living player: player, team, side, region, area, group, hp, weapon,
                                          has_bomb
    Round.path(player) -> Table           his regions in order (a stay under CHAT_LOOKUP_PATH_MIN_SEC is a step
                                          across, merged away): visit, region, area, group, enter, leave, seconds
    Round.events(kind=None, team=None, player=None, t0=None, t1=None) -> Table   the facts' events of the round
    Round.grenades(team=None, kind=None) -> Table   kind, team, player, t_throw, t_land, t_end, throw_region, region,
                                          area, group (where it went off), clock (when)
    Round.control(t) -> Table             area control at t (src/data/control.py's settled labels): region, area,
                                          group, label (config.CONTROL_LABELS, CONTROL_LABEL_DOC below); APIError when
                                          the demo has none
    Round.setup(team="us") -> Table       Round.at at that team's setup moment (setup_t / opp_setup_t)

The API remembers every text it hands out and the columns it handed it out in (`issued`): a table the code returns
may hold text with a digit or a number word only where that text came from the data (a name, a clock, an event), so
the answer's checker (src/app/chat/verify.py, which protects the words results print) cannot be walked round by a
cell the code wrote ("12 rounds", "twеlve" with a Cyrillic е, "a dozen"); `check_cells` refuses the rest with the
checker's own reading (words.written), checks the code's titles and column names the same way, and lets a data
string that counts and has several words stand only in a name column or its own. similar.py and profiles.py run in
the same process, imported when first called; absent, their call returns an error table that says so."""
from __future__ import annotations

import difflib
import functools
import re
from collections import Counter
from collections.abc import Iterable
from typing import Any

import numpy as np

from src import config
from src.app.analyst.rounds import ALIVE, BOMB, TeamData
from src.app.analyst.table import Table, TableError
from src.app.chat import words
from src.clock import clock

# Round.control's `label` values, one line each, for the model (the prompt's Lookup section includes this text). The
# labels name the game's sides, not us / them: compare with Round.side (side "T": "T" is us). A test keeps the keys
# equal to config.CONTROL_LABELS.
CONTROL_LABELS_MEANING = {
    "T": "the Ts hold it: a living T stands in it, or the Ts' fire covers it",
    "CT": "the CTs hold it: a living CT stands in it, or the CTs' fire covers it",
    "T ground": "nobody holds it, but only the Ts can get there first (every way in is theirs, or they are that much "
                "closer), or the Ts held it lately and nothing took it from them; early in the round also the T "
                "half of the map nobody has reached yet",
    "CT ground": "the same for the CTs",
    "contested": "both sides hold it at once: a fight over it",
    "fire": "a molotov or incendiary burns most of it",
    "none": "nobody holds it and neither side can surely get there first",
}
CONTROL_LABEL_DOC = ("Round.control(t) labels (the game's sides, not us / them: compare with Round.side): "
                     + "; ".join(f"{k}: {v}" for k, v in CONTROL_LABELS_MEANING.items()) + ".")
ROUND_COLS = ("opponent", "side", "buy", "opp_buy", "won", "plant", "hit_site", "score_us", "score_them")
EVENT_COLS = ("t", "clock", "kind", "team", "player", "detail", "region", "area", "group", "other_player",
              "from_area")
SIMILAR_COLS = ("key", "t", "clock", "alike", "closeness", "positions", "utility", "opponent", "side", "buy",
                "opp_buy", "alive_us", "alive_them", "stood", "smokes", "first_kill", "plant", "won",
                "next")   # similar.py's
AT_COLS = ["player", "team", "side", "region", "area", "group", "hp", "weapon", "has_bomb"]
TEAMS = ("us", "them")
_CLOCK = re.compile(r"^\s*(\d{1,2}):([0-5]\d)\s*$")
_PUNCT = ".,;:!?()[]{}\"'"


def load(sources: dict) -> CV:
    """`cv` from rounds.prepare's paths (the sandbox's child, a test); the workspace root set for the searches."""
    from src.app import workspace
    if sources.get("root"):
        workspace.set_root(sources["root"])
    return CV(TeamData(sources), sources.get("team_id"))


class APIError(Exception):
    """A call the data cannot answer as made; the message says what is valid."""


def _close(word: str, options: Iterable[str]) -> str:
    opts = [str(o) for o in options]
    near = difflib.get_close_matches(str(word), opts, n=3, cutoff=0.5)
    return f" (closest: {', '.join(near)})" if near else ""


def _num(v: Any, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float, np.integer, np.floating)) or not np.isfinite(v):
        raise APIError(f"{what} is a number of seconds since freeze end")
    return float(v)


class CV:
    """The `cv` object (module doc)."""

    def __init__(self, data: TeamData, team_id: str | None = None) -> None:
        self._d, self._team_id = data, team_id
        self._issued: dict[str, set[str]] = {}     # each text handed out -> the columns it was handed out in
        self._rounds: dict[str, Round] = {}
        self.team = self._note(data.team, "team")
        opp = data.cols.get("rounds", {}).get("opponent") or []
        self.opponents = sorted({self._note(o, "opponent") for o in opp if isinstance(o, str)})
        self.maps = [self._note(m, "map") for m in data.maps]
        self._columns = {"key", *EVENT_COLS, *AT_COLS, *SIMILAR_COLS, "event", "after", "visit", "enter", "leave",
                         "seconds", "grenade", "t_throw", "t_land", "t_end", "throw_region", "label"}
        for table in data.schema.values():         # every name the facts print: players, regions, teams, weapons
            for col, meta in (table.get("columns") or {}).items():
                self._columns.add(col)
                for v in meta.get("values") or []:
                    self._note(v, col)
        for geo in data.cache["maps"].values():
            for col in ("regions", "area", "group"):
                for v in geo[col]:
                    self._note(v, "region" if col == "regions" else col)

    # ── provenance ───────────────────────────────────────────────────────────────────────────────────────────────
    def _note(self, v: Any, col: str) -> Any:
        if isinstance(v, str):
            self._issued.setdefault(v, set()).add(col)
        return v

    def _table(self, columns: list[str], rows: list[list], keys: list | None, title: str,
               units: dict | None = None) -> Table:
        for r in rows:
            for c, v in zip(columns, r):
                self._note(v, c)
        t = Table(columns, rows, keys, title, units)
        t._by_api = True         # the API's own table: its text is the data's, its title the API's
        return t

    def check_cells(self, t: Table) -> str | None:
        """Why a returned table cannot become a result (module doc), None when it can. A table the code built
        (cv.table) has its title (`check_title`), its column names (by their parts between "_") and every text cell
        checked: text the code wrote itself passes words.written (no digit, number, quantity or Roman word, nothing
        outside plain English; the data's names keep theirs) and CHAT_LOOKUP_CELL_CHARS; a string the data handed out
        passes as it is, but one that counts (words.counts) and has several words ("A-Main 1", "won 12 of 13 pistols"
        as a player's name) only in a name column (words.name_column) or the column it was handed out in. The API's
        own tables pass whole: their text is the data's."""
        if t._by_api:
            return None
        names = self._name_words()
        why = self.check_title(t.title, "the table's title", names)
        if why:
            return why
        for c in t.columns:
            bad = None if c in self._columns else words.written(c.replace("_", " "), names)
            if bad:
                return f"the column name {c!r} holds {bad!r}: name a column by what it holds, never a number"
        cap = config.CHAT_LOOKUP_CELL_CHARS
        for i, r in enumerate(t.rows):
            for c, v in zip(t.columns, r):
                if isinstance(v, str):
                    why = self._cell_refusal(v, c, names, cap)
                    if why:
                        return f"row {i}, column {c!r}: {why}"
        return None

    def check_title(self, title: str | None, what: str, names: set[str] | None = None) -> str | None:
        """Why a title the code wrote (cv.table's, or its first comment line) cannot head a result: longer than
        CHAT_LOOKUP_CELL_CHARS, or holding what words.written refuses (the page shows it above the numbers)."""
        if title is None:
            return None
        cap = config.CHAT_LOOKUP_CELL_CHARS
        if len(title) > cap:
            return f"{what} is longer than {cap} characters"
        bad = words.written(title, self._name_words() if names is None else names)
        return (f"{what} {title!r} holds {bad!r}: a title names what the table shows, never a number or a quantity "
                f"word (the numbers are its cells)") if bad else None

    def _cell_refusal(self, v: str, col: str, names: set[str], cap: int) -> str | None:
        cols = self._issued.get(v)
        if cols is not None:
            if len(v.split()) < 2 or col in cols or words.name_column(col) or not words.counts(v):
                return None
            return (f"the text {v!r} (from the data) holds a number: it may stand only in a name column "
                    f"({', '.join(config.CHAT_NAME_COLUMNS)}) or its own column ({', '.join(sorted(cols))})")
        if len(v) > cap:
            return f"text longer than {cap} characters"
        bad = words.written(v, names)
        if bad:
            return (f"the text {v!r} holds {bad!r}; text cells hold names from the data and plain words only, never "
                    f"a number or a quantity word: put numbers in their own number columns")
        return None

    def _name_words(self) -> set[str]:
        """The words of the texts the data handed out that may stand in the code's own text (words.written): none that
        counts (a word only of digits, a number word) or holds no letter."""
        out = set()
        for s in self._issued:
            for w in s.split():
                core = w.strip(_PUNCT)
                if _name_word(core):
                    out.add(core.casefold())
        return out

    # ── the team ─────────────────────────────────────────────────────────────────────────────────────────────────
    def players(self, team: str | None = "us") -> list[str]:
        _team(team)
        p = self._d.cols.get("players", {})
        names = {n for n, tm in zip(p.get("player", []), p.get("team", [])) if team is None or tm == team}
        return sorted(self._note(n, "player") for n in names if isinstance(n, str))

    def rounds(self, side: Any = None, opponent: Any = None, buy: Any = None, won: Any = None, cols: Any = None,
               **where: Any) -> Table:
        """The rounds rows matching every condition (module doc)."""
        conds = {k: v for k, v in {"side": side, "opponent": opponent, "buy": buy, "won": won, **where}.items()
                 if v is not None}
        rc = self._d.cols.get("rounds", {})
        for c, v in conds.items():
            self._check_value("rounds", c, v)
        extra = list(rc) if cols == "all" else [cols] if isinstance(cols, str) else list(cols or [])
        for c in extra:
            if c not in rc:
                raise APIError(f"cols: no rounds column {c!r}{_close(c, rc)}")
        show = [c for c in dict.fromkeys([*ROUND_COLS, *extra]) if c in rc and c != "key"]
        rows, keys = [], []
        for k in self._d.keys:
            row = self._d.round_row(k)
            if all(_match(row.get(c), v) for c, v in conds.items()):
                rows.append([k, *[row.get(c) for c in show]])
                keys.append(k)
        title = "Rounds" + (" where " + ", ".join(f"{c} {v}" for c, v in conds.items()) if conds else "")
        return self._table(["key", *show], rows, keys, title, self._units("rounds", show))

    def _check_value(self, table: str, col: str, v: Any) -> None:
        cols = self._d.cols.get(table, {})
        if col not in cols:
            raise APIError(f"no {table} column {col!r}{_close(col, cols)}; columns: {', '.join(cols)}")
        allowed = self._d.values(table, col)
        for x in v if isinstance(v, (list, tuple, set)) else [v]:
            if allowed is not None and x is not None and x not in allowed:
                raise APIError(f"{col} is never {x!r}{_close(x, allowed)}; its values: {', '.join(map(str, allowed))}")

    def _units(self, table: str, cols: Iterable[str]) -> dict:
        meta = (self._d.schema.get(table) or {}).get("columns", {})
        return {c: (meta.get(c) or {}).get("unit") for c in cols if (meta.get(c) or {}).get("unit") in ("s", "$")}

    def round(self, key: Any) -> Round:
        if not isinstance(key, str):
            raise APIError("cv.round takes a round key like \"<match>:<round>\" (a rounds row's key)")
        if key not in self._rounds:
            if key not in self._d.rows.get("rounds", {}):
                raise APIError(f"no round {key!r} in the team's rounds{_close(key, self._d.keys)}")
            self._rounds[key] = Round(self, key)
        return self._rounds[key]

    def t_of(self, clock_text: Any) -> float:
        m = _CLOCK.match(clock_text) if isinstance(clock_text, str) else None
        if not m:
            raise APIError("t_of takes a round clock as \"M:SS\" (time left, before any plant)")
        return float(config.GAME_ROUND_TIME_SEC - (int(m.group(1)) * 60 + int(m.group(2))))

    def follow(self, key: Any, t: Any, seconds: Any = None) -> Table:
        """What happened in round `key` from t: its events in order with `after` (seconds after t), and the end."""
        r = self.round(key)
        t = _num(t, "t")
        span = config.CHAT_FOLLOW_SEC if seconds is None else _num(seconds, "seconds")
        rows = [[*row[:2], round(row[1] - t, 3), *row[2:]]
                for row in r._event_rows(None, None, None, t, t + span)]
        end = r.end_t
        if end is not None and t <= end <= t + span:
            winner = None if r.won is None else ("us" if r.won else "them")
            rows.append(["round end", end, round(end - t, 3), r.clock(end), "end", winner, None, r.end_reason,
                         None, None, None, None, None])
        cols = ["event", "t", "after", *EVENT_COLS[1:]]
        return self._table(cols, rows, [key] * len(rows), f"What happened in the {span:g} s after {r.clock(t)}",
                           {"t": "s", "after": "s"})

    def table(self, columns: Any, rows: Any, keys: Any = None, units: Any = None, title: Any = None) -> Table:
        """A table of values the code computed, for the result (its first CHAT_LOOKUP_ROWS rows kept, the rest
        counted); units default to the facts' and the API's for known names."""
        try:
            cols = list(columns)
            known = {**self._known_units(), **(units or {})}
            t = Table(cols, rows, keys, title, {c: known.get(c) for c in cols if known.get(c)},
                      cap=config.CHAT_LOOKUP_ROWS)      # the rest counted: a result lists no more
        except TableError as e:
            raise APIError(str(e)) from None
        bad = [k for ks in t.keys for k in ks if k not in self._d.rows.get("rounds", {})]
        if bad:
            raise APIError(f"keys: {bad[0]!r} is no round key of the team (a rounds row's key)")
        return t

    def _known_units(self) -> dict:
        out = {"t": "s", "after": "s", "enter": "s", "leave": "s", "seconds": "s", "t_throw": "s", "t_land": "s",
               "t_end": "s"}
        for table in self._d.schema:
            out.update(self._units(table, self._d.cols.get(table, {})))
        return out

    # ── search (other modules, imported when first called) ───────────────────────────────────────────────────────
    def similar_rounds(self, board: Any = None, moment: Any = None, play: Any = None, key: Any = None,
                       t: Any = None, t0: Any = None, k: int | None = None, side: Any = None, team: str = "scouted",
                       opponents: Any = None, keys: Any = None, include_self: Any = None, buy: Any = None,
                       opp_buy: Any = None, include_pistols: bool = False, util_side: Any = None) -> Table:
        try:
            from src.app.analyst import similar
        except ImportError as e:
            return Table.failed(f"similar_rounds is not available yet ({e})")
        query = _similar_query(board, moment, play, key, t, t0)
        if isinstance(query, str):
            return Table.failed(query)
        try:
            out = similar.search(self._team_id, query, k=k, side=side, team=team, include_self=include_self,
                                 opponents=opponents, keys=keys, buy=buy, opp_buy=opp_buy,
                                 include_pistols=include_pistols, util_side=util_side)
        except (ValueError, KeyError, FileNotFoundError) as e:
            return Table.failed(f"similar_rounds: {e}")
        return self._from_rows([c for c in SIMILAR_COLS if c in (out.get("columns") or [])], out.get("rows") or [],
                               out.get("keys"), "The closest rounds to this situation", {"t": "s"})

    def similar_teams(self, team: Any = None, k: int | None = None, side: str = "T", map: Any = None) -> Table:
        try:
            from src.app.analyst import profiles
        except ImportError as e:
            return Table.failed(f"similar_teams is not available yet ({e})")
        try:
            out = profiles.similar_teams(self._team_id, target=team or "scouted", side=side, k=k, map_name=map)
        except (ValueError, KeyError, FileNotFoundError) as e:
            return Table.failed(f"similar_teams: {e}")
        rows = [{**r, "why_alike": _labels(r.get("why_alike")), "why_different": _labels(r.get("why_different"))}
                for r in out.get("rows") or []]
        cols = ["team", "kind", "distance", "closeness", "n_rounds", "thin", "why_alike", "why_different"]
        opp = self._d.cols.get("rounds", {}).get("opponent") or []
        keys = [[k for k, o in zip(self._d.cols["rounds"]["key"], opp) if o == r.get("team")] for r in rows]
        return self._from_rows(cols, rows, keys, f"Teams that play most like {out.get('target', {}).get('team')}")

    def _from_rows(self, cols: list[str], rows: list[dict], keys: Any, title: str, units: dict | None = None) -> Table:
        """A search's rows (dicts) as a Table: its scalar columns, lists of text joined."""
        def plain(v: Any) -> Any:
            if isinstance(v, (list, tuple)):
                return "; ".join(str(x) for x in v) if all(isinstance(x, str) for x in v) else None
            return None if isinstance(v, dict) else v
        cols = [c for c in cols if not any(isinstance(r.get(c), dict) for r in rows)]
        try:
            return self._table(cols, [[plain(r.get(c)) for c in cols] for r in rows], keys, title,
                               {c: u for c, u in (units or {}).items() if c in cols})
        except TableError as e:
            return Table.failed(f"the search's rows could not be read as a table ({e})")


@functools.lru_cache(maxsize=65536)
def _name_word(core: str) -> bool:
    """A word of a text the data handed out that the code's own text may hold (CV._name_words); memoised: the same
    names come back in every table."""
    return any(ch.isalpha() for ch in core) and not words.counts(core)


def _labels(items: Any) -> str | None:
    labels = [str(x.get("label") or x.get("feature")) for x in items or [] if isinstance(x, dict)]
    return "; ".join(labels) or None


def _similar_query(board: Any, moment: Any, play: Any, key: Any, t: Any, t0: Any) -> dict | str:
    given = [x for x in (board, moment, play, key) if x is not None]
    if len(given) != 1:
        return "similar_rounds takes one of board=, moment=, play= or key= (with t=)"
    extra = {n: v for n, v in (("t", t), ("t0", t0)) if v is not None}
    if board is not None:
        return {"board": board, **extra}
    if play is not None:
        return {"play": play}
    if moment is not None:
        return dict(moment) if isinstance(moment, dict) else "moment is {\"demo\", \"round\", \"t\"}"
    return {"key": key, **extra}


def _team(team: Any) -> None:
    if team is not None and team not in TEAMS:
        raise APIError("team is \"us\" (the scouted team), \"them\" or None (both)")


def _match(cell: Any, want: Any) -> bool:
    if isinstance(want, (list, tuple, set)):
        return any(_match(cell, w) for w in want)
    if isinstance(want, bool) or isinstance(cell, bool):
        return isinstance(cell, bool) and cell is want
    return cell == want


class Round:
    """One round of the team (module doc); built by cv.round."""

    def __init__(self, cv: CV, key: str) -> None:
        self._cv, self._d = cv, cv._d
        row = self._d.round_row(key)
        self._row, self._tr, self._geo = row, self._d.track(key), self._d.geo(key)
        def note(col: str) -> Any:
            return cv._note(row.get(col), col)
        self.key, self.match, self.number = cv._note(key, "key"), note("match"), row.get("round")
        self.map, self.side, self.opponent = note("map"), note("side"), note("opponent")
        self.won, self.plant, self.plant_t = row.get("won"), note("plant"), row.get("plant_t")
        self.hit_site, self.hit_t = note("hit_site"), row.get("hit_t")
        self.buy, self.opp_buy = note("buy"), note("opp_buy")
        self.score_us, self.score_them = row.get("score_us"), row.get("score_them")
        self.score = (self.score_us, self.score_them)
        self.setup_t, self.opp_setup_t = row.get("setup_t"), row.get("opp_setup_t")
        self.formation, self.family = note("formation"), note("family")
        self.end_t, self.end_reason = row.get("end_t"), note("end_reason")

    def get(self, column: Any) -> Any:
        if column not in self._row:
            raise APIError(f"no rounds column {column!r}{_close(column, self._row)}")
        return self._cv._note(self._row[column], column)

    def clock(self, t: Any) -> str:
        return self._cv._note(clock(_num(t, "t"), self.plant_t), "clock")

    def __repr__(self) -> str:
        return f"Round({self.key})"

    # ── tracks ───────────────────────────────────────────────────────────────────────────────────────────────────
    def _track(self) -> dict:
        if self._tr is None:
            raise APIError(f"round {self.key} has no tracks (its demo was not found when the data was built)")
        return self._tr

    def _i(self, t: Any) -> int:
        grid = self._track()["t"]
        return max(0, int(np.searchsorted(grid, _num(t, "t"), side="right")) - 1)

    def _place(self, idx: int) -> tuple:
        g = self._geo
        return (g["regions"][idx], g["area"][idx], g["group"][idx]) if 0 <= idx < len(g["regions"]) else \
            (None, None, None)

    def players(self, team: Any = None) -> list[str]:
        _team(team)
        return [self._cv._note(p["player"], "player") for p in self._track()["players"]
                if team is None or p["team"] == team]

    def alive(self, t: Any, team: Any = None) -> int:
        _team(team)
        tr, i = self._track(), self._i(t)
        return int(sum(1 for j, p in enumerate(tr["players"])
                       if (team is None or p["team"] == team) and tr["fl"][j, i] & ALIVE))

    def at(self, t: Any, team: Any = None) -> Table:
        _team(team)
        tr, i = self._track(), self._i(t)
        rows = []
        for j, p in enumerate(tr["players"]):
            if not tr["fl"][j, i] & ALIVE or (team is not None and p["team"] != team):
                continue
            w = int(tr["wep"][j, i])
            rows.append([p["player"], p["team"], p["side"], *self._place(int(tr["reg"][j, i])), int(tr["hp"][j, i]),
                         tr["weapons"][w] if 0 < w < len(tr["weapons"]) else None, bool(tr["fl"][j, i] & BOMB)])
        rows.sort(key=lambda r: (r[1] != "us", str(r[0])))
        return self._cv._table(AT_COLS, rows, [self.key] * len(rows), f"The players at {self.clock(t)}")

    def path(self, player: Any) -> Table:
        tr = self._track()
        names = [p["player"] for p in tr["players"]]
        if player not in names:
            raise APIError(f"no player {player!r} in round {self.key}{_close(player, names)}; players: "
                           f"{', '.join(map(str, names))}")
        j = names.index(player)
        rows, seen = [], {}
        for a, b, idx in _runs(tr["t"], tr["reg"][j], tr["fl"][j] & ALIVE > 0):
            region, area, group = self._place(idx)
            enter, leave = float(tr["t"][a]), float(tr["t"][b])
            seen[region] = seen.get(region, 0) + 1
            visit = region if seen[region] == 1 else f"{region} at {self.clock(enter)}"
            rows.append([visit, region, area, group, round(enter, 3), round(leave, 3), round(leave - enter, 3)])
        return self._cv._table(["visit", "region", "area", "group", "enter", "leave", "seconds"], rows,
                               [self.key] * len(rows), f"Where {player} went",
                               {"enter": "s", "leave": "s", "seconds": "s"})

    # ── events ───────────────────────────────────────────────────────────────────────────────────────────────────
    def _event_rows(self, kind: Any, team: Any, player: Any, t0: float | None, t1: float | None) -> list[list]:
        _team(team)
        if kind is not None:
            self._cv._check_value("events", "kind", kind)
        evs = sorted((e for e in self._d.table_rows("events", self.key) if e.get("t") is not None),
                     key=lambda e: e["t"])
        evs = [e for e in evs if (kind is None or _match(e.get("kind"), kind)) and (team is None or e["team"] == team)
               and (player is None or e.get("player") == player) and (t0 is None or e["t"] >= t0)
               and (t1 is None or e["t"] <= t1)]
        names = _event_names(evs)
        return [[n, *[e.get(c) for c in EVENT_COLS]] for n, e in zip(names, evs)]

    def events(self, kind: Any = None, team: Any = None, player: Any = None, t0: Any = None,
               t1: Any = None) -> Table:
        lo = None if t0 is None else _num(t0, "t0")
        hi = None if t1 is None else _num(t1, "t1")
        rows = self._event_rows(kind, team, player, lo, hi)
        return self._cv._table(["event", *EVENT_COLS], rows, [self.key] * len(rows), f"Events of {self.key}",
                               {"t": "s"})

    def grenades(self, team: Any = None, kind: Any = None) -> Table:
        _team(team)
        out = [g for g in self._track()["grenades"] if (team is None or g["team"] == team)
               and (kind is None or _match(g["kind"], kind))]
        names = _unique([f"{g['kind']} by {g['player'] or g['team'] or 'unknown'}" for g in out],
                        [[f" into {g['region']}", f" from {g['throw_region']}"] for g in out])
        cols = ["grenade", "kind", "team", "player", "t_throw", "t_land", "t_end", "throw_region", "region", "area",
                "group", "clock"]
        rows = [[n, *[g[c] for c in cols[1:-1]], None if g["t_land"] is None else self.clock(g["t_land"])]
                for n, g in zip(names, out)]
        return self._cv._table(cols, rows, [self.key] * len(rows), f"Grenades of {self.key}",
                               {"t_throw": "s", "t_land": "s", "t_end": "s"})

    def control(self, t: Any) -> Table:
        c = self._track().get("control")
        names = self._geo.get("control_regions")
        if c is None or not names:
            raise APIError(f"area control was not computed for round {self.key}'s demo, so it has none")
        i = max(0, int(np.searchsorted(c["t"], _num(t, "t"), side="right")) - 1)
        index = {n: j for j, n in enumerate(self._geo["regions"])}
        rows = [[n, *self._place(index.get(n, -1))[1:], config.CONTROL_LABELS[int(c["label"][i, r])]]
                for r, n in enumerate(names)]
        return self._cv._table(["region", "area", "group", "label"], rows, [self.key] * len(rows),
                               f"Area control at {self.clock(t)}")

    def setup(self, team: Any = "us") -> Table:
        _team(team)
        t = self.setup_t if team in ("us", None) else self.opp_setup_t
        if t is None:
            raise APIError(f"round {self.key} has no setup moment for {team or 'us'}")
        out = self.at(t, team)
        return self._cv._table(out.columns, out.rows, out.keys, f"Where {team or 'us'} stood at the setup, "
                                                                f"{self.clock(t)}")


def _runs(t: np.ndarray, reg: np.ndarray, alive: np.ndarray) -> list[tuple[int, int, int]]:
    """(first sample, last sample, region) of each stay while alive; a stay shorter than CHAT_LOOKUP_PATH_MIN_SEC
    (a step across a region's corner) is dropped and its neighbours joined when they are one region."""
    runs: list[list[int]] = []
    for i in np.nonzero(alive)[0]:
        r = int(reg[i])
        if runs and runs[-1][2] == r and runs[-1][1] == i - 1:
            runs[-1][1] = int(i)
        else:
            runs.append([int(i), int(i), r])
    keep = [x for k, x in enumerate(runs)
            if k == len(runs) - 1 or t[x[1]] - t[x[0]] >= config.CHAT_LOOKUP_PATH_MIN_SEC]
    out: list[list[int]] = []
    for x in keep:
        if out and out[-1][2] == x[2]:
            out[-1][1] = x[1]
        else:
            out.append(list(x))
    return [tuple(x) for x in out]


def _event_names(evs: list[dict]) -> list[str]:
    base = [f"{e.get('detail') if e.get('kind') == 'grenade' and e.get('detail') else e.get('kind')} by "
            f"{e.get('player') or e.get('team') or 'unknown'}" for e in evs]
    extras = [[f" on {e['other_player']}" if e.get("other_player") else "",
               f" in {e['region']}" if e.get("region") else "", f" at {e.get('clock')}"] for e in evs]
    return _unique(base, extras)


def _unique(base: list[str], extras: list[list[str]]) -> list[str]:
    """Each name once: names used twice gain their next extra (" on X", " in Y", " at 1:23") while they clash; a
    name still repeated after them gains " again" per repeat."""
    names = list(base)
    for step in range(max((len(x) for x in extras), default=0)):
        count = Counter(names)
        names = [n + extras[i][step] if count[n] > 1 and step < len(extras[i]) else n for i, n in enumerate(names)]
    seen: Counter = Counter()
    for i, n in enumerate(names):
        seen[n] += 1
        names[i] = n + " again" * (seen[n] - 1)
    return names
