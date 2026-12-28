"""Sample payloads per agent, in the shape the agent itself sends."""

from __future__ import annotations

import dataclasses
import json
import typing

from ..agent import Agent
from ..declared import kilo_needs_by_event
from ..events import (
    BeforeTool,
    Compacted,
    PromptSubmit,
    SessionEnd,
    SessionStart,
    Stop,
    SubagentStart,
    SubagentStop,
)
from ..hook import Hook


@dataclasses.dataclass(frozen=True)
class ToolCall:
    name: str
    input: dict[str, typing.Any]


@dataclasses.dataclass(frozen=True)
class HookResult:
    """What the agent would do, read back from the output JSON.

    ``error`` says that the hook failed. Check it: with ``on_error="deny"`` a hook that crashes
    also has a ``deny_reason``.
    """

    output: dict[str, typing.Any] | None
    # Why the tool call or prompt is blocked, or None when it goes through.
    deny_reason: str | None = None
    ask_reason: str | None = None
    context: str | None = None
    # Why the agent keeps working, or None when it stops.
    continue_reason: str | None = None
    # Text only the user sees.
    user_text: str | None = None
    error: str | None = None

    @property
    def no_opinion(self) -> bool:
        """The hook leaves everything to the agent. ``output`` may still be a JSON that says so."""
        answers = (
            self.deny_reason,
            self.ask_reason,
            self.context,
            self.continue_reason,
            self.user_text,
        )
        return all(answer is None for answer in answers)


Payload = dict[str, typing.Any]


class Samples:
    """How one agent writes tool calls and events, and how it reads the output.

    Methods raise ValueError for a tool or an event the agent does not have.
    """

    # The agent's own tool and argument names.
    read_tool: tuple[str, str] = ("", "")
    write_tool: tuple[str, str, str] = ("", "", "")
    edit_tool: tuple[str, str, str, str] = ("", "", "", "")
    shell_tool: tuple[str, str] = ("", "")

    def __init__(self, agent: Agent) -> None:
        self.agent = agent

    def read(self, path: str) -> ToolCall:
        name, key = self.read_tool
        return ToolCall(name, {key: path})

    def write(self, path: str, content: str) -> ToolCall:
        name, key, text = self.write_tool
        return ToolCall(name, {key: path, text: content})

    def edit(self, path: str, old: str, new: str) -> ToolCall:
        name, key, before, after = self.edit_tool
        return ToolCall(name, {key: path, before: old, after: new})

    def shell(self, command: str) -> ToolCall:
        name, key = self.shell_tool
        return ToolCall(name, {key: command})

    def base(self, session_id: str, cwd: str) -> Payload:
        """The fields every payload has."""
        return {"session_id": session_id, "cwd": cwd}

    def declared(self, hook: Hook, payload: Payload) -> Payload:
        """Fields the agent sends only because a function of the hook declares them."""
        return {}

    def event(self, event_type: type) -> Payload:
        names = self.agent.events[event_type]
        if not names:
            raise ValueError(f"{self.agent.name} has no {event_type.__name__} event")
        return {"hook_event_name": names[0]}

    def call(self, call: ToolCall) -> Payload:
        return {"tool_name": call.name, "tool_input": call.input, "tool_use_id": "test-call"}

    def before(self, call: ToolCall) -> Payload:
        return {**self.event(BeforeTool), **self.call(call)}

    def after(self, call: ToolCall, result: object, failed: bool) -> Payload:
        raise NotImplementedError

    def relayed(self) -> Payload | None:
        """The event that delivers the context of BeforeTool, if it is another one."""
        return None

    def session_start(self, source: str) -> Payload:
        return {**self.event(SessionStart), "source": source}

    def session_end(self, reason: str) -> Payload:
        return {**self.event(SessionEnd), "reason": reason}

    def prompt(self, text: str) -> Payload:
        return {**self.event(PromptSubmit), "prompt": text}

    def stop(self, continued: bool) -> Payload:
        return {**self.event(Stop), "stop_hook_active": continued}

    def subagent_start(self, agent_type: str, parent: str) -> Payload:
        """``parent``: the ID of the session that starts the subagent."""
        return {**self.event(SubagentStart), "agent_id": "test-agent", "agent_type": agent_type}

    def subagent_stop(self, agent_type: str, parent: str, continued: bool) -> Payload:
        return {
            **self.event(SubagentStop),
            "agent_id": "test-agent",
            "agent_type": agent_type,
            "stop_hook_active": continued,
        }

    def compacted(self) -> Payload:
        return self.event(Compacted)

    def interpret(self, output: Payload | None, stop: bool) -> HookResult:
        """``stop``: the output answers a Stop or SubagentStop event."""
        raise NotImplementedError


