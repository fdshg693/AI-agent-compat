"""What the build reads from a ``Hook``: its registrations, its limits, and its entry module."""

from __future__ import annotations

import importlib
import json
import sys
import types
import typing
from pathlib import Path

from ..agent import Agent, _ahk_Decision
from ..events import BeforeTool, NativeEvent, PromptSubmit
from ..hook import Hook, _ahk_Handler
from ..responses import Deny, NativeOutput
from .errors import BuildError
from .hook_specs import AgentSpec, HookSpec
from .project import KIT_NAME, Project

# agent -> (module, name of its Agent)
KIT_AGENTS = {
    "claude": (f"{KIT_NAME}.claude", "CLAUDE"),
    "codex": (f"{KIT_NAME}.codex", "CODEX"),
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
    assert spec.module is not None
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


def _handler_name(handler: _ahk_Handler) -> str:
    return getattr(handler.function, "__name__", repr(handler.function))


def _responses(handler: _ahk_Handler) -> list[type]:
    """The responses a handler declares in its return annotation."""
    name = _handler_name(handler)
    try:
        hints = typing.get_type_hints(handler.function)
    except Exception as exc:
        raise BuildError(f"{name}: cannot read its annotations: {exc}") from exc
    if "return" not in hints:
        raise BuildError(f"{name}: annotate what it returns, for example -> Deny | None")
    hint = hints["return"]
    union = typing.get_origin(hint) in (typing.Union, types.UnionType)
    return [
        item for item in (typing.get_args(hint) if union else (hint,)) if item is not type(None)
    ]


def _check_responses(handler: _ahk_Handler, agent: Agent, hook_id: str) -> None:
    for response in _responses(handler):
        if handler.event_type is NativeEvent:
            supported: tuple[type, ...] = (NativeOutput,)
        else:
            supported = agent.responses.get(handler.event_type, ())
        if response in supported:
            continue
        why = agent.unsupported.get(
            (handler.event_type, response), "this event does not take that response"
        )
        raise BuildError(
            f"{hook_id}: {_handler_name(handler)} cannot return "
            f"{getattr(response, '__name__', response)} for {handler.event_type.__name__} "
            f"on {agent.name}: {why}"
        )


def _derive_registrations(
    handlers: list[_ahk_Handler], agent: Agent, hook_id: str, warnings: list[str]
) -> list[dict[str, typing.Any]]:
    # event name -> tool names in the matcher; None: every call
    events: dict[str, dict[str, None] | None] = {}
    for handler in handlers:
        tools: dict[str, None] | None = None
        if handler.native_name is not None:
            names: tuple[str, ...] = (handler.native_name,)
        else:
            names = agent.events.get(handler.event_type, ())
            # The names of "other" tools are not known, so that kind needs every call.
            if handler.tools is not None and "other" not in handler.tools:
                kinds = handler.tools
                tools = {tool: None for kind in kinds for tool in agent.tool_names[kind]}
                if not tools:
                    warnings.append(
                        f"{hook_id}: {agent.name} never calls {_handler_name(handler)}: "
                        f"it has no {' or '.join(kinds)} tool"
                    )
                    continue
        for name in names:
            known = events.get(name, {})
            events[name] = None if tools is None or known is None else {**known, **tools}
    return [
        {"event": name} if tools is None else {"event": name, "matcher": f"^({'|'.join(tools)})$"}
        for name, tools in events.items()
    ]


def _denials(hook: Hook, agent: Agent, events: list[str]) -> dict[str, str]:
    """Registered event -> output that denies it, for the events ``on_error="deny"`` covers."""
    reason = f"Blocked because the hook '{hook.id}' cannot run on this Python."
    return {
        name: json.dumps(agent.render(name, _ahk_Decision(deny=reason)))
        for event_type in (BeforeTool, PromptSubmit)
        if Deny in agent.responses.get(event_type, ())
        for name in agent.events.get(event_type, ())
        if name in events
    }


def registrations(
    hook: Hook, spec: AgentSpec, agent: Agent, warnings: list[str]
) -> tuple[dict[str, typing.Any], ...]:
    """Check the hook against one agent and return where to register it.

    ``hook.yaml`` wins over what the handlers say, for matchers and options they cannot express.
    """
    handlers = [h for h in hook.handlers if h.agent in (None, agent.name)]
    for handler in handlers:
        _check_responses(handler, agent, hook.id)
    derived = _derive_registrations(handlers, agent, hook.id, warnings)
    if not derived:
        raise BuildError(f"{hook.id}: {agent.name} would never call this hook")
    handled = {item["event"] for item in derived}
    unhandled = [r["event"] for r in spec.registrations if r["event"] not in handled]
    if unhandled:
        raise BuildError(
            f"{hook.id}: hook.yaml registers {', '.join(unhandled)} on {agent.name}, "
            "but no function handles it"
        )
    result = spec.registrations or tuple(derived)
    if hook.on_error == "deny" and not _denials(hook, agent, [r["event"] for r in result]):
        raise BuildError(
            f'{hook.id}: on_error="deny" does nothing on {agent.name}: the hook is not called '
            "before a tool runs or when a prompt is submitted"
        )
    return result


def entry_source(spec: HookSpec, agent: Agent) -> str:
    """The module that connects the hook's body to one agent."""
    module, constant = KIT_AGENTS[agent.name]
    description = spec.description.replace("\\", "\\\\").replace('"', '\\"')
    return f'''#!/usr/bin/env python3
"""{description}"""

from __future__ import annotations

import sys

from {KIT_NAME} import run_hook
from {module} import {constant}
from {spec.module} import hook

if __name__ == "__main__":
    sys.exit(run_hook(hook, {constant}))
'''


def version_guard(hook: Hook, agent: Agent, events: list[str], min_python: tuple[int, int]) -> str:
    """Code that ends the hook cleanly on a Python older than ``min_python``.

    A crash would not deny anything on most agents, and would deny everything on Copilot. It
    runs before the other imports, so it only uses modules every Python 3 has.
    """
    version = ".".join(map(str, min_python))
    message = f"[{hook.id}] needs Python {version} or newer; the hook did nothing"
    denials = _denials(hook, agent, events) if hook.on_error == "deny" else {}
    if denials:
        message = f"[{hook.id}] needs Python {version} or newer; blocking the operation"
    lines = [
        "",
        "import sys as _ahk_guard_sys",
        "",
        f"if _ahk_guard_sys.version_info < {min_python!r}:",
        f"    _ahk_guard_sys.stderr.write({message + chr(10)!r})",
    ]
    if denials:
        lines += [
            "    import json as _ahk_guard_json",
            "",
            f"    _ahk_guard_denials = {denials!r}",
            "    try:",
            "        _ahk_guard_event = _ahk_guard_json.loads(",
            '            _ahk_guard_sys.stdin.buffer.read().decode("utf-8-sig")',
            '        )["hook_event_name"]',
            "    except Exception:",
            f"        _ahk_guard_event = {next(iter(denials))!r}",
            '    _ahk_guard_sys.stdout.write(_ahk_guard_denials.get(_ahk_guard_event, ""))',
        ]
    lines += ["    raise SystemExit(0)", "", ""]
    return "\n".join(lines)
