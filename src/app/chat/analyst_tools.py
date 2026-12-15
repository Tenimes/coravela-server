"""The Ask chat's analyst tools (designs/analyst_design.md sections 4-6): the engine finds and computes, the model
picks the tool and tells the coach what came back. Each tool's output is one or more results of the query engine's
shape (src/app/analyst/table.py `to_result`), so render.py prints references to their cells and verify.py checks the
answer as for any query.

    similar_rounds  situation search (src/app/analyst/similar.py): the turn's board, the turn's replay moment or
                    interval, a play by name, or a round key and t -> the closest real rounds, one per round, each at
                    its matched moment with what happened next; the `alike` column puts its closeness in words
                    (config.CHAT_SIMILAR_ALIKE)
    similar_teams   opponent search (src/app/analyst/profiles.py): the teams in the data playing most like a target,
                    with the features that make them alike and different
    lookup          the model's own Python against `cv` (src/app/analyst/api.py) in the sandbox
                    (src/app/analyst/sandbox.py): its tables, `describe` the code itself

    TOOLS                                   the three tool definitions (the loop adds them to the query engine's)
    Context(team_id, root, moment, board)   what a turn holds that a tool reads (`moment`: moment.load's output)
    run(name, args, ctx, first_id) -> [result, ...] | {"ok": false, "error"}
    replay(facts, res) -> the shared replay's open() options for a similar_rounds result (its rounds, each opened at
                          its matched moment; `ranked`: their closeness and what happened next, for the page)

Every result carries `tool` (its tool's name) and `page_cols` (the columns the page shows up front; the model reads
them all). A tool that cannot run as asked answers the error the model can act on (the search's own message: the
closest region, play or team names), as a refused query does; the sandbox's refusals and exceptions come back with
their line."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src import config
from src.app.chat import findings

SIDES = ("T", "CT")
_OTHER_SIDE = {"T": "CT", "CT": "T"}
SCOPES = ("scouted", "field", "own")
MATCH = ("board", "moment", "play", "round")
# at most CHAT_LOOKUP_COLS (16): `smokes` took hit_site's place, whose hit `next` already says ("hit B 16 s later")
# and `plant` mostly too; what the asking side smoked is not said anywhere else
SIMILAR_COLS = ("key", "t", "clock", "alike", "closeness", "positions", "opponent", "buy", "opp_buy", "alive_us",
                "alive_them", "stood", "smokes", "plant", "won", "next")
SIMILAR_PAGE = ("key", "clock", "alike", "opponent", "next")
TEAM_COLS = ("team", "closeness", "why_alike", "why_different", "n_rounds", "thin", "kind", "distance")
TEAM_PAGE = ("team", "closeness", "why_alike", "why_different", "n_rounds")
MATCH_WORD = "the match"
_PLAY = re.compile(r"^\s*(?:([A-Za-z0-9_]+)\s+)?(T|CT)\s*#\s*(\d+)\s*$", re.IGNORECASE)

TOOLS = [
    {"name": "similar_rounds",
     "description": ("Find the team's real rounds that looked most like a situation, closest first, one per round, "
                     "each at its matched moment with what happened next (first death, hit, plant) and the result. "
                     "Use it FIRST "
                     "for 'what happens / what do they do when ...', 'is this like ...', a drawn board, a replay "
                     "moment or interval. Only like with like: the same phase (before / after the plant), the same "
                     "buy (a moment's own; a board or play: full buys, the opponent's too), no pistol or post-pistol "
                     "round unless asked; the warnings say when a closer round was left out for the opponent's buy. "
                     "Rows are ordered by alike first, then closeness. "
                     "Columns: key (the round), t, clock (the matched moment), alike (in words: very close, close, "
                     "loosely alike, not alike; from positions and how the match ranks among all their moments), "
                     "closeness (everything: 1 the same, 0.37 one player of five on the other site), positions "
                     "(where they stood only: high positions beside lower closeness = same spots, other grenades, "
                     "men or clock), opponent, buy, opp_buy, alive_us, alive_them (at the match), stood, smokes (the "
                     "asking side's smokes around the match, by area; null none), plant, won, next (who died first and "
                     "where, the hit, the plant, times as seconds after the match)."),
     "input_schema": {"type": "object", "properties": {
         "match": {"type": "string", "enum": list(MATCH),
                   "description": ("board: the board the coach sent with this question (or `board`, one you write); "
                                   "moment: this question's replay moment or interval; play: one of the team's "
                                   "plays by name (`play`); round: a round key and a moment of it (`key`, `t`)")},
         "board": {"type": "object", "description": "match board only: a board spec of your own (as in show)"},
         "step": {"type": "integer", "description": "match board: the board's step to compare, from 1 (default 1)"},
         "clock": {"type": "string", "description": ("match board: the round clock it shows, \"1:20\"; without it "
                                                     "every moment of a round is a candidate")},
         "play": {"type": "string", "description": "match play: \"<side>#<n>\" as the system prompt lists the plays"},
         "key": {"type": "string", "description": "match round: the round key"},
         "t": {"type": "number", "description": "match round: seconds since freeze end"},
         "k": {"type": "integer", "description": f"rounds to return (default {config.CHAT_SIMILAR_K})"},
         "side": {"type": "string", "enum": list(SIDES), "description": "the searched team's side (default: the "
                                                                        "side the situation shows)"},
         "team": {"type": "string", "enum": list(SCOPES),
                  "description": ("scouted: the team's own rounds (default); field: their opponents' rounds in the "
                                  "same demos (how others played it against them); own: the coach's own team's")},
         "opponents": {"type": "array", "items": {"type": "string"},
                       "description": "keep only the rounds against these teams"},
         "buy": {"type": "array", "items": {"type": "string", "enum": ["pistol", "eco", "half", "force", "full", "any"]},
                 "description": ("the searched team's buy instead of the default (any: every buy); pistol and "
                                 "post-pistol rounds are then kept")},
         "opp_buy": {"type": "array", "items": {"type": "string",
                                                "enum": ["pistol", "eco", "half", "force", "full", "any"]},
                     "description": ("their opponent's buy instead of the default (a board or play: full; a moment: "
                                     "any); any: every buy, the rest of the default kept")},
         "include_pistols": {"type": "boolean", "description": "keep pistol and post-pistol rounds"},
         "util_side": {"type": "string", "enum": [*SIDES, "both"],
                       "description": "whose grenades count (default: the asking side's)"}},
         "required": ["match"]}},
    {"name": "similar_teams",
     "description": ("The teams in the data whose style on one side is closest to a target team, with why_alike and "
                     "why_different (the features, in words), closeness (1 the same profile), n_rounds and thin (a "
                     "profile read off few rounds). Use it for 'who plays like ...', 'teams like us', then "
                     "similar_rounds or lookup restricted to those opponents."),
     "input_schema": {"type": "object", "properties": {
         "target": {"type": "string", "description": ("scouted (the team scouted, default), an opponent's name, or "
                                                      "own (the coach's own team)")},
         "side": {"type": "string", "enum": list(SIDES)},
         "k": {"type": "integer", "description": f"teams to return (default {config.CHAT_SIMILAR_TEAMS_K})"},
         "include_scouted": {"type": "boolean",
                             "description": ("keep the scouted team itself among the matches (default: only when "
                                             "the target is own)")}},
         "required": ["side"]}},
    {"name": "lookup",
     "description": ("Run a short Python program against `cv`, the read-only lookup API over the team's rounds "
                     "(system prompt, Lookup). It must end with `result = cv.table(columns, rows, keys)` (or a list "
                     "of tables); each table becomes a result with the next ids. A refused or failing program comes "
                     "back as an error naming its line: fix the code and run it again."),
     "input_schema": {"type": "object", "properties": {
         "code": {"type": "string", "description": "the program; its first comment line is the result's title"}},
         "required": ["code"]}},
]
NAMES = frozenset(t["name"] for t in TOOLS)


class ToolError(ValueError):
    """The tool cannot run as asked; the message is the model's fix."""


