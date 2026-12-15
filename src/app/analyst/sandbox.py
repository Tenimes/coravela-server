"""The lookup sandbox (designs/analyst_design.md section 3): the model's short Python against `cv` (api.py), checked
before it runs and run in a spawned child with limits; what it returns becomes ordinary results (table.py).

    run(code, team_id, workspace_root, ids=None) -> [result, ...]  or  {"ok": false, "error": "..."}

The code is untrusted: an LLM wrote it after reading text from the demos (player names), so it is treated as hostile.

Refused before running (`check`, the AST; the first refusal is the error, with its line):
  - import / from ... import; class, async, await, yield, with, global, nonlocal, match, type parameters and type
    statements; a decorator; a bare except (it would catch the time limit); `finally` (a `return` or a loop in it
    outlasts the time limit); assigning or deleting an attribute (the API is read-only); code that cannot be parsed
    (a NUL byte, nesting too deep)
  - any name, argument, keyword (also a literal key of a ** dict) or `except ... as` name starting with "_" (only
    "_" itself is allowed), and the names exec, eval, compile, open, globals, locals, vars, getattr, setattr,
    delattr, hasattr, dir, type, object, super, __import__, input, breakpoint, help, memoryview, exit, quit, print
  - `.format` / `.format_map` (str.format reads attributes from its field names: "{0.__class__}"); f-strings are
    allowed, since their expressions are parsed and checked by these same rules and a format spec reads no attribute
  - an attribute not on ATTRS, an allowlist by name: the API's own (cv, Round, Table), the plain methods of str, list,
    dict, set and Counter, the `np` proxy's functions and an array's harmless methods. So no frame, code, generator
    or traceback attribute (gi_frame, f_back, f_globals, tb_frame ...) and no array escape hatch (ctypes, view,
    getfield, tofile, dump, data, base) can be named, whatever object the code holds.
  - a number or true / false typed as a bare constant into cv.table's rows written as a literal list (in the call
    or assigned to the name it passes): it would print as if read from the rounds; text labels and None may be
    written (`_typed_number`; the audit marks a column filled by a typed constant however it got there)
Run with: builtins BUILTIN_NAMES only; globals `cv`, `np` (a proxy holding NP_FUNCS of numpy, not the module: np.load,
np.save, ctypes and frombuffer are out of reach), `Counter`, `median`. It must end with `result = <Table>` (or a list
of at most CHAT_LOOKUP_TABLES Tables).

At most CHAT_LOOKUP_CONCURRENT lookups run at once; a further one waits CHAT_LOOKUP_BUSY_WAIT_SEC, then is refused as
busy. The child (multiprocessing spawn, as src/workers.py: nothing of the server's memory is shared; `cv` is rebuilt
there from rounds.prepare's paths, the parent's CHAT_ / CONTROL_ / GAME_ settings copied in) loads the data, sets its
limits and says "started" (within CHAT_LOOKUP_START_SEC); then the code and the check of what it returns get
CHAT_LOOKUP_SEC of wall clock (a timer raises in it where the OS has SIGALRM, giving the line, and again every
CHAT_LOOKUP_TIMER_REPEAT_SEC until switched off), and the parent kills it CHAT_LOOKUP_MARGIN_SEC after that in any
case (a C call the timer cannot reach). Memory: CHAT_LOOKUP_MEM_MB more than the child holds when the code starts
(Linux and macOS RLIMIT_AS, with RLIMIT_CPU as a backstop; Windows a job object of its own with that committed-memory
limit and one process; macOS may ignore RLIMIT_AS, so the parent also watches the child's resident memory there with
psutil when installed). Its answer is JSON, at most CHAT_LOOKUP_OUT_BYTES, read again and checked by the parent
(rows, columns, one key list per row, every key one of the team's rounds; Table.from_payload re-checks every cell).
cv.table keeps CHAT_LOOKUP_ROWS rows when it is built (the rest counted); the API's own tables are cut to as many;
CHAT_LOOKUP_COLS columns. A cell is refused when it is a number beyond CHAT_LOOKUP_INT_MAX / CHAT_LOOKUP_FLOAT_MAX or
text that is no UTF-8. Text the code wrote itself (a cell, cv.table's title, the first comment line, a column name by
its parts) holds no number, number or quantity word, Roman numeral or character outside plain English (CV.check_cells
and check_title: words.written, the answer checker's own reading; the first comment line may say "each", "one by
one" or "one at a time", how its rows are cut) and at most CHAT_LOOKUP_CELL_CHARS characters; a
string the data handed out that counts stands only in a name column or its own. Errors come back as one
model-readable line, without this machine's folders: "line 4: APIError: no rounds column 'site' (closest: hit_site);
..."; a time-out as the line it was on. A table that is an error (an API search not available yet) is a failed result
in the list, as a failed query is.

Results: `title` from the code's first comment line (else the table's own), `describe` the code itself (the page
folds it under "what was computed"), round chips from each row's keys."""
from __future__ import annotations

