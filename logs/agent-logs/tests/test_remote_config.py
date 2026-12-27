"""Settings, device, state, ``init``, and which commands may load the code that sends."""

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import agent_logs
from agent_logs import cli
from agent_logs.remote import config, device, state

PACKAGE = Path(agent_logs.__file__).parent


@pytest.fixture
def home(fixture_home):
    return fixture_home("claude")


def _config(text):
    path = config.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_load_and_pick(home, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))  # AGENT_LOGS_HOME wins
    assert config.config_path() == home / ".config/agent-logs/config.toml"
    _config('device = "mac-1"\n[remotes.main]\ntype = "dir"\npath = "/x"\n')
    found = config.load()
    assert (found.device, config.pick(found, None)) == ("mac-1", "main")
    assert "/x" not in repr(found)
    found.remotes["other"] = found.remotes["main"]
    assert config.pick(found, "other") == "other"
    for name in (None, "nope"):
        with pytest.raises(config.ConfigError):
            config.pick(found, name)
    monkeypatch.delenv("AGENT_LOGS_HOME")
    assert config.config_path() == tmp_path / "xdg/agent-logs/config.toml"
    monkeypatch.setenv("XDG_CONFIG_HOME", "xdg")  # would depend on the open folder
    assert config.config_path() == Path.home() / ".config/agent-logs/config.toml"


@pytest.mark.parametrize(
    "text",
    (
        "",
        "device = ",
        'device = "Mac"',
        'device = "a"\nextra = 1',
        'device = "a"\n[remotes]\nmain = "x"',
        'device = "a"\n[remotes."../x"]\ntype = "dir"\npath = "/FAKE-SECRET"',
        'device = "a"\n[remotes.m]\ntype = "ftp"\npath = "/FAKE-SECRET"',
        'device = "a"\n[remotes.m]\ntype = "dir"',
        'device = "a"\n[remotes.m]\ntype = "dir"\npath = "/FAKE-SECRET"\nmore = "FAKE-SECRET"',
        'device = "a"\n[remotes.m]\ntype = "dir"\npath = 3',
    ),
)
def test_unusable_settings(home, text):
    _config(text)
    with pytest.raises(config.ConfigError) as error:
        config.load()
    assert "FAKE-SECRET" not in str(error.value)


def test_example_is_usable(home):
    _config((PACKAGE.parent / "config.example.toml").read_text(encoding="utf-8"))
    config.open_store(config.load(), "main")


def test_save_round_trip(home):
    odd = config.Config("a", {"m": {"type": "dir", "path": '/ü 日本 "q" \\ \x7f \U0001f600'}})
    path = config.save(odd)
    assert config.load() == odd
    if os.name == "posix":
        assert path.stat().st_mode & 0o077 == 0


def test_device_has_no_user_name():
    found = device.describe("mac-1")
    assert found == device.describe("mac-1")
    assert set(found) == {"name", "hostname", "os", "os_version", "cpu", "wsl"}
    assert found["name"] == "mac-1" and found["os"] and isinstance(found["wsl"], bool)


def test_state_is_only_used_for_the_same_place(home):
    assert state.load("main", "a", "dir:/x") is None
    state.save("main", state.new("a", "dir:/x"))
    assert state.load("main", "a", "dir:/x")["tools"] == {}
    assert state.load("main", "b", "dir:/x") is None
    assert state.load("main", "a", "dir:/y") is None
    for broken in ("{", "[]", '{"version": 1, "tools": {"claude": 1}}', '{"version": 9}'):
        state.state_path("main").write_text(broken)
        with pytest.raises(state.StateError):  # not silently a first run
            state.load("main", "a", "dir:/x")


def test_lock(home):
    with state.lock("main"):
        with state.lock("other"):
            pass
        with pytest.raises(state.AlreadyRunning), state.lock("main"):
            pass
    with state.lock("main"):
        pass


# ---------------------------------------------------------------- init


@pytest.fixture
def answer(home, monkeypatch, capsys):
    def run(*answers, code=0):
        left = iter(answers)
        monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
        monkeypatch.setattr("builtins.input", lambda _prompt: next(left))
        assert cli.main(["init"]) == code
        assert list(left) == []
        captured = capsys.readouterr()
        return captured.out + captured.err

    return run


def test_init_saves_and_keeps_other_remotes(answer, tmp_path):
    answer("mac-1", "", "dir", str(tmp_path / "one"))
    assert (tmp_path / "one").is_dir()
    answer("", "second", "dir", str(tmp_path / "two"))
    found = config.load()
    assert found.device == "mac-1" and set(found.remotes) == {"main", "second"}
    answer("", "", "", "")  # empty answers keep everything
    assert config.load() == found
    assert state.load("main", "mac-1", f"dir:{tmp_path / 'one'}")["tools"] == {}


def test_init_saves_nothing_when_an_answer_is_bad(answer, tmp_path):
    answer("My Mac", code=1)
    answer("mac-1", "main", "", code=1)  # a new store has no default type
    answer("mac-1", "main", "dir", "relative", code=1)
    (tmp_path / "file").write_text("x")
    answer("mac-1", "main", "dir", str(tmp_path / "file"), code=1)
    assert not config.config_path().exists()


def test_init_asks_when_the_name_is_taken(answer, tmp_path):
    taken = tmp_path / "store/v2/mac-1/claude/s1/x"
    taken.parent.mkdir(parents=True)
    taken.write_text("x")
    said = answer("mac-1", "main", "dir", str(tmp_path / "store"), "n", code=1)
    assert "another machine" in said and not config.config_path().exists()
    answer("mac-1", "main", "dir", str(tmp_path / "store"), "y")
    answer("", "", "", "")  # known now
    answer("mac", "", "", "")  # the beginning of another name is not taken


def test_init_needs_a_terminal(home, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: False, raising=False)
    assert cli.main(["init"]) == 1
    assert "terminal" in capsys.readouterr().err


# ---------------------------------------------------------------- what may send

READ_ONLY = (
    ["sources"],
    ["sessions"],
    ["show", "claude:aaaa"],
    ["search", "readme"],
    ["activity"],
    ["stats"],
    ["sessions", "--from", "all"],
    ["export"],
    ["tag", "claude:aaaa", "k=v"],
)


def test_every_command_is_listed_here():
    parser = cli.build_parser()
    commands = next(a.choices for a in parser._actions if a.dest == "command")
    assert set(commands) == {c[0] for c in READ_ONLY} | set(cli.REMOTE_COMMANDS)


def test_other_commands_do_not_load_the_code_that_sends(home):
    code = (
        "import json, sys\n"
        "from agent_logs import cli\n"
        "for argv in json.loads(sys.argv[1]):\n"
        "    assert cli.main(argv) == 0, argv\n"
        "bad = [m for m in sys.modules if m.startswith('agent_logs.remote') or m == 'socket']\n"
        "assert not bad, bad\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, json.dumps(READ_ONLY)], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr


def test_only_the_cli_imports_the_remote_package():
    importers = set()
    for path in PACKAGE.rglob("*.py"):
        if (PACKAGE / "remote") in path.parents:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [f"{node.module}.{a.name}" for a in node.names]
            if any(n.startswith("agent_logs.remote") for n in names):
                importers.add(path.name)
    assert importers == {"cli.py"}
