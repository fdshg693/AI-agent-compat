#!/usr/bin/env python3
"""Antigravity adapter for the ``notify`` scenario: posts a per-conversation
notification when Antigravity needs the user, and removes it once the user
responds. One artifact is registered for every event below; the branch is
chosen from ``hookEventName`` (or, when missing, from the payload shape).

Post (title = ``<label> [<cwd folder>]``, subtitle = cwd with ``~``):

- ``PreToolUse`` ask_question: ❓ 質問 / the first question / sound Glass
- ``Stop`` (``fullyIdle``) by ``terminationReason``:
  ``NO_TOOL_CALL`` → 📋 プラン確認待ち (sound Glass) when an earlier
  ``write_file`` in this conversation asked for feedback
  (``args.ArtifactMetadata.RequestFeedback``), else ✅ 完了 (sound Hero); the
  body is the last ``PLANNER_RESPONSE`` in ``transcriptPath``.
  ``ERROR`` → ⚠️ エラー / ``error``; ``MAX_*`` → ⚠️ 上限で停止 / the reason.
  Other reasons do nothing.

Remove: ``PostToolUse`` ask_question, ``Stop`` ``USER_CANCELED``, and
``PreInvocation`` only when this hook posted a notification for the
conversation (a mark file in the temp dir), so the per-model-call event stays
cheap.

Antigravity has no permission-request event, so permission prompts are not
notified. Events of subagent conversations (``conversationId`` !=
``rootConversationId``) are ignored. The identifier is ``rootConversationId``
(else ``conversationId``), so each conversation keeps only its latest
notification. Posting/removing needs the AntigravityNotify helper .app on macOS
(``just --justfile agent-compat/hooks/agent-tooling/justfile notify-helper-mac
antigravity``); without it posts fall back to ``osascript`` and removes do
nothing. Other OSes do nothing.

Hooks are synchronous (no ``async``), so the helper and osascript are each
capped at 2 seconds (register with ``timeout: 5``). Output contract: always
prints one JSON object and exits 0. PreToolUse gets ``{"decision":"allow"}``
(never deny/ask); everything else gets ``{}`` (never ``continue`` on Stop, which
would keep the agent running).
"""

import contextlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

from agent_tooling.notify import (
    format_title,
    mac_helper_app,
    notify_post,
    notify_remove,
    shorten_home,
)

# macOS の通知ヘルパー（`notify-helper-mac antigravity` でビルドする .app の名前）
MAC_HELPER_NAME = "AntigravityNotify"
# 同期フックなので、ヘルパー・osascript をそれぞれこの秒数で打ち切る（hook.yaml の timeout は 5）
HOOK_CALL_TIMEOUT = 2.0

SOUND_ATTENTION = "Glass"
SOUND_DONE = "Hero"

QUESTION_TOOL = "ask_question"
PLAN_TOOL = "write_file"

REASON_DONE = "NO_TOOL_CALL"
REASON_CANCELED = "USER_CANCELED"
REASON_ERROR = "ERROR"
LIMIT_REASONS = ("MAX_INVOCATIONS", "MAX_FORCED_INVOCATIONS", "MAX_TOKEN_BUDGET_EXCEEDED")

# transcript は長い会話で数 MB になる。末尾のこのバイト数だけを読む
TRANSCRIPT_TAIL_BYTES = 256 * 1024
TRANSCRIPT_RESPONSE_TYPE = "PLANNER_RESPONSE"

# 通知の印・プラン確認待ちの印を置く場所（<temp>/agent-tooling-notify/antigravity/<id>[.review]）
MARK_SUBDIR = ("agent-tooling-notify", "antigravity")
REVIEW_SUFFIX = ".review"

ALLOW = {"decision": "allow"}


# ---------------------------------------------------------------------------
# ペイロード
# ---------------------------------------------------------------------------


def event_name(payload: dict) -> str:
    """`hookEventName`、無ければペイロードの形からイベント名を決める（不明なら空）。"""
    name = payload.get("hookEventName")
    if isinstance(name, str) and name:
        return name
    if isinstance(payload.get("toolCall"), dict):
        return "PostToolUse" if "result" in payload else "PreToolUse"
    # PostInvocation にも invocationNum がある。登録するのは PreInvocation だけ
    if "invocationNum" in payload:
        return "PreInvocation"
    if "fullyIdle" in payload or "terminationReason" in payload or "executionNum" in payload:
        return "Stop"
    return ""


def output_for(event: str) -> dict:
    """フックの出力。PreToolUse（と形の分からないもの）は allow、それ以外は空。"""
    if event in ("PreToolUse", ""):
        return dict(ALLOW)
    return {}


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def _is_child(payload: dict) -> bool:
    conversation = _text(payload.get("conversationId"))
    root = _text(payload.get("rootConversationId"))
    return bool(conversation and root and conversation != root)


def _notification_id(payload: dict) -> str:
    return _text(payload.get("rootConversationId")) or _text(payload.get("conversationId"))


def _cwd(payload: dict) -> str:
    cwd = _text(payload.get("cwd"))
    if cwd:
        return cwd
    paths = payload.get("workspacePaths")
    if isinstance(paths, list) and paths and _text(paths[0]):
        return paths[0]
    return os.getcwd()


def _tool_call(payload: dict) -> tuple[str, dict]:
    call = payload.get("toolCall")
    if not isinstance(call, dict):
        return "", {}
    args = call.get("args")
    return _text(call.get("name")), args if isinstance(args, dict) else {}


def _first_question(args: dict) -> str:
    questions = args.get("questions")
    if isinstance(questions, list) and questions and isinstance(questions[0], dict):
        text = _text(questions[0].get("question"))
        if text:
            return text
    return "回答が必要です"