import ast
import json
import multiprocessing
import os
import re
import sys
import threading
import time
import traceback
from typing import Any

FILENAME = "<lookup>"
DENIED = frozenset({"exec", "eval", "compile", "open", "globals", "locals", "vars", "getattr", "setattr", "delattr",
                    "hasattr", "dir", "type", "object", "super", "__import__", "input", "breakpoint", "help",
                    "memoryview", "exit", "quit", "print", "__builtins__"})
REFUSED_NODES = {
    "Import": "import is not allowed: cv, np, Counter and median are already there",
    "ImportFrom": "import is not allowed: cv, np, Counter and median are already there",
    "ClassDef": "a class is not allowed: use dicts and functions",
    "AsyncFunctionDef": "async is not allowed", "AsyncFor": "async is not allowed", "AsyncWith": "async is not allowed",
    "Await": "await is not allowed", "Yield": "yield is not allowed: build a list", "YieldFrom": "yield is not allowed",
    "With": "with is not allowed", "Global": "global is not allowed", "Nonlocal": "nonlocal is not allowed",
    "Match": "match is not allowed: use if / elif", "TryStar": "except* is not allowed",
    "TypeVar": "type parameters are not allowed", "ParamSpec": "type parameters are not allowed",
    "TypeVarTuple": "type parameters are not allowed", "TypeAlias": "a type statement is not allowed",
}
API_ATTRS = ("team opponents maps players rounds round follow t_of table similar_rounds similar_teams "            # cv
             "key match number map side opponent won plant plant_t hit_site hit_t buy opp_buy score score_us "
             "score_them setup_t opp_setup_t formation family end_t end_reason get clock alive at path events "
             "grenades control setup "                                                                       # Round
             "columns rows keys units title error col dicts")                                                # Table
PY_ATTRS = ("join split rsplit strip lstrip rstrip lower upper capitalize casefold startswith endswith replace find "
            "rfind index count isdigit isalpha isalnum isspace isnumeric partition rpartition splitlines zfill ljust "
            "rjust center "                                                                                  # str
            "append extend insert remove pop clear sort reverse copy "                                       # list
            "items values setdefault update popitem "                                                        # dict
            "add discard union intersection difference symmetric_difference issubset issuperset isdisjoint "  # set
            "most_common elements subtract total is_integer args")                     # Counter, float, exceptions
NP_FUNCS = ("array asarray mean median percentile quantile std var sum min max argmin argmax argsort sort unique "
            "where abs round cumsum diff isnan isfinite nanmean nanmedian nanmin nanmax nansum nanpercentile "
            "count_nonzero histogram bincount digitize linspace arange zeros ones sqrt log exp floor ceil minimum "
            "maximum clip corrcoef isclose concatenate stack logical_and logical_or logical_not any all average "
            "searchsorted interp sign")
NP_CONSTS = ("nan", "inf", "pi")
ARRAY_ATTRS = ("tolist mean sum min max argmin argmax argsort sort std var cumsum round shape size ndim reshape "
               "flatten ravel nonzero any all clip copy item prod T astype")
ATTRS = frozenset(" ".join((API_ATTRS, PY_ATTRS, NP_FUNCS, " ".join(NP_CONSTS), ARRAY_ATTRS)).split())
BUILTIN_NAMES = ("len sum min max sorted round abs any all zip enumerate range dict list set tuple str int float bool "
                 "reversed map filter isinstance Exception ValueError KeyError IndexError TypeError ZeroDivisionError")
GLOBALS = ("cv", "np", "Counter", "median")


class LookupTimeout(BaseException):
    """The code's time is up (BaseException: `except Exception` in the code cannot swallow it)."""


# ── before running ───────────────────────────────────────────────────────────────────────────────────────────────
def check(code: Any) -> str | None:
    """Why `code` cannot run (module doc), with its line; None when it may."""
    from src import config
    if not isinstance(code, str) or not code.strip():
        return "the code is empty: write Python that ends with result = <Table>"
    if len(code) > config.CHAT_LOOKUP_CODE_CHARS:
        return f"the code is longer than {config.CHAT_LOOKUP_CODE_CHARS} characters: keep it short"
    try:
        tree = ast.parse(code, FILENAME)
    except SyntaxError as e:
        return f"line {e.lineno}: SyntaxError: {e.msg}"
    except (ValueError, RecursionError, MemoryError) as e:      # a NUL byte (Python 3.11), nesting too deep
        return f"the code cannot be read ({type(e).__name__}): write plain, shallow Python"
    for node in ast.walk(tree):
        why = _refusal(node)
        if why:
            return f"line {getattr(node, 'lineno', '?')}: refused: {why}"
    typed = _typed_number(tree)
    if typed is not None:
        return (f"line {typed.lineno}: refused: {ast.unparse(typed)} is typed into cv.table's rows: every number in a "
                f"table must be computed from the data (len(...), a count, r.hit_t ...); text labels may be written")
    return None


