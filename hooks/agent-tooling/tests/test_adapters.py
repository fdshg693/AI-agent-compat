"""Adapter stdin/stdout contracts. Does not start GUI agents."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from agent_tooling.adapters.antigravity import nested_agents_md as antigravity_nested
from agent_tooling.adapters.claude import nested_agents_md as claude_nested
from agent_tooling.adapters.codex import nested_agents_md as codex_nested
from agent_tooling.adapters.cursor import nested_agents_md as cursor_nested
from agent_tooling.adapters.kilo import nested_agents_md as kilo_nested

PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "agent_tooling"
GENERATED = PACKAGE_ROOT / "hooks" / "generated"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_repo(tmp_path: Path, files: dict[str, str]) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    for rel, content in files.items():
        _write(repo / rel, content)
    return repo


def run_complete(agent: str, payload: dict, scenario: str = "nested_agents_md") -> tuple[int, str]:
    script = GENERATED / agent / f"{scenario}.py"
    result = subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout


def test_codex_bash_injects_nested_agents_md(tmp_path: Path):
    repo = make_repo(
        tmp_path,
        {"pkg/file.py": "x\n", "pkg/AGENTS.md": "from-pkg\n"},
    )
    code, stdout = run_complete(
        "codex",
        {
            "cwd": str(repo),
            "session_id": f"adapter-codex-{tmp_path.name}",
            "tool_name": "Bash",
            "tool_input": {"command": "cat pkg/file.py"},
        },
    )
    assert code == 0
    body = json.loads(stdout)
    ctx = body["hookSpecificOutput"]["additionalContext"]
    assert body["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
    assert "pkg/AGENTS.md:" in ctx
    assert "from-pkg" in ctx


def test_codex_untouched_exits_silent(tmp_path: Path):
    repo = make_repo(tmp_path, {"pkg/file.py": "x\n"})
    code, stdout = run_complete(
        "codex",
        {
            "cwd": str(repo),
            "session_id": f"adapter-codex-empty-{tmp_path.name}",
            "tool_name": "Bash",
            "tool_input": {"command": "echo hi"},
        },
    )
    assert code == 0
    assert stdout.strip() == ""


def test_claude_read_injects_agents_md(tmp_path: Path):
    repo = make_repo(
        tmp_path,
        {"pkg/file.py": "x\n", "pkg/AGENTS.md": "claude-pkg\n"},
    )
    code, stdout = run_complete(
        "claude",
        {
            "cwd": str(repo),
            "session_id": f"adapter-claude-{tmp_path.name}",
            "tool_name": "Read",
            "tool_input": {"file_path": "pkg/file.py"},
        },
    )
    assert code == 0
    body = json.loads(stdout)
    ctx = body["hookSpecificOutput"]["additionalContext"]
    assert body["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
    assert "permissionDecision" not in body
    assert "pkg/AGENTS.md:" in ctx
    assert "claude-pkg" in ctx


def test_claude_skips_dir_with_claude_md(tmp_path: Path):
    repo = make_repo(
        tmp_path,
        {
            "pkg/file.py": "x\n",
            "pkg/AGENTS.md": "should-skip\n",
            "pkg/CLAUDE.md": "@./AGENTS.md\n",
        },
    )
    code, stdout = run_complete(
        "claude",
        {
            "cwd": str(repo),
            "session_id": f"adapter-claude-skip-{tmp_path.name}",
            "tool_name": "Read",
            "tool_input": {"file_path": "pkg/file.py"},
        },
    )
    assert code == 0
    assert stdout.strip() == ""


def test_cursor_post_tool_use_additional_context(tmp_path: Path):
    repo = make_repo(
        tmp_path,
        {
            "AGENTS.md": "root-agents\n",
            "pkg/file.py": "x\n",
            "pkg/AGENTS.md": "cursor-pkg\n",
        },
    )
    code, stdout = run_complete(
        "cursor",
        {
            "cwd": str(repo),
            "conversation_id": f"adapter-cursor-{tmp_path.name}",
            "tool_name": "Read",
            "tool_input": {"path": "pkg/file.py"},
        },
    )
    assert code == 0
    body = json.loads(stdout)
    assert set(body) == {"additional_context"}
    ctx = body["additional_context"]
    assert "pkg/AGENTS.md:" in ctx
    assert "cursor-pkg" in ctx
    assert "root-agents" not in ctx
    assert "permission" not in body
    assert "updated_input" not in body


def test_antigravity_pre_tool_use_then_pre_invocation(tmp_path: Path):
    repo = make_repo(
        tmp_path,
        {"pkg/file.py": "x\n", "pkg/AGENTS.md": "ag-pkg\n"},
    )
    session = f"adapter-ag-{tmp_path.name}"
    pre_code, pre_out = run_complete(
        "antigravity",
        {
            "conversationId": session,
            "workspacePaths": [str(repo)],
            "toolCall": {"args": {"AbsolutePath": str(repo / "pkg" / "file.py")}},
        },
    )
    assert pre_code == 0
    assert json.loads(pre_out) == {"decision": "allow"}

    inv_code, inv_out = run_complete(
        "antigravity",
        {
            "conversationId": session,
            "workspacePaths": [str(repo)],
            "invocationNum": 1,
        },
    )
    assert inv_code == 0
    body = json.loads(inv_out)
    msg = body["injectSteps"][0]["ephemeralMessage"]
    assert "pkg/AGENTS.md:" in msg
    assert "ag-pkg" in msg


def test_antigravity_path_arg_key_is_recorded(tmp_path: Path):
    """Newer Antigravity tools (read_file/write_file/edit_file) pass `Path`."""
    repo = make_repo(
        tmp_path,
        {"pkg/file.py": "x\n", "pkg/AGENTS.md": "ag-path\n"},
    )
    session = f"adapter-ag-path-{tmp_path.name}"
    pre_code, pre_out = run_complete(
        "antigravity",
        {
            "conversationId": session,
            "workspacePaths": [str(repo)],
            "toolCall": {"args": {"Path": str(repo / "pkg" / "file.py")}},
        },
    )
    assert pre_code == 0
    assert json.loads(pre_out) == {"decision": "allow"}

    inv_code, inv_out = run_complete(
        "antigravity",
        {
            "conversationId": session,
            "workspacePaths": [str(repo)],
            "invocationNum": 1,
        },
    )
    assert inv_code == 0
    msg = json.loads(inv_out)["injectSteps"][0]["ephemeralMessage"]
    assert "ag-path" in msg


def test_antigravity_pre_invocation_without_pending_is_empty(tmp_path: Path):
    repo = make_repo(tmp_path, {"pkg/file.py": "x\n"})
    code, stdout = run_complete(
        "antigravity",
        {
            "conversationId": f"adapter-ag-empty-{tmp_path.name}",
            "workspacePaths": [str(repo)],
            "invocationNum": 1,
        },
    )
    assert code == 0
    assert json.loads(stdout) == {}


def test_kilo_python_returns_additional_context(tmp_path: Path):
    repo = make_repo(
        tmp_path,
        {"pkg/file.py": "x\n", "pkg/AGENTS.md": "kilo-pkg\n"},
    )
    code, stdout = run_complete(
        "kilo",
        {
            "cwd": str(repo),
            "session_id": f"adapter-kilo-{tmp_path.name}",
            "tool_name": "read",
            "tool_input": {"filePath": "pkg/file.py"},
        },
    )
    assert code == 0
    body = json.loads(stdout)
    assert set(body) == {"additionalContext"}
    assert "pkg/AGENTS.md:" in body["additionalContext"]
    assert "kilo-pkg" in body["additionalContext"]


def test_kilo_python_empty_context_when_nothing_found(tmp_path: Path):
    repo = make_repo(tmp_path, {"pkg/file.py": "x\n"})
    code, stdout = run_complete(
        "kilo",
        {
            "cwd": str(repo),
            "session_id": f"adapter-kilo-empty-{tmp_path.name}",
            "tool_name": "read",
            "tool_input": {"filePath": "pkg/file.py"},
        },
    )
    assert code == 0
    assert json.loads(stdout) == {"additionalContext": ""}


def test_kilo_ts_spawn_contract():
    text = (GENERATED / "kilo" / "nested_agents_md.ts").read_text(encoding="utf-8")
    assert "spawnSync" in text
    assert "additionalContext" in text
    assert "<system-reminder>" in text
    assert "output.output" in text
    assert "output.args =" not in text
    assert "throw" not in text
    assert "input.tool" in text
    assert "python" in text
    assert "python3" in text


_NESTED_HEADERS = {
    "claude": (
        "The following AGENTS.md files apply to files you are about to read or edit but were "
        "outside the cwd -> project-root path Claude Code loads at session start, and the "
        "directory has no CLAUDE.md of its own:"
    ),
    "codex": (
        "The following AGENTS.md files apply to files you are about to read or edit but were "
        "outside the project-root -> initial-cwd path Codex loads automatically at session start:"
    ),
    "cursor": "The following nested AGENTS.md files apply to the paths just touched:",
    "kilo": (
        "The following nested AGENTS.md files apply to the tool call that just ran "
        "(outside the project-root file loaded at session start):"
    ),
    "antigravity": (
        "The following nested AGENTS.md files apply to paths touched since "
        "the last model invocation:"
    ),
}
_NESTED_LIMITS = {
    "claude": (10_000, "chars"),
    "codex": (16_000, "bytes"),
    "cursor": (16_000, "bytes"),
    "kilo": (16_000, "bytes"),
    "antigravity": (16_000, "bytes"),
}


def _run_in_process(agent: str, repo: Path, monkeypatch, capsys) -> str:
    """Touch a/b/c/file.py and return the injected context."""
    target = str(repo / "a" / "b" / "c" / "file.py")
    session = "in-process"

    def feed(module, event: dict) -> dict:
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))
        assert module.main() == 0
        return json.loads(capsys.readouterr().out)

    if agent == "antigravity":
        event = {"conversationId": session, "workspacePaths": [str(repo)]}
        antigravity_nested.handle_pre_tool_use(
            {**event, "toolCall": {"args": {"AbsolutePath": target}}}
        )
        assert json.loads(capsys.readouterr().out) == {"decision": "allow"}
        assert antigravity_nested.handle_pre_invocation({**event, "invocationNum": 1}) == 0
        return json.loads(capsys.readouterr().out)["injectSteps"][0]["ephemeralMessage"]

    event = {"cwd": str(repo), "session_id": session, "tool_name": "Read"}
    event["tool_input"] = {"file_path": target}
    if agent == "claude":
        return feed(claude_nested, event)["hookSpecificOutput"]["additionalContext"]
    if agent == "codex":
        return feed(codex_nested, event)["hookSpecificOutput"]["additionalContext"]
    if agent == "cursor":
        return feed(cursor_nested, event)["additional_context"]
    return feed(kilo_nested, event)["additionalContext"]


def _chain_repo(tmp_path: Path, monkeypatch, contents: list[str]) -> Path:
    """AGENTS.md files at a/, a/b/, a/b/c/ with an isolated session cache."""
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(cache))
    files = {"a/b/c/file.py": "x\n"}
    # contents may name fewer files than there are directories.
    for directory, content in zip(("a", "a/b", "a/b/c"), contents, strict=False):
        files[f"{directory}/AGENTS.md"] = content
    return make_repo(tmp_path, files)


@pytest.mark.parametrize("agent", sorted(_NESTED_HEADERS))
def test_nested_context_exact_format_and_order(agent, tmp_path: Path, monkeypatch, capsys):
    repo = _chain_repo(tmp_path, monkeypatch, ["one", "two", "three"])
    assert _run_in_process(agent, repo, monkeypatch, capsys) == (
        _NESTED_HEADERS[agent] + "\n\n"
        "a/AGENTS.md:\none\n\n"
        "a/b/AGENTS.md:\ntwo\n\n"
        "a/b/c/AGENTS.md:\nthree\n"
    )


@pytest.mark.parametrize("over", [-1, 0, 1])
@pytest.mark.parametrize("agent", sorted(_NESTED_HEADERS))
def test_nested_context_cumulative_limit(agent, over, tmp_path: Path, monkeypatch, capsys):
    limit, unit = _NESTED_LIMITS[agent]
    first = "あ" * 100
    first_block = f"a/AGENTS.md:\n{first}\n"
    # Multibyte text: the limit counts characters, not encoded bytes.
    second = "い" * (limit + over - len(first_block) - len("a/b/AGENTS.md:\n\n"))
    second_block = f"a/b/AGENTS.md:\n{second}\n"
    assert len(first_block) + len(second_block) == limit + over
    repo = _chain_repo(tmp_path, monkeypatch, [first, second])

    note = f"(truncated: remaining AGENTS.md files omitted, over {limit} {unit})"
    parts = [first_block, note if over > 0 else second_block]
    assert _run_in_process(agent, repo, monkeypatch, capsys) == (
        _NESTED_HEADERS[agent] + "\n\n" + "\n".join(parts)
    )


@pytest.mark.parametrize("agent", sorted(_NESTED_HEADERS))
def test_nested_context_stops_at_first_oversized_file(agent, tmp_path: Path, monkeypatch, capsys):
    limit, unit = _NESTED_LIMITS[agent]
    repo = _chain_repo(tmp_path, monkeypatch, ["x" * limit, "small"])
    assert _run_in_process(agent, repo, monkeypatch, capsys) == (
        _NESTED_HEADERS[agent]
        + f"\n\n(truncated: remaining AGENTS.md files omitted, over {limit} {unit})"
    )


def test_antigravity_handle_pre_invocation_empty_outputs(tmp_path: Path, monkeypatch, capsys):
    repo = _chain_repo(tmp_path, monkeypatch, [])
    event = {"conversationId": "empty", "workspacePaths": [str(repo)], "invocationNum": 1}

    assert antigravity_nested.handle_pre_invocation(event) == 0
    assert capsys.readouterr().out == "{}\n"

    antigravity_nested.handle_pre_tool_use(
        {**event, "toolCall": {"args": {"AbsolutePath": str(repo / "a/b/c/file.py")}}}
    )
    capsys.readouterr()
    assert antigravity_nested.handle_pre_invocation(event) == 0
    assert capsys.readouterr().out == "{}\n"


def _rule_fixture(tmp_path: Path) -> Path:
    return make_repo(
        tmp_path,
        {
            ".claude/rules/python.md": '---\npaths:\n  - "**/*.py"\n---\nscoped-rule\n',
            "pkg/file.py": "x\n",
        },
    )


def test_scoped_codex_apply_patch_accepts_new_path(tmp_path: Path):
    repo = _rule_fixture(tmp_path)
    code, stdout = run_complete(
        "codex",
        {
            "cwd": str(repo),
            "session_id": f"scoped-codex-{tmp_path}",
            "tool_name": "apply_patch",
            "tool_input": {"command": "*** Add File: new.py\n"},
        },
        "scoped_rules",
    )
    assert code == 0
    assert "scoped-rule" in json.loads(stdout)["hookSpecificOutput"]["additionalContext"]


def test_scoped_claude_read_uses_additional_context(tmp_path: Path):
    repo = _rule_fixture(tmp_path)
    code, stdout = run_complete(
        "claude",
        {
            "cwd": str(repo),
            "session_id": f"scoped-claude-{tmp_path}",
            "tool_name": "Read",
            "tool_input": {"file_path": "pkg/file.py"},
        },
        "scoped_rules",
    )
    assert code == 0
    assert "scoped-rule" in json.loads(stdout)["hookSpecificOutput"]["additionalContext"]


def test_scoped_cursor_and_kilo_output_contracts(tmp_path: Path):
    repo = _rule_fixture(tmp_path)
    for agent, key in (("cursor", "additional_context"), ("kilo", "additionalContext")):
        code, stdout = run_complete(
            agent,
            {
                "cwd": str(repo),
                "session_id": f"scoped-{agent}-{tmp_path}",
                "tool_name": "read",
                "tool_input": {"path": "pkg/file.py", "filePath": "pkg/file.py"},
            },
            "scoped_rules",
        )
        assert code == 0
        assert "scoped-rule" in json.loads(stdout)[key]


def test_scoped_antigravity_buffers_until_invocation(tmp_path: Path):
    repo = _rule_fixture(tmp_path)
    session = f"scoped-ag-{tmp_path.name}-{abs(hash(str(tmp_path)))}"
    code, stdout = run_complete(
        "antigravity",
        {
            "conversationId": session,
            "workspacePaths": [str(repo)],
            "toolCall": {"args": {"TargetFile": str(repo / "pkg/file.py")}},
        },
        "scoped_rules",
    )
    assert code == 0
    assert json.loads(stdout) == {"decision": "allow"}
    code, stdout = run_complete(
        "antigravity",
        {"conversationId": session, "workspacePaths": [str(repo)], "invocationNum": 1},
        "scoped_rules",
    )
    assert code == 0
    assert "scoped-rule" in json.loads(stdout)["injectSteps"][0]["ephemeralMessage"]


def test_scoped_bash_with_no_recognizable_path_is_silent(tmp_path: Path):
    repo = _rule_fixture(tmp_path)
    code, stdout = run_complete(
        "codex",
        {
            "cwd": str(repo),
            "session_id": f"scoped-codex-empty-{tmp_path}",
            "tool_name": "Bash",
            "tool_input": {"command": "echo 'not a file read'"},
        },
        "scoped_rules",
    )
    assert code == 0
    assert stdout.strip() == ""
