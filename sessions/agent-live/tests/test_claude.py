from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_live.providers import claude
from agent_live.providers.claude import ClaudeProvider


def _only(provider: ClaudeProvider):
    (session,) = provider.sessions()
    return session


def test_reads_one_session(claude_home):
    claude_home.add(101, "aaaa-1", name="demo", entrypoint="claude-vscode")
    provider = ClaudeProvider()
    s = _only(provider)
    assert (s.ref, s.state, s.name, s.origin) == ("claude:aaaa-1", "busy", "demo", "vscode")
    assert (s.pid, s.pid_shared, s.cwd) == (101, False, "/nowhere/demo")
    assert s.to_dict()["started_at"] == "2026-01-05T03:04:05Z"
    assert s.to_dict()["last_activity_at"] == "2026-01-05T03:05:05Z"
    assert not s.stop.available and not s.send.available
    assert provider.warnings == []


@pytest.mark.parametrize(
    ("fields", "state", "in_basis"),
    [
        ({"status": "idle"}, "idle", "idle"),
        (
            {"status": "waiting", "waitingFor": "permission prompt"},
            "waiting",
            "permission prompt",
        ),
        ({"status": None}, "unknown", "startup"),
        ({"status": "dreaming"}, "unknown", "dreaming"),
    ],
)
def test_states(claude_home, fields, state, in_basis):
    claude_home.add(101, "a", **fields)
    s = _only(ClaudeProvider())
    assert s.state == state
    assert in_basis in s.state_basis


@pytest.mark.parametrize(
    ("fields", "origin"),
    [
        ({"entrypoint": "cli"}, "terminal"),
        ({"entrypoint": "sdk-cli"}, "print"),
        ({"entrypoint": "sdk-py"}, "sdk"),
        ({"entrypoint": "cli", "kind": "bg"}, "background"),
        ({"entrypoint": None}, "unknown"),
        ({"entrypoint": "new-thing"}, "new-thing"),
    ],
)
def test_origins(claude_home, fields, origin):
    claude_home.add(101, "a", **fields)
    assert _only(ClaudeProvider()).origin == origin


def test_drops_dead_and_reused_pids(claude_home):
    claude_home.add(101, "dead", alive=False)
    claude_home.add(102, "reused")
    claude_home.alive[102] += 3600
    # without procStart, a process younger than its session gives the reuse away
    claude_home.add(103, "reused-no-proc-start", procStart=None)
    claude_home.alive[103] += 3600
    claude_home.add(104, "open-no-proc-start", procStart="in another format")
    assert [s.id for s in ClaudeProvider().sessions()] == ["open-no-proc-start"]


def test_says_when_the_start_time_could_not_be_checked(claude_home):
    claude_home.add(101, "a")
    claude_home.alive[101] = None
    assert "not checked" in _only(ClaudeProvider()).state_basis


def test_opens_only_the_session_files(claude_home, monkeypatch):
    claude_home.add(101, "a")
    for name in ("101.key", "101.abc.key", "notes.json"):
        (claude_home.folder / name).write_text("secret", encoding="utf-8")
    opened = []
    read_text = Path.read_text

    def spy(self, *args, **kwargs):
        opened.append(self.name)
        return read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", spy)
    provider = ClaudeProvider()
    provider.sessions()
    assert opened == ["101.json"]
    assert provider.warnings == []


def test_one_broken_file_does_not_hide_the_others(claude_home):
    claude_home.add(101, "a")
    (claude_home.folder / "102.json").write_text('{"pid": 10', encoding="utf-8")
    provider = ClaudeProvider()
    assert _only(provider).id == "a"
    assert "102.json" in provider.warnings[0]


def test_falls_back_to_the_command_when_no_file_is_understood(claude_home, monkeypatch):
    claude_home.add(101, "a", sessionId=None)
    claude_home.alive[202] = None
    record = {"pid": 202, "sessionId": "b", "kind": "background", "status": "idle"}
    asked = []

    def answer(config_dir):
        asked.append(config_dir)
        return json.dumps([record])

    monkeypatch.setattr(claude, "run_agents_command", answer)
    provider = ClaudeProvider()
    s = _only(provider)
    assert (s.id, s.origin, s.state) == ("b", "background", "idle")
    assert asked == [claude_home.root]
    assert len(provider.warnings) == 1


def test_failing_command_is_a_warning(claude_home, monkeypatch):
    claude_home.add(101, "a", sessionId=None)

    def fail(_config_dir):
        raise FileNotFoundError("claude")

    monkeypatch.setattr(claude, "run_agents_command", fail)
    provider = ClaudeProvider()
    assert provider.sessions() == []
    assert "FileNotFoundError" in provider.warnings[-1]


def test_missing_folder_means_no_sessions(claude_home, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "other"))
    provider = ClaudeProvider()
    assert provider.sessions() == []
    assert provider.warnings == []


def test_running_subagents(claude_home):
    def subagent(session_id, agent_id, *, started=60, **meta):
        folder = claude_home.root / "projects" / "-nowhere-demo" / session_id / "subagents"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"agent-{agent_id}.meta.json"
        path.write_text(json.dumps({"description": "look", **meta}), encoding="utf-8")
        claude_home.set_time(path, started)

    claude_home.add(101, "working")
    claude_home.add(102, "resting", status="idle")
    subagent("working", "runs")
    subagent("working", "done", finished=True)
    subagent("working", "of-a-killed-process", started=-3600)
    subagent("resting", "leftover")
    provider = ClaudeProvider()
    found = {s.id: s for s in provider.sessions()}
    assert set(found) == {"working", "resting", "runs"}
    s = found["runs"]
    assert (s.parent_id, s.name, s.state, s.pid) == ("working", "look", "busy", 101)
    assert s.pid_shared is True and found["working"].pid_shared is False
    assert provider.warnings == []
