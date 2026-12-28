"""stdin/stdout of the context hooks. Does not start GUI agents."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from agent_hook_kit.antigravity import ANTIGRAVITY
from agent_hook_kit.claude import CLAUDE
from agent_hook_kit.codex import CODEX
from agent_hook_kit.cursor import CURSOR
from agent_hook_kit.kilo import KILO
from agent_hook_kit.testing import HookTester

from agent_tooling.hooks.scenarios.nested_agents_md.body import hook
from agent_tooling.hooks.scenarios.scoped_rules.body import hook as scoped_hook

AGENTS = {agent.name: agent for agent in (CLAUDE, CODEX, CURSOR, ANTIGRAVITY, KILO)}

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
            "hook_event_name": "PreToolUse",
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
            "hook_event_name": "PreToolUse",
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
            "hook_event_name": "PreToolUse",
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
            "hook_event_name": "PreToolUse",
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
            "hook_event_name": "postToolUse",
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
            "hookEventName": "PreToolUse",
            "toolCall": {
                "name": "view_file",
                "args": {"AbsolutePath": str(repo / "pkg" / "file.py")},
            },
        },
    )
    assert pre_code == 0
    assert json.loads(pre_out) == {"decision": "allow"}

    inv_code, inv_out = run_complete(
        "antigravity",
        {
            "conversationId": session,
            "workspacePaths": [str(repo)],
            "hookEventName": "PreInvocation",
            "invocationNum": 1,
        },
    )
    assert inv_code == 0
    body = json.loads(inv_out)
    msg = body["injectSteps"][0]["systemMessage"]["systemMessage"]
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
            "hookEventName": "PreToolUse",
            "toolCall": {"name": "read_file", "args": {"Path": str(repo / "pkg" / "file.py")}},
        },
    )
    assert pre_code == 0
    assert json.loads(pre_out) == {"decision": "allow"}

    inv_code, inv_out = run_complete(
        "antigravity",
        {
            "conversationId": session,
            "workspacePaths": [str(repo)],
            "hookEventName": "PreInvocation",
            "invocationNum": 1,
        },
    )
    assert inv_code == 0
    msg = json.loads(inv_out)["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "ag-path" in msg


def test_antigravity_pre_invocation_without_pending_is_empty(tmp_path: Path):
    repo = make_repo(tmp_path, {"pkg/file.py": "x\n"})
    code, stdout = run_complete(
        "antigravity",
        {
            "conversationId": f"adapter-ag-empty-{tmp_path.name}",
            "workspacePaths": [str(repo)],
            "hookEventName": "PreInvocation",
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
            "hook_event_name": "tool.execute.after",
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


def test_kilo_python_is_silent_when_nothing_found(tmp_path: Path):
    repo = make_repo(tmp_path, {"pkg/file.py": "x\n"})
    code, stdout = run_complete(
        "kilo",
        {
            "hook_event_name": "tool.execute.after",
            "cwd": str(repo),
            "session_id": f"adapter-kilo-empty-{tmp_path.name}",
            "tool_name": "read",
            "tool_input": {"filePath": "pkg/file.py"},
        },
    )
    assert code == 0
    assert stdout == ""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_kilo_plugin_behaviour():
    """Loads the TypeScript plugin in Node (22.18+ strips the types) with its Python side."""
    result = subprocess.run(
        ["node", "--test", str(Path(__file__).parent / "kilo" / "nested_agents_md.test.mjs")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        env={**os.environ, "KILO_NESTED_DIR": str(GENERATED / "kilo")},
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr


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


def _injected(agent: str, repo: Path) -> str | None:
    """Touch a/b/c/file.py and return the injected context."""
    tester = HookTester(hook, AGENTS[agent], cwd=repo)
    target = str(repo / "a" / "b" / "c" / "file.py")
    samples = tester.samples
    # Codex has no tool that reads a file.
    return tester.before(
        samples.write(target, "x") if agent == "codex" else samples.read(target)
    ).context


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
def test_nested_context_exact_format_and_order(agent, tmp_path: Path, monkeypatch):
    repo = _chain_repo(tmp_path, monkeypatch, ["one", "two", "three"])
    assert _injected(agent, repo) == (
        _NESTED_HEADERS[agent] + "\n\n"
        "a/AGENTS.md:\none\n\n"
        "a/b/AGENTS.md:\ntwo\n\n"
        "a/b/c/AGENTS.md:\nthree\n"
    )


@pytest.mark.parametrize("over", [-1, 0, 1])
@pytest.mark.parametrize("agent", sorted(_NESTED_HEADERS))
def test_nested_context_cumulative_limit(agent, over, tmp_path: Path, monkeypatch):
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
    assert _injected(agent, repo) == (_NESTED_HEADERS[agent] + "\n\n" + "\n".join(parts))


@pytest.mark.parametrize("agent", sorted(_NESTED_HEADERS))
def test_nested_context_stops_at_first_oversized_file(agent, tmp_path: Path, monkeypatch):
    limit, unit = _NESTED_LIMITS[agent]
    repo = _chain_repo(tmp_path, monkeypatch, ["x" * limit, "small"])
    assert _injected(agent, repo) == (
        _NESTED_HEADERS[agent]
        + f"\n\n(truncated: remaining AGENTS.md files omitted, over {limit} {unit})"
    )


@pytest.mark.parametrize("agent", sorted(_NESTED_HEADERS))
def test_nested_context_is_added_once_per_session(agent, tmp_path: Path, monkeypatch):
    repo = _chain_repo(tmp_path, monkeypatch, ["one"])
    tester = HookTester(hook, AGENTS[agent], cwd=repo)
    call = tester.samples.shell("cat a/b/c/file.py")
    assert tester.before(call).context
    assert tester.before(call).no_opinion
    tester.session_id += "-next"
    assert tester.before(call).context


@pytest.mark.parametrize("agent", sorted(_NESTED_HEADERS))
def test_nested_file_that_did_not_fit_comes_with_the_next_call(agent, tmp_path: Path):
    limit, _unit = _NESTED_LIMITS[agent]
    repo = make_repo(
        tmp_path, {"a/AGENTS.md": "x" * limit, "a/b/AGENTS.md": "small", "a/b/file.py": "x"}
    )
    tester = HookTester(hook, AGENTS[agent], cwd=repo)
    call = tester.samples.shell("cat a/b/file.py")
    assert "small" not in (tester.before(call).context or "")
    assert (tester.before(call).context or "").endswith("a/b/AGENTS.md:\nsmall\n")
    assert tester.before(call).no_opinion


@pytest.mark.parametrize("agent", sorted(_NESTED_HEADERS))
def test_nested_file_that_appears_later_is_added(agent, tmp_path: Path):
    repo = make_repo(tmp_path, {"pkg/file.py": "x"})
    tester = HookTester(hook, AGENTS[agent], cwd=repo)
    call = tester.samples.shell("cat pkg/file.py")
    assert tester.before(call).no_opinion
    _write(repo / "pkg/AGENTS.md", "late")
    assert "late" in (tester.before(call).context or "")


@pytest.fixture
def nested_repo(tmp_path: Path) -> Path:
    return make_repo(tmp_path, {"pkg/AGENTS.md": "text", "pkg/file.py": "x"})


@pytest.mark.parametrize("agent", ["claude", "codex", "kilo"])
def test_nested_file_is_added_again_after_a_compaction(agent, nested_repo: Path):
    _check_compaction(HookTester(hook, AGENTS[agent], cwd=nested_repo))


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_nested_file_is_added_to_every_subagent(agent, nested_repo: Path):
    _check_subagents(HookTester(hook, AGENTS[agent], cwd=nested_repo))


def test_nested_file_is_added_again_after_clear_on_codex(nested_repo: Path):
    _check_clear(HookTester(hook, AGENTS["codex"], cwd=nested_repo))


@pytest.mark.parametrize("agent", sorted(_NESTED_HEADERS))
def test_nested_context_leaves_out_what_the_agent_loads(agent, tmp_path: Path, monkeypatch):
    """The root file never; the ones above the cwd only where the agent stops at the root."""
    repo = _chain_repo(tmp_path, monkeypatch, ["one", "two", "three"])
    _write(repo / "AGENTS.md", "root")
    tester = HookTester(hook, AGENTS[agent], cwd=repo / "a" / "b")
    result = tester.before(tester.samples.shell("cat c/file.py"), **_workspace(agent, repo))
    names = re.findall(r"^(\S+AGENTS\.md):$", result.context or "", re.M)
    above = [] if agent in ("claude", "codex") else ["a/AGENTS.md", "a/b/AGENTS.md"]
    assert names == [*above, "a/b/c/AGENTS.md"]


def _workspace(agent: str, repo: Path) -> dict:
    """The open folder, for the agents that send it: it stays the root when the cwd moves."""
    key = {"cursor": "workspace_roots", "antigravity": "workspacePaths"}.get(agent)
    cwd = {"cwd": str(repo / "a" / "b")}
    return {**cwd, key: [str(repo)]} if key else cwd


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
            "hook_event_name": "PreToolUse",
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
            "hook_event_name": "PreToolUse",
            "tool_name": "Read",
            "tool_input": {"file_path": "pkg/file.py"},
        },
        "scoped_rules",
    )
    assert code == 0
    assert "scoped-rule" in json.loads(stdout)["hookSpecificOutput"]["additionalContext"]


def test_scoped_cursor_and_kilo_output_contracts(tmp_path: Path):
    repo = _rule_fixture(tmp_path)
    for agent, key, event, tool in (
        ("cursor", "additional_context", "postToolUse", "Read"),
        ("kilo", "additionalContext", "tool.execute.after", "read"),
    ):
        code, stdout = run_complete(
            agent,
            {
                "cwd": str(repo),
                "session_id": f"scoped-{agent}-{tmp_path}",
                "hook_event_name": event,
                "tool_name": tool,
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
            "hookEventName": "PreToolUse",
            "toolCall": {
                "name": "write_to_file",
                "args": {"TargetFile": str(repo / "pkg/file.py")},
            },
        },
        "scoped_rules",
    )
    assert code == 0
    assert json.loads(stdout) == {"decision": "allow"}
    code, stdout = run_complete(
        "antigravity",
        {
            "conversationId": session,
            "workspacePaths": [str(repo)],
            "hookEventName": "PreInvocation",
            "invocationNum": 1,
        },
        "scoped_rules",
    )
    assert code == 0
    # The model reads a systemMessage; the hook used the deprecated ephemeralMessage before.
    assert "scoped-rule" in json.loads(stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]


def test_scoped_bash_with_no_recognizable_path_is_silent(tmp_path: Path):
    repo = _rule_fixture(tmp_path)
    code, stdout = run_complete(
        "codex",
        {
            "cwd": str(repo),
            "session_id": f"scoped-codex-empty-{tmp_path}",
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "echo 'not a file read'"},
        },
        "scoped_rules",
    )
    assert code == 0
    assert stdout.strip() == ""


RULE_HEADINGS = {
    "claude": "The following Claude Rules apply to paths you are about to read or edit:",
    "codex": "The following Claude Rules apply to paths you are about to read or edit:",
    "cursor": "The following Claude Rules apply to the paths just touched:",
    "antigravity": (
        "The following Claude Rules apply to paths touched since the last model invocation:"
    ),
    "kilo": "The following Claude Rules apply to the tool call that just ran:",
}


@pytest.fixture
def scoped(tmp_path: Path, monkeypatch):
    """A repository with one Rule, and a tester per agent with an isolated session cache."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    repo = _rule_fixture(tmp_path)
    return repo, lambda agent: HookTester(scoped_hook, AGENTS[agent], cwd=repo)