class ClaudeSamples(Samples):
    read_tool = ("Read", "file_path")
    write_tool = ("Write", "file_path", "content")
    edit_tool = ("Edit", "file_path", "old_string", "new_string")
    shell_tool = ("Bash", "command")

    def after(self, call: ToolCall, result: object, failed: bool) -> Payload:
        if failed:
            error = {"error": str(result), "is_interrupt": False}
            return {"hook_event_name": "PostToolUseFailure", **self.call(call), **error}
        return {
            "hook_event_name": "PostToolUse",
            **self.call(call),
            "tool_response": result,
        }

    def compacted(self) -> Payload:
        # A session that starts again after the compaction.
        return self.session_start("compact")

    def interpret(self, output: Payload | None, stop: bool) -> HookResult:
        data = output or {}
        specific = data.get("hookSpecificOutput") or {}
        decision = specific.get("permissionDecision")
        reason = specific.get("permissionDecisionReason")
        blocked = data.get("reason") if data.get("decision") == "block" else None
        return HookResult(
            output,
            deny_reason=reason if decision == "deny" else (None if stop else blocked),
            ask_reason=reason if decision == "ask" else None,
            context=specific.get("additionalContext"),
            continue_reason=blocked if stop else None,
            user_text=data.get("systemMessage"),
        )


class CodexSamples(ClaudeSamples):
    def read(self, path: str) -> ToolCall:
        raise ValueError("Codex has no read tool; test with shell('cat ...') instead")

    def write(self, path: str, content: str) -> ToolCall:
        body = "".join(f"+{line}\n" for line in content.splitlines())
        return self._patch(f"*** Add File: {path}\n{body}")

    def edit(self, path: str, old: str, new: str) -> ToolCall:
        removed = "".join(f"-{line}\n" for line in old.splitlines())
        added = "".join(f"+{line}\n" for line in new.splitlines())
        return self._patch(f"*** Update File: {path}\n@@\n{removed}{added}")

    def after(self, call: ToolCall, result: object, failed: bool) -> Payload:
        if failed and call.name.startswith("mcp__"):
            result = {"content": [{"type": "text", "text": str(result)}], "isError": True}
        # A failed shell command arrives like a successful one.
        return super().after(call, result, failed=False)

    def compacted(self) -> Payload:
        return {**self.event(Compacted), "trigger": "auto"}

    @staticmethod
    def _patch(body: str) -> ToolCall:
        return ToolCall("apply_patch", {"command": f"*** Begin Patch\n{body}*** End Patch\n"})


class CursorSamples(Samples):
    read_tool = ("Read", "path")
    write_tool = ("Write", "path", "contents")
    edit_tool = ("StrReplace", "path", "old_string", "new_string")
    shell_tool = ("Shell", "command")

    def base(self, session_id: str, cwd: str) -> Payload:
        return {
            "conversation_id": session_id,
            "generation_id": "test-generation",
            "cursor_version": "0.0.0",
            "workspace_roots": [cwd],
        }

    def after(self, call: ToolCall, result: object, failed: bool) -> Payload:
        if failed:
            error = {"error_message": str(result), "failure_type": "error", "is_interrupt": False}
            return {"hook_event_name": "postToolUseFailure", **self.call(call), **error}
        text = result if isinstance(result, str) else json.dumps(result)
        return {"hook_event_name": "postToolUse", **self.call(call), "tool_output": text}

    def session_start(self, source: str) -> Payload:
        # Cursor does not say why the session started.
        return self.event(SessionStart)

    def stop(self, continued: bool) -> Payload:
        return {**self.event(Stop), "status": "completed", "loop_count": int(continued)}

    def subagent_start(self, agent_type: str, parent: str) -> Payload:
        return {
            **self.event(SubagentStart),
            "subagent_id": "test-agent",
            "subagent_type": agent_type,
            "parent_conversation_id": parent,
        }

    def subagent_stop(self, agent_type: str, parent: str, continued: bool) -> Payload:
        # Cursor does not say which subagent it was.
        return {
            **self.event(SubagentStop),
            "subagent_type": agent_type,
            "status": "completed",
            "loop_count": int(continued),
        }

    def interpret(self, output: Payload | None, stop: bool) -> HookResult:
        data = output or {}
        denied = data.get("permission") == "deny" or data.get("continue") is False
        return HookResult(
            output,
            deny_reason=data.get("user_message") if denied else None,
            context=data.get("additional_context"),
            continue_reason=data.get("followup_message"),
        )


class CopilotSamples(Samples):
    read_tool = ("view", "path")
    write_tool = ("create", "path", "file_text")
    edit_tool = ("edit", "path", "old_str", "new_str")
    shell_tool = ("bash", "command")

    def base(self, session_id: str, cwd: str) -> Payload:
        return {"sessionId": session_id, "timestamp": 0, "cwd": cwd}

    def event(self, event_type: type) -> Payload:
        # Copilot does not send the name; still refuse an event it does not have.
        super().event(event_type)
        return {}

    def call(self, call: ToolCall) -> Payload:
        return {"toolName": call.name, "toolArgs": call.input}

    def after(self, call: ToolCall, result: object, failed: bool) -> Payload:
        if failed:
            return {**self.call(call), "error": str(result)}
        content = {"resultType": "success", "textResultForLlm": result}
        return {**self.call(call), "toolResult": content}

    def stop(self, continued: bool) -> Payload:
        return {"stopReason": "end_turn", "stop_hook_active": continued}

    def subagent_start(self, agent_type: str, parent: str) -> Payload:
        return {
            "agentName": agent_type,
            "agentId": "test-agent",
            "agentType": agent_type,
            "parentAgentId": parent,
        }

    def subagent_stop(self, agent_type: str, parent: str, continued: bool) -> Payload:
        return {**self.subagent_start(agent_type, parent), "response": "", **self.stop(continued)}

    def interpret(self, output: Payload | None, stop: bool) -> HookResult:
        data = output or {}
        decision = data.get("permissionDecision")
        reason = data.get("permissionDecisionReason")
        return HookResult(
            output,
            deny_reason=reason if decision == "deny" else None,
            ask_reason=reason if decision == "ask" else None,
            context=data.get("additionalContext"),
            continue_reason=data.get("reason") if data.get("decision") == "block" else None,
        )


