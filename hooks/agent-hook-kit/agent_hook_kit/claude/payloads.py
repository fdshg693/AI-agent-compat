"""Raw Claude Code hook payloads. Every key is optional: check before relying on one."""

from __future__ import annotations

import typing

from ..events import (
    AfterTool,
    BeforeTool,
    Compacted,
    Event,
    PromptSubmit,
    SessionEnd,
    SessionStart,
    Stop,
    SubagentStart,
    SubagentStop,
)


class ClaudePayload(typing.TypedDict, total=False):
    session_id: str
    prompt_id: str
    transcript_path: str
    cwd: str
    permission_mode: str
    hook_event_name: str
    agent_id: str
    agent_type: str


class ClaudeSessionStart(ClaudePayload, total=False):
    source: str
    model: str


class ClaudeSessionEnd(ClaudePayload, total=False):
    reason: str


class ClaudeUserPromptSubmit(ClaudePayload, total=False):
    prompt: str


class ClaudePreToolUse(ClaudePayload, total=False):
    tool_name: str
    tool_input: dict[str, typing.Any]
    tool_use_id: str


class ClaudePostToolUse(ClaudePreToolUse, total=False):
    """``tool_response`` comes with PostToolUse; the last two with PostToolUseFailure."""

    tool_response: object
    error: str
    is_interrupt: bool


class ClaudeStop(ClaudePayload, total=False):
    stop_hook_active: bool
    last_assistant_message: str


class ClaudeSubagentStop(ClaudeStop, total=False):
    agent_transcript_path: str


@typing.overload
def claude_payload(event: SessionStart) -> ClaudeSessionStart | None: ...
@typing.overload
def claude_payload(event: SessionEnd) -> ClaudeSessionEnd | None: ...
@typing.overload
def claude_payload(event: PromptSubmit) -> ClaudeUserPromptSubmit | None: ...
@typing.overload
def claude_payload(event: BeforeTool) -> ClaudePreToolUse | None: ...
@typing.overload
def claude_payload(event: AfterTool) -> ClaudePostToolUse | None: ...
@typing.overload
def claude_payload(event: Stop) -> ClaudeStop | None: ...
@typing.overload
def claude_payload(event: SubagentStart) -> ClaudePayload | None: ...
@typing.overload
def claude_payload(event: SubagentStop) -> ClaudeSubagentStop | None: ...
@typing.overload
def claude_payload(event: Compacted) -> ClaudeSessionStart | None: ...
@typing.overload
def claude_payload(event: Event) -> ClaudePayload | None: ...
def claude_payload(event: Event) -> object:
    """The typed raw payload, or None when the event came from another agent."""
    return event.raw if event.agent == "claude" else None