def _typed_number(tree: ast.AST) -> ast.AST | None:
    """The first number (or true / false) written as a bare constant into a cv.table(...) whose rows are a literal
    list, in the call or assigned to the name it passes: it would print as if read from the rounds. Text (a label)
    and None may be written."""
    nodes = list(ast.walk(tree))
    assigned: dict[str, list[ast.AST]] = {}
    for x in nodes:
        if isinstance(x, ast.Assign):
            for t in x.targets:
                if isinstance(t, ast.Name):
                    assigned.setdefault(t.id, []).append(x.value)
    for n in nodes:
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "table"):
            continue
        rows = n.args[1] if len(n.args) > 1 else next((k.value for k in n.keywords if k.arg == "rows"), None)
        written = assigned.get(rows.id, []) if isinstance(rows, ast.Name) else [rows]
        for lit in written:
            for row in lit.elts if isinstance(lit, (ast.List, ast.Tuple)) else []:
                for c in row.elts if isinstance(row, (ast.List, ast.Tuple)) else []:
                    v = c.operand if isinstance(c, ast.UnaryOp) else c
                    if isinstance(v, ast.Constant) and v.value is not None and not isinstance(v.value, str):
                        return c
    return None


def _refusal(node: ast.AST) -> str | None:
    kind = type(node).__name__
    if kind in REFUSED_NODES:
        return REFUSED_NODES[kind]
    if isinstance(node, ast.Name):
        return _name_refusal(node.id)
    if isinstance(node, ast.arg):
        return _name_refusal(node.arg)
    if isinstance(node, ast.keyword):
        return _keyword_refusal(node)
    if isinstance(node, ast.Try) and node.finalbody:
        return "finally is not allowed (it could outlast the time limit): put the clean-up after the try"
    if isinstance(node, ast.FunctionDef) and (node.decorator_list or _name_refusal(node.name)):
        return _name_refusal(node.name) or "a decorator is not allowed"
    if isinstance(node, ast.ExceptHandler):
        return "a bare except is not allowed: write except Exception" if node.type is None else \
            _name_refusal(node.name) if node.name else None
    if isinstance(node, ast.Attribute):
        return _attr_refusal(node)
    return None


def _keyword_refusal(node: ast.keyword) -> str | None:
    """A keyword starting with "_", written out or as a literal key of a ** dict (f(**{"_x": 1}))."""
    if node.arg is not None:
        return f"the keyword {node.arg!r} starts with _" if node.arg.startswith("_") else None
    if isinstance(node.value, ast.Dict):
        for k in node.value.keys:
            if isinstance(k, ast.Constant) and isinstance(k.value, str) and k.value.startswith("_"):
                return f"the keyword {k.value!r} starts with _"
    return None


def _name_refusal(name: str) -> str | None:
    if name in DENIED:
        return f"{name} is not allowed (builtins here: {BUILTIN_NAMES.replace(' ', ', ')})"
    if name.startswith("_") and name != "_":
        return f"the name {name!r} starts with _"
    return None


def _attr_refusal(node: ast.Attribute) -> str | None:
    a = node.attr
    if not isinstance(node.ctx, ast.Load):
        return f"setting or deleting .{a} is not allowed: the API is read-only, build your own dicts and lists"
    if a.startswith("_"):
        return f"the attribute {a!r} starts with _"
    if a in ("format", "format_map"):
        return f".{a} is not allowed: use an f-string"
    if a not in ATTRS:
        return f"the attribute .{a} is not available here (cv, Round and Table attributes, plain str / list / dict " \
               f"methods, np.{{{', '.join(NP_FUNCS.split()[:8])}, ...}})"
    return None


# ── running ──────────────────────────────────────────────────────────────────────────────────────────────────────
_SLOTS: list = [None, 0]        # the semaphore of the lookups running at once, and its size (CHAT_LOOKUP_CONCURRENT)
_SLOTS_LOCK = threading.Lock()
_PATH_RE = re.compile(r"(?<![\w.])(?:[A-Za-z]:[\\/]|/)(?:[^\s'\"/\\]+[\\/])+")


