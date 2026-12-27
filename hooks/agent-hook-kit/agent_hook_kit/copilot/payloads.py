"""Raw GitHub Copilot hook payloads. Every key is optional: check before relying on one."""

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


class CopilotPayload(typing.TypedDict, total=False):
    sessionId: str
    timestamp: int
    cwd: str
    agentId: str
    agentType: str
    parentAgentId: str


class CopilotSessionStart(CopilotPayload, total=False):
    source: str
    initialPrompt: str


class CopilotSessionEnd(CopilotPayload, total=False):
    reason: str


class CopilotPrompt(CopilotPayload, total=False):
    prompt: str


class CopilotPreToolUse(CopilotPayload, total=False):
    """``toolArgs`` is an object, or JSON text in older versions."""

    toolName: str
    toolArgs: object


class CopilotPostToolUse(CopilotPreToolUse, total=False):
    """``error`` comes with postToolUseFailure, ``toolResult`` with postToolUse."""

    toolResult: dict[str, typing.Any]
    error: str


class CopilotStop(CopilotPayload, total=False):
    transcriptPath: str
    stopReason: str
    stop_hook_active: bool


class CopilotSubagentStart(CopilotPayload, total=False):
    transcriptPath: str
    agentName: str


class CopilotSubagentStop(CopilotStop, total=False):
    agentName: str
    response: str


@typing.overload
def copilot_payload(event: SessionStart) -> CopilotSessionStart | None: ...
@typing.overload
def copilot_payload(event: SessionEnd) -> CopilotSessionEnd | None: ...
@typing.overload
def copilot_payload(event: PromptSubmit) -> CopilotPrompt | None: ...
@typing.overload
def copilot_payload(event: BeforeTool) -> CopilotPreToolUse | None: ...
@typing.overload
def copilot_payload(event: AfterTool) -> CopilotPostToolUse | None: ...
@typing.overload
def copilot_payload(event: Stop) -> CopilotStop | None: ...
@typing.overload
def copilot_payload(event: SubagentStart) -> CopilotSubagentStart | None: ...
@typing.overload
def copilot_payload(event: SubagentStop) -> CopilotSubagentStop | None: ...
@typing.overload
def copilot_payload(event: Event) -> CopilotPayload | None: ...
def copilot_payload(event: Event) -> object:
    """The typed raw payload, or None when the event came from another agent."""
    return event.raw if event.agent == "copilot" else None
