"""``Session.origin``: where a session was started, per tool, and the filter / grouping."""

import json
import os
import sqlite3

import pytest

from agent_logs import cli

CLAUDE_MAIN = "11111111-1111-1111-1111-111111111111"
CODEX_PARENT = "00000000-0000-7000-8000-0000000000a1"
CODEX_CHILD = "00000000-0000-7000-8000-0000000000b2"
CODEX_FORK = "00000000-0000-7000-8000-0000000000c1"
CODEX_FORKED_CHILD = "00000000-0000-7000-8000-0000000000b1"


@pytest.fixture
def sessions(capsys):
    def run(*argv: str) -> dict[str, dict]:
        assert cli.main(["sessions", "--json", "--limit", "0", *argv]) == 0
        captured = capsys.readouterr()
        return {r["id"]: r for r in map(json.loads, captured.out.splitlines())}

    return run


def _claude_file(home, name):
    return next((home / ".claude" / "projects").rglob(name))


def _add_entrypoints(path, *values):
    """Put ``values`` on the user / assistant records, repeating the last one."""
    left = list(values)
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(('{"type":"user"', '{"type":"assistant"')) and line.endswith("}"):
            value = left.pop(0) if len(left) > 1 else left[0]
            line = f'{line[:-1]},"entrypoint":"{value}"}}'
        lines.append(line)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _codex_file(home, thread):
    return next((home / ".codex" / "sessions").rglob(f"*{thread}.jsonl"))


def _set_originator(path, value):
    first, rest = path.read_text(encoding="utf-8").split("\n", 1)
    rec = json.loads(first)
    rec["payload"]["originator"] = value
    path.write_text(json.dumps(rec) + "\n" + rest, encoding="utf-8")


@pytest.mark.parametrize(
    ("value", "origin"),
    [
        ("cli", "terminal"),
        ("claude-vscode", "vscode"),
        ("sdk-cli", "print"),
        ("sdk-py", "sdk"),
        ("sdk-ts", "sdk"),
        ("something-new", "something-new"),
    ],
)
def test_claude_values(fixture_home, sessions, value, origin):
    home = fixture_home("claude")
    _add_entrypoints(_claude_file(home, f"{CLAUDE_MAIN}.jsonl"), value)
    row = sessions("--tool", "claude")[CLAUDE_MAIN]
    assert (row["origin"], row["origin_raw"]) == (origin, [value])
    assert "origins" not in row and "child" not in row


def test_missing_value_is_null(fixture_home, sessions):
    fixture_home("claude")
    row = sessions("--tool", "claude")[CLAUDE_MAIN]
    assert row["origin"] is None and row["origin_raw"] is None


def test_resumed_session_keeps_every_value_and_matches_any(fixture_home, sessions, capsys):
    home = fixture_home("claude")
    _add_entrypoints(_claude_file(home, f"{CLAUDE_MAIN}.jsonl"), "sdk-cli", "cli", "sdk-cli")
    row = sessions("--tool", "claude")[CLAUDE_MAIN]
    assert row["origin"] == "print"
    assert row["origin_raw"] == ["sdk-cli", "cli"]
    assert CLAUDE_MAIN in sessions("--tool", "claude", "--origin", "terminal")
    assert CLAUDE_MAIN in sessions("--tool", "claude", "--origin", "vscode,print")
    assert not sessions("--tool", "claude", "--origin", "vscode")
    assert cli.main(["search", "List the files", "--tool", "claude", "--origin", "vscode"]) == 1
    assert cli.main(["search", "List the files", "--tool", "claude", "--origin", "print"]) == 0
    capsys.readouterr()
    assert cli.main(["export", "--tool", "claude", "--origin", "vscode"]) == 0
    assert capsys.readouterr().out == ""


def test_claude_subagent_takes_the_parents_value(fixture_home, sessions):
    home = fixture_home("claude")
    main = _claude_file(home, f"{CLAUDE_MAIN}.jsonl")
    _add_entrypoints(main, "claude-vscode")
    assert sessions("--tool", "claude")["aaaa"]["origin"] == "vscode"
    rows = sessions("--tool", "claude", "--origin", "vscode")
    assert rows["aaaa"]["origin_raw"] == ["claude-vscode"]
    # Its own value wins.
    _add_entrypoints(_claude_file(home, "agent-aaaa.jsonl"), "sdk-py")
    assert sessions("--tool", "claude")["aaaa"]["origin"] == "sdk"


@pytest.mark.parametrize(
    ("value", "origin"),
    [
        ("codex_vscode", "vscode"),
        ("codex_cli_rs", "terminal"),
        ("codex-tui", "terminal"),
        ("codex_exec", "print"),
        ("Codex Desktop", "desktop"),
        ("my-harness", "my-harness"),
    ],
)
def test_codex_values(fixture_home, sessions, value, origin):
    home = fixture_home("codex-activity")
    _set_originator(_codex_file(home, CODEX_PARENT), value)
    row = sessions("--tool", "codex")[CODEX_PARENT]
    assert (row["origin"], row["origin_raw"]) == (origin, [value])


