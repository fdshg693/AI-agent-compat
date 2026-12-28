"""Adapter registry. Add a module here after writing its knowledge-skill spec,
fixtures and tests (see ../../AGENTS.md)."""

from __future__ import annotations

import importlib
import os
from collections.abc import Iterable, Mapping
from pathlib import Path

from agent_logs.adapters.base import Adapter, error_reason

# name -> "module:Class"
_REGISTRY = {
    "claude": "agent_logs.adapters.claude:ClaudeAdapter",
    "cursor": "agent_logs.adapters.cursor:CursorAdapter",
    "cline": "agent_logs.adapters.cline:ClineAdapter",
    "kilo": "agent_logs.adapters.kilo:KiloAdapter",
    "antigravity": "agent_logs.adapters.antigravity:AntigravityAdapter",
    "codex": "agent_logs.adapters.codex:CodexAdapter",
    "copilot": "agent_logs.adapters.copilot:CopilotAdapter",
}

TOOL_NAMES = tuple(_REGISTRY)


def load(name: str) -> Adapter:
    module_name, cls_name = _REGISTRY[name].split(":")
    module = importlib.import_module(module_name)
    return getattr(module, cls_name)()


def load_many(names: list[str] | None) -> tuple[list[Adapter], list[str]]:
    """Instantiate adapters; a module that fails to import becomes a warning."""
    adapters: list[Adapter] = []
    errors: list[str] = []
    for name in names or TOOL_NAMES:
        try:
            adapters.append(load(name))
        except Exception as exc:  # noqa: BLE001 - isolate one broken adapter
            errors.append(f"{name}: adapter unavailable ({error_reason(exc)})")
    return adapters, errors


def with_extra_roots(adapters: list[Adapter], roots: Mapping[str, Iterable[str]]) -> list[Adapter]:
    """Add an adapter per extra home, right after the one for the usual place, which so wins
    when both hold a session. ``AGENT_LOGS_<TOOL>_DIR`` asks for that place alone."""
    out: list[Adapter] = []
    for a in adapters:
        out.append(a)
        if not a.reads_extra_roots or os.environ.get(a.env_var):
            continue
        seen = {os.path.realpath(a.root())}
        for root in roots.get(a.name, ()):
            real = os.path.realpath(root)
            if real in seen:
                continue
            seen.add(real)
            extra = load(a.name)
            extra.extra_root = Path(root)
            out.append(extra)
    return out