def run(code: str, team_id: str, workspace_root: str, ids: list[str] | None = None) -> list[dict] | dict:
    """The code's results (module doc), ids from `ids` in order (else lookup1, lookup2 ...); {"ok": false, "error"}
    when it is refused, fails or returns no Table."""
    from src.app.analyst import rounds
    why = check(code)
    if why:
        return {"ok": False, "error": why}
    try:
        sources = rounds.prepare(team_id, workspace_root)
    except (FileNotFoundError, ValueError) as e:
        return {"ok": False, "error": _scrub(f"the team's data cannot be read: {e}")}
    return run_prepared(code, sources, ids)


def run_prepared(code: str, sources: dict, ids: list[str] | None = None) -> list[dict] | dict:
    """run() on rounds.prepare's paths (a test's own data). At most CHAT_LOOKUP_CONCURRENT run at once (each is a
    process with its own memory); a further one waits CHAT_LOOKUP_BUSY_WAIT_SEC for a slot, then is refused. An
    error after the program ran (it raised, timed out, returned no good Table) carries "ran": true."""
    from src import config
    why = check(code)
    if why:
        return {"ok": False, "error": why}
    slots = _slots(config.CHAT_LOOKUP_CONCURRENT)
    if not slots.acquire(timeout=config.CHAT_LOOKUP_BUSY_WAIT_SEC):
        return {"ok": False, "error": f"busy: {config.CHAT_LOOKUP_CONCURRENT} lookups are already running; try again "
                                      f"in a moment, or answer with a query"}
    try:
        out = _spawn(code, sources)
    finally:
        slots.release()
    if "error" in out:
        return {"ok": False, "error": _scrub(out["error"]), "ran": True}
    res = _results(code, out.get("tables"), ids, config, sources)
    return res | {"ran": True} if isinstance(res, dict) else res     # ran: the chat counts it as a step (llm._refused)


def _slots(n: int) -> threading.BoundedSemaphore:
    with _SLOTS_LOCK:
        n = max(1, int(n))
        if _SLOTS[1] != n:      # a changed setting: a new semaphore (the running ones release the one they hold)
            _SLOTS[:] = [threading.BoundedSemaphore(n), n]
        return _SLOTS[0]


def _scrub(msg: Any) -> str:
    """An error as the model may read it: no folder of this machine (an absolute path keeps its file name only),
    nothing that is no UTF-8 (a lone surrogate)."""
    text = _PATH_RE.sub("", str(msg))
    return text.encode("utf-8", "replace").decode("utf-8")


def _limits() -> dict:
    from src import config
    return {k: v for k, v in vars(config).items() if k.isupper() and k.startswith(("CHAT_", "CONTROL_", "GAME_"))}


class _MemoryOver(Exception):
    """The parent's watch saw the child hold more than its limit (macOS: no RLIMIT_AS there)."""


def _spawn(code: str, sources: dict) -> dict:
    """The child's answer. It first says "started" (its data loaded, its limits set) within CHAT_LOOKUP_START_SEC;
    from then the code has CHAT_LOOKUP_SEC (the child's own timer) and the parent kills it CHAT_LOOKUP_MARGIN_SEC
    after that (a C call the timer cannot reach)."""
    from src import config
    ctx = multiprocessing.get_context("spawn")
    recv, send = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_child, args=(code, sources, _limits(), send), daemon=True)
    proc.start()
    send.close()
    late = {"error": f"the code ran longer than {config.CHAT_LOOKUP_SEC:g} s and was stopped: do less work (fewer "
                     f"rounds, fewer calls inside loops)"}
    try:
        first = _receive(recv, config.CHAT_LOOKUP_START_SEC, None)
        if first is None:
            return {"error": f"the lookup's process did not start within {config.CHAT_LOOKUP_START_SEC:g} s"}
        if not (isinstance(first, dict) and first.get("started") is True):
            return first if isinstance(first, dict) else {"error": "the code's answer could not be read"}
        watch = _rss_watch(proc.pid, config.CHAT_LOOKUP_MEM_MB, sys.platform)
        out = _receive(recv, config.CHAT_LOOKUP_SEC + config.CHAT_LOOKUP_MARGIN_SEC, watch)
        if out is None:
            return late
        return out if isinstance(out, dict) else {"error": "the code's answer could not be read"}
    except _MemoryOver:
        return {"error": f"MemoryError: the code used more than {config.CHAT_LOOKUP_MEM_MB} MB and was stopped"}
    except EOFError:
        proc.join(1)
        if proc.exitcode is not None and proc.exitcode < 0:     # killed by a signal: a limit of the OS
            return {"error": f"the code's process was stopped (signal {-proc.exitcode}): most likely it used more "
                             f"than {config.CHAT_LOOKUP_MEM_MB} MB or too much CPU; build smaller lists"}
        return {"error": f"the code's process ended without an answer (exit code {proc.exitcode})"}
    except OSError:
        return {"error": "the code's answer is too large: return fewer rows or columns"}
    except (ValueError, UnicodeDecodeError, RecursionError):
        return {"error": "the code's answer could not be read"}
    finally:
        if proc.is_alive():
            proc.kill()
        proc.join(1)
        recv.close()


