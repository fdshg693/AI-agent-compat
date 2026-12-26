"""GitHub Copilot (camelCase registrations): payload -> common event, decision -> output.

Copilot leaves the event's name out of most of these payloads, so it is told from the keys.
"""

from __future__ import annotations

import json
import os
import typing

from ..agent import Agent, _ahk_Decision, _ahk_Parsed
from ..events import (
    AfterTool,
    BeforeTool,
    Event,
    NativeEvent,
    PromptSubmit,
    SessionEnd,
    SessionStart,
    Stop,
)
from ..payload import _ahk_text
from ..responses import AddContext, Ask, Continue, Deny
from ..tools import _ahk_tool_fields, _ahk_ToolTable

_ahk_COPILOT_PATH = ("path",)
_ahk_COPILOT_TOOLS = _ahk_ToolTable(
    files={
        "view": ("read", _ahk_COPILOT_PATH),
        "grep": ("read", _ahk_COPILOT_PATH),
        "rg": ("read", _ahk_COPILOT_PATH),
        "glob": ("read", _ahk_COPILOT_PATH),
        "create": ("write", _ahk_COPILOT_PATH),
        "edit": ("write", _ahk_COPILOT_PATH),
        "str_replace_editor": ("write", _ahk_COPILOT_PATH),
    },
    searches=("grep", "rg", "glob"),
    patches={"apply_patch": None},
    shells=("bash", "powershell"),
)
# The first key a payload has decides its event. Tool events are told apart below.
_ahk_COPILOT_EVENT_KEYS = (
    ("notification_type", "notification"),
    ("errorContext", "errorOccurred"),
    ("trigger", "preCompact"),
    ("transformedPrompt", "userPromptTransformed"),
    ("prompt", "userPromptSubmitted"),
    ("reason", "sessionEnd"),
    ("source", "sessionStart"),
)


def _ahk_copilot_event_name(raw: typing.Mapping[str, typing.Any]) -> str:
    if "toolName" in raw:
        if "toolResult" in raw:
            return "postToolUse"
        if "error" in raw:
            return "postToolUseFailure"
        return "permissionRequest" if "toolInput" in raw else "preToolUse"
    if "stopReason" in raw:
        child = "agentName" in raw or "response" in raw
        return "subagentStop" if child else "agentStop"
    if "agentName" in raw:
        return "subagentStart"
    for key, name in _ahk_COPILOT_EVENT_KEYS:
        if key in raw:
            return name
    raise ValueError("cannot tell which event the payload is for")


def _ahk_copilot_arguments(value: object) -> object:
    """``toolArgs`` is an object, or JSON text in older versions, or a bare patch."""
    if not isinstance(value, str):
        return value
    try:
        decoded = json.loads(value)
    except ValueError:
        decoded = None
    return decoded if isinstance(decoded, dict) else {"input": value}


def _ahk_copilot_parse(raw: typing.Mapping[str, typing.Any]) -> _ahk_Parsed:
    name = _ahk_copilot_event_name(raw)
    subagent_id = _ahk_text(raw, "agentId")
    base: dict[str, typing.Any] = {
        "agent": "copilot",
        "session_id": _ahk_text(raw, "sessionId"),
        "cwd": _ahk_text(raw, "cwd") or os.getcwd(),
        "subagent": "yes" if subagent_id or _ahk_text(raw, "parentAgentId") else "no",
        "subagent_id": subagent_id,
        "raw": raw,
    }
    event: Event | None = None
    late: BeforeTool | None = None
    problems: tuple[str, ...] = ()
    if name == "sessionStart":
        event = SessionStart(**base, source=_ahk_text(raw, "source"))
    elif name == "sessionEnd":
        event = SessionEnd(**base, reason=_ahk_text(raw, "reason"))
    elif name == "userPromptSubmitted":
        prompt = _ahk_text(raw, "prompt")
        problems = () if prompt is not None else ("the payload has no prompt",)
        event = PromptSubmit(**base, prompt=prompt or "")
    elif name in ("preToolUse", "postToolUse", "postToolUseFailure"):
        fields, problems = _ahk_tool_fields(
            _ahk_COPILOT_TOOLS,
            raw.get("toolName"),
            _ahk_copilot_arguments(raw.get("toolArgs")),
            None,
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
                result=raw.get("toolResult"),
                error=_ahk_text(raw, "error"),
            )
    elif name == "agentStop":
        event = Stop(**base, continued=raw.get("stop_hook_active") is True, last_message=None)
    return _ahk_Parsed(NativeEvent(**base, name=name), event, problems, late)


def _ahk_copilot_render(event_name: str, decision: _ahk_Decision) -> dict[str, typing.Any]:
    if decision.deny is not None:
        return {"permissionDecision": "deny", "permissionDecisionReason": decision.deny}
    if decision.ask is not None:
        return {"permissionDecision": "ask", "permissionDecisionReason": decision.ask}
    if decision.keep_going is not None:
        return {"decision": "block", "reason": decision.keep_going}
    return {"additionalContext": "\n\n".join(decision.contexts)}


COPILOT = Agent(
    name="copilot",
    events={
        SessionStart: ("sessionStart",),
        SessionEnd: ("sessionEnd",),
        PromptSubmit: ("userPromptSubmitted",),
        BeforeTool: ("preToolUse",),
        AfterTool: ("postToolUse", "postToolUseFailure"),
        Stop: ("agentStop",),
    },
    responses={
        SessionStart: (AddContext,),
        SessionEnd: (),
        PromptSubmit: (),
        BeforeTool: (Deny, Ask, AddContext),
        AfterTool: (AddContext,),
        Stop: (Continue,),
    },
    unsupported={
        (PromptSubmit, Deny): "Copilot discards the output of this event",
        (PromptSubmit, AddContext): "Copilot discards the output of this event. "
        "Add the context at SessionStart or around a tool",
    },
    tool_names=_ahk_COPILOT_TOOLS.names(),
    output_keys={},
    parse=_ahk_copilot_parse,
    render=_ahk_copilot_render,
    late_events=("postToolUse",),
)
