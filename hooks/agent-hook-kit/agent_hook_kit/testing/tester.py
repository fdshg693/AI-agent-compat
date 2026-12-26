"""``HookTester``: run a hook in-process with an agent's payload and read what comes out."""

from __future__ import annotations

import dataclasses
import json
import os
import typing

from ..agent import Agent
from ..events import BeforeTool, PromptSubmit, SessionEnd, SessionStart, Stop
from ..hook import Hook
from ..runtime import _ahk_process
from .samples import ToolCall, samples_for


@dataclasses.dataclass(frozen=True)
class HookResult:
    """What the agent would do, read back from the output JSON.

    A handler's exception does not reach the test; look at stderr (``capsys``) for it.
    """

    output: dict[str, typing.Any] | None
    # True for the result of a Stop event, where "block" means "continue".
    _stops: bool = False

    @property
    def _specific(self) -> dict[str, typing.Any]:
        return (self.output or {}).get("hookSpecificOutput") or {}

    @property
    def deny_reason(self) -> str | None:
        """Why the tool call or prompt is blocked, or None when it goes through."""
        if self._specific.get("permissionDecision") == "deny":
            return typing.cast(str, self._specific["permissionDecisionReason"])
        return None if self._stops else self._block_reason

    @property
    def ask_reason(self) -> str | None:
        if self._specific.get("permissionDecision") == "ask":
            return typing.cast(str, self._specific["permissionDecisionReason"])
        return None

    @property
    def context(self) -> str | None:
        return typing.cast("str | None", self._specific.get("additionalContext"))

    @property
    def continue_reason(self) -> str | None:
        """Why the agent keeps working, or None when it stops."""
        return self._block_reason if self._stops else None

    @property
    def _block_reason(self) -> str | None:
        output = self.output or {}
        return output.get("reason") if output.get("decision") == "block" else None


class HookTester:
    """Build one per hook and agent. Relative paths in tool calls are left as given."""

    def __init__(self, hook: Hook, agent: Agent, *, cwd: str | os.PathLike[str]) -> None:
        self.hook = hook
        self.agent = agent
        self.cwd = os.fspath(cwd)
        self.samples = samples_for(agent)

    def before(self, call: ToolCall, **extra: object) -> HookResult:
        return self.send({**self._event(BeforeTool), **self._tool_fields(call), **extra})

    def after(
        self, call: ToolCall, result: object = "", *, failed: bool = False, **extra: object
    ) -> HookResult:
        return self.send(
            {**self._tool_fields(call), **self.samples.after(call, result, failed), **extra}
        )

    def session_start(self, source: str = "startup", **extra: object) -> HookResult:
        return self.send({**self._event(SessionStart), "source": source, **extra})

    def session_end(self, reason: str = "other", **extra: object) -> HookResult:
        return self.send({**self._event(SessionEnd), "reason": reason, **extra})

    def prompt(self, text: str, **extra: object) -> HookResult:
        return self.send({**self._event(PromptSubmit), "prompt": text, **extra})

    def stop(self, *, continued: bool = False, **extra: object) -> HookResult:
        return self.send({**self._event(Stop), "stop_hook_active": continued, **extra})

    def send(self, payload: typing.Mapping[str, object]) -> HookResult:
        """Send a payload; ``session_id`` and ``cwd`` are filled in when missing."""
        full = {"session_id": "test-session", "cwd": self.cwd, **payload}
        stop = full.get("hook_event_name") in self.agent.events[Stop]
        return self._run(json.dumps(full), stop)

    def send_text(self, text: str) -> HookResult:
        """Send stdin as is, to test unreadable input."""
        return self._run(text, stop=False)

    def _run(self, text: str, stop: bool) -> HookResult:
        output = _ahk_process(self.hook, self.agent, text)
        return HookResult(None if output is None else json.loads(output), _stops=stop)

    def _event(self, event_type: type) -> dict[str, object]:
        return {"hook_event_name": self.agent.events[event_type][0]}

    @staticmethod
    def _tool_fields(call: ToolCall) -> dict[str, object]:
        return {"tool_name": call.name, "tool_input": call.input, "tool_use_id": "test-call"}
