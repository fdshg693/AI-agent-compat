from __future__ import annotations

import io
import json
import tomllib
from pathlib import Path

import pytest

from agent_live import render
from agent_live.cli import main
from agent_live.model import Session
from agent_live.query import Selection, Snapshot

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def _usage_error(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2


def test_version_matches_the_manifest(capsys):
    version = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out == f"agent-live {version}\n"


def test_list_counts_idle_sessions_without_listing_them(claude_home, capsys):
    claude_home.add(101, "aaaaaaaaaaaa", name="作業中")
    claude_home.add(102, "bbbbbbbbbbbb", status="idle")
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "aaaaaaaa " in out and "作業中" in out
    assert "bbbbbbbb" not in out and "(1 idle, use --all to list)" in out
    assert main(["--all"]) == 0
    assert "bbbbbbbb" in capsys.readouterr().out


def test_empty_list_succeeds(claude_home, capsys):
    assert main(["--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"sessions": [], "hidden_idle": 0}


def test_repo_filter(claude_home, capsys, tmp_path, monkeypatch):
    top = tmp_path / "app"
    (top / ".git").mkdir(parents=True)
    (top / ".git" / "HEAD").touch()
    (top / "src").mkdir()
    claude_home.add(101, "inside", cwd=str(top / "src"))
    claude_home.add(102, "outside")
    monkeypatch.chdir(top)
    for argv in (["--repo", "--json"], ["--json", "--repo", str(top / "src")]):
        assert main(argv) == 0
        assert [s["id"] for s in json.loads(capsys.readouterr().out)["sessions"]] == ["inside"]


def test_repo_filter_refuses_what_is_not_a_repository(claude_home, tmp_path):
    _usage_error(["--repo", str(tmp_path)])
    _usage_error(["--repo", str(tmp_path / "missing")])


@pytest.mark.parametrize(
    "argv",
    [
        ["--tool", "nope"],
        ["--state", "nope"],
        ["--state", ""],
        ["--interval", "5"],
        ["--watch", "--interval", "0"],
        ["--watch", "--interval", "nan"],
        ["--all", "show", "a"],
        ["--subagents", "show", "a"],
    ],
)
def test_bad_arguments(claude_home, argv):
    _usage_error(argv)


def test_show(claude_home, capsys):
    claude_home.add(101, "abc-1", status="idle")
    claude_home.add(102, "abc-2")
    assert main(["show", "abc-1"]) == 0
    assert "claude:abc-1" in capsys.readouterr().out
    for argv in (["--json", "show", "abc-2"], ["show", "abc-2", "--json"]):
        assert main(argv) == 0
        assert json.loads(capsys.readouterr().out)["pid"] == 102
    assert main(["show", "zzz"]) == 1
    assert main(["show", "abc"]) == 2
    captured = capsys.readouterr()
    assert "claude:abc-1" in captured.err and "claude:abc-2" in captured.err
    assert captured.out == ""


def test_names_cannot_control_the_terminal(claude_home, capsys):
    claude_home.add(101, "a", name="x\x1b[2J\ny\u202e")
    main([])
    main(["show", "a"])
    out = capsys.readouterr().out
    assert "\x1b" not in out and "\u202e" not in out
    assert "x[2J y" in out


def test_columns_line_up_with_wide_characters():
    lines = render._table([("NAME", "X"), ("日本", "1"), ("ab", "2")])
    assert lines == ["NAME  X", "日本  1", "ab    2"]
    assert render._fit("日本語です", 6) == "日本…"


def test_parent_column_only_with_subagents():
    parent = Session(tool="claude", id="a" * 12, state="busy", state_basis="test")
    child = Session(
        tool="claude", id="b" * 12, state="busy", state_basis="test", parent_id="a" * 12
    )
    snapshot = Snapshot([parent, child], [])
    assert "PARENT" not in render.list_text(Selection([parent], 0), snapshot)
    lines = render.list_text(Selection([parent, child], 0), snapshot).splitlines()
    assert lines[0].endswith("PARENT") and lines[1].endswith("-")
    assert lines[2].endswith("a" * 8)


# ---------------------------------------------------------------- watch


def _frame():
    session = Session(tool="claude", id="a" * 12, state="busy", state_basis="test")
    return Selection([session], 0), Snapshot([session], ["claude: odd"])


def _watch(**options) -> tuple[str, str, list[float]]:
    out, err, waits = io.StringIO(), io.StringIO(), []
    render.watch(
        _frame, interval=2, stream=out, errors=err, sleep=waits.append, max_frames=2, **options
    )
    return out.getvalue(), err.getvalue(), waits


def test_watch_on_a_pipe():
    out, err, waits = _watch(as_json=False, tty=False)
    assert out.count("STATE") == 2 and "\x1b" not in out
    assert err == "warning: claude: odd\n"
    assert waits == [2]


def test_watch_json_is_one_object_per_line():
    out, _, _ = _watch(as_json=True, tty=True)
    assert [len(json.loads(line)["sessions"]) for line in out.splitlines()] == [1, 1]


def test_watch_on_a_terminal_redraws_and_restores_the_cursor():
    out, err, _ = _watch(as_json=False, tty=True)
    assert out.count("\x1b[H\x1b[J") == 2
    assert out.startswith("\x1b[?25l") and out.endswith("\x1b[?25h\n")
    assert "warning: claude: odd" in out and err == ""


def test_watch_stops_when_the_reader_goes_away():
    class Closed(io.StringIO):
        def write(self, _text):
            raise BrokenPipeError

    render.watch(_frame, interval=1, as_json=True, stream=Closed(), errors=io.StringIO())
