#!/usr/bin/env python3
"""GitHub Copilot adapter for the ``notify`` scenario: posts a per-session
notification when Copilot needs the user, and removes it once the user
responds. One artifact is registered for every event below. camelCase payloads
carry no event name, so the event is inferred from the fields (see
``payload.copilot_event``); ``notification`` carries ``hook_event_name``.

Post (title = ``<label> [<cwd folder>]``, subtitle = cwd with ``~``):

- ``notification`` ``permission_prompt``: 🔐 許可待ち / ``message`` / sound Glass
- ``notification`` ``elicitation_dialog``: ❓ 質問 / ``message`` / sound Glass
- ``agentStop`` (main agent only): ✅ 完了 / the last ``assistant.message`` of
  the main agent in ``transcriptPath`` (``events.jsonl``) / sound Hero

``agent_idle`` is not used: ``agentStop`` already marks the end of a turn and
has the reply text, and both would post for the same turn.

Remove: ``userPromptSubmitted`` (main agent) and ``postToolUse`` only when this
hook posted a notification for the session (a mark file in the temp dir), so
the per-tool hook stays cheap; ``sessionEnd`` always.

The identifier is the session id. A subagent's events carry the subagent's id
as ``sessionId`` and the parent's as ``parentAgentId``, so the parent id is used
instead: a permission prompt inside a subagent posts for its session and the
subagent's next tool call removes it. A subagent's ``agentStop`` and
``userPromptSubmitted`` are ignored (they are not the user's turn).

Posting/removing needs the CopilotNotify helper .app on macOS (``just
--justfile agent-compat/hooks/agent-tooling/justfile notify-helper-mac
copilot``); without it posts fall back to ``osascript`` and removes do nothing.
Other OSes do nothing. ``notification`` does not fire in Copilot cloud agent.

Hooks other than ``notification`` are synchronous, so the helper and osascript
are each capped at 2 seconds (register with ``timeout: 5``). Prints nothing and
always exits 0 (never ``decision`` on ``agentStop``, which would force another
turn). Do not register ``preToolUse``: a non-zero exit there denies the call.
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

from .payload import copilot_event, copilot_parent_id, copilot_session_id, is_subagent

# macOS の通知ヘルパー（`notify-helper-mac copilot` でビルドする .app の名前）
MAC_HELPER_NAME = "CopilotNotify"
# 同期フックなので、ヘルパー・osascript をそれぞれこの秒数で打ち切る（hook.yaml の timeout は 5）
HOOK_CALL_TIMEOUT = 2.0

SOUND_ATTENTION = "Glass"
SOUND_DONE = "Hero"

NOTIFICATION_LABELS = {
    "permission_prompt": ("🔐 許可待ち", "許可が必要です"),
    "elicitation_dialog": ("❓ 質問", "回答が必要です"),
}

# events.jsonl は長い会話で数 MB になる。末尾のこのバイト数だけを読む
TRANSCRIPT_TAIL_BYTES = 256 * 1024
TRANSCRIPT_MESSAGE_TYPE = "assistant.message"

# 通知を出した印を置く場所（<temp>/agent-tooling-notify/copilot/<id>）
MARK_SUBDIR = ("agent-tooling-notify", "copilot")


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def notification_id(payload: dict) -> str:
    """通知の identifier。サブエージェントのイベントは親の ID に寄せる。"""
    return copilot_parent_id(payload) or copilot_session_id(payload)


def last_response(transcript_path: str) -> str:
    """events.jsonl の末尾から、メインエージェントの最後の空でない `assistant.message` を返す。"""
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
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or record.get("type") != TRANSCRIPT_MESSAGE_TYPE:
            continue
        # サブエージェントのメッセージにはトップレベルの agentId が付く
        if record.get("agentId"):
            continue
        data_ = record.get("data")
        content = _text(data_.get("content")).strip() if isinstance(data_, dict) else ""
        if content:
            return content
    return ""


# ---------------------------------------------------------------------------
# 印のファイル
# ---------------------------------------------------------------------------


def mark_path(notification_id_: str) -> Path | None:
    """印のファイルのパス。id にファイル名に使える文字が無ければ None。"""
    safe = re.sub(r"[^A-Za-z0-9_-]", "", notification_id_)
    if not safe:
        return None
    return Path(tempfile.gettempdir()).joinpath(*MARK_SUBDIR, safe)


def _mark_set(notification_id_: str) -> None:
    path = mark_path(notification_id_)
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    except OSError:
        pass


def _mark_exists(notification_id_: str) -> bool:
    path = mark_path(notification_id_)
    return path is not None and path.is_file()


def _mark_clear(notification_id_: str) -> None:
    path = mark_path(notification_id_)
    if path is None:
        return
    with contextlib.suppress(OSError):
        path.unlink()


# ---------------------------------------------------------------------------
# イベントごとの処理
# ---------------------------------------------------------------------------


def build_notification(payload: dict, event: str) -> tuple[str, str, str] | None:
    """出すイベントなら `(label, body, sound)`。それ以外は None。"""
    if event == "notification":
        label = NOTIFICATION_LABELS.get(_text(payload.get("notification_type")))
        if label is None:
            return None
        return label[0], _text(payload.get("message")) or label[1], SOUND_ATTENTION
    if event == "agentStop" and not is_subagent(payload):
        body = last_response(_text(payload.get("transcriptPath")))
        return "✅ 完了", body or "応答が完了しました", SOUND_DONE
    return None


def _should_remove(payload: dict, event: str, notification_id_: str) -> bool:
    if event == "sessionEnd":
        return not is_subagent(payload)
    if event == "userPromptSubmitted" and is_subagent(payload):
        return False
    if event in ("userPromptSubmitted", "postToolUse"):
        return _mark_exists(notification_id_)
    return False


def handle(payload: dict, event: str | None = None) -> dict:
    """1 イベントを処理し、結果を返す（テスト用）。"""
    if event is None:
        event = copilot_event(payload)
    notification_id_ = notification_id(payload)
    if not notification_id_:
        return {"action": "none"}
    helper_app = mac_helper_app(MAC_HELPER_NAME)

    if _should_remove(payload, event, notification_id_):
        result = notify_remove(notification_id_, helper_app=helper_app, timeout=HOOK_CALL_TIMEOUT)
        _mark_clear(notification_id_)
        return {"action": "remove", "result": result}

    built = build_notification(payload, event)
    if built is None:
        return {"action": "none"}
    label, body, sound = built
    cwd = _text(payload.get("cwd")) or os.getcwd()
    result = notify_post(
        format_title(label, cwd),
        shorten_home(cwd),
        body,
        sound=sound,
        notification_id=notification_id_,
        helper_app=helper_app,
        timeout=HOOK_CALL_TIMEOUT,
    )
    if isinstance(result, dict) and result.get("ok") is True:
        _mark_set(notification_id_)
    return {"action": "post", "result": result}


def main():
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        if isinstance(payload, dict):
            handle(payload)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        main()
    sys.exit(0)
