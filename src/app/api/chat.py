"""The Ask chat (designs/chat_design.md section 4): a coach's question about a team, answered from its facts.

    POST /api/teams/<id>/chat          body {"messages": [{"role": "user"|"assistant", "content": "..."}]} (the
                                       history as plain text, newest last, the last the coach's question): the
                                       loop's response (src/app/chat/llm.py) with the rounds index of the rounds
                                       its results name; `answer` = {text (every number printed from a result
                                       cell), raw (the model's text with its references), spans (each printed
                                       number's result, row, column, printed `text` and offsets in text), show,
                                       offsets: "utf16"}; span offsets and `unverified[].at` count UTF-16 code
                                       units (the page's String indices); `warnings` lists the show entries
                                       dropped (they do not touch `verified`). The body may add `moment`:
                                       {demo, round, t}, a replay moment the question is about
                                       (src/app/chat/moment.py: its facts are the turn's r1 to r4, echoed as
                                       `moment` {key, t, clock, label}); 400 when malformed, 404 when its round
                                       cannot be read. A board in `show` is played by the replay: its round is
                                       stored in the team's chat_boards folder and served by the rounds API
                                       (src/app/chat/board_round.py); the entry keeps the replay's options. A
                                       moment with `t0` is an interval (t0 to t). The body may add `board`: the
                                       coach's own board the question is about (the spec the inline map built,
                                       src/app/chat/board_user.py); 400 when it cannot be built. The model's
                                       analyst tools (similar_rounds, similar_teams, lookup:
                                       src/app/chat/analyst_tools.py) read this team of the workspace; a
                                       similar_rounds result shown as "radar" carries `radar` {replay, ranked}
    POST /api/teams/<id>/chat/board    the inline map's editor: body {"board": <spec>, "moment"?: {...}} -> {board}
                                       (the coach's spec checked, laid out and made a round for the replay, as a
                                       board in an answer's `show`), or {"play": {map, side, n}} -> {board, moment,
                                       play}: a play of the team on the board, from the data; 400 with the reason
    GET  /api/teams/<id>/chat/board/kit  what the editor offers: maps, roster names, limits, the team's plays
    GET  /api/teams/<id>/chat/schema   the facts' tables and columns (src/app/chat/query.schema)

The facts are results/general/facts.json (the team's job builds them); not computed yet answers 404 with
`missing: true`, as results.py does; a facts file that does not parse or hold together (half written by a running
facts step, damaged) answers 503 and one of another facts version (its `version` against
src/app/compute/facts.VERSION) 409, both with `rebuild: true` and the command that recomputes them. No API key answers 503 with `missing_key: true`. An error of the Anthropic API
(a wrong key, the rate limit, overloaded, a wrong model, no connection) answers 502 with `upstream: true`, its HTTP
`status` (null without a connection) and a sentence saying what to do plus the SDK's message; any other exception is
a bug and stays a 500. The facts are loaded once per file version (path and mtime), so a question does not re-read
a large JSON.

Cost (src/app/chat/budget.py): every model call's usage goes into the workspace's day ledger (chat_usage.json) as it
comes back; once today's questions reached config.CHAT_DAILY_QUESTIONS (or the spend config.CHAT_DAILY_USD_CAP, the
server's own safety net) a question answers 429 with `limit: true` and the sentence to show, without calling the
model. The page may be a client's, so a response carries no price and no token usage: its `cost` is the day's
allowance {questions_today, questions_limit} (budget.Ledger.allowance); the ledger keeps the spend.

`CLIENT_FACTORY` makes the model's client; tests replace it with a scripted fake."""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from src import config
from src.app import workspace
from src.app.chat import board as boards
from src.app.chat import board_round, board_user, budget, llm, moment, query

# The body's caps: the history is plain text the page keeps, so these only stop a runaway or hostile request.
ROLES = ("user", "assistant")

CLIENT_FACTORY = llm.default_client
LEDGER_NAME = "chat_usage.json"
_LOG = logging.getLogger(__name__)
_CACHE: dict[Path, tuple[float, query.Facts]] = {}
_LOCK = threading.Lock()


class FactsUnusable(Exception):
    """The facts file exists but cannot be used; `response` is the route's answer (409 or 503, `rebuild: true`)."""

    def __init__(self, status: int, error: str) -> None:
        super().__init__(error)
        self.response = (status, {"error": error, "rebuild": True}, None)


def _recompute_hint(team_id: str) -> str:
    path = workspace.team_json(team_id).resolve()
    try:
        path = path.relative_to(Path.cwd())     # the app runs from the repo: the command as the coach types it
    except ValueError:
        pass
    return f"recompute them (python -m src.app.compute.facts --team {path})"


