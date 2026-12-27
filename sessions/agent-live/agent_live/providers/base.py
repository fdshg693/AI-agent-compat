"""Provider contract: one tool's source of open sessions.

``sessions()`` returns the sessions that are open now, idle ones included, without
filtering. A provider

- only reads: it never writes to, starts or stops anything of the tool,
- never opens credential files and never reads conversation text; where state and
  conversation share a file, only the state records in it are parsed,
- checks that the process (or lock) behind a record is really alive,
- says with ``pid_shared`` whether other sessions live in the same process: ``False`` only
  when that is certain, because stopping relies on it. A session's own subagents do not
  count, but a subagent itself always shares,
- sets ``parent_id`` on subagents, and leaves out those that are over,
- reports what it cannot read with ``warn`` and carries on.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from agent_live.model import Session


class Provider:
    name: str = ""

    def __init__(self) -> None:
        self.warnings: list[str] = []

    def warn(self, message: str) -> None:
        self.warnings.append(f"{self.name}: {message}")

    def sessions(self) -> list[Session]:
        raise NotImplementedError

    def idle_note(self) -> str | None:
        """Said when idle sessions are asked for and this tool cannot tell which are open."""
        return None


def home() -> Path:
    """``AGENT_LIVE_HOME`` replaces the user home for every provider."""
    env = os.environ.get("AGENT_LIVE_HOME")
    return Path(env) if env else Path.home()


def tool_root(tool: str, default: Path, native_env: str | None = None) -> Path:
    """``AGENT_LIVE_<TOOL>_DIR``, then the tool's own variable, then ``default``."""
    for key in (f"AGENT_LIVE_{tool.upper()}_DIR", native_env):
        value = os.environ.get(key) if key else None
        if value:
            return Path(value)
    return default


def query(path: Path, sql: str, parameters: Sequence[Any] = ()) -> list[sqlite3.Row]:
    """Run one SELECT without creating files next to the database.

    SQLite adds ``-wal`` and ``-shm`` files even for a read-only connection when they are
    missing. No ``-wal`` means that nobody has the database open, so it can be read as
    immutable; a program that opens it meanwhile shows up as an error or as the file.
    """
    wal = Path(f"{path}-wal")
    if not wal.exists():
        try:
            rows = _select(path, "mode=ro&immutable=1", sql, parameters)
            if not wal.exists():
                return rows
        except sqlite3.DatabaseError:
            if not wal.exists():
                raise
    return _select(path, "mode=ro", sql, parameters)


def _select(path: Path, options: str, sql: str, parameters: Sequence[Any]) -> list[sqlite3.Row]:
    location = path.resolve().as_posix()
    if not location.startswith("/"):
        location = "/" + location  # C:/... on Windows
    uri = f"file://{quote(location, safe='/:')}?{options}"
    with closing(sqlite3.connect(uri, uri=True, timeout=1)) as connection:
        connection.row_factory = sqlite3.Row
        return connection.execute(sql, tuple(parameters)).fetchall()


def text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def from_epoch(seconds: Any) -> datetime | None:
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(seconds, timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def from_ms(value: Any) -> datetime | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return from_epoch(value / 1000)


def modified(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None
