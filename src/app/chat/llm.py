"""The Ask chat's loop (designs/chat_design.md section 4, designs/analyst_design.md section 6): the coach's question
goes to the model with the facts schema and the tools `schema`, `query`, `rounds`, the analyst's `similar_rounds`,
`similar_teams` and `lookup` (src/app/chat/analyst_tools.py: situation search, opponent search, its own Python in
the sandbox) and `answer`; queries run in the query engine (src/app/chat/query.py), each result gets an id (r1, r2,
... across the turn and every tool; a lookup's tables take the next ids in order, a refused or failing program an
error tool result and no id), and the model must finish with `answer(text, show)`. A similar_rounds result shown as
"radar" is its rounds on the inline map, closest first, each opened at its matched moment (analyst_tools.replay).
The model writes no number: its text carries cell references ({r1|B|share}, section 4b), src/app/chat/render.py
prints them from the results, and src/app/chat/verify.py refuses whatever could still carry a
number no code printed (a free digit, a number or quantity word, anything glued to a reference, a ratio built from
two references). Render gets the facts schema's units (for a result without its own) and verify the schema's
categorical values as names. A bad reference or a refused word is sent back for a corrected answer
(config.CHAT_VERIFY_RETRIES times), each token with the checker's reason and a rewrite hint for its rule (`HINTS`), and
an answer still wrong is returned with `verified: false` and the bad tokens with their `why` (a bad reference stays in
the text as its raw token), never silently. Only the checker's hard tier is sent back: its soft tier (a vague word
with no number in its clause, "one" / "once" as a pronoun or an idiom, section 4b) costs no retry and comes back as
`soft` [{token, at, why}] for the page to underline. A `show` entry naming no successful result or no
known kind is sent back the same way; still wrong, it is dropped and named in `warnings` (it does not touch
`verified`, which is about numbers). A reply cut off at the token limit runs none of its tool calls (an answer cut
mid-text would otherwise verify as a shorter answer): the model is asked for a shorter one
(config.CHAT_TRUNCATION_RETRIES times, a budget of its own), then the turn ends with error "truncated". The tool
inputs are the model's JSON, typed by nothing: a `show` entry of the wrong shape is a bad entry like the others, and
any other exception while handling them ends the turn with error "internal" (`verified: false`, results and usage
kept); only the client's own exceptions (the SDK's) leave `answer`, for the route to map.

Offsets are for the page, which is JavaScript: `answer.spans[].start / end`, `unverified[].at` and `soft[].at` count
UTF-16 code units of the rendered text (`answer.offsets` = "utf16"); each span also carries `text`, the printed string.

Each result goes to the model without its coach-facing words (`for_model`: no `title`, `notes` or test `label`);
the response carries them whole for the page.

The history is what the page sends: each earlier question and its answer's text, never their tool calls or
results; only the last config.CHAT_HISTORY_TURNS earlier questions are kept (`history`), so a long chat does not
grow the price of every call.

Result ids restart at r1 every turn, so the history's assistant messages are sent without their [r2] citations: an
old one would point at this turn's r2, another result. (The page sends the rendered text, which holds no
references, with an unverified answer's struck tokens replaced by "[unverified]".)

The client is injectable (`answer(..., client=...)`): anything whose `.messages.create(**kw)` returns an object
shaped like the Anthropic SDK's Message (`.content` blocks with `.type` text / tool_use, `.stop_reason`, `.usage`).
Without one the SDK's client is made from the key in config.CHAT_API_KEY_ENV; no key raises MissingKey.

Prompt cache (three of the API's four breakpoints): the tools and the system prompt are the same for every question
about a team (the schema is large), so both carry a breakpoint (`config.CHAT_CACHE_TTL`); and every model call puts
one on its newest message, so each step reads the conversation so far from the cache and pays full price only for
what the last step added (the API finds the previous step's breakpoint within its 20-block lookback). A new
question finds the previous question's opening request the same way, so the history is read, not resent at full
price. Messages are sent as block lists (a plain string becomes one text block) so the same message is the same
bytes in every request; the breakpoint is set on a copy, the turn's own messages never carry one."""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Callable, Iterable

from src import config
from src.app.chat import analyst_tools
from src.app.chat import board as boards
from src.app.chat import board_round, board_user
from src.app.chat import audit, budget, prompt, query, radar, render, verify
from src.app.chat import moment as moments