@pytest.mark.parametrize("agent", sorted(RULE_HEADINGS))
def test_scoped_rule_is_added_once_per_session_and_again_when_it_changes(agent, scoped):
    repo, tester_for = scoped
    tester = tester_for(agent)
    call = tester.samples.shell("cat pkg/file.py")
    matched = ".claude/rules/python.md (matched pkg/file.py):\n"
    assert tester.before(call).context == (f"{RULE_HEADINGS[agent]}\n\n{matched}scoped-rule\n")
    assert tester.before(call).no_opinion
    _write(repo / ".claude/rules/python.md", '---\npaths:\n  - "**/*.py"\n---\nchanged\n')
    assert "changed" in (tester.before(call).context or "")


@pytest.mark.parametrize("agent", sorted(RULE_HEADINGS))
def test_scoped_rules_over_the_limit_are_left_out(agent, scoped):
    repo, tester_for = scoped
    limit = 10_000 if agent == "claude" else 16_000
    body = "x" * limit
    _write(repo / ".claude/rules/python.md", f'---\npaths:\n  - "**/*.py"\n---\n{body}\n')
    tester = tester_for(agent)
    assert tester.before(tester.samples.write("new.py", "x")).context == (
        f"{RULE_HEADINGS[agent]}\n\n(truncated: remaining Rules omitted, over {limit} chars)"
    )