@dataclass
class Context:
    """What a turn holds that the tools read: the team, the workspace, the turn's replay moment (moment.load's output)
    and the coach's board (its spec)."""
    team_id: str | None
    root: Path | str | None
    moment: dict | None = None
    board: dict | None = None


def run(name: str, args: dict, ctx: Context, first_id: int) -> list[dict] | dict:
    """The tool's results with ids r<first_id>, r<first_id + 1>, ...; {"ok": false, "error"} when it cannot run, with
    "ran": true when a lookup's program ran and then failed."""
    if not ctx.team_id:
        return {"ok": False, "error": f"{name} needs a team of the workspace; use query and rounds"}
    try:
        if name == "lookup":
            return _lookup(args, ctx, first_id)
        if name == "similar_rounds":
            return [_similar_rounds(args, ctx, f"r{first_id}")]
        if name == "similar_teams":
            return [_similar_teams(args, ctx, f"r{first_id}")]
    except ToolError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": False, "error": f"unknown tool {name!r}"}


# ── lookup ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _lookup(args: dict, ctx: Context, first_id: int) -> list[dict] | dict:
    from src.app.analyst import sandbox
    code = args.get("code")
    if not isinstance(code, str) or not code.strip():
        raise ToolError("lookup takes `code`: a Python program ending with result = cv.table(...)")
    ids = [f"r{first_id + i}" for i in range(config.CHAT_LOOKUP_TABLES)]
    out = sandbox.run(code, ctx.team_id, str(ctx.root), ids=ids)
    if isinstance(out, dict):
        return out
    for res in out:
        if res.get("ok"):
            why = _percent_units(res)
            if why:
                return {"ok": False, "error": why, "ran": True}
            res |= {"tool": "lookup", "page_cols": None}
    return out


