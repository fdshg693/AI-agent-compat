"""Codex: payload -> common event, decision -> output JSON."""

from __future__ import annotations

import typing

from ..agent import Agent, _ahk_Parsed
from ..events import (
    AfterTool,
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
    ToolOutcome,
)
from ..payload import _ahk_base_fields, _ahk_first_question, _ahk_render_shared, _ahk_text
from ..responses import AddContext, Ask, Continue, Deny, TellUser
from ..tools import _ahk_tool_fields, _ahk_ToolTable

_ahk_CODEX_COMMON_KEYS = frozenset({"systemMessage", "continue", "stopReason"})
_ahk_CODEX_CONTEXT_KEYS = frozenset({"hookEventName", "additionalContext"})


# Codex reads files through the shell; see TouchedPath.certain.
_ahk_CODEX_TOOLS = _ahk_ToolTable(files={}, patches={"apply_patch": "command"}, shells=("Bash",))


def _ahk_codex_tool_fields(
    raw: typing.Mapping[str, typing.Any], cwd: str
) -> tuple[dict[str, typing.Any], tuple[str, ...]]:
    return _ahk_tool_fields(
        _ahk_CODEX_TOOLS,
        raw.get("tool_name"),
        raw.get("tool_input"),
        raw.get("tool_use_id"),
        cwd,
    )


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
    also: Event | None = None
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
        if fields["tool_name"] == "request_user_input":
            also = Question(
                **base, text=_ahk_first_question(fields["tool_input"], ("question", "header"))
            )
    elif name == "PermissionRequest":
        tool_input = raw.get("tool_input")
        given = tool_input if isinstance(tool_input, dict) else {}
        event = PermissionRequest(
            **base,
            tool_name=_ahk_text(raw, "tool_name"),
            target=_ahk_text(given, "command") or None,
            message=_ahk_text(given, "description") or None,
        )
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
            _ahk_reply=_ahk_text(raw, "last_assistant_message"),
        )
    elif name == "SubagentStart":
        event = SubagentStart(**base, agent_type=_ahk_text(raw, "agent_type"))
    elif name == "SubagentStop":
        event = SubagentStop(
            **base,
            agent_type=_ahk_text(raw, "agent_type"),
            continued=raw.get("stop_hook_active") is True,
            last_message=_ahk_text(raw, "last_assistant_message"),
        )
    elif name == "PostCompact":
        # SessionStart ("compact") does not come for a subagent.
        event = Compacted(**base)
    return _ahk_Parsed(NativeEvent(**base, name=name), event, problems, also=also)


CODEX = Agent(
    name="codex",
    events={
        SessionStart: ("SessionStart",),
        SessionEnd: ("SessionEnd",),
        PromptSubmit: ("UserPromptSubmit",),
        BeforeTool: ("PreToolUse",),
        AfterTool: ("PostToolUse",),
        Stop: ("Stop",),
        SubagentStart: ("SubagentStart",),
        SubagentStop: ("SubagentStop",),
        Compacted: ("PostCompact",),
        Question: ("PreToolUse",),
        PermissionRequest: ("PermissionRequest",),
    },
    responses={
        SessionStart: (AddContext, TellUser),
        SessionEnd: (),
        PromptSubmit: (Deny, AddContext, TellUser),
        BeforeTool: (Deny, AddContext, TellUser),
        AfterTool: (AddContext, TellUser),
        Stop: (Continue, TellUser),
        SubagentStart: (AddContext, TellUser),
        SubagentStop: (Continue, TellUser),
        Compacted: (TellUser,),
    },
    unsupported={
        (BeforeTool, Ask): "Codex runs the tool without asking. Return Deny, "
        "or leave the confirmation to Codex's approval policy",
    },
    tool_names=_ahk_CODEX_TOOLS.names(),
    searches=_ahk_CODEX_TOOLS.searches,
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
        "PostCompact": (_ahk_CODEX_COMMON_KEYS, frozenset()),
    },
    matchers={Question: ("request_user_input",)},
    parse=_ahk_codex_parse,
    render=_ahk_render_shared,
)
