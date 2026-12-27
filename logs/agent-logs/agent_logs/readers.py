"""Low-level, read-only readers: streaming JSON Lines, JSON files, SQLite.

Nothing here writes next to the source files: SQLite databases are read from a copy.
"""

from __future__ import annotations

import contextlib
import errno
import json
import shutil
import signal
import sqlite3
import tempfile
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

_COPY_ATTEMPTS = 5


def iter_jsonl(
    path: Path,
    *,
    skip_if_contains: Iterable[str] = (),
    only_if_contains: Iterable[str] = (),
    max_line_bytes: int | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield JSON objects line by line. Broken lines (e.g. a half-written last line)
    and non-object lines are skipped. Lines containing any ``skip_if_contains``
    substring are dropped before parsing (cheap filter for huge record types), and so
    are lines containing none of ``only_if_contains`` when that is given."""
    skips = tuple(skip_if_contains)
    needles = tuple(only_if_contains)
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.strip():
                continue
            if max_line_bytes is not None and len(line) > max_line_bytes:
                continue
            if skips and any(s in line for s in skips):
                continue
            if needles and not any(s in line for s in needles):
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                yield obj


def read_json(path: Path) -> Any:
    """Parse a whole JSON file; ``None`` when missing or broken."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return None


def _copy_state(src: Path) -> tuple:
    """Changes when a copy made meanwhile may mix two states of the database. Rows appended to
    the WAL do no harm. A checkpoint (it writes the database) and a restarted WAL (it gets a new
    header) do."""
    st = src.stat()
    try:
        with open(f"{src}-wal", "rb") as fh:
            header = fh.read(32)
    except FileNotFoundError:
        header = b""
    return st.st_ino, st.st_size, st.st_mtime_ns, header


def _copy_sqlite(path: Path, folder: Path) -> Path:
    src = Path(path).resolve()  # SQLite keeps the -wal next to the real file
    dst = folder / "copy.db"
    for attempt in range(_COPY_ATTEMPTS):
        if attempt:
            time.sleep(0.05 * attempt)
        try:
            before = _copy_state(src)
            shutil.copyfile(src, dst)
            for suffix in ("-wal", "-journal"):  # SQLite makes the -shm again from the -wal
                side = Path(f"{dst}{suffix}")
                side.unlink(missing_ok=True)
                with contextlib.suppress(FileNotFoundError):
                    shutil.copyfile(f"{src}{suffix}", side)
            if _copy_state(src) == before:
                return dst
        except OSError as exc:
            # The name of the copy differs every time, and so would the signature of the warning.
            raise OSError(exc.errno, exc.strerror, str(path)) from None
    raise OSError(errno.EBUSY, "the database kept changing while it was copied", str(path))


class _Snapshots:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.copies: dict[Path, Path] = {}

    def get(self, path: Path) -> Path:
        if path not in self.copies:
            self.copies[path] = _copy_sqlite(path, Path(tempfile.mkdtemp(dir=self.folder)))
        return self.copies[path]


_snapshots: _Snapshots | None = None


@contextmanager
def snapshots() -> Iterator[None]:
    """Until the end of the block, ``open_sqlite(..., shared=True)`` copies a database only once.
    One run of a command is one block, so it reads one state of the database throughout."""
    global _snapshots
    outer = _snapshots
    with _temp_dir() as tmp:
        _snapshots = _Snapshots(tmp)
        try:
            yield
        finally:
            _snapshots = outer


@contextmanager
def clean_exit() -> Iterator[None]:
    """Let a scheduler or a closed terminal stop the run without leaving conversations in
    temporary files."""

    def stop(number, _frame):
        raise SystemExit(128 + number)

    numbers = [getattr(signal, n) for n in ("SIGTERM", "SIGHUP") if hasattr(signal, n)]
    # One that is ignored (nohup) stays ignored.
    numbers = [n for n in numbers if signal.getsignal(n) == signal.SIG_DFL]
    for n in numbers:
        signal.signal(n, stop)
    try:
        yield
    finally:
        for n in numbers:
            signal.signal(n, signal.SIG_DFL)


@contextmanager
def _temp_dir() -> Iterator[Path]:
    # Only this user can open the folder. A connection a generator still holds would keep
    # Windows from deleting the file.
    with tempfile.TemporaryDirectory(prefix="agent-logs-", ignore_cleanup_errors=True) as tmp:
        yield Path(tmp)


@contextmanager
def open_sqlite(path: Path, *, shared: bool = False) -> Iterator[sqlite3.Connection]:
    """Open a temporary copy of a SQLite database, with the rows still in its WAL.

    The original is never opened: even ``mode=ro`` leaves ``-wal`` / ``-shm`` files next to a
    WAL database that no other process has open. ``shared`` keeps the copy for the next call
    within ``snapshots()``: for a large database that is opened once per session."""
    with contextlib.ExitStack() as stack:
        if shared and _snapshots is not None:
            copy = _snapshots.get(Path(path))
        else:
            copy = _copy_sqlite(path, stack.enter_context(_temp_dir()))
        conn = sqlite3.connect(copy)
        stack.callback(conn.close)
        conn.row_factory = sqlite3.Row
        yield conn


def table_names(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def text_of(value: Any, *, limit: int | None = None) -> str | None:
    """Flatten common content shapes (str / list of blocks / dict) into plain text."""
    if value is None:
        return None
    if isinstance(value, str):
        out = value
    elif isinstance(value, list):
        parts = [text_of(v) for v in value]
        out = "\n".join(p for p in parts if p)
    elif isinstance(value, dict):
        for key in ("text", "content", "output", "thinking", "message", "value"):
            if key in value and value[key] is not None:
                return text_of(value[key], limit=limit)
        out = json.dumps(value, ensure_ascii=False)
    else:
        out = str(value)
    if limit is not None and len(out) > limit:
        out = out[:limit]
    return out or None


def dumps_compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