_LOG = logging.getLogger(__name__)
EPHEMERAL = {"type": "ephemeral"}       # the loop's messages: 5 minutes, the steps of one question are seconds apart
ANSWER_TOOL = {
    "name": "answer",
    "description": ("Give the coach the final answer. Call it once, last. `text` holds no digit: every number is a "
                    "reference to a result cell of this turn, like {r1|B|share}; `show` lists the results the page "
                    "draws under it."),
    "input_schema": {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": ("The answer in short markdown, in the system prompt's Voice: "
                                                       "the call first, your read of why, the action, then \"See "
                                                       "the rounds.\"; no number unless he asked how often or how "
                                                       "many, no apology or caveat; a number he asked for written as "
                                                       "a reference {result|row|column}, e.g. {r1|B|share}.")},
            "show": {"type": "array", "description": ("The one visual drawn under the answer (usually one entry; "
                                                      "the page keeps every result's rows behind its numbers)."),
                     "items": {"type": "object",
                               "properties": {"result": {"type": "string", "description": "a result id, e.g. r3"},
                                              "as": {"type": "string", "enum": ["radar", "table", "rounds", "board"],
                                                     "description": ("radar: the result's rounds in the replay at "
                                                                     "the events it counted; "
                                                                     "board: a tactics board (no result; `board`)")},
                                              "board": {"type": "object",
                                                        "description": "board only: the board spec (system prompt)"}},
                               "required": ["as"]}}},
        "required": ["text"]}}
SHOW_AS = ("radar", "table", "rounds", "board")
# a result's coach-facing words (query_words.py), a moment's spots (boards), an analyst tool's page fields
PAGE_ONLY = ("title", "notes", "points", "page_cols", "labels", "scope_team")
ROUND_LISTS = ("rounds", "rounds_when")   # a result's round keys per group: the page's, the model reads their counts
NUDGE = ("Plain text is not shown to the coach. Call the `answer` tool now with your answer (text and show), "
         "every number written as a reference to this turn's results, like {r1|B|share}.")
CUT_OFF = "your answer was cut off at the token limit; answer shorter (this tool call was not run)"
CAPPED = ("the query limit is reached (this tool call was not run): call `answer` now with what the results so far "
          "show; where they show no habit, say so in one sentence")
_CITE_RE = re.compile(r"\[\s*(r\d+(?:\s*[,;]\s*r?\d+)*)\s*\]", re.IGNORECASE)
_USAGE = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
OnCall = Callable[[dict, float], None]


class MissingKey(RuntimeError):
    """No Anthropic API key in the environment (config.CHAT_API_KEY_ENV): the chat cannot run."""


class _ClientError(Exception):
    """The client's exception, carried out of the loop unchanged (it is not the chat's bug)."""

    def __init__(self, error: Exception) -> None:
        super().__init__(str(error))
        self.error = error


_CLIENT: dict = {}


def default_client() -> Any:
    """The SDK's client, made on first use from the environment's key (kept for the next question)."""
    key = os.environ.get(config.CHAT_API_KEY_ENV, "").strip()
    if not key:
        raise MissingKey(f"set {config.CHAT_API_KEY_ENV} to use the Ask chat")
    if _CLIENT.get("key") != key:
        import anthropic        # only when the chat is used: the rest of the app runs without the SDK
        _CLIENT.update(key=key, client=anthropic.Anthropic(api_key=key))
    return _CLIENT["client"]


def prefix_cache() -> dict:
    """The cache_control of the fixed prefix (tools, system), its TTL read at call time (config.CHAT_CACHE_TTL)."""
    return EPHEMERAL if config.CHAT_CACHE_TTL == "5m" else {**EPHEMERAL, "ttl": config.CHAT_CACHE_TTL}


def tools() -> list[dict]:
    """The query engine's tools, the analyst's (src/app/chat/analyst_tools.py) and `answer`, the last one marked for
    the prompt cache."""
    specs = [dict(t) for t in query.tool_specs()] + [dict(t) for t in analyst_tools.TOOLS] + [dict(ANSWER_TOOL)]
    specs[-1]["cache_control"] = prefix_cache()
    return specs


def _blocks(content: str | list) -> list[dict]:
    """A message's content as a block list: the same message is the same bytes whether it is the newest (carrying
    the breakpoint) or an earlier one."""
    return [{"type": "text", "text": content}] if isinstance(content, str) else content


def cached(msgs: list[dict]) -> list[dict]:
    """The messages as sent: a copy whose newest message's last block carries a cache breakpoint."""
    if not msgs:
        return msgs
    last = msgs[-1]
    content = _blocks(last["content"])
    return [*msgs[:-1], {**last, "content": [*content[:-1], {**content[-1], "cache_control": EPHEMERAL}]}]


