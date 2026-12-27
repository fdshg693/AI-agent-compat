"""Runs a hook for one agent: read stdin, call the handlers, write at most one JSON.

The exit code is always 0, except for a command (``Hook.command``). What other codes mean differs per agent: 2 lets the call through
on Antigravity, and any other non-zero code denies it on Copilot.
"""

from __future__ import annotations

import dataclasses
import json
import os
import sys
import traceback
import typing

from .agent import Agent, _ahk_Decision, _ahk_Parsed
from .events import AgentEvent, AgentName, BeforeTool, Event, NativeEvent, PromptSubmit, ToolEvent
from .hook import Command, Hook, _ahk_Handler
from .log import _ahk_warn, _ahk_write_log
from .responses import AddContext, AgentResponse, Ask, Continue, Deny, NativeOutput, TellUser

# Codex ignores a denial without a reason.
_ahk_DEFAULT_REASON = "Blocked by a hook that gave no reason."
_ahk_DEFAULT_ASK = "A hook asks for confirmation."
_ahk_DEFAULT_CONTINUE = "A hook asked to continue. Check whether any work is left."
_ahk_DENIABLE: tuple[typing.Type[Event], ...] = (BeforeTool, PromptSubmit)


# handler, whether it is a late one, the event to call it with
_ahk_Call = typing.Tuple[_ahk_Handler, bool, Event]


class _ahk_ResponseError(Exception):
    """A handler returned something this event or agent cannot carry out."""


def _ahk_dump(output: typing.Mapping[str, typing.Any]) -> str:
    # ASCII only, so the console encoding cannot break it.
    return json.dumps(output)


def _ahk_event_for(
    handler: _ahk_Handler, late: bool, parsed: _ahk_Parsed, agent: Agent
) -> Event | None:
    """The event to call the handler with, or None when it is not meant for this one."""
    if not handler.is_for(agent.name):
        return None
    if handler.event_type is NativeEvent:
        return parsed.native if handler.native_name == parsed.native.name else None
    if issubclass(handler.event_type, AgentEvent):
        ours = parsed.native.name in handler.event_type.names
        return handler.event_type._ahk_read(parsed.native) if ours else None
    candidates = (parsed.late,) if late else (parsed.event, parsed.also)
    event = next((e for e in candidates if type(e) is handler.event_type), None)
    if event is None:
        return None
    # Without a tool name the kind is unknown; treat it as ours so on_error applies.
    if not isinstance(event, ToolEvent) or not event.tool_name:
        return event
    if not handler.searches and event.tool_name in agent.searches:
        return None
    return event if handler.tools is None or event.kind in handler.tools else None


def _ahk_check_timing(response: object, late: bool, agent: Agent) -> None:
    """A BeforeTool response that does not fit the moment the handler was given."""
    if late and isinstance(response, (Deny, Ask)):
        raise _ahk_ResponseError(
            f"{agent.name}: the tool has already run, because the function's annotation "
            f"does not say that it returns {type(response).__name__}"
        )
    if not late and agent.late_events and isinstance(response, AddContext):
        raise _ahk_ResponseError(
            f"{agent.name} takes no context before a tool runs; use a separate function "
            "whose annotation is AddContext | None"
        )


def _ahk_merge(
    decision: _ahk_Decision, response: object, event_type: typing.Type[Event], agent: Agent
) -> _ahk_Decision:
    """Add one handler's response. Raises instead of dropping what cannot be sent."""
    if response is None:
        return decision
    kind = type(response)
    if kind not in agent.takes(event_type):
        why = agent.refusal(event_type, kind)
        raise _ahk_ResponseError(
            f"{agent.name}: {event_type.__name__} cannot return {kind.__name__}: {why}"
        )
    if isinstance(response, Deny):
        reason = str(response.reason).strip() or _ahk_DEFAULT_REASON
        return dataclasses.replace(decision, deny=reason)
    if isinstance(response, Ask):
        reason = str(response.reason).strip() or _ahk_DEFAULT_ASK
        joined = f"{decision.ask}\n{reason}" if decision.ask else reason
        return dataclasses.replace(decision, ask=joined)
    if isinstance(response, Continue):
        reason = str(response.reason).strip() or _ahk_DEFAULT_CONTINUE
        joined = f"{decision.keep_going}\n{reason}" if decision.keep_going else reason
        return dataclasses.replace(decision, keep_going=joined)
    if isinstance(response, AddContext):
        text = str(response.text)
        if not text.strip():
            return decision
        return dataclasses.replace(decision, contexts=(*decision.contexts, text))
    if isinstance(response, TellUser):
        text = str(response.text)
        if not text.strip():
            return decision
        return dataclasses.replace(decision, notices=(*decision.notices, text))
    if isinstance(response, AgentResponse):
        if any(type(other) is kind for other in decision.own):
            raise _ahk_ResponseError(f"two {kind.__name__} for one event")
        return dataclasses.replace(decision, own=(*decision.own, response))
    raise _ahk_ResponseError(f"unknown response {kind.__name__}")


