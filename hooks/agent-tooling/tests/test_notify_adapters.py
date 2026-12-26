"""scenario `notify`: イベントごとに「出す／消す／何もしない」と通知の内容。

実際の通知は出さない（本体が import した `notify_post`／`notify_remove` を差し替える）。
生成物の実行は、通知を出さないイベント（消す・対象外）だけで確かめる。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

import pytest
from agent_hook_kit.antigravity import ANTIGRAVITY
from agent_hook_kit.claude import CLAUDE
from agent_hook_kit.codex import CODEX
from agent_hook_kit.copilot import COPILOT
from agent_hook_kit.kilo import KILO
from agent_hook_kit.testing import HookTester

from agent_tooling.hooks.scenarios.notify import body as notify_body
from agent_tooling.hooks.scenarios.notify.marks import mark_path

GENERATED = Path(__file__).resolve().parents[1] / "agent_tooling" / "hooks" / "generated"


@pytest.fixture
def calls(monkeypatch):
    recorded: list[tuple[str, tuple, dict]] = []

    def post(*args, **kwargs):
        recorded.append(("post", args, kwargs))
        return {"ok": True, "mode": "fake"}

    def remove(*args, **kwargs):
        recorded.append(("remove", args, kwargs))
        return {"ok": True, "mode": "fake"}

    monkeypatch.setattr(notify_body, "notify_post", post)
    monkeypatch.setattr(notify_body, "notify_remove", remove)
    return recorded


def handle(agent, payload: dict) -> dict:
    """1 イベントを流し、何をしたかを返す。どのエージェントでも、フックは何も答えない。"""
    with mock.patch.object(notify_body, "_log") as log:
        result = HookTester(notify_body.hook, agent, cwd="/work/proj").send(payload)
    assert result.error is None
    assert result.no_opinion
    return {"action": log.call_args.args[1] if log.called else "none"}


def _payload(event: str, **extra) -> dict:
    return {"hook_event_name": event, "session_id": "sid", "cwd": "/work/proj", **extra}


@pytest.mark.parametrize(
    ("payload", "title", "body", "sound"),
    [
        (
            _payload(
                "PreToolUse",
                tool_name="AskUserQuestion",
                tool_input={"questions": [{"question": "どれ？"}, {"question": "次"}]},
            ),
            "❓ 質問 [proj]",
            "どれ？",
            "Glass",
        ),
        (
            _payload("PreToolUse", tool_name="AskUserQuestion", tool_input={}),
            "❓ 質問 [proj]",
            "回答が必要です",
            "Glass",
        ),
        (
            _payload("PreToolUse", tool_name="ExitPlanMode", tool_input={"plan": "p"}),
            "📋 プラン承認待ち [proj]",
            "プランを確認してください",
            "Glass",
        ),
        (
            _payload("PermissionRequest", tool_name="Bash", tool_input={"command": "ls -la"}),
            "🔐 許可待ち [proj]",
            "Bash: ls -la",
            "Glass",
        ),
        (
            _payload("PermissionRequest", tool_name="Edit", tool_input={"file_path": "/a.py"}),
            "🔐 許可待ち [proj]",
            "Edit: /a.py",
            "Glass",
        ),
        (
            _payload("PermissionRequest", tool_name="WebFetch", tool_input={"url": "https://x"}),
            "🔐 許可待ち [proj]",
            "WebFetch: https://x",
            "Glass",
        ),
        (
            _payload("PermissionRequest", tool_name="Task", tool_input={}),
            "🔐 許可待ち [proj]",
            "Task",
            "Glass",
        ),
        (
            _payload("Notification", title="MCP", message="入力してください"),
            "🔔 MCP [proj]",
            "入力してください",
            "Glass",
        ),
        (_payload("Notification", message="m"), "🔔 入力待ち [proj]", "m", "Glass"),
        (
            _payload("Stop", last_assistant_message="終わりました"),
            "✅ 完了 [proj]",
            "終わりました",
            "Hero",
        ),
        (_payload("Stop"), "✅ 完了 [proj]", "応答が完了しました", "Hero"),
    ],
)
def test_claude_posts(calls, payload, title, body, sound):
    handle(CLAUDE, payload)
    ((kind, args, kwargs),) = calls
    assert kind == "post"
    assert args == (title, "/work/proj", body)
    assert kwargs["sound"] == sound
    assert kwargs["notification_id"] == "sid"
    assert kwargs["helper_app"].name == "ClaudeNotify.app"


def test_claude_post_subtitle_shortens_home(calls):
    home = os.path.expanduser("~")
    handle(CLAUDE, {"hook_event_name": "Stop", "session_id": "s", "cwd": home + "/w"})
    assert calls[0][1][1] == "~/w"


@pytest.mark.parametrize(
    "payload",
    [
        _payload("UserPromptSubmit", prompt="次"),
        _payload("PostToolUse", tool_name="AskUserQuestion"),
        _payload("PostToolUse", tool_name="ExitPlanMode"),
    ],
)
def test_claude_removes(calls, payload):
    handle(CLAUDE, payload)
    ((kind, args, kwargs),) = calls
    assert (kind, args) == ("remove", ("sid",))
    assert kwargs["timeout"] is None


def test_claude_session_end_removes_with_short_timeout(calls):
    handle(CLAUDE, _payload("SessionEnd", reason="clear"))
    ((kind, args, kwargs),) = calls
    assert (kind, args) == ("remove", ("sid",))
    assert kwargs["timeout"] == 2.0


@pytest.mark.parametrize(
    "payload",
    [
        _payload("PreToolUse", tool_name="Bash", tool_input={"command": "ls"}),
        # PreToolUse と同時に発火する。両方で投稿すると macOS で取り消し合う
        _payload(
            "PermissionRequest",
            tool_name="AskUserQuestion",
            tool_input={"questions": [{"question": "どれ？"}]},
        ),
        _payload("PermissionRequest", tool_name="ExitPlanMode", tool_input={"plan": "p"}),
        _payload("SessionStart"),
    ],
)
def test_claude_ignores_other_events(calls, payload):
    handle(CLAUDE, payload)
    assert calls == []


@pytest.mark.parametrize(
    ("payload", "title", "body", "sound"),
    [
        (
            _payload(
                "PreToolUse",
                tool_name="request_user_input",
                tool_input={"questions": [{"header": "H", "question": "どれ？"}]},
            ),
            "❓ 質問 [proj]",
            "どれ？",
            "Glass",
        ),
        (
            _payload(
                "PreToolUse",
                tool_name="request_user_input",
                tool_input={"questions": [{"header": "見出し", "question": ""}]},
            ),
            "❓ 質問 [proj]",
            "見出し",
            "Glass",
        ),
        (
            _payload("PreToolUse", tool_name="request_user_input", tool_input={}),
            "❓ 質問 [proj]",
            "回答が必要です",
            "Glass",
        ),
        (
            _payload(
                "PermissionRequest",
                tool_name="Bash",
                tool_input={"description": "ネットワークに接続", "command": "curl x"},
            ),
            "🔐 許可待ち [proj]",
            "ネットワークに接続",
            "Glass",
        ),
        (
            _payload("PermissionRequest", tool_name="Bash", tool_input={"command": "rm -rf b"}),
            "🔐 許可待ち [proj]",
            "Bash: rm -rf b",
            "Glass",
        ),
        (
            _payload("PermissionRequest", tool_name="apply_patch", tool_input={}),
            "🔐 許可待ち [proj]",
            "apply_patch",
            "Glass",
        ),
        (
            _payload(
                "Stop", last_assistant_message="案です\n<proposed_plan>\n1. x\n</proposed_plan>"
            ),
            "📋 プラン確認待ち [proj]",
            "プランを確認してください",
            "Glass",
        ),
        (
            _payload("Stop", last_assistant_message="終わりました"),
            "✅ 完了 [proj]",
            "終わりました",
            "Hero",
        ),
        (
            _payload("Stop", last_assistant_message=None),
            "✅ 完了 [proj]",
            "応答が完了しました",
            "Hero",
        ),
    ],
)
def test_codex_posts(calls, payload, title, body, sound):
    handle(CODEX, payload)
    ((kind, args, kwargs),) = calls
    assert kind == "post"
    assert args == (title, "/work/proj", body)
    assert kwargs["sound"] == sound
    assert kwargs["notification_id"] == "sid"
    assert kwargs["helper_app"].name == "CodexNotify.app"


@pytest.mark.parametrize(
    "payload",
    [
        _payload("UserPromptSubmit", prompt="次"),
        _payload("PostToolUse", tool_name="request_user_input"),
    ],
)
def test_codex_removes(calls, payload):
    handle(CODEX, payload)
    ((kind, args, kwargs),) = calls
    assert (kind, args) == ("remove", ("sid",))
    assert kwargs["timeout"] is None


@pytest.mark.parametrize("event", ["Interrupt", "SessionEnd"])
def test_codex_sync_events_remove_with_short_timeout(calls, event):
    handle(CODEX, _payload(event))
    ((kind, args, kwargs),) = calls
    assert (kind, args) == ("remove", ("sid",))
    assert kwargs["timeout"] == 2.0


@pytest.mark.parametrize(
    "payload",
    [
        _payload("PreToolUse", tool_name="Bash", tool_input={"command": "ls"}),
        _payload("SessionStart"),
    ],
)
def test_codex_ignores_other_events(calls, payload):
    handle(CODEX, payload)
    assert calls == []


def _run_generated(
    stdin: str, tmp_path: Path, agent: str = "claude"
) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    # ヘルパー（~/Library/...）を見つけさせない。通知を出さないイベントだけを流す
    env["HOME"] = str(tmp_path)
    # Antigravity の印のファイル（一時ディレクトリ）も実環境に作らない
    for key in ("TMP", "TEMP", "TMPDIR"):
        env[key] = str(tmp_path)
    return subprocess.run(
        [sys.executable, str(GENERATED / agent / "notify.py")],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=30,
    )


@pytest.mark.parametrize(
    "stdin",
    [
        json.dumps(_payload("UserPromptSubmit", prompt="hi")),
        json.dumps(_payload("SessionEnd")),
        json.dumps(_payload("SessionStart")),
        "not json",
        "[]",
    ],
)
def test_claude_generated_prints_nothing_and_exits_zero(stdin, tmp_path):
    result = _run_generated(stdin, tmp_path)
    assert result.returncode == 0
    assert result.stdout == ""


@pytest.mark.parametrize(
    "stdin",
    [
        json.dumps(_payload("UserPromptSubmit", prompt="hi")),
        json.dumps(_payload("Interrupt")),
        json.dumps(_payload("SessionEnd")),
        json.dumps(_payload("SessionStart")),
        "not json",
        "[]",
    ],
)
def test_codex_generated_prints_nothing_and_exits_zero(stdin, tmp_path):
    result = _run_generated(stdin, tmp_path, "codex")
    assert result.returncode == 0
    assert result.stdout == ""


def _kilo(event: str, *, root: bool = True, **extra) -> dict:
    """What the bridge of the kit sends. ``root=False``: from a subagent of ses_root."""
    return {
        "hook_event_name": event,
        "session_id": "ses_root" if root else "ses_child",
        "parent_id": None if root else "ses_root",
        "cwd": "/work/proj" if root else "/work/child",
        "root_session": {"id": "ses_root", "cwd": "/work/proj"},
        **extra,
    }


@pytest.mark.parametrize(
    ("payload", "title", "body", "sound"),
    [
        (
            _kilo("session.status.idle", last_message="終わりました"),
            "✅ 完了 [proj]",
            "終わりました",
            "Hero",
        ),
        (
            _kilo("session.status.idle", last_message="  "),
            "✅ 完了 [proj]",
            "応答が完了しました",
            "Hero",
        ),
        (
            _kilo(
                "permission.asked",
                root=False,
                properties={"permission": "bash", "patterns": ["git push", "-f"]},
            ),
            "🔐 許可待ち [proj]",
            "bash git push -f",
            "Glass",
        ),
        (_kilo("permission.asked", properties={}), "🔐 許可待ち [proj]", "許可が必要です", "Glass"),
        (
            _kilo(
                "question.asked", properties={"questions": [{"question": "進む？", "header": "H"}]}
            ),
            "❓ 質問 [proj]",
            "進む？",
            "Glass",
        ),
        (
            _kilo(
                "question.asked", properties={"questions": [{"question": "", "header": "見出し"}]}
            ),
            "❓ 質問 [proj]",
            "見出し",
            "Glass",
        ),
        (_kilo("question.asked", properties={}), "❓ 質問 [proj]", "回答が必要です", "Glass"),
    ],
)
def test_kilo_posts(calls, payload, title, body, sound):
    handle(KILO, payload)
    ((kind, args, kwargs),) = calls
    assert kind == "post"
    assert args == (title, "/work/proj", body)
    assert kwargs["sound"] == sound
    assert kwargs["notification_id"] == "ses_root"
    assert kwargs["helper_app"].name == "KiloNotify.app"


@pytest.mark.parametrize(
    "payload",
    [
        _kilo("permission.replied", root=False),
        _kilo("question.replied"),
        _kilo("question.rejected", root=False),
        _kilo("chat.message", prompt="次"),
        _kilo("session.deleted"),
    ],
)
def test_kilo_removes(calls, payload):
    handle(KILO, payload)
    ((kind, args, kwargs),) = calls
    assert (kind, args) == ("remove", ("ses_root",))
    assert kwargs["helper_app"].name == "KiloNotify.app"


@pytest.mark.parametrize(
    "payload",
    [
        _kilo("session.status.idle", root=False, last_message="子"),
        _kilo("chat.message", root=False, prompt="次"),
        _kilo("session.deleted", root=False),
        # Kilo could not say which session is at the top.
        _kilo("permission.asked", properties={}, root_session=None),
    ],
)
def test_kilo_ignores_other_events(calls, payload):
    handle(KILO, payload)
    assert calls == []


@pytest.mark.parametrize(
    "stdin",
    [
        json.dumps(_kilo("question.replied")),
        json.dumps(_kilo("chat.message", root=False, prompt="次")),
        "not json",
        "[]",
    ],
)
def test_kilo_generated_prints_nothing_and_exits_zero(stdin, tmp_path):
    result = _run_generated(stdin, tmp_path, "kilo")
    assert result.returncode == 0
    assert result.stdout == ""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_kilo_plugin_behaviour():
    """プラグインと本物の Python を node で動かす（Node 22.18+ の型除去で .ts を直接 import する）。"""
    env = os.environ.copy()
    env["KILO_NOTIFY_DIR"] = str(GENERATED / "kilo")
    result = subprocess.run(
        ["node", "--test", str(Path(__file__).parent / "kilo" / "notify.test.mjs")],
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr


# ---------------------------------------------------------------------------
# Antigravity
# ---------------------------------------------------------------------------


@pytest.fixture
def ag_tmp(monkeypatch, tmp_path):
    """印のファイルを一時ディレクトリに置く。"""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return tmp_path


def _ag(event: str, **extra) -> dict:
    return {
        "hookEventName": event,
        "conversationId": "conv1",
        "rootConversationId": "conv1",
        "cwd": "/work/proj",
        **extra,
    }


def _ag_tool(event: str, name: str, args: dict | None = None, **extra) -> dict:
    return _ag(event, toolCall={"name": name, "args": args or {}, "id": "call_1"}, **extra)


def _ag_stop(reason: str = "NO_TOOL_CALL", *, idle: bool = True, **extra) -> dict:
    return _ag("Stop", terminationReason=reason, fullyIdle=idle, executionNum=0, **extra)


def _transcript(tmp_path: Path, *steps, raw: str = "") -> str:
    path = tmp_path / "transcript_full.jsonl"
    lines = [json.dumps(step, ensure_ascii=False) for step in steps]
    path.write_text("\n".join(lines) + "\n" + raw, encoding="utf-8")
    return str(path)


def _mark(name: str = "conv1", suffix: str = "") -> Path:
    path = mark_path("antigravity", name, suffix)
    assert path is not None
    return path


QUESTION_ARGS = {"questions": [{"question": "好きな色は？", "options": ["赤"]}, {"question": "次"}]}
PLAN_ARGS = {
    "Path": "/work/proj/plan.md",
    "Content": "# plan",
    "ArtifactMetadata": {"RequestFeedback": True, "Summary": "s"},
}


@pytest.mark.parametrize(
    ("payload", "title", "body", "sound"),
    [
        (
            _ag_tool("PreToolUse", "ask_question", QUESTION_ARGS),
            "❓ 質問 [proj]",
            "好きな色は？",
            "Glass",
        ),
        (_ag_tool("PreToolUse", "ask_question"), "❓ 質問 [proj]", "回答が必要です", "Glass"),
        (
            _ag_stop("ERROR", error="boom"),
            "⚠️ エラー [proj]",
            "boom",
            "Glass",
        ),
        (_ag_stop("ERROR", error=""), "⚠️ エラー [proj]", "エラーで停止しました", "Glass"),
        (
            _ag_stop("MAX_INVOCATIONS"),
            "⚠️ 上限で停止 [proj]",
            "MAX_INVOCATIONS",
            "Glass",
        ),
        (
            _ag_stop("MAX_TOKEN_BUDGET_EXCEEDED"),
            "⚠️ 上限で停止 [proj]",
            "MAX_TOKEN_BUDGET_EXCEEDED",
            "Glass",
        ),
        (_ag_stop(), "✅ 完了 [proj]", "応答が完了しました", "Hero"),
    ],
)
def test_antigravity_posts(calls, ag_tmp, payload, title, body, sound):
    handle(ANTIGRAVITY, payload)
    ((kind, args, kwargs),) = calls
    assert kind == "post"
    assert args == (title, "/work/proj", body)
    assert kwargs["sound"] == sound
    assert kwargs["notification_id"] == "conv1"
    assert kwargs["timeout"] == 2.0
    assert kwargs["helper_app"].name == "AntigravityNotify.app"
    assert _mark().is_file()


def test_antigravity_stop_body_is_last_planner_response(calls, ag_tmp):
    transcript = _transcript(
        ag_tmp,
        {"step_index": 0, "type": "USER_INPUT", "content": "hi"},
        {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "前の応答"},
        {"step_index": 2, "type": "PLANNER_RESPONSE", "content": "最後の応答"},
        {"step_index": 3, "type": "PLANNER_RESPONSE", "content": "  "},
        {"step_index": 4, "type": "SYSTEM_MESSAGE", "content": "sys"},
        raw="{broken\n",
    )
    handle(ANTIGRAVITY, _ag_stop(transcriptPath=transcript))
    assert calls[0][1][2] == "最後の応答"


def test_antigravity_post_without_ok_does_not_mark(ag_tmp, monkeypatch):
    monkeypatch.setattr(
        notify_body, "notify_post", lambda *a, **k: {"ok": False, "mode": "unsupported"}
    )
    monkeypatch.setattr(notify_body, "notify_remove", lambda *a, **k: {"ok": False})
    assert handle(ANTIGRAVITY, _ag_stop())["action"] == "post"
    assert not _mark().exists()
    # 印が無いので、次の PreInvocation は何もしない
    assert handle(ANTIGRAVITY, _ag("PreInvocation", invocationNum=0)) == {"action": "none"}


def test_antigravity_plan_review(calls, ag_tmp):
    assert handle(ANTIGRAVITY, _ag_tool("PreToolUse", "write_file", PLAN_ARGS)) == {
        "action": "none"
    }
    assert calls == []
    assert _mark(suffix=".review").is_file()
    # 実行の途中のモデル呼び出しでは印がまだ無いので消さない
    assert handle(ANTIGRAVITY, _ag("PreInvocation", invocationNum=1)) == {"action": "none"}
    transcript = _transcript(ag_tmp, {"type": "PLANNER_RESPONSE", "content": "プランです"})
    handle(ANTIGRAVITY, _ag_stop(transcriptPath=transcript))
    ((kind, args, kwargs),) = calls
    assert args == ("📋 プラン確認待ち [proj]", "/work/proj", "プランです")
    assert kwargs["sound"] == "Glass"
    assert not _mark(suffix=".review").exists()
    # 次の完了は普通の完了
    handle(ANTIGRAVITY, _ag_stop())
    assert calls[-1][1][0] == "✅ 完了 [proj]"


def test_antigravity_plan_review_mark_is_consumed_by_any_idle_stop(calls, ag_tmp):
    handle(ANTIGRAVITY, _ag_tool("PreToolUse", "write_file", PLAN_ARGS))
    handle(ANTIGRAVITY, _ag_stop("ERROR", error="e"))
    assert not _mark(suffix=".review").exists()


@pytest.mark.parametrize(
    "args",
    [
        {"Content": "x"},
        {"ArtifactMetadata": {"RequestFeedback": False}},
        {"ArtifactMetadata": "x"},
    ],
)
def test_antigravity_write_file_without_feedback_does_nothing(calls, ag_tmp, args):
    assert handle(ANTIGRAVITY, _ag_tool("PreToolUse", "write_file", {"Path": "/a", **args})) == {
        "action": "none"
    }
    assert not _mark(suffix=".review").exists()


def test_antigravity_not_fully_idle_stop_keeps_review_mark(calls, ag_tmp):
    handle(ANTIGRAVITY, _ag_tool("PreToolUse", "write_file", PLAN_ARGS))
    assert handle(ANTIGRAVITY, _ag_stop(idle=False)) == {"action": "none"}
    assert _mark(suffix=".review").is_file()


@pytest.mark.parametrize(
    "payload",
    [
        _ag_tool("PostToolUse", "ask_question", QUESTION_ARGS, result="A1: 赤", error=""),
        _ag_stop("USER_CANCELED"),
        _ag_stop("USER_CANCELED", idle=False),
    ],
)
def test_antigravity_removes(calls, ag_tmp, payload):
    _mark().parent.mkdir(parents=True, exist_ok=True)
    _mark().touch()
    _mark(suffix=".review").touch()
    handle(ANTIGRAVITY, payload)
    ((kind, args, kwargs),) = calls
    assert (kind, args) == ("remove", ("conv1",))
    assert kwargs["timeout"] == 2.0
    assert kwargs["helper_app"].name == "AntigravityNotify.app"
    assert not _mark().exists()


def test_antigravity_pre_invocation_removes_only_with_mark(calls, ag_tmp):
    payload = _ag("PreInvocation", invocationNum=0, initialNumSteps=3)
    handle(ANTIGRAVITY, payload)
    assert calls == []
    handle(ANTIGRAVITY, _ag_tool("PreToolUse", "ask_question", QUESTION_ARGS))
    assert _mark().is_file()
    handle(ANTIGRAVITY, payload)
    assert not _mark().exists()
    handle(ANTIGRAVITY, payload)


@pytest.mark.parametrize(
    "payload",
    [
        _ag_tool("PreToolUse", "ask_question", QUESTION_ARGS, conversationId="child"),
        _ag_tool("PreToolUse", "write_file", PLAN_ARGS, conversationId="child"),
        _ag_stop(conversationId="child"),
        _ag_stop("USER_CANCELED", conversationId="child"),
        _ag("PreInvocation", invocationNum=0, conversationId="child"),
    ],
)
def test_antigravity_ignores_child_conversations(calls, ag_tmp, payload):
    _mark().parent.mkdir(parents=True, exist_ok=True)
    _mark().touch()
    handle(ANTIGRAVITY, payload)
    assert calls == []
    assert not _mark(suffix=".review").exists()
    assert not _mark("child").exists()


@pytest.mark.parametrize(
    "payload",
    [
        _ag_tool("PreToolUse", "run_command", {"CommandLine": "dir"}),
        _ag_tool("PostToolUse", "run_command", result="ok"),
        _ag_stop(idle=False),
        _ag_stop("TERMINAL_STEP_TYPE"),
        _ag_stop("INJECTED_RESPONSE"),
        _ag_stop("SOMETHING_NEW"),
        _ag("SessionStart"),
        _ag("PostInvocation", invocationNum=0),
    ],
)
def test_antigravity_ignores_other_events(calls, ag_tmp, payload):
    handle(ANTIGRAVITY, payload)
    assert calls == []


def test_antigravity_identifier_falls_back_to_conversation_id(calls, ag_tmp):
    handle(ANTIGRAVITY, _ag_stop(rootConversationId=None))
    assert calls[0][2]["notification_id"] == "conv1"


def test_antigravity_cwd_falls_back_to_workspace(calls, ag_tmp):
    handle(ANTIGRAVITY, _ag_stop(cwd="", workspacePaths=["/ws/other"]))
    assert calls[0][1][:2] == ("✅ 完了 [other]", "/ws/other")


def test_antigravity_mark_path_sanitizes_id(ag_tmp):
    assert _mark("../a b/c").name == "abc"
    assert mark_path("antigravity", "../") is None


@pytest.mark.parametrize(
    ("stdin", "stdout"),
    [
        (json.dumps(_ag("PreInvocation", invocationNum=0)), {}),
        (json.dumps(_ag_stop(idle=False)), {}),
        (json.dumps(_ag_stop("TERMINAL_STEP_TYPE")), {}),
        (json.dumps(_ag_tool("PreToolUse", "run_command")), {"decision": "allow"}),
        (
            json.dumps(_ag_tool("PreToolUse", "ask_question", conversationId="child")),
            {"decision": "allow"},
        ),
        (json.dumps(_ag_tool("PostToolUse", "run_command", result="")), {}),
        ("not json", {"decision": "allow"}),
        ("[]", {"decision": "allow"}),
    ],
)
def test_antigravity_generated_prints_one_json_and_exits_zero(stdin, stdout, tmp_path):
    result = _run_generated(stdin, tmp_path, "antigravity")
    assert result.returncode == 0
    assert json.loads(result.stdout) == stdout


# ---------------------------------------------------------------------------
# GitHub Copilot
# ---------------------------------------------------------------------------


@pytest.fixture
def cp_tmp(monkeypatch, tmp_path):
    """印のファイルを一時ディレクトリに置く。"""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return tmp_path


CP_CHILD = {"agentId": "sub1", "agentType": "explore", "parentAgentId": "cs1"}


def _cp(**extra) -> dict:
    """camelCase 名で登録したときのペイロード（イベント名は入らない）。"""
    return {"sessionId": "cs1", "timestamp": 1796392799405, "cwd": "/work/proj", **extra}


def _cp_notification(kind: str, message: str = "Run command: echo hi") -> dict:
    return _cp(
        message=message,
        title="Permission needed",
        hook_event_name="Notification",
        notification_type=kind,
    )


def _cp_stop(**extra) -> dict:
    return _cp(
        **{"transcriptPath": "", "stopReason": "end_turn", "stop_hook_active": False, **extra}
    )


def _cp_post_tool(**extra) -> dict:
    return _cp(
        toolCallId="t1",
        toolName="powershell",
        toolArgs={"command": "echo hi"},
        toolResult={"resultType": "success", "textResultForLlm": "hi"},
        **extra,
    )


def _cp_events(tmp_path: Path, *records) -> str:
    path = tmp_path / "events.jsonl"
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8"
    )
    return str(path)


def _cp_message(content: str, **extra) -> dict:
    return {"type": "assistant.message", "data": {"content": content, "toolRequests": []}, **extra}


@pytest.mark.parametrize(
    ("payload", "title", "body", "sound"),
    [
        (
            _cp_notification("permission_prompt"),
            "🔐 許可待ち [proj]",
            "Run command: echo hi",
            "Glass",
        ),
        (
            _cp_notification("permission_prompt", ""),
            "🔐 許可待ち [proj]",
            "許可が必要です",
            "Glass",
        ),
        (_cp_notification("elicitation_dialog", "どれ？"), "❓ 質問 [proj]", "どれ？", "Glass"),
        (_cp_stop(), "✅ 完了 [proj]", "応答が完了しました", "Hero"),
    ],
)
def test_copilot_posts(calls, cp_tmp, payload, title, body, sound):
    handle(COPILOT, payload)
    (kind, args, kwargs) = calls[-1]
    assert kind == "post"
    assert args[0] == title
    assert args[2] == body
    assert kwargs["sound"] == sound
    assert kwargs["notification_id"] == "cs1"
    assert kwargs["timeout"] == 2.0
    assert mark_path("copilot", "cs1").is_file()


def test_copilot_stop_body_is_last_main_agent_message(calls, cp_tmp):
    events = _cp_events(
        cp_tmp,
        _cp_message("前の応答"),
        _cp_message("最終の応答"),
        _cp_message(""),
        _cp_message("サブエージェントの応答", agentId="sub1"),
        {"type": "assistant.turn_end", "data": {}},
    )
    handle(COPILOT, _cp_stop(transcriptPath=events))
    assert calls[-1][1][2] == "最終の応答"


def test_copilot_removes_only_after_a_post(calls, cp_tmp):
    # 印が無ければ postToolUse・userPromptSubmitted は何もしない（ツールごとの呼び出しを軽く保つ）
    assert handle(COPILOT, _cp_post_tool()) == {"action": "none"}
    assert handle(COPILOT, _cp(prompt="次")) == {"action": "none"}
    assert calls == []

    handle(COPILOT, _cp_notification("permission_prompt"))
    assert handle(COPILOT, _cp_post_tool())["action"] == "remove"
    assert calls[-1][0] == "remove" and calls[-1][1] == ("cs1",)
    assert calls[-1][2]["timeout"] == 2.0
    assert not mark_path("copilot", "cs1").exists()

    handle(COPILOT, _cp_stop())
    assert handle(COPILOT, _cp(prompt="次"))["action"] == "remove"


def test_copilot_session_end_always_removes(calls, cp_tmp):
    assert handle(COPILOT, _cp(reason="complete"))["action"] == "remove"
    assert calls[-1][1] == ("cs1",)


def test_copilot_post_without_ok_does_not_mark(cp_tmp, monkeypatch):
    monkeypatch.setattr(
        notify_body, "notify_post", lambda *a, **k: {"ok": False, "mode": "unsupported"}
    )
    monkeypatch.setattr(notify_body, "notify_remove", lambda *a, **k: {"ok": False})
    assert handle(COPILOT, _cp_stop())["action"] == "post"
    assert handle(COPILOT, _cp_post_tool()) == {"action": "none"}


def test_copilot_subagent_events(calls, cp_tmp):
    child = {**CP_CHILD}
    # サブエージェントのターン終了・プロンプトはユーザーのものではない
    assert handle(COPILOT, _cp_stop(sessionId="sub1", **child)) == {"action": "none"}
    assert handle(COPILOT, _cp(sessionId="sub1", prompt="p", **child)) == {"action": "none"}
    assert handle(COPILOT, _cp(sessionId="sub1", reason="complete", **child)) == {"action": "none"}
    assert calls == []
    # サブエージェント内の許可待ちは親セッションの ID で出し、次のツール呼び出しで消す
    handle(COPILOT, {**_cp_notification("permission_prompt"), "sessionId": "sub1", **child})
    assert calls[-1][2]["notification_id"] == "cs1"
    assert handle(COPILOT, _cp_post_tool(sessionId="sub1", **child))["action"] == "remove"
    assert calls[-1][1] == ("cs1",)


@pytest.mark.parametrize(
    "payload",
    [
        _cp_notification("agent_idle"),
        _cp_notification("shell_completed"),
        _cp(source="new"),
        _cp(toolName="bash", toolArgs={}),
        _cp(hookName="permissionRequest", toolName="bash", toolInput={}),
        _cp(reason="complete", sessionId=""),
    ],
)
def test_copilot_ignores_other_events(calls, cp_tmp, payload):
    handle(COPILOT, payload)
    assert calls == []


@pytest.mark.parametrize(
    "stdin",
    [
        json.dumps(_cp(source="new")),
        json.dumps(_cp_post_tool()),
        json.dumps(_cp(prompt="hi")),
        json.dumps(_cp(reason="complete")),
        json.dumps(_cp_notification("agent_idle")),
        "not json",
        "[]",
        "",
    ],
)
def test_copilot_generated_is_silent_and_exits_zero(stdin, tmp_path):
    result = _run_generated(stdin, tmp_path, "copilot")
    assert result.returncode == 0
    assert result.stdout == ""


@pytest.mark.parametrize("enabled", [True, False])
def test_claude_logs_the_result_when_asked(calls, monkeypatch, tmp_path, enabled):
    monkeypatch.setenv("HOOK_LOG", str(enabled))
    monkeypatch.setattr("agent_tooling.hooks.common.hook_log.hook_dir", lambda: tmp_path)
    tester = HookTester(notify_body.hook, CLAUDE, cwd="/work/proj")
    assert tester.send(_payload("Stop", last_assistant_message="秘密")).error is None
    logs = [json.loads(p.read_text(encoding="utf-8")) for p in tmp_path.glob("logs/notify/*.log")]
    assert [(log["event"], log["action"], log["result"]["ok"]) for log in logs] == (
        [("Stop", "post", True)] if enabled else []
    )
