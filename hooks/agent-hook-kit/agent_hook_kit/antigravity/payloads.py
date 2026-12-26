"""Raw Antigravity hook payloads. Every key is optional: check before relying on one."""

from __future__ import annotations

import typing

from ..events import (
    AfterTool,
    BeforeTool,
    Event,
    Stop,
)


class AntigravityPayload(typing.TypedDict, total=False):
    hookEventName: str
    conversationId: str
    rootConversationId: str
    cwd: str
    workspacePaths: list[str]
    transcriptPath: str
    artifactDirectoryPath: str
    modelName: str
    lastUserInput: str


class AntigravityToolCall(typing.TypedDict, total=False):
    name: str
    args: dict[str, typing.Any]
    id: str


class AntigravityPreToolUse(AntigravityPayload, total=False):
    toolCall: AntigravityToolCall
    stepIdx: int


class AntigravityPostToolUse(AntigravityPreToolUse, total=False):
    result: str
    error: str


class AntigravityStop(AntigravityPayload, total=False):
    terminationReason: str
    continuationActive: bool
    executionNum: int
    fullyIdle: bool
    error: str


@typing.overload
def antigravity_payload(event: BeforeTool) -> AntigravityPreToolUse | None: ...
@typing.overload
def antigravity_payload(event: AfterTool) -> AntigravityPostToolUse | None: ...
@typing.overload
def antigravity_payload(event: Stop) -> AntigravityStop | None: ...
@typing.overload
def antigravity_payload(event: Event) -> AntigravityPayload | None: ...
def antigravity_payload(event: Event) -> object:
    """The typed raw payload, or None when the event came from another agent."""
    return event.raw if event.agent == "antigravity" else None
