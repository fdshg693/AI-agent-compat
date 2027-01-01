import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from agent_logs import cli
from agent_logs.activity import iter_activities, script_name, skills_read_by
from agent_logs.adapters.base import Adapter
from agent_logs.adapters.claude import ClaudeAdapter
from agent_logs.model import Activity, Filters, Session
from agent_logs.paths import list_dir, walk_files
from agent_logs.query import iter_sessions

MAIN = "aaaaaaaa-0000-4000-8000-000000000001"
FORK = "bbbbbbbb-0000-4000-8000-000000000002"
LOST_ORIGIN = "cccccccc-0000-4000-8000-000000000003"
UNMARKED_COPY = "dddddddd-0000-4000-8000-000000000004"
SECRET = "FAKE-SECRET-VALUE"


def _run(capsys, *argv):
    assert cli.main(["activity", "--json", "--limit", "0", *argv]) == 0
    captured = capsys.readouterr()
    return [json.loads(x) for x in captured.out.splitlines()], captured.err


def _pick(rows, *keys):
    return sorted((tuple(r[k] for k in keys) for r in rows), key=str)


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("python3 /x/hooks/notify.py", "notify.py"),
        ("TOKEN=s3cr3t python3 hook.py --key s3cr3t", "hook.py"),
        ("env TOKEN=s3cr3t python3 hook.py", "hook.py"),
        ("bash -c 'TOKEN=s3cr3t python3 hook.py s3cr3t'", "hook.py"),
        ("bash -c 'echo s3cr3t'", None),
        ("cd /x && TOKEN=s3cr3t node run.mjs || exit 1", "run.mjs"),
        ('"$CLAUDE_PROJECT_DIR"/.claude/hooks/guard.sh', "guard.sh"),
        ('uv run --script "$CLAUDE_PROJECT_DIR/a/docs.py" || exit 1', "docs.py"),
        ("uv run --env-file s3cr3t.env tool", None),
        ("mise exec -- uv run python hook.py", "hook.py"),
        ("timeout 10 ./hook", "hook"),
        ("C:\\Python\\python.exe C:\\hooks\\win.py", "win.py"),
        ("python3 -m pkg.hook s3cr3t", "pkg.hook"),
        ("python3 -c 'print(\"s3cr3t\")'", None),
        (
            "python3 -c import sys;p=sys.argv[1];sys.exit('no: '+p);import runpy;"
            "runpy.run_path(p,run_name='__main__') ${CLAUDE_PROJECT_DIR}/hooks/loaded.py",
            "loaded.py",
        ),
        ("agent-mailbox hook", "agent-mailbox"),
        ("Running the checks", None),
        ("変更に応じた検査を実行中", None),
        ("python3 'unbalanced s3cr3t", None),
        ("export TOKEN=s3cr3t", None),
        ("", None),
        (None, None),
    ],
)
def test_script_name(command, expected):
    assert script_name(command) == expected


def test_skills(fixture_home, capsys):
    fixture_home("claude-activity")
    rows, _ = _run(capsys, "--tool", "claude", "--kind", "skill")
    # Built-in /clear is not a skill; copies in forks are not counted again.
    assert _pick(rows, "name", "trigger", "status", "child_id") == [
        ("deploy", "user", None, None),
        ("forked-skill", "model", "ok", "skillchild"),
        ("missing", "model", "error", None),
        ("only-in-copy", "model", None, None),
        ("review", "model", "ok", None),
        ("review", "model", None, None),
        ("style", "preload", None, None),
        ("whole-turn-skill", "user", None, "whole"),
    ]
    assert all(r["evidence"] == "recorded" and "key" not in r for r in rows)


def test_subagents(fixture_home, capsys):
    fixture_home("claude-activity")
    rows, _ = _run(capsys, "--tool", "claude", "--kind", "subagent")
    keys = ("call_id", "name", "trigger", "status", "child_id", "tokens_total", "duration_ms")
    assert _pick(rows, *keys) == [
        # the first notice wins, and tags quoted inside <result> are ignored
        ("toolu_a1", "Explore", "model", "ok", "sync", 1200, 5000),
        ("toolu_a2", "general-purpose", "model", "ok", "bg", 345, 700),
        ("toolu_a3", "Plan", "model", None, None, None, None),  # child file is gone
        ("toolu_a4", "Plan", "model", None, None, None, None),  # rejected by the user
        ("toolu_n1", "general-purpose", "model", None, "nested", None, None),
        (None, "Explore", None, None, "orphan", None, None),
        (None, "workflow-subagent", "workflow", None, "wf", None, None),
    ]


