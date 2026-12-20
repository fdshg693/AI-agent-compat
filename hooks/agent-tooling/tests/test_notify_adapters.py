"""scenario `notify` のアダプタ: イベントごとに「出す／消す／何もしない」と通知の内容。

実際の通知は出さない（アダプタが import した `notify_post`／`notify_remove` を差し替える）。
生成物の実行は、通知を出さないイベント（消す・対象外）だけで確かめる。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import shutil

import pytest

from agent_tooling.adapters.antigravity import notify as antigravity_notify
from agent_tooling.adapters.claude import notify as claude_notify
from agent_tooling.adapters.codex import notify as codex_notify
from agent_tooling.adapters.common import notify_session
from agent_tooling.adapters.copilot import notify as copilot_notify
from agent_tooling.adapters.copilot.payload import copilot_event
from agent_tooling.adapters.kilo import notify as kilo_notify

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

    for module in (notify_session, antigravity_notify, copilot_notify):
        monkeypatch.setattr(module, "notify_post", post)
        monkeypatch.setattr(module, "notify_remove", remove)
    return recorded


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
            _payload("PreToolUse", tool_name="ExitPlanMode"),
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
    result = claude_notify.handle(payload)
    assert result["action"] == "post"
    ((kind, args, kwargs),) = calls
    assert kind == "post"
    assert args == (title, "/work/proj", body)
    assert kwargs["sound"] == sound
    assert kwargs["notification_id"] == "sid"
    assert kwargs["helper_app"].name == "ClaudeNotify.app"


def test_claude_post_subtitle_shortens_home(calls):
    home = os.path.expanduser("~")
    claude_notify.handle({"hook_event_name": "Stop", "session_id": "s", "cwd": home + "/w"})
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
    assert claude_notify.handle(payload)["action"] == "remove"
    ((kind, args, kwargs),) = calls
    assert (kind, args) == ("remove", ("sid",))
    assert "timeout" not in kwargs


def test_claude_session_end_removes_with_short_timeout(calls):
    claude_notify.handle(_payload("SessionEnd", reason="clear"))
    ((kind, args, kwargs),) = calls
    assert (kind, args) == ("remove", ("sid",))
    assert kwargs["timeout"] == 2.0


@pytest.mark.parametrize(
    "payload",
    [
        _payload("PreToolUse", tool_name="Bash"),
        # PreToolUse と同時に発火する。両方で投稿すると macOS で取り消し合う
        _payload(
            "PermissionRequest",
            tool_name="AskUserQuestion",
            tool_input={"questions": [{"question": "どれ？"}]},
        ),
        _payload("PermissionRequest", tool_name="ExitPlanMode", tool_input={"plan": "p"}),
        _payload("SessionStart"),
        {"session_id": "sid"},
    ],
)
def test_claude_ignores_other_events(calls, payload):
    assert claude_notify.handle(payload) == {"action": "none"}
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
    result = codex_notify.handle(payload)
    assert result["action"] == "post"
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
    assert codex_notify.handle(payload)["action"] == "remove"
    ((kind, args, kwargs),) = calls
    assert (kind, args) == ("remove", ("sid",))
    assert "timeout" not in kwargs


@pytest.mark.parametrize("event", ["Interrupt", "SessionEnd"])
def test_codex_sync_events_remove_with_short_timeout(calls, event):
    codex_notify.handle(_payload(event))
    ((kind, args, kwargs),) = calls
    assert (kind, args) == ("remove", ("sid",))
    assert kwargs["timeout"] == 2.0


@pytest.mark.parametrize(
    "payload",
    [
        _payload("PreToolUse", tool_name="Bash"),
        _payload("SessionStart"),
        {"session_id": "sid"},
    ],
)
def test_codex_ignores_other_events(calls, payload):
    assert codex_notify.handle(payload) == {"action": "none"}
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
    return {"event": event, "id": "ses_root", "root": root, "cwd": "/work/proj", **extra}


@pytest.mark.parametrize(
    ("payload", "title", "body", "sound"),
    [
        (_kilo("session.status", body="終わりました"), "✅ 完了 [proj]", "終わりました", "Hero"),
        (_kilo("session.status", body="  "), "✅ 完了 [proj]", "応答が完了しました", "Hero"),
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
    result = kilo_notify.handle(payload)
    assert result["action"] == "post"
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
        _kilo("chat.message"),
        _kilo("session.deleted"),
    ],
)
def test_kilo_removes(calls, payload):
    assert kilo_notify.handle(payload)["action"] == "remove"
    ((kind, args, kwargs),) = calls
    assert (kind, args) == ("remove", ("ses_root",))
    assert kwargs["helper_app"].name == "KiloNotify.app"


@pytest.mark.parametrize(
    "payload",
    [
        _kilo("session.status", root=False, body="子"),
        _kilo("chat.message", root=False),
        _kilo("session.deleted", root=False),
        _kilo("session.created"),
        {"event": "permission.asked", "root": True, "cwd": "/w"},
    ],
)
def test_kilo_ignores_other_events(calls, payload):
    assert kilo_notify.handle(payload) == {"action": "none"}
    assert calls == []


@pytest.mark.parametrize(
    "stdin",
    [
        json.dumps(_kilo("question.replied")),
        json.dumps(_kilo("chat.message", root=False)),
        json.dumps(_kilo("session.created")),
        "not json",
        "[]",
    ],
)
def test_kilo_generated_prints_nothing_and_exits_zero(stdin, tmp_path):
    result = _run_generated(stdin, tmp_path, "kilo")
    assert result.returncode == 0
    assert result.stdout == ""


def test_kilo_ts_sidecar_contract():
    text = (GENERATED / "kilo" / "notify.ts").read_text(encoding="utf-8")
    assert '"notify.py"' in text
    assert "spawnSync" not in text  # Kilo のイベントループを止めない
    assert '"@kilocode/plugin"' in text
    assert "args" not in text.replace("[script]", "")  # tool の args に触れない


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_kilo_ts_sidecar_behaviour():
    """TS sidecar を node で動かす（Node 22.18+ の型除去で .ts を直接 import する）。"""
    env = os.environ.copy()
    env["KILO_NOTIFY_TS"] = str(GENERATED / "kilo" / "notify.ts")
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
    monkeypatch.setattr(antigravity_notify.tempfile, "gettempdir", lambda: str(tmp_path))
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
    path = antigravity_notify.mark_path(name, suffix)
    assert path is not None
    return path


QUESTION_ARGS = {"questions": [{"question": "好きな色は？", "options": ["赤"]}, {"question": "次"}]}
PLAN_ARGS = {"ArtifactMetadata": {"RequestFeedback": True, "Summary": "s"}, "Content": "# plan"}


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
    result = antigravity_notify.handle(payload)
    assert result["action"] == "post"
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
    antigravity_notify.handle(_ag_stop(transcriptPath=transcript))
    assert calls[0][1][2] == "最後の応答"


@pytest.mark.parametrize(
    "content",
    [None, "", "not json\n[]\n", json.dumps({"type": "USER_INPUT", "content": "x"}) + "\n"],
)
def test_antigravity_last_response_missing(ag_tmp, content):
    if content is None:
        path = str(ag_tmp / "missing.jsonl")
    else:
        path = ag_tmp / "t.jsonl"
        path.write_text(content, encoding="utf-8")
    assert antigravity_notify.last_response(str(path)) == ""
    assert antigravity_notify.last_response("") == ""


def test_antigravity_last_response_reads_only_the_tail(ag_tmp, monkeypatch):
    monkeypatch.setattr(antigravity_notify, "TRANSCRIPT_TAIL_BYTES", 200)
    big = {"type": "PLANNER_RESPONSE", "content": "古い" + "x" * 500}
    last = {"type": "PLANNER_RESPONSE", "content": "最後"}
    path = _transcript(ag_tmp, big, last)
    assert antigravity_notify.last_response(path) == "最後"
    # 末尾に収まらない 1 行は諦める（途中から読んだ行は捨てる）
    path = _transcript(ag_tmp, big)
    assert antigravity_notify.last_response(path) == ""


def test_antigravity_post_without_ok_does_not_mark(ag_tmp, monkeypatch):
    monkeypatch.setattr(
        antigravity_notify, "notify_post", lambda *a, **k: {"ok": False, "mode": "unsupported"}
    )
    monkeypatch.setattr(antigravity_notify, "notify_remove", lambda *a, **k: {"ok": False})
    assert antigravity_notify.handle(_ag_stop())["action"] == "post"
    assert not _mark().exists()
    # 印が無いので、次の PreInvocation は何もしない
    assert antigravity_notify.handle(_ag("PreInvocation", invocationNum=0)) == {"action": "none"}


def test_antigravity_plan_review(calls, ag_tmp):
    assert antigravity_notify.handle(_ag_tool("PreToolUse", "write_file", PLAN_ARGS)) == {
        "action": "none"
    }
    assert calls == []
    assert _mark(suffix=".review").is_file()
    # 実行の途中のモデル呼び出しでは印がまだ無いので消さない
    assert antigravity_notify.handle(_ag("PreInvocation", invocationNum=1)) == {"action": "none"}
    transcript = _transcript(ag_tmp, {"type": "PLANNER_RESPONSE", "content": "プランです"})
    antigravity_notify.handle(_ag_stop(transcriptPath=transcript))
    ((kind, args, kwargs),) = calls
    assert args == ("📋 プラン確認待ち [proj]", "/work/proj", "プランです")
    assert kwargs["sound"] == "Glass"
    assert not _mark(suffix=".review").exists()
    # 次の完了は普通の完了
    antigravity_notify.handle(_ag_stop())
    assert calls[-1][1][0] == "✅ 完了 [proj]"


def test_antigravity_plan_review_mark_is_consumed_by_any_idle_stop(calls, ag_tmp):
    antigravity_notify.handle(_ag_tool("PreToolUse", "write_file", PLAN_ARGS))
    antigravity_notify.handle(_ag_stop("ERROR", error="e"))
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
    assert antigravity_notify.handle(_ag_tool("PreToolUse", "write_file", args)) == {
        "action": "none"
    }
    assert not _mark(suffix=".review").exists()


def test_antigravity_not_fully_idle_stop_keeps_review_mark(calls, ag_tmp):
    antigravity_notify.handle(_ag_tool("PreToolUse", "write_file", PLAN_ARGS))
    assert antigravity_notify.handle(_ag_stop(idle=False)) == {"action": "none"}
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
    assert antigravity_notify.handle(payload)["action"] == "remove"
    ((kind, args, kwargs),) = calls
    assert (kind, args) == ("remove", ("conv1",))
    assert kwargs["timeout"] == 2.0
    assert kwargs["helper_app"].name == "AntigravityNotify.app"
    assert not _mark().exists()


def test_antigravity_pre_invocation_removes_only_with_mark(calls, ag_tmp):
    payload = _ag("PreInvocation", invocationNum=0, initialNumSteps=3)
    assert antigravity_notify.handle(payload) == {"action": "none"}
    assert calls == []
    antigravity_notify.handle(_ag_tool("PreToolUse", "ask_question", QUESTION_ARGS))
    assert _mark().is_file()
    assert antigravity_notify.handle(payload)["action"] == "remove"
    assert not _mark().exists()
    assert antigravity_notify.handle(payload) == {"action": "none"}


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
    assert antigravity_notify.handle(payload) == {"action": "none"}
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
        {"conversationId": "conv1"},
    ],
)
def test_antigravity_ignores_other_events(calls, ag_tmp, payload):
    assert antigravity_notify.handle(payload) == {"action": "none"}
    assert calls == []


def test_antigravity_identifier_falls_back_to_conversation_id(calls, ag_tmp):
    payload = _ag_stop()
    del payload["rootConversationId"]
    antigravity_notify.handle(payload)
    assert calls[0][2]["notification_id"] == "conv1"


def test_antigravity_cwd_falls_back_to_workspace(calls, ag_tmp):
    antigravity_notify.handle(_ag_stop(cwd="", workspacePaths=["/ws/other"]))
    assert calls[0][1][:2] == ("✅ 完了 [other]", "/ws/other")


def test_antigravity_mark_path_sanitizes_id(ag_tmp):
    assert _mark("../a b/c").name == "abc"
    assert antigravity_notify.mark_path("../") is None


@pytest.mark.parametrize(
    ("payload", "event"),
    [
        ({"toolCall": {"name": "x"}, "stepIdx": 1}, "PreToolUse"),
        ({"toolCall": {"name": "x"}, "result": "", "error": ""}, "PostToolUse"),
        ({"invocationNum": 0}, "PreInvocation"),
        ({"fullyIdle": True, "error": ""}, "Stop"),
        ({"terminationReason": "NO_TOOL_CALL"}, "Stop"),
        ({"conversationId": "c"}, ""),
        ({"hookEventName": "Stop", "toolCall": {}}, "Stop"),
    ],
)
def test_antigravity_event_name(payload, event):
    assert antigravity_notify.event_name(payload) == event


@pytest.mark.parametrize(
    ("event", "output"),
    [
        ("PreToolUse", {"decision": "allow"}),
        ("", {"decision": "allow"}),
        ("PostToolUse", {}),
        ("PreInvocation", {}),
        ("Stop", {}),
    ],
)
def test_antigravity_output(event, output):
    assert antigravity_notify.output_for(event) == output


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
        (json.dumps({"toolCall": {"name": "run_command"}, "stepIdx": 0}), {"decision": "allow"}),
        ("not json", {"decision": "allow"}),
        ("[]", {"decision": "allow"}),
    ],
)
def test_antigravity_generated_prints_one_json_and_exits_zero(stdin, stdout, tmp_path):
    result = _run_generated(stdin, tmp_path, "antigravity")
    assert result.returncode == 0
    assert json.loads(result.stdout) == stdout
    assert result.stdout.count("\n") == 1


# ---------------------------------------------------------------------------
# GitHub Copilot
# ---------------------------------------------------------------------------


@pytest.fixture
def cp_tmp(monkeypatch, tmp_path):
    """印のファイルを一時ディレクトリに置く。"""
    monkeypatch.setattr(copilot_notify.tempfile, "gettempdir", lambda: str(tmp_path))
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
    ("payload", "event"),
    [
        (_cp(source="new", initialPrompt="x"), "sessionStart"),
        (_cp(reason="complete"), "sessionEnd"),
        (_cp(prompt="hi"), "userPromptSubmitted"),
        (_cp(prompt="hi", transformedPrompt="hi!"), "userPromptTransformed"),
        (_cp(toolName="bash", toolArgs={}), "preToolUse"),
        (_cp_post_tool(), "postToolUse"),
        (_cp(toolName="bash", toolArgs={}, error="x"), "postToolUseFailure"),
        (_cp(hookName="permissionRequest", toolName="bash", toolInput={}), "permissionRequest"),
        (_cp_stop(), "agentStop"),
        (_cp(transcriptPath="", agentName="explore", **CP_CHILD), "subagentStart"),
        (
            _cp(transcriptPath="", agentName="explore", response="r", stopReason="end_turn"),
            "subagentStop",
        ),
        (_cp(error={"message": "m"}, errorContext="system", recoverable=True), "errorOccurred"),
        (_cp(transcriptPath="", trigger="auto", customInstructions=""), "preCompact"),
        (_cp_notification("permission_prompt"), "notification"),
        ({"hook_event_name": "Stop", "session_id": "s"}, "agentStop"),
        ({"hook_event_name": "UserPromptSubmit", "session_id": "s"}, "userPromptSubmitted"),
        ({"sessionId": "s"}, ""),
    ],
)
def test_copilot_event_inference(payload, event):
    assert copilot_event(payload) == event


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
        (
            {"hook_event_name": "Stop", "session_id": "cs1", "cwd": "/work/proj"},
            "✅ 完了 [proj]",
            "応答が完了しました",
            "Hero",
        ),
    ],
)
def test_copilot_posts(calls, cp_tmp, payload, title, body, sound):
    result = copilot_notify.handle(payload)
    assert result["action"] == "post"
    (kind, args, kwargs) = calls[-1]
    assert kind == "post"
    assert args[0] == title
    assert args[2] == body
    assert kwargs["sound"] == sound
    assert kwargs["notification_id"] == "cs1"
    assert kwargs["timeout"] == copilot_notify.HOOK_CALL_TIMEOUT
    assert copilot_notify.mark_path("cs1").is_file()


def test_copilot_stop_body_is_last_main_agent_message(calls, cp_tmp):
    events = _cp_events(
        cp_tmp,
        _cp_message("前の応答"),
        _cp_message("最終の応答"),
        _cp_message(""),
        _cp_message("サブエージェントの応答", agentId="sub1"),
        {"type": "assistant.turn_end", "data": {}},
    )
    copilot_notify.handle(_cp_stop(transcriptPath=events))
    assert calls[-1][1][2] == "最終の応答"


def test_copilot_last_response_reads_only_the_tail(cp_tmp, monkeypatch):
    monkeypatch.setattr(copilot_notify, "TRANSCRIPT_TAIL_BYTES", 200)
    path = _cp_events(cp_tmp, _cp_message("x" * 400), _cp_message("最後"))
    assert copilot_notify.last_response(path) == "最後"
    assert copilot_notify.last_response(str(cp_tmp / "missing.jsonl")) == ""
    assert copilot_notify.last_response("") == ""


def test_copilot_removes_only_after_a_post(calls, cp_tmp):
    # 印が無ければ postToolUse・userPromptSubmitted は何もしない（ツールごとの呼び出しを軽く保つ）
    assert copilot_notify.handle(_cp_post_tool()) == {"action": "none"}
    assert copilot_notify.handle(_cp(prompt="次")) == {"action": "none"}
    assert calls == []

    copilot_notify.handle(_cp_notification("permission_prompt"))
    assert copilot_notify.handle(_cp_post_tool())["action"] == "remove"
    assert calls[-1][0] == "remove" and calls[-1][1] == ("cs1",)
    assert calls[-1][2]["timeout"] == copilot_notify.HOOK_CALL_TIMEOUT
    assert not copilot_notify.mark_path("cs1").exists()

    copilot_notify.handle(_cp_stop())
    assert copilot_notify.handle(_cp(prompt="次"))["action"] == "remove"


def test_copilot_session_end_always_removes(calls, cp_tmp):
    assert copilot_notify.handle(_cp(reason="complete"))["action"] == "remove"
    assert calls[-1][1] == ("cs1",)


def test_copilot_post_without_ok_does_not_mark(cp_tmp, monkeypatch):
    monkeypatch.setattr(
        copilot_notify, "notify_post", lambda *a, **k: {"ok": False, "mode": "unsupported"}
    )
    monkeypatch.setattr(copilot_notify, "notify_remove", lambda *a, **k: {"ok": False})
    assert copilot_notify.handle(_cp_stop())["action"] == "post"
    assert copilot_notify.handle(_cp_post_tool()) == {"action": "none"}


def test_copilot_subagent_events(calls, cp_tmp):
    child = {**CP_CHILD}
    # サブエージェントのターン終了・プロンプトはユーザーのものではない
    assert copilot_notify.handle(_cp_stop(sessionId="sub1", **child)) == {"action": "none"}
    assert copilot_notify.handle(_cp(sessionId="sub1", prompt="p", **child)) == {"action": "none"}
    assert copilot_notify.handle(_cp(sessionId="sub1", reason="complete", **child)) == {
        "action": "none"
    }
    assert calls == []
    # サブエージェント内の許可待ちは親セッションの ID で出し、次のツール呼び出しで消す
    copilot_notify.handle({**_cp_notification("permission_prompt"), "sessionId": "sub1", **child})
    assert calls[-1][2]["notification_id"] == "cs1"
    assert copilot_notify.handle(_cp_post_tool(sessionId="sub1", **child))["action"] == "remove"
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
        {"unexpected": True},
    ],
)
def test_copilot_ignores_other_events(calls, cp_tmp, payload):
    assert copilot_notify.handle(payload) == {"action": "none"}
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
