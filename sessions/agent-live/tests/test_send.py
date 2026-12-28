"""Sending: made-up machines for every refusal, made-up tools that write the conversation."""

from __future__ import annotations

import io
import json
import os
import socket
import sys
import tempfile
import threading
from dataclasses import replace
from pathlib import Path

import pytest

from agent_live import cli, control, process
from agent_live.model import AVAILABLE, Action, Delivery, Saved, Session
from agent_live.process import Process
from agent_live.providers import PROVIDERS, base, claude, codex
from agent_live.providers.base import ArrivedError, Provider, Watch

ID = "00000000-0000-4000-8000-00000000000a"
posix = pytest.mark.skipif(sys.platform == "win32", reason="needs a POSIX system")


def _session(id_, pid, *, tool="claude", **fields) -> Session:
    values = {"state": "idle", "state_basis": "test", "pid_shared": False, "stop": AVAILABLE}
    return Session(tool=tool, id=id_, pid=pid, **{**values, **fields})


class World:
    """One made-up tool with one open session, and a record of what it was asked to do."""

    def __init__(self, monkeypatch, folder: Path) -> None:
        self.sessions = [_session(ID, 7, send=AVAILABLE)]
        self.processes = {7: Process(1, 0.0, "tool"), os.getpid(): Process(1, 0.0, "python")}
        self.stopped: list[int] = []
        self.folder = folder
        self.log: list[tuple] = []
        self.warning: str | None = None
        self.restartable = AVAILABLE
        self.known = True
        self.problem: str | None = None
        self.outcome: Delivery | Exception = Delivery(True, "delivered")
        for variable in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"):
            monkeypatch.delenv(variable, raising=False)
        monkeypatch.setattr(control.shutil, "which", lambda name: f"/bin/{name}")
        monkeypatch.setattr(
            process,
            "probe",
            lambda pids: {p: self.processes[p].started for p in pids if p in self.processes},
        )
        monkeypatch.setattr(process, "table", lambda: dict(self.processes))
        monkeypatch.setattr(process, "ask_to_end", self._end)

    def _end(self, pid: int) -> None:
        self.stopped.append(pid)
        del self.processes[pid]
        self.sessions = [s for s in self.sessions if s.pid != pid]

    def _answer(self, *entry):
        self.log.append(entry)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome

    def load(self, _tools=None):
        world = self

        class Fake(Provider):
            name = "claude"

            def sessions(self):
                if world.warning:
                    self.warn(world.warning)
                return [replace(s) for s in world.sessions]

            def restart_action(self, _session):
                return world.restartable

            def message_problem(self, _message, *, resuming, origin):
                return world.problem

            def extra_problem(self, _saved, extra):
                return "keeps its options" if "--bad" in extra else None

            def saved(self, session_id):
                return Saved(session_id, world.folder, str(world.folder)) if world.known else None

            def send(self, session, _saved, message):
                return world._answer("send", session.id, message)

            def resume_command(self, saved, message, extra):
                return ["tool", "resume", saved.id, *extra, message]

            def resume(self, saved, message, extra):
                assert not any(s.id == saved.id for s in world.sessions)
                return world._answer("resume", saved.id, message, *extra)

        return [Fake()]


@pytest.fixture
def world(monkeypatch, tmp_path) -> World:
    return World(monkeypatch, tmp_path)


@pytest.fixture
def send(world, monkeypatch):
    monkeypatch.setattr(cli, "load", world.load)
    monkeypatch.setattr(control, "_LEFTOVER_SECONDS", 0)

    def run(*argv, stdin=None):
        monkeypatch.setattr(sys, "stdin", stdin or io.StringIO(""))
        return cli.main(["send", *argv])

    return run


def close(world) -> None:
    world.sessions = []
    world.processes.pop(7)


# ---------------------------------------------------------------- while it runs


def test_an_open_session_gets_the_message_and_keeps_running(world, send, capsys):
    assert send(ID, "hello") == 0
    assert world.log == [("send", ID, "hello")] and world.stopped == []
    assert "delivered" in capsys.readouterr().out


def test_an_unconfirmed_message_has_its_own_exit_code(world, send, capsys):
    world.outcome = Delivery(False, "waiting for approval", ("press\x1b Deliver",))
    assert send(ID, "hello") == 5
    out = capsys.readouterr().out
    assert "waiting for approval" in out and "press Deliver" in out


def _needs_restart(world, _monkeypatch):
    world.sessions[0].send = Action(False, "use --restart")


