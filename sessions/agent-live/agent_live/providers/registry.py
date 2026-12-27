"""Cursor and Antigravity: the registry that the ``agent_sessions`` hook writes.

One file per session, ``<agent>-<session id>-<hash>.json``, created when a session starts
and deleted when it ends. The hook lives in ``hooks/agent-tooling`` and shares the variables
``AGENT_SESSIONS_DIR`` and ``AGENT_SESSIONS_TTL`` with this reader. It only knows sessions
from places where it is installed, and knows neither their state nor when the process
started. A record whose end never arrived stays behind.

Every tool with the hook writes here, but tools with records of their own are read from
those: a leftover here would look like an open session. The exception is Codex on systems
where its locks cannot be examined.

``prune`` is the only function in this package that deletes anything.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from agent_live import process
from agent_live.model import NOT_VERIFIED, Session
from agent_live.providers.base import Provider, home, text

DEFAULT_TTL_SECONDS = 12 * 60 * 60
_FOLDER = "agent-sessions"
_FILE = re.compile(r"[A-Za-z0-9_.-]+-[0-9a-f]{16}\.json")


@dataclass(frozen=True)
class _Entry:
    agent: str
    session_id: str
    pid: int | None  # None: the hook could not tell
    cwd: str | None
    started_at: datetime | None
    last_seen: datetime | None


def folder() -> Path:
    """Where the hook writes (``registry_dir`` in ``agent_tooling/core/sessions.py``)."""
    if own := os.environ.get("AGENT_SESSIONS_DIR"):
        return Path(own)
    if sys.platform == "win32" and not os.environ.get("AGENT_LIVE_HOME"):
        return Path(tempfile.gettempdir()) / _FOLDER
    base = os.environ.get("XDG_RUNTIME_DIR") or os.environ.get("XDG_CACHE_HOME")
    return (Path(base) if base else home() / ".cache") / _FOLDER


def open_sessions(tool: str, warn: Callable[[str], None]) -> list[Session]:
    entries = []
    for path in _files(f"{tool}-*.json"):
        try:
            entry = _read(path)
        except FileNotFoundError:
            continue  # the session ended while we were reading
        if entry is None:
            warn(f"skipped unreadable registry file: {path.name}")
        elif entry.agent == tool:
            entries.append(entry)
    alive = process.probe(entry.pid for entry in entries if entry.pid)
    return [_to_session(entry) for entry in entries if _is_open(entry, alive)]


def prune() -> int:
    """Delete the records of every tool whose session is over, and unreadable ones.

    The ``.lock`` files stay: a hook may be waiting for one, and would then hold a lock on
    a deleted file while the next hook locks a new one.
    """
    judged: dict[Path, _Entry | None] = {}
    for path in _files("*.json"):
        try:
            judged[path] = _read(path)
        except OSError:
            continue
    alive = process.probe(entry.pid for entry in judged.values() if entry and entry.pid)
    removed = 0
    for path, entry in judged.items():
        if entry and _is_open(entry, alive):
            continue
        with process.try_lock(Path(f"{path}.lock")) as locked:
            if not locked:
                continue  # a hook is writing it
            try:
                if _read(path) != entry:
                    continue  # started again meanwhile
                path.unlink()
                removed += 1
            except OSError:
                continue
    return removed


def _files(pattern: str) -> list[Path]:
    return [p for p in sorted(folder().glob(pattern)) if _FILE.fullmatch(p.name) and p.is_file()]


def _read(path: Path) -> _Entry | None:
    """``None`` when the content makes no sense; ``OSError`` when there is none to be had."""
    content = path.read_bytes()
    try:
        raw = json.loads(content)
    except ValueError:
        return None
    if not isinstance(raw, dict):
        return None
    agent, session_id = text(raw.get("agent")), text(raw.get("session_id"))
    if not agent or not session_id:
        return None
    pid = raw.get("pid")
    known = type(pid) is int and pid > 0 and raw.get("pid_source") in ("agent", "host")
    return _Entry(
        agent=agent,
        session_id=session_id,
        pid=pid if known else None,
        cwd=text(raw.get("cwd")),
        started_at=_parse_time(raw.get("started_at")),
        last_seen=_parse_time(raw.get("last_seen")),
    )


def _is_open(entry: _Entry, alive: Mapping[int, float | None]) -> bool:
    if entry.pid:
        if entry.pid not in alive:
            return False
        # A process younger than the session has only inherited the number.
        began = entry.started_at
        return began is None or process.started_before(alive[entry.pid], began.timestamp())
    return entry.last_seen is not None and time.time() - entry.last_seen.timestamp() <= _ttl()


def _ttl() -> float:
    try:
        value = float(os.environ.get("AGENT_SESSIONS_TTL") or DEFAULT_TTL_SECONDS)
    except ValueError:
        return DEFAULT_TTL_SECONDS
    return DEFAULT_TTL_SECONDS if math.isnan(value) or value < 0 else value


def _to_session(entry: _Entry) -> Session:
    proof = "its process is alive" if entry.pid else "process unknown, seen recently"
    return Session(
        tool=entry.agent,
        id=entry.session_id,
        state="unknown",
        state_basis=f"agent_sessions hook: started and no end recorded; {proof}",
        cwd=entry.cwd,
        pid=entry.pid,
        pid_shared=None,  # even a PID called "agent" can be a server with many sessions
        started_at=entry.started_at,
        last_activity_at=entry.last_seen,
        stop=NOT_VERIFIED,
        send=NOT_VERIFIED,
    )


def _parse_time(value: object) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed and not parsed.tzinfo else parsed


class _RegistryProvider(Provider):
    def sessions(self) -> list[Session]:
        return open_sessions(self.name, self.warn)


class CursorProvider(_RegistryProvider):
    name = "cursor"


class AntigravityProvider(_RegistryProvider):
    name = "antigravity"
