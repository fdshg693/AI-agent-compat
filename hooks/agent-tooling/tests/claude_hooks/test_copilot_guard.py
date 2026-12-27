"""Generated Claude hooks do nothing when started by GitHub Copilot CLI or Grok Build.

Both also read the ``hooks`` of ``.claude/settings.json``. The builder
inserts guards into every ``claude:*`` output: ``COPILOT_CLI=1`` without
``CLAUDECODE``, or ``GROK_HOOK_EVENT`` -> no output, exit 0, before any third-party import or
module-level work of inlined code.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_tooling.hooks.common.long_run_state import session_paths

GENERATED_CLAUDE = (
    Path(__file__).resolve().parents[2] / "agent_tooling" / "hooks" / "generated" / "claude"
)
CLAUDE_HOOK_IDS = sorted(path.stem for path in GENERATED_CLAUDE.glob("*.py"))
PAYLOAD = {
    "hook_event_name": "PostToolUseFailure",
    "tool_name": "Bash",
    "tool_input": {"command": "ls"},
    "session_id": "sess-guard",
    "prompt": "hello",
}


def _files(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def test_every_claude_hook_is_covered():
    assert len(CLAUDE_HOOK_IDS) == 18


@pytest.mark.parametrize(
    "agent_env",
    [{"COPILOT_CLI": "1"}, {"GROK_HOOK_EVENT": "post_tool_use_failure", "CLAUDECODE": "1"}],
    ids=["copilot", "grok"],
)
@pytest.mark.parametrize("hook_id", CLAUDE_HOOK_IDS)
def test_other_agents_run_nothing(install_hook, hook_id, agent_env):
    hook_ = install_hook(hook_id)
    before = _files(hook_.project)
    result = hook_.run(PAYLOAD, env={**agent_env, "HOOK_LOG": "true"})
    assert result.returncode == 0, result.stderr
    assert result.stdout == "" and result.stderr == ""
    assert _files(hook_.project) == before


@pytest.mark.parametrize("claudecode", ["1", None])
def test_claude_code_still_runs(install_hook, claudecode):
    """``CLAUDECODE`` wins over an inherited ``COPILOT_CLI``; no ``COPILOT_CLI`` runs as before."""
    hook_ = install_hook("long_run_collector")
    env = {"LONG_RUN_FAILURE_STREAK_THRESHOLD": "1", "LONG_RUN_OP_THRESHOLD": "100"}
    if claudecode:
        env |= {"COPILOT_CLI": "1", "CLAUDECODE": claudecode}
    result = hook_.run(PAYLOAD, env=env)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["decision"] == "block"
    state_file, _ = session_paths(hook_.hooks_dir, "sess-guard")
    assert state_file.is_file()


def test_empty_claudecode_counts_as_unset(install_hook):
    hook_ = install_hook("long_run_collector")
    env = {"COPILOT_CLI": "1", "CLAUDECODE": "", "LONG_RUN_FAILURE_STREAK_THRESHOLD": "1"}
    result = hook_.run(PAYLOAD, env=env)
    assert result.returncode == 0 and result.stdout == ""
