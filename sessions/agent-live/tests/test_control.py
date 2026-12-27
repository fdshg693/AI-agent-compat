"""Stopping: made-up machines for every refusal, real child processes for the signal."""

from __future__ import annotations

import io
import os
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from agent_live import cli, control, process
from agent_live.model import AVAILABLE, Action, Session
from agent_live.process import Process
from agent_live.providers import PROVIDERS, claude
from agent_live.providers.base import Provider
from agent_live.query import collect

ask_to_end = process.ask_to_end  # before the autouse fixture replaces it
posix = pytest.mark.skipif(sys.platform == "win32", reason="no request to end on Windows")
START = 1_000_000.0


class World:
    """One made-up tool whose sessions and processes a test can change at any moment."""

    def __init__(self, monkeypatch) -> None:
        self.sessions = [_session("a", 7)]
        self.processes = {
            7: Process(1, START, "tool"),
            os.getpid(): Process(1, START, "python"),
        }
        self.stopped: list[int] = []
        self.ends = True
        self.by_signal = True
        monkeypatch.setattr(
            process,
            "probe",
            lambda pids: {p: self.processes[p].started for p in pids if p in self.processes},
        )
        monkeypatch.setattr(process, "table", lambda: dict(self.processes))
        monkeypatch.setattr(process, "ask_to_end", self._end)
        monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)

    def _end(self, pid: int) -> None:
        self.stopped.append(pid)
        if self.ends:
            del self.processes[pid]
            self.sessions = [s for s in self.sessions if s.pid != pid]

    def load(self, _tools=None) -> list[Provider]:
        world = self

        class Fake(Provider):
            name = "claude"

            def sessions(self):
                return [replace(s) for s in world.sessions]

            def stops_by_signal(self, _session):
                return world.by_signal

        return [Fake()]

    def examine(self, id_: str = "a") -> control.Target:
        providers = self.load()
        snapshot = collect(providers)
        return control.examine(
            next(s for s in snapshot.sessions if s.id == id_), snapshot, providers
        )

    def stop(self, target=None) -> control.Stopped:
        return control.stop(target or self.examine(), self.load, timeout=0, leftover_timeout=0)


def _session(id_, pid, **fields) -> Session:
    values = {"state": "idle", "state_basis": "test", "pid_shared": False, "stop": AVAILABLE}
    return Session(tool="claude", id=id_, pid=pid, **{**values, **fields})


@pytest.fixture
def world(monkeypatch) -> World:
    return World(monkeypatch)


def test_stops_only_the_chosen_session(world):
    world.sessions.append(_session("b", 8))
    world.processes[8] = Process(1, START, "tool")
    assert world.stop().leftovers == {}
    assert world.stopped == [7]
    assert [s.id for s in world.sessions] == ["b"]


def _unavailable(world):
    world.sessions[0].stop = Action(False, "because of the test")


def _shared(world):
    world.sessions.append(_session("b", 7))


def _dead(world):
    del world.processes[7]


def _no_start_time(world):
    world.processes[7] = Process(1, None, "tool")


def _runs_this_command(world):
    world.processes[7] = Process(1, START, "tool")
    world.processes[70] = Process(7, START, "sh")
    world.processes[os.getpid()] = Process(70, START, "python")


def _started_another_session(world):
    world.processes[70] = Process(7, START, "sh")
    world.processes[8] = Process(70, START, "tool")
    world.sessions.append(_session("b", 8))


REFUSALS = {
    "because of the test": _unavailable,
    "other sessions too": _shared,
    "just ended": _dead,
    "start time": _no_start_time,
    "inside that session": _runs_this_command,
    "stop them first: claude:b": _started_another_session,
}


@pytest.mark.parametrize(("reason", "change"), REFUSALS.items(), ids=lambda v: str(v)[:12])
def test_refuses(world, reason, change):
    change(world)
    with pytest.raises(control.RefusedError, match=reason):
        world.examine()


@pytest.mark.parametrize(("reason", "change"), REFUSALS.items(), ids=lambda v: str(v)[:12])
def test_refuses_what_changed_after_the_question(world, reason, change):
    target = world.examine()
    change(world)
    with pytest.raises(control.RefusedError, match=reason):
        world.stop(target)
    assert world.stopped == []


def test_refuses_its_own_session_by_the_variable(world, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "a")
    with pytest.raises(control.RefusedError, match="inside that session"):
        world.examine()


def test_without_a_process_table_only_the_tool_can_stop(world, monkeypatch):
    monkeypatch.setattr(process, "table", lambda: None)
    with pytest.raises(control.RefusedError, match="cannot be examined"):
        world.examine()
    world.by_signal = False
    assert world.examine().children == {}


