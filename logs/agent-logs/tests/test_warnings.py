"""Warnings say where and what kind of error, never the text of the error: it can quote a log."""

import sqlite3

import pytest

from agent_logs import adapters, cli
from agent_logs.adapters.claude import ClaudeAdapter
from agent_logs.adapters.kilo import KiloAdapter

SECRET = "FAKE-SECRET"


@pytest.fixture
def run(fixture_home, capsys):
    def go(tool, *argv, code=0):
        assert cli.main([*argv, "--tool", tool]) == code
        err = capsys.readouterr().err
        assert SECRET not in err
        return [line for line in err.splitlines() if line.startswith("warning: ")]

    return go


def _raise(*_args):
    raise ValueError(f"cannot read '{SECRET}'")


def test_sqlite_quotes_the_text_it_cannot_decode(fixture_home, run):
    db = fixture_home("kilo") / ".local/share/kilo/kilo.db"
    conn = sqlite3.connect(db)
    sid = conn.execute("SELECT session_id FROM message LIMIT 1").fetchone()[0]
    bad = (SECRET.encode() + b"\xff",)
    conn.execute("UPDATE message SET data = CAST(? AS TEXT)", bad)
    with pytest.raises(sqlite3.OperationalError, match=SECRET):
        conn.execute("SELECT data FROM message").fetchall()
    conn.commit()
    conn.close()
    for argv, code in ((["export"], 2), (["search", "zzz"], 1)):
        said = run("kilo", *argv, code=code)
        assert f"warning: kilo: read: {sid}: OperationalError" in said


def test_a_broken_database_is_named_with_the_code_of_the_error(fixture_home, run):
    db = fixture_home("kilo") / ".local/share/kilo/kilo.db"
    db.write_bytes(b"not a database" * 100)
    assert run("kilo", "sessions") == [
        f"warning: kilo: read: {db}: DatabaseError: SQLITE_NOTADB",
    ]


def test_a_failed_listing_names_the_tool(fixture_home, run, monkeypatch):
    fixture_home("claude")
    monkeypatch.setattr(ClaudeAdapter, "iter_sessions", _raise)
    assert run("claude", "export", code=2) == ["warning: claude: list: all sessions: ValueError"]
    monkeypatch.setattr(ClaudeAdapter, "detect", _raise)
    assert run("claude", "sources") == ["warning: claude: detect: all sessions: ValueError"]


def test_failed_activities_and_skill_listings_name_the_session(fixture_home, run, monkeypatch):
    fixture_home("claude")
    monkeypatch.setattr(ClaudeAdapter, "iter_activities", _raise)
    monkeypatch.setattr(ClaudeAdapter, "iter_skill_candidates", _raise)
    said = run("claude", "stats", "--by", "skill", "--unused")
    sid = "11111111-1111-1111-1111-111111111111"
    assert f"warning: claude: activities: {sid}: ValueError" in said
    assert f"warning: claude: skill-listings: {sid}: ValueError" in said


def test_an_adapter_that_cannot_be_loaded(fixture_home, run, monkeypatch):
    fixture_home("claude")
    monkeypatch.setitem(adapters._REGISTRY, "claude", "agent_logs.adapters.gone:Gone")
    assert run("claude", "sessions") == [
        "warning: claude: adapter unavailable (ModuleNotFoundError: agent_logs.adapters.gone)"
    ]


def test_what_is_shown_does_not_change_the_signature():
    """``push`` keeps signatures of accepted warnings: they are made of the full text."""
    a = KiloAdapter()
    try:
        _raise()
    except ValueError as exc:
        a.warn(f"s1: {exc}", session="s1", hint="try again")
    (w,) = a.warnings
    assert w == f"kilo: s1: cannot read '{SECRET}'"
    assert w.safe == "kilo: read: s1: ValueError; try again"
    assert w.signature == type(w)(str(w), "read", session="s1").signature