def _facts(team_id: str) -> query.Facts | None:
    """The team's Facts, cached per file version; None when not computed. A file that does not parse (half
    written, damaged) or does not hold together raises FactsUnusable (503); one written by another version of the
    facts step (its `version` is not facts.VERSION, which the step writes) raises it with 409. The facts module is
    imported here, not at the top: it pulls in the engine's layers, which the API's import should not."""
    from src.app.compute.facts import VERSION
    path = workspace.result_path(team_id, workspace.GENERAL, "facts")
    if not path.exists():
        return None
    mtime = path.stat().st_mtime
    with _LOCK:
        hit = _CACHE.get(path)
        if hit and hit[0] == mtime:
            return hit[1]
    damaged = f"the facts for this team are being rebuilt or are damaged: {_recompute_hint(team_id)}"
    try:
        data = query.load(path)
    except (OSError, ValueError) as e:      # ValueError covers JSON and UTF-8 decode errors
        raise FactsUnusable(503, damaged) from e
    if not isinstance(data, dict):
        raise FactsUnusable(503, damaged)
    if data.get("version") != VERSION:
        raise FactsUnusable(409, f"the facts for this team were built by another version of the app (version "
                                 f"{data.get('version')!r}, this one reads {VERSION}): {_recompute_hint(team_id)}")
    try:
        facts = query.Facts(data)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError) as e:     # columns that do not hold together
        raise FactsUnusable(503, damaged) from e
    with _LOCK:
        _CACHE[path] = (mtime, facts)
    return facts


def _missing(team_id: str) -> tuple[int, dict, None]:
    return 404, {"error": f"the facts of {team_id!r} are not computed yet", "missing": True}, None


def messages(body: object) -> list[dict]:
    """The body's history, trimmed to what the model reads (llm.history: the last config.CHAT_HISTORY_TURNS earlier
    questions), then checked: a list of {role, content} with known roles, text content, the last the user's, within
    the size caps. Anything else is the page's mistake: ValueError (400). Trimming first, so a long chat never fails
    on turns that would be dropped anyway."""
    if not isinstance(body, dict) or not isinstance(body.get("messages"), list):
        raise ValueError('send {"messages": [{"role": "user", "content": "..."}]}')
    msgs = llm.history(body["messages"])
    if not msgs or len(msgs) > config.CHAT_MAX_MESSAGES:
        raise ValueError(f"send 1 to {config.CHAT_MAX_MESSAGES} messages")
    out = []
    for i, m in enumerate(msgs):
        if not isinstance(m, dict) or m.get("role") not in ROLES:
            raise ValueError(f"message {i}: role must be one of {list(ROLES)}")
        content = m.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ValueError(f"message {i}: content must be non-empty text")
        if len(content) > config.CHAT_MAX_CHARS:
            raise ValueError(f"message {i}: longer than {config.CHAT_MAX_CHARS} characters")
        out.append({"role": m["role"], "content": content})
    if out[-1]["role"] != "user":
        raise ValueError("the last message must be the user's question")
    if sum(len(m["content"]) for m in out) > config.CHAT_MAX_TOTAL_CHARS:
        raise ValueError(f"the history is longer than {config.CHAT_MAX_TOTAL_CHARS} characters")
    return out


def ledger() -> budget.Ledger:
    """The day's spend of the Ask chat: the logged-in user's own (each has his day's questions), else the whole
    workspace's (the key and the bill are the app's)."""
    user = workspace.viewer_name()
    return budget.Ledger(workspace.root() / (f"chat_usage_{workspace.safe(user)}.json" if user else LEDGER_NAME))


def _recorder(book: budget.Ledger) -> llm.OnCall:
    """Each model call into the ledger, the question counted with its first call. A ledger that cannot be written
    is logged and the answer still goes out (the coach paid for it already)."""
    first = [True]

    def on_call(usage: dict, usd: float) -> None:
        try:
            book.add(usage, usd, question=first[0])
        except OSError:
            _LOG.exception("Ask chat: could not write the usage ledger %s", book.path)
        first[0] = False
    return on_call


def chat(req: Any) -> tuple[int, dict, None]:
    body = req.json()
    msgs = messages(body)
    book = ledger()
    refused = book.refusal()
    if refused:
        return 429, {"error": refused, "limit": True, "cost": book.allowance()}, None
    try:
        facts = _facts(req.params["id"])
    except FactsUnusable as e:
        return e.response
    if facts is None:
        return _missing(req.params["id"])
    try:
        spec = None if body.get("moment") is None else moment.parse(body["moment"])
        at = None if spec is None else moment.load(req.params["id"], facts, spec)
        board = None if body.get("board") is None else board_user.build(req.params["id"], facts, body["board"], spec)
    except (moment.MomentError, boards.BoardError) as e:
        return 400, {"error": str(e)}, None
    except (FileNotFoundError, KeyError) as e:
        return 404, {"error": f"the moment's round cannot be read: {str(e).strip(chr(39))}"}, None
    try:
        out = llm.answer(facts, msgs, client=CLIENT_FACTORY(), on_call=_recorder(book), moment=at,
                         board=board and board["spec"], team_id=req.params["id"])
    except llm.MissingKey:
        return 503, {"error": f"set {config.CHAT_API_KEY_ENV} in the environment the app runs in, then ask again",
                     "missing_key": True}, None
    except Exception as e:  # noqa: BLE001 -- only the SDK's errors are mapped; anything else is re-raised
        mapped = upstream_error(e)
        if mapped is None:
            raise
        return mapped
    _store_boards(req.params["id"], out)
    out = {k: v for k, v in out.items() if k not in ("usage", "cost")}
    return 200, {**out, "cost": book.allowance(), "rounds_index": _rounds_index(facts, out["results"]),
                 "history_turns": config.CHAT_HISTORY_TURNS}, None


