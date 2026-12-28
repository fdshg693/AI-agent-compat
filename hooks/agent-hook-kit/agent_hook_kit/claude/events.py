"""Events only Claude Code has."""

from __future__ import annotations

import dataclasses
import typing

from ..events import AgentEvent
from ..payload import _ahk_text
from ..responses import AddContext


@dataclasses.dataclass(frozen=True)
class ClaudeCwdChanged(AgentEvent):
    only_agent = "claude"
    names = ("CwdChanged",)

    new_cwd: str | None

    @classmethod
    def _ahk_fields(cls, name: str, raw: typing.Mapping[str, typing.Any]) -> dict[str, typing.Any]:
        return {"new_cwd": _ahk_text(raw, "new_cwd") or None}


@dataclasses.dataclass(frozen=True)
class ClaudePromptExpansion(AgentEvent):
    """A slash command or an MCP prompt is about to be expanded."""

    only_agent = "claude"
    names = ("UserPromptExpansion",)
    responses = (AddContext,)

    # "slash_command" or "mcp_prompt"
    expansion_type: str | None
    command_name: str | None
    command_args: str

    @classmethod
    def _ahk_fields(cls, name: str, raw: typing.Mapping[str, typing.Any]) -> dict[str, typing.Any]:
        return {
            "expansion_type": _ahk_text(raw, "expansion_type"),
            "command_name": _ahk_text(raw, "command_name"),
            "command_args": _ahk_text(raw, "command_args") or "",
        }


@dataclasses.dataclass(frozen=True)
class ClaudeNotification(AgentEvent):
    only_agent = "claude"
    names = ("Notification",)

    notification_type: str | None
    title: str | None
    message: str | None

    @classmethod
    def _ahk_fields(cls, name: str, raw: typing.Mapping[str, typing.Any]) -> dict[str, typing.Any]:
        return {key: _ahk_text(raw, key) for key in ("notification_type", "title", "message")}