def answer(facts: query.Facts | dict, messages: list[dict], client: Any = None, on_call: OnCall | None = None,
           moment: dict | None = None, board: dict | None = None, team_id: str | None = None) -> dict:
    """One question: `messages` the plain-text history ({role, content}, newest last, the last the coach's);
    `moment` a replay moment the question is about (src/app/chat/moment.py build / load): its results are this
    turn's first (r1 to r4) and the question reaches the model after its words and their JSON. `board` the coach's
    own board the question is about (its spec as src/app/chat/board_user.build wrote it out): it reaches the model
    before the question, and its pins are the only ones a board in the answer may carry.
    Returns {answer: {text (rendered), raw (the model's, with references), spans: [{start, end, result, row, col,
    text}], show, offsets: "utf16"}, results, verified, unverified: [{token, at, why}], soft: [{token, at, why}] (the
    checker's soft tier: never refused, underlined by the page), audit: [{span, at, verdict, why, cells}] and audit_ok
    (the claim audit, src/app/chat/audit.py), warnings, steps, model, usage
    (the API's token counts summed over the calls, + cache_creation_1h_input_tokens), cost: {usd} (budget.cost)}
    (+ `error` when the loop could not finish); the API adds the rounds index and the day's spend. `on_call(usage,
    usd)` is told each model call's usage as it comes back (the API's daily ledger). `team_id`: the workspace team
    the facts are of, for the analyst's tools (similar_rounds, similar_teams, lookup); without it they answer an
    error and the prompt lists no plays."""
    facts = facts if isinstance(facts, query.Facts) else query.Facts(facts)
    return _Turn(facts, messages, client if client is not None else default_client(), on_call, moment, board,
                 team_id).run()


def history(messages: list[dict]) -> list[dict]:
    """The messages from the config.CHAT_HISTORY_TURNS-th last earlier question on (the new question last); the
    request always opens with a question, never with an answer whose question was dropped. Unchecked messages are
    welcome (the route trims before it validates), so anything not a {role: "user"} dict is just not a question."""
    asks = [i for i, m in enumerate(messages) if isinstance(m, dict) and m.get("role") == "user"]
    keep = asks[-(config.CHAT_HISTORY_TURNS + 1):] if asks else []
    return messages[keep[0]:] if keep else messages


