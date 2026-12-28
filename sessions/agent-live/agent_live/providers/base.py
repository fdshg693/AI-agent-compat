"""Provider contract: one tool's source of open sessions.

``sessions()`` returns the sessions that are open now, idle ones included, without
filtering. While listing, a provider

- only reads: it never writes to, starts or stops anything of the tool,
- never opens credential files and never reads conversation text; where state and
  conversation share a file, only the state records in it are parsed,
- checks that the process (or lock) behind a record is really alive,
- says with ``pid_shared`` whether other sessions live in the same process: ``False`` only
  when that is certain, because stopping relies on it. A session's own subagents do not
  count, but a subagent itself always shares,
- sets ``parent_id`` on subagents, and leaves out those that are over,
- reports what it cannot read with ``warn`` and carries on.

``stop_action()`` says whether a session can be stopped, ``stop()`` asks it to end.
``send_action()`` and ``send()`` are the same for a message to a session that keeps running;
``restart_action()`` and ``resume()`` for stopping it and continuing with the message. Only
``control.py`` calls ``stop()``, ``send()`` and ``resume()``, after checking the session.
"""

from __future__ import annotations

import json
import os
import shlex
import sqlite3
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from agent_live import process
from agent_live.model import AVAILABLE, Action, Delivery, Saved, Session


_POLL_SECONDS = 0.1
_WRITTEN_SECONDS = 2.0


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

    def stop_action(self, session: Session) -> Action:
        return session.stop

    def stops_by_signal(self, session: Session) -> bool:
        """``False`` when ``stop()`` names the session to the tool instead of its process."""
        return True

    def stop(self, session: Session) -> None:
        """Ask the session to end, without waiting for it. Raises ``OSError`` on failure."""
        if session.pid is None:
            raise OSError("its process is not known")
        process.ask_to_end(session.pid)

    def after_stop(self, session: Session) -> list[str]:
        """How to carry on with the conversation of a stopped session."""
        return []

    def send_action(self, session: Session) -> Action:
        """Whether a message can reach the session while it keeps running."""
        return session.send

    def send(self, session: Session, saved: Saved, message: str) -> Delivery:
        raise NotImplementedError

    def restart_action(self, session: Session) -> Action:
        """Whether it can be stopped and then continued with a message."""
        return Action(False, f"not supported for {self.name}")

    def saved(self, session_id: str) -> Saved | None:
        """The conversation with exactly this id. ``None`` also when it cannot be resumed."""
        return None

    def message_problem(self, message: str, *, resuming: bool, origin: str) -> str | None:
        """Why the tool would not take this text as a message."""
        return None

    def extra_problem(self, saved: Saved, extra: Sequence[str]) -> str | None:
        """Why arguments of the user cannot be added when this session is continued."""
        return None

    def resume_command(self, saved: Saved, message: str, extra: Sequence[str]) -> list[str]:
        raise NotImplementedError

    def resume(self, saved: Saved, message: str, extra: Sequence[str]) -> Delivery:
        """Continue a session that is certainly closed. ``OSError``: the message is not in it."""
        raise NotImplementedError


class ArrivedError(Exception):
    """The message is in a conversation, but not as intended."""


class Watch:
    """Looks for one message in what is added to a conversation file from now on.

    Only lines containing the message are parsed; the rest of the conversation is not.
    """

    def __init__(self, path: Path, message: str) -> None:
        self._path = path
        self._start = path.stat().st_size
        # Every tool writes JSON without escaping anything beyond what JSON demands.
        self._needle = json.dumps(message, ensure_ascii=False)[1:-1].encode()

    def seen(self, is_message: Callable[[dict[str, Any]], bool]) -> bool:
        try:
            with open(self._path, "rb") as file:
                file.seek(self._start)
                lines = file.read().splitlines()
        except OSError:
            return False
        for line in lines:
            if self._needle not in line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue  # half written
            if isinstance(record, dict) and is_message(record):
                return True
        return False

    def wait(self, is_message: Callable[[dict[str, Any]], bool], timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while not (found := self.seen(is_message)) and time.monotonic() < deadline:
            time.sleep(_POLL_SECONDS)
        return found


def run_to_the_end(
    command: Sequence[str],
    saved: Saved,
    env: Mapping[str, str],
    watch: Watch,
    is_message: Callable[[dict[str, Any]], bool],
) -> Delivery:
    """Resume with a command that prints the answer and then ends."""
    code = run_visibly(command, saved.cwd, env)
    arrived = watch.wait(is_message, _WRITTEN_SECONDS)
    if code and arrived:
        raise ArrivedError(f"the message arrived, but {command[0]} ended with exit code {code}")
    if code:
        raise OSError(f"{command[0]} ended with exit code {code}")
    if not arrived:
        return Delivery(False, f"{command[0]} finished, but the message is not in the conversation")
    return Delivery(True, "delivered and answered")


def run_visibly(command: Sequence[str], cwd: str | None, env: Mapping[str, str]) -> int:
    """The output goes to the user as it comes."""
    return subprocess.run(
        list(command), cwd=cwd, env=dict(env), stdin=subprocess.DEVNULL, check=False
    ).returncode


def tool_env(variable: str, root: Path, default: Path) -> dict[str, str]:
    """The environment for a command of the tool, pointed at the folder that was read."""
    env = dict(os.environ)
    if root != default:
        env[variable] = str(root)
    return env


def signal_action(
    session: Session, origins: Sequence[str], refusals: Mapping[str, str] | None = None
) -> Action:
    """Whether the process of a session may be asked to end.

    ``origins`` can be stopped; ``refusals`` gives the reason for the ones known not to be.
    Everything that is not certain is refused.
    """
    if session.parent_id:
        return Action(False, f"a subagent ends with its parent, {session.tool}:{session.parent_id}")
    if refusals and session.origin in refusals:
        return Action(False, refusals[session.origin])
    if session.origin not in origins:
        return Action(False, "cannot tell how it was started; end it in the place where it runs")
    if session.pid is None or session.pid_shared is None:
        return Action(False, "cannot tell whether its process has other sessions too")
    if session.pid_shared:
        return Action(False, "its process has other sessions too; end it in its own window")
    if not process.CAN_ASK_TO_END:
        return Action(False, "a process can only be cut off on this operating system")
    return AVAILABLE


def shell_command(cwd: str | None, *arguments: str) -> str:
    """A line to paste into a shell, run in the folder of the session."""
    command = shlex.join(arguments)
    return f"cd {shlex.quote(cwd)} && {command}" if cwd else command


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
