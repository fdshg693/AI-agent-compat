"""The built Codex hook, run the way Codex runs it."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

NESTED = (
    Path(__file__).resolve().parents[1]
    / "agent_tooling"
    / "hooks"
    / "generated"
    / "codex"
    / "nested_agents_md.py"
)


def _run_hook(script: Path, payload: dict) -> tuple[int, str]:
    result = subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout


@pytest.mark.parametrize(
    ("tool", "command"),
    [
        ("Bash", "cat pkg/file.py"),
        ("Bash", 'cd pkg && cat "file.py"'),
        ("apply_patch", "*** Update File: pkg/file.py\n@@\n-print(1)\n+print(2)\n"),
    ],
)
def test_generated_stdin_finds_nested_file(tool: str, command: str, tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    pkg = repo / "pkg"
    pkg.mkdir()
    (pkg / "file.py").write_text("x\n", encoding="utf-8")
    (pkg / "AGENTS.md").write_text("from-pkg", encoding="utf-8")

    payload = {
        "cwd": str(repo),
        "hook_event_name": "PreToolUse",
        "session_id": f"parity-{tmp_path}",
        "tool_name": tool,
        "tool_input": {"command": command},
    }
    code, stdout = _run_hook(NESTED, payload)
    assert code == 0
    context = json.loads(stdout)["hookSpecificOutput"]["additionalContext"]
    assert "pkg/AGENTS.md:" in context
    assert "from-pkg" in context
