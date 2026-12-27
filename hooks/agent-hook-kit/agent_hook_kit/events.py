"""Common events: what happened, in the words every supported agent shares."""

from __future__ import annotations

import dataclasses
import os
import typing

AgentName = typing.Literal["claude", "codex", "cursor", "copilot", "antigravity", "kilo"]
ToolKind = typing.Literal["read", "write", "shell", "other"]
PathOperation = typing.Literal["read", "write", "delete"]
# "unknown": the agent does not say. It is never folded into "no".
SubagentState = typing.Literal["yes", "no", "unknown"]
ToolOutcome = typing.Literal["succeeded", "failed", "unknown"]


@dataclasses.dataclass(frozen=True)
class TouchedPath:
    """One absolute path a tool call touches. A search tool's path may be a directory.

    ``certain`` is False when the path was guessed from a shell command. The guess misses
    many ways to touch a file, so a rule that must hold cannot rely on it.
    """

    path: str
    operation: PathOperation
    certain: bool

    @property
    def is_folder(self) -> bool:
        """Looked up each time it is read. False when the path does not exist."""
        return os.path.isdir(self.path)


@dataclasses.dataclass(frozen=True)
class Event:
    """Fields every event has. ``raw`` is the agent's payload, unknown keys included."""

    agent: AgentName
    # Claude Code and Codex report the parent's ID inside a subagent; combine with subagent_id
    # for state keys.
    session_id: str | None
    cwd: str
    subagent: SubagentState
    subagent_id: str | None
    # The session that started this subagent. None when there is none, or when it is not known.
    parent_session_id: str | None
    # The folders open in the editor, for agents that send them. Not always the cwd.
    folders: tuple[str, ...]
    # The agent's own log of the session. Its format is not a contract and it may lag behind.
    transcript_path: str | None
    raw: typing.Mapping[str, typing.Any]


@dataclasses.dataclass(frozen=True)
class SessionStart(Event):
    source: str | None


@dataclasses.dataclass(frozen=True)
class SessionEnd(Event):
    reason: str | None


@dataclasses.dataclass(frozen=True)
class PromptSubmit(Event):
    prompt: str


@dataclasses.dataclass(frozen=True)
class ToolEvent(Event):
    """Fields shared by :class:`BeforeTool` and :class:`AfterTool`."""

    tool_name: str
    kind: ToolKind
    tool_input: typing.Mapping[str, typing.Any]
    tool_use_id: str | None
    paths: tuple[TouchedPath, ...]
    # The command line when kind is "shell", and the folder it starts in.
    command: str | None
    command_cwd: str | None

    @property
    def files(self) -> tuple[TouchedPath, ...]:
        """``paths`` without the folders, such as what a search covers. Files that do not
        exist (yet) are included."""
        return tuple(path for path in self.paths if not path.is_folder)


@dataclasses.dataclass(frozen=True)
class BeforeTool(ToolEvent):
    pass


@dataclasses.dataclass(frozen=True)
class AfterTool(ToolEvent):
    outcome: ToolOutcome
    # The agent's own result value; its shape differs per agent and tool.
    result: object
    error: str | None


@dataclasses.dataclass(frozen=True)
class Stop(Event):
    # True when a previous Continue is the reason the agent was still running.
    continued: bool
    # The reply, or how to read it; a transcript is only opened by a hook that asks for it.
    _ahk_reply: str | typing.Callable[[], str | None] | None = dataclasses.field(repr=False)

    @property
    def last_message(self) -> str | None:
        """The agent's last reply. None when the agent gives no way to read it."""
        reply = self._ahk_reply
        return reply() if callable(reply) else reply


@dataclasses.dataclass(frozen=True)
class SubagentStart(Event):
    """A subagent is about to start. ``AddContext`` goes to the subagent, not to its parent."""

    # The agent's own name for the kind of subagent, such as "Explore".
    agent_type: str | None


@dataclasses.dataclass(frozen=True)
class SubagentStop(Event):
    """A subagent has finished. ``Continue`` keeps the subagent working."""

    agent_type: str | None
    # True when a previous Continue is the reason the subagent was still running.
    continued: bool
    # The subagent's last reply.
    last_message: str | None


@dataclasses.dataclass(frozen=True)
class Compacted(Event):
    """The conversation has been compacted, so the model no longer has what was added before.

    Only for a compaction that is over. ``subagent_id`` tells whose conversation it was.
    """


@dataclasses.dataclass(frozen=True)
class Question(Event):
    """The agent has asked the user something and is waiting. Runs before the answer."""

    # The first question. None when the agent does not say.
    text: str | None


@dataclasses.dataclass(frozen=True)
class PermissionRequest(Event):
    """The agent is waiting for the user to allow something. It cannot be answered from here."""

    tool_name: str | None
    # What the tool would act on: a command, a path or a URL.
    target: str | None
    # The agent's own sentence about it.
    message: str | None


@dataclasses.dataclass(frozen=True)
class NativeEvent(Event):
    """An event taken by the agent's own name, for what the common events leave out."""

    name: str


@dataclasses.dataclass(frozen=True)
class AgentEvent(Event):
    """Base of the events only one agent has. Take them with ``hook.on(<class>)``.

    The classes are in the agent's own package, such as ``agent_hook_kit.claude``.
    """

    only_agent: typing.ClassVar[AgentName]
    # The agent's names for it.
    names: typing.ClassVar[tuple[str, ...]]
    responses: typing.ClassVar[tuple[type, ...]] = ()

    @classmethod
    def _ahk_fields(cls, name: str, raw: typing.Mapping[str, typing.Any]) -> dict[str, typing.Any]:
        """Constructor arguments for the fields the class adds. Missing values become None."""
        raise NotImplementedError

    @classmethod
    def _ahk_read(cls, native: NativeEvent) -> AgentEvent:
        shared = {f.name: getattr(native, f.name) for f in dataclasses.fields(Event)}
        return cls(**shared, **cls._ahk_fields(native.name, native.raw))
