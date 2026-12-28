"""Keep the list of running sessions, one file per session, for ``agent-live``.

Only a start creates an entry, an end removes it, and what happens between them only updates
it. Nothing is said to the agent. ``agent-live`` leaves out entries whose end never arrived. The
folder is ``AGENT_SESSIONS_DIR``; see ``agent_tooling.core.sessions``.
"""

from __future__ import annotations

from agent_hook_kit import BeforeTool, Event, Hook, SessionEnd, SessionStart
from agent_hook_kit.antigravity import AntigravityModelCall, AntigravityStopped
from agent_hook_kit.claude import ClaudeCwdChanged
from agent_hook_kit.kilo import KiloSessionChanged

from agent_tooling.core.sessions import find_agent_pid

from .registry import apply_event

# The event to record. Antigravity and Kilo have no such event and use others, see below.
START_NAMES = {
    "claude": "SessionStart",
    "codex": "SessionStart",
    "cursor": "sessionStart",
    "copilot": "sessionStart",
}

hook = Hook("agent_sessions")


@hook.session_start(agents=("claude", "codex", "cursor", "copilot"))
def started(event: SessionStart) -> None:
    if event.agent != "copilot":
        _start(event, START_NAMES[event.agent])
    elif event.subagent != "yes":
        # Copilot starts hooks from a shell that exits right away, so its process is not known.
        _apply(event, "start", START_NAMES[event.agent], cwd=event.cwd)


@hook.session_end(agents=("claude", "codex", "cursor", "copilot"))
def ended(event: SessionEnd) -> None:
    # In Copilot a subagent has a session of its own, which was not recorded.
    if event.agent != "copilot" or event.subagent != "yes":
        _apply(event, "end")


@hook.on(ClaudeCwdChanged)
def claude_moved(event: ClaudeCwdChanged) -> None:
    _apply(event, "cwd", "CwdChanged", cwd=event.new_cwd or event.cwd)


# --- Antigravity: from the first model call until nothing is left to do ---


@hook.on(AntigravityModelCall)
def antigravity_started(event: AntigravityModelCall) -> None:
    if event.invocation == 0:
        _start(event, "PreInvocation")


@hook.before_tool(tools=("shell",), agents=("antigravity",))
def antigravity_moved(event: BeforeTool) -> None:
    _apply(event, "cwd", "PreToolUse", cwd=event.command_cwd)


@hook.on(AntigravityStopped)
def antigravity_idle(event: AntigravityStopped) -> None:
    if event.fully_idle:
        _apply(event, "end")


# --- Kilo: one process runs every session ---


@hook.on(KiloSessionChanged)
def kilo_changed(event: KiloSessionChanged) -> None:
    name = f"session.{event.change}"
    if event.change == "created":
        cwd = event.directory or event.cwd
        _apply(event, "start", name, cwd=cwd, pid=event.pid or 0, pid_source="host")
    elif event.change == "deleted":
        _apply(event, "end")
    elif event.directory:
        _apply(event, "cwd", name, cwd=event.directory)


def _start(event: Event, name: str) -> None:
    pid, pid_source = find_agent_pid()
    cwd = event.folders[0] if event.folders else event.cwd
    _apply(event, "start", name, cwd=cwd, pid=pid, pid_source=pid_source)


def _apply(
    event: Event,
    action: str,
    name: str | None = None,
    *,
    cwd: str | None = None,
    pid: int = 0,
    pid_source: str = "unknown",
) -> None:
    if event.session_id:
        apply_event(
            event.agent,
            action,
            event.session_id,
            cwd=cwd,
            pid=pid,
            pid_source=pid_source,
            hook_event=name,
        )