def _store_boards(team_id: str, out: dict) -> None:
    """Each board's round into the team's folder, where the rounds API serves it to the replay
    (src/app/chat/board_round.py); the page gets the replay's options, not the packed round."""
    for item in (out.get("answer") or {}).get("show") or []:
        board = item.get("board") if item.get("as") == "board" else None
        if isinstance(board, dict) and "payload" in board:
            board_round.save(team_id, board.pop("payload"))


def _upstream_sentence(status: int | None) -> str:
    """What the coach can do about an Anthropic API error, by its HTTP status (None: no connection)."""
    if status is None:
        return "Could not reach the Anthropic API (network, proxy or timeout); check the connection and ask again."
    if status == 401:
        return (f"The Anthropic API refused the key: the key in {config.CHAT_API_KEY_ENV} is wrong or revoked; set "
                f"a valid one and ask again.")
    if status == 403:
        return "The Anthropic API refused this key access to the request (its permissions or workspace)."
    if status == 404:
        return f"The Anthropic API does not know the model {config.CHAT_MODEL!r}; check CHAT_MODEL in the config."
    if status == 429:
        return "The Anthropic API is rate limiting this key; try again in a minute."
    if status == 529:
        return "The Anthropic API is overloaded; try again in a minute."
    if status >= 500:
        return "The Anthropic API had a server error; try again in a minute."
    return f"The Anthropic API refused the request (status {status})."


def upstream_error(e: Exception) -> tuple[int, dict, None] | None:
    """An Anthropic SDK error as the route's 502 response, or None for any other exception. The SDK is imported
    only here, when the chat already used it (the rest of the app runs without it)."""
    try:
        import anthropic
    except ImportError:
        return None
    if not isinstance(e, anthropic.APIError):
        return None
    status = None if isinstance(e, anthropic.APIConnectionError) else getattr(e, "status_code", None)
    return 502, {"error": f"{_upstream_sentence(status)} The API said: {e.message}", "upstream": True,
                 "status": status}, None


def board(req: Any) -> tuple[int, dict, None]:
    """The inline map's editor (module doc): the coach's board built, or a play of the team loaded onto it."""
    body = req.json()
    try:
        facts = _facts(req.params["id"])
    except FactsUnusable as e:
        return e.response
    if facts is None:
        return _missing(req.params["id"])
    if not isinstance(body, dict) or (body.get("board") is None) == (body.get("play") is None):
        return 400, {"error": 'send {"board": <spec>} or {"play": {"map", "side", "n"}}'}, None
    try:
        if body.get("play") is not None:
            p = body["play"] if isinstance(body["play"], dict) else {}
            return 200, board_user.play(req.params["id"], facts, p.get("map"), p.get("side"), p.get("n")), None
        at = None if body.get("moment") is None else moment.parse(body["moment"])
        return 200, {"board": board_user.build(req.params["id"], facts, body["board"], at)}, None
    except (moment.MomentError, boards.BoardError) as e:
        return 400, {"error": str(e)}, None
    except (FileNotFoundError, KeyError) as e:
        return 404, {"error": f"the round cannot be read: {str(e).strip(chr(39))}"}, None


def board_kit(req: Any) -> tuple[int, dict, None]:
    try:
        facts = _facts(req.params["id"])
    except FactsUnusable as e:
        return e.response
    if facts is None:
        return _missing(req.params["id"])
    return 200, board_user.kit(req.params["id"], facts), None


def schema(req: Any) -> tuple[int, dict, None]:
    try:
        facts = _facts(req.params["id"])
    except FactsUnusable as e:
        return e.response
    if facts is None:
        return _missing(req.params["id"])
    return 200, query.schema(facts), None


def _rounds_index(facts: query.Facts, results: dict) -> dict:
    """The rounds index entries of every round key the results name (the page's round chips), not the whole index."""
    index = facts.index
    found: dict = {}

    def walk(v: object) -> None:
        if isinstance(v, str):
            if v in index:
                found[v] = index[v]
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
    walk(results)
    return found


ROUTES = [("POST", "/teams/<id>/chat", chat),
          ("POST", "/teams/<id>/chat/board", board),
          ("GET", "/teams/<id>/chat/board/kit", board_kit),
          ("GET", "/teams/<id>/chat/schema", schema)]
