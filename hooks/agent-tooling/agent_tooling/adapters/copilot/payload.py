"""Shared payload reading for the GitHub Copilot adapters.

Copilot sends two payload shapes depending on how the event was registered.
A camelCase event name (``sessionStart``) gets camelCase fields (``sessionId``,
``timestamp`` in epoch milliseconds, ``cwd``, ``toolName``, ``toolArgs``) and,
for most events, **no event name at all**, so the event is inferred from the
event-specific fields. A PascalCase alias (``SessionStart``) gets Claude-style
snake_case fields with ``hook_event_name``. ``notification`` always carries
``hook_event_name: "Notification"`` and ``permissionRequest`` carries
``hookName``.

Events raised inside a subagent carry ``agentId`` / ``parentAgentId`` (or the
snake_case forms), and their ``sessionId`` is the subagent's id.
"""

# PascalCase の別名（と hook_event_name の値）→ camelCase のイベント名
PASCAL_EVENTS = {
    "SessionStart": "sessionStart",
    "SessionEnd": "sessionEnd",
    "UserPromptSubmit": "userPromptSubmitted",
    "PreToolUse": "preToolUse",
    "PostToolUse": "postToolUse",
    "PostToolUseFailure": "postToolUseFailure",
    "PermissionRequest": "permissionRequest",
    "Stop": "agentStop",
    "SubagentStart": "subagentStart",
    "SubagentStop": "subagentStop",
    "ErrorOccurred": "errorOccurred",
    "PreCompact": "preCompact",
    "Notification": "notification",
}


def _payload_text(value) -> str:
    return value if isinstance(value, str) else ""


def copilot_event(payload: dict) -> str:
    """camelCase のイベント名。名前が無ければフィールドの形から決める（不明なら空）。"""
    for key in ("hook_event_name", "hookEventName", "hookName"):
        name = _payload_text(payload.get(key))
        if name:
            return PASCAL_EVENTS.get(name, name)
    if "notification_type" in payload:
        return "notification"
    if "toolName" in payload:
        if "toolResult" in payload:
            return "postToolUse"
        if "error" in payload:
            return "postToolUseFailure"
        if "toolInput" in payload:
            return "permissionRequest"
        return "preToolUse"
    if "stopReason" in payload:
        # subagentStop にはサブエージェントの名前と応答が付く
        if "agentName" in payload or "response" in payload:
            return "subagentStop"
        return "agentStop"
    if "agentName" in payload:
        return "subagentStart"
    if "errorContext" in payload:
        return "errorOccurred"
    if "trigger" in payload:
        return "preCompact"
    if "transformedPrompt" in payload:
        return "userPromptTransformed"
    if "prompt" in payload:
        return "userPromptSubmitted"
    if "reason" in payload:
        return "sessionEnd"
    if "source" in payload:
        return "sessionStart"
    return ""


def copilot_session_id(payload: dict) -> str:
    return _payload_text(payload.get("sessionId")) or _payload_text(payload.get("session_id"))


def copilot_parent_id(payload: dict) -> str:
    return _payload_text(payload.get("parentAgentId")) or _payload_text(
        payload.get("parent_agent_id")
    )


def is_subagent(payload: dict) -> bool:
    """サブエージェントの中で起きたイベントか。"""
    return bool(
        copilot_parent_id(payload)
        or _payload_text(payload.get("agentId"))
        or _payload_text(payload.get("agent_id"))
    )
