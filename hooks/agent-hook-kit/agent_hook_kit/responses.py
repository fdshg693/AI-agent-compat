"""Common responses. Returning ``None`` means "no opinion", which is not an approval."""

from __future__ import annotations

import dataclasses
import typing


@dataclasses.dataclass(frozen=True)
class AddContext:
    """Text for the model. When it arrives differs per agent (README, support table)."""

    text: str


@dataclasses.dataclass(frozen=True)
class Deny:
    reason: str


@dataclasses.dataclass(frozen=True)
class Ask:
    """Ask the user to confirm the tool call."""

    reason: str


@dataclasses.dataclass(frozen=True)
class Continue:
    """Keep the agent working instead of stopping; ``reason`` tells it what is left."""

    reason: str


@dataclasses.dataclass(frozen=True)
class NativeOutput:
    """Raw output JSON for one agent. Only native handlers may return it."""

    data: typing.Mapping[str, typing.Any]


BeforeToolResponse = typing.Union[Deny, Ask, AddContext]
PromptSubmitResponse = typing.Union[Deny, AddContext]