def _receive(recv: Any, seconds: float, watch: Any) -> Any:
    """The child's next message (JSON), None after `seconds`; `watch()` (when given) checked every
    CHAT_LOOKUP_TIMER_REPEAT_SEC meanwhile, raising _MemoryOver when it says so."""
    from src import config
    deadline = time.monotonic() + seconds
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            return None
        if recv.poll(min(left, config.CHAT_LOOKUP_TIMER_REPEAT_SEC) if watch else left):
            return json.loads(recv.recv_bytes(config.CHAT_LOOKUP_OUT_BYTES).decode("utf-8"))
        if watch and watch():
            raise _MemoryOver()


def _rss_watch(pid: int, mb: int, platform: str) -> Any:
    """On macOS (RLIMIT_AS is not enforced there): a check that the child's resident memory grew by more than `mb`
    since now, with psutil when it is installed; None elsewhere (Linux: RLIMIT_AS; Windows: the job object) and
    without psutil (macOS then has the wall clock and RLIMIT_CPU only)."""
    if platform != "darwin":
        return None
    try:
        import psutil
        proc = psutil.Process(pid)
        limit = proc.memory_info().rss + mb * 2 ** 20
    except Exception:       # noqa: BLE001 -- psutil absent or the child gone: no watch
        return None

    def over() -> bool:
        try:
            return proc.memory_info().rss > limit
        except Exception:   # noqa: BLE001 -- the child ended: its answer (or EOF) comes next
            return False
    return over


def _results(code: str, tables: Any, ids: list[str] | None, config: Any, sources: dict) -> list[dict] | dict:
    from src.app.analyst.table import DEFAULT_TITLE, Table
    from src.app.chat import query_words
    if not isinstance(tables, list) or not tables:
        return {"ok": False, "error": "the code returned no table"}
    if len(tables) > config.CHAT_LOOKUP_TABLES:
        return {"ok": False, "error": f"the code returned more than {config.CHAT_LOOKUP_TABLES} tables"}
    comment = _first_comment(code)
    if comment is not None and len(comment) > config.CHAT_LOOKUP_CELL_CHARS:
        return {"ok": False, "error": f"the code's first comment line is longer than {config.CHAT_LOOKUP_CELL_CHARS} "
                                      f"characters"}
    out = []
    for n, d in enumerate(tables):
        rid = ids[n] if ids and n < len(ids) else f"lookup{n + 1}"
        why = _over_caps(d, config, sources)
        if why:
            return {"ok": False, "error": f"table {n + 1}: {why}"}
        try:
            t = Table.from_payload(d)
        except (TypeError, ValueError) as e:     # TableError is a ValueError, as is any other bad payload
            return {"ok": False, "error": _scrub(f"table {n + 1}: {e}")}
        total = d.get("rows_total") if isinstance(d.get("rows_total"), int) and d["rows_total"] >= len(t) else len(t)
        warns, notes = [], []
        if total > len(t):
            warns.append(f"{total - len(t)} of {total} rows not listed (the first {len(t)} are)")
            notes.append(query_words.not_listed(len(t), total, "rows"))
        res = t.to_result(rid, code, warns, notes, total)
        if res.get("ok") and comment and (n == 0 or not t.title):
            res["title"] = comment
        elif res.get("ok") and len(res["title"]) > config.CHAT_LOOKUP_CELL_CHARS:    # an API title of a long filter
            res["title"] = DEFAULT_TITLE
        out.append(res)
    return out


def _over_caps(d: Any, config: Any, sources: dict) -> str | None:
    """The child's caps checked again by the parent (it trusts nothing the child sent): rows, columns, one key list
    per row, every key one of the team's rounds."""
    from src.app.analyst import rounds
    if not isinstance(d, dict) or "error" in d:
        return None if isinstance(d, dict) else "a table's data is an object"
    rows, cols, keys = d.get("rows"), d.get("columns"), d.get("keys")
    if not isinstance(rows, list) or len(rows) > config.CHAT_LOOKUP_ROWS:
        return f"more than {config.CHAT_LOOKUP_ROWS} rows"
    if not isinstance(cols, list) or len(cols) > config.CHAT_LOOKUP_COLS:
        return f"more than {config.CHAT_LOOKUP_COLS} columns"
    if keys is not None and (not isinstance(keys, list) or len(keys) != len(rows)):
        return "not one key list per row"
    try:
        known = rounds.round_keys(sources)
    except (OSError, ValueError):
        return "the team's round keys cannot be read"
    for ks in keys or []:
        for k in ks if isinstance(ks, list) else [ks]:
            if k is not None and (not isinstance(k, str) or k not in known):    # a list is no key (unhashable)
                return f"{str(k)[:60]!r} is no round key of the team"
    return None