class AntigravitySamples(Samples):
    read_tool = ("read_file", "Path")
    write_tool = ("write_file", "Path", "Content")
    edit_tool = ("edit_file", "Path", "Target", "Replacement")
    shell_tool = ("run_command", "CommandLine")

    def base(self, session_id: str, cwd: str) -> Payload:
        return {
            "conversationId": session_id,
            "rootConversationId": session_id,
            "cwd": cwd,
            "workspacePaths": [cwd],
        }

    def event(self, event_type: type) -> Payload:
        return {"hookEventName": super().event(event_type)["hook_event_name"]}

    def call(self, call: ToolCall) -> Payload:
        return {"toolCall": {"name": call.name, "args": call.input, "id": "test-call"}}

    def after(self, call: ToolCall, result: object, failed: bool) -> Payload:
        text = result if isinstance(result, str) else json.dumps(result)
        outcome = {"result": "", "error": text} if failed else {"result": text, "error": ""}
        return {"hookEventName": "PostToolUse", **self.call(call), **outcome}

    def relayed(self) -> Payload:
        return {"hookEventName": "PreInvocation", "invocationNum": 1, "initialNumSteps": 1}

    def session_start(self, source: str) -> Payload:
        # Antigravity does not say why the session started.
        return self.event(SessionStart)

    def stop(self, continued: bool) -> Payload:
        return {
            **self.event(Stop),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": continued,
            "fullyIdle": True,
        }

    def interpret(self, output: Payload | None, stop: bool) -> HookResult:
        data = output or {}
        decision, reason = data.get("decision"), data.get("reason")
        steps = data.get("injectSteps") or []
        return HookResult(
            output,
            deny_reason=reason if decision == "deny" else None,
            ask_reason=reason if decision == "ask" else None,
            context="\n\n".join(s["systemMessage"]["systemMessage"] for s in steps) or None,
            continue_reason=reason if decision == "continue" else None,
        )


class KiloSamples(Samples):
    """What ``kilo/bridge.ts`` sends to Python and does with the answer."""

    read_tool = ("read", "filePath")
    write_tool = ("write", "filePath", "content")
    edit_tool = ("edit", "filePath", "oldString", "newString")
    shell_tool = ("bash", "command")

    def base(self, session_id: str, cwd: str) -> Payload:
        return {
            "session_id": session_id,
            "cwd": cwd,
            "parent_id": None,
            "headless": False,
            "pid": 1,
        }

    def declared(self, hook: Hook, payload: Payload) -> Payload:
        needs = kilo_needs_by_event(hook, self.agent).get(payload.get("hook_event_name", ""), [])
        for key in ("root_session", "last_message"):
            if key in payload and key not in needs:
                raise ValueError(f"Kilo sends {key} only to a function with @kilo_needs({key!r})")
        root = {"id": payload["parent_id"] or payload["session_id"], "cwd": payload["cwd"]}
        values = {"root_session": root, "last_message": None}
        return {need: values[need] for need in needs}

    def after(self, call: ToolCall, result: object, failed: bool) -> Payload:
        if failed and call.name != "bash":
            raise ValueError("Kilo calls no hook for a failed tool")
        # A command that exits with an error is a finished call to Kilo.
        return {
            "hook_event_name": "tool.execute.after",
            **self.call(call),
            "tool_response": result,
        }

    def session_start(self, source: str) -> Payload:
        # The first message of a session stands for its start.
        return {**self.event(SessionStart), "prompt": ""}

    def stop(self, continued: bool) -> Payload:
        return {**self.event(Stop), "properties": {"status": {"type": "idle"}}}

    def interpret(self, output: Payload | None, stop: bool) -> HookResult:
        data = output or {}
        return HookResult(
            output, deny_reason=data.get("deny"), context=data.get("additionalContext")
        )


_SAMPLES: dict[str, type[Samples]] = {
    "claude": ClaudeSamples,
    "codex": CodexSamples,
    "cursor": CursorSamples,
    "copilot": CopilotSamples,
    "antigravity": AntigravitySamples,
    "kilo": KiloSamples,
}


def samples_for(agent: Agent) -> Samples:
    return _SAMPLES[agent.name](agent)