def _requests_feedback(args: dict) -> bool:
    metadata = args.get("ArtifactMetadata")
    return isinstance(metadata, dict) and metadata.get("RequestFeedback") is True


def last_response(transcript_path: str) -> str:
    """transcript の末尾から、`content` が空でない最後の `PLANNER_RESPONSE` を返す。"""
    if not transcript_path:
        return ""
    try:
        with open(transcript_path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            start = max(0, size - TRANSCRIPT_TAIL_BYTES)
            handle.seek(start)
            data = handle.read()
    except OSError:
        return ""
    lines = data.decode("utf-8", errors="replace").splitlines()
    if start > 0 and lines:
        lines = lines[1:]  # 途中から読んだ最初の行は欠けている
    for line in reversed(lines):
        try:
            step = json.loads(line)
        except ValueError:
            continue
        if not isinstance(step, dict) or step.get("type") != TRANSCRIPT_RESPONSE_TYPE:
            continue
        content = _text(step.get("content")).strip()
        if content:
            return content
    return ""


# ---------------------------------------------------------------------------
# 印のファイル
# ---------------------------------------------------------------------------


def mark_path(notification_id: str, suffix: str = "") -> Path | None:
    """印のファイルのパス。id にファイル名に使える文字が無ければ None。"""
    safe = re.sub(r"[^A-Za-z0-9_-]", "", notification_id)
    if not safe:
        return None
    return Path(tempfile.gettempdir()).joinpath(*MARK_SUBDIR, safe + suffix)


def _mark_set(notification_id: str, suffix: str = "") -> None:
    path = mark_path(notification_id, suffix)
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    except OSError:
        pass


def _mark_exists(notification_id: str, suffix: str = "") -> bool:
    path = mark_path(notification_id, suffix)
    return path is not None and path.is_file()


def _mark_clear(notification_id: str, suffix: str = "") -> None:
    path = mark_path(notification_id, suffix)
    if path is None:
        return
    with contextlib.suppress(OSError):
        path.unlink()


# ---------------------------------------------------------------------------
# イベントごとの処理
# ---------------------------------------------------------------------------


def _stop_notification(payload: dict, notification_id: str) -> tuple[str, str, str] | None:
    """`fullyIdle` の Stop から `(label, body, sound)` を決める。通知しないなら None。"""
    reason = _text(payload.get("terminationReason"))
    review = _mark_exists(notification_id, REVIEW_SUFFIX)
    # プラン確認待ちの印は、その実行（execution）の終わりで必ず使い切る
    _mark_clear(notification_id, REVIEW_SUFFIX)
    if reason == REASON_DONE:
        body = last_response(_text(payload.get("transcriptPath"))) or "応答が完了しました"
        if review:
            return "📋 プラン確認待ち", body, SOUND_ATTENTION
        return "✅ 完了", body, SOUND_DONE
    if reason == REASON_ERROR:
        return "⚠️ エラー", _text(payload.get("error")) or "エラーで停止しました", SOUND_ATTENTION
    if reason in LIMIT_REASONS:
        return "⚠️ 上限で停止", reason, SOUND_ATTENTION
    return None


def build_notification(payload: dict, event: str) -> tuple[str, str, str] | None:
    """出すイベントなら `(label, body, sound)`。それ以外は None（印の更新はここで行う）。"""
    notification_id = _notification_id(payload)
    if event == "PreToolUse":
        name, args = _tool_call(payload)
        if name == QUESTION_TOOL:
            return "❓ 質問", _first_question(args), SOUND_ATTENTION
        if name == PLAN_TOOL and _requests_feedback(args):
            _mark_set(notification_id, REVIEW_SUFFIX)
        return None
    if event == "Stop" and payload.get("fullyIdle") is True:
        return _stop_notification(payload, notification_id)
    return None


def _should_remove(payload: dict, event: str) -> bool:
    if event == "PostToolUse":
        return _tool_call(payload)[0] == QUESTION_TOOL
    if event == "PreInvocation":
        return _mark_exists(_notification_id(payload))
    if event == "Stop":
        return _text(payload.get("terminationReason")) == REASON_CANCELED
    return False


def handle(payload: dict, event: str | None = None) -> dict:
    """1 イベントを処理し、結果を返す（テスト用）。"""
    if event is None:
        event = event_name(payload)
    if _is_child(payload):
        return {"action": "none"}
    notification_id = _notification_id(payload)
    helper_app = mac_helper_app(MAC_HELPER_NAME)

    if _should_remove(payload, event):
        result = notify_remove(notification_id, helper_app=helper_app, timeout=HOOK_CALL_TIMEOUT)
        _mark_clear(notification_id)
        if event == "Stop":
            _mark_clear(notification_id, REVIEW_SUFFIX)
        return {"action": "remove", "result": result}

    built = build_notification(payload, event)
    if built is None:
        return {"action": "none"}
    label, body, sound = built
    cwd = _cwd(payload)
    result = notify_post(
        format_title(label, cwd),
        shorten_home(cwd),
        body,
        sound=sound,
        notification_id=notification_id,
        helper_app=helper_app,
        timeout=HOOK_CALL_TIMEOUT,
    )
    if isinstance(result, dict) and result.get("ok") is True:
        _mark_set(notification_id)
    return {"action": "post", "result": result}


def main():
    event = ""
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        if isinstance(payload, dict):
            event = event_name(payload)
            handle(payload, event)
    except Exception:
        pass
    print(json.dumps(output_for(event)))
    return 0


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        main()
    sys.exit(0)
