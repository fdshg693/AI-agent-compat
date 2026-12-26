"""Agent-session adapter contracts: stdin payload -> registry side effects."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from agent_tooling.core import sessions

PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "agent_tooling"
GENERATED = PACKAGE_ROOT / "hooks" / "generated"


def run_session(agent: str, payload: dict, directory: Path) -> tuple[int, str]:
    script = GENERATED / agent / "agent_sessions.py"
    env = os.environ.copy()
    env[sessions.DIRECTORY_ENV] = str(directory)
    result = subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    return result.returncode, result.stdout


def entries(directory: Path):
    return sessions.list_entries(str(directory))


def test_claude_start_cwd_end(tmp_path: Path):
    reg = tmp_path / "reg"
    code, stdout = run_session(
        "claude",
        {"hook_event_name": "SessionStart", "session_id": "s1", "cwd": "/work"},
        reg,
    )
    assert code == 0
    assert stdout == ""
    started = entries(reg)
    assert len(started) == 1
    assert started[0]["agent"] == "claude"
    assert started[0]["session_id"] == "s1"
    assert started[0]["cwd"] == "/work"
    assert started[0]["hook_event"] == "SessionStart"
    assert started[0]["pid_source"] in ("agent", "unknown")
    if started[0]["pid_source"] == "agent":
        assert started[0]["pid"] > 0

    code, stdout = run_session(
        "claude",
        {
            "hook_event_name": "CwdChanged",
            "session_id": "s1",
            "cwd": "/work",
            "new_cwd": "/work/sub",
        },
        reg,
    )
    assert code == 0 and stdout == ""
    assert entries(reg)[0]["cwd"] == "/work/sub"

    code, stdout = run_session("claude", {"hook_event_name": "SessionEnd", "session_id": "s1"}, reg)
    assert code == 0 and stdout == ""
    assert entries(reg) == []


def test_claude_end_without_start_is_noop(tmp_path: Path):
    reg = tmp_path / "reg"
    code, _ = run_session("claude", {"hook_event_name": "SessionEnd", "session_id": "ghost"}, reg)
    assert code == 0
    assert entries(reg) == []


def test_codex_start_and_end_are_silent(tmp_path: Path):
    reg = tmp_path / "reg"
    code, stdout = run_session(
        "codex",
        {"hook_event_name": "SessionStart", "session_id": "c1", "cwd": "/repo"},
        reg,
    )
    assert code == 0 and stdout == ""
    assert entries(reg)[0]["agent"] == "codex"
    assert entries(reg)[0]["cwd"] == "/repo"

    code, stdout = run_session("codex", {"hook_event_name": "SessionEnd", "session_id": "c1"}, reg)
    assert code == 0 and stdout == ""
    assert entries(reg) == []


def test_cursor_uses_workspace_roots(tmp_path: Path):
    reg = tmp_path / "reg"
    code, stdout = run_session(
        "cursor",
        {
            "hook_event_name": "sessionStart",
            "session_id": "cur1",
            "workspace_roots": ["/ws"],
        },
        reg,
    )
    assert code == 0 and stdout == ""
    assert entries(reg)[0]["cwd"] == "/ws"

    code, _ = run_session("cursor", {"hook_event_name": "sessionEnd", "session_id": "cur1"}, reg)
    assert code == 0
    assert entries(reg) == []


def test_cursor_conversation_id_fallback(tmp_path: Path):
    reg = tmp_path / "reg"
    code, _ = run_session(
        "cursor",
        {
            "hook_event_name": "sessionStart",
            "conversation_id": "conv-1",
            "workspace_roots": ["/ws2"],
        },
        reg,
    )
    assert code == 0
    assert entries(reg)[0]["session_id"] == "conv-1"


ANTIGRAVITY = {"conversationId": "ag1", "rootConversationId": "ag1", "workspacePaths": ["/ws"]}


def test_antigravity_pseudo_lifecycle(tmp_path: Path):
    reg = tmp_path / "reg"
    code, stdout = run_session(
        "antigravity",
        {**ANTIGRAVITY, "hookEventName": "PreInvocation", "invocationNum": 0},
        reg,
    )
    assert code == 0
    assert json.loads(stdout) == {}
    assert entries(reg)[0]["agent"] == "antigravity"
    assert entries(reg)[0]["cwd"] == "/ws"
    assert entries(reg)[0]["hook_event"] == "PreInvocation"

    code, stdout = run_session(
        "antigravity",
        {**ANTIGRAVITY, "hookEventName": "PreInvocation", "invocationNum": 1},
        reg,
    )
    assert code == 0 and json.loads(stdout) == {}
    assert len(entries(reg)) == 1

    code, stdout = run_session(
        "antigravity",
        {
            **ANTIGRAVITY,
            "hookEventName": "PreToolUse",
            "toolCall": {"name": "run_command", "args": {"CommandLine": "ls", "Cwd": "/ws/dir"}},
        },
        reg,
    )
    assert code == 0
    assert json.loads(stdout) == {"decision": "allow"}
    assert entries(reg)[0]["cwd"] == "/ws/dir"

    code, stdout = run_session(
        "antigravity",
        {**ANTIGRAVITY, "hookEventName": "Stop", "fullyIdle": False, "terminationReason": "x"},
        reg,
    )
    assert code == 0 and json.loads(stdout) == {}
    assert len(entries(reg)) == 1

    code, stdout = run_session(
        "antigravity",
        {**ANTIGRAVITY, "hookEventName": "Stop", "fullyIdle": True, "terminationReason": "idle"},
        reg,
    )
    assert code == 0 and json.loads(stdout) == {}
    assert entries(reg) == []


def test_antigravity_unknown_payload_returns_allow(tmp_path: Path):
    reg = tmp_path / "reg"
    code, stdout = run_session("antigravity", {"unexpected": True}, reg)
    assert code == 0
    assert json.loads(stdout) == {"decision": "allow"}


COPILOT_START = {
    "sessionId": "cp1",
    "timestamp": 1796392799405,
    "cwd": "/repo",
    "source": "new",
    "initialPrompt": "hi",
}
COPILOT_END = {"sessionId": "cp1", "timestamp": 1796392805247, "cwd": "/repo", "reason": "complete"}


def test_copilot_camel_case_start_and_end(tmp_path: Path):
    reg = tmp_path / "reg"
    code, stdout = run_session("copilot", COPILOT_START, reg)
    assert code == 0 and stdout == ""
    started = entries(reg)
    assert len(started) == 1
    assert started[0]["agent"] == "copilot"
    assert started[0]["session_id"] == "cp1"
    assert started[0]["cwd"] == "/repo"
    assert started[0]["hook_event"] == "sessionStart"
    # Copilot の PID は取れない（親は呼び出しごとのシェル）。TTL に任せる
    assert started[0]["pid_source"] == "unknown"
    assert started[0]["pid"] == 0

    code, stdout = run_session("copilot", COPILOT_END, reg)
    assert code == 0 and stdout == ""
    assert entries(reg) == []


def test_copilot_resume_starts_and_pascal_case_is_ignored(tmp_path: Path):
    reg = tmp_path / "reg"
    code, _ = run_session("copilot", {**COPILOT_START, "source": "resume"}, reg)
    assert code == 0 and len(entries(reg)) == 1

    # hook.yaml だけが登録の元で、camelCase 名しか使わない
    code, stdout = run_session(
        "copilot",
        {"hook_event_name": "SessionEnd", "session_id": "cp1", "reason": "complete"},
        reg,
    )
    assert code == 0 and stdout == ""
    assert len(entries(reg)) == 1


def test_copilot_ignores_subagents_and_other_events(tmp_path: Path):
    reg = tmp_path / "reg"
    child = {"agentId": "sub1", "agentType": "explore", "parentAgentId": "cp1"}
    for payload in (
        {**COPILOT_START, "sessionId": "sub1", **child},
        {"sessionId": "cp1", "cwd": "/repo", "prompt": "hello"},
        {
            "sessionId": "cp1",
            "cwd": "/repo",
            "transcriptPath": "/t/events.jsonl",
            "stopReason": "end_turn",
            "stop_hook_active": False,
        },
        {"cwd": "/repo", "source": "new"},
        {"unexpected": True},
    ):
        code, stdout = run_session("copilot", payload, reg)
        assert code == 0 and stdout == ""
    assert entries(reg) == []

    run_session("copilot", COPILOT_START, reg)
    code, _ = run_session("copilot", {**COPILOT_END, "sessionId": "sub1", **child}, reg)
    assert code == 0
    assert len(entries(reg)) == 1


def test_copilot_invalid_stdin_exits_zero(tmp_path: Path):
    script = GENERATED / "copilot" / "agent_sessions.py"
    for stdin in ("not json", "[]", ""):
        result = subprocess.run(
            [sys.executable, str(script)],
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, sessions.DIRECTORY_ENV: str(tmp_path / "reg")},
        )
        assert result.returncode == 0 and result.stdout == ""


def kilo(change: str, **info: str) -> dict:
    return {
        "hook_event_name": f"session.{change}",
        "session_id": "k1",
        "cwd": "/k",
        "parent_id": None,
        "headless": False,
        "pid": os.getpid(),
        "properties": {"info": {"id": "k1", **info}},
    }


def test_kilo_session_changes(tmp_path: Path):
    reg = tmp_path / "reg"
    code, stdout = run_session("kilo", kilo("created", directory="/k"), reg)
    assert code == 0 and stdout == ""
    started = entries(reg)[0]
    assert started["agent"] == "kilo"
    assert started["pid_source"] == "host"
    assert started["hook_event"] == "session.created"
    assert sessions.is_live(started) is True

    run_session("kilo", kilo("updated", directory="/k/sub"), reg)
    assert entries(reg)[0]["cwd"] == "/k/sub"
    run_session("kilo", kilo("updated"), reg)
    assert entries(reg)[0]["cwd"] == "/k/sub"

    run_session("kilo", kilo("deleted"), reg)
    assert entries(reg) == []


def test_kilo_ignores_other_events(tmp_path: Path):
    reg = tmp_path / "reg"
    code, _ = run_session("kilo", kilo("status.idle"), reg)
    assert code == 0
    assert entries(reg) == []


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_kilo_in_node():
    """生成した .ts を node で動かし、隣の本物の Python につなぐ（Node 22.18+ で .ts を直接 import する）。"""
    result = subprocess.run(
        ["node", "--test", str(Path(__file__).parent / "kilo" / "agent_sessions.test.mjs")],
        capture_output=True,
        text=True,
        check=False,
        env=os.environ | {"KILO_SESSIONS_DIR": str(GENERATED / "kilo")},
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_all_adapters_exist():
    for agent in ("claude", "codex", "cursor", "antigravity", "copilot", "kilo"):
        assert (GENERATED / agent / "agent_sessions.py").is_file()
