"""Claude Code: payload -> common event, decision -> output JSON."""

from __future__ import annotations

import typing

from ..agent import Agent, _ahk_Decision, _ahk_Parsed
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
)
from ..payload import _ahk_base_fields, _ahk_first_question, _ahk_render_shared, _ahk_text
from ..responses import AddContext, Ask, Continue, Deny, TellUser
from ..tools import _ahk_first_text, _ahk_tool_fields, _ahk_ToolTable
from .responses import ClaudeAllowWithInput, ClaudeFeedback, ClaudeReplaceResult


def _ahk_claude_render(event_name: str, decision: _ahk_Decision) -> dict[str, typing.Any]:
    output = _ahk_render_shared(event_name, decision)
    specific: dict[str, typing.Any] = {}
    for response in decision.own:
        if isinstance(response, ClaudeAllowWithInput):
            specific["updatedInput"] = dict(response.tool_input)
            if decision.ask is None:
                specific["permissionDecision"] = "allow"
        elif isinstance(response, ClaudeReplaceResult):
            specific["updatedToolOutput"] = response.result
        elif isinstance(response, ClaudeFeedback):
            output.update(decision="block", reason=response.reason)
    if specific:
        shared = output.get("hookSpecificOutput", {"hookEventName": event_name})
        output["hookSpecificOutput"] = {**shared, **specific}
    return output


_ahk_CLAUDE_TOOLS = _ahk_ToolTable(
    files={
        "Read": ("read", ("file_path",)),
        "Glob": ("read", ("path",)),
        "Grep": ("read", ("path",)),
        "Write": ("write", ("file_path",)),
        "Edit": ("write", ("file_path",)),
        "NotebookEdit": ("write", ("notebook_path",)),
    },
    searches=("Glob", "Grep"),
    shells=("Bash", "PowerShell"),
    powershells=("PowerShell",),
)


def _ahk_claude_tool_fields(
    raw: typing.Mapping[str, typing.Any], cwd: str
) -> tuple[dict[str, typing.Any], tuple[str, ...]]:
    return _ahk_tool_fields(
        _ahk_CLAUDE_TOOLS,
        raw.get("tool_name"),
        raw.get("tool_input"),
        raw.get("tool_use_id"),
        cwd,
    )


def _ahk_claude_parse(raw: typing.Mapping[str, typing.Any]) -> _ahk_Parsed:
    name = _ahk_text(raw, "hook_event_name")
    if not name:
        raise ValueError("the payload has no hook_event_name")
    base = _ahk_base_fields("claude", raw, without_id="no")
    event: Event | None = None
    also: Event | None = None
    problems: tuple[str, ...] = ()
    if name == "SessionStart":
        event = SessionStart(**base, source=_ahk_text(raw, "source"))
        # PostCompact follows, but Claude Code drops its systemMessage.
        also = Compacted(**base) if event.source == "compact" else None
    elif name == "SessionEnd":
        event = SessionEnd(**base, reason=_ahk_text(raw, "reason"))
    elif name == "UserPromptSubmit":
        prompt = _ahk_text(raw, "prompt")
        problems = () if prompt is not None else ("the payload has no prompt",)
        event = PromptSubmit(**base, prompt=prompt or "")
    elif name == "PreToolUse":
        fields, problems = _ahk_claude_tool_fields(raw, base["cwd"])
        event = BeforeTool(**base, **fields)
        if fields["tool_name"] == "AskUserQuestion":
            also = Question(**base, text=_ahk_first_question(fields["tool_input"], ("question",)))
    elif name == "PermissionRequest":
        tool_input = raw.get("tool_input")
        given = tool_input if isinstance(tool_input, dict) else {}
        event = PermissionRequest(
            **base,
            tool_name=_ahk_text(raw, "tool_name"),
            target=_ahk_first_text(given, ("command", "file_path", "url")),
            message=None,
        )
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
            _ahk_reply=_ahk_text(raw, "last_assistant_message"),
        )
    elif name == "SubagentStart":
        event = SubagentStart(**base, agent_type=_ahk_text(raw, "agent_type"))
    elif name == "SubagentStop" and raw.get("agent_type") != "":
        # Claude Code's own helpers, such as the one that compacts, end without a start or a type.
        event = SubagentStop(
            **base,
            agent_type=_ahk_text(raw, "agent_type"),
            continued=raw.get("stop_hook_active") is True,
            last_message=_ahk_text(raw, "last_assistant_message"),
        )
    return _ahk_Parsed(NativeEvent(**base, name=name), event, problems, also=also)


CLAUDE = Agent(
    name="claude",
    events={
        SessionStart: ("SessionStart",),
        SessionEnd: ("SessionEnd",),
        PromptSubmit: ("UserPromptSubmit",),
        BeforeTool: ("PreToolUse",),
        AfterTool: ("PostToolUse", "PostToolUseFailure"),
        Stop: ("Stop",),
        SubagentStart: ("SubagentStart",),
        SubagentStop: ("SubagentStop",),
        Compacted: ("SessionStart",),
        Question: ("PreToolUse",),
        PermissionRequest: ("PermissionRequest",),
    },
    responses={
        SessionStart: (AddContext, TellUser),
        SessionEnd: (),
        PromptSubmit: (Deny, AddContext, TellUser),
        BeforeTool: (Deny, Ask, AddContext, TellUser),
        AfterTool: (AddContext, TellUser),
        Stop: (Continue, TellUser),
        SubagentStart: (AddContext, TellUser),
        SubagentStop: (Continue, TellUser),
        Compacted: (TellUser,),
    },
    unsupported={},
    tool_names=_ahk_CLAUDE_TOOLS.names(),
    searches=_ahk_CLAUDE_TOOLS.searches,
    # Claude Code ignores unknown keys instead of rejecting the output.
    output_keys={},
    matchers={Question: ("AskUserQuestion",), Compacted: ("compact",)},
    parse=_ahk_claude_parse,
    render=_ahk_claude_render,
    own_responses={
        BeforeTool: (ClaudeAllowWithInput,),
        AfterTool: (ClaudeReplaceResult, ClaudeFeedback),
    },
)
