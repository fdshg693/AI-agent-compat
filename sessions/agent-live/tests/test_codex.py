from __future__ import annotations

import json

import pytest

from agent_live import process
from agent_live.providers import codex
from agent_live.providers.codex import CodexProvider

VSCODE = "/u/.vscode/extensions/openai.chatgpt-26.1/bin/codex -c a=b app-server --analytics"


class Codex:
    def __init__(self, machine) -> None:
        self.machine = machine
        self.root = machine.home / ".codex"
        self.locks = self.root / "thread-writer-locks"
        self.locks.mkdir(parents=True)
        self.db = machine.database(self.root / "state_5.sqlite", "codex_state.sql")

    def add(self, id_, pid=None, turns=("task_started",), *, parent=None, title="t", first="f"):
        """A thread with its lock file; without ``pid`` nobody holds the lock."""
        lock = self.locks / f"{id_}.lock"
        lock.touch()
        if pid is not None:
            self.machine.locks[lock.name] = pid
        rollout = self.root / "sessions" / "2026" / "01" / "05" / f"rollout-x-{id_}.jsonl"
        rollout.parent.mkdir(parents=True, exist_ok=True)
        if turns is not None:
            rollout.write_text("".join(_line({"type": t}) for t in turns), encoding="utf-8")
        started = int(self.machine.started.timestamp() * 1000)
        self.db.execute(
            "INSERT INTO threads VALUES (?,?,?,?,?,?,?)",
            (id_, str(rollout), "/nowhere/demo", title, first, None, started),
        )
        if parent:
            self.db.execute("INSERT INTO thread_spawn_edges VALUES (?,?,'open')", (parent, id_))
        self.db.commit()
        return rollout


def _line(payload) -> str:
    record = {"timestamp": "x", "type": "event_msg", "payload": payload}
    return json.dumps(record, separators=(",", ":")) + "\n"


@pytest.fixture
def home(machine):
    fake = Codex(machine)
    yield fake
    fake.db.close()


def _by_id(provider=None):
    return {s.id: s for s in (provider or CodexProvider()).sessions()}


def test_only_held_locks_are_open(home):
    home.machine.run(7, "codex")
    home.add("open", 7, title="Fix it")
    home.add("left-behind")
    (home.locks / ".coordination.lock").touch()
    home.machine.locks[".coordination.lock"] = 7
    provider = CodexProvider()
    (s,) = provider.sessions()
    assert (s.ref, s.state, s.origin, s.name) == ("codex:open", "busy", "terminal", "Fix it")
    assert (s.pid, s.pid_shared, s.cwd) == (7, False, "/nowhere/demo")
    assert s.to_dict()["started_at"] == "2026-01-05T03:04:05Z"
    assert "approval" in s.state_basis
    assert provider.warnings == []


@pytest.mark.parametrize(
    ("turns", "state"),
    [
        (("task_started", "task_complete"), "idle"),
        (("task_started", "turn_aborted"), "idle"),
        (("task_started", "task_complete", "task_started", "token_count"), "busy"),
        ((), "unknown"),
    ],
)
def test_states(home, turns, state):
    home.machine.run(7, "codex")
    home.add("a", 7, turns)
    assert _by_id()["a"].state == state


def test_state_is_found_far_from_the_end_and_across_blocks(home, monkeypatch):
    home.machine.run(7, "codex")
    rollout = home.add("a", 7, ("task_complete", "task_started"))
    quoted = _line({"type": "message", "text": _line({"type": "task_complete"})})
    with open(rollout, "a", encoding="utf-8") as file:
        file.write(quoted * 20)
    for size in range(60, 200, 7):
        monkeypatch.setattr(codex, "_BLOCK_BYTES", size)
        assert _by_id()["a"].state == "busy"


def test_an_unused_screen_is_not_a_session_but_shares_the_process(home):
    home.machine.run(7, "codex")
    home.add("a", 7)
    home.add("empty", 7, turns=None)
    found = _by_id()
    assert list(found) == ["a"]
    assert found["a"].pid_shared is True


def test_the_first_message_is_not_shown_as_name(home):
    home.machine.run(7, "codex")
    home.add("a", 7, title="please do", first="please do")
    assert _by_id()["a"].name is None


def test_subagents(home):
    home.machine.run(7, "codex exec go")
    home.add("top", 7)
    home.add("sub", 7, parent="top")
    found = _by_id()
    assert (found["top"].parent_id, found["top"].pid_shared) == (None, False)
    assert (found["sub"].parent_id, found["sub"].pid_shared) == ("top", True)


@pytest.mark.parametrize(
    ("command", "origin", "shared"),
    [
        ("codex", "terminal", False),
        ("codex -m gpt resume abc", "terminal", False),
        ("codex -m exec", "terminal", False),
        ("/opt/codex --sandbox read-only exec hi", "print", False),
        (VSCODE, "vscode", True),
        ("codex app-server --listen unix://", "server", True),
        ("node other.js", "unknown", None),
    ],
)
def test_origins(home, command, origin, shared):
    home.machine.run(7, command)
    home.add("a", 7)
    s = _by_id()["a"]
    assert (s.origin, s.pid_shared) == (origin, shared)


def test_unknown_holder(home):
    home.machine.locks["a.lock"] = None
    home.add("a")
    s = _by_id()["a"]
    assert (s.pid, s.pid_shared, s.origin) == (None, None, "unknown")


def test_unreadable_database_still_lists(home):
    home.machine.run(7, "codex")
    home.add("a", 7)
    home.db.execute("DROP TABLE threads")
    home.db.commit()
    provider = CodexProvider()
    (s,) = provider.sessions()
    assert (s.id, s.state, s.cwd) == ("a", "busy", None)
    assert "state_5.sqlite" in provider.warnings[0]


def test_no_way_to_ask_for_locks(home, monkeypatch):
    home.add("a", 7)
    monkeypatch.setattr(process, "held_locks", lambda _paths: None)
    provider = CodexProvider()
    assert provider.sessions() == []
    assert "operating system" in provider.warnings[0]


def test_not_installed(machine):
    provider = CodexProvider()
    assert (provider.sessions(), provider.warnings) == ([], [])
