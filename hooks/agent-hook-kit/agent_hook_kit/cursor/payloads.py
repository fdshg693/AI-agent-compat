"""Raw Cursor hook payloads. Every key is optional: check before relying on one."""

from __future__ import annotations

import typing

from ..events import (
    AfterTool,
    BeforeTool,
    Event,
    PromptSubmit,
    SessionEnd,
    SessionStart,
    Stop,
    SubagentStart,
    SubagentStop,
)


class CursorPayload(typing.TypedDict, total=False):
    conversation_id: str
    generation_id: str
    model: str
    hook_event_name: str
    cursor_version: str
    workspace_roots: list[str]
    user_email: str | None
    transcript_path: str | None


class CursorSession(CursorPayload, total=False):
    """``reason`` comes with sessionEnd."""

    session_id: str
    reason: str


class CursorPrompt(CursorPayload, total=False):
    prompt: str


class CursorPreToolUse(CursorPayload, total=False):
    tool_name: str
    tool_input: dict[str, typing.Any]
    tool_use_id: str
    cwd: str
    agent_message: str


class CursorPostToolUse(CursorPreToolUse, total=False):
    """``tool_output`` is JSON text. The last three come with postToolUseFailure."""

    tool_output: str
    duration: float
    error_message: str
    failure_type: str
    is_interrupt: bool


class CursorStop(CursorPayload, total=False):
    status: str
    loop_count: int


class CursorSubagentStart(CursorPayload, total=False):
    subagent_id: str
    subagent_type: str
    parent_conversation_id: str


class CursorSubagentStop(CursorStop, total=False):
    subagent_type: str
    summary: str


@typing.overload
def cursor_payload(event: SessionStart) -> CursorSession | None: ...
@typing.overload
def cursor_payload(event: SessionEnd) -> CursorSession | None: ...
@typing.overload
def cursor_payload(event: PromptSubmit) -> CursorPrompt | None: ...
@typing.overload
def cursor_payload(event: BeforeTool) -> CursorPreToolUse | None: ...
@typing.overload
def cursor_payload(event: AfterTool) -> CursorPostToolUse | None: ...
@typing.overload
def cursor_payload(event: Stop) -> CursorStop | None: ...
@typing.overload
def cursor_payload(event: SubagentStart) -> CursorSubagentStart | None: ...
@typing.overload
def cursor_payload(event: SubagentStop) -> CursorSubagentStop | None: ...
@typing.overload
def cursor_payload(event: Event) -> CursorPayload | None: ...
def cursor_payload(event: Event) -> object:
    """The typed raw payload, or None when the event came from another agent."""
    return event.raw if event.agent == "cursor" else None