def _ahk_check_native(
    response: object, event_name: str, agent: Agent
) -> dict[str, typing.Any] | None:
    if response is None:
        return None
    if not isinstance(response, NativeOutput):
        raise _ahk_ResponseError(
            f"a native handler must return NativeOutput or None, not {type(response).__name__}"
        )
    if not agent.native_output:
        raise _ahk_ResponseError(f"{agent.name} takes no output from a native handler")
    output = dict(response.data)
    if event_name in agent.output_keys:
        top, specific = agent.output_keys[event_name]
        inner = output.get("hookSpecificOutput")
        unknown = set(output) - top
        if isinstance(inner, typing.Mapping):
            unknown |= {f"hookSpecificOutput.{key}" for key in set(inner) - specific}
        if unknown:
            raise _ahk_ResponseError(
                f"{agent.name} would discard the whole {event_name} output "
                f"because of these keys: {', '.join(sorted(unknown))}"
            )
    return output or None


def _ahk_deny_on_error(
    hook: Hook, agent: Agent, event: Event | None, event_name: str | None, problem: str
) -> str | None:
    """The denial to send when the hook could not judge, or None to let the call through."""
    if hook.on_error != "deny":
        return None
    if event_name is None:
        # Unreadable input: assume the event this hook exists to deny.
        registered = [h.event_type for h in hook.handlers if h.is_for(agent.name)]
        event_type = next((t for t in _ahk_DENIABLE if t in registered), None)
    else:
        event_type = next((t for t in _ahk_DENIABLE if type(event) is t), None)
    if event_type is None or Deny not in agent.responses.get(event_type, ()):
        return None
    name = event_name or agent.events[event_type][0]
    reason = f"Blocked because the hook '{hook.id}' failed: {problem}"
    return _ahk_dump(agent.render(name, _ahk_Decision(deny=reason)))


def _ahk_process(
    hook: Hook,
    agent: Agent,
    text: str,
    late: typing.AbstractSet[int] = frozenset(),
    problems: list[str] | None = None,
) -> str | None:
    """Payload text in, output JSON (or None for no output) out. Never raises.

    What went wrong is added to ``problems``, for the test helper.
    """
    record: dict[str, object] = {"agent": agent.name}
    event: Event | None = None
    name: str | None = None
    problems = [] if problems is None else problems
    output: str | None = None
    try:
        raw = json.loads(text)
        if not isinstance(raw, dict):
            raise ValueError("the payload is not a JSON object")
        parsed = agent.parse(raw)
        event, name = parsed.event, parsed.native.name
        record["event"] = name
        if isinstance(event, ToolEvent):
            record["tool"] = event.tool_name
        calls: list[_ahk_Call] = []
        for index, handler in enumerate(hook.handlers):
            target = _ahk_event_for(handler, index in late, parsed, agent)
            if target is not None:
                calls.append((handler, index in late, target))
        record["handlers"] = len(calls)
        output = _ahk_call(hook.id, calls, parsed, agent, problems, record)
    except Exception as error:
        problems.append(f"{type(error).__name__}: {error}")
        record["traceback"] = traceback.format_exc()
    if problems:
        record["problems"] = problems
        for problem in problems:
            _ahk_warn(hook.id, problem)
        # A denial a handler did reach wins over the failure of another one.
        if not record.get("denied"):
            output = _ahk_deny_on_error(hook, agent, event, name, "; ".join(problems)) or output
    record["output"] = output is not None
    _ahk_write_log(hook.id, record)
    if output is None and (name or "") in agent.silence:
        return _ahk_dump(agent.silence[name or ""])
    return output