def test_codex_inherits_from_the_parent_but_not_from_a_fork_origin(fixture_home, sessions):
    home = fixture_home("codex-activity")
    parent = _codex_file(home, CODEX_PARENT)
    _set_originator(parent, "codex_exec")
    os.utime(parent, (0, 0))
    rows = sessions("--tool", "codex", "--since", "2026-01-01T00:00:00Z")
    assert CODEX_PARENT not in rows
    assert rows[CODEX_CHILD]["origin"] == "print"
    assert rows[CODEX_FORKED_CHILD]["origin"] == "print"
    assert rows[CODEX_FORK]["parent_id"] == CODEX_PARENT
    assert rows[CODEX_FORK]["origin"] is None
    # An unreadable parent leaves the child without a value.
    parent.unlink()
    assert sessions("--tool", "codex")[CODEX_CHILD]["origin"] is None


def test_copilot_values(fixture_home, sessions):
    home = fixture_home("copilot")
    state = home / ".copilot" / "session-state"

    def origin(sid, text):
        path = state / sid / "workspace.yaml"
        kept = [x for x in path.read_text(encoding="utf-8").splitlines() if "client_name" not in x]
        path.write_text("\n".join([*kept, text]) + "\n", encoding="utf-8")
        row = sessions("--tool", "copilot")[sid]
        return row["origin"], row["origin_raw"]

    cli_id = "00000000-0000-4000-8000-0000000000c1"
    vscode_id = "00000000-0000-4000-8000-0000000000f1"  # has vscode.metadata.json
    assert origin(cli_id, "client_name: github/cli") == ("terminal", ["github/cli"])
    assert origin(cli_id, "client_name: vscode-agent-host") == ("vscode", ["vscode-agent-host"])
    assert origin(cli_id, "client_name: sdk") == ("sdk", ["sdk"])
    assert origin(vscode_id, "client_name: sdk") == ("vscode", ["sdk"])
    assert origin(cli_id, "") == (None, None)
    both = "client_name: vscode-agent-host\nlast_client_name: github/cli"
    assert origin(cli_id, both) == ("vscode", ["vscode-agent-host", "github/cli"])
    assert cli_id in sessions("--tool", "copilot", "--origin", "terminal")


def test_cursor_and_antigravity_follow_the_location(fixture_home, sessions):
    fixture_home("cursor")
    by_source = {(r["source"], r["origin"]) for r in sessions("--tool", "cursor").values()}
    # The subagent's parent is a CLI session.
    assert by_source <= {
        ("cli", "terminal"),
        ("ide", "ide"),
        ("transcript", None),
        ("subagent", "terminal"),
    }
    assert ("cli", "terminal") in by_source and ("subagent", "terminal") in by_source
    fixture_home("antigravity")
    by_source = {(r["source"], r["origin"]) for r in sessions("--tool", "antigravity").values()}
    assert by_source <= {
        ("antigravity", None),
        ("antigravity-cli", "terminal"),
        ("antigravity-ide", "ide"),
    }
    assert ("antigravity", None) in by_source and ("antigravity-ide", "ide") in by_source


def test_cline_values(fixture_home, sessions):
    fixture_home("cline")
    rows = sessions("--tool", "cline").values()
    assert {r["origin"] for r in rows if r["source"] == "vscode-legacy"} == {"vscode"}
    assert {r["origin"] for r in rows if r["source"] == "cli-legacy"} == {None}
    assert {r["origin"] for r in rows if r["source"] == "cli"} == {"terminal"}


def test_cline_subagents_inherit(fixture_home, sessions):
    fixture_home("cline-activity")
    rows = [r for r in sessions("--tool", "cline").values() if r["source"] == "subagent"]
    assert rows and {r["origin"] for r in rows} == {"terminal"}


def test_kilo_has_no_origin(fixture_home, sessions):
    fixture_home("kilo")
    assert {r["origin"] for r in sessions("--tool", "kilo").values()} == {None}


def test_a_circle_of_parents_ends(fixture_home, sessions):
    home = fixture_home("kilo")
    db = home / ".local" / "share" / "kilo" / "kilo.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "UPDATE session SET parent_id = 'ses_0000000000000000000000000x' WHERE id LIKE '%y'"
        )
    assert len(sessions("--tool", "kilo")) == 3


def test_stats_by_origin(fixture_home, capsys):
    home = fixture_home("claude")
    _add_entrypoints(_claude_file(home, f"{CLAUDE_MAIN}.jsonl"), "cli", "sdk-cli")
    assert cli.main(["stats", "--by", "origin", "--tool", "claude", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    # A session with several origins counts once, under the first. The subagent inherits it.
    assert {r["key"]: r["sessions"] for r in data["rows"]} == {"terminal": 2, "(unknown)": 1}