_PERCENT_COL = re.compile(r"(?:^|_)(?:share|rate|pct)$")


def _percent_units(res: dict) -> str | None:
    """Mark a lookup's columns of fractions (share, rate, pct, *_share, *_rate, *_pct) with the unit "%", so the
    answer and the page print them as every percent prints (render.percent); why not, when one holds a value outside
    0..1 (a percent computed in the code, or a count named as a share)."""
    from src.app.chat import render
    cols, units = res.get("columns") or [], res.setdefault("units", {})
    for j, c in enumerate(cols):
        if not _PERCENT_COL.search(c) or units.get(c):
            continue
        odd = next((r[j] for r in res.get("rows") or [] if r[j] is not None
                    and (isinstance(r[j], bool) or not isinstance(r[j], (int, float)) or not 0 <= r[j] <= 1)), None)
        if odd is not None:
            return (f"{res.get('id')}: column {c!r} is named as a share, which prints as a percent of a fraction "
                    f"0..1, but holds {odd!r}: put the fraction in it (count / total), or name the column for what "
                    f"it is (per_round, mean, count)")
        units[c] = render.PERCENT
    return None


# ── similar_rounds ───────────────────────────────────────────────────────────────────────────────────────────────
def _similar_query(args: dict, ctx: Context) -> dict:
    """similar.search's query from the tool's input and the turn (similar_query.py's forms)."""
    match = args.get("match")
    if match == "board":
        board = args.get("board") if args.get("board") is not None else ctx.board
        if board is None:
            raise ToolError("no board came with this question: write one in `board` (positions are region names), "
                            "or match another way")
        q: dict[str, Any] = {"board": board}
        step = args.get("step")
        if step is not None:
            if isinstance(step, bool) or not isinstance(step, int) or step < 1:
                raise ToolError("step is the board's step, from 1")
            q["step"] = step - 1
        if args.get("clock") is not None:
            q["clock"] = args["clock"]
        # a play's pieces stand on the turn's moment rows ("r1|<player>"): the search reads them from that moment
        if args.get("board") is None and ctx.moment and ctx.moment.get("key"):
            q["moment"] = _moment_spec(ctx.moment)
        return q
    if match == "moment":
        if not ctx.moment or not ctx.moment.get("key"):
            raise ToolError("no replay moment or interval came with this question: match the board, a play or a "
                            "round (key and t)")
        return {"key": ctx.moment["key"], "t": ctx.moment["t"],
                **({"t0": ctx.moment["t0"]} if ctx.moment.get("t0") is not None else {})}
    if match == "play":
        if not isinstance(args.get("play"), str) or not args["play"].strip():
            raise ToolError("match play takes `play`: \"<side>#<n>\" as the system prompt lists the plays")
        ref = _PLAY.match(args["play"])
        if ref is None:
            return {"play": args["play"]}
        return {"play": {"side": ref.group(2).upper(), "n": int(ref.group(3))},
                **({"map": ref.group(1).lower()} if ref.group(1) else {})}
    if match == "round":
        if not isinstance(args.get("key"), str) or args.get("t") is None:
            raise ToolError("match round takes `key` (a round key) and `t` (seconds since freeze end)")
        return {"key": args["key"], "t": args["t"]}
    raise ToolError(f"match is one of {list(MATCH)}")