@pytest.mark.parametrize("agent", sorted(RULE_HEADINGS))
def test_scoped_rules_that_did_not_fit_come_with_the_next_call(agent, scoped):
    repo, tester_for = scoped
    front = '---\npaths:\n  - "**/*.py"\n---\n'
    for name in ("a", "b"):
        _write(repo / f".claude/rules/{name}.md", front + name * 9_000)
    tester = tester_for(agent)
    call = tester.samples.write("new.py", "x")
    names = [
        re.findall(r"rules/(\w+)\.md \(matched", tester.before(call).context or "")
        for _ in range(3)
    ]
    assert names == [["a"], ["b", "python"], []]


@pytest.mark.parametrize("agent", sorted(RULE_HEADINGS))
def test_scoped_rules_ignore_folders(agent, scoped):
    repo, tester_for = scoped
    (repo / "pkg.py").mkdir()
    tester = tester_for(agent)
    assert tester.before(tester.samples.shell("ls pkg.py")).no_opinion


COMPACTING = ("claude", "codex", "kilo")
SUBAGENT = {"agent_id": "sub-1", "agent_type": "test-type"}


@pytest.mark.parametrize("agent", COMPACTING)
def test_scoped_rule_is_added_again_after_a_compaction(agent, scoped):
    _, tester_for = scoped
    _check_compaction(tester_for(agent))


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_scoped_rule_is_added_to_every_subagent(agent, scoped):
    _, tester_for = scoped
    _check_subagents(tester_for(agent))


