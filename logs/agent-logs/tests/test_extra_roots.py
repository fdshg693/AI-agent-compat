"""Homes named by ``root`` in the tags file, read next to the usual place."""

import json
import shutil
import sqlite3

import pytest

from agent_logs import cli, tags

CODEX = "00000000-0000-7000-8000-000000000001"
COPILOT = "00000000-0000-4000-8000-0000000000c1"
ID = {"codex": CODEX, "copilot": COPILOT}
TOOLS = ("codex", "copilot")


@pytest.fixture
def extra(fixture_home, tmp_path):
    """``extra("codex")`` -> the fixture home of the tool, moved away from the usual place."""

    def make(tool: str):
        root = tmp_path / "run" / f"{tool}_home"
        root.parent.mkdir(exist_ok=True)
        shutil.move(fixture_home(tool) / f".{tool}", root)
        return root

    return make


@pytest.fixture
def run(capsys):
    def call(*argv: str, code: int = 0) -> tuple[list[dict], str]:
        assert cli.main(list(argv)) == code
        captured = capsys.readouterr()
        assert "FAKE" not in captured.out + captured.err
        return [json.loads(x) for x in captured.out.splitlines() if x[:1] == "{"], captured.err

    return call


def _name(tool, root, session_id="x", **found):
    path = tags.tags_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {"v": 1, "tool": tool, "session_id": session_id, "tags": found, "root": str(root)}
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(line) + "\n")


@pytest.mark.parametrize("tool", TOOLS)
def test_every_command_reads_the_extra_root(extra, run, capsys, monkeypatch, tool):
    root = extra(tool)
    monkeypatch.setenv(f"AGENT_LOGS_{tool.upper()}_DIR", str(root))
    # The fixtures hold broken files on purpose: export warns about them in either place.
    export_code = cli.main(["export", "--tool", tool])
    usual = capsys.readouterr().out.count("\n")
    monkeypatch.delenv(f"AGENT_LOGS_{tool.upper()}_DIR")
    assert run("sessions", "--json", "--tool", tool)[0] == []
    _name(tool, root, ID[tool], via="agentflow")

    rows, _ = run("sessions", "--json", "--tool", tool, "--tag", "via=agentflow")
    assert ID[tool] in {r["id"] for r in rows}  # and its subagents
    assert all(r["path"].startswith(str(root)) for r in rows)
    assert run("show", f"{tool}:{ID[tool]}", "--json")[0]
    exported, _ = run("export", "--tool", tool, code=export_code)
    assert len(exported) == usual
    assert {r["record"] for r in exported} == {"session", "event"}
    stats, _ = run("stats", "--by", "tool-name", "--tool", tool, "--json")
    assert stats[0]["total"]["tool_calls"]
    run("tag", f"{tool}:{ID[tool]}", "note=x")
    rows, _ = run("sessions", "--json", "--tool", tool, "--tag", "note=x")
    tagged = {r["id"]: r["tags"] for r in rows}
    assert tagged[ID[tool]] == {"via": "agentflow", "note": "x"}


@pytest.mark.parametrize("tool", TOOLS)
def test_the_usual_place_wins(fixture_home, run, tmp_path, tool):
    usual = fixture_home(tool) / f".{tool}"
    before, _ = run("sessions", "--json", "--tool", tool)
    copy = tmp_path / "copy"
    shutil.copytree(usual, copy)
    _name(tool, copy)
    _name(tool, usual)  # not read twice either
    assert run("sessions", "--json", "--tool", tool)[0] == before
    # An id prefix is not ambiguous because of the copy.
    prefix = before[0]["id"][:-1]
    only = [r["id"] for r in before if r["id"].startswith(prefix)]
    run("show", prefix, "--tool", tool, "--json", code=0 if len(only) == 1 else 2)
    assert run("show", ID[tool], "--tool", tool, "--json")[0]
    rows, _ = run("sources", "--tool", tool, "--json")
    assert [r["path"] for r in rows if r["source"] == "extra"] == [str(copy)]


@pytest.mark.parametrize("tool", TOOLS)
def test_the_dir_variable_asks_for_that_place_alone(extra, run, monkeypatch, tmp_path, tool):
    _name(tool, extra(tool))
    monkeypatch.setenv(f"AGENT_LOGS_{tool.upper()}_DIR", str(tmp_path / "empty"))
    assert run("sessions", "--json", "--tool", tool)[0] == []
    assert all(r["source"] != "extra" for r in run("sources", "--tool", tool, "--json")[0])


@pytest.mark.parametrize("tool", TOOLS)
def test_a_missing_root_is_not_a_warning(fixture_home, run, tmp_path, tool):
    fixture_home("claude")
    gone = tmp_path / "gone"
    _name(tool, gone)
    assert run("export", "--tool", tool) == ([], "")
    rows, err = run("sources", "--tool", tool, "--json")
    row = next(r for r in rows if r["source"] == "extra")
    assert (row["path"], row["exists"], row["count"]) == (str(gone), False, 0)
    assert err == ""


def test_codex_uses_only_the_files_of_that_root(extra, run, monkeypatch, tmp_path):
    root = extra("codex")
    titles = {r["id"]: r["title"] for r in run_with(run, root)}
    # A database elsewhere must not be combined with it. AGENT_LOGS_HOME would hide the variable.
    other = tmp_path / "other"
    other.mkdir()
    (root / "state_5.sqlite").rename(other / "state_5.sqlite")
    without = {r["id"]: r["title"] for r in run_with(run, root)}
    assert without != titles
    monkeypatch.setenv("AGENT_LOGS_STATE_DIR", str(tags.state_dir()))
    monkeypatch.setenv("HOME", str(tmp_path / "nobody"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "nobody"))
    monkeypatch.delenv("AGENT_LOGS_HOME")
    monkeypatch.setenv("CODEX_SQLITE_HOME", str(other))
    assert {r["id"]: r["title"] for r in run_with(run, root)} == without


def test_nothing_is_left_in_the_root(extra, run):
    root = extra("codex")
    conn = sqlite3.connect(root / "state_5.sqlite")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.close()
    before = sorted(root.rglob("*"))
    assert run_with(run, root)
    assert sorted(root.rglob("*")) == before


def run_with(run, root):
    _name("codex", root)
    return run("sessions", "--json", "--tool", "codex")[0]


def test_root_must_be_absolute_and_other_tools_ignore_it(fixture_home, run, tmp_path):
    fixture_home("claude")
    _name("codex", "logs/codex_home", CODEX, via="x")
    _name("claude", tmp_path)
    found = tags.load()
    assert found.of("codex") == {}
    assert "codex" not in found.roots
    rows, err = run("sources", "--json")
    assert all(r["source"] != "extra" for r in rows)
    assert "skipped 1 line(s)" in err


def test_notes_name_a_tool_once(extra, run):
    _name("codex", extra("codex"))
    _rows, err = run("activity", "--tool", "codex", "--kind", "hook", "--json")
    assert err.count("codex (hook)") == 1
    _rows, err = run("stats", "--by", "skill", "--unused", "--tool", "codex", "--json")
    assert err.count("codex (skill --unused)") == 1
