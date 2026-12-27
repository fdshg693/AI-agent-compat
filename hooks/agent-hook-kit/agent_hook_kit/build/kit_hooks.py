"""What the build reads from a ``Hook``: its registrations, its limits, and its entry module."""

from __future__ import annotations

import importlib
import json
import sys
import typing
from pathlib import Path

from ..agent import Agent, _ahk_Decision
from ..declared import (
    adds_context_before_tool,
    declared_responses,
    event_names,
    handler_name,
    late_handlers,
)
from ..events import AgentEvent, BeforeTool, NativeEvent, PromptSubmit
from ..hook import Hook, _ahk_Handler
from ..responses import Deny, NativeOutput
from .errors import BuildError
from .hook_specs import AgentSpec, HookSpec
from .project import KIT_NAME, Project

# agent -> (module, name of its Agent)
KIT_AGENTS = {
    "claude": (f"{KIT_NAME}.claude", "CLAUDE"),
    "codex": (f"{KIT_NAME}.codex", "CODEX"),
    "cursor": (f"{KIT_NAME}.cursor", "CURSOR"),
    "antigravity": (f"{KIT_NAME}.antigravity", "ANTIGRAVITY"),
    "copilot": (f"{KIT_NAME}.copilot", "COPILOT"),
    "kilo": (f"{KIT_NAME}.kilo", "KILO"),
}
# How start_guard finds the event's name, for agents that do not send hook_event_name.
_GUARD_EVENT = {
    "antigravity": '_ahk_guard_payload["hookEventName"]',
    # Only preToolUse can be denied, so nothing else needs a name.
    "copilot": '"" if "toolName" not in _ahk_guard_payload or '
    '{"toolResult", "error", "toolInput"} & set(_ahk_guard_payload) else "preToolUse"',
}


def load_agent(name: str) -> Agent:
    if name not in KIT_AGENTS:
        raise BuildError(
            f"agent-hook-kit cannot build for {name}; it knows {', '.join(KIT_AGENTS)}"
        )
    module, constant = KIT_AGENTS[name]
    return typing.cast(Agent, getattr(importlib.import_module(module), constant))


def _forget_other_copies(package_root: Path) -> None:
    """Drop modules of the same name that were imported from another folder."""
    name = package_root.name
    loaded = sys.modules.get(name)
    if loaded is None or str(package_root) in [str(Path(p)) for p in loaded.__path__]:
        return
    for key in [key for key in sys.modules if key == name or key.startswith(f"{name}.")]:
        del sys.modules[key]


def load_hook(project: Project, spec: HookSpec) -> Hook:
    """Import the hook's module. This runs its top-level code."""
    if spec.module.split(".")[0] != project.package.name:
        raise BuildError(f"{spec.id}: module must be inside {project.package.name}: {spec.module}")
    parent = str(project.package.root.parent)
    if sys.path[0] != parent:
        sys.path.insert(0, parent)
    _forget_other_copies(project.package.root)
    try:
        module = importlib.import_module(spec.module)
    except (Exception, SystemExit) as exc:
        raise BuildError(
            f"{spec.id}: cannot import {spec.module}: {type(exc).__name__}: {exc}"
        ) from exc
    hook = getattr(module, "hook", None)
    if not isinstance(hook, Hook):
        raise BuildError(f"{spec.id}: {spec.module} must define: hook = Hook({spec.id!r})")
    if hook.id != spec.id:
        raise BuildError(f"{spec.id}: the Hook's id is {hook.id!r}; use the id of hook.yaml")
    if not hook.handlers:
        raise BuildError(f"{spec.id}: the hook has no handlers")
    return hook


def _declared(handler: _ahk_Handler) -> list[type]:
    try:
        return declared_responses(handler)
    except ValueError as exc:
        raise BuildError(str(exc)) from exc


def late_positions(hook: Hook, agent: Agent) -> frozenset[int]:
    try:
        return late_handlers(hook, agent)
    except ValueError as exc:
        raise BuildError(f"{hook.id}: {exc}") from exc


def _check_responses(handler: _ahk_Handler, agent: Agent, hook_id: str) -> None:
    for response in _declared(handler):
        if handler.event_type is NativeEvent:
            supported: tuple[type, ...] = (NativeOutput,) if agent.native_output else ()
        else:
            supported = agent.takes(handler.event_type)
        if response in supported:
            continue
        why = agent.refusal(handler.event_type, response)
        raise BuildError(
            f"{hook_id}: {handler_name(handler)} cannot return "
            f"{getattr(response, '__name__', response)} for {handler.event_type.__name__} "
            f"on {agent.name}: {why}"
        )