def _first_comment(code: str) -> str | None:
    for line in code.splitlines():
        s = line.strip()
        if s.startswith("#") and s.lstrip("#").strip():
            return s.lstrip("#").strip()
        if s:
            return None
    return None


# ── the child ────────────────────────────────────────────────────────────────────────────────────────────────────
_TIMER_ON = [False]     # the child's timer raises only while this holds (its repeats stop once the code is done)
_JOB: list = []         # Windows: the child's job object, held for its life


def _child(code: str, sources: dict, settings: dict, conn: Any) -> None:
    sys.dont_write_bytecode = True
    try:
        from src import config
        for k, v in settings.items():
            setattr(config, k, v)
        from src.app.analyst import api
        _preload(("src.app.chat.words",))      # the cells' check: imported before the limits
        if _searches(code):                     # the searches' imports are heavy: done before the memory limit
            _preload(("src.app.analyst.similar", "src.app.analyst.profiles"))
        cv = api.load(sources)
        _limit_memory(config.CHAT_LOOKUP_MEM_MB, config.CHAT_LOOKUP_SEC + config.CHAT_LOOKUP_START_SEC)
        conn.send_bytes(json.dumps({"started": True}).encode("utf-8"))
        out = _execute(code, cv, config)
    except LookupTimeout:       # a repeat of the timer between the code's end and its switch-off
        _TIMER_ON[0] = False
        out = {"error": "the code ran too long and was stopped: do less work (fewer rounds, fewer calls inside loops)"}
    except BaseException as e:      # noqa: BLE001 -- whatever happens, the parent gets one line
        _TIMER_ON[0] = False
        out = {"error": f"the lookup could not start ({type(e).__name__}: {_message(e)})"}
    try:
        conn.send_bytes(json.dumps(out, allow_nan=False).encode("utf-8"))
    except (ValueError, TypeError, OSError, RecursionError, UnicodeEncodeError):
        conn.send_bytes(json.dumps({"error": "the code's answer could not be sent"}).encode("utf-8"))
    conn.close()


def _searches(code: str) -> bool:
    """Does the code name a search (cv.similar_rounds / similar_teams)? Read from its syntax tree, where an
    identifier is already NFKC-normalised ("ｓimilar_rounds" is similar_rounds)."""
    try:
        tree = ast.parse(code, FILENAME)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    return any(isinstance(n, ast.Attribute) and n.attr in ("similar_rounds", "similar_teams") for n in ast.walk(tree))


def _preload(modules: tuple[str, ...]) -> None:
    import importlib
    for m in modules:
        try:
            importlib.import_module(m)
        except ImportError:
            pass        # absent: the API's call says so


def _limit_memory(mb: int, cpu_sec: float) -> None:
    """RLIMIT_AS = what the process maps now + mb (Linux: /proc; elsewhere twice mb), RLIMIT_CPU a backstop. Windows
    has no `resource`: a job object instead (_limit_memory_windows). macOS may ignore RLIMIT_AS: the parent watches
    the child's memory there (_rss_watch)."""
    if sys.platform == "win32":
        _limit_memory_windows(mb)
        return
    try:
        import resource
    except ImportError:
        return
    try:
        with open("/proc/self/statm") as f:
            now = int(f.read().split()[0]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, AttributeError):
        now = mb * 2 ** 20
    for what, value in ((resource.RLIMIT_AS, now + mb * 2 ** 20), (resource.RLIMIT_CPU, int(cpu_sec) + 1)):
        try:
            hard = resource.getrlimit(what)[1]
            resource.setrlimit(what, (value if hard == resource.RLIM_INFINITY else min(value, hard), hard))
        except (ValueError, OSError):
            pass        # macOS refuses RLIMIT_AS on some versions: the parent's watch and the wall clock still hold


# Windows job objects (winnt.h): JobObjectExtendedLimitInformation and its limit flags
JOB_INFO_EXTENDED = 9
JOB_LIMIT_ACTIVE_PROCESS = 0x00000008
JOB_LIMIT_PROCESS_MEMORY = 0x00000100
JOB_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000


