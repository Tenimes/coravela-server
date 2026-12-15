"""The coach-facing words of a query result (src/app/chat/query.py): its `title` ("T rounds by plant site", "Win rate
on T, with and without a lurk", "Smokes per T round"), its `notes` (plain sentences about how far the numbers go:
"Only 4 rounds: the range is wide."), and its test's `label` ("Chance of a gap this size between the groups by luck:
p = 0.038"). The model reads `describe`, `warnings` and the test's `note` instead; the page shows only these.

Built from the normalised query alone, with a small vocabulary of the facts' columns (a column without an entry reads
as its name with spaces). No word here may break the pages' glossary (src/report/glossary.py: no "null", no
statistician's name). Imports nothing from the engine."""
from __future__ import annotations

from typing import Any

from src import config

ROUND_PREFIX = "round."

# a column as a noun (group_by "by ...", a value's "Median ...", a left-out round's "with no ...")
LABELS = {
    "plant": "plant site", "hit_site": "site hit", "prev_plant": "previous plant site",
    "prev_hit_site": "previous site hit", "prev_buy": "previous buy", "prev_family": "previous plan",
    "family": "plan", "formation": "setup type", "us_setup": "their setup", "opp_setup": "opponents' setup",
    "first_kill_team": "who got the first kill", "first_death_team": "who died first",
    "first_kill_player": "first kill player", "first_death_player": "first player killed",
    "first_death_area": "area of the first death", "first_death_area_us": "where they lost their first player",
    "first_death_area_them": "where the opponents lost their first player", "opening_area": "area of the opening duel",
    "opener": "took the opening duel", "end_reason": "how the round ended", "half_round": "round of the half",
    "round": "round number", "score_diff": "score difference", "man_adv": "player advantage", "nth": "order",
    "detail": "weapon or grenade", "group": "part of the map", "primary": "main gun", "secondary": "pistol",
    "money": "money left", "opp_money": "opponents' money left", "equipment": "equipment value",
    "opp_equipment": "opponents' equipment value", "spent": "money spent", "t": "time", "t_end": "end time",
    "time_left": "time left", "t_from_hit": "time from the hit", "plant_t": "plant time", "hit_t": "hit time",
    "setup_t": "setup time", "end_t": "round end time", "death_t": "death time", "opp_hit_t": "opponents' hit time",
    "kills_us": "kills", "kills_them": "deaths", "survivors": "players alive at the end",
    "opp_survivors": "opponents alive at the end", "enemies_flashed": "enemies flashed", "tempo": "pace",
    "opp_tempo": "opponents' pace", "plan_change": "plan change", "opp_plan_change": "opponents' plan change",
    "other_player": "other player", "other_area": "other player's area", "other_region": "other player's region",
    "other_group": "other player's part of the map", "from_area": "starting area",
}
# a true / false cell as render.py prints it in prose: (true, false); any other column is "yes" / "no"
BOOL_WORDS = {"won": ("won", "lost"), "prev_won": ("won", "lost"), "clutch_won": ("won", "lost"),
              "post_pistol_won": ("won", "lost")}
# the words before "rounds" in this order: "lost overtime T pistol fast eco rounds"
_PRE_ORDER = ("won", "match_point", "ot", "side", "pistol", "tempo", "fast", "buy")
EVENT_NOUNS = {"kill": ("kill", "kills"), "other_death": ("death", "deaths"), "grenade": ("grenade", "grenades"),
               "plant": ("plant", "plants"), "defuse": ("defuse", "defuses"), "push": ("push", "pushes"),
               "rotate": ("rotation", "rotations"), "rush": ("rush", "rushes"), "lurk": ("lurk", "lurks"),
               "contact": ("fight", "fights"), "sighting": ("sighting", "sightings")}
GRENADES = {"smoke": ("smoke", "smokes"), "flash": ("flash", "flashes"), "molotov": ("molotov", "molotovs"),
            "he": ("HE grenade", "HE grenades"), "decoy": ("decoy", "decoys")}