class _Turn:
    """The state of one question: the conversation sent so far, the results, the steps and the usage."""

    def __init__(self, facts: query.Facts, messages: list[dict], client: Any, on_call: OnCall | None = None,
                 moment: dict | None = None, board: dict | None = None, team_id: str | None = None) -> None:
        self.facts, self.client, self.on_call = facts, client, on_call
        self.msgs = [{"role": m["role"], "content": _blocks(_uncited(m["content"]) if m["role"] == "assistant"
                                                            else m["content"])} for m in history(messages)]
        self.moment = moment
        schema = query.schema(facts)
        self.names = [n for n in [facts.team, *facts.maps, *verify.schema_names(schema)] if n]
        # the opponents' names, so "MOUZ get the first kill" names the row "them" (verify 4g)
        self.opponents = facts.column("rounds", "opponent").levels \
            if "rounds" in facts.tables and facts.has("rounds", "opponent") else []
        self.units = render.schema_units(schema)
        self.results: dict[str, dict] = dict(moment["results"]) if moment else {}
        self.pins = boards.spec_pins(board)
        regions = {m: boards.region_names(m) for m in facts.maps or []}
        # the areas a coach's setup may name ("3 B, 1 Mid, 1 A"): the formations' areas, the groups, the regions
        self.areas = [*verify.schema_areas(schema), *config.TRIGGER_GROUPS, *(r for rs in regions.values() for r in rs)]
        self.said = _said(messages[-1]["content"], board, self.areas)    # his own formations may be repeated
        if moment or board:
            self.msgs[-1] = {"role": "user", "content": _blocks(_with_context(moment, board, messages[-1]["content"]))}
        self.usage = {k: 0 for k in (*_USAGE, budget.ONE_HOUR)}
        self.usd = 0.0
        self.steps = self.data_steps = self.retries = self.cut_retries = self.rejected = 0
        self.nudged = False
        self.capped = False     # the step cap was reached: data tools are refused (CAPPED), the model is asked to answer
        self.analyst_refused = False    # the last analyst tool call was refused before anything ran
        self.audit = audit.Audit(messages[-1]["content"], moment, board)    # the claim audit (section 4c)
        team = facts.team or "the scouted team"
        self.analyst = analyst_tools.Context(team_id, _root() if team_id else None, moment, board)
        self.system = [{"type": "text", "text": prompt.system_prompt(query.schema_text(facts), team, regions,
                                                                    _plays(team_id, facts.maps or [])),
                        "cache_control": prefix_cache()}]
        self.tools = tools()

    def run(self) -> dict:
        """The turn's response. Only the client's own exceptions (the SDK's: a wrong key, the rate limit, no
        connection; the route maps them) leave it: anything else raised while reading the model's tool inputs is a
        bug the coach cannot fix, so it ends the turn as an error answer (`verified: false`, error "internal") that
        keeps the results and the usage so far, and is logged with its traceback."""
        try:
            return self._loop()
        except _ClientError as e:
            raise e.error from None
        except Exception as e:  # noqa: BLE001 -- the model's input reached a bug: an error answer, not a 500
            _LOG.exception("Ask chat: the turn failed on the model's input")
            return self._fail(f"The chat hit an internal error while answering ({type(e).__name__}); ask again, "
                              "perhaps worded differently.", "internal")

    def _loop(self) -> dict:
        # every model call either runs a tool (bounded by the step cap), is the one nudge, a verify or an audit
        # retry: this bound only stops a client that would loop forever
        for _ in range(config.CHAT_MAX_STEPS + config.CHAT_MAX_REJECTED + config.CHAT_VERIFY_RETRIES
                       + config.CHAT_TRUNCATION_RETRIES + config.CHAT_AUDIT_RETRIES + 3):
            resp = self._call()
            uses = [b for b in resp.content if b.type == "tool_use"]
            if resp.content:        # an empty assistant message cannot be sent back
                self.msgs.append({"role": "assistant", "content": [_block(b) for b in resp.content]})
            if resp.stop_reason == "max_tokens":
                final = self._cut_off(uses)
                if final is not None:
                    return final
                continue
            if not uses:
                if self.nudged or resp.stop_reason == "refusal":
                    return self._fail("The model did not give an answer through the answer tool.", "no_answer")
                self.nudged = True
                self.msgs.append({"role": "user", "content": _blocks(NUDGE)})
                continue
            replies, final = self._tools(uses)
            if final is not None:
                return final
            self.msgs.append({"role": "user", "content": replies})
        return self._fail("The question took too many steps to answer.", "step_cap")

    def _cut_off(self, uses: list) -> dict | None:
        """A reply cut at the token limit: none of its tool calls is complete, so each gets an error result (the
        protocol needs one per tool_use) asking for a shorter answer. Counts against the truncation retries; past
        them the final error response."""
        if self.cut_retries >= config.CHAT_TRUNCATION_RETRIES:
            return self._fail("The answer was cut off at the token limit; ask for less at a time.", "truncated")
        self.cut_retries += 1
        content = [_result(b.id, {"ok": False, "error": CUT_OFF}, error=True) for b in uses] if uses \
            else _blocks(CUT_OFF)
        self.msgs.append({"role": "user", "content": content})
        return None

    def _call(self) -> Any:
        try:
            # never tool_choice: the chat's models refuse a forced tool (400); past the cap CAPPED asks for the answer
            resp = self.client.messages.create(model=config.CHAT_MODEL, max_tokens=config.CHAT_MAX_TOKENS,
                                               system=self.system, tools=self.tools, messages=cached(self.msgs))
        except Exception as e:  # noqa: BLE001 -- re-raised as it is by run(): the route maps the SDK's errors
            raise _ClientError(e) from e
        self._count(resp, config.CHAT_MODEL)
        return resp

    def _count(self, resp: Any, model: str) -> None:
        """One model call's usage (the narrator's or the audit's) priced on `model`, summed and told to on_call."""
        made = getattr(resp.usage, "cache_creation", None)
        call = {k: int(getattr(resp.usage, k, 0) or 0) for k in _USAGE}
        call[budget.ONE_HOUR] = int(getattr(made, "ephemeral_1h_input_tokens", 0) or 0)
        usd = budget.cost(call, model)
        for k, v in call.items():
            self.usage[k] += v
        self.usd += usd
        if self.on_call is not None:
            self.on_call(call, usd)

    def _tools(self, uses: list) -> tuple[list[dict], dict | None]:
        """Run the data tools first (an answer in the same message may cite them), then the answer. Returns the
        tool_result blocks for the next user message, and the final response when the answer is done."""
        replies, final = [], None
        for b in sorted(uses, key=lambda b: b.name == "answer"):
            if b.name == "answer":
                self.steps += 1
                reply, final = self._answer(b)
                if final is not None:
                    return replies, final
                replies.append(reply)
                continue
            if self.data_steps >= config.CHAT_MAX_STEPS:
                # at the cap the turn is not thrown away: the next call can only answer, from the results so far
                self.capped = True
                replies.append(_result(b.id, {"ok": False, "error": CAPPED}, error=True))
                continue
            self.steps += 1
            reply = self._data(b)
            # a query refused before it ran (malformed, a refused lookup) costs no step, up to CHAT_MAX_REJECTED
            if reply.get("is_error") and self._refused(b) and self.rejected < config.CHAT_MAX_REJECTED:
                self.rejected += 1
            else:
                self.data_steps += 1
            replies.append(reply)
        return replies, final

    def _refused(self, b: Any) -> bool:
        """Whether the tool call's error was a refusal before running: a query result kept as ok False with an
        error (query.run never raises), or an analyst tool's refusal (no id, no "ran"). A lookup program that ran
        and then failed or timed out costs its step; one that ran and found nothing is not an error."""
        if b.name in analyst_tools.NAMES:
            return self.analyst_refused
        last = self.results.get(f"r{len(self.results)}")
        return b.name == "schema" or bool(last and not last.get("ok") and last.get("error"))

    def _data(self, b: Any) -> dict:
        args = b.input if isinstance(b.input, dict) else {}
        if b.name == "schema":
            res = query.schema_lookup(self.facts, args)
            return _result(b.id, res, error=not res["ok"])
        if b.name in analyst_tools.NAMES:
            return self._analyst(b, args)
        if b.name not in ("query", "rounds"):
            return _result(b.id, {"ok": False, "error": f"unknown tool {b.name!r}; use schema, query, rounds, "
                                                        "similar_rounds, similar_teams, lookup or answer"}, error=True)
        rid = f"r{len(self.results) + 1}"
        spec = args.get("query", args) if b.name == "rounds" else args
        run = query.rounds if b.name == "rounds" else query.run
        res = run(self.facts, spec, rid)        # never raises: a malformed query comes back as ok False
        self.results[rid] = res
        return _result(b.id, for_model(res), error=not res.get("ok", False))

    def _analyst(self, b: Any, args: dict) -> dict:
        """An analyst tool's results under this turn's next ids; a refusal or a failing program is an error tool
        result (the model fixes its input or its code and asks again) and takes no id."""
        out = analyst_tools.run(b.name, args, self.analyst, len(self.results) + 1)
        self.analyst_refused = isinstance(out, dict) and not out.pop("ran", False)
        if isinstance(out, dict):
            return _result(b.id, out, error=True)
        for res in out:
            self.results[res["id"]] = res
        shown = [for_model(res) for res in out]
        return _result(b.id, shown[0] if len(shown) == 1 else {"ok": True, "results": shown},
                       error=not any(res.get("ok") for res in out))

    def _answer(self, b: Any) -> tuple[dict | None, dict | None]:
        """Check one `answer` call: a reply asking for a corrected answer, or the final response."""
        args = b.input if isinstance(b.input, dict) else {}
        raw = args.get("text") if isinstance(args.get("text"), str) else ""
        show, bad_show = _show(args.get("show"), self.results, self.facts, self._check_text, self.pins)
        shown = render.render(raw, self.results, self.facts.index, self.units)
        checked = verify.check(shown, raw, self.results, names=self.names, team=self.facts.team,
                               opponents=self.opponents, said=self.said, areas=self.areas)
        problems = _problems(raw, shown["bad"], checked["unmatched"], bad_show)
        if problems and self.retries < config.CHAT_VERIFY_RETRIES:
            self.retries += 1
            return _result(b.id, {"ok": False, "error": problems}, error=True), None
        if not raw.strip():
            return None, self._fail("The model gave an empty answer.", "empty_answer")
        unverified = sorted([{"token": x["token"], "at": x["at"], "why": x["why"]} for x in shown["bad"]]
                            + [{"token": x["token"], "at": x["at"], "why": x["why"]} for x in checked["unmatched"]],
                            key=lambda u: u["at"])
        ans = {"text": shown["text"], "raw": raw, "spans": shown["spans"], "show": show}
        back = None if unverified else self.audit.review(self.client, self.results, shown["text"], self.facts.team,
                                                         self._count)
        if back:        # a claim the cells contradict: the answer goes back once more (CHAT_AUDIT_RETRIES)
            return _result(b.id, {"ok": False, "error": back}, error=True), None
        warnings = [f"show entry {json.dumps(x['entry'], default=str)} dropped: {x['why']}" for x in bad_show]
        return None, self._response(ans, not unverified, unverified, warnings, checked.get("soft", []))

    def _check_text(self, raw: str, names: list[str]) -> tuple[str, list[str]]:
        """A board's words checked as the answer's text (references printed, no free digit or quantity word);
        `names` the map's region names. Returns the printed text and what to fix."""
        shown = render.render(raw, self.results, self.facts.index, self.units)
        checked = verify.check(shown, raw, self.results, names=[*self.names, *names], team=self.facts.team,
                               opponents=self.opponents, said=self.said, areas=self.areas)
        return shown["text"], [f"{b['token']}: {b['why']}" for b in shown["bad"]] + \
            [f"{u['token']!r} {u['why']}; fix: {_hint(u)}" for u in checked["unmatched"]]

    def _fail(self, text: str, error: str) -> dict:
        return {**self._response({"text": text, "raw": text, "spans": [], "show": []}, False, []), "error": error}

    def _response(self, ans: dict, verified: bool, unverified: list[dict], warnings: list[str] = (),
                  soft: list[dict] = ()) -> dict:
        ans, unverified, soft = _utf16(ans, unverified, list(soft))
        out = {"answer": ans, "results": self.results, "verified": verified, "unverified": unverified,
               "soft": soft, "warnings": list(warnings), "steps": self.steps, "capped": self.capped,
               "model": config.CHAT_MODEL,
               "usage": dict(self.usage), "cost": {"usd": round(self.usd, 6)}, **self.audit.fields()}
        if self.moment:
            out["moment"] = {k: self.moment[k] for k in ("key", "t", "clock", "label", "t0", "clock0")
                             if k in self.moment}
        return out