def _moment_spec(m: dict) -> dict:
    stem, _, n = str(m["key"]).rpartition(":")
    return {"demo": stem, "round": int(n), "t": m["t"]}


def _similar_rounds(args: dict, ctx: Context, rid: str) -> dict:
    from src.app.analyst import similar
    from src.app.analyst.table import Table, TableError
    q = _similar_query(args, ctx)
    k = args.get("k", config.CHAT_SIMILAR_K)
    team = args.get("team") or "scouted"
    opponents = args.get("opponents")
    if opponents is not None and (not isinstance(opponents, list) or not all(isinstance(o, str) for o in opponents)):
        raise ToolError("opponents is a list of team names")
    buy, opp_buy = (_any(args.get(c)) for c in ("buy", "opp_buy"))
    try:
        out = similar.search(ctx.team_id, q, k=k, side=args.get("side"), team=team, opponents=opponents, buy=buy,
                             opp_buy=opp_buy, include_pistols=args.get("include_pistols", False),
                             util_side=args.get("util_side"))
    except (ValueError, KeyError, FileNotFoundError) as e:
        raise ToolError(f"similar_rounds: {str(e).strip(chr(39))}") from e
    rows = out.get("rows") or []
    cols = [c for c in SIMILAR_COLS if c in (out.get("columns") or [])]
    data = [[_plain(r.get(c)) for c in cols] for r in rows]
    try:
        table = Table(cols, data, out.get("keys"), "The closest rounds to this situation", {"t": "s"})
    except TableError as e:
        raise ToolError(f"similar_rounds: its rows could not be read ({e})") from e
    ex = out.get("explain") or {}
    closer = ex.get("left_out_closer")
    warns, notes = _closer_words(closer)
    searched = ex.get("searched_by_opponent") or {}
    who = "team" if team == "field" else "opponent"      # the field's rows: the opponents' own rounds
    dom = findings.dominant({o: sum(1 for r in rows if r.get(who) == o) for o in {r.get(who) for r in rows}},
                    len(rows), "rows", searched.get, sum(searched.values()))
    res = table.to_result(rid, _similar_words(ex), warnings=warns + ([dom] if dom else []), notes=notes)
    if not res.get("ok"):
        return res
    res |= {"tool": "similar_rounds", "page_cols": [c for c in SIMILAR_PAGE if c in cols],
            "labels": {r["key"]: r.get("label") for r in rows if r.get("label")},
            "scope_team": similar.own_team(ctx.team_id) if team == "own" else None}
    if closer:
        res["left_out_closer"] = closer
    if not rows:
        res["notes"].insert(0, "No round of theirs could be compared with it" + _left_words(ex) + ".")
    return res


def _any(v: Any) -> Any:
    """A buy argument: a list holding "any" is "any"."""
    return "any" if isinstance(v, list) and "any" in v else v


