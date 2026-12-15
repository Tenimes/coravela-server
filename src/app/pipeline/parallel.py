"""How much of a job runs at once: the worker count (config.APP_PIPELINE_WORKERS, 0 = this machine's cores, capped by
its memory at APP_PIPELINE_WORKER_GB each). The pools themselves are src/workers.py's.

Every result is the same for any worker count: a worker only does work that does not depend on the others (one demo,
one match left out, one step whose inputs are ready), and the results are put back in their fixed order."""
from __future__ import annotations

import ctypes
import os
import sys

from src import config


def memory_gb() -> float | None:
    """The machine's physical memory in GB (None when it cannot be read)."""
    try:
        if sys.platform == "win32":
            class _Status(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            status = _Status()
            status.dwLength = ctypes.sizeof(_Status)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return status.ullTotalPhys / 1e9
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except (AttributeError, ValueError, OSError):
        return None


def workers(jobs: int | None = None) -> int:
    """Processes to run at once: APP_PIPELINE_WORKERS, or (0) the cores, at most one per APP_PIPELINE_WORKER_GB of
    memory; never more than `jobs` (the work there is), never fewer than 1."""
    n = int(config.APP_PIPELINE_WORKERS)
    if n <= 0:
        n = os.cpu_count() or 1
        gb = memory_gb()
        if gb:
            n = min(n, int(gb // config.APP_PIPELINE_WORKER_GB))
    if jobs is not None:
        n = min(n, jobs)
    return max(1, n)
