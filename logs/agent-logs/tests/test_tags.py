"""Tags: the file format, ``agent-logs tag``, and the filter / grouping."""

import json
import os
import subprocess
import sys

import pytest

from agent_logs import cli, tags

MAIN = "11111111-1111-1111-1111-111111111111"
CODEX_PARENT = "00000000-0000-7000-8000-0000000000a1"
CODEX_CHILD = "00000000-0000-7000-8000-0000000000b2"
CODEX_FORK = "00000000-0000-7000-8000-0000000000c1"
CLINE_TOP = "1772359200000_aaaaa"


def _line(session_id=MAIN, tool="claude", v=1, **found):
    return json.dumps({"v": v, "tool": tool, "session_id": session_id, "tags": found})


def _write(*lines):
    path = tags.tags_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def tagged(capsys):
    def run(*argv: str) -> dict[str, dict]:
        assert cli.main(["sessions", "--json", "--limit", "0", *argv]) == 0
        return {r["id"]: r["tags"] for r in map(json.loads, capsys.readouterr().out.splitlines())}

    return run


def test_state_dir(fixture_home, monkeypatch, tmp_path):
    home = fixture_home("claude")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    # AGENT_LOGS_HOME keeps a run away from the real files.
    assert tags.tags_path() == home / ".local" / "state" / "agent-logs" / "tags.jsonl"
    monkeypatch.delenv("AGENT_LOGS_HOME")
    assert tags.tags_path() == tmp_path / "xdg" / "agent-logs" / "tags.jsonl"
    monkeypatch.setenv("AGENT_LOGS_STATE_DIR", str(tmp_path / "own"))
    assert tags.tags_path() == tmp_path / "own" / "tags.jsonl"


def test_later_lines_win_and_null_removes(fixture_home, tagged):
    fixture_home("claude")
    _write(
        _line(via="agentflow", run="1"),
        _line(run="2", note="x"),
        _line(note=None),
        _line(tool="codex", via="other"),
    )
    rows = tagged("--tool", "claude")
    assert rows[MAIN] == {"via": "agentflow", "run": "2"}
    assert rows["33333333-3333-3333-3333-333333333333"] == {}


def test_unusable_lines_are_a_note_not_a_warning(fixture_home, capsys):
    fixture_home("claude")
    _write(
        _line(via="ok"),
        '{"v":1,"tool":"claude","sess',
        "[1]",
        "",
        _line(v=2, via="future"),
        _line(BAD="x"),
        _line(via="two\nlines"),
        _line(via="x" * 201),
        _line(via=1),
        _line(session_id=""),
    )
    assert cli.main(["export", "--tool", "claude"]) == 0
    captured = capsys.readouterr()
    assert "note:" in captured.err and "skipped 8 line(s)" in captured.err
    assert "warning" not in captured.err
    rows = [json.loads(x) for x in captured.out.splitlines()]
    assert next(r for r in rows if r.get("id") == MAIN)["tags"] == {"via": "ok"}
    assert all("tags" not in r for r in rows if r["record"] == "event")


def test_an_unreadable_file_is_a_note(fixture_home, capsys):
    fixture_home("claude")
    tags.tags_path().mkdir(parents=True)
    assert cli.main(["export", "--tool", "claude"]) == 0
    assert "note: tags were not read" in capsys.readouterr().err