def _derive_events(
    hook: Hook,
    handlers: list[_ahk_Handler],
    spec: AgentSpec,
    agent: Agent,
    warnings: list[str],
) -> dict[str, dict[str, None] | None]:
    """Event name -> tool names in the matcher; None: every call."""
    registered = {r["event"] for r in spec.registrations}
    late = {hook.handlers[index] for index in late_positions(hook, agent)}
    events: dict[str, dict[str, None] | None] = {}
    for handler in handlers:
        tools: dict[str, None] | None = None
        names = event_names(handler, handler in late, agent)
        if handler.native_name is None and not issubclass(handler.event_type, AgentEvent):
            if not names:
                warnings.append(
                    f"{hook.id}: {agent.name} never calls {handler_name(handler)}: "
                    f"it has no {handler.event_type.__name__} event"
                )
            if handler.event_type in agent.matchers:
                tools = dict.fromkeys(agent.matchers[handler.event_type])
            # The names of "other" tools are not known, so that kind needs every call.
            if handler.tools is not None and "other" not in handler.tools:
                kinds = handler.tools
                skipped = () if handler.searches else agent.searches
                names_of_kinds = (tool for kind in kinds for tool in agent.tool_names[kind])
                tools = {tool: None for tool in names_of_kinds if tool not in skipped}
                if not tools:
                    warnings.append(
                        f"{hook.id}: {agent.name} never calls {handler_name(handler)}: "
                        f"it has no {' or '.join(kinds)} tool"
                    )
                    continue
        # One of several events is enough: leaving out PostToolUseFailure can be on purpose.
        if registered and names and registered.isdisjoint(names):
            warnings.append(
                f"{hook.id}: {agent.name} never calls {handler_name(handler)}: "
                f"the registrations in hook.yaml do not have {' or '.join(names)}"
            )
        for name in names:
            known = events.get(name, {})
            events[name] = None if tools is None or known is None else {**known, **tools}
        if agent.relay_events and adds_context_before_tool(handler):
            events.update(dict.fromkeys(agent.relay_events))
    return events


def _registration(event: str, tools: dict[str, None] | None) -> dict[str, typing.Any]:
    return {"event": event} if tools is None else {"event": event, "matcher": _matcher(tools)}


def _matcher(tools: dict[str, None]) -> str:
    return f"^({'|'.join(tools)})$"


def _denials(hook: Hook, agent: Agent, events: list[str]) -> dict[str, str]:
    """Registered event -> output that denies it, for the events ``on_error="deny"`` covers."""
    reason = f"Blocked because the hook '{hook.id}' cannot start."
    return {
        name: json.dumps(agent.render(name, _ahk_Decision(deny=reason)))
        for event_type in (BeforeTool, PromptSubmit)
        if Deny in agent.responses.get(event_type, ())
        for name in agent.events.get(event_type, ())
        if name in events
    }


def wanted_events(
    hook: Hook, spec: AgentSpec, agent: Agent, warnings: list[str]
) -> dict[str, dict[str, None] | None]:
    """Check the hook against one agent; return its events and their tools (None: all)."""
    handlers = [h for h in hook.handlers if h.is_for(agent.name)]
    for handler in handlers:
        _check_responses(handler, agent, hook.id)
    events = _derive_events(hook, handlers, spec, agent, warnings)
    if not events:
        raise BuildError(f"{hook.id}: {agent.name} would never call this hook")
    return events


def registrations(
    hook: Hook, spec: AgentSpec, agent: Agent, events: dict[str, dict[str, None] | None]
) -> tuple[dict[str, typing.Any], ...]:
    """Where to register the hook.

    ``hook.yaml`` wins over what the handlers say, for matchers and options they cannot express.
    It replaces every registration, or changes values of the ones that follow from the handlers.
    """
    unhandled = [r["event"] for r in spec.registrations if r["event"] not in events]
    if unhandled:
        raise BuildError(
            f"{hook.id}: hook.yaml registers {', '.join(unhandled)} on {agent.name}, "
            "but no function handles it"
        )
    unknown = [event for event in spec.registration_overrides if event not in events]
    if unknown:
        raise BuildError(
            f"{hook.id}: registration_overrides has {', '.join(map(str, unknown))} on "
            f"{agent.name}, but the functions only need {', '.join(events)}"
        )
    result = spec.registrations or tuple(
        _registration(event, tools)
        | spec.registration_defaults
        | spec.registration_overrides.get(event, {})
        for event, tools in events.items()
    )
    names = {r["event"] for r in result}
    lost = [name for name in agent.relay_events if name in events and name not in names]
    if lost:
        raise BuildError(
            f"{hook.id}: hook.yaml must also register {', '.join(lost)} on {agent.name}; "
            "the context of a BeforeTool function is delivered there"
        )
    if hook.on_error == "deny" and not _denials(hook, agent, [r["event"] for r in result]):
        raise BuildError(
            f'{hook.id}: on_error="deny" does nothing on {agent.name}: the hook is not called '
            "before a tool runs or when a prompt is submitted"
        )
    return result