@pytest.mark.parametrize(
    ("reason", "sessions", "started"),
    [
        ("closed or opened elsewhere", [], START),
        ("closed or opened elsewhere", [_session("a", 7), _session("a", 8)], START),
        ("no longer the session", [_session("a", 8)], START),
        ("belongs to another process", [_session("a", 7)], START + 60),
        ("was idle and is busy", [_session("a", 7, state="busy")], START),
    ],
)
def test_refuses_another_session_or_process(world, reason, sessions, started):
    target = world.examine()
    world.sessions = sessions
    world.processes[7] = Process(1, started, "tool")
    world.processes[8] = Process(1, START, "tool")
    with pytest.raises(control.RefusedError, match=reason):
        world.stop(target)
    assert world.stopped == []


def test_a_sent_signal_is_not_success(world):
    world.ends = False
    with pytest.raises(control.FailedError, match="still running"):
        world.stop()
    assert world.stopped == [7]


def test_a_session_that_opens_again_is_a_failure(world, monkeypatch):
    def reopen(pid):
        world._end(pid)
        world.sessions = [_session("a", 9)]

    monkeypatch.setattr(process, "ask_to_end", reopen)
    with pytest.raises(control.FailedError, match="open again .pid 9"):
        world.stop()


def test_a_failing_request_is_reported(world, monkeypatch):
    def refuse(_pid):
        raise PermissionError("not yours")

    monkeypatch.setattr(process, "ask_to_end", refuse)
    with pytest.raises(control.FailedError, match="not yours"):
        world.stop()


def test_reports_what_is_left_and_counts_subagents(world):
    world.sessions.append(_session("sub", 7, parent_id="a", pid_shared=True))
    world.processes[70] = Process(7, START, "server")
    target = world.examine()
    assert target.subagents == 1
    assert world.stop(target).leftovers == {70: Process(7, START, "server")}


# ---------------------------------------------------------------- which sessions can be stopped


@pytest.mark.parametrize(
    ("tool", "origin", "shared", "reason"),
    [
        ("claude", "terminal", False, None),
        ("claude", "vscode", False, None),
        ("claude", "print", False, None),
        ("claude", "sdk", False, None),
        ("claude", "background", False, None),
        ("claude", "claude-desktop", False, "how it was started"),
        ("claude", "unknown", False, "how it was started"),
        ("codex", "terminal", False, None),
        ("codex", "print", False, None),
        ("codex", "terminal", True, "other sessions"),
        ("codex", "terminal", None, "cannot tell whether"),
        ("codex", "vscode", True, "its panel"),
        ("codex", "server", True, "app server"),
        ("codex", "unknown", None, "how it was started"),
        ("copilot", "terminal", False, None),
        ("copilot", "print", False, None),
        ("copilot", "terminal", True, "other sessions"),
        ("copilot", "vscode", True, "its chat"),
        ("copilot", "server", True, "Copilot server"),
        ("kilo", "print", False, "not supported for Kilo"),
        ("kilo", "vscode", True, "not supported for Kilo"),
    ],
)
@posix
def test_support_table(claude_home, tool, origin, shared, reason):
    session = Session(
        tool=tool, id="a", state="busy", state_basis="t", origin=origin, pid=7, pid_shared=shared
    )
    action = PROVIDERS[tool]().stop_action(session)
    assert action.available is (reason is None)
    assert reason is None or reason in action.reason


@pytest.mark.parametrize("tool", ["claude", "codex", "copilot"])
@pytest.mark.parametrize("origin", ["terminal", "background"])
def test_subagents_cannot_be_stopped_alone(claude_home, tool, origin):
    session = _session("sub", 7, parent_id="top", origin=origin)
    action = PROVIDERS[tool]().stop_action(session)
    assert not action.available and "parent" in action.reason


def test_nothing_is_cut_off_on_windows(claude_home, monkeypatch):
    monkeypatch.setattr(process, "CAN_ASK_TO_END", False)
    provider = PROVIDERS["claude"]()
    assert not provider.stop_action(_session("a", 7, origin="terminal")).available
    assert provider.stop_action(_session("a", 7, origin="background")).available
    with pytest.raises(OSError):
        ask_to_end(7)


def test_a_background_session_is_stopped_by_its_job_id(claude_home, monkeypatch):
    claude_home.add(101, "abcdefgh-1", kind="bg", jobId="job1")
    claude_home.add(102, "ijklmnop-2", kind="bg")
    asked = []
    monkeypatch.setattr(claude, "run_stop_command", lambda root, job: asked.append((root, job)))
    provider = PROVIDERS["claude"]()
    for session in provider.sessions():
        provider.stop(session)
    assert asked == [(claude_home.root, "job1"), (claude_home.root, "ijklmnop")]


def test_the_folder_is_quoted_in_the_command_to_continue(claude_home):
    session = _session("a", 7, origin="terminal", cwd="/x/my app; rm")
    (line,) = PROVIDERS["claude"]().after_stop(session)
    assert line == "continue: cd '/x/my app; rm' && claude --resume a"