def _utf16(ans: dict, unverified: list[dict], soft: list[dict] = ()) -> tuple[dict, list[dict], list[dict]]:
    """The answer's offsets (Python indices into its rendered text) as UTF-16 code units, the page's."""
    at = [0]
    for ch in ans["text"]:
        at.append(at[-1] + (2 if ord(ch) > 0xFFFF else 1))
    spans = [{**s, "start": at[s["start"]], "end": at[s["end"]]} for s in ans["spans"]]
    return ({**ans, "spans": spans, "offsets": "utf16"},
            [{**u, "at": at[u["at"]]} for u in unverified], [{**u, "at": at[u["at"]]} for u in soft])


def _block(b: Any) -> dict:
    """A response block as the dict the next request sends back (the SDK's objects are not sent as they are)."""
    if b.type == "tool_use":
        return {"type": "tool_use", "id": b.id, "name": b.name, "input": b.input}
    if b.type == "text":
        return {"type": "text", "text": b.text}
    return b.model_dump(exclude_none=True) if hasattr(b, "model_dump") else {"type": b.type}


def for_model(res: dict) -> dict:
    """A result as the model reads it: without the page's words (`title`, `notes`, the test's `label`); the model
    has `describe`, `warnings` and the test's `note` for the same things. A grouped result's round lists (`rounds`,
    `rounds_when`: hundreds of keys, most of a result's size) go only to the page, which draws the round chips from
    them; the model gets each list's length, and names a round from a `rounds` tool result, whose rows carry the
    keys."""
    out = {k: v for k, v in res.items() if k not in PAGE_ONLY}
    if res.get("tool") == "lookup":
        out.pop("describe", None)           # the code the model wrote itself
    if isinstance(out.get("test"), dict):
        out["test"] = {k: v for k, v in out["test"].items() if k != "label"}
    if out.get("measure") != "list":
        for key in ROUND_LISTS:
            if isinstance(out.get(key), dict):
                out[key] = {g: len(v) for g, v in out[key].items() if isinstance(v, list)}
    return out