def script_block(dependencies: tuple[str, ...], min_python: tuple[int, int]) -> str:
    """The PEP 723 block uv reads. Empty when there is nothing to install."""
    if not dependencies:
        return ""
    # A JSON string is also a TOML string.
    names = ", ".join(json.dumps(item) for item in dependencies)
    version = ".".join(map(str, min_python))
    return f'# /// script\n# requires-python = ">={version}"\n# dependencies = [{names}]\n# ///\n'


def entry_source(spec: HookSpec, hook: Hook, agent: Agent) -> str:
    """The module that connects the hook's body to one agent."""
    late = sorted(late_positions(hook, agent))
    option = f", late={{{', '.join(map(str, late))}}}" if late else ""
    module, constant = KIT_AGENTS[agent.name]
    description = spec.description.replace("\\", "\\\\").replace('"', '\\"')
    return f'''"""{description}"""

from __future__ import annotations

import sys

from {KIT_NAME} import run_hook
from {module} import {constant}
from {spec.module} import hook

if __name__ == "__main__":
    sys.exit(run_hook(hook, {constant}{option}))
'''


def start_guard(hook: Hook, agent: Agent, events: list[str], min_python: tuple[int, int]) -> str:
    """Code that follows ``on_error`` when the hook cannot start.

    That is a Python older than ``min_python``, or an exception while the file is loading. A
    crash would not deny anything on most agents, and would deny everything on Copilot. The
    code runs before the other imports, so it only uses modules every Python 3 has. It cannot
    help when the old Python fails to parse the file (``match`` on 3.9, for example).
    """
    version = ".".join(map(str, min_python))
    denials = _denials(hook, agent, events) if hook.on_error == "deny" else {}
    result = "blocking the operation" if denials else "the hook did nothing"
    outputs = {name: json.dumps(data) for name, data in agent.silence.items()} | denials
    lines = [
        "",
        "import os as _ahk_guard_os",
        "import sys as _ahk_guard_sys",
        "",
        "",
        "def _ahk_guard_end(problem):",
        f"    _ahk_guard_sys.stderr.write({f'[{hook.id}] '!r} + problem + {f'; {result}' + chr(10)!r})",
    ]
    if hook.commands:
        # Started as a command: nobody sends an event, and a caller reads the exit code.
        lines += [
            f"    if _ahk_guard_sys.argv[1:2] and _ahk_guard_sys.argv[1] in {tuple(hook.commands)!r}:",
            "        _ahk_guard_sys.stderr.flush()",
            "        _ahk_guard_os._exit(1)",
        ]
    if outputs:
        fallback = next(iter(denials), "")
        event = _GUARD_EVENT.get(agent.name, '_ahk_guard_payload["hook_event_name"]')
        lines += [
            "    import json as _ahk_guard_json",
            "",
            f"    _ahk_guard_outputs = {outputs!r}",
            "    try:",
            "        _ahk_guard_payload = _ahk_guard_json.loads(",
            '            _ahk_guard_sys.stdin.buffer.read().decode("utf-8-sig")',
            "        )",
            f"        _ahk_guard_event = {event}",
            "    except Exception:",
            f"        _ahk_guard_event = {fallback!r}",
            '    _ahk_guard_sys.stdout.write(_ahk_guard_outputs.get(_ahk_guard_event, ""))',
        ]
    lines += [
        "    _ahk_guard_sys.stdout.flush()",
        "    _ahk_guard_sys.stderr.flush()",
        # Not SystemExit: inside an excepthook it would not set the exit code.
        "    _ahk_guard_os._exit(0)",
        "",
        "",
        "def _ahk_guard_crashed(kind, error, trace):",
        "    _ahk_guard_sys.__excepthook__(kind, error, trace)",
        '    _ahk_guard_end("cannot start")',
        "",
        "",
        f"if _ahk_guard_sys.version_info < {min_python!r}:",
        f"    _ahk_guard_end({f'needs Python {version} or newer'!r})",
        'if __name__ == "__main__":',
        "    _ahk_guard_sys.excepthook = _ahk_guard_crashed",
        "",
        "",
    ]
    return "\n".join(lines)