def _own_variable(world, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", ID)


def _own_process(world, _monkeypatch):
    world.processes[os.getpid()] = Process(7, 0.0, "python")


def _no_table(_world, monkeypatch):
    monkeypatch.setattr(process, "table", lambda: None)


def _no_conversation(world, _monkeypatch):
    world.known = False


def _bad_text(world, _monkeypatch):
    world.problem = "run as a command"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (_needs_restart, "use --restart"),
        (_own_variable, "inside that session"),
        (_own_process, "inside that session"),
        (_no_table, "cannot be examined"),
        (_no_conversation, "could not be checked"),
        (_bad_text, "run as a command"),
    ],
)
def test_refuses_to_send(world, send, monkeypatch, capsys, change, reason):
    change(world, monkeypatch)
    assert send(ID, "hello") == 3
    assert reason in capsys.readouterr().err
    assert world.log == [] and world.stopped == []


def test_a_failure_to_send_is_reported(world, send, capsys):
    world.outcome = OSError("socket gone")
    assert send(ID, "hello") == 4
    assert "socket gone" in capsys.readouterr().err


# ---------------------------------------------------------------- restart


def test_restart_stops_first_and_continues_the_same_session(world, send):
    world.sessions.append(_session("other", 8))
    world.processes[8] = Process(1, 0.0, "tool")
    assert send(ID, "hello", "--restart", "--yes", "--resume-arg=--mode=x") == 0
    assert world.stopped == [7]
    assert world.log == [("resume", ID, "hello", "--mode=x")]


def test_restart_needs_an_answer(world, send, capsys):
    assert send(ID, "hello", "--restart") == 3
    assert "--yes" in capsys.readouterr().err
    assert world.stopped == [] and world.log == []


@pytest.mark.parametrize("change", ["restartable", "known", "warning", "problem", "folder"])
def test_nothing_is_stopped_when_continuing_cannot_work(world, send, tmp_path, change):
    value = {
        "restartable": Action(False, "no"),
        "known": False,
        "warning": "unreadable",
        "problem": "bad text",
        "folder": tmp_path / "gone",
    }[change]
    setattr(world, change, value)
    assert send(ID, "hello", "--restart", "--yes") == 3
    assert world.stopped == [] and world.log == []


def test_nothing_is_stopped_for_arguments_that_cannot_be_used(world, send):
    assert send(ID, "hello", "--restart", "--yes", "--resume-arg=--bad") == 3
    assert world.stopped == [] and world.log == []


def test_nothing_is_stopped_without_the_command_of_the_tool(world, send, monkeypatch):
    monkeypatch.setattr(control.shutil, "which", lambda _name: None)
    assert send(ID, "hello", "--restart", "--yes") == 3
    assert world.stopped == []


def test_a_session_that_does_not_end_is_not_continued(world, send, monkeypatch):
    monkeypatch.setattr(control, "_wait_for_end", lambda started, _timeout: set(started))
    assert send(ID, "hello", "--restart", "--yes") == 4
    assert world.log == []


def test_a_failed_restart_gives_the_message_back(world, send, capsys):
    world.outcome = OSError("not trusted")
    assert send(ID, "two\nlines; rm", "--restart", "--yes") == 4
    assert world.stopped == [7]
    err = capsys.readouterr().err
    assert "not trusted" in err and "was not sent" in err
    assert f"cd {world.folder} && tool resume {ID} 'two\nlines; rm'" in err


def test_a_message_that_went_to_a_copy_is_a_failure(world, send, capsys):
    world.outcome = ArrivedError("claude made a copy, 1234")
    assert send(ID, "hello", "--restart", "--yes") == 4
    err = capsys.readouterr().err
    assert "made a copy" in err and "was not sent" not in err


# ---------------------------------------------------------------- closed sessions


def test_a_closed_session_needs_the_tool_and_the_full_id(world, send):
    close(world)
    for ref in (ID, f"claude:{ID[:8]}", f"nothing:{ID}", "claude:*", f"claude:../{ID}"):
        assert send(ref, "hello") == 1
    assert world.log == []
    assert send(f"claude:{ID}", "hello") == 0
    assert world.log == [("resume", ID, "hello")]


def test_an_unknown_closed_session(world, send):
    close(world)
    world.known = False
    assert send(f"claude:{ID}", "hello") == 1


def test_never_continues_what_may_be_open(world, send, capsys):
    close(world)
    world.warning = "skipped unreadable session file(s)"
    assert send(f"claude:{ID}", "hello") == 4
    assert "cannot make sure" in capsys.readouterr().err
    assert world.log == []


