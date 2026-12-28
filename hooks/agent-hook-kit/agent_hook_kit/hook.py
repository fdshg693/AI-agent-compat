"""``Hook``: collects one function per event. Imports nothing about any agent."""

from __future__ import annotations

import dataclasses
import typing

from .events import (
    AfterTool,
    AgentEvent,
    AgentName,
    BeforeTool,
    Compacted,
    Event,
    NativeEvent,
    PermissionRequest,
    PromptSubmit,
    Question,
    SessionEnd,
    SessionStart,
    Stop,
    SubagentStart,
    SubagentStop,
    ToolKind,
)
from .responses import (
    AddContext,
    AfterToolResponse,
    BeforeToolResponse,
    NativeOutput,
    PromptSubmitResponse,
    SessionStartResponse,
    StopResponse,
    SubagentStartResponse,
    SubagentStopResponse,
    TellUser,
)

OnError = typing.Literal["pass", "deny"]

_ahk_R = typing.TypeVar("_ahk_R")
# What a function may return: nothing, one response, or a tuple of responses to send together.
_ahk_Answer = typing.Union[_ahk_R, typing.Tuple[_ahk_R, ...], None]

# One type variable per event: a function with the wrong event or response is a type error.
_ahk_FSessionStart = typing.TypeVar(
    "_ahk_FSessionStart", bound=typing.Callable[[SessionStart], _ahk_Answer[SessionStartResponse]]
)
_ahk_FSessionEnd = typing.TypeVar("_ahk_FSessionEnd", bound=typing.Callable[[SessionEnd], None])
_ahk_FPromptSubmit = typing.TypeVar(
    "_ahk_FPromptSubmit",
    bound=typing.Callable[[PromptSubmit], _ahk_Answer[PromptSubmitResponse]],
)
_ahk_FBeforeTool = typing.TypeVar(
    "_ahk_FBeforeTool", bound=typing.Callable[[BeforeTool], _ahk_Answer[BeforeToolResponse]]
)
_ahk_FAfterTool = typing.TypeVar(
    "_ahk_FAfterTool", bound=typing.Callable[[AfterTool], _ahk_Answer[AfterToolResponse]]
)
_ahk_FStop = typing.TypeVar("_ahk_FStop", bound=typing.Callable[[Stop], _ahk_Answer[StopResponse]])
_ahk_FSubagentStart = typing.TypeVar(
    "_ahk_FSubagentStart",
    bound=typing.Callable[[SubagentStart], _ahk_Answer[SubagentStartResponse]],
)
_ahk_FSubagentStop = typing.TypeVar(
    "_ahk_FSubagentStop", bound=typing.Callable[[SubagentStop], _ahk_Answer[SubagentStopResponse]]
)
_ahk_FCompacted = typing.TypeVar(
    "_ahk_FCompacted", bound=typing.Callable[[Compacted], _ahk_Answer[TellUser]]
)
_ahk_FQuestion = typing.TypeVar("_ahk_FQuestion", bound=typing.Callable[[Question], None])
_ahk_FPermission = typing.TypeVar(
    "_ahk_FPermission", bound=typing.Callable[[PermissionRequest], None]
)
_ahk_FNative = typing.TypeVar(
    "_ahk_FNative", bound=typing.Callable[[NativeEvent], typing.Optional[NativeOutput]]
)


@dataclasses.dataclass(frozen=True)
class Command:
    """The hook's file started by hand or by the hook itself, not by the agent."""

    # The agent the file was built for.
    agent: AgentName
    # What follows the command's name.
    args: tuple[str, ...]


_ahk_FCommand = typing.TypeVar(
    "_ahk_FCommand", bound=typing.Callable[[Command], typing.Optional[int]]
)
_ahk_E = typing.TypeVar("_ahk_E", bound=AgentEvent)
_ahk_A = typing.TypeVar("_ahk_A", bound=typing.Optional[AddContext])

_ahk_TOOL_KINDS = ("read", "write", "shell", "other")
_ahk_AGENT_NAMES = ("claude", "codex", "cursor", "copilot", "antigravity", "kilo")


