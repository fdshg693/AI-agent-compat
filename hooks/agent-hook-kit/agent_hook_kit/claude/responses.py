"""Responses only Claude Code takes."""

from __future__ import annotations

import dataclasses
import typing

from ..responses import AfterToolOnly, BeforeToolOnly


@dataclasses.dataclass(frozen=True)
class ClaudeAllowWithInput(BeforeToolOnly):
    """Run the tool with these arguments instead, **without asking the user**.

    Claude Code takes changed arguments only together with an approval. ``Ask`` next to it
    keeps the confirmation. ``tool_input`` replaces all arguments, not just the changed ones.
    """

    tool_input: typing.Mapping[str, typing.Any]


@dataclasses.dataclass(frozen=True)
class ClaudeReplaceResult(AfterToolOnly):
    """The model sees this instead of the tool's result. It must have the tool's own shape."""

    result: object


@dataclasses.dataclass(frozen=True)
class ClaudeFeedback(AfterToolOnly):
    """Text the model has to deal with next. The tool has run; nothing is undone."""

    reason: str