STATS = {"mean": "Average", "median": "Median", "min": "Lowest", "max": "Highest", "sum": "Total", "quantiles": ""}
TIME_STATS = {"min": "Earliest", "max": "Latest"}
OPS = {"!=": "is not", "<": "is under", "<=": "is at most", ">": "is over", ">=": "is at least"}
# a flag name opening with one of these reads "<name> or not" ("after a win or not"), any other "with and without"
_PREPS = frozenset({"after", "before", "vs", "against", "on", "in", "at", "when", "during", "from", "by", "while",
                    "under", "over", "past", "through", "behind", "within"})
_DETERMINERS = frozenset({"a", "an", "the", "any", "some", "their", "his", "our", "two", "three", "four", "five",
                          "both", "every", "each", "several", "many", "more", "fewer", "less"})


# ---------------------------------------------------------------- small words


def _plain(v: Any) -> str:
    """A value as a coach reads it: yes / no, an underscore as a space ("T_spawn" is "T spawn")."""
    if v is None:
        return "none"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).replace("_", " ")


def yes_no(col: str, v: bool) -> str:
    """A true / false cell as a word that reads in prose: a list's "{r4|<key>|won}" prints "won" or "lost", never
    "true"."""
    yes, no = BOOL_WORDS.get(col, ("yes", "no"))
    return yes if v else no


def _values(v: Any, join: str = "or") -> str:
    vals = v if isinstance(v, list) else [v]
    words = [_plain(x) for x in vals]
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} {join} {words[-1]}"


def _a(word: str) -> str:
    """The article before `word`; a letter or an acronym ("B", "AWP", "MP9") by the sound of its first letter's name."""
    w = word.strip()
    if w[:2].isupper() or (len(w) == 1 and w.isupper()):
        return "an" if w[:1] in "AEFHILMNORSX" else "a"
    return "an" if w[:1].lower() in "aeio" else "a"


def label(col: str) -> str:
    """A column as a noun: "plant site", "opponents' money left", else its name with spaces."""
    c = col[len(ROUND_PREFIX):] if col.startswith(ROUND_PREFIX) else col
    if c in LABELS:
        return LABELS[c]
    if c.startswith("opp_"):
        return "opponents' " + c[4:].replace("_", " ")
    return c.replace("_", " ")


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _ordinal(n: Any) -> str:
    if not isinstance(n, int) or isinstance(n, bool):
        return _plain(n)
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _generic(c: dict) -> str:
    """Any condition in words: "where streak is at least 3", "with no plant site"."""
    name, op = label(c["col"]), c["op"]
    if op == "is_null":
        return f"with no {name}"
    if op == "not_null":
        return f"with a {name}"
    if op == "contains":
        return f"where {name} include {_plain(c['value'])}"
    if op in ("in", "=="):
        return f"where {name} is {_values(c['value'])}"
    if op == "not_in":
        return f"where {name} is not {_values(c['value'])}"
    return f"where {name} {OPS[op]} {_plain(c['value'])}"


# ---------------------------------------------------------------- the rounds


def _is(c: dict, v: Any) -> bool:
    return c["op"] == "==" and c.get("value") == v


def _round_cond(c: dict) -> tuple[str | None, str | None]:
    """A condition on the round as (word before "rounds", words after): side T -> ("T", None), plant B -> (None,
    "with a B plant"). Anything without a word of its own reads as _generic."""
    col, op, v = c["col"].removeprefix(ROUND_PREFIX), c["op"], c.get("value")
    one = op == "==" or (op == "in" and isinstance(v, list))
    if col in ("side", "buy") and one:
        return _values(v), None
    if col in ("pistol", "ot", "match_point", "won", "fast") and op == "==" and isinstance(v, bool):
        words = {"pistol": ("pistol", "non-pistol"), "ot": ("overtime", "regulation"),
                 "match_point": ("match point", "non-match-point"), "won": ("won", "lost"), "fast": ("fast", "not fast")}
        return words[col][0 if v else 1], None
    if col == "prev_won" and op == "==" and isinstance(v, bool):
        return None, "after a win" if v else "after a loss"
    if col == "plant":
        if op in ("!=", "not_in"):
            return None, f"with a plant other than {_values(v)}"
        if op == "is_null":
            return None, "without a plant"
        if op == "not_null":
            return None, "with a plant"
        if one:
            return None, f"with {_a(_values(v))} {_values(v)} plant"
    if col == "hit_site" and one:
        return None, f"hitting {_values(v)}"
    if col == "opponent" and one:
        return None, f"vs {_values(v)}"
    if col == "opp_buy" and one:
        return None, f"against {_a(_values(v))} {_values(v)} buy"
    if col == "prev_buy" and one:
        return None, f"after {_a(_values(v))} {_values(v)} round"
    if col == "event" and one:
        return None, f"at {_values(v)}"
    if col == "first_kill_team" and one and v in ("us", "them"):
        return None, "winning the opening duel" if v == "us" else "losing the opening duel"
    if col == "tempo" and one and v != "no hit":
        return _values(v), None
    if col == "family" and one:
        return None, f"with the {_values(v)} plan"
    return None, _generic({**c, "col": col})