def test_hooks(fixture_home, capsys):
    fixture_home("claude-activity")
    rows, _ = _run(capsys, "--tool", "claude", "--kind", "hook")
    assert _pick(rows, "trigger", "name", "status", "duration_ms", "call_id") == [
        ("PostToolUse:Bash", "broken.py", "error", 3, "toolu_b1"),
        ("PostToolUse:Bash", "lint.mjs", "blocked", None, "toolu_b1"),
        ("PreToolUse:Bash", "context.py", "ok", 12, "toolu_b1"),
        ("PreToolUse:Bash", "guard.py", "blocked", None, "toolu_b3"),
        ("PreToolUse:Read", "slow.sh", "error", 1000, "toolu_b2"),
        ("PreToolUse:mcp__db__query", None, "blocked", None, "toolu_b4"),
        # the third Stop hook is recorded under its status message
        ("Stop", "check.py", "error", 8, None),
        ("Stop", "gate.py", "blocked", None, None),
        ("Stop", "notify.py", "ok", 5, None),
        ("SubagentStop", "sub.py", "ok", 4, None),
    ]


@pytest.mark.parametrize(
    "argv",
    [
        ["activity", "--limit", "0"],
        ["activity", "--limit", "0", "--json"],
        ["show", MAIN, "--json", "--raw"],
        ["search", "FAKE", "--json"],
        ["export"],
    ],
)
def test_hook_output_never_leaks(fixture_home, capsys, argv):
    home = fixture_home("claude-activity")
    assert any(SECRET in p.read_text(encoding="utf-8") for p in home.rglob("*.jsonl"))
    cli.main([*argv, "--tool", "claude"])
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err
    if argv[0] != "search":
        assert captured.out


def test_forks(fixture_home, capsys):
    home = fixture_home("claude-activity")
    names = lambda rows: sorted(r["name"] for r in rows)  # noqa: E731
    # A marked copy is skipped while the original exists, even out of the selection.
    rows, _ = _run(capsys, "--session", FORK)
    assert names(rows) == ["review"] and rows[0]["call_id"] == "toolu_s9"
    # An unmarked copy counts when the original was not read.
    rows, _ = _run(capsys, "--session", UNMARKED_COPY)
    assert names(rows) == ["deploy", "review"]
    rows, _ = _run(capsys, "--session", LOST_ORIGIN)
    assert names(rows) == ["only-in-copy"]
    next(home.rglob(f"{MAIN}.jsonl")).unlink()
    rows, _ = _run(capsys, "--session", FORK, "--kind", "skill")
    assert names(rows) == ["deploy", "review", "review"]


def test_filters_and_limit(fixture_home, capsys):
    fixture_home("claude-activity")
    # The session starts earlier, but its old uses are cut by their own time.
    rows, _ = _run(capsys, "--session", MAIN, "--since", "2026-03-01T10:01:10Z")
    assert {r["trigger"] for r in rows} == {"Stop", "SubagentStop"}
    rows, _ = _run(capsys, "--session", MAIN, "--until", "2026-03-01T10:00:05Z")
    assert [r["name"] for r in rows] == ["deploy"]
    rows, _ = _run(capsys, "--name", "REVIEW", "--status", "unknown")
    assert [r["call_id"] for r in rows] == ["toolu_s9"]
    rows, _ = _run(capsys, "--project", "no-such-project")
    assert rows == []

    assert cli.main(["activity", "--tool", "claude", "--limit", "2", "--json"]) == 0
    captured = capsys.readouterr()
    times = [json.loads(x)["ts"] for x in captured.out.splitlines()]
    assert times == sorted(times, reverse=True) and len(times) == 2
    assert "--limit 2" in captured.err

    assert cli.main(["activity", "--session", "no-such-session"]) == 1
    with pytest.raises(SystemExit):
        cli.main(["activity", "--kind", "skil"])


