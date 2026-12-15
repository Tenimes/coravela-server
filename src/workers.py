"""Process pools for work whose pieces do not depend on each other (one demo, one player, one match left out): the
one way the code spreads such loops over the machine's cores. Windows-safe (spawn on every platform), and a worker
sees the parent's config exactly (slider overrides and command-line switches included: config values are copied in).

Results are the same for any worker count: each piece is computed as it would be one at a time (its own seeds, no
shared state) and the results come back in the pieces' order.

Who decides how many: `step_workers()` is what a builder's own loops may use, CORAVELA_STEP_WORKERS from the
environment (the app's job runner sets it for each step it starts; a builder run by hand, or a worker of a pool, gets
1: everything one at a time, no pool in a pool)."""
from __future__ import annotations

import multiprocessing
import os
from typing import Callable

from src import config

ENV = "CORAVELA_STEP_WORKERS"
_SHARED: dict = {}


def step_workers(jobs: int | None = None) -> int:
    """Processes a builder's loop may use: CORAVELA_STEP_WORKERS (default 1), never more than `jobs`."""
    try:
        n = int(os.environ.get(ENV, "1"))
    except ValueError:
        n = 1
    return max(1, min(n, jobs) if jobs is not None else n)


def shared() -> dict:
    """In a worker: the `shared` dict `run_map` was given (sent once per worker, not once per piece)."""
    return _SHARED


def _config_values() -> dict:
    return {k: v for k, v in vars(config).items() if k.isupper() and not callable(v)}


def _init(values: dict, data: dict) -> None:
    os.environ[ENV] = "1"                       # no pool inside a worker
    for k, v in values.items():
        setattr(config, k, v)
    _SHARED.clear()
    _SHARED.update(data)


def run_map(fn: Callable, items: list, n: int, shared_data: dict | None = None) -> list:
    """[fn(x) for x in items] in that order, over n spawned processes (in this process when n or the items are 1).
    `fn` is a module-level function; `shared_data` reaches every piece through `shared()`."""
    n = max(1, min(n, len(items)))
    if n == 1:
        saved = dict(_SHARED)
        _SHARED.clear()
        _SHARED.update(shared_data or {})
        try:
            return [fn(x) for x in items]
        finally:
            _SHARED.clear()
            _SHARED.update(saved)
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(n, initializer=_init, initargs=(_config_values(), shared_data or {})) as pool:
        return pool.map(fn, items, chunksize=1)
