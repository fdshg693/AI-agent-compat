"""Codex: payload -> common event, decision -> output JSON."""

from __future__ import annotations

import typing

from ..agent import Agent, _ahk_Parsed
from ..events import (
    AfterTool,
    BeforeTool,
    Event,
    NativeEvent,
    PromptSubmit,
    SessionEnd,
    SessionStart,
    Stop,
    ToolKind,
    ToolOutcome,
    TouchedPath,
)
from ..payload import _ahk_base_fields, _ahk_render_shared, _ahk_text
from ..responses import AddContext, Ask, Continue, Deny
from ..shell import _ahk_shell_paths
from .patch import _ahk_patch_paths

_ahk_CODEX_COMMON_KEYS = frozenset({"systemMessage", "continue", "stopReason"})
_ahk_CODEX_CONTEXT_KEYS = frozenset({"hookEventName", "additionalContext"})


def _ahk_codex_tool_fields(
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
    if name in ("apply_patch", "Bash"):
        text = _ahk_text(tool_input, "command")
        if text is None:
            problems.append(f"{name} has no command")
        if name == "Bash":
            kind = "shell"
            command = text
            paths = _ahk_shell_paths(text or "", cwd)
        else:
            kind = "write"
            paths = _ahk_patch_paths(text or "", cwd)
            if text is not None and not paths:
                problems.append("no file path found in the patch")
    fields = {
        "tool_name": name or "",
        "kind": kind,
        "tool_input": tool_input,
        "tool_use_id": _ahk_text(raw, "tool_use_id"),
        "paths": paths,
        "command": command,
    }
    return fields, tuple(problems)


def _ahk_codex_outcome(result: object) -> ToolOutcome:
    """Only MCP results say whether they failed; a failed shell command looks like any other."""
    if isinstance(result, dict) and isinstance(result.get("isError"), bool):
        return "failed" if result["isError"] else "succeeded"
    return "unknown"


def _ahk_codex_parse(raw: typing.Mapping[str, typing.Any]) -> _ahk_Parsed:
    name = _ahk_text(raw, "hook_event_name")
    if not name:
        raise ValueError("the payload has no hook_event_name")
    # The schemas of these two events have no agent_id, so its absence says nothing.
    silent = name in ("SessionStart", "Stop")
    base = _ahk_base_fields("codex", raw, without_id="unknown" if silent else "no")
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
        fields, problems = _ahk_codex_tool_fields(raw, base["cwd"])
        event = BeforeTool(**base, **fields)
    elif name == "PostToolUse":
        fields, problems = _ahk_codex_tool_fields(raw, base["cwd"])
        result = raw.get("tool_response")
        event = AfterTool(
            **base, **fields, outcome=_ahk_codex_outcome(result), result=result, error=None
        )
    elif name == "Stop":
        event = Stop(
            **base,
            continued=raw.get("stop_hook_active") is True,
            last_message=_ahk_text(raw, "last_assistant_message"),
        )
    return _ahk_Parsed(NativeEvent(**base, name=name), event, problems)


CODEX = Agent(
    name="codex",
    events={
        SessionStart: ("SessionStart",),
        SessionEnd: ("SessionEnd",),
        PromptSubmit: ("UserPromptSubmit",),
        BeforeTool: ("PreToolUse",),
        AfterTool: ("PostToolUse",),
        Stop: ("Stop",),
    },
    responses={
        SessionStart: (AddContext,),
        SessionEnd: (),
        PromptSubmit: (Deny, AddContext),
        BeforeTool: (Deny, AddContext),
        AfterTool: (AddContext,),
        Stop: (Continue,),
    },
    unsupported={
        (BeforeTool, Ask): "Codex runs the tool without asking. Return Deny, "
        "or leave the confirmation to Codex's approval policy",
    },
    tool_names={
        # Codex reads files through the shell; see TouchedPath.certain.
        "read": (),
        "write": ("apply_patch",),
        "shell": ("Bash",),
    },
    # Codex discards the whole output, denial included, over one key it does not know or
    # does not support for that event.
    output_keys={
        "PreToolUse": (
            frozenset({"systemMessage", "hookSpecificOutput"}),
            _ahk_CODEX_CONTEXT_KEYS
            | {"permissionDecision", "permissionDecisionReason", "updatedInput"},
        ),
        "PermissionRequest": (
            frozenset({"systemMessage", "hookSpecificOutput"}),
            frozenset({"hookEventName", "decision"}),
        ),
        "PostToolUse": (
            _ahk_CODEX_COMMON_KEYS | {"decision", "reason", "hookSpecificOutput"},
            _ahk_CODEX_CONTEXT_KEYS,
        ),
        "UserPromptSubmit": (
            _ahk_CODEX_COMMON_KEYS | {"decision", "reason", "hookSpecificOutput"},
            _ahk_CODEX_CONTEXT_KEYS,
        ),
        "SessionStart": (
            _ahk_CODEX_COMMON_KEYS | {"hookSpecificOutput"},
            _ahk_CODEX_CONTEXT_KEYS,
        ),
        "SubagentStart": (
            _ahk_CODEX_COMMON_KEYS | {"hookSpecificOutput"},
            _ahk_CODEX_CONTEXT_KEYS,
        ),
        "Stop": (_ahk_CODEX_COMMON_KEYS | {"decision", "reason"}, frozenset()),
        "SubagentStop": (_ahk_CODEX_COMMON_KEYS | {"decision", "reason"}, frozenset()),
    },
    parse=_ahk_codex_parse,
    render=_ahk_render_shared,
)
