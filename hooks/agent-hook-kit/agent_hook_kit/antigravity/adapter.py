"""Antigravity: payload -> common event, decision -> output JSON."""

from __future__ import annotations

import os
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
    SubagentState,
    SubagentStop,
)
from ..payload import _ahk_first_question, _ahk_folders, _ahk_text
from ..responses import AddContext, Ask, Continue, Deny, TellUser
from ..tools import _ahk_tool_fields, _ahk_ToolTable
from .events import _ahk_antigravity_reply
from .relay import _ahk_antigravity_relay

# The documentation lists the first name of each pair; older versions send the others.
_ahk_ANTIGRAVITY_PATH = ("Path", "AbsolutePath", "TargetFile")
_ahk_ANTIGRAVITY_TOOLS = _ahk_ToolTable(
    files={
        "read_file": ("read", _ahk_ANTIGRAVITY_PATH),
        "view_file": ("read", _ahk_ANTIGRAVITY_PATH),
        "write_file": ("write", _ahk_ANTIGRAVITY_PATH),
        "write_to_file": ("write", _ahk_ANTIGRAVITY_PATH),
        "edit_file": ("write", _ahk_ANTIGRAVITY_PATH),
        "replace_file_content": ("write", _ahk_ANTIGRAVITY_PATH),
        "multi_replace_file_content": ("write", _ahk_ANTIGRAVITY_PATH),
    },
    shells=("run_command",),
    command_key="CommandLine",
    shell_cwd_key="Cwd",
)


def _ahk_antigravity_cwd(raw: typing.Mapping[str, typing.Any]) -> str:
    folders = raw.get("workspacePaths")
    first = folders[0] if isinstance(folders, list) and folders else None
    return _ahk_text(raw, "cwd") or (first if isinstance(first, str) else "") or os.getcwd()


def _ahk_antigravity_parse(raw: typing.Mapping[str, typing.Any]) -> _ahk_Parsed:
    name = _ahk_text(raw, "hookEventName")
    if not name:
        raise ValueError("the payload has no hookEventName")
    session_id = _ahk_text(raw, "conversationId")
    root_id = _ahk_text(raw, "rootConversationId")
    subagent: SubagentState = "unknown"
    if session_id and root_id:
        subagent = "no" if session_id == root_id else "yes"
    base: dict[str, typing.Any] = {
        "agent": "antigravity",
        "session_id": session_id,
        "cwd": _ahk_antigravity_cwd(raw),
        "subagent": subagent,
        "subagent_id": session_id if subagent == "yes" else None,
        "parent_session_id": root_id if subagent == "yes" else None,
        "folders": _ahk_folders(raw.get("workspacePaths")),
        "transcript_path": _ahk_text(raw, "transcriptPath"),
        "raw": raw,
    }
    event: Event | None = None
    also: Event | None = None
    problems: tuple[str, ...] = ()
    if name == "SessionStart":
        event = SessionStart(**base, source=None)
    elif name in ("PreToolUse", "PostToolUse"):
        call = raw.get("toolCall")
        if not isinstance(call, dict):
            call = {}
        fields, problems = _ahk_tool_fields(
            _ahk_ANTIGRAVITY_TOOLS,
            call.get("name"),
            call.get("args"),
            call.get("id"),
            base["cwd"],
        )
        if name == "PreToolUse":
            event = BeforeTool(**base, **fields)
            if fields["tool_name"] == "ask_question":
                also = Question(
                    **base, text=_ahk_first_question(fields["tool_input"], ("question",))
                )
        else:
            error = _ahk_text(raw, "error") or None
            event = AfterTool(
                **base,
                **fields,
                outcome="failed" if error else "succeeded",
                result=raw.get("result"),
                error=error,
            )
    elif name == "Stop":
        event = Stop(
            **base,
            continued=raw.get("continuationActive") is True,
            _ahk_reply=lambda: _ahk_antigravity_reply(base["transcript_path"]),
        )
    return _ahk_Parsed(NativeEvent(**base, name=name), event, problems, also=also)


def _ahk_antigravity_render(event_name: str, decision: _ahk_Decision) -> dict[str, typing.Any]:
    if decision.deny is not None:
        return {"decision": "deny", "reason": decision.deny}
    if decision.ask is not None:
        return {"decision": "ask", "reason": decision.ask}
    if decision.keep_going is not None:
        return {"decision": "continue", "reason": decision.keep_going}
    # Unlike in Claude Code, a systemMessage is for the model.
    text = "\n\n".join(decision.contexts)
    return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}


_ahk_ANTIGRAVITY_NO_PROMPT = (
    "Antigravity has no event for a submitted prompt. Use SessionStart or BeforeTool"
)

_ahk_ANTIGRAVITY_NO_SUBAGENT = "Antigravity has no event for a subagent"

ANTIGRAVITY = Agent(
    name="antigravity",
    events={
        SessionStart: ("SessionStart",),
        SessionEnd: (),
        PromptSubmit: (),
        BeforeTool: ("PreToolUse",),
        AfterTool: ("PostToolUse",),
        Stop: ("Stop",),
        SubagentStart: (),
        SubagentStop: (),
        Compacted: (),
        Question: ("PreToolUse",),
        PermissionRequest: (),
    },
    responses={
        SessionStart: (AddContext,),
        SessionEnd: (),
        PromptSubmit: (),
        BeforeTool: (Deny, Ask, AddContext),
        AfterTool: (),
        Stop: (Continue,),
        SubagentStart: (),
        SubagentStop: (),
        Compacted: (),
    },
    unsupported={
        **{
            pair: _ahk_ANTIGRAVITY_NO_SUBAGENT
            for pair in (
                (SubagentStart, AddContext),
                (SubagentStart, TellUser),
                (SubagentStop, Continue),
                (SubagentStop, TellUser),
            )
        },
        **{
            (event, TellUser): "Antigravity's systemMessage is for the model"
            for event in (SessionStart, PromptSubmit, BeforeTool, AfterTool, Stop)
        },
        (Compacted, TellUser): "Antigravity has no event for a compaction",
        (PromptSubmit, Deny): _ahk_ANTIGRAVITY_NO_PROMPT,
        (PromptSubmit, AddContext): _ahk_ANTIGRAVITY_NO_PROMPT,
        (AfterTool, AddContext): "Antigravity can only replace the whole result. "
        "Add the context in a BeforeTool function",
    },
    tool_names=_ahk_ANTIGRAVITY_TOOLS.names(),
    searches=_ahk_ANTIGRAVITY_TOOLS.searches,
    output_keys={},
    parse=_ahk_antigravity_parse,
    render=_ahk_antigravity_render,
    matchers={Question: ("ask_question",)},
    relay_events=("PreInvocation",),
    relay=_ahk_antigravity_relay,
    # "allow" keeps the normal permission check. Older versions require a decision.
    silence={
        "": {"decision": "allow"},
        "PreToolUse": {"decision": "allow"},
        "PostToolUse": {},
        "SessionStart": {},
        "PreInvocation": {},
        "PostInvocation": {},
        "Stop": {},
    },
)
