"""Kilo Code: the JSON of ``bridge.ts`` -> common event, decision -> JSON for ``bridge.ts``.

Kilo loads TypeScript plugins only. The build writes one next to the hook; it calls Python and
carries out the answer, so both ends of this contract are in this folder.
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
    SubagentState,
    SubagentStop,
)
from ..payload import _ahk_first_question, _ahk_text
from ..responses import AddContext, Ask, Continue, Deny, TellUser
from ..tools import _ahk_tool_fields, _ahk_ToolTable
from .session import _ahk_kilo_needed

_ahk_KILO_TOOLS = _ahk_ToolTable(
    files={
        "read": ("read", ("filePath",)),
        "glob": ("read", ("path",)),
        "grep": ("read", ("path",)),
        "write": ("write", ("filePath",)),
        "edit": ("write", ("filePath",)),
    },
    searches=("glob", "grep"),
    patches={"apply_patch": "patchText"},
    shells=("bash",),
    shell_cwd_key="workdir",
)


def _ahk_kilo_parse(raw: typing.Mapping[str, typing.Any]) -> _ahk_Parsed:
    name = _ahk_text(raw, "hook_event_name")
    if not name:
        raise ValueError("the payload has no hook_event_name")
    session_id = _ahk_text(raw, "session_id")
    # The bridge leaves parent_id out when it could not read the session.
    subagent: SubagentState = "unknown"
    if "parent_id" in raw:
        subagent = "yes" if raw["parent_id"] else "no"
    base: dict[str, typing.Any] = {
        "agent": "kilo",
        "session_id": session_id,
        "cwd": _ahk_text(raw, "cwd") or os.getcwd(),
        "subagent": subagent,
        "subagent_id": session_id if subagent == "yes" else None,
        "parent_session_id": _ahk_text(raw, "parent_id"),
        "folders": (),
        "transcript_path": None,
        "raw": raw,
    }
    event: Event | None = None
    late: BeforeTool | None = None
    problems: tuple[str, ...] = ()
    if name == "session.first_message":
        event = SessionStart(**base, source=None)
    elif name == "chat.message":
        prompt = _ahk_text(raw, "prompt")
        problems = () if prompt is not None else ("the payload has no prompt",)
        event = PromptSubmit(**base, prompt=prompt or "")
    elif name in ("tool.execute.before", "tool.execute.after"):
        fields, problems = _ahk_tool_fields(
            _ahk_KILO_TOOLS,
            raw.get("tool_name"),
            raw.get("tool_input"),
            raw.get("tool_use_id"),
            base["cwd"],
        )
        call = BeforeTool(**base, **fields)
        if name == "tool.execute.before":
            event = call
        else:
            late = call
            # Kilo calls no hook for a failed tool, but a command that failed is a success to it.
            event = AfterTool(
                **base,
                **fields,
                outcome="unknown" if fields["kind"] == "shell" else "succeeded",
                result=raw.get("tool_response"),
                error=None,
            )
    elif name == "session.status.idle":
        # Read late: only a function that uses it has to declare it.
        event = Stop(
            **base,
            continued=False,
            _ahk_reply=lambda: (
                _ahk_text({"text": _ahk_kilo_needed(raw, "last_message")}, "text") or None
            ),
        )
    elif name == "session.compacted":
        event = Compacted(**base)
    elif name == "question.asked":
        text = _ahk_first_question(raw.get("properties"), ("question", "header"))
        event = Question(**base, text=text)
    elif name == "permission.asked":
        properties = raw.get("properties")
        asked = properties if isinstance(properties, dict) else {}
        patterns = asked.get("patterns")
        event = PermissionRequest(
            **base,
            tool_name=_ahk_text(asked, "permission"),
            target=" ".join(p for p in patterns if isinstance(p, str)) or None
            if isinstance(patterns, list)
            else None,
            message=None,
        )
    return _ahk_Parsed(NativeEvent(**base, name=name), event, problems, late)


def _ahk_kilo_render(event_name: str, decision: _ahk_Decision) -> dict[str, typing.Any]:
    if decision.deny is not None:
        return {"deny": decision.deny}
    return {"additionalContext": "\n\n".join(decision.contexts)}


_ahk_KILO_NO_SUBAGENT = "Kilo has no event for a subagent"

KILO = Agent(
    name="kilo",
    # Names the bridge sends. The first and the last are its own; the rest are Kilo's.
    events={
        SessionStart: ("session.first_message",),
        SessionEnd: (),
        PromptSubmit: ("chat.message",),
        BeforeTool: ("tool.execute.before",),
        AfterTool: ("tool.execute.after",),
        Stop: ("session.status.idle",),
        SubagentStart: (),
        SubagentStop: (),
        Compacted: ("session.compacted",),
        Question: ("question.asked",),
        PermissionRequest: ("permission.asked",),
    },
    responses={
        SessionStart: (AddContext,),
        SessionEnd: (),
        PromptSubmit: (AddContext,),
        BeforeTool: (Deny, AddContext),
        AfterTool: (AddContext,),
        Stop: (),
        SubagentStart: (),
        SubagentStop: (),
        Compacted: (),
    },
    unsupported={
        **{
            pair: _ahk_KILO_NO_SUBAGENT
            for pair in (
                (SubagentStart, AddContext),
                (SubagentStart, TellUser),
                (SubagentStop, Continue),
                (SubagentStop, TellUser),
            )
        },
        **{
            (event, TellUser): "a Kilo plugin has no text that only the user sees"
            for event in (SessionStart, PromptSubmit, BeforeTool, AfterTool, Stop, Compacted)
        },
        (BeforeTool, Ask): "a Kilo plugin cannot ask. Return Deny, "
        "or leave the confirmation to Kilo's permission settings",
        (PromptSubmit, Deny): "Kilo has no answer that rejects a prompt",
        (Stop, Continue): "Kilo takes no answer when a session becomes idle",
    },
    tool_names=_ahk_KILO_TOOLS.names(),
    searches=_ahk_KILO_TOOLS.searches,
    output_keys={},
    parse=_ahk_kilo_parse,
    render=_ahk_kilo_render,
    # Kilo drops what a plugin says before a tool, and calls nothing after one that failed.
    # Running late, a function never takes context for delivered that was not.
    late_events=("tool.execute.after",),
    native_output=False,
)