def test_looks_again_right_before_continuing(world):
    saved = Saved(ID, world.folder, str(world.folder))
    with pytest.raises(control.NotSentError, match="is open"):
        control.resume(saved, "claude", "hello", [], world.load)
    assert world.log == []


# ---------------------------------------------------------------- the text


def test_where_the_message_comes_from(world, send, tmp_path):
    file = tmp_path / "message.txt"
    file.write_text('- "a"\n\\ 日本\n', encoding="utf-8")
    assert send(ID, "--file", str(file)) == 0
    assert send(ID, stdin=io.StringIO("from a pipe\n")) == 0
    assert send(ID, "-", stdin=io.StringIO("dash")) == 0
    assert send(ID, "--", "--yes") == 0
    assert [entry[2] for entry in world.log] == [
        '- "a"\n\\ 日本',
        "from a pipe",
        "dash",
        "--yes",
    ]


@pytest.mark.parametrize(
    "argv", [[" \n"], ["a\0b"], ["x" * 100_001], ["a", "--file", "b"], ["--file", "/nowhere/x"]]
)
def test_unusable_messages(world, send, argv):
    with pytest.raises(SystemExit) as exc:
        send(ID, *argv)
    assert exc.value.code == 2
    assert world.log == []


def test_resume_arguments_need_a_restart(world, send):
    assert send(ID, "hello", "--resume-arg=-x") == 3
    assert world.log == []


# ---------------------------------------------------------------- what each tool allows

LIVE = "live"
RESTART = "restart"


@pytest.mark.parametrize(
    ("tool", "origin", "shared", "ways"),
    [
        ("claude", "terminal", False, {LIVE, RESTART}),
        ("claude", "vscode", False, {LIVE}),
        ("claude", "background", False, {LIVE, RESTART}),
        ("claude", "print", False, {RESTART}),
        ("claude", "sdk", False, {RESTART}),
        ("claude", "claude-desktop", False, set()),
        ("codex", "terminal", False, {LIVE}),
        ("codex", "vscode", True, {LIVE}),
        ("codex", "print", False, {RESTART}),
        ("codex", "server", True, set()),
        ("codex", "unknown", None, set()),
        ("copilot", "terminal", False, {RESTART}),
        ("copilot", "print", False, {RESTART}),
        ("copilot", "terminal", True, set()),
        ("copilot", "vscode", True, set()),
        ("kilo", "print", False, set()),
        ("cline", "unknown", None, set()),
    ],
)
@posix
def test_support_table(claude_home, tool, origin, shared, ways):
    provider = PROVIDERS[tool]()
    provider._sockets = {7: "/somewhere"}
    session = Session(
        tool=tool, id=ID, state="busy", state_basis="t", origin=origin, pid=7, pid_shared=shared
    )
    live, restart = provider.send_action(session), provider.restart_action(session)
    assert live.available is (LIVE in ways) and restart.available is (RESTART in ways)
    assert live.available or live.reason
    assert restart.available or restart.reason
    if not live.available and tool != "cline":
        assert ("--restart" in live.reason) is (RESTART in ways)


@pytest.mark.parametrize("tool", ["claude", "codex", "copilot"])
def test_subagents_take_no_messages(claude_home, tool):
    session = _session("sub", 7, parent_id="top", origin="terminal")
    provider = PROVIDERS[tool]()
    assert not provider.send_action(session).available
    assert not provider.restart_action(session).available


def test_commands_are_not_sent_where_they_would_run(claude_home):
    problem = PROVIDERS["claude"]().message_problem
    assert problem("/clear", resuming=True, origin="terminal")
    assert problem("!ls", resuming=False, origin="background")
    assert not problem("/clear", resuming=False, origin="terminal")


# ---------------------------------------------------------------- Claude Code


@pytest.fixture
def quick(monkeypatch):
    for name in ("_ARRIVE_SECONDS", "_READ_SECONDS", "_RESUME_SECONDS"):
        monkeypatch.setattr(claude, name, 0.3)
    for name in ("_START_SECONDS", "_BUSY_SECONDS"):
        monkeypatch.setattr(codex, name, 0.3)
    monkeypatch.setattr(base, "_WRITTEN_SECONDS", 0.3)


