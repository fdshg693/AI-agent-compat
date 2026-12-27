"""Shared fixtures. Tests never see real sessions: every provider root points into a temp
folder, the process table is a dict, and running the real ``claude`` command fails the test.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from agent_live import process
from agent_live.providers import claude

STARTED = datetime(2026, 1, 5, 3, 4, 5, tzinfo=timezone.utc)
_CLEARED = ("CLAUDE_CONFIG_DIR",)


class ClaudeHome:
    """A made-up ``~/.claude/sessions`` plus the processes that are alive."""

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
    for key in list(os.environ):
        if key.startswith("AGENT_LIVE_") or key in _CLEARED:
            monkeypatch.delenv(key)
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
