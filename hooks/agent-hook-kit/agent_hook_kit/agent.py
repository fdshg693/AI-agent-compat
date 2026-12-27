"""``Agent``: everything the runner needs to know about one coding agent, as data.

The support tables here are the only copy. The runner, the build check and the README
table all read them.
"""

from __future__ import annotations

import dataclasses
import typing

from .events import AgentEvent, BeforeTool, Event, NativeEvent, ToolKind
from .responses import AgentResponse


@dataclasses.dataclass(frozen=True)
class _ahk_Decision:
    """The responses of all handlers for one event, merged."""

    deny: str | None = None
    ask: str | None = None
    contexts: tuple[str, ...] = ()
    keep_going: str | None = None
    # Shown to the user.
    notices: tuple[str, ...] = ()
    # Responses only this agent takes. Its ``render`` knows them.
    own: tuple[AgentResponse, ...] = ()

    @property
    def empty(self) -> bool:
        return self == _ahk_Decision()


@dataclasses.dataclass(frozen=True)
class _ahk_Parsed:
    native: NativeEvent
    # None: the agent's event has no common counterpart.
    event: Event | None
    # What a handler would need but the payload lacks. Non-empty means "cannot judge".
    problems: tuple[str, ...] = ()
    # On one of ``Agent.late_events``: the call that has just run, for the late handlers.
    late: BeforeTool | None = None
    # A second common event the same payload stands for, such as a question asked by a tool.
    also: Event | None = None


@dataclasses.dataclass(frozen=True)
class Agent:
    name: str
    # Common event -> the agent's event names, the usual one first.
    events: typing.Mapping[typing.Type[Event], tuple[str, ...]]
    # Common event -> the response classes that take effect.
    responses: typing.Mapping[typing.Type[Event], tuple[type, ...]]
    # (event, response) that must not be sent -> why, and what to do instead.
    unsupported: typing.Mapping[tuple[typing.Type[Event], type], str]
    # Tool kind -> tool names. "other" is absent; an empty tuple means no such tool.
    tool_names: typing.Mapping[ToolKind, tuple[str, ...]]
    # Event name -> (allowed top-level keys, allowed hookSpecificOutput keys), for agents that
    # reject a whole output over one unknown key. An event that is not listed is not checked.
    output_keys: typing.Mapping[str, tuple[frozenset[str], frozenset[str]]]
    parse: typing.Callable[[typing.Mapping[str, typing.Any]], _ahk_Parsed]
    # (the agent's event name, decision) -> output JSON
    render: typing.Callable[[str, _ahk_Decision], dict[str, typing.Any]]
    # Tools of ``tool_names`` that search. Their path is what they cover, often a folder.
    searches: tuple[str, ...] = ()
    # Common event -> the agent's own response classes that take effect.
    own_responses: typing.Mapping[typing.Type[Event], tuple[type, ...]] = dataclasses.field(
        default_factory=dict
    )
    # Common event -> what the matcher of its registration names, when only some calls of the
    # agent's event stand for it.
    matchers: typing.Mapping[typing.Type[Event], tuple[str, ...]] = dataclasses.field(
        default_factory=dict
    )
    # Where BeforeTool handlers that only add context run, on an agent that takes no context
    # before a tool. They miss calls that were denied or failed.
    late_events: tuple[str, ...] = ()
    # Events that must also be registered for a BeforeTool handler's context to arrive, and
    # the function that keeps the context until then: (hook id, parsed, decision) -> decision.
    relay_events: tuple[str, ...] = ()
    relay: typing.Callable[[str, _ahk_Parsed, _ahk_Decision], _ahk_Decision] | None = None
    # Event name -> output that says "no opinion", for agents that want one JSON every time.
    # "" is for input whose event cannot be read.
    silence: typing.Mapping[str, dict[str, typing.Any]] = dataclasses.field(default_factory=dict)
    # False: the agent takes nothing back from a native handler.
    native_output: bool = True

    def takes(self, event: typing.Type[Event]) -> tuple[type, ...]:
        """Every response class that takes effect for the event."""
        if issubclass(event, AgentEvent):
            return event.responses if event.only_agent == self.name else ()
        return (*self.responses.get(event, ()), *self.own_responses.get(event, ()))

    def refusal(self, event: typing.Type[Event], response: type) -> str:
        """Why the response cannot be sent, and what to do instead."""
        if issubclass(response, AgentResponse):
            return "another agent's response. Limit the function with agents=(...)"
        return self.unsupported.get((event, response), "this event does not take that response")
