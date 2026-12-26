"""Common events: what happened, in the words every supported agent shares."""

from __future__ import annotations

import dataclasses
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


@dataclasses.dataclass(frozen=True)
class Event:
    """Fields every event has. ``raw`` is the agent's payload, unknown keys included."""

    agent: AgentName
    # Codex reports the parent's ID inside a subagent; combine with subagent_id for state keys.
    session_id: str | None
    cwd: str
    subagent: SubagentState
    subagent_id: str | None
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
    # The command line when kind is "shell".
    command: str | None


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
    last_message: str | None


@dataclasses.dataclass(frozen=True)
class NativeEvent(Event):
    """An event taken by the agent's own name, for what the common events leave out."""

    name: str
