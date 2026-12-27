"""Which processes are alive, and when they started. Every OS difference lives here.

A PID alone does not identify a process because the OS reuses it, so callers compare
the start time with what the tool recorded. Checked on macOS only; the Linux and
Windows branches are untested on real machines.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterable
from datetime import datetime

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259
_ERROR_ACCESS_DENIED = 5
_FILETIME_UNIX_EPOCH = 116_444_736_000_000_000  # 100 ns ticks from 1601 to 1970
_PS_TIMEOUT_SECONDS = 5


def probe(pids: Iterable[int]) -> dict[int, float | None]:
    """The live processes among ``pids``, each with its start time in epoch seconds.

    A dead PID is absent. ``None`` means alive with an unknown start time.
    """
    wanted = {pid for pid in pids if pid > 0}
    if not wanted:
        return {}
    if sys.platform == "win32":
        found = {pid: _windows_probe(pid) for pid in wanted}
        return {pid: start for pid, (alive, start) in found.items() if alive}
    started = _ps_start_times(wanted)
    if started is None:
        return {pid: None for pid in wanted if _posix_alive(pid)}
    return started


def _ps_start_times(pids: set[int]) -> dict[int, float | None] | None:
    """Ask ``ps`` once for every PID. ``None`` when ``ps`` cannot be used.

    ``ps`` exits non-zero as soon as one PID is gone, so the exit code says nothing.
    Our own PID is added as a canary: if it is missing, the answer is not usable.
    """
    canary = os.getpid()
    try:
        result = subprocess.run(
            ["ps", "-o", "pid=,lstart=", "-p", ",".join(map(str, sorted(pids | {canary})))],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=_PS_TIMEOUT_SECONDS,
            check=False,
            # lstart is written in the user's language otherwise
            env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    started: dict[int, float | None] = {}
    for line in result.stdout.splitlines():
        head, _, tail = line.strip().partition(" ")
        if head.isdigit():
            started[int(head)] = _parse_lstart(tail)
    if canary not in started:
        return None
    return {pid: start for pid, start in started.items() if pid in pids}


def _parse_lstart(text: str) -> float | None:
    """``Sun Dec 27 13:50:31 2026``, in local time."""
    try:
        return datetime.strptime(" ".join(text.split()), "%a %b %d %H:%M:%S %Y").timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _posix_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False
    return True


def _windows_probe(pid: int) -> tuple[bool, float | None]:
    """``(alive, start time)``. ``os.kill(pid, 0)`` would terminate the process on Windows."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.GetProcessTimes.argtypes = (
        wintypes.HANDLE,
        *[ctypes.POINTER(wintypes.FILETIME)] * 4,
    )
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ctypes.get_last_error() == _ERROR_ACCESS_DENIED, None
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False, None
        if code.value != _STILL_ACTIVE:
            return False, None
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return True, None
        ticks = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        return True, (ticks - _FILETIME_UNIX_EPOCH) / 10_000_000
    finally:
        kernel32.CloseHandle(handle)