def _closer_words(closer: dict | None) -> tuple[list[str], list[str]]:
    """The warning (the model's: rerun) and the coach's note when rounds left out for the opponent's buy would
    rank above the top row (similar.py `left_out_closer`, also on the result as `left_out_closer`)."""
    if not closer:
        return [], []
    classes = " / ".join(closer.get("opp_buy") or []) or "other"
    best = closer.get("best") or {}
    warn = (f"closer rounds against {classes} buys left out: rerun with opp_buy any. The closest of them: "
            f"{best.get('key')} vs {best.get('opponent')} ({best.get('opp_buy')} buy), {best.get('alike')}, closeness "
            f"{best.get('closeness')}; {closer.get('rounds')} such round(s) would rank above the first row "
            f"(left_out_closer).")
    return [warn], [f"Closer rounds were left out because the opponent was on a {classes} buy."]


def _plain(v: Any) -> Any:
    if isinstance(v, (list, tuple)):
        return "; ".join(str(x) for x in v) if all(isinstance(x, str) for x in v) else None
    return None if isinstance(v, dict) else v


def _similar_words(ex: dict) -> str:
    """What was matched, in a line (the search's own explain)."""
    q = ex.get("query") or {}
    stood = "; ".join(f"{s} {w}" for s, w in (q.get("stood") or {}).items())
    util = ", ".join(f"{u.get('kind')} {u.get('area')}" for u in q.get("utility") or [] if isinstance(u, dict))
    parts = [str(q.get("label") or q.get("kind") or "the situation"), stood and f"stood: {stood}",
             util and f"grenades: {util}", q.get("clock") and f"at {q['clock']}"]
    where = {"scouted": "their own rounds", "field": "their opponents' rounds", "own": "your team's rounds"}
    eco = ex.get("economy") or {}
    buys = [f"{who} on {' / '.join(eco[c])}" for c, who in (("buy", "the searched team"), ("opp_buy", "the opponent"))
            if eco.get(c)]
    like = [q.get("phase") or "", "; ".join(buys), "" if eco.get("pistols") else "no pistol or post-pistol round"]
    return (f"Matched {', '.join(p for p in parts if p)} against {where.get(ex.get('scope'), 'the rounds')} on "
            f"{ex.get('searched_side') or 'either side'} ({ex.get('rounds_searched')} searched"
            f"{_left_words(ex)}), only {', '.join(p for p in like if p)}: where the players stood (NavMesh), the "
            f"grenades of {' and '.join(q.get('utility_sides') or []) or 'neither side'}, the clock and the men alive; "
            f"closeness 1 is the same situation, positions the same for where they stood only.")


def _left_words(ex: dict) -> str:
    """The rounds the like-for-like rules left out, in words ("" when none)."""
    left = ex.get("left_out") or {}
    why = {"buy": "on another buy of their own", "opp_buy": "with the opponent on another buy",
           "pistol": "pistol or post-pistol", "phase": "with no moment in the same phase"}
    said = [f"{left[c]} {w}" for c, w in why.items() if left.get(c)]
    return f"; left out: {', '.join(said)}" if said else ""