def conversation(claude_home, tmp_path, **first) -> Path:
    path = claude_home.root / "projects" / "-demo" / f"{ID}.jsonl"
    path.parent.mkdir(parents=True)
    records = [{"type": "mode"}, {"type": "user", "cwd": str(tmp_path), "entrypoint": "cli"}]
    records[1].update(first)
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path


def add(path: Path, *records: dict) -> None:
    with open(path, "a", encoding="utf-8") as file:
        for record in records:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")


def enqueued(text: str) -> dict:
    return {"type": "queue-operation", "operation": "enqueue", "content": text}


def test_saved_reads_the_first_folder_and_the_origin(claude_home, tmp_path):
    path = conversation(claude_home, tmp_path, entrypoint="claude-vscode")
    add(path, {"type": "user", "cwd": "/elsewhere"})
    assert PROVIDERS["claude"]().saved(ID) == Saved(ID, path, str(tmp_path), "vscode")
    assert PROVIDERS["claude"]().saved(ID.replace("a", "b")) is None


@posix
@pytest.mark.parametrize(
    ("answer", "confirmed", "summary"),
    [
        (None, False, "waiting for approval"),
        ([enqueued('say "hi"\n日本')], True, "when the current step ends"),
        (
            [
                enqueued('say "hi"\n日本'),
                {
                    "type": "user",
                    "origin": {"kind": "peer"},
                    "message": {"content": 'Another session sent:\nsay "hi"\n日本\n\nNote'},
                },
            ],
            True,
            "delivered",
        ),
    ],
)
def test_the_socket(claude_home, tmp_path, quick, answer, confirmed, summary):
    path = conversation(claude_home, tmp_path)
    text = 'say "hi"\n日本'
    received = []
    # The path of a socket is limited to about 100 characters.
    with tempfile.TemporaryDirectory(dir="/tmp") as folder, socket.socket(socket.AF_UNIX) as server:
        address = f"{folder}/s"
        server.bind(address)
        server.listen()

        def serve():
            connection, _ = server.accept()
            with connection:
                received.append(connection.makefile().read())
            add(path, *(answer or ()))

        thread = threading.Thread(target=serve)
        thread.start()
        claude_home.add(101, ID, messagingSocketPath=address)
        provider = PROVIDERS["claude"]()
        (session,) = provider.sessions()
        assert provider.send_action(session).available
        delivery = provider.send(session, provider.saved(ID), text)
        thread.join()
    assert json.loads(received[0]) == {"type": "user", "message": {"role": "user", "content": text}}
    assert received[0].endswith("\n")
    assert delivery.confirmed is confirmed and summary in delivery.summary


@posix
def test_only_a_socket_is_written_to(claude_home, tmp_path):
    file = tmp_path / "file"
    file.write_text("")
    with pytest.raises(OSError, match="not a socket"):
        claude._post(str(file), "hello")
    assert file.read_text() == ""


def test_without_a_socket_nothing_can_be_sent(claude_home):
    claude_home.add(101, ID)
    provider = PROVIDERS["claude"]()
    (session,) = provider.sessions()
    assert not provider.send_action(session).available


def test_what_the_model_says_or_a_tool_prints_is_not_the_message():
    said = {"type": "assistant", "message": {"content": [{"type": "text", "text": "go"}]}}
    printed = {"type": "user", "message": {"content": [{"type": "tool_result", "content": "go"}]}}
    typed = {"type": "user", "message": {"content": "let it go"}}
    for record in (said, printed, typed, enqueued("go now")):
        assert not claude._read(record, "go") and not claude._queued(record, "go")


def test_a_session_from_the_background_keeps_its_options(claude_home, tmp_path):
    conversation(claude_home, tmp_path)
    provider = PROVIDERS["claude"]()
    saved = provider.saved(ID)
    assert provider.extra_problem(saved, ["--model=x"]) is None
    (claude_home.root / "jobs" / ID[:8]).mkdir(parents=True)
    assert "copy" in provider.extra_problem(saved, ["--model=x"])
    assert provider.extra_problem(saved, []) is None


@pytest.fixture
def resumed(claude_home, tmp_path, quick, monkeypatch):
    """Runs ``resume`` against a made-up ``claude --bg --resume``."""
    path = conversation(claude_home, tmp_path)

    def run(printed: str, *records: dict):
        def fake(command, cwd, _env):
            assert command[:4] == ["claude", "--bg", "--resume", ID]
            assert command[-2:] == ["--", "-hello"] and cwd == str(tmp_path)
            add(path, *records)
            return printed

        monkeypatch.setattr(claude, "_resume_in_background", fake)
        provider = PROVIDERS["claude"]()
        return provider.resume(provider.saved(ID), "-hello", [])

    return run


