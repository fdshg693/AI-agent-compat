from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from agent_live import process

ask_to_end = process.ask_to_end  # before the autouse fixture replaces it


def test_probe_reports_own_child_and_not_a_finished_one():
    before = time.time()
    child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        started = process.probe([child.pid])[child.pid]
        assert started is not None and abs(started - before) < 5
    finally:
        child.communicate(b"\n")
    assert process.probe([child.pid]) == {}


def test_probe_ignores_impossible_pids():
    assert process.probe([]) == {}
    assert process.probe([0, -1]) == {}


@pytest.mark.skipif(sys.platform == "win32", reason="ps is not used on Windows")
def test_without_ps_only_liveness_is_known(monkeypatch):
    def missing(*_args, **_kwargs):
        raise FileNotFoundError("ps")

    monkeypatch.setattr(process.subprocess, "run", missing)
    assert process.probe([os.getpid()]) == {os.getpid(): None}


@pytest.mark.skipif(sys.platform == "win32", reason="ps is not used on Windows")
def test_start_time_does_not_depend_on_the_language(monkeypatch):
    expected = process.probe([os.getpid()])
    monkeypatch.setenv("LC_ALL", "ja_JP.UTF-8")
    assert process.probe([os.getpid()]) == expected
    assert expected[os.getpid()] is not None


@pytest.mark.skipif(sys.platform == "win32", reason="ps is not used on Windows")
def test_command_lines():
    assert "pytest" in " ".join(process.command_lines([os.getpid(), 0])[os.getpid()])
    assert process.command_lines([]) == {}


@pytest.mark.skipif(sys.platform == "win32", reason="ps is not used on Windows")
def test_table_and_family():
    child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        processes = process.table()
        assert processes[child.pid].parent == os.getpid()
        assert processes[child.pid].started == process.probe([child.pid])[child.pid]
        assert child.pid in process.descendants(os.getpid(), processes)
        assert os.getpid() in process.ancestors(child.pid, processes)
        assert os.getpid() not in process.descendants(child.pid, processes)
    finally:
        child.communicate(b"\n")


def test_family_survives_a_loop():
    def child_of(parent):
        return process.Process(parent, 0.0, "x")

    processes = {1: child_of(2), 2: child_of(1), 3: child_of(2)}
    assert process.ancestors(3, processes) == {1, 2}
    assert process.descendants(1, processes) == {2, 3}


def test_a_reused_pid_is_not_still_running(monkeypatch):
    monkeypatch.setattr(process, "probe", lambda _pids: {1: 100.0, 2: 500.0, 3: None})
    assert process.still_running({1: 101.0, 2: 100.0, 3: 100.0, 4: 100.0}) == {1, 3}


def test_never_signals_a_process_group():
    for pid in (1, 0, -1):
        with pytest.raises((ValueError, OSError)):
            ask_to_end(pid)


def test_started_before():
    assert process.started_before(None, 100)
    assert process.started_before(101, 100)  # whole seconds only
    assert not process.started_before(103, 100)


_HOLD = """
import fcntl, sys
file = open(sys.argv[1])
fcntl.flock(file, fcntl.LOCK_EX)
print("held", flush=True)
input()
"""


@pytest.mark.skipif(sys.platform not in ("darwin", "linux"), reason="no way to ask for locks")
def test_held_locks(tmp_path):
    held, free = tmp_path / "held.lock", tmp_path / "free.lock"
    held.touch()
    free.touch()

    def hold():
        child = subprocess.Popen(
            [sys.executable, "-c", _HOLD, str(held)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )
        assert child.stdout.readline() == b"held\n"
        return child

    paths = [held, free, tmp_path / "missing.lock"]
    first = hold()
    try:
        assert process.held_locks(paths) == {held: first.pid}
        assert process.held_locks(paths) == {held: first.pid}
    finally:
        first.communicate(b"\n")
    assert process.held_locks(paths) == {}
    second = hold()  # the remembered holder is gone
    try:
        assert process.held_locks(paths) == {held: second.pid}
    finally:
        second.communicate(b"\n")