def test_unsupported_is_not_zero(fixture_home, capsys):
    fixture_home("claude-activity")
    _, err = _run(capsys, "--tool", "claude,codex", "--kind", "hook")
    assert err.count("\n") == 1 and "codex (hook)" in err and "claude" not in err
    _, err = _run(capsys, "--tool", "claude")
    assert err == ""
    # A kind that is recorded only in part says so.
    _, err = _run(capsys, "--tool", "cursor", "--kind", "hook")
    assert err.count("\n") == 1 and "cursor hook:" in err and "not every run" in err
    _, err = _run(capsys, "--tool", "cursor", "--kind", "skill")
    assert err == ""
    assert cli.main(["sources", "--tool", "claude,codex", "--json"]) == 0
    kinds = {
        r["tool"]: r["activity_kinds"]
        for r in map(json.loads, capsys.readouterr().out.splitlines())
    }
    assert kinds == {"claude": ["skill", "subagent", "hook"], "codex": ["skill", "subagent"]}


def test_a_failing_session_becomes_a_warning():
    class Broken(Adapter):
        name = "broken"
        activity_kinds = ("skill",)

        def iter_activities(self, session):
            if session.id == "bad":
                raise ValueError("boom")
            yield Activity(session_id=session.id, tool=self.name, kind="skill")

    a = Broken()
    sessions = [Session(id=i, tool="broken", adapter=a) for i in ("bad", "good")]
    # An activity without a time survives --since.
    since = Filters(since=datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert [x.session_id for x in iter_activities([a], since, sessions)] == ["good"]
    assert "boom" in a.warnings[0]


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("cat /x/a/SKILL.md /x/b/SKILL.md", ["a", "b"]),
        ("cd /x && nl -ba 'skills/a/SKILL.md' | sed -n '1,9p'", ["a"]),
        ("cat a/SKILL.md 2>&1\nhead -5 b/SKILL.md > /tmp/out", ["a", "b"]),
        ("Get-Content C:\\skills\\win\\SKILL.md", ["win"]),
        ("cat > a/SKILL.md", []),
        ("cat notes.md >> a/SKILL.md", []),
        ("sed -i '' s/x/y/ a/SKILL.md", []),
        ("rg x a/SKILL.md; ls a/SKILL.md; git diff a/SKILL.md", []),
        ('cat "$dir/SKILL.md" */SKILL.md SKILL.md ./SKILL.md', []),
        ("cat 'unbalanced a/SKILL.md", []),
    ],
)
def test_skills_read_by(command, expected):
    assert skills_read_by(command) == expected


def _reverse_listing(monkeypatch):
    """Make the file system list names in descending order."""
    walk, iterdir = os.walk, Path.iterdir

    def reversed_walk(*args, **kwargs):
        for dir_path, dirs, files in walk(*args, **kwargs):
            dirs.sort(reverse=True)  # in place, so that os.walk descends in this order
            yield dir_path, dirs, sorted(files, reverse=True)

    monkeypatch.setattr(os, "walk", reversed_walk)
    monkeypatch.setattr(Path, "iterdir", lambda p: iter(sorted(iterdir(p), reverse=True)))


def test_listing_order_does_not_matter(fixture_home, capsys, monkeypatch):
    root = fixture_home("claude-activity") / ".claude"
    args = ("--tool", "claude")
    rows, files, folders = _run(capsys, *args)[0], list(walk_files(root)), list_dir(root)
    _reverse_listing(monkeypatch)
    assert (_run(capsys, *args)[0], list(walk_files(root)), list_dir(root)) == (
        rows,
        files,
        folders,
    )


@pytest.mark.parametrize("reverse", [False, True])
def test_the_copy_that_has_the_child_is_kept(fixture_home, reverse):
    """A fork copies the call but not the child's file, and its id can sort first."""
    fixture_home("claude-activity")
    adapters = [ClaudeAdapter()]
    f = Filters()
    sessions = sorted(iter_sessions(adapters, f), key=lambda s: s.path, reverse=reverse)
    found = [a for a in iter_activities(adapters, f, sessions) if a.call_id == "toolu_n1"]
    assert [a.child_id for a in found] == ["nested"]