@dataclasses.dataclass(frozen=True)
class _ahk_Handler:
    event_type: typing.Type[Event]
    function: typing.Callable[[typing.Any], object]
    # None: every tool. Only set for the tool events.
    tools: tuple[ToolKind, ...] | None = None
    # False: not for the tools in ``Agent.searches``.
    searches: bool = True
    # None: every agent. Elsewhere the function does not exist: it is not registered or checked.
    agents: tuple[AgentName, ...] | None = None
    # Only set for native handlers.
    native_name: str | None = None

    def is_for(self, agent: str) -> bool:
        return self.agents is None or agent in self.agents


class Hook:
    """One hook. The decorators of events take ``agents`` to leave the other agents out.

    ``on_error="deny"`` blocks the operation when the hook itself fails.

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
        self._commands: dict[str, typing.Callable[[Command], int | None]] = {}

    @property
    def handlers(self) -> tuple[_ahk_Handler, ...]:
        return tuple(self._handlers)

    @property
    def commands(self) -> typing.Mapping[str, typing.Callable[[Command], int | None]]:
        return self._commands

    def session_start(
        self, *, agents: typing.Sequence[AgentName] | None = None
    ) -> typing.Callable[[_ahk_FSessionStart], _ahk_FSessionStart]:
        only = _ahk_check_agents(agents)

        def register(function: _ahk_FSessionStart) -> _ahk_FSessionStart:
            self._handlers.append(_ahk_Handler(SessionStart, function, agents=only))
            return function

        return register

    def session_end(
        self, *, agents: typing.Sequence[AgentName] | None = None
    ) -> typing.Callable[[_ahk_FSessionEnd], _ahk_FSessionEnd]:
        only = _ahk_check_agents(agents)

        def register(function: _ahk_FSessionEnd) -> _ahk_FSessionEnd:
            self._handlers.append(_ahk_Handler(SessionEnd, function, agents=only))
            return function

        return register

    def prompt_submit(
        self, *, agents: typing.Sequence[AgentName] | None = None
    ) -> typing.Callable[[_ahk_FPromptSubmit], _ahk_FPromptSubmit]:
        only = _ahk_check_agents(agents)

        def register(function: _ahk_FPromptSubmit) -> _ahk_FPromptSubmit:
            self._handlers.append(_ahk_Handler(PromptSubmit, function, agents=only))
            return function

        return register

    def before_tool(
        self,
        *,
        tools: typing.Sequence[ToolKind] | None = None,
        searches: bool = True,
        agents: typing.Sequence[AgentName] | None = None,
    ) -> typing.Callable[[_ahk_FBeforeTool], _ahk_FBeforeTool]:
        """``searches=False`` leaves out the agent's search tools (Claude Code's Glob and Grep).

        It does not cover a search in a shell command, such as ``rg x .``; see ``event.files``.
        """
        kinds = _ahk_check_tools(tools)
        only = _ahk_check_agents(agents)

        def register(function: _ahk_FBeforeTool) -> _ahk_FBeforeTool:
            self._handlers.append(
                _ahk_Handler(BeforeTool, function, tools=kinds, searches=searches, agents=only)
            )
            return function

        return register

    def after_tool(
        self,
        *,
        tools: typing.Sequence[ToolKind] | None = None,
        searches: bool = True,
        agents: typing.Sequence[AgentName] | None = None,
    ) -> typing.Callable[[_ahk_FAfterTool], _ahk_FAfterTool]:
        """``searches`` is the same as in ``before_tool``."""
        kinds = _ahk_check_tools(tools)
        only = _ahk_check_agents(agents)

        def register(function: _ahk_FAfterTool) -> _ahk_FAfterTool:
            self._handlers.append(
                _ahk_Handler(AfterTool, function, tools=kinds, searches=searches, agents=only)
            )
            return function

        return register

    def stop(
        self, *, agents: typing.Sequence[AgentName] | None = None
    ) -> typing.Callable[[_ahk_FStop], _ahk_FStop]:
        only = _ahk_check_agents(agents)

        def register(function: _ahk_FStop) -> _ahk_FStop:
            self._handlers.append(_ahk_Handler(Stop, function, agents=only))
            return function

        return register

    def subagent_start(
        self, *, agents: typing.Sequence[AgentName] | None = None
    ) -> typing.Callable[[_ahk_FSubagentStart], _ahk_FSubagentStart]:
        only = _ahk_check_agents(agents)

        def register(function: _ahk_FSubagentStart) -> _ahk_FSubagentStart:
            self._handlers.append(_ahk_Handler(SubagentStart, function, agents=only))
            return function

        return register

    def subagent_stop(
        self, *, agents: typing.Sequence[AgentName] | None = None
    ) -> typing.Callable[[_ahk_FSubagentStop], _ahk_FSubagentStop]:
        only = _ahk_check_agents(agents)

        def register(function: _ahk_FSubagentStop) -> _ahk_FSubagentStop:
            self._handlers.append(_ahk_Handler(SubagentStop, function, agents=only))
            return function

        return register

    def compacted(
        self, *, agents: typing.Sequence[AgentName] | None = None
    ) -> typing.Callable[[_ahk_FCompacted], _ahk_FCompacted]:
        only = _ahk_check_agents(agents)

        def register(function: _ahk_FCompacted) -> _ahk_FCompacted:
            self._handlers.append(_ahk_Handler(Compacted, function, agents=only))
            return function

        return register

    def question(
        self, *, agents: typing.Sequence[AgentName] | None = None
    ) -> typing.Callable[[_ahk_FQuestion], _ahk_FQuestion]:
        only = _ahk_check_agents(agents)

        def register(function: _ahk_FQuestion) -> _ahk_FQuestion:
            self._handlers.append(_ahk_Handler(Question, function, agents=only))
            return function

        return register

    def permission_request(
        self, *, agents: typing.Sequence[AgentName] | None = None
    ) -> typing.Callable[[_ahk_FPermission], _ahk_FPermission]:
        only = _ahk_check_agents(agents)

        def register(function: _ahk_FPermission) -> _ahk_FPermission:
            self._handlers.append(_ahk_Handler(PermissionRequest, function, agents=only))
            return function

        return register

    def on(
        self, *events: typing.Type[_ahk_E]
    ) -> typing.Callable[[typing.Callable[[_ahk_E], _ahk_A]], typing.Callable[[_ahk_E], _ahk_A]]:
        """Take events only one agent has (``hook.on(ClaudeCwdChanged)``).

        Put it above the other decorators: they keep the function's type, this one narrows it.
        """
        if not events:
            raise ValueError("name at least one event")

        def register(
            function: typing.Callable[[_ahk_E], _ahk_A],
        ) -> typing.Callable[[_ahk_E], _ahk_A]:
            for event in events:
                self._handlers.append(_ahk_Handler(event, function, agents=(event.only_agent,)))
            return function

        return register

    def native(self, agent: AgentName, event: str) -> typing.Callable[[_ahk_FNative], _ahk_FNative]:
        """Take one agent's event by its own name (``hook.native("claude", "Notification")``)."""
        only = _ahk_check_agents((agent,))

        def register(function: _ahk_FNative) -> _ahk_FNative:
            self._handlers.append(
                _ahk_Handler(NativeEvent, function, agents=only, native_name=event)
            )
            return function

        return register

    def command(self, name: str) -> typing.Callable[[_ahk_FCommand], _ahk_FCommand]:
        """Run the function for ``<the hook's file> <name> ...`` instead of handling an event.

        It has the normal stdout. The number it returns is the exit code; None is 0. An
        exception ends with 1.
        """
        if not name.startswith("-") or name in self._commands:
            raise ValueError(f"a command needs a name of its own that starts with '-': {name!r}")

        def register(function: _ahk_FCommand) -> _ahk_FCommand:
            self._commands[name] = function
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


def _ahk_check_agents(
    agents: typing.Sequence[AgentName] | None,
) -> tuple[AgentName, ...] | None:
    if agents is None:
        return None
    if isinstance(agents, str) or not agents or any(a not in _ahk_AGENT_NAMES for a in agents):
        raise ValueError(f"agents must be a non-empty tuple of {_ahk_AGENT_NAMES}, not {agents!r}")
    return tuple(agents)