def _job_structs() -> tuple:
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION (with JOBOBJECT_BASIC_LIMIT_INFORMATION and IO_COUNTERS) and
    PROCESS_MEMORY_COUNTERS_EX as ctypes structures, field by field as winnt.h / psapi.h declare them (LARGE_INTEGER
    int64, DWORD uint32, SIZE_T and ULONG_PTR size_t, ULONGLONG uint64): 144 and 80 bytes on 64-bit Windows."""
    import ctypes
    from ctypes import c_int64, c_size_t, c_uint32, c_uint64

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", c_int64), ("PerJobUserTimeLimit", c_int64), ("LimitFlags", c_uint32),
                    ("MinimumWorkingSetSize", c_size_t), ("MaximumWorkingSetSize", c_size_t),
                    ("ActiveProcessLimit", c_uint32), ("Affinity", c_size_t), ("PriorityClass", c_uint32),
                    ("SchedulingClass", c_uint32)]

    class IoCounters(ctypes.Structure):
        _fields_ = [(n, c_uint64) for n in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                                            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", IoCounters), ("ProcessMemoryLimit", c_size_t),
                    ("JobMemoryLimit", c_size_t), ("PeakProcessMemoryUsed", c_size_t), ("PeakJobMemoryUsed", c_size_t)]

    class MemoryCounters(ctypes.Structure):
        _fields_ = [("cb", c_uint32), ("PageFaultCount", c_uint32)] + [
            (n, c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                    "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
                                    "PagefileUsage", "PeakPagefileUsage", "PrivateUsage")]
    return Extended, MemoryCounters


def _job_limits(extended: Any, limit_bytes: int) -> Any:
    """The job's limits: committed memory per process `limit_bytes` (an allocation past it fails: MemoryError), one
    process (the code cannot start another), and the process killed when the job's last handle closes."""
    info = extended()
    info.BasicLimitInformation.LimitFlags = (JOB_LIMIT_PROCESS_MEMORY | JOB_LIMIT_ACTIVE_PROCESS
                                             | JOB_LIMIT_KILL_ON_JOB_CLOSE)
    info.BasicLimitInformation.ActiveProcessLimit = 1
    info.ProcessMemoryLimit = limit_bytes
    return info


def _limit_memory_windows(mb: int, kernel32: Any = None) -> bool:
    """Put the child in a job object of its own with _job_limits(its private bytes now + mb). True when the limit
    holds; False when an API call failed (the wall clock is then the only limit). `kernel32` for a test."""
    import ctypes
    from ctypes import c_int, c_uint32, c_void_p, c_wchar_p
    k = kernel32 if kernel32 is not None else ctypes.WinDLL("kernel32", use_last_error=True)
    extended, counters = _job_structs()
    for fn, args, res in (("GetCurrentProcess", [], c_void_p), ("CreateJobObjectW", [c_void_p, c_wchar_p], c_void_p),
                          ("SetInformationJobObject", [c_void_p, c_int, c_void_p, c_uint32], c_int),
                          ("AssignProcessToJobObject", [c_void_p, c_void_p], c_int),
                          ("K32GetProcessMemoryInfo", [c_void_p, c_void_p, c_uint32], c_int)):
        f = getattr(k, fn)
        f.argtypes, f.restype = args, res
    me = k.GetCurrentProcess()
    mem = counters()
    mem.cb = ctypes.sizeof(counters)
    now = mem.PrivateUsage if k.K32GetProcessMemoryInfo(me, ctypes.byref(mem), mem.cb) else mb * 2 ** 20
    info = _job_limits(extended, now + mb * 2 ** 20)
    job = k.CreateJobObjectW(None, None)
    if not job or not k.SetInformationJobObject(job, JOB_INFO_EXTENDED, ctypes.byref(info), ctypes.sizeof(info)) \
            or not k.AssignProcessToJobObject(job, me):
        return False
    _JOB.append(job)        # never closed: closing the last handle would kill the child (KILL_ON_JOB_CLOSE)
    return True


def _namespace(cv: Any) -> dict:
    import builtins
    import statistics
    from collections import Counter

    import numpy
    safe = {n: getattr(builtins, n) for n in BUILTIN_NAMES.split()}
    proxy = type("np", (), {})()
    for n in NP_FUNCS.split() + list(NP_CONSTS):
        setattr(proxy, n, getattr(numpy, n))
    return {"__builtins__": safe, "cv": cv, "np": proxy, "Counter": Counter, "median": statistics.median}


def _late(config: Any) -> str:
    return (f"the code ran longer than {config.CHAT_LOOKUP_SEC:g} s and was stopped: do less work (fewer rounds, "
            f"fewer calls inside loops)")


