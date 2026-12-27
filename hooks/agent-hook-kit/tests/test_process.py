"""The real thing: a separate Python process with stdin, stdout and an exit code."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from agent_hook_kit.build.project import OLDEST_PYTHON

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = """
from __future__ import annotations
import subprocess, sys
from agent_hook_kit import BeforeTool, Deny, Hook, Stop, run_hook
from agent_hook_kit.{agent} import {constant}

hook = Hook("process", on_error="deny")

@hook.before_tool()
def before(event: BeforeTool) -> Deny | None:
    print("stray print")
    subprocess.run([sys.executable, "-c", "print('stray child')"])
    if event.command == "crash":
        raise RuntimeError("boom \\u65e5\\u672c")
    return Deny("\\u65e5\\u672c\\u8a9e: " + event.command) if event.command != "ls" else None

sys.exit(run_hook(hook, {constant}))
"""


def oldest_python() -> str | None:
    """The oldest Python a built hook may be started with, if this machine has it."""
    version = ".".join(map(str, OLDEST_PYTHON))
    if path := shutil.which(f"python{version}"):
        return path
    if shutil.which("uv") is None:
        return None
    # Also finds the ones uv installed outside PATH. It downloads nothing.
    found = subprocess.run(
        ["uv", "python", "find", "--no-project", version], capture_output=True, text=True
    )
    return found.stdout.strip() if found.returncode == 0 else None


@pytest.fixture(params=["current", "oldest"])
def python(request: pytest.FixtureRequest) -> str:
    if request.param == "current":
        return sys.executable
    path = oldest_python()
    if path is None:
        pytest.skip("the oldest supported Python is not on this machine")
    return path


def run(
    python: str, tmp_path: Path, agent: str, stdin: bytes, **env: str
) -> subprocess.CompletedProcess[bytes]:
    script = tmp_path / "hook.py"
    script.write_text(SCRIPT.format(agent=agent, constant=agent.upper()), encoding="utf-8")
    return subprocess.run(
        [python, str(script)],
        input=stdin,
        capture_output=True,
        env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1", **env},
        timeout=60,
    )


def payload(command: str) -> bytes:
    data = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "cwd": str(ROOT),
    }
    return json.dumps(data, ensure_ascii=False).encode()


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_only_the_json_reaches_stdout(python: str, tmp_path: Path, agent: str) -> None:
    result = run(python, tmp_path, agent, payload("rm あ"), PYTHONIOENCODING="ascii")
    assert result.returncode == 0, result.stderr
    specific = json.loads(result.stdout)["hookSpecificOutput"]
    assert specific["permissionDecisionReason"] == "日本語: rm あ"
    assert b"stray print" in result.stderr
    assert b"stray child" in result.stderr


def test_no_opinion_is_an_empty_stdout(python: str, tmp_path: Path) -> None:
    result = run(python, tmp_path, "claude", payload("ls"))
    assert (result.returncode, result.stdout) == (0, b"")


@pytest.mark.parametrize("stdin", [payload("crash"), b"", b"\xff\xfe", b"{"])
def test_failure_denies_with_exit_code_zero(python: str, tmp_path: Path, stdin: bytes) -> None:
    result = run(python, tmp_path, "codex", stdin)
    assert result.returncode == 0
    assert json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_byte_order_mark_is_accepted(tmp_path: Path) -> None:
    result = run(sys.executable, tmp_path, "claude", b"\xef\xbb\xbf" + payload("ls"))
    assert (result.returncode, result.stdout) == (0, b"")


def test_debug_log_has_no_payload_values(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    run(sys.executable, tmp_path, "claude", payload("echo TOKEN"), AGENT_HOOK_KIT_LOG=str(logs))
    run(sys.executable, tmp_path, "claude", payload("crash"), AGENT_HOOK_KIT_LOG=str(logs))
    text = (logs / "process.jsonl").read_text(encoding="utf-8")
    first, second = (json.loads(line) for line in text.splitlines())
    assert (first["event"], first["tool"], first["output"]) == ("PreToolUse", "Bash", True)
    assert "TOKEN" not in text
    assert "RuntimeError" in second["traceback"]


def test_unwritable_log_does_not_break_the_hook(tmp_path: Path) -> None:
    blocked = tmp_path / "file"
    blocked.write_text("")
    result = run(sys.executable, tmp_path, "claude", payload("ls"), AGENT_HOOK_KIT_LOG=str(blocked))
    assert (result.returncode, result.stdout) == (0, b"")
