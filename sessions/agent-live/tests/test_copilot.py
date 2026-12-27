from __future__ import annotations

import json

import pytest

from agent_live.providers import copilot
from agent_live.providers.copilot import CopilotProvider

RUNTIME = "/Applications/Visual Studio Code.app/x/copilot-runtime --headless --stdio"
SECRET = "conversation text"


def event(type_, agent=None, **data):
    record = {"type": type_, "data": {"content": SECRET, **data}}
    if agent:
        record["agentId"] = agent
    return {**record, "id": "e", "timestamp": "2026-01-05T03:05:00.000Z", "parentId": None}


START, USER = event("session.start"), event("user.message")
TURN, REST = event("assistant.turn_start"), event("session.usage_checkpoint")
ASK = event("permission.requested", requestId="r")


class Copilot:
    def __init__(self, machine) -> None:
        self.machine = machine
        self.root = machine.home / ".copilot" / "session-state"

    def add(self, id_, pid, events=(START, USER, TURN), *, locked_at=60, name="demo"):
        folder = self.root / id_
        folder.mkdir(parents=True, exist_ok=True)
        lock = folder / f"inuse.{pid}.lock"
        lock.write_text(str(pid), encoding="utf-8")
        self.machine.set_time(lock, locked_at)
        (folder / "workspace.yaml").write_text(
            f"id: {id_}\ncwd: /nowhere/demo\nname: {name}\nsummary: |-\n  name: wrong\n"
            "created_at: 2026-01-05T03:04:30.000Z\n",
            encoding="utf-8",
        )
        if events is not None:
            text = "".join(json.dumps(e, separators=(",", ":")) + "\n" for e in events)
            (folder / "events.jsonl").write_text(text, encoding="utf-8")
        return folder


@pytest.fixture
def home(machine):
    machine.run(7, "/opt/homebrew/bin/copilot")
    return Copilot(machine)


def _by_id():
    return {s.id: s for s in CopilotProvider().sessions()}


def test_reads_one_session(home):
    home.add("a", 7)
    s = _by_id()["a"]
    assert (s.ref, s.state, s.name, s.cwd) == ("copilot:a", "busy", "demo", "/nowhere/demo")
    assert (s.pid, s.pid_shared, s.origin) == (7, False, "terminal")
    assert s.to_dict()["started_at"] == "2026-01-05T03:04:30Z"


@pytest.mark.parametrize(
    ("events", "state"),
    [
        ([START], "idle"),
        ([START, USER, TURN, event("assistant.turn_end")], "busy"),
        ([START, USER, TURN, REST, event("assistant.turn_end")], "idle"),
        ([START, USER, TURN, event("abort"), event("session.info")], "idle"),
        ([START, USER, REST, event("hook.end"), USER], "busy"),
        ([START, USER, TURN, ASK], "waiting"),
        ([START, USER, TURN, ASK, event("permission.completed", requestId="r")], "busy"),
        ([START, USER, TURN, ASK, event("session.resume")], "idle"),
        ([START, event("tool.execution_start", toolName="ask_user", toolCallId="q")], "waiting"),
        (
            [
                event("tool.execution_start", toolName="ask_user", toolCallId="q"),
                event("tool.execution_complete", toolCallId="q"),
            ],
            "busy",
        ),
        ([START, USER, REST, event("assistant.turn_start", agent="s")], "idle"),
        ([event("something.new")], "unknown"),
    ],
)
def test_states(home, events, state):
    home.add("a", 7, events)
    assert _by_id()["a"].state == state


def test_a_half_written_line_is_ignored(home):
    folder = home.add("a", 7)
    with open(folder / "events.jsonl", "a", encoding="utf-8") as file:
        file.write('{"type":"permission.requested","data":{"requ')
    assert _by_id()["a"].state in ("busy", "waiting")


def test_drops_dead_and_reused_pids(home):
    home.add("dead", 8)
    home.add("reused", 7, locked_at=-3600)
    assert _by_id() == {}


def test_sessions_in_one_process_are_shared_even_when_one_is_empty(home):
    home.add("a", 7)
    home.add("empty", 7, None)
    found = _by_id()
    assert list(found) == ["a"]
    assert found["a"].pid_shared is True


@pytest.mark.parametrize(
    ("command", "origin", "shared"),
    [
        ("copilot -p hello", "print", False),
        ("node /opt/bin/copilot --resume=x", "terminal", False),
        (RUNTIME, "vscode", True),
        ("/opt/other/copilot-runtime --stdio", "server", True),
        ("something else", "unknown", None),
    ],
)
def test_origins(home, command, origin, shared):
    home.machine.run(7, command)
    home.add("a", 7)
    s = _by_id()["a"]
    assert (s.origin, s.pid_shared) == (origin, shared)


def test_running_subagents(home):
    def sub(kind, agent):
        return event(f"subagent.{kind}", agent=agent, agentDisplayName=f"name {agent}")

    running = [START, USER, TURN, sub("started", "s1"), sub("started", "s2")]
    home.add("a", 7, [*running, sub("completed", "s1")])
    found = _by_id()
    assert set(found) == {"a", "s2"}
    s = found["s2"]
    assert (s.parent_id, s.name, s.state, s.pid_shared) == ("a", "name s2", "busy", True)
    assert found["a"].pid_shared is False
    home.add("a", 7, [*running, REST])  # the parent rests: cannot be told from a leftover
    assert set(_by_id()) == {"a"}


def test_conversation_is_not_parsed(home, monkeypatch):
    home.add("a", 7, [START, USER, TURN, event("assistant.message"), ASK])
    parsed = []
    parse = copilot._parse
    monkeypatch.setattr(copilot, "_parse", lambda line: parsed.append(line) or parse(line))
    _by_id()
    assert len(parsed) == 1 and b"permission.requested" in parsed[0]
