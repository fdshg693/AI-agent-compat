from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from agent_live import process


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