def _ahk_call(
    hook_id: str,
    calls: list[_ahk_Call],
    parsed: _ahk_Parsed,
    agent: Agent,
    problems: list[str],
    record: dict[str, object],
) -> str | None:
    decision = _ahk_Decision()
    native: dict[str, typing.Any] | None = None
    if parsed.problems:
        # Something a judgement needs is missing, so these handlers could only guess. The
        # others still run: a hook that counts or records calls must not miss any.
        blocked = [call for call in calls if call[0].event_type in _ahk_DENIABLE]
        if blocked:
            problems.extend(parsed.problems)
            calls = [call for call in calls if call not in blocked]
    for handler, late, event in calls:
        try:
            if handler.event_type is NativeEvent:
                result = _ahk_check_native(handler.function(event), parsed.native.name, agent)
                if result is not None and native is not None:
                    raise _ahk_ResponseError("two native handlers returned output for one event")
                native = native if result is None else result
            else:
                answer = handler.function(event)
                # Merged one by one, so a denial survives a failure of the response after it.
                for response in answer if isinstance(answer, tuple) else (answer,):
                    if handler.event_type is BeforeTool:
                        _ahk_check_timing(response, late, agent)
                    decision = _ahk_merge(decision, response, handler.event_type, agent)
        except (Exception, SystemExit) as error:
            problems.append(f"{type(error).__name__}: {error}")
            record["traceback"] = traceback.format_exc()
        if decision.deny is not None:
            # Nothing a later handler says can change a denial.
            record["denied"] = True
            break
    if decision.deny is not None:
        decision = _ahk_Decision(deny=decision.deny)
    if agent.relay is not None:
        try:
            decision = agent.relay(hook_id, parsed, decision)
        except (OSError, ValueError) as error:
            problems.append(f"the context was lost: {type(error).__name__}: {error}")
            decision = dataclasses.replace(decision, contexts=())
    if native is not None:
        if decision.empty:
            return _ahk_dump(native)
        problems.append("a native output was dropped: another handler answered the same event")
    return None if decision.empty else _ahk_dump(agent.render(parsed.native.name, decision))


def _ahk_take_stdout() -> typing.Callable[[str], None]:
    """Point stdout at stderr for good; return a function that writes to the real one.

    One stray ``print`` (or a child process's output) next to the JSON breaks it. This works
    on the file descriptor so that child processes are covered too.
    """
    original = sys.stdout
    try:
        original.flush()
        real = os.dup(1)
        os.dup2(2, 1)
    except (OSError, ValueError, AttributeError):
        sys.stdout = sys.stderr

        def write_text(text: str) -> None:
            original.write(text)
            original.flush()

        return write_text

    def write_descriptor(text: str) -> None:
        with os.fdopen(real, "w", encoding="utf-8", newline="") as file:
            file.write(text)

    return write_descriptor


def _ahk_run_command(hook: Hook, agent: Agent, argv: typing.Sequence[str]) -> int | None:
    """The exit code of the command that ``argv`` names, or None when it names none."""
    function = hook.commands.get(argv[0]) if argv else None
    if function is None:
        return None
    name = typing.cast(AgentName, agent.name)
    return function(Command(agent=name, args=tuple(argv[1:]))) or 0


def run_hook(hook: Hook, agent: Agent, *, late: typing.AbstractSet[int] = frozenset()) -> int:
    """Handle one invocation. Use as ``sys.exit(run_hook(hook, CLAUDE))``.

    Returns 0, or the exit code of a command when the arguments name one.

    ``late`` holds the positions of the handlers that run at ``agent.late_events``. The build
    works them out from the return annotations, so that a hook need not evaluate them.
    """
    if hook.commands:
        # The build's excepthook hides failures from the agent; a command must show its own.
        guard, sys.excepthook = sys.excepthook, sys.__excepthook__
        code = _ahk_run_command(hook, agent, sys.argv[1:])
        if code is not None:
            return code
        sys.excepthook = guard
    write = _ahk_take_stdout()
    try:
        # Bytes, because Windows may decode stdin with a legacy code page.
        text = sys.stdin.buffer.read().decode("utf-8-sig")
    except Exception as error:
        _ahk_warn(hook.id, f"cannot read stdin: {error}")
        text = ""
    output = _ahk_process(hook, agent, text, late)
    if output is not None:
        try:
            write(output)
        except (OSError, ValueError) as error:
            _ahk_warn(hook.id, f"cannot write the output: {error}")
    return 0