# ---------------------------------------------------------------- the command


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture
def stop(world, monkeypatch):
    monkeypatch.setattr(cli, "load", world.load)
    monkeypatch.setattr(control, "_LEFTOVER_SECONDS", 0)

    def run(*argv, stdin=None):
        monkeypatch.setattr(sys, "stdin", stdin or io.StringIO("y\n"))
        return cli.main(["stop", *argv])

    return run


def test_without_a_terminal_yes_is_needed(world, stop, capsys):
    assert stop("a") == 3
    assert "--yes" in capsys.readouterr().err
    assert world.stopped == []
    assert stop("a", "--yes") == 0
    assert world.stopped == [7]
    assert "stopped claude:a" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("answer", "code"), [("y\n", 0), ("yes\n", 0), ("\n", 3), ("n\n", 3), ("", 3)]
)
def test_the_question(world, stop, answer, code):
    assert stop("a", stdin=Terminal(answer)) == code
    assert world.stopped == ([7] if code == 0 else [])


def test_exit_codes(world, stop, monkeypatch, capsys):
    assert stop("zzz", "--yes") == 1
    world.sessions.append(_session("b", 8, stop=Action(False, "because\x1b of the test")))
    assert stop("b", "--yes") == 3
    assert "because of the test" in capsys.readouterr().err
    monkeypatch.setattr(control, "_wait_for_end", lambda started, _timeout: set(started))
    assert stop("a", "--yes") == 4
    assert "nothing stronger" in capsys.readouterr().err


def test_an_ambiguous_id_stops_nothing(world, stop):
    world.sessions = [_session("ab", 7), _session("ac", 8)]
    assert stop("a", "--yes") == 2
    assert world.stopped == []


@pytest.mark.parametrize("argv", [["--json", "stop", "a"], ["--all", "stop", "a"]])
def test_options_of_the_list_are_refused(world, argv):
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2


# ---------------------------------------------------------------- real processes

_POLITE = """
import signal, subprocess, sys, time
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
"""
_DEAF = "import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
_WAIT = "print('ready', flush=True)\ntime.sleep(60)\n"


@pytest.fixture
def real(tmp_path, monkeypatch):
    """A made-up Claude Code registry whose processes are real children of this test."""
    monkeypatch.setenv("AGENT_LIVE_HOME", str(tmp_path))
    for key in ("AGENT_LIVE_CLAUDE_DIR", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(process, "ask_to_end", ask_to_end)
    folder = tmp_path / ".claude" / "sessions"
    folder.mkdir(parents=True)
    children = []

    def start(id_: str, code: str) -> subprocess.Popen:
        child = subprocess.Popen(
            [sys.executable, "-c", code + _WAIT], stdout=subprocess.PIPE, text=True
        )
        children.append(child)
        assert child.stdout.readline() == "ready\n"
        started = datetime.fromtimestamp(process.probe([child.pid])[child.pid], timezone.utc)
        when = started.strftime("%a %b %d %H:%M:%S %Y")
        (folder / f"{child.pid}.json").write_text(
            f'{{"pid":{child.pid},"sessionId":"{id_}","kind":"interactive","entrypoint":"cli",'
            f'"status":"idle","procStart":"{when}"}}',
            encoding="utf-8",
        )
        return child

    yield start
    for child in children:
        child.kill()
        child.wait()
        child.stdout.close()


def _load() -> list[Provider]:
    return [PROVIDERS["claude"]()]


def _target(id_: str) -> control.Target:
    providers = _load()
    snapshot = collect(providers)
    return control.examine(next(s for s in snapshot.sessions if s.id == id_), snapshot, providers)


@posix
def test_ends_a_real_process_and_leaves_the_other(real):
    chosen, other = real("chosen", _POLITE), real("other", _POLITE)
    result = control.stop(_target("chosen"), _load)
    assert result.leftovers == {} and result.seconds < 8
    assert chosen.wait(1) == 0
    assert other.poll() is None


@posix
def test_a_process_that_ignores_the_request_is_left_alone(real):
    child = real("deaf", _DEAF)
    with pytest.raises(control.FailedError, match="still running"):
        control.stop(_target("deaf"), _load, timeout=0.5)
    assert child.poll() is None


@posix
def test_finds_a_real_process_that_was_left_behind(real):
    child = real(
        "parent",
        "import subprocess, sys, time\n"
        "sub = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n",
    )
    below = process.descendants(child.pid, process.table())
    try:
        result = control.stop(_target("parent"), _load, leftover_timeout=0.5)
        assert set(result.leftovers) == below and len(below) == 1
        assert child.pid not in process.probe([child.pid])  # a zombie has ended
    finally:
        for pid in below:
            os.kill(pid, 9)