def _result(tool_use_id: str, content: dict, error: bool = False) -> dict:
    out = {"type": "tool_result", "tool_use_id": tool_use_id,
           "content": json.dumps(content, ensure_ascii=False, separators=(",", ":"), default=str)}
    return {**out, "is_error": True} if error else out


def _show(show: object, results: dict[str, dict], facts: query.Facts | None = None,
          check_text: boards.CheckText | None = None, pins: set[str] | None = None) -> tuple[list[dict], list]:
    """The `show` entries the page can draw (a successful result of this turn, a known kind; a radar with the
    replay's options for its rounds, src/app/chat/radar.py; a board laid out by src/app/chat/board.py and made a
    round for the replay by board_round.py, its words checked by `check_text`), and the rest as {entry, why}. The tool's input is the model's
    JSON, typed by nothing: a `show` that is no list is one bad entry, and an entry's `result` / `as` must be strings
    before they are looked up (a list there is unhashable)."""
    if show is None:
        return [], []
    if not isinstance(show, list):
        return [], [{"entry": show, "why": "show must be a list of {result, as}"}]
    good, bad = [], []
    for item in show:
        rid, kind = (item.get("result"), item.get("as")) if isinstance(item, dict) else (None, None)
        if kind == "board":
            try:
                laid = boards.build(item.get("board"), results, facts, check_text, pins=pins)
                good.append({"as": "board", "board": board_round.shown(laid, facts.index)})
            except boards.BoardError as e:
                bad.append({"entry": {"as": "board"}, "why": str(e)})
            continue
        ok = isinstance(rid, str) and isinstance(kind, str) and kind in SHOW_AS \
            and bool(results.get(rid, {}).get("ok"))
        if not ok:
            bad.append({"entry": item, "why": f"it names no successful result of this turn or no kind among "
                                              f"{list(SHOW_AS)}"})
            continue
        entry = {"result": rid, "as": kind}
        if kind == "radar":
            try:
                entry |= {"radar": analyst_tools.replay(facts, results[rid])
                          if results[rid].get("tool") == "similar_rounds" else
                          {"replay": radar.replay(facts, results[rid])}}
            except (radar.NoRadar, ValueError) as e:
                bad.append({"entry": item, "why": str(e)})
                continue
        good.append(entry)
    return good, bad


