"""Raw Kilo Code hook payloads. Every key is optional: check before relying on one.

``bridge.ts`` of this kit writes them; they are not Kilo's own format.
"""

from __future__ import annotations

import typing

from ..events import (
    AfterTool,
    BeforeTool,
    Event,
    PromptSubmit,
    SessionStart,
)


class KiloPayload(typing.TypedDict, total=False):
    """``properties`` comes with the events of Kilo's bus, such as ``permission.asked``."""

    hook_event_name: str
    session_id: str
    cwd: str
    parent_id: str | None
    headless: bool
    pid: int
    # Only when a function declares them with ``kilo_needs``.
    root_session: dict[str, str] | None
    last_message: str | None
    properties: dict[str, typing.Any]


class KiloMessage(KiloPayload, total=False):
    prompt: str


class KiloToolBefore(KiloPayload, total=False):
    tool_name: str
    tool_input: dict[str, typing.Any]
    tool_use_id: str


class KiloToolAfter(KiloToolBefore, total=False):
    """Text, or the ``content`` list of an MCP tool."""

    tool_response: object


@typing.overload
def kilo_payload(event: SessionStart) -> KiloMessage | None: ...
@typing.overload
def kilo_payload(event: PromptSubmit) -> KiloMessage | None: ...
@typing.overload
def kilo_payload(event: BeforeTool) -> KiloToolBefore | None: ...
@typing.overload
def kilo_payload(event: AfterTool) -> KiloToolAfter | None: ...
@typing.overload
def kilo_payload(event: Event) -> KiloPayload | None: ...
def kilo_payload(event: Event) -> object:
    """The typed raw payload, or None when the event came from another agent."""
    return event.raw if event.agent == "kilo" else None
