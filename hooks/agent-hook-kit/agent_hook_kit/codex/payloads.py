"""Raw Codex hook payloads. Every key is optional: check before relying on one."""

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


class CodexPayload(typing.TypedDict, total=False):
    session_id: str
    turn_id: str
    transcript_path: str | None
    cwd: str
    model: str
    permission_mode: str
    hook_event_name: str
    agent_id: str
    agent_type: str


class CodexSessionStart(CodexPayload, total=False):
    source: str


class CodexSessionEnd(CodexPayload, total=False):
    reason: str


class CodexUserPromptSubmit(CodexPayload, total=False):
    prompt: str


class CodexPreToolUse(CodexPayload, total=False):
    tool_name: str
    tool_input: dict[str, typing.Any]
    tool_use_id: str


class CodexPostToolUse(CodexPreToolUse, total=False):
    """``tool_response`` is a string for Bash and apply_patch, an object for MCP tools."""

    tool_response: object


class CodexStop(CodexPayload, total=False):
    stop_hook_active: bool
    last_assistant_message: str | None


class CodexSubagentStop(CodexStop, total=False):
    agent_transcript_path: str


class CodexPostCompact(CodexPayload, total=False):
    trigger: str


@typing.overload
def codex_payload(event: SessionStart) -> CodexSessionStart | None: ...
@typing.overload
def codex_payload(event: SessionEnd) -> CodexSessionEnd | None: ...
@typing.overload
def codex_payload(event: PromptSubmit) -> CodexUserPromptSubmit | None: ...
@typing.overload
def codex_payload(event: BeforeTool) -> CodexPreToolUse | None: ...
@typing.overload
def codex_payload(event: AfterTool) -> CodexPostToolUse | None: ...
@typing.overload
def codex_payload(event: Stop) -> CodexStop | None: ...
@typing.overload
def codex_payload(event: SubagentStart) -> CodexPayload | None: ...
@typing.overload
def codex_payload(event: SubagentStop) -> CodexSubagentStop | None: ...
@typing.overload
def codex_payload(event: Compacted) -> CodexPostCompact | None: ...
@typing.overload
def codex_payload(event: Event) -> CodexPayload | None: ...
def codex_payload(event: Event) -> object:
    """The typed raw payload, or None when the event came from another agent."""
    return event.raw if event.agent == "codex" else None
