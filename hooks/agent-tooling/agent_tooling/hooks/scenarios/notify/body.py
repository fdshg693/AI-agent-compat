"""Post one notification per session when the agent needs the user, and remove it afterwards.

The notification's ID is the session at the top, so a session keeps only its latest one, and
what a subagent asks shows up as its parent's. What shows a notification on this machine is
``agent_tooling.notify``: Notification Center on macOS (removing needs the helper .app of
``just notify-helper-mac``) and toasts on WSL. Elsewhere nothing happens.

``stop_alert`` also announces the end of a turn; install only one of the two.

環境変数（Claude Code だけ、省略可）:
- `HOOK_LOG`  通知の結果を、配置先の `logs/notify/` に書き出すか（true/false 等。既定は書かない）。
              配置先の `.env` にも書ける。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from agent_hook_kit import (
    AfterTool,
    BeforeTool,
    Event,
    Hook,
    PermissionRequest,
    PromptSubmit,
    Question,
    SessionEnd,
    Stop,
)
from agent_hook_kit.antigravity import (
    AntigravityModelCall,
    AntigravityStopped,
    antigravity_asks_review,
)
from agent_hook_kit.claude import ClaudeNotification
from agent_hook_kit.codex import CodexInterrupt
from agent_hook_kit.kilo import KiloAnswered, KiloSessionDeleted, kilo_needs, kilo_root_session

from agent_tooling.hooks.common.hook_log import is_log_enabled, write_log
from agent_tooling.notify import (
    format_title,
    mac_helper_app,
    notify_post,
    notify_remove,
    shorten_home,
)

from .marks import clear_mark, has_mark, mark_path, set_mark

# Seconds for each helper process where the agent waits for the hook.
SHORT_TIMEOUT = 2.0
SOUND_ATTENTION = "Glass"
SOUND_DONE = "Hero"
DONE = "応答が完了しました"
# A plan of this conversation waits for the user's review.
REVIEW = ".review"
LIMIT_REASONS = ("MAX_INVOCATIONS", "MAX_FORCED_INVOCATIONS", "MAX_TOKEN_BUDGET_EXCEEDED")
# Claude Code also sends a PermissionRequest for these. Two posts with one ID at the same time
# cancel each other on macOS.
ANNOUNCED_BEFORE_TOOL = ("AskUserQuestion", "ExitPlanMode")


@dataclass(frozen=True)
class NotifySettings:
    # The name of the macOS helper .app.
    helper: str
    # None: the default of agent_tooling.notify, for hooks nobody waits for.
    timeout: float | None = None
    # Remember what was posted, because the agent runs the hook for every tool or model call.
    marks: bool = False
    # Turns of a subagent: "own" have the parent's ID and count as the parent's; "skipped" are
    # not the user's; "silent" also leaves out what the subagent asks.
    subagents: Literal["own", "skipped", "silent"] = "own"
    # Between a tool and what it wants to act on.
    separator: str = ": "
    # A reply with this text is a plan to confirm.
    plan_marker: str | None = None
    log: bool = False


SETTINGS = {
    "claude": NotifySettings("ClaudeNotify", log=True),
    "codex": NotifySettings("CodexNotify", plan_marker="<proposed_plan>"),
    "antigravity": NotifySettings(
        "AntigravityNotify", timeout=SHORT_TIMEOUT, marks=True, subagents="silent"
    ),
    "copilot": NotifySettings(
        "CopilotNotify", timeout=SHORT_TIMEOUT, marks=True, subagents="skipped"
    ),
    "kilo": NotifySettings("KiloNotify", subagents="skipped", separator=" "),
}

hook = Hook("notify")


# --- What to show ---


@hook.question()
@kilo_needs("root_session")
def question(event: Question) -> None:
    _post(event, "❓ 質問", event.text or "回答が必要です")


@hook.permission_request(agents=("claude", "codex", "copilot", "kilo"))
@kilo_needs("root_session")
def permission(event: PermissionRequest) -> None:
    if event.agent == "claude" and event.tool_name in ANNOUNCED_BEFORE_TOOL:
        return
    wanted = [text for text in (event.tool_name, event.target) if text]
    body = event.message or SETTINGS[event.agent].separator.join(wanted)
    _post(event, "🔐 許可待ち", body or "許可が必要です")


@hook.before_tool(agents=("claude",))
def claude_plan(event: BeforeTool) -> None:
    if event.tool_name == "ExitPlanMode":
        _post(event, "📋 プラン承認待ち", "プランを確認してください")


@hook.on(ClaudeNotification)
def claude_dialog(event: ClaudeNotification) -> None:
    _post(event, f"🔔 {event.title or '入力待ち'}", event.message or "")


@hook.stop(agents=("claude", "codex", "copilot", "kilo"))
@kilo_needs("root_session", "last_message")
def done(event: Stop) -> None:
    if _is_subagents_turn(event):
        return
    reply = event.last_message or ""
    marker = SETTINGS[event.agent].plan_marker
    if marker and marker in reply:
        _post(event, "📋 プラン確認待ち", "プランを確認してください")
    else:
        _post(event, "✅ 完了", reply if reply.strip() else DONE, SOUND_DONE)


@hook.before_tool(tools=("write",), agents=("antigravity",))
def antigravity_plan(event: BeforeTool) -> None:
    # The conversation goes on until its Stop, which is when the user can review.
    if antigravity_asks_review(event) and not _is_subagents_turn(event):
        set_mark(_mark(event, REVIEW))


@hook.on(AntigravityStopped)
def antigravity_stopped(event: AntigravityStopped) -> None:
    if _is_subagents_turn(event):
        return
    if event.reason == "USER_CANCELED":
        clear_mark(_mark(event, REVIEW))
        _remove(event)
    elif event.fully_idle:
        review = clear_mark(_mark(event, REVIEW))
        if event.reason == "NO_TOOL_CALL" and review:
            _post(event, "📋 プラン確認待ち", event.last_message or DONE)
        elif event.reason == "NO_TOOL_CALL":
            _post(event, "✅ 完了", event.last_message or DONE, SOUND_DONE)
        elif event.reason == "ERROR":
            _post(event, "⚠️ エラー", event.error or "エラーで停止しました")
        elif event.reason in LIMIT_REASONS:
            _post(event, "⚠️ 上限で停止", event.reason)


# --- When the user has responded ---


@hook.on(KiloAnswered)
@hook.after_tool(agents=("claude", "codex"))
@kilo_needs("root_session")
def answered(event: AfterTool | KiloAnswered) -> None:
    _remove(event)


@hook.after_tool(agents=("antigravity",))
def antigravity_answered(event: AfterTool) -> None:
    if event.tool_name == "ask_question":
        _remove(event)


@hook.on(AntigravityModelCall)
@hook.after_tool(agents=("copilot",))
def went_on(event: AfterTool | AntigravityModelCall) -> None:
    _remove_posted(event)


@hook.prompt_submit(agents=("claude", "codex", "copilot", "kilo"))
@kilo_needs("root_session")
def prompted(event: PromptSubmit) -> None:
    if not _is_subagents_turn(event):
        _remove_posted(event)


@hook.on(CodexInterrupt, KiloSessionDeleted)
@hook.session_end(agents=("claude", "codex", "copilot"))
@kilo_needs("root_session")
def ended(event: Event) -> None:
    if not _is_subagents_turn(event):
        # The agent waits for these for a few seconds at most.
        _remove(event, None if event.agent == "kilo" else SHORT_TIMEOUT)


# --- Posting and removing ---


def _is_subagents_turn(event: Event) -> bool:
    return event.subagent == "yes" and SETTINGS[event.agent].subagents != "own"


def _target(event: Event) -> tuple[str, str] | None:
    """The notification's ID and the folder to show. None: this is not for the user."""
    if event.subagent == "yes" and SETTINGS[event.agent].subagents == "silent":
        return None
    if event.agent == "kilo":
        root = kilo_root_session(event)
        return (root.id, root.cwd) if root else None
    session_id = event.parent_session_id or event.session_id
    return (session_id, event.cwd) if session_id else None


