"""Processes and file locks: who is alive, since when, running what, holding which lock.
Every OS difference lives here.

A PID alone does not identify a process because the OS reuses it, so callers compare
the start time with what the tool recorded. Checked on macOS only; the Linux and
Windows branches are untested on real machines.
"""

from __future__ import annotations

import contextlib
import os
import re
import select
import signal
import struct
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259
_ERROR_ACCESS_DENIED = 5
_FILETIME_UNIX_EPOCH = 116_444_736_000_000_000  # 100 ns ticks from 1601 to 1970
_PS_TIMEOUT_SECONDS = 5
_LSOF_TIMEOUT_SECONDS = 5
_DARWIN_FLOCK = "qqihh"  # l_start, l_len, l_pid, l_type, l_whence
START_TOLERANCE_SECONDS = 2  # ``ps`` prints whole seconds
# Windows has no request to end: ``os.kill`` cuts the process off there.
CAN_ASK_TO_END = sys.platform != "win32"


def probe(pids: Iterable[int]) -> dict[int, float | None]:
    """The live processes among ``pids``, each with its start time in epoch seconds.

    A dead PID is absent, also when its parent has not collected it yet (a zombie).
    ``None`` means alive with an unknown start time.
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
            ["ps", "-o", "pid=,stat=,lstart=", "-p", ",".join(map(str, sorted(pids | {canary})))],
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
        head, stat, tail = [*line.split(None, 2), "", "", ""][:3]
        if head.isdigit() and not stat.startswith("Z"):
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


def started_before(started: float | None, recorded: float) -> bool:
    """Could the process have written a record of that time? ``True`` when unknown.

    ``False`` means the PID was reused: the process is younger than the record.
    """
    return started is None or started <= recorded + START_TOLERANCE_SECONDS


def command_lines(pids: Iterable[int]) -> dict[int, list[str]]:
    """The arguments of each process, split at spaces (``ps`` drops the quoting).

    They can contain a prompt: use them to classify a process, never print them.
    A process whose command line cannot be read is absent (always so on Windows).
    """
    wanted = sorted({pid for pid in pids if pid > 0})
    if not wanted or sys.platform == "win32":
        return {}
    try:
        result = subprocess.run(
            ["ps", "-ww", "-o", "pid=,args=", "-p", ",".join(map(str, wanted))],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=_PS_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    found = {}
    for line in result.stdout.splitlines():
        head, _, tail = line.strip().partition(" ")
        if head.isdigit() and tail.strip():
            found[int(head)] = tail.split()
    return found


# ---------------------------------------------------------------- family and ending


@dataclass(frozen=True)
class Process:
    parent: int
    started: float | None
    program: str  # without the arguments: they can contain a prompt


def table() -> dict[int, Process] | None:
    """Every process of this machine. ``None`` when it cannot be read (always on Windows)."""
    if sys.platform == "win32":
        return None
    try:
        output = subprocess.run(
            ["ps", "-A", "-o", "pid=,ppid=,stat=,lstart=,comm="],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=_PS_TIMEOUT_SECONDS,
            check=False,
            env={**os.environ, "LC_ALL": "C"},
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    found = {}
    for line in output.splitlines():
        fields = line.split(None, 8)  # lstart is five words
        if len(fields) == 9 and not fields[2].startswith("Z"):
            started = _parse_lstart(" ".join(fields[3:8]))
            found[int(fields[0])] = Process(int(fields[1]), started, os.path.basename(fields[8]))
    return found if os.getpid() in found else None


def ancestors(pid: int, processes: Mapping[int, Process]) -> set[int]:
    found: set[int] = set()
    while pid in processes and (pid := processes[pid].parent) not in found:
        found.add(pid)
    return found


def descendants(pid: int, processes: Mapping[int, Process]) -> set[int]:
    children: dict[int, list[int]] = {}
    for child, info in processes.items():
        children.setdefault(info.parent, []).append(child)
    found: set[int] = set()
    waiting = [pid]
    while waiting:
        new = set(children.get(waiting.pop(), ())) - found - {pid}
        found |= new
        waiting.extend(new)
    return found


def still_running(started: Mapping[int, float | None]) -> set[int]:
    """Which of these processes (PID and start time) have not ended. A reused PID has."""
    return {
        pid
        for pid, now in probe(started).items()
        if (then := started[pid]) is None
        or now is None
        or abs(now - then) <= START_TOLERANCE_SECONDS
    }


def ask_to_end(pid: int) -> None:
    """Send ``SIGTERM``. Nothing in this package uses a stronger signal."""
    if not CAN_ASK_TO_END:
        raise OSError("this operating system can only cut a process off")
    if pid <= 1:  # 0 and below address whole process groups
        raise ValueError(f"not the PID of a session: {pid}")
    os.kill(pid, signal.SIGTERM)


# ---------------------------------------------------------------- a screen of our own

_SCREEN_SIZE = (40, 140)  # rows, columns
_SCREEN_END_SECONDS = 5.0
_ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|.)", re.DOTALL)


def run_on_screen(
    arguments: Sequence[str],
    *,
    cwd: str,
    env: Mapping[str, str],
    until: Callable[[], bool],
    timeout: float,
) -> tuple[bool, str]:
    """Run a program that insists on a terminal until ``until()`` holds, then end it.

    Returns whether it held in time, and what the program had printed.
    """
    if sys.platform == "win32":
        raise OSError("not possible on this operating system")
    import fcntl
    import pty
    import termios

    pid, screen = pty.fork()
    if pid == 0:
        try:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", *_SCREEN_SIZE, 0, 0))
            os.chdir(cwd)
            os.execvpe(arguments[0], list(arguments), {**env, "TERM": "xterm-256color"})
        finally:
            os._exit(127)
    printed = b""
    held = False
    try:
        deadline = time.monotonic() + timeout
        while not (held := until()) and time.monotonic() < deadline:
            # Unread output would block the program.
            if select.select([screen], [], [], 0.1)[0]:
                try:
                    chunk = os.read(screen, 65536)
                except OSError:  # how Linux says that it has ended
                    chunk = b""
                if not chunk:
                    held = until()
                    break
                printed += chunk
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGTERM)
        # Before waiting: a program with output nobody reads never finishes ending.
        os.close(screen)
        deadline = time.monotonic() + _SCREEN_END_SECONDS
        while os.waitpid(pid, os.WNOHANG)[0] == 0 and time.monotonic() < deadline:
            time.sleep(0.05)
    return held, _ESCAPES.sub(" ", printed.decode("utf-8", "replace"))


# ---------------------------------------------------------------- file locks


@contextlib.contextmanager
def try_lock(path: Path) -> Iterator[bool]:
    """Take the lock that the ``agent_sessions`` hook uses, without waiting for it.

    Only for the hook's own registry. The locks of the tools are never taken.
    """
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        yield False
        return
    try:
        yield _lock_now(fd)
    finally:
        os.close(fd)  # releases the lock too


def _lock_now(fd: int) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def held_locks(paths: Iterable[Path]) -> dict[Path, int | None] | None:
    """The files among ``paths`` that some process has locked with ``flock``, with its PID.

    The PID is ``None`` when it is not certain. Only asks: taking a lock to test it would
    get in the way of its owner. ``None`` when this OS gives no way to ask.
    """
    wanted = list(paths)
    if sys.platform == "darwin":
        held = [path for path in wanted if _darwin_is_locked(path)]
        return _darwin_holders(held)
    if sys.platform == "linux":
        return _linux_locks(wanted)
    return None


def _darwin_is_locked(path: Path) -> bool:
    """``F_GETLK`` also reports ``flock`` locks on macOS (not on Linux)."""
    import fcntl

    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return False
    try:
        query = struct.pack(_DARWIN_FLOCK, 0, 0, 0, fcntl.F_WRLCK, 0)
        answer = struct.unpack(_DARWIN_FLOCK, fcntl.fcntl(fd, fcntl.F_GETLK, query))
        return answer[3] != fcntl.F_UNLCK
    except OSError:
        return False
    finally:
        os.close(fd)


# ``lsof`` takes 0.1 s or more, so --watch asks again only when the locks or their
# holders have changed: (locked files, holders, start times of the holders).
_holders_cache: tuple[frozenset[Path], dict[Path, int | None], dict[int, float | None]] | None = (
    None
)


def forget_holders() -> None:
    """Make the next ``held_locks`` ask again who holds them."""
    global _holders_cache
    _holders_cache = None


def _darwin_holders(held: list[Path]) -> dict[Path, int | None]:
    global _holders_cache
    if not held:
        return {}
    key = frozenset(held)
    if _holders_cache is not None and _holders_cache[0] == key:
        _, holders, started = _holders_cache
        if probe(started) == started:
            return dict(holders)
    holders = _lsof_holders(held)
    _holders_cache = None
    if None not in holders.values():
        started = probe(pid for pid in holders.values() if pid is not None)
        _holders_cache = (key, holders, started)
    return dict(holders)


def _lsof_holders(held: list[Path]) -> dict[Path, int | None]:
    openers: dict[str, set[int]] = {}
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        output = subprocess.run(
            ["lsof", "-Fpn", "--", *map(str, held)],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=_LSOF_TIMEOUT_SECONDS,
            check=False,
        ).stdout
        pid = 0
        for line in output.splitlines():
            if line.startswith("p") and line[1:].isdigit():
                pid = int(line[1:])
            elif line.startswith("n"):
                openers.setdefault(os.path.realpath(line[1:]), set()).add(pid)
    result: dict[Path, int | None] = {}
    for path in held:
        pids = openers.get(os.path.realpath(path), set())
        # Having the file open is not holding the lock, so several openers prove nothing.
        result[path] = next(iter(pids)) if len(pids) == 1 else None
    return result


def _linux_locks(paths: list[Path]) -> dict[Path, int | None] | None:
    """``/proc/locks``: ``1: FLOCK  ADVISORY  WRITE 4242 08:01:131090 0 EOF``."""
    try:
        text = Path("/proc/locks").read_text(encoding="ascii", errors="replace")
    except OSError:
        return None
    owners: dict[tuple[int, int, int], int | None] = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 6 or fields[1] != "FLOCK":  # "->" marks a waiting process
            continue
        try:
            major, minor, inode = fields[5].split(":")
            pid = int(fields[4])
            owners[int(major, 16), int(minor, 16), int(inode)] = pid if pid > 0 else None
        except ValueError:
            continue
    held = {}
    for path in paths:
        try:
            info = path.stat()
        except OSError:
            continue
        key = (os.major(info.st_dev), os.minor(info.st_dev), info.st_ino)
        if key in owners:
            held[path] = owners[key]
    return held