MOMENT_KEYS = ("describe", "columns", "label_cols", "rows")     # what the model reads of a moment's result


def _said(question: object, board: dict | None, areas: Iterable[str] = ()) -> list[str]:
    """The coach's own words an answer may repeat (verify.said_words: only his formations, "2-1-2", or "3 B, 1 Mid,
    1 A" naming `areas`), from his question and his board's caption, frame labels and notes."""
    texts = [question, *([board.get("caption")] if isinstance(board, dict) else [])]
    for f in (board.get("frames") or []) if isinstance(board, dict) else []:
        if isinstance(f, dict):
            texts += [f.get("label"), *(n.get("text") for n in f.get("notes") or [] if isinstance(n, dict))]
    return verify.said_words("\n".join(t for t in texts if isinstance(t, str)), areas)


def _with_context(m: dict | None, board: dict | None, question: str) -> str:
    """The coach's question after what it is about: a moment's (or an interval's) words and its results, slim (each
    one's describe, columns, rows and how many leading columns name a row (0: its one row is "all"), plus the units
    it has), and the coach's own board (src/app/chat/board_user.intro)."""
    parts = []
    if m:
        slim = {rid: {**{k: r[k] for k in MOMENT_KEYS}, "units": {c: u for c, u in r["units"].items() if u}}
                for rid, r in m["results"].items()}
        facts = json.dumps(slim, ensure_ascii=False, separators=(",", ":"), default=str)
        parts += [moments.intro(m), f"The moment's results: {facts}"]
    if board:
        parts += [board_user.intro(board), "To find their rounds like this board, run similar_rounds with match board "
                                           "(step picks a step of it, clock gives its round clock)."]
    return "\n\n".join([*parts, f"The coach's question: {question}"])


def _root() -> str:
    from src.app import workspace
    return str(workspace.root())


def _plays(team_id: str | None, maps: list[str]) -> list[str]:
    """The team's plays similar_rounds matches, as the prompt lists them ("<map> <side>#<n>: <setup> (<k> rounds)";
    the map only when there are several)."""
    if not team_id:
        return []
    out = []
    for m in maps:
        for side in analyst_tools.SIDES:
            for p in board_user.plays(team_id, m, side):
                out.append(f"{m + ' ' if len(maps) > 1 else ''}{side}#{p['n']}: {p['name']} ({p['rounds']} rounds)")
    return out


def _uncited(text: str) -> str:
    """An earlier answer without its citation markers (they named results of an earlier turn)."""
    return re.sub(r"[ \t]*" + _CITE_RE.pattern, "", text, flags=re.IGNORECASE).strip() or text


