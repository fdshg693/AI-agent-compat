"""``HookTester``: run a hook in-process with an agent's payload and read what comes out."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import shutil
import tempfile
import typing
import uuid
import weakref

from ..agent import Agent
from ..declared import late_handlers
from ..events import BeforeTool, NativeEvent, Stop, SubagentStop
from ..hook import Hook
from ..runtime import _ahk_process, _ahk_run_command
from ..state import _ahk_STATE_VARIABLE
from .samples import HookResult, Payload, ToolCall, samples_for


class Step(typing.NamedTuple):
    """One payload, and the positions of the hook's functions it is meant for."""

    payload: Payload
    handlers: frozenset[int]


class HookTester:
    """Build one per hook and agent. Relative paths in tool calls are left as given."""

    def __init__(self, hook: Hook, agent: Agent, *, cwd: str | os.PathLike[str]) -> None:
        self.hook = hook
        self.agent = agent
        self.cwd = os.fspath(cwd)
        self.samples = samples_for(agent)
        # Unique, because some hooks (and the Antigravity adapter) keep files per session.
        self.session_id = f"test-{uuid.uuid4().hex}"
        # Where ``Once`` keeps its records while this tester runs the hook.
        self.state_folder = tempfile.mkdtemp(prefix="agent-hook-kit-test-")
        weakref.finalize(self, shutil.rmtree, self.state_folder, ignore_errors=True)

    def before(self, call: ToolCall, **extra: object) -> HookResult:
        """Everything the ``before_tool`` functions do about one call.

        On Cursor, Copilot and Kilo the ones that only add context run after the tool, and on
        Antigravity the context arrives with the next model call. Those steps are included.
        """
        result = HookResult(None)
        for step in self.before_steps(call, **extra):
            following = self._run(json.dumps(step.payload), step.handlers, stop=False)
            silent = following.no_opinion and result.output is not None
            result = HookResult(
                result.output if silent else following.output,
                deny_reason=following.deny_reason or result.deny_reason,
                ask_reason=following.ask_reason or result.ask_reason,
                context=following.context or result.context,
                user_text=following.user_text or result.user_text,
                error=following.error or result.error,
            )
            if result.deny_reason is not None:
                break
        return result

    def before_steps(self, call: ToolCall, **extra: object) -> list[Step]:
        """The payloads the agent sends for one call, as far as before_tool functions go."""
        late = late_handlers(self.hook, self.agent)
        early = frozenset(
            index
            for index, handler in enumerate(self.hook.handlers)
            if handler.event_type in (BeforeTool, NativeEvent) and index not in late
        )
        steps = []
        if early or not late:
            steps.append(Step(self.full({**self.samples.before(call), **extra}), early))
        if late:
            payload = self.samples.after(call, "", failed=False)
            steps.append(Step(self.full({**payload, **extra}), late))
        relayed = self.samples.relayed()
        if relayed is not None:
            steps.append(Step(self.full(relayed), frozenset()))
        return steps

    def after(
        self, call: ToolCall, result: object = "", *, failed: bool = False, **extra: object
    ) -> HookResult:
        """What the ``after_tool`` functions do. ``before`` covers the ``before_tool`` ones."""
        payload = self.full({**self.samples.after(call, result, failed), **extra})
        handlers = self._all - late_handlers(self.hook, self.agent)
        return self._run(json.dumps(payload), handlers, stop=False)

    def session_start(self, source: str = "startup", **extra: object) -> HookResult:
        return self.send({**self.samples.session_start(source), **extra})

    def session_end(self, reason: str = "other", **extra: object) -> HookResult:
        return self.send({**self.samples.session_end(reason), **extra})

    def prompt(self, text: str, **extra: object) -> HookResult:
        return self.send({**self.samples.prompt(text), **extra})

    def stop(self, *, continued: bool = False, **extra: object) -> HookResult:
        payload = self.full({**self.samples.stop(continued), **extra})
        return self._run(json.dumps(payload), self._all, stop=True)

    def subagent_start(self, agent_type: str = "test-type", **extra: object) -> HookResult:
        return self.send({**self.samples.subagent_start(agent_type, self.session_id), **extra})

    def subagent_stop(
        self, agent_type: str = "test-type", *, continued: bool = False, **extra: object
    ) -> HookResult:
        payload = self.samples.subagent_stop(agent_type, self.session_id, continued)
        return self._run(json.dumps(self.full({**payload, **extra})), self._all, stop=True)

    def compacted(self, **extra: object) -> HookResult:
        """On Claude Code this is a session start, so ``session_start`` functions run as well."""
        return self.send({**self.samples.compacted(), **extra})

    def command(self, name: str, *args: str) -> int:
        """Run a command of the hook; return its exit code. Exceptions and stdout are the test's."""
        with self._own_state():
            code = _ahk_run_command(self.hook, self.agent, (name, *args))
        if code is None:
            raise ValueError(f"{self.hook.id} has no command {name!r}")
        return code

    def send(self, payload: typing.Mapping[str, object]) -> HookResult:
        """Send a payload; the session and the folder are filled in when missing."""
        stops = (*self.agent.events[Stop], *self.agent.events[SubagentStop])
        stop = payload.get("hook_event_name") in stops
        return self._run(json.dumps(self.full(payload)), self._all, stop)

    def send_text(self, text: str) -> HookResult:
        """Send stdin as is, to test unreadable input."""
        return self._run(text, self._all, stop=False)

    @property
    def _all(self) -> frozenset[int]:
        return frozenset(range(len(self.hook.handlers)))

    def full(self, payload: typing.Mapping[str, object]) -> Payload:
        """The payload with the fields the agent adds to every event."""
        whole = {**self.samples.base(self.session_id, self.cwd), **payload}
        return {**self.samples.declared(self.hook, whole), **whole}

    def _run(self, text: str, handlers: frozenset[int], stop: bool) -> HookResult:
        """Run only ``handlers``, so that a test sees one kind of function at a time."""
        positions = sorted(handlers)
        hook = Hook(self.hook.id, on_error=self.hook.on_error)
        hook._handlers = [self.hook.handlers[index] for index in positions]
        every_late = late_handlers(self.hook, self.agent)
        late = {new for new, index in enumerate(positions) if index in every_late}
        problems: list[str] = []
        with self._own_state():
            output = _ahk_process(hook, self.agent, text, late, problems)
        result = self.samples.interpret(None if output is None else json.loads(output), stop)
        return dataclasses.replace(result, error="; ".join(problems) or None)

    @contextlib.contextmanager
    def _own_state(self) -> typing.Iterator[None]:
        before = os.environ.get(_ahk_STATE_VARIABLE)
        os.environ[_ahk_STATE_VARIABLE] = self.state_folder
        try:
            yield
        finally:
            if before is None:
                os.environ.pop(_ahk_STATE_VARIABLE, None)
            else:
                os.environ[_ahk_STATE_VARIABLE] = before