def _round_parts(conds: list[dict]) -> tuple[list[str], list[str]]:
    pre, post = [], []
    order = {c: i for i, c in enumerate(_PRE_ORDER)}
    for c in sorted(conds, key=lambda c: order.get(c["col"].removeprefix(ROUND_PREFIX), len(order))):
        a, b = _round_cond(c)
        pre += [a] if a else []
        post += [b] if b else []
    return pre, post


def _rounds_np(pre: list[str], post: list[str], singular: bool = False) -> str:
    """"T eco rounds with a B plant"; "rounds" alone without a condition."""
    noun = "round" if singular else "rounds"
    return " ".join([*pre, noun, *post])


def _scope(pre: list[str], post: list[str]) -> str:
    """Where a rate or a value is taken: "on T" for a side alone, "in eco rounds vs MOUZ", "" for all rounds."""
    if not pre and not post:
        return ""
    if not post and len(pre) == 1 and pre[0] in ("T", "CT"):
        return f"on {pre[0]}"
    return "in " + _rounds_np(pre, post)


# ---------------------------------------------------------------- the rows of players and events


def _row_cond(table: str, c: dict, pre: list[str], post: list[str]) -> tuple[str, str] | None:
    """One row condition into `pre` / `post`; a kind or grenade returns the noun (singular, plural) it names."""
    col, op, v = c["col"], c["op"], c.get("value")
    one = op == "==" or (op == "in" and isinstance(v, list) and len(v) == 1)
    v1 = v[0] if isinstance(v, list) and len(v) == 1 else v
    if col == "kind" and one and v1 in EVENT_NOUNS:
        return EVENT_NOUNS[v1]
    if col == "detail" and one and v1 in GRENADES:
        return GRENADES[v1]
    if col == "team" and one:
        pre += ["opponent"] if v1 == "them" else []
    elif col in ("first", "opening", "headshot", "traded") and op == "==" and isinstance(v, bool):
        pre += [col if v else f"non-{col}"]
    elif col == "nth" and one:
        pre += [_ordinal(v1)]
    elif col in ("side", "detail", "role") and one:
        pre += [_plain(v1)]
    elif col == "player" and one:
        post += [f"by {_plain(v1)}" if table == "events" else f"of {_plain(v1)}"]
    elif col in ("region", "area", "group") and one:
        post += [f"in {_plain(v1)}"]
    elif col in ("primary", "secondary") and one:
        post += [f"with {_a(_plain(v1))} {_plain(v1)}"]
    elif col == "after_plant" and op == "==" and isinstance(v, bool):
        post += ["after the plant" if v else "before the plant"]
    elif col == "before_hit" and op == "==" and isinstance(v, bool):
        post += ["before the hit" if v else "after the hit"]
    elif col == "died" and op == "==" and isinstance(v, bool):
        post += ["who died" if v else "who survived"]
    else:
        post += [_generic(c)]
    return None


def _rows_np(table: str, conds: list[dict], singular: bool = False, count: int | None = None) -> str:
    """The rows a players / events filter keeps: "opponent AWP kills in Mid", "smokes", "players with an AWP"."""
    pre: list[str] = []
    post: list[str] = []
    noun = ("player", "players") if table == "players" else ("event", "events")
    for c in conds:
        got = _row_cond(table, c, pre, post)
        if got and (noun[0] in ("event", "player", "grenade") or got in GRENADES.values()):
            noun = got
    many = f"{count}+ " if count and count > 1 else ""
    word = noun[0] if singular and not many else noun[1]
    return " ".join([*pre, f"{many}{word}", *post])