# a rewrite per rule of src/app/chat/verify.py (its `kind`); a quantity word may have its own (`WORD_HINTS`)
HINTS = {
    "digit": "write the number as a reference {rN|row|col}; a name keeps its digits only as the results print it",
    "number_char": "write the number as a reference {rN|row|col}",
    "number_word": ("give the ref instead of the number word (\"one site\", \"three players\", \"only one\" count); "
                    "the pronoun \"one\" before no noun (\"with one, ...\", \"the next one\") is fine"),
    "quantity": "drop the word: give the ref, or say it without counting",
    "quantifier": ("beside a number write \"the CT rounds where ...\" (not \"every CT round where ...\"), \"most "
                   "often\" with the ref (not \"most of {r1|total}\"), and give the ref for how many"),
    "citation": "cite only ids of this turn's successful results, like [r1]",
    "glued": "leave a space or a bracket around the ref; no %, $, s, k, x or ~ on it (it prints its own unit)",
    "near_word": ("drop the word: write \"across {r1|total}\", not \"over {r1|total}\"; no unit or \"about\" beside "
                  "a ref"),
    "round_before": ("move the round word away from the count: \"won the following round in {r1|all|k_of_n}\"; a "
                     "round itself is {rN|<key>|round}"),
    "total_noun": ("{rN|total} prints \"61 rounds\" (the rounds counted, not a count of anything else): no noun "
                   "after it; write \"in {rN|total}\" or a count column of a row for other things"),
    "adjacent": "put words between the two refs, or a bracket: \"{r1|B|share} ({r1|B|k_of_n})\"",
    "same_row_of": "write the row's k of n as one ref, {rN|row|k_of_n}",
    "ratio": ("give each row a colon and separate the rows with \";\" or list items: \"fast: {r3|fast|k_of_n}; normal: "
              "{r3|normal|k_of_n}\"; for a real ratio run a query that measures it"),
    "aside": "take the k of n, interval or count in the parenthesis from the same row as the number before it",
    "count_pair": "name each row right before its own count and separate them with \";\" or a new sentence",
    "row": ("name the row by its label exactly as the result prints it, right before the number (\"no hit: "
            "{r3|no hit|k_of_n}\"), and no other row of that result between them"),
    "count_alone": "write the per-round count beside that row's share or k_of_n: \"{r1|5|count} smokes: {r1|5|share}\"",
    "ord_word": ("write the event noun right after the ordinal: \"their {rN|row|ord} smoke\"; no round, half, match "
                 "or time after it, no \"a\" or \"every\" before it"),
    "char": "write plain English: ASCII letters and punctuation only, every number as a reference",
    "compare": ("a comparison needs both sides as references of this turn's results (\"B {r1|B|share}, above A "
                "{r1|A|share}\"); with no result for the other side (a pro average, last event), drop the comparison"),
}
# a vague word is refused only beside a number in its clause (verify's hard tier): it tells how often of that number
_VAGUE_HINT = ("give the ref alone (\"B {r1|B|share}\"), or move the word to a clause with no ref and no number (it "
               "may stand there)")
WORD_HINTS = {
    **dict.fromkeys(("never", "always", "none", "rarely", "mostly", "usually", "seldom", "few", "several", "evenly",
                     "majority"), _VAGUE_HINT),
    **dict.fromkeys(("half", "halves"), "for a part of the map write \"the A side\"; a match half is \"first half\""),
    "both": "name each one (\"A and B\"), or move it to a clause with no ref and no number; \"both teams / sides / "
            "sites / halves\" are fine",
}


def _hint(u: dict) -> str:
    word = u["token"].strip().lower()
    return WORD_HINTS.get(word) if u.get("kind") == "quantity" and word in WORD_HINTS else \
        HINTS.get(u.get("kind", ""), "write every number as a reference to a result cell")


def _problems(raw: str, bad_refs: list[dict], unmatched: list[dict], bad_show: list) -> str:
    """What the model must fix, in one message ('' when nothing)."""
    parts = []
    if not raw.strip():
        parts.append("the answer text is empty")
    if bad_refs:
        parts.append("these references cannot be printed: " + "; ".join(f"{b['token']}: {b['why']}" for b in bad_refs))
    if unmatched:
        given: set[str] = set()
        lines = []
        for u in unmatched:     # a hint once: the next token of its rule points back to it
            hint = _hint(u)
            lines.append(f"- {u['token']!r}: {u['why']}. Fix: {'as above' if hint in given else hint}")
            given.add(hint)
        parts.append("these words are refused (each with the reason and how to rewrite it):\n" + "\n".join(lines)
                     + "\nWrite numbers only as refs like {r1|B|share}; change only these words and keep the rest. "
                       "Run another query if you need another number")
    if bad_show:
        parts.append("these show entries cannot be drawn: " + "; ".join(
            f"{json.dumps(x['entry'], default=str)}: {x['why']}" for x in bad_show))
    if not parts:
        return ""
    return "Not accepted: " + "; ".join(parts) + ". Call `answer` again with the corrected text and show."
