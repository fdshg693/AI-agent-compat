from __future__ import annotations

import pytest

from agent_live.cli import main
from agent_live.providers.kilo import KiloProvider

EXTENSION = "/u/.vscode/extensions/kilocode.kilo-code-7.1/bin/kilo serve --port 0"


class Kilo:
    def __init__(self, machine) -> None:
        self.machine = machine
        self.turns = machine.home / ".local" / "state" / "kilo" / "session-turn"
        self.turns.mkdir(parents=True)
        self.db = machine.database(
            machine.home / ".local" / "share" / "kilo" / "kilo.db", "kilo.sql"
        )

    def add(self, id_, pid=None, *, parent=None, began=60):
        """A session; with ``pid`` it has a turn file."""
        created = int(self.machine.started.timestamp() * 1000)
        self.db.execute(
            "INSERT INTO session VALUES (?,?,?,?,?,?)",
            (id_, parent, "/nowhere/demo", f"title {id_}", created, created + 5000),
        )
        self.db.commit()
        if pid is not None:
            path = self.turns / f"{id_}.{pid}"
            path.write_text("host", encoding="utf-8")
            self.machine.set_time(path, began)


@pytest.fixture
def home(machine):
    fake = Kilo(machine)
    machine.run(7, "kilo run hello")
    yield fake
    fake.db.close()


def _by_id():
    return {s.id: s for s in KiloProvider().sessions()}


def test_lists_running_sessions_only(home):
    home.add("ses_run", 7)
    home.add("ses_idle")
    home.add("ses_dead", 8)
    home.add("ses_reused", 7, began=-3600)
    (home.turns / "notes.txt").touch()
    (s,) = _by_id().values()
    assert (s.ref, s.state, s.name) == ("kilo:ses_run", "busy", "title ses_run")
    assert (s.pid, s.pid_shared, s.origin, s.cwd) == (7, False, "print", "/nowhere/demo")
    assert "approval" in s.state_basis
    assert s.to_dict()["last_activity_at"] == "2026-01-05T03:04:10Z"


def test_subagents(home):
    home.add("ses_top", 7)
    home.add("ses_sub", 7, parent="ses_top")
    found = _by_id()
    assert (found["ses_top"].parent_id, found["ses_top"].pid_shared) == (None, False)
    assert (found["ses_sub"].parent_id, found["ses_sub"].pid_shared) == ("ses_top", True)


@pytest.mark.parametrize(
    ("command", "origin", "shared"),
    [
        ("kilo", "terminal", None),
        (EXTENSION, "vscode", True),
        ("kilo serve --port 4096", "server", True),
        ("node x", "unknown", None),
    ],
)
def test_origins(home, command, origin, shared):
    home.machine.run(7, command)
    home.add("ses_a", 7)
    s = _by_id()["ses_a"]
    assert (s.origin, s.pid_shared) == (origin, shared)


def test_unreadable_database_still_lists(home):
    home.add("ses_a", 7)
    home.db.execute("DROP TABLE session")
    home.db.commit()
    provider = KiloProvider()
    (s,) = provider.sessions()
    assert (s.id, s.name) == ("ses_a", None)
    assert "kilo.db" in provider.warnings[0]


def test_older_kilo_without_turn_files_is_a_warning(home):
    home.turns.rmdir()
    provider = KiloProvider()
    assert provider.sessions() == []
    assert "session-turn" in provider.warnings[0]


def test_not_installed(machine):
    provider = KiloProvider()
    assert (provider.sessions(), provider.warnings, provider.idle_note()) == ([], [], None)


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        (["--all"], True),
        (["--state", "idle"], True),
        ([], False),
        (["--all", "--tool=codex"], False),
    ],
)
def test_says_that_idle_sessions_are_missing(home, capsys, argv, said):
    assert main([*argv, "--json"]) == 0
    captured = capsys.readouterr()
    assert ("idle sessions are not listed" in captured.err) is said
    assert captured.out.startswith("{")
