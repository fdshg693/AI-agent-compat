"""Databases are read from a copy: complete, made once per run, and leaving nothing behind."""

import os
import signal
import sqlite3
import subprocess
import sys
import tempfile

import pytest

from agent_logs import cli, readers


@pytest.fixture(autouse=True)
def temp(tmp_path, monkeypatch):
    """The folder that temporary copies go to."""
    folder = tmp_path / "temp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


@pytest.fixture
def db(tmp_path):
    """A WAL database whose only row is still in the WAL, and the connection that keeps it open."""
    path = tmp_path / "logs" / "a.db"
    path.parent.mkdir()
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("CREATE TABLE t (x)")
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.execute("INSERT INTO t VALUES (1)")
    yield path, conn
    conn.close()


def _rows(path, **kwargs):
    with readers.open_sqlite(path, **kwargs) as conn:
        return [r["x"] for r in conn.execute("SELECT x FROM t ORDER BY x")]


def _files(folder):
    return {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("tool", ["antigravity", "cline", "codex", "cursor", "kilo"])
def test_nothing_is_left_next_to_the_logs(fixture_home, capsys, temp, tool):
    root = fixture_home(tool).parent
    dbs = [p for p in root.rglob("*") if p.is_file() and p.read_bytes()[:6] == b"SQLite"]
    assert dbs
    for path in dbs:
        conn = sqlite3.connect(path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.close()
    before = _files(root)
    for command in (["sources"], ["sessions"], ["search", "e"], ["export"], ["activity"]):
        cli.main([*command, "--tool", tool])
    assert _files(root) == before
    assert not list(temp.iterdir())


def test_rows_in_the_wal_are_read(db, temp):
    path, _conn = db
    before = _files(path.parent)
    assert _rows(path) == [1]
    assert _files(path.parent) == before
    assert not list(temp.iterdir())


def test_a_link_to_a_database_finds_its_wal(db, tmp_path):
    link = tmp_path / "link.db"
    try:
        link.symlink_to(db[0])
    except OSError:
        pytest.skip("needs the right to make links")
    assert _rows(link) == [1]


def test_a_copy_that_mixes_two_states_is_made_again(db, monkeypatch):
    path, conn = db
    real, copied = readers.shutil.copyfile, []

    def copyfile(src, dst):
        real(src, dst)
        copied.append(src)
        if len(copied) == 1:  # the old database would be combined with the new WAL
            conn.execute("INSERT INTO t VALUES (2)")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.execute("INSERT INTO t VALUES (3)")

    monkeypatch.setattr(readers.shutil, "copyfile", copyfile)
    assert _rows(path) == [1, 2, 3]
    assert copied.count(path.resolve()) == 2


def test_a_database_that_keeps_changing_is_an_error_without_the_name_of_the_copy(
    db, monkeypatch, temp
):
    monkeypatch.setattr(readers, "_copy_state", lambda _src: (object(),))
    monkeypatch.setattr(readers.time, "sleep", lambda _s: None)
    with pytest.raises(OSError, match="kept changing") as caught:
        _rows(db[0])
    assert str(temp) not in str(caught.value) and str(db[0]) in str(caught.value)


def test_a_failed_copy_does_not_name_the_copy(db, monkeypatch, temp):
    def copyfile(src, dst):
        raise OSError(28, "No space left on device", str(src), None, str(dst))

    monkeypatch.setattr(readers.shutil, "copyfile", copyfile)
    with pytest.raises(OSError, match="No space left") as caught:
        _rows(db[0])
    assert str(temp) not in str(caught.value)


def test_a_shared_copy_lasts_for_one_run(db, temp):
    path, conn = db
    with readers.snapshots():
        assert _rows(path, shared=True) == [1]
        conn.execute("INSERT INTO t VALUES (2)")
        assert _rows(path, shared=True) == [1]
        assert _rows(path) == [1, 2]
    assert not list(temp.iterdir())
    assert _rows(path, shared=True) == [1, 2]
    with readers.snapshots():
        assert _rows(path, shared=True) == [1, 2]


def test_kilo_is_copied_once_per_run(fixture_home, capsys, monkeypatch):
    fixture_home("kilo")
    real, copied = readers._copy_sqlite, []
    monkeypatch.setattr(
        readers, "_copy_sqlite", lambda path, folder: copied.append(path) or real(path, folder)
    )
    assert cli.main(["export", "--tool", "kilo"]) == 0
    assert len(copied) == 1


@pytest.mark.skipif(os.name != "posix", reason="needs signals")
@pytest.mark.parametrize("name", ["SIGTERM", "SIGHUP"])
def test_a_stopped_run_leaves_no_copy(db, temp, name):
    code = """
import sys, time
from pathlib import Path
from agent_logs.readers import clean_exit, open_sqlite, snapshots
with clean_exit(), snapshots(), open_sqlite(Path(sys.argv[1]), shared=True):
    print("open", flush=True)
    time.sleep(30)
"""
    env = {**os.environ, "TMPDIR": str(temp)}
    argv = [sys.executable, "-c", code, str(db[0])]
    with subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, text=True) as run:
        assert run.stdout.readline() == "open\n"
        assert list(temp.iterdir())
        number = getattr(signal, name)
        run.send_signal(number)
        assert run.wait(10) == 128 + number
    assert not list(temp.iterdir())


@pytest.mark.skipif(os.name != "posix", reason="needs signals")
def test_an_ignored_signal_stays_ignored():
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        with readers.clean_exit():
            assert signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
    finally:
        signal.signal(signal.SIGHUP, before)
