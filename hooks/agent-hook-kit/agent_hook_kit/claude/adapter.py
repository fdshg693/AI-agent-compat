"""Claude Code: payload -> common event, decision -> output JSON."""

from __future__ import annotations

import os
import typing

from ..agent import Agent, _ahk_Parsed
from ..events import (
    AfterTool,
    BeforeTool,
    Event,
    NativeEvent,
    PathOperation,
    PromptSubmit,
    SessionEnd,
    SessionStart,
    Stop,
    ToolKind,
    TouchedPath,
)
from ..payload import _ahk_base_fields, _ahk_render_shared, _ahk_text
from ..responses import AddContext, Ask, Continue, Deny
from ..shell import _ahk_shell_paths

# tool -> (kind, key of its path)
_ahk_CLAUDE_FILE_TOOLS: dict[str, tuple[PathOperation, str]] = {
    "Read": ("read", "file_path"),
    "Glob": ("read", "path"),
    "Grep": ("read", "path"),
    "Write": ("write", "file_path"),
    "Edit": ("write", "file_path"),
    "NotebookEdit": ("write", "notebook_path"),
}
# Their path is optional and defaults to the working directory.
_ahk_CLAUDE_SEARCH_TOOLS = ("Glob", "Grep")
_ahk_CLAUDE_SHELL_TOOLS = ("Bash", "PowerShell")


def _ahk_claude_tool_fields(
    raw: typing.Mapping[str, typing.Any], cwd: str
) -> tuple[dict[str, typing.Any], tuple[str, ...]]:
    problems: list[str] = []
    name = _ahk_text(raw, "tool_name")
    if not name:
        problems.append("the payload has no tool_name")
    tool_input = raw.get("tool_input")
    if not isinstance(tool_input, dict):
        problems.append("tool_input is not an object")
        tool_input = {}
    kind: ToolKind = "other"
    paths: tuple[TouchedPath, ...] = ()
    command: str | None = None
    if name in _ahk_CLAUDE_FILE_TOOLS:
        operation, key = _ahk_CLAUDE_FILE_TOOLS[name]
        kind = "write" if operation == "write" else "read"
        path = _ahk_text(tool_input, key)
        if not path and name in _ahk_CLAUDE_SEARCH_TOOLS:
            path = cwd
        if path:
            absolute = os.path.normpath(os.path.join(cwd, path))
            paths = (TouchedPath(absolute, operation, certain=True),)
        else:
            problems.append(f"{name} has no {key}")
    elif name in _ahk_CLAUDE_SHELL_TOOLS:
        kind = "shell"
        command = _ahk_text(tool_input, "command")
        if command is None:
            problems.append(f"{name} has no command")
        else:
            paths = _ahk_shell_paths(command, cwd)
    fields = {
        "tool_name": name or "",
        "kind": kind,
        "tool_input": tool_input,
        "tool_use_id": _ahk_text(raw, "tool_use_id"),
        "paths": paths,
        "command": command,
    }
    return fields, tuple(problems)


def _ahk_claude_parse(raw: typing.Mapping[str, typing.Any]) -> _ahk_Parsed:
    name = _ahk_text(raw, "hook_event_name")
    if not name:
        raise ValueError("the payload has no hook_event_name")
    base = _ahk_base_fields("claude", raw, without_id="no")
    event: Event | None = None
    problems: tuple[str, ...] = ()
    if name == "SessionStart":
        event = SessionStart(**base, source=_ahk_text(raw, "source"))
    elif name == "SessionEnd":
        event = SessionEnd(**base, reason=_ahk_text(raw, "reason"))
    elif name == "UserPromptSubmit":
        prompt = _ahk_text(raw, "prompt")
        problems = () if prompt is not None else ("the payload has no prompt",)
        event = PromptSubmit(**base, prompt=prompt or "")
    elif name == "PreToolUse":
        fields, problems = _ahk_claude_tool_fields(raw, base["cwd"])
        event = BeforeTool(**base, **fields)
    elif name in ("PostToolUse", "PostToolUseFailure"):
        fields, problems = _ahk_claude_tool_fields(raw, base["cwd"])
        event = AfterTool(
            **base,
            **fields,
            outcome="succeeded" if name == "PostToolUse" else "failed",
            result=raw.get("tool_response"),
            error=_ahk_text(raw, "error"),
        )
    elif name == "Stop":
        event = Stop(
            **base,
            continued=raw.get("stop_hook_active") is True,
            last_message=_ahk_text(raw, "last_assistant_message"),
        )
    return _ahk_Parsed(NativeEvent(**base, name=name), event, problems)


CLAUDE = Agent(
    name="claude",
    events={
        SessionStart: ("SessionStart",),
        SessionEnd: ("SessionEnd",),
        PromptSubmit: ("UserPromptSubmit",),
        BeforeTool: ("PreToolUse",),
        AfterTool: ("PostToolUse", "PostToolUseFailure"),
        Stop: ("Stop",),
    },
    responses={
        SessionStart: (AddContext,),
        SessionEnd: (),
        PromptSubmit: (Deny, AddContext),
        BeforeTool: (Deny, Ask, AddContext),
        AfterTool: (AddContext,),
        Stop: (Continue,),
    },
    unsupported={},
    tool_names={
        "read": ("Read", "Glob", "Grep"),
        "write": ("Write", "Edit", "NotebookEdit"),
        "shell": _ahk_CLAUDE_SHELL_TOOLS,
    },
    # Claude Code ignores unknown keys instead of rejecting the output.
    output_keys={},
    parse=_ahk_claude_parse,
    render=_ahk_render_shared,
)
