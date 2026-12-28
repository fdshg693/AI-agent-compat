from __future__ import annotations

import sqlite3

import pytest

from agent_live.providers.base import query


def _names(folder):
    return sorted(p.name for p in folder.iterdir())


def test_query_leaves_no_files_behind(tmp_path):
    path = tmp_path / "a b#?.db"
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE t (x)")
    db.execute("INSERT INTO t VALUES (1)")
    db.commit()
    db.close()
    assert _names(tmp_path) == [path.name]
    assert [row["x"] for row in query(path, "SELECT x FROM t")] == [1]
    assert _names(tmp_path) == [path.name]


def test_query_sees_what_is_only_in_the_wal(tmp_path):
    path = tmp_path / "a.db"
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE t (x)")
    db.commit()
    db.execute("INSERT INTO t VALUES (2)")
    db.commit()
    assert [row["x"] for row in query(path, "SELECT x FROM t WHERE x = ?", [2])] == [2]
    db.close()


def test_query_does_not_create_or_change_a_database(tmp_path):
    with pytest.raises(sqlite3.Error):
        query(tmp_path / "missing.db", "SELECT 1")
    assert _names(tmp_path) == []