def _mark(event: Event, suffix: str = "") -> Path | None:
    target = _target(event)
    return mark_path(event.agent, target[0], suffix) if target else None


def _post(event: Event, label: str, body: str, sound: str = SOUND_ATTENTION) -> None:
    target = _target(event)
    if target is None:
        return
    settings = SETTINGS[event.agent]
    session_id, cwd = target
    result = notify_post(
        format_title(label, cwd),
        shorten_home(cwd),
        body,
        sound=sound,
        notification_id=session_id,
        helper_app=mac_helper_app(settings.helper),
        timeout=settings.timeout,
    )
    if settings.marks and result.get("ok") is True:
        set_mark(_mark(event))
    _log(event, "post", result)


def _remove(event: Event, timeout: float | None = None) -> None:
    target = _target(event)
    if target is None:
        return
    settings = SETTINGS[event.agent]
    result = notify_remove(
        target[0],
        helper_app=mac_helper_app(settings.helper),
        timeout=timeout or settings.timeout,
    )
    if settings.marks:
        clear_mark(_mark(event))
    _log(event, "remove", result)


def _remove_posted(event: Event) -> None:
    """Remove it, but start no process when it is known that there is none."""
    if not SETTINGS[event.agent].marks or has_mark(_mark(event)):
        _remove(event)


def _log(event: Event, action: str, result: dict) -> None:
    if SETTINGS[event.agent].log and is_log_enabled(False):
        record = {"event": type(event).__name__, "action": action, "result": result}
        write_log(hook.id, record)
