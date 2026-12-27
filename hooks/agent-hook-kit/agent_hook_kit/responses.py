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


@dataclasses.dataclass(frozen=True)
class TellUser:
    """Text shown to the user. The model does not see it."""

    text: str


class AgentResponse:
    """Base of the responses only one agent takes. They are in the agent's own package."""


class BeforeToolOnly(AgentResponse):
    """Base of those a ``before_tool`` function returns."""


class AfterToolOnly(AgentResponse):
    """Base of those an ``after_tool`` function returns."""


SessionStartResponse = typing.Union[AddContext, TellUser]
PromptSubmitResponse = typing.Union[Deny, AddContext, TellUser]
BeforeToolResponse = typing.Union[Deny, Ask, AddContext, TellUser, BeforeToolOnly]
AfterToolResponse = typing.Union[AddContext, TellUser, AfterToolOnly]
StopResponse = typing.Union[Continue, TellUser]
SubagentStartResponse = typing.Union[AddContext, TellUser]
SubagentStopResponse = typing.Union[Continue, TellUser]
