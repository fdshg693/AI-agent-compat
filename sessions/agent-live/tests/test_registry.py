from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from agent_live import process
from agent_live.cli import main
from agent_live.providers import load, registry

# What ``session_file_name`` in agent-tooling appends; the reader only checks the shape.
HASH = "0123456789abcdef"


class Registry:
    def __init__(self, machine) -> None:
        self.machine = machine
        self.folder: Path = machine.home / ".cache" / "agent-sessions"
        self.folder.mkdir(parents=True)

    def add(self, agent: str, session_id: str, *, alive: bool = True, **fields) -> Path:
        stamp = (self.machine.started + timedelta(seconds=5)).isoformat()
        record = {
            "schema": 1,
            "agent": agent,
            "session_id": session_id,
            "pid": 501,
            "pid_source": "agent",
            "cwd": "/nowhere/demo",
            "started_at": stamp,
            "last_seen": stamp,
            "hook_event": "sessionStart",
            **fields,
        }
        if alive and record["pid"]:
            self.machine.run(record["pid"], agent)
        path = self.folder / f"{agent}-{session_id}-{HASH}.json"
        path.write_text(json.dumps(record), encoding="utf-8")
        Path(f"{path}.lock").touch()
        return path


@pytest.fixture
def hooks(machine) -> Registry:
    return Registry(machine)


def _ago(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


def _open(*tools: str) -> list[str]:
    return [s.ref for p in load(tools) for s in p.sessions()]


def test_cursor_and_antigravity_come_from_the_registry(hooks):
    hooks.add("cursor", "c1")
    hooks.add("antigravity", "a1")
    assert _open() == ["cursor:c1", "antigravity:a1"]
    [session] = load(["cursor"])[0].sessions()
    assert (session.state, session.pid, session.cwd) == ("unknown", 501, "/nowhere/demo")
    assert session.pid_shared is None  # never enough to stop a process
    assert not session.stop.available and "never verified" in session.stop.reason
    assert not session.send.available


def test_tools_with_their_own_records_are_not_taken_from_the_registry(hooks):
    for tool in ("claude", "codex", "copilot", "kilo"):
        hooks.add(tool, "leftover")
    assert _open() == []


def test_codex_falls_back_where_locks_cannot_be_examined(hooks, monkeypatch):
    folder = hooks.machine.home / ".codex" / "thread-writer-locks"
    folder.mkdir(parents=True)
    (folder / "t1.lock").touch()
    hooks.add("codex", "t1")
    monkeypatch.setattr(process, "held_locks", lambda paths: None)
    provider = load(["codex"])[0]
    assert [s.id for s in provider.sessions()] == ["t1"]
    assert "agent_sessions hook" in provider.warnings[0]


def test_dead_and_reused_processes_are_closed(hooks):
    hooks.add("cursor", "dead", pid=1, alive=False)
    hooks.add("cursor", "reused", pid=2)
    hooks.machine.run(2, "other", started=hooks.machine.started.timestamp() + 3600)
    assert _open() == []


@pytest.mark.parametrize("known", [{"pid": 0}, {"pid": 501, "pid_source": "unknown"}])
def test_without_a_process_the_age_decides(hooks, monkeypatch, known):
    fields = {"pid_source": "unknown", **known}
    hooks.add("cursor", "recent", last_seen=_ago(hours=11), **fields)
    hooks.add("cursor", "old", last_seen=_ago(hours=13), **fields)
    hooks.add("cursor", "undated", last_seen="?", **fields)
    assert _open() == ["cursor:recent"]
    monkeypatch.setenv("AGENT_SESSIONS_TTL", "60")
    assert _open() == []
    for invalid in ("nan", "-1", "soon"):
        monkeypatch.setenv("AGENT_SESSIONS_TTL", invalid)
        assert _open() == ["cursor:recent"]


def test_folder_follows_the_variables_of_the_hook(hooks, monkeypatch, tmp_path):
    assert registry.folder() == hooks.folder
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    assert registry.folder() == tmp_path / "cache" / "agent-sessions"
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    assert registry.folder() == tmp_path / "run" / "agent-sessions"
    monkeypatch.setenv("AGENT_SESSIONS_DIR", str(tmp_path / "own"))
    assert registry.folder() == tmp_path / "own"


def test_unreadable_files_are_reported_once(hooks):
    path = hooks.add("cursor", "broken")
    path.write_text("{", encoding="utf-8")
    providers = load()
    assert [s for p in providers for s in p.sessions()] == []
    assert [w for p in providers for w in p.warnings] == [
        f"cursor: skipped unreadable registry file: {path.name}"
    ]


def test_listing_changes_nothing(hooks, capsys):
    hooks.add("cursor", "dead", pid=1, alive=False)
    hooks.add("cursor", "one")
    hooks.add("cursor", "two")  # shares the process with "one"
    before = sorted(p.name for p in hooks.folder.iterdir())
    assert main(["--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)["sessions"]) == 2
    assert sorted(p.name for p in hooks.folder.iterdir()) == before


def test_prune_deletes_only_what_is_over(hooks, capsys):
    kept = [hooks.add("cursor", "one"), hooks.add("codex", "two")]
    gone = [
        hooks.add("claude", "dead", pid=1, alive=False),
        hooks.add("kilo", "old", pid=0, last_seen=_ago(days=2)),
        hooks.add("cursor", "broken"),
    ]
    gone[2].write_text("{", encoding="utf-8")
    foreign = hooks.folder / "settings.json"  # AGENT_SESSIONS_DIR can point anywhere
    foreign.write_text("{", encoding="utf-8")
    assert main(["--prune", "--tool", "cursor", "--json"]) == 0
    captured = capsys.readouterr()
    assert "pruned 3 hook record(s)" in captured.err
    assert [s["id"] for s in json.loads(captured.out)["sessions"]] == ["one"]
    assert all(p.exists() for p in (*kept, foreign))
    assert not any(p.exists() for p in gone)
    assert all(Path(f"{p}.lock").exists() for p in (*kept, *gone))


def test_prune_leaves_a_record_that_a_hook_is_writing(hooks):
    path = hooks.add("cursor", "dead", pid=1, alive=False)
    with process.try_lock(Path(f"{path}.lock")) as locked:
        assert locked
        assert registry.prune() == 0
    assert path.exists()
    assert registry.prune() == 1


def test_prune_leaves_a_session_that_started_again(hooks, monkeypatch):
    path = hooks.add("cursor", "again", pid=1, alive=False)

    def restart(pids):
        list(pids)
        hooks.add("cursor", "again", pid=2)
        return {}

    monkeypatch.setattr(process, "probe", restart)
    assert registry.prune() == 0
    assert path.exists()


def test_prune_without_a_registry(machine):
    assert registry.prune() == 0
    assert not registry.folder().exists()


@pytest.mark.parametrize("argv", [["--prune", "--watch"], ["--prune", "show", "a"]])
def test_prune_is_refused_in_other_modes(hooks, argv):
    path = hooks.add("cursor", "dead", pid=1, alive=False)
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2 and path.exists()