def test_scoped_rule_is_added_again_after_clear_on_codex(scoped):
    _, tester_for = scoped
    _check_clear(tester_for("codex"))


def _check_compaction(tester: HookTester) -> None:
    call = tester.samples.shell("cat pkg/file.py")
    assert tester.before(call).context
    assert tester.before(call).no_opinion
    assert tester.compacted().no_opinion
    assert tester.before(call).context
    assert tester.before(call).no_opinion


def _check_subagents(tester: HookTester) -> None:
    """Each gets it once, and the compaction of one leaves the others alone."""
    call = tester.samples.shell("cat pkg/file.py")
    assert tester.before(call).context
    assert tester.before(call, **SUBAGENT).context
    assert tester.before(call, **SUBAGENT).no_opinion
    tester.compacted(**SUBAGENT)
    assert tester.before(call).no_opinion
    assert tester.before(call, **SUBAGENT).context


def _check_clear(tester: HookTester) -> None:
    call = tester.samples.shell("cat pkg/file.py")
    assert tester.before(call).context
    tester.session_start("resume")
    assert tester.before(call).no_opinion
    tester.session_start("clear")
    assert tester.before(call).context


@pytest.mark.parametrize("agent", sorted(RULE_HEADINGS))
def test_scoped_rules_failure_lets_the_tool_run(agent, scoped):
    repo, tester_for = scoped
    _write(repo / ".claude/rules/python.md", "no frontmatter\n")
    tester = tester_for(agent)
    result = tester.before(tester.samples.write("new.py", "x"))
    assert result.no_opinion
    assert "missing YAML frontmatter" in (result.error or "")