def _sub(s: dict) -> str:
    """An exists entry as what the round has: "a lurk", "3+ smokes", "an AWP kill by the same player"."""
    lo, hi = s.get("min", 1), s.get("max")
    if s["table"] == "rounds":
        pre, post = _round_parts(s["where"])
        return " ".join([*pre, *post]) or "a round"
    phrase = _rows_np(s["table"], s["where"], singular=lo == 1 and hi is None, count=lo)
    if hi is not None:
        phrase = f"{lo} to {hi} {_rows_np(s['table'], s['where'])}" if lo != hi else \
            f"exactly {lo} {_rows_np(s['table'], s['where'], singular=lo == 1)}"
    elif lo == 1:
        phrase = f"{_a(phrase)} {phrase}"
    return phrase + (f" (same {', '.join(s['same'])})" if s.get("same") else "")


# ---------------------------------------------------------------- groups and the title


def flag_words(name: str, other: str | None = None) -> str:
    """An exists flag as its two rows read: "with and without a lurk", "after a win or not", or its two names when
    the other row has its own ("Mid player died first or someone else died first")."""
    if other:
        return f"{name} or {other}"
    words = name.split()
    first = words[0].lower() if words else ""
    if first in _PREPS:
        return f"{name} or not"
    bare = first in _DETERMINERS or name.endswith("s") or name[:1].isupper()
    return f"with and without {name if bare else f'{_a(name)} {name}'}"


def _groups(q: dict, head: str) -> str:
    """", by plant site", ", with and without a lurk"; a short head takes its "by" without a comma ("T rounds by
    plant site")."""
    cols = [label(g) for g in q["group_by"] if isinstance(g, str)]
    flags = [flag_words(g["name"], g.get("else")) for g in q["group_by"] if isinstance(g, dict)]
    by = f"{',' if len(head.split()) > 3 else ''} by {' and '.join(cols)}" if cols else ""
    return by + "".join(f", {f}" for f in flags)


def _outcome(m: dict, table: str) -> str:
    """A rate's head: "Win rate", "B plant rate", else "Rate of <rounds with the outcome>"."""
    when, has, lacks = m.get("when", []), m.get("when_exists", []), m.get("when_not_exists", [])
    if len(when) == 1 and not has and not lacks:
        c = when[0]
        col = c["col"].removeprefix(ROUND_PREFIX)
        if col == "won" and c["op"] == "==" and isinstance(c.get("value"), bool):
            return "Win rate" if c["value"] else "Loss rate"
        if col == "clutch_won" and _is(c, True):
            return "Clutch win rate"
        if col == "plant" and c["op"] == "not_null":
            return "Plant rate"
        if col in ("plant", "hit_site") and c["op"] == "==":
            return f"{_plain(c['value'])} {'plant' if col == 'plant' else 'hit'} rate"
    parts = []
    if when:
        if table == "rounds" or all(c["col"].startswith(ROUND_PREFIX) for c in when):
            pre, post = _round_parts(when)
            parts.append(_rounds_np(pre, post))
        else:
            parts.append(f"rounds with {_sub({'table': table, 'where': when})}")
    parts += [f"rounds with {_sub(s)}" for s in has] + [f"rounds without {_sub(s)}" for s in lacks]
    return "Rate of " + " and ".join(parts)


def _tail(col: str, unit: str | None) -> str:
    """A time column's unit in words: "(seconds after freeze end)"."""
    c = col.removeprefix(ROUND_PREFIX)
    if unit != "s":
        return ""
    if c == "time_left":
        return " (seconds left)"
    if c == "t_from_hit":
        return " (seconds from the hit)"
    return " (seconds after freeze end)" if c in ("t", "t_end") or c.endswith("_t") else " (seconds)"


def _value_head(m: dict, unit: str | None) -> str:
    fn, col = m["fn"], m["col"]
    word = TIME_STATS.get(fn, STATS[fn]) if unit == "s" else STATS[fn]
    return f"{word} {label(col)}".strip()


