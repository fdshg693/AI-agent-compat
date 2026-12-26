"""``Hook``: collects one function per event. Imports nothing about any agent."""

from __future__ import annotations

import dataclasses
import typing

from .events import (
    AfterTool,
    BeforeTool,
    Event,
    NativeEvent,
    PromptSubmit,
    SessionEnd,
    SessionStart,
    Stop,
    ToolKind,
)
from .responses import AddContext, BeforeToolResponse, Continue, NativeOutput, PromptSubmitResponse

OnError = typing.Literal["pass", "deny"]

# One type variable per event: a function with the wrong event or response is a type error.
_ahk_FSessionStart = typing.TypeVar(
    "_ahk_FSessionStart", bound=typing.Callable[[SessionStart], typing.Optional[AddContext]]
)
_ahk_FSessionEnd = typing.TypeVar("_ahk_FSessionEnd", bound=typing.Callable[[SessionEnd], None])
_ahk_FPromptSubmit = typing.TypeVar(
    "_ahk_FPromptSubmit",
    bound=typing.Callable[[PromptSubmit], typing.Optional[PromptSubmitResponse]],
)
_ahk_FBeforeTool = typing.TypeVar(
    "_ahk_FBeforeTool", bound=typing.Callable[[BeforeTool], typing.Optional[BeforeToolResponse]]
)
_ahk_FAfterTool = typing.TypeVar(
    "_ahk_FAfterTool", bound=typing.Callable[[AfterTool], typing.Optional[AddContext]]
)
_ahk_FStop = typing.TypeVar("_ahk_FStop", bound=typing.Callable[[Stop], typing.Optional[Continue]])
_ahk_FNative = typing.TypeVar(
    "_ahk_FNative", bound=typing.Callable[[NativeEvent], typing.Optional[NativeOutput]]
)

_ahk_TOOL_KINDS = ("read", "write", "shell", "other")


@dataclasses.dataclass(frozen=True)
class _ahk_Handler:
    event_type: typing.Type[Event]
    function: typing.Callable[[typing.Any], object]
    # None: every tool. Only set for the tool events.
    tools: tuple[ToolKind, ...] | None = None
    # Only set for native handlers.
    agent: str | None = None
    native_name: str | None = None


class Hook:
    """One hook. ``on_error="deny"`` blocks the operation when the hook itself fails.

    It covers exceptions and unreadable input, on events that can be denied. It cannot
    cover a timeout, or a failure before Python starts.
    """

    def __init__(self, id: str, *, on_error: OnError = "pass") -> None:
        if not id:
            raise ValueError("hook id must not be empty")
        if on_error not in ("pass", "deny"):
            raise ValueError(f"on_error must be 'pass' or 'deny', not {on_error!r}")
        self.id = id
        self.on_error: OnError = on_error
        self._handlers: list[_ahk_Handler] = []

    @property
    def handlers(self) -> tuple[_ahk_Handler, ...]:
        return tuple(self._handlers)

    def session_start(self) -> typing.Callable[[_ahk_FSessionStart], _ahk_FSessionStart]:
        def register(function: _ahk_FSessionStart) -> _ahk_FSessionStart:
            self._handlers.append(_ahk_Handler(SessionStart, function))
            return function

        return register

    def session_end(self) -> typing.Callable[[_ahk_FSessionEnd], _ahk_FSessionEnd]:
        def register(function: _ahk_FSessionEnd) -> _ahk_FSessionEnd:
            self._handlers.append(_ahk_Handler(SessionEnd, function))
            return function

        return register

    def prompt_submit(self) -> typing.Callable[[_ahk_FPromptSubmit], _ahk_FPromptSubmit]:
        def register(function: _ahk_FPromptSubmit) -> _ahk_FPromptSubmit:
            self._handlers.append(_ahk_Handler(PromptSubmit, function))
            return function

        return register

    def before_tool(
        self, *, tools: typing.Sequence[ToolKind] | None = None
    ) -> typing.Callable[[_ahk_FBeforeTool], _ahk_FBeforeTool]:
        kinds = _ahk_check_tools(tools)

        def register(function: _ahk_FBeforeTool) -> _ahk_FBeforeTool:
            self._handlers.append(_ahk_Handler(BeforeTool, function, tools=kinds))
            return function

        return register

    def after_tool(
        self, *, tools: typing.Sequence[ToolKind] | None = None
    ) -> typing.Callable[[_ahk_FAfterTool], _ahk_FAfterTool]:
        kinds = _ahk_check_tools(tools)

        def register(function: _ahk_FAfterTool) -> _ahk_FAfterTool:
            self._handlers.append(_ahk_Handler(AfterTool, function, tools=kinds))
            return function

        return register

    def stop(self) -> typing.Callable[[_ahk_FStop], _ahk_FStop]:
        def register(function: _ahk_FStop) -> _ahk_FStop:
            self._handlers.append(_ahk_Handler(Stop, function))
            return function

        return register

    def native(self, agent: str, event: str) -> typing.Callable[[_ahk_FNative], _ahk_FNative]:
        """Take one agent's event by its own name (``hook.native("claude", "Notification")``)."""

        def register(function: _ahk_FNative) -> _ahk_FNative:
            self._handlers.append(
                _ahk_Handler(NativeEvent, function, agent=agent, native_name=event)
            )
            return function

        return register


def _ahk_check_tools(
    tools: typing.Sequence[ToolKind] | None,
) -> tuple[ToolKind, ...] | None:
    if tools is None:
        return None
    if isinstance(tools, str) or not tools or any(t not in _ahk_TOOL_KINDS for t in tools):
        raise ValueError(f"tools must be a non-empty tuple of {_ahk_TOOL_KINDS}, not {tools!r}")
    return tuple(tools)
