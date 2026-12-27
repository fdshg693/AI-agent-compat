from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_live.providers.cline import ClineProvider

PROMPT = "PRIVATE prompt"


@pytest.fixture
def add(machine):
    def add(session_id: str, *, alive: bool = True, written: float = 60, **fields) -> Path:
        record = {
            "version": 1,
            "session_id": session_id,
            "source": "cli",
            "pid": 601,
            "started_at": "2026-01-05T03:04:10.000Z",
            "status": "running",
            "cwd": "/nowhere/demo",
            "workspace_root": "/nowhere/demo",
            "prompt": PROMPT,
            "metadata": {"title": "Demo"},
            **fields,
        }
        if alive:
            machine.run(record["pid"], "cline")
        path = machine.home / ".cline" / "data" / "sessions" / session_id / f"{session_id}.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(record), encoding="utf-8")
        path.with_name(f"{session_id}.messages.json").write_text("not read", encoding="utf-8")
        machine.set_time(path, written)
        return path

    return add


def test_open_session(add):
    add("s1")
    provider = ClineProvider()
    [session] = provider.sessions()
    assert (session.ref, session.state, session.name) == ("cline:s1", "unknown", "Demo")
    assert (session.origin, session.pid, session.pid_shared) == ("terminal", 601, None)
    assert "running (not verified)" in session.state_basis
    assert session.started_at.isoformat() == "2026-01-05T03:04:10+00:00"
    assert not session.stop.available and not session.send.available
    assert provider.warnings == []


def test_closed_dead_and_reused(add):
    add("ended", ended_at="2026-01-05T03:05:00.000Z", status="completed")
    add("dead", pid=602, alive=False)
    add("reused", pid=603, written=-3600)
    assert ClineProvider().sessions() == []


def test_a_resumed_session_keeps_its_old_start(add):
    add("resumed", started_at="2025-12-01T00:00:00.000Z")
    assert [s.id for s in ClineProvider().sessions()] == ["resumed"]


def test_the_prompt_is_never_shown(add):
    add("untitled", metadata=None)
    [session] = ClineProvider().sessions()
    assert session.name is None and PROMPT not in json.dumps(session.to_dict())


def test_broken_file_is_reported(add):
    add("ok")
    add("bad").write_text("{", encoding="utf-8")
    add("odd", pid="x")
    provider = ClineProvider()
    assert [s.id for s in provider.sessions()] == ["ok"]
    assert provider.warnings == ["cline: skipped unreadable session file: bad.json"]


def test_data_folder_can_be_moved(add, machine, monkeypatch, tmp_path):
    add("s1")
    (machine.home / ".cline" / "data").rename(tmp_path / "moved")
    assert ClineProvider().sessions() == []
    monkeypatch.setenv("CLINE_DATA_DIR", str(tmp_path / "moved"))
    assert [s.id for s in ClineProvider().sessions()] == ["s1"]
