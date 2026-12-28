"""Shared fixtures. Tests never see real sessions: every provider root points into a temp
folder, the process table is a dict, and running the real ``claude`` command fails the test.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from agent_live import process
from agent_live.providers import base, claude, codex

STARTED = datetime(2026, 1, 5, 3, 4, 5, tzinfo=timezone.utc)
FIXTURES = Path(__file__).parent / "fixtures"
_CLEARED = (
    "CLINE_DATA_DIR",
    "CLAUDE_CONFIG_DIR",
    "CODEX_HOME",
    "CODEX_SQLITE_HOME",
    "COPILOT_HOME",
    "XDG_CACHE_HOME",
    "XDG_DATA_HOME",
    "XDG_RUNTIME_DIR",
    "XDG_STATE_HOME",
)


def _clear_environment(monkeypatch) -> None:
    for key in list(os.environ):
        if key.startswith(("AGENT_LIVE_", "AGENT_SESSIONS_")) or key in _CLEARED:
            monkeypatch.delenv(key)


def set_time(path: Path, offset: float = 60) -> None:
    """Give a file a time relative to the start of the made-up processes."""
    moment = STARTED.timestamp() + offset
    os.utime(path, (moment, moment))


class ClaudeHome:
    """A made-up ``~/.claude/sessions`` plus the processes that are alive."""

    set_time = staticmethod(set_time)

    def __init__(self, home: Path) -> None:
        self.root = home / ".claude"
        self.folder = self.root / "sessions"
        self.folder.mkdir(parents=True)
        self.alive: dict[int, float | None] = {}

    def add(self, pid: int, session_id: str, *, alive: bool = True, **fields) -> Path:
        started_ms = int(STARTED.timestamp() * 1000)
        record = {
            "pid": pid,
            "sessionId": session_id,
            "cwd": "/nowhere/demo",
            "startedAt": started_ms + 500,
            "procStart": STARTED.strftime("%a %b %d %H:%M:%S %Y"),
            "kind": "interactive",
            "entrypoint": "cli",
            "name": f"session {pid}",
            "status": "busy",
            "statusUpdatedAt": started_ms + 60_000,
            **fields,
        }
        record = {k: v for k, v in record.items() if v is not None}
        path = self.folder / f"{pid}.json"
        path.write_text(json.dumps(record), encoding="utf-8")
        if alive:
            self.alive[pid] = STARTED.timestamp()
        return path


@pytest.fixture
def claude_home(tmp_path, monkeypatch) -> ClaudeHome:
    _clear_environment(monkeypatch)
    home = tmp_path / "home"
    monkeypatch.setenv("AGENT_LIVE_HOME", str(home))
    fake = ClaudeHome(home)
    monkeypatch.setattr(
        process, "probe", lambda pids: {p: fake.alive[p] for p in pids if p in fake.alive}
    )

    def refuse(_config_dir):
        raise AssertionError("the claude command must not run here")

    monkeypatch.setattr(claude, "run_agents_command", refuse)
    return fake


@pytest.fixture(autouse=True)
def _nothing_real_is_touched(monkeypatch):
    """Tests that stop their own child process put the real function back."""

    def refuse(*arguments):
        raise AssertionError(f"nothing may be stopped or sent here: {arguments}")

    monkeypatch.setattr(process, "ask_to_end", refuse)
    monkeypatch.setattr(claude, "run_stop_command", refuse)
    monkeypatch.setattr(claude, "_resume_in_background", refuse)
    monkeypatch.setattr(codex, "_queue", refuse)
    monkeypatch.setattr(base, "run_visibly", refuse)


class Machine:
    """Made-up processes and locks, shared by the fixtures of every tool."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.alive: dict[int, float | None] = {}
        self.commands: dict[int, list[str]] = {}
        self.locks: dict[str, int | None] = {}  # lock file name -> holder

    started = STARTED
    set_time = staticmethod(set_time)

    def database(self, path: Path, schema: str) -> sqlite3.Connection:
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path)
        connection.executescript((FIXTURES / schema).read_text(encoding="utf-8"))
        return connection

    def run(self, pid: int, command: str, *, started: float | None = None) -> None:
        self.alive[pid] = STARTED.timestamp() if started is None else started
        self.commands[pid] = command.split()


@pytest.fixture
def machine(tmp_path, monkeypatch) -> Machine:
    _clear_environment(monkeypatch)
    fake = Machine(tmp_path / "home")
    fake.home.mkdir()
    monkeypatch.setenv("AGENT_LIVE_HOME", str(fake.home))
    monkeypatch.setattr(
        process, "probe", lambda pids: {p: fake.alive[p] for p in pids if p in fake.alive}
    )
    monkeypatch.setattr(
        process,
        "command_lines",
        lambda pids: {p: fake.commands[p] for p in pids if p in fake.commands},
    )
    monkeypatch.setattr(
        process,
        "held_locks",
        lambda paths: {p: fake.locks[p.name] for p in paths if p.name in fake.locks},
    )
    return fake
