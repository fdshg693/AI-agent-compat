#!/usr/bin/env python3
"""GitHub Copilot sessionStart / sessionEnd adapter for the agent-sessions registry.

Register ``sessionStart`` and ``sessionEnd`` (camelCase names) in a Copilot hook
file (``.github/hooks/*.json`` or ``~/.copilot/hooks/*.json``). camelCase
payloads carry no event name, so the event is inferred from the fields
(``source`` on start, ``reason`` on end); PascalCase registrations
(``SessionStart`` with ``hook_event_name`` / ``session_id``) work too.
``source: "resume"`` also starts a session. Events raised inside a subagent
(``agentId`` / ``parentAgentId``) are ignored, so one Copilot session is one
entry. There is no CWD-change event: the CWD recorded at start is kept.

The PID is recorded as unknown: Copilot exposes no PID of its own to hooks,
and the hook's parent is a per-call shell (on Windows often a short-lived
``python.exe`` shim), so walking the process tree would record a process that
exits right away. Sessions whose ``sessionEnd`` never arrives expire by the
registry's ``last_seen`` TTL.

Prints nothing and always exits 0 (``sessionStart`` output may add context;
this scenario injects nothing). Registry dir is ``AGENT_SESSIONS_DIR``.
"""

import contextlib
import json
import sys

from agent_tooling.hooks.scenarios.agent_sessions.registry import apply_event

from .payload import copilot_event, copilot_session_id, is_subagent

AGENT = "copilot"


def handle(payload: dict) -> str:
    """1 イベントをレジストリへ反映し、行った操作（start / end / 空）を返す。"""
    if is_subagent(payload):
        return ""
    session_id = copilot_session_id(payload)
    if not session_id:
        return ""
    event = copilot_event(payload)
    if event == "sessionStart":
        cwd = payload.get("cwd")
        apply_event(
            AGENT,
            "start",
            session_id,
            cwd=cwd if isinstance(cwd, str) and cwd else None,
            pid=0,
            pid_source="unknown",
            hook_event=event,
        )
        return "start"
    if event == "sessionEnd":
        apply_event(AGENT, "end", session_id, hook_event=event)
        return "end"
    return ""


def main():
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        if isinstance(payload, dict):
            handle(payload)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        main()
    sys.exit(0)
