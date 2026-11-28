"""Where a scheduled run spends its time: one line per step in runs/trace.log (time, pid, mode, step, detail).

11/18: the 19:30 evening run started at 19:30:30 and left nothing until its browser launch at 21:18, so where it waited
could not be told. Only main() turns the trace on, so tests and ad-hoc scripts that call a round directly write nothing;
a trace that cannot be written never stops the run."""
import os
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

from agent.timeutil import TPE, iso, now_tpe

_file: Path | None = None
_mode = ""


def process_created() -> datetime | None:
    """When Windows created this process: a late time means the task or the interpreter waited, not our code."""
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        times = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(k32.GetCurrentProcess(), *(ctypes.byref(t) for t in times)):
            return None
        ticks = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime        # 100 ns since 1601-01-01 UTC
        return datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=ticks // 10)
    except (AttributeError, OSError):                                              # not Windows
        return None


def start(file: Path, mode: str) -> None:
    global _file, _mode
    _file, _mode = Path(file), mode
    created = process_created()
    mark("start", (f"process created {created.astimezone(TPE):%H:%M:%S}, " if created else "") + f"main {now_tpe():%H:%M:%S}")


def stop() -> None:
    global _file
    _file = None


def mark(step: str, detail: str = "") -> None:
    if _file is None:
        return
    try:
        with open(_file, "a", encoding="utf-8") as f:
            f.write(f"{iso(now_tpe())}\t{os.getpid()}\t{_mode}\t{step}\t{detail}\n")
    except OSError:
        pass


@contextmanager
def span(step: str) -> Iterator[None]:
    """A start line, then how long it took, or how long until it failed: a start with no end is where a run hung."""
    t0 = time.monotonic()
    mark(step, "start")
    try:
        yield
    except BaseException as e:
        mark(step, f"failed after {time.monotonic() - t0:.1f}s: {type(e).__name__}")
        raise
    mark(step, f"done {time.monotonic() - t0:.1f}s")