# ── similar_teams ────────────────────────────────────────────────────────────────────────────────────────────────
def _similar_teams(args: dict, ctx: Context, rid: str) -> dict:
    from src.app.analyst import profiles, similar_next
    from src.app.analyst.table import Table, TableError
    side = args.get("side")
    if side not in SIDES:
        raise ToolError("side is T or CT")
    k = args.get("k", config.CHAT_SIMILAR_TEAMS_K)
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ToolError("k is a positive number of teams")
    target = args.get("target") or "scouted"
    include_scouted = args.get("include_scouted")
    if include_scouted is not None and not isinstance(include_scouted, bool):
        raise ToolError("include_scouted is true or false")
    try:
        out = profiles.similar_teams(ctx.team_id, target=str(target), side=side, k=k,
                                     include_scouted=include_scouted)
    except (ValueError, KeyError, FileNotFoundError) as e:
        raise ToolError(f"similar_teams: {str(e).strip(chr(39))}") from e
    # an opponent's profile on `side` is read off its rounds on that side: the scouted team's rounds against it on
    # the other side (its CT profile is the scouted team's T rounds against it)
    facts, _ = similar_next.facts(ctx.team_id)
    by_opp: dict[str, list[str]] = {}
    if facts is not None and facts.has("rounds", "opponent"):
        for key, opp, s in zip(facts.column("rounds", "key").raw, facts.column("rounds", "opponent").raw,
                               facts.column("rounds", "side").raw):
            if s == _OTHER_SIDE[side]:
                by_opp.setdefault(str(opp), []).append(str(key))
    rows = out.get("rows") or []
    data = [[_why(r.get(c)) if c.startswith("why_") else r.get(c) for c in TEAM_COLS] for r in rows]
    keys = [by_opp.get(r.get("team"), []) if r.get("kind") == "opponent" else [] for r in rows]
    tgt = out.get("target") or {}
    try:
        table = Table(list(TEAM_COLS), data, keys, f"Teams that play most like {tgt.get('team')} on {side}")
    except TableError as e:
        raise ToolError(f"similar_teams: its rows could not be read ({e})") from e
    against = tgt.get("team") if tgt.get("kind") == "scouted" else "the scouted team"
    describe = (f"Each team's {side} profile (setups, pace, utility, aggression, opening duels, economy) against "
                f"{tgt.get('team')}'s, every feature standardised across the {out.get('teams_in_data')} teams in the "
                f"data; why_alike: where both are unusual the same way, why_different: the largest gaps, each with "
                f"both teams' values. An opponent's profile is how it played against {against}; its rounds are "
                f"{against}'s {_OTHER_SIDE[side]} rounds against it.")
    by_team = {r.get("team"): len(ks) for r, ks in zip(rows, keys)}
    dom = findings.dominant(by_team, sum(by_team.values()), "round keys")
    res = table.to_result(rid, describe, warnings=list(out.get("notes") or []) + ([dom] if dom else []))
    if res.get("ok"):
        res |= {"tool": "similar_teams", "page_cols": list(TEAM_PAGE)}
    return res


def _why(items: Any) -> str | None:
    """The features as the page and the answer print them, each with both teams' values ("B-heavy setups: MOUZ 34%,
    Legacy 33%")."""
    words = [str(x.get("text") or x.get("label") or x.get("feature")) for x in items or [] if isinstance(x, dict)]
    return "; ".join(words) or None


def _won_word(v: Any) -> str | None:
    """The round's result for the page's list: the word the answer prints (query_words.yes_no)."""
    from src.app.chat import query_words
    return query_words.yes_no("won", v) if isinstance(v, bool) else None


# ── the page: a similar_rounds result on the inline map ──────────────────────────────────────────────────────────
def replay(facts: Any, res: dict) -> dict:
    """The replay's open() options for a similar_rounds result: its rounds closest first, each opened at its matched
    moment (marked "the match" on the seek bar), named with its closeness in words; `ranked` the page's list
    beside the map (each round's clock, closeness and what happened next). ValueError when it has no round."""
    cols = res.get("columns") or []
    at = {c: cols.index(c) for c in cols}
    rounds, ranked = [], []
    for row in res.get("rows") or []:
        key = str(row[at["key"]])
        info = (facts.index.get(key) if facts is not None else None) or {}
        stem, _, n = key.rpartition(":")
        t = float(row[at["t"]]) if row[at["t"]] is not None else 0.0
        label = info.get("label") or (res.get("labels") or {}).get(key) or key
        word = row[at["alike"]] if "alike" in at else None
        rounds.append({"demo": info.get("match", stem), "round": int(info.get("round", n)),
                       "label": f"{label} · {word}" if word else label, "t0": t,
                       "marks": [{"t": t, "label": MATCH_WORD}]})
        ranked.append({"key": key, "label": label, "clock": row[at["clock"]] if "clock" in at else None,
                       "alike": word, "closeness": row[at["closeness"]] if "closeness" in at else None,
                       "next": row[at["next"]] if "next" in at else None,
                       "won": _won_word(row[at["won"]]) if "won" in at else None})
    if not rounds:
        raise ValueError(f"{res.get('id')} found no round: nothing to open in the replay; say so in words")
    out = {"title": res.get("title") or "", "mode": "round", "moment": MATCH_WORD, "rounds": rounds}
    if res.get("scope_team"):
        out["team"] = res["scope_team"]
    return {"replay": out, "ranked": ranked}