def test_tag_command(fixture_home, tagged, capsys):
    home = fixture_home("claude")
    log = next((home / ".claude" / "projects").rglob(f"{MAIN}.jsonl"))
    before = log.read_bytes()
    assert cli.main(["tag", MAIN[:8], "via=agentflow", "note=a=b c", "--tool", "claude"]) == 0
    assert capsys.readouterr().out == f"claude:{MAIN}  note=a=b c, via=agentflow\n"
    assert cli.main(["tag", f"claude:{MAIN}", "run=日本", "--remove", "note"]) == 0
    capsys.readouterr()
    assert tagged("--tool", "claude")[MAIN] == {"via": "agentflow", "run": "日本"}
    assert log.read_bytes() == before
    lines = [json.loads(x) for x in tags.tags_path().read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2
    assert set(lines[0]) == {"v", "ts", "tool", "session_id", "tags"}
    if os.name == "posix":
        assert tags.tags_path().stat().st_mode & 0o077 == 0


@pytest.mark.parametrize(
    "argv",
    [
        ["Key=x"],
        ["key"],
        ["=x"],
        ["k" * 41 + "=x"],
        ["key=a\nb"],
        ["key=a\x1bb"],
        ["key=a\u2028b"],
        ["key=" + "x" * 201],
        ["--remove", "A"],
    ],
)
def test_tag_command_refuses(fixture_home, argv, capsys):
    fixture_home("claude")
    with pytest.raises(SystemExit) as exc:
        cli.main(["tag", MAIN, *argv])
    assert exc.value.code == 2
    assert not tags.tags_path().exists()


def test_tag_command_errors_write_nothing(fixture_home, capsys):
    fixture_home("claude")
    assert cli.main(["tag", MAIN]) == 2
    assert cli.main(["tag", MAIN, "a=1", "--remove", "a"]) == 2
    assert cli.main(["tag", "no-such-session", "a=1"]) == 1
    assert not tags.tags_path().exists()


def test_append_does_not_join_a_cut_off_line(fixture_home):
    fixture_home("claude")
    tags.append("claude", "a", {"n": "1"})
    with open(tags.tags_path(), "a", encoding="utf-8") as fh:
        fh.write('{"v":1,"tool":"cl')
    tags.append("claude", "b", {"n": "2"})
    found = tags.load()
    assert found.of("claude") == {"a": {"n": "1"}, "b": {"n": "2"}}
    assert "skipped 1 line(s)" in found.problem


def test_processes_can_append_at_once(fixture_home):
    fixture_home("claude")
    code = (
        "import sys; from agent_logs import tags\n"
        "for i in range(100): tags.append('claude', f'{sys.argv[1]}-{i}', {'n': 'x' * 200})"
    )
    running = [subprocess.Popen([sys.executable, "-c", code, str(n)]) for n in range(4)]
    assert [p.wait() for p in running] == [0] * 4
    found = tags.load()
    assert len(found.of("claude")) == 400 and found.problem is None


def test_filter(fixture_home, tagged, capsys):
    fixture_home("claude")
    _write(_line(via="agentflow", run="2"))
    assert set(tagged("--tool", "claude", "--tag", "via")) == {MAIN, "aaaa"}
    assert MAIN in tagged("--tool", "claude", "--tag", "via=agentflow", "--tag", "run=2")
    assert not tagged("--tool", "claude", "--tag", "via=agentflow", "--tag", "run=3")
    assert not tagged("--tool", "claude", "--tag", "via=agent")
    query = ["search", "List the files", "--tool", "claude", "--tag"]
    assert cli.main([*query, "via"]) == 0
    assert cli.main([*query, "via=other"]) == 1
    capsys.readouterr()
    assert cli.main(["export", "--tool", "claude", "--tag", "via=other"]) == 0
    assert capsys.readouterr().out == ""


def test_stats_by_tag(fixture_home, capsys):
    fixture_home("claude")
    _write(_line(via="agentflow"))
    assert cli.main(["stats", "--by", "tag:via", "--tool", "claude", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["by"] == "tag:via"
    assert {r["key"]: r["sessions"] for r in data["rows"]} == {"agentflow": 2, "(none)": 1}
    for bad in ("tag:", "tag:Via", "nope"):
        with pytest.raises(SystemExit):
            cli.main(["stats", "--by", bad])


def test_uses_can_be_filtered_by_tag(fixture_home, capsys):
    fixture_home("codex-activity")
    _write(_line(CODEX_PARENT, "codex", via="agentflow"))
    assert cli.main(["activity", "--tool", "codex", "--tag", "via", "--json"]) == 0
    rows = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert rows and CODEX_FORK not in {r["session_id"] for r in rows}
    args = ["activity", "--tool", "codex", "--session", CODEX_PARENT, "--json", "--tag"]
    assert cli.main([*args, "via"]) == 0
    assert capsys.readouterr().out
    assert cli.main([*args, "via=x"]) == 0
    assert capsys.readouterr().out == ""


def test_codex_subagent_inherits_but_a_fork_does_not(fixture_home, tagged):
    home = fixture_home("codex-activity")
    _write(
        _line(CODEX_PARENT, "codex", via="agentflow", run="1"),
        _line(CODEX_CHILD, "codex", run="own"),
    )
    parent = next((home / ".codex" / "sessions").rglob(f"*{CODEX_PARENT}.jsonl"))
    os.utime(parent, (0, 0))
    rows = tagged("--tool", "codex", "--since", "2026-01-01T00:00:00Z")
    assert CODEX_PARENT not in rows
    assert rows[CODEX_CHILD] == {"via": "agentflow", "run": "own"}
    assert rows[CODEX_FORK] == {}
    # The parent's log is gone, its tags are not.
    parent.unlink()
    assert tagged("--tool", "codex")[CODEX_CHILD] == {"via": "agentflow", "run": "own"}


def test_grandchildren_inherit(fixture_home, tagged):
    fixture_home("cline-activity")
    child = next(i for i in tagged("--tool", "cline") if "agent_bbbbbbbb" in i)
    _write(_line(CLINE_TOP, "cline", via="agentflow"), _line(child, "cline", step="b"))
    rows = tagged("--tool", "cline")
    grandchild = next(i for i in rows if "agent_eeeeeeee" in i)
    assert rows[grandchild] == {"via": "agentflow", "step": "b"}
    other = next(i for i in rows if "agent_cccccccc" in i)
    assert rows[other] == {"via": "agentflow"}


def test_kilo_child_listed_before_its_parent(fixture_home, tagged):
    fixture_home("kilo")
    parent, child = "ses_0000000000000000000000000y", "ses_0000000000000000000000000x"
    _write(_line(parent, "kilo", via="agentflow"))
    rows = tagged("--tool", "kilo")
    assert rows[child] == rows[parent] == {"via": "agentflow"}
