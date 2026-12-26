"""Reading and writing the JSON shape that Claude Code and Codex share."""

from __future__ import annotations

import os
import typing

from .agent import _ahk_Decision
from .events import SubagentState

_ahk_BLOCK_EVENTS = ("UserPromptSubmit", "Stop")


def _ahk_text(raw: typing.Mapping[str, typing.Any], key: str) -> str | None:
    value = raw.get(key)
    return value if isinstance(value, str) else None


def _ahk_base_fields(
    agent: str, raw: typing.Mapping[str, typing.Any], without_id: SubagentState
) -> dict[str, typing.Any]:
    """Constructor arguments for the fields of ``Event``.

    ``without_id`` is what a missing ``agent_id`` means for this payload.
    """
    subagent_id = _ahk_text(raw, "agent_id")
    return {
        "agent": agent,
        "session_id": _ahk_text(raw, "session_id"),
        "cwd": _ahk_text(raw, "cwd") or os.getcwd(),
        "subagent": "yes" if subagent_id else without_id,
        "subagent_id": subagent_id,
        "raw": raw,
    }


def _ahk_render_shared(event_name: str, decision: _ahk_Decision) -> dict[str, typing.Any]:
    if event_name in _ahk_BLOCK_EVENTS:
        reason = decision.deny if decision.deny is not None else decision.keep_going
        if reason is not None:
            return {"decision": "block", "reason": reason}
    specific: dict[str, typing.Any] = {"hookEventName": event_name}
    if decision.deny is not None:
        specific["permissionDecision"] = "deny"
        specific["permissionDecisionReason"] = decision.deny
    elif decision.ask is not None:
        specific["permissionDecision"] = "ask"
        specific["permissionDecisionReason"] = decision.ask
    if decision.contexts:
        specific["additionalContext"] = "\n\n".join(decision.contexts)
    return {"hookSpecificOutput": specific}