def _head(q: dict, unit: str | None, rconds: list[dict], rows: list[dict]) -> tuple[str, str]:
    """The title before its groups, and the unit's words after them."""
    t, m = q["table"], q["measure"]
    fn = m["fn"]
    pre, post = _round_parts(rconds)
    post = post + [f"with {_sub(s)}" for s in q["exists"]] + [f"without {_sub(s)}" for s in q["not_exists"]]
    scope = _scope(pre, post)
    if fn == "rate":
        if t == "rounds" or not rows:
            return " ".join(x for x in (_outcome(m, t), scope) if x), ""
        return f"{_outcome(m, t)} in {_rounds_np(pre, post)} with {_sub({'table': t, 'where': rows})}", ""
    if fn in STATS:
        head = _value_head(m, unit)
        of = "" if t == "rounds" else (f" per {_rows_np(t, rows, singular=True)}" if t == "players"
                                        else f" of {_rows_np(t, rows)}")
        return f"{head}{of}{' ' + scope if scope else ''}", _tail(m["col"], unit)
    if t == "rounds" or fn in ("list", "rounds", "share"):
        return _rounds_np(pre, post) + ("" if t == "rounds" else f" with {_sub({'table': t, 'where': rows})}"), ""
    if fn == "per_round":
        stat = {"mean": "Average ", "median": "Median "}.get(m["stat"], "")
        if m["stat"] == "max":
            return f"Most {_rows_np(t, rows)} in {_a(_rounds_np(pre, post, True))} {_rounds_np(pre, post, True)}", ""
        return f"{stat}{_rows_np(t, rows)} per {_rounds_np(pre, post, singular=True)}", ""
    return f"{_rows_np(t, rows)}{' ' + scope if scope else ''}", ""


def title(q: dict, unit: str | None = None) -> str:
    """The result's heading for a coach, from its normalised query; `unit` is the measured column's ("s", "$")."""
    t = q["table"]
    conds = q["where"] + q.get("where_round", [])
    rconds = conds if t == "rounds" else [c for c in conds if c["col"].startswith(ROUND_PREFIX)]
    rows = [] if t == "rounds" else [c for c in conds if not c["col"].startswith(ROUND_PREFIX)]
    m = q.get("measure") or {"fn": "list"}
    head, tail = _head({**q, "measure": m, "group_by": q.get("group_by", [])}, unit, rconds, rows)
    return _cap(head + _groups({"group_by": q.get("group_by", [])}, head) + tail)


# ---------------------------------------------------------------- notes and the test's label


def row_name(shown: tuple) -> str:
    """A row as the card names it: its values joined by " · ", none for an empty value."""
    return " · ".join(_plain(v) for v in shown) if shown else "all rounds"


def few_rounds(total: int) -> str:
    if total == 0:
        return "No rounds match."
    return f"Only {total} round{'' if total == 1 else 's'}: the range is wide."


def few_rows(rows: list[tuple[tuple, int]]) -> list[str]:
    """The rows resting on fewer than config.CHAT_FEW_ROUNDS rounds (`rows`: each row's values and rounds), the rows
    with none apart."""
    few = [f"{row_name(shown)} ({n})" for shown, n in rows if n]
    empty = [row_name(shown) for shown, n in rows if not n]
    out = [f"Under {config.CHAT_FEW_ROUNDS} rounds behind {', '.join(few)}: "
           f"{'their ranges are' if len(few) > 1 else 'its range is'} wide."] if few else []
    return out + ([f"No values to count for {', '.join(empty)}."] if empty else [])


def left_out(n: int, col: str) -> str:
    return f"{n} round{'' if n == 1 else 's'} with no {label(col)} {'is' if n == 1 else 'are'} not counted here."


def not_listed(listed: int, total: int, what: str = "rows") -> str:
    return f"Showing {listed} of {total} {what}."


def p_text(p: float) -> str:
    """p as the answer prints it (src/app/chat/render.py _p): "p = 0.038", "p < 0.001"."""
    d = config.CHAT_ROUND_DIGITS
    if round(p, d) == 0:
        return f"p < {10 ** -d:.{d}f}"
    s = f"{p:.{d}f}".rstrip("0").rstrip(".")
    return f"p = {s}"


def test_label(p: float, groups: int) -> str:
    """The test as a coach reads it: what it asks, and its p."""
    what = "a gap this size between the groups" if groups <= 2 else "gaps this size between the groups"
    return f"Chance of {what} by luck: {p_text(p)}"
