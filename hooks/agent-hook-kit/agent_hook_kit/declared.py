"""What handlers declare in their return annotations. For the build and the test helpers.

Not part of a built hook: the build reads the annotations once and writes the result into it.
"""

from __future__ import annotations

import types
import typing

from .agent import Agent
from .events import AgentEvent, BeforeTool, Stop
from .hook import Hook, _ahk_Handler
from .kilo.session import KiloNeed, _ahk_kilo_declared
from .responses import AddContext, Ask, Deny


def handler_name(handler: _ahk_Handler) -> str:
    return getattr(handler.function, "__name__", repr(handler.function))


def declared_responses(handler: _ahk_Handler) -> list[type]:
    """The responses in the return annotation. Raises ValueError when it cannot be read."""
    name = handler_name(handler)
    try:
        hints = typing.get_type_hints(handler.function)
    except Exception as exc:
        raise ValueError(f"{name}: cannot read its annotations: {exc}") from exc
    if "return" not in hints:
        raise ValueError(f"{name}: annotate what it returns, for example -> Deny | None")
    hint = hints["return"]
    return list(dict.fromkeys(_members(hint)))


def _members(hint: typing.Any) -> typing.Iterator[type]:
    """The classes in ``A | tuple[B | C, ...] | None``, without ``None``."""
    if typing.get_origin(hint) in (typing.Union, types.UnionType, tuple):
        for item in typing.get_args(hint):
            yield from _members(item)
    elif hint is not type(None) and hint is not Ellipsis:
        yield hint


def adds_context_before_tool(handler: _ahk_Handler) -> bool:
    return handler.event_type is BeforeTool and AddContext in declared_responses(handler)


def late_handlers(hook: Hook, agent: Agent) -> frozenset[int]:
    """Positions of the BeforeTool handlers that run at ``agent.late_events``.

    These are the ones that can neither deny nor ask. Besides carrying their context, this
    keeps them away from Copilot's preToolUse, where a hook that crashes blocks the tool.
    """
    if not agent.late_events:
        return frozenset()
    late = set()
    for index, handler in enumerate(hook.handlers):
        if handler.event_type is not BeforeTool or not handler.is_for(agent.name):
            continue
        responses = declared_responses(handler)
        if Deny in responses or Ask in responses:
            if AddContext in responses:
                raise ValueError(
                    f"{handler_name(handler)} cannot both stop a tool and add context on "
                    f"{agent.name}, which takes context only after the tool. "
                    "Split it into two functions"
                )
        elif AddContext in responses or hook.on_error != "deny":
            late.add(index)
    return frozenset(late)


def event_names(handler: _ahk_Handler, late: bool, agent: Agent) -> tuple[str, ...]:
    """The agent's events that call the handler."""
    if handler.native_name is not None:
        return (handler.native_name,)
    if issubclass(handler.event_type, AgentEvent):
        return handler.event_type.names
    return agent.late_events if late else agent.events[handler.event_type]


def handlers_by_event(hook: Hook, agent: Agent) -> dict[str, list[_ahk_Handler]]:
    late = late_handlers(hook, agent)
    found: dict[str, list[_ahk_Handler]] = {}
    for index, handler in enumerate(hook.handlers):
        if handler.is_for(agent.name):
            for name in event_names(handler, index in late, agent):
                found.setdefault(name, []).append(handler)
    return found


def kilo_needs_by_event(hook: Hook, agent: Agent) -> dict[str, list[KiloNeed]]:
    """Event -> what the bridge has to ask Kilo for before it calls the hook."""
    return {
        name: sorted(
            {
                need
                for handler in handlers
                for need in _ahk_kilo_declared(handler.function)
                # One function may take several events; only Stop has a last message.
                if need != "last_message" or name in agent.events[Stop]
            }
        )
        for name, handlers in handlers_by_event(hook, agent).items()
    }