def _execute(code: str, cv: Any, config: Any) -> dict:
    """Run the checked code in the restricted namespace, then check what it returned, all under the timer (it fires
    after CHAT_LOOKUP_SEC and again every CHAT_LOOKUP_TIMER_REPEAT_SEC until switched off, so nothing the code does
    can swallow it); {"tables": [payload]} or {"error": "line N: ..."}."""
    import signal
    why = check(code)       # again: the child trusts nothing it was sent
    if why:
        return {"error": why}
    ns = _namespace(cv)
    timer = hasattr(signal, "setitimer")
    if timer:
        def _up(signum: int, frame: Any) -> None:
            if _TIMER_ON[0]:
                raise LookupTimeout()
        signal.signal(signal.SIGALRM, _up)
        _TIMER_ON[0] = True
        signal.setitimer(signal.ITIMER_REAL, config.CHAT_LOOKUP_SEC, config.CHAT_LOOKUP_TIMER_REPEAT_SEC)
    try:
        return _run(code, ns, cv, config)
    except LookupTimeout:
        return {"error": _late(config)}
    finally:
        _TIMER_ON[0] = False
        if timer:
            signal.setitimer(signal.ITIMER_REAL, 0)


def _run(code: str, ns: dict, cv: Any, config: Any) -> dict:
    try:
        exec(compile(code, FILENAME, "exec", dont_inherit=True), ns)   # noqa: S102 -- checked code, restricted globals
        return _collect(ns, cv, config, _first_comment(code))
    except LookupTimeout:
        return {"error": f"{_where()}{_late(config)}"}
    except MemoryError:
        return {"error": f"{_where()}MemoryError: the code used more than {config.CHAT_LOOKUP_MEM_MB} MB"}
    except RecursionError:
        return {"error": f"{_where()}RecursionError: a function calls itself without end"}
    except Exception as e:      # noqa: BLE001 -- the model reads the error and fixes its code
        return {"error": f"{_where()}{type(e).__name__}: {_message(e)}"}


def _where() -> str:
    """"line N: " of the code's own deepest frame in the exception being handled."""
    tb = sys.exc_info()[2]
    line = None
    for fr in traceback.extract_tb(tb):
        if fr.filename == FILENAME:
            line = fr.lineno
    return f"line {line}: " if line else ""


def _message(e: BaseException) -> str:
    try:
        msg = str(e)
    except Exception:       # noqa: BLE001 -- str() of what the code raised can itself fail (a 5000-digit number)
        msg = "(its message could not be printed)"
    if isinstance(e, NameError):
        msg += f" (available: {', '.join(GLOBALS)} and the builtins {BUILTIN_NAMES.replace(' ', ', ')})"
    return msg[:600]


_TITLE_IDIOM = re.compile(r"\bone\s+(?:by\s+one|at\s+a\s+time)\b", re.IGNORECASE)


def _collect(ns: dict, cv: Any, config: Any, comment: str | None = None) -> dict:
    """`result` as table payloads, cut and checked (module doc); `comment` (the code's first comment line, a title)
    checked as cv.table's titles are."""
    from src.app.analyst.table import Table
    if "result" not in ns:
        return {"error": "the code must end with result = <Table> (cv.table(...), or a table an API call returned)"}
    res = ns["result"]
    tables = [res] if isinstance(res, Table) else list(res) if isinstance(res, (list, tuple)) else None
    if not tables or not all(isinstance(t, Table) for t in tables):
        return {"error": "result must be a Table (cv.table(columns, rows, keys=...) or a table an API call returned) "
                         f"or a list of at most {config.CHAT_LOOKUP_TABLES} Tables"}
    if len(tables) > config.CHAT_LOOKUP_TABLES:
        return {"error": f"result holds {len(tables)} tables: at most {config.CHAT_LOOKUP_TABLES}"}
    # "each", "one by one", "one at a time" say how the rows are cut, not a number: a title may hold them
    why = cv.check_title(_TITLE_IDIOM.sub("each", comment) if comment else comment,
                         "the title (the code's first comment line)")
    if why:
        return {"error": why}
    out = []
    for n, t in enumerate(tables, 1):
        if t.error:
            out.append(t.payload())
            continue
        if len(t.columns) > config.CHAT_LOOKUP_COLS:
            return {"error": f"table {n} has {len(t.columns)} columns: at most {config.CHAT_LOOKUP_COLS}"}
        why = cv.check_cells(t)
        if why:
            return {"error": f"table {n}, {why}"}
        d = t.payload()
        d["rows"], d["keys"] = d["rows"][:config.CHAT_LOOKUP_ROWS], d["keys"][:config.CHAT_LOOKUP_ROWS]
        out.append(d)
    return {"tables": out}
