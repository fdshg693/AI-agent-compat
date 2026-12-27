"""Cursor (``.cursor/hooks.json``, Agents Window): payload -> common event, decision -> output.

The terminal UI reads the same file but sends other keys, so its events count as unreadable.
"""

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
    SubagentStop,
)
from ..payload import _ahk_folders, _ahk_text
from ..responses import AddContext, Ask, Continue, Deny, TellUser
from ..tools import _ahk_first_text, _ahk_tool_fields, _ahk_ToolTable

_ahk_CURSOR_PATH = ("path", "file_path")
_ahk_CURSOR_TOOLS = _ahk_ToolTable(
    files={
        "Read": ("read", _ahk_CURSOR_PATH),
        "Grep": ("read", _ahk_CURSOR_PATH),
        "Write": ("write", _ahk_CURSOR_PATH),
        "StrReplace": ("write", _ahk_CURSOR_PATH),
        "Delete": ("delete", _ahk_CURSOR_PATH),
    },
    searches=("Grep",),
    patches={"ApplyPatch": None},
    shells=("Shell",),
    shell_cwd_key="working_directory",
)


def _ahk_cursor_cwd(raw: typing.Mapping[str, typing.Any]) -> str:
    """Only tool events have ``cwd``, and it may be empty."""
    roots = raw.get("workspace_roots")
    first = roots[0] if isinstance(roots, list) and roots else None
    return _ahk_text(raw, "cwd") or (first if isinstance(first, str) else "") or os.getcwd()


def _ahk_cursor_parse(raw: typing.Mapping[str, typing.Any]) -> _ahk_Parsed:
    name = _ahk_text(raw, "hook_event_name")
    if not name:
        raise ValueError("the payload has no hook_event_name")
    base: dict[str, typing.Any] = {
        "agent": "cursor",
        "session_id": _ahk_first_text(raw, ("conversation_id", "session_id")),
        "cwd": _ahk_cursor_cwd(raw),
        # Nothing in the payload tells a subagent apart, except in the two events below.
        "subagent": "unknown",
        "subagent_id": None,
        "parent_session_id": None,
        "folders": _ahk_folders(raw.get("workspace_roots")),
        "transcript_path": _ahk_text(raw, "transcript_path"),
        "raw": raw,
    }
    if name in ("subagentStart", "subagentStop"):
        base.update(
            subagent="yes",
            # Only the start has the IDs.
            subagent_id=_ahk_text(raw, "subagent_id"),
            parent_session_id=_ahk_text(raw, "parent_conversation_id"),
        )
    event: Event | None = None
    late: BeforeTool | None = None
    problems: tuple[str, ...] = ()
    if name == "sessionStart":
        event = SessionStart(**base, source=None)
    elif name == "sessionEnd":
        event = SessionEnd(**base, reason=_ahk_text(raw, "reason"))
    elif name == "beforeSubmitPrompt":
        prompt = _ahk_text(raw, "prompt")
        problems = () if prompt is not None else ("the payload has no prompt",)
        event = PromptSubmit(**base, prompt=prompt or "")
    elif name in ("preToolUse", "postToolUse", "postToolUseFailure"):
        fields, problems = _ahk_tool_fields(
            _ahk_CURSOR_TOOLS,
            raw.get("tool_name"),
            raw.get("tool_input"),
            raw.get("tool_use_id"),
            base["cwd"],
        )
        call = BeforeTool(**base, **fields)
        if name == "preToolUse":
            event = call
        else:
            succeeded = name == "postToolUse"
            late = call if succeeded else None
            event = AfterTool(
                **base,
                **fields,
                outcome="succeeded" if succeeded else "failed",
                result=raw.get("tool_output"),
                error=_ahk_text(raw, "error_message"),
            )
    elif name in ("stop", "subagentStop"):
        count = raw.get("loop_count")
        continued = isinstance(count, int) and count > 0
        if name == "stop":
            event = Stop(**base, continued=continued, _ahk_reply=None)
        else:
            event = SubagentStop(
                **base,
                agent_type=_ahk_text(raw, "subagent_type"),
                continued=continued,
                last_message=_ahk_text(raw, "summary"),
            )
    elif name == "subagentStart":
        event = SubagentStart(**base, agent_type=_ahk_text(raw, "subagent_type"))
    return _ahk_Parsed(NativeEvent(**base, name=name), event, problems, late)


def _ahk_cursor_render(event_name: str, decision: _ahk_Decision) -> dict[str, typing.Any]:
    if decision.deny is not None:
        if event_name == "beforeSubmitPrompt":
            return {"continue": False, "user_message": decision.deny}
        return {
            "permission": "deny",
            "user_message": decision.deny,
            "agent_message": decision.deny,
        }
    if decision.keep_going is not None:
        return {"followup_message": decision.keep_going}
    return {"additional_context": "\n\n".join(decision.contexts)}


CURSOR = Agent(
    name="cursor",
    events={
        SessionStart: ("sessionStart",),
        SessionEnd: ("sessionEnd",),
        PromptSubmit: ("beforeSubmitPrompt",),
        BeforeTool: ("preToolUse",),
        AfterTool: ("postToolUse", "postToolUseFailure"),
        Stop: ("stop",),
        SubagentStart: ("subagentStart",),
        SubagentStop: ("subagentStop",),
        Compacted: (),
        Question: (),
        PermissionRequest: (),
    },
    responses={
        SessionStart: (AddContext,),
        SessionEnd: (),
        PromptSubmit: (Deny,),
        BeforeTool: (Deny, AddContext),
        AfterTool: (AddContext,),
        Stop: (Continue,),
        SubagentStart: (),
        SubagentStop: (Continue,),
        Compacted: (),
    },
    unsupported={
        **{
            (event, TellUser): "Cursor shows a hook's text only with a denial"
            for event in (
                SessionStart,
                PromptSubmit,
                BeforeTool,
                AfterTool,
                Stop,
                SubagentStart,
                SubagentStop,
            )
        },
        (BeforeTool, Ask): "Cursor accepts it but runs the tool without asking. Return Deny",
        (PromptSubmit, AddContext): "Cursor has no field for it. "
        "Add the context at SessionStart or around a tool",
        (Compacted, TellUser): "Cursor only has an event before a compaction",
        (SubagentStart, AddContext): "Cursor only takes a permission here. "
        "Add the context around a tool",
    },
    tool_names=_ahk_CURSOR_TOOLS.names(),
    searches=_ahk_CURSOR_TOOLS.searches,
    output_keys={},
    parse=_ahk_cursor_parse,
    render=_ahk_cursor_render,
    late_events=("postToolUse",),
)