def test_resume_in_the_background(resumed):
    printed = f"backgrounded · {ID[:8]}\n  claude agents\n"
    delivery = resumed(printed, {"type": "user", "message": {"content": "-hello"}})
    assert delivery.confirmed and f"claude attach {ID[:8]}" in delivery.notes[0]
    assert not resumed(printed).confirmed


def test_a_copy_is_noticed(resumed):
    with pytest.raises(ArrivedError, match="abcdef12"):
        resumed("note: session is already running\nbackgrounded · abcdef12\n")


# ---------------------------------------------------------------- Codex and Copilot


def codex_message(text: str) -> dict:
    content = [{"type": "input_text", "text": text}]
    return {"type": "response_item", "payload": {"role": "user", "content": content}}


@pytest.mark.parametrize(
    ("state", "taken", "confirmed", "summary"),
    [
        ("idle", True, True, "delivered"),
        ("idle", False, False, "has not taken it"),
        ("busy", False, False, "current response ends"),
    ],
)
def test_codex_queue(claude_home, tmp_path, quick, monkeypatch, state, taken, confirmed, summary):
    rollout = tmp_path / "rollout.jsonl"
    rollout.write_text("")
    asked = []

    def queue(command, _env):
        asked.append(command)
        if taken:
            add(rollout, codex_message("- hi"))

    monkeypatch.setattr(codex, "_queue", queue)
    session = _session(ID, 7, state=state, origin="terminal")
    delivery = PROVIDERS["codex"]().send(session, Saved(ID, rollout, None), "- hi")
    assert asked == [["codex", "queue", f"--thread={ID}", "--message=- hi"]]
    assert delivery.confirmed is confirmed and summary in delivery.summary


@pytest.mark.parametrize("tool", ["codex", "copilot"])
def test_resume_until_the_answer(claude_home, tmp_path, quick, monkeypatch, tool):
    log = tmp_path / "log.jsonl"
    log.write_text("")
    record = {
        "codex": codex_message("- hi"),
        "copilot": {"type": "user.message", "data": {"content": "- hi"}},
    }[tool]
    provider = PROVIDERS[tool]()
    saved = Saved(ID, log, str(tmp_path))
    asked = []

    def outcome(code: int, *records):
        def fake(command, cwd, _env):
            asked.append(command)
            assert cwd == str(tmp_path)
            add(log, *records)
            return code

        monkeypatch.setattr(base, "run_visibly", fake)
        return provider.resume(saved, "- hi", ["-x"])

    assert outcome(0, record).confirmed
    assert not outcome(0).confirmed
    with pytest.raises(ArrivedError):
        outcome(1, record)
    with pytest.raises(OSError, match="exit code 1"):
        outcome(1)
    assert (
        asked[0]
        == {
            "codex": ["codex", "exec", "-x", "resume", ID, "--", "- hi"],
            "copilot": ["copilot", f"--resume={ID}", "-x", "--prompt=- hi"],
        }[tool]
    )


# ---------------------------------------------------------------- the pieces below


def test_watch_ignores_what_was_there_before(tmp_path):
    path = tmp_path / "log.jsonl"
    path.write_text(json.dumps({"t": "hi"}) + "\n")
    watch = Watch(path, "hi")
    assert not watch.seen(lambda _r: True)
    with open(path, "a") as file:
        file.write('{"t": "hi"')
    assert not watch.seen(lambda _r: True)  # half written
    with open(path, "a") as file:
        file.write("}\n")
    assert watch.seen(lambda r: r == {"t": "hi"})


@posix
def test_a_screen_of_our_own(tmp_path):
    mark = tmp_path / "mark"
    code = (
        "import sys, time\nassert sys.stdin.isatty()\n"
        "print('x' * 200000, flush=True)\nopen('mark', 'w').close()\n"
        "while True: print('more', flush=True)\n"
    )
    held, _ = process.run_on_screen(
        [sys.executable, "-c", code],
        cwd=str(tmp_path),
        env=dict(os.environ),
        until=mark.exists,
        timeout=20,
    )
    assert held
    held, printed = process.run_on_screen(
        [sys.executable, "-c", "print('\\x1b[1mno\\x1b[0m')"],
        cwd=str(tmp_path),
        env=dict(os.environ),
        until=lambda: False,
        timeout=20,
    )
    assert not held and printed.split() == ["no"]
