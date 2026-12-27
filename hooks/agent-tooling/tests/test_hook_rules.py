"""Hooks leave the JSON of the agents to agent-hook-kit.

Every module of the package is checked, not only the bodies: a helper in ``core/`` that reads
stdin or a raw payload would bring back what the kit is there for. The check reads the syntax
tree, so docstrings and comments may name these things. JSON of settings and state files is fine.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from agent_hook_kit.build import load_project
from agent_hook_kit.build.hook_specs import load_hook_specs

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "agent_tooling"
GENERATED = PACKAGE_ROOT / "hooks" / "generated"
MODULES = sorted(p for p in PACKAGE_ROOT.rglob("*.py") if GENERATED not in p.parents)

# Untyped parts of an event, and the decorator for untyped events.
UNTYPED_ATTRIBUTES = frozenset({"raw", "tool_input", "result", "native"})
UNTYPED_NAMES = frozenset({"NativeEvent", "NativeOutput"})
# Keys the agents send or read. Common words such as "reason" and "continue" are left out.
AGENT_KEYS = frozenset(
    {
        "additionalContext",
        "additional_context",
        "agent_message",
        "decision",
        "ephemeralMessage",
        "followup_message",
        "hookEventName",
        "hookSpecificOutput",
        "hook_event_name",
        "injectSteps",
        "permissionDecision",
        "permissionDecisionReason",
        "systemMessage",
        "toolArgs",
        "toolInput",
        "tool_input",
        "tool_response",
        "updatedInput",
        "updatedToolOutput",
        "user_message",
    }
)


def _imported(node: ast.Import | ast.ImportFrom) -> list[str]:
    """What an import brings in, as ``module.name``. A new name for it changes nothing."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    return [f"{node.module or ''}.{alias.name}" for alias in node.names]


def _import_problem(name: str) -> str | None:
    last = name.split(".")[-1]
    if name in ("sys.stdin", "sys.__stdin__"):
        return "reads stdin"
    if name.split(".")[0] == "shlex":
        return "parses commands; use event.paths"
    if name.split(".")[0] != "agent_hook_kit":
        return None
    if last in UNTYPED_NAMES or last.endswith("_payload") or "payloads" in name.split("."):
        return f"imports {last}, which is not typed"
    return None


def _attribute_problem(node: ast.Attribute, sys_names: set[str]) -> str | None:
    if node.attr in ("stdin", "__stdin__"):
        # subprocess has a stdin too.
        is_sys = isinstance(node.value, ast.Name) and node.value.id in sys_names
        return "reads stdin" if is_sys else None
    if node.attr in UNTYPED_ATTRIBUTES or node.attr in UNTYPED_NAMES:
        return f"uses .{node.attr}, which is not typed"
    return None


def _call_problem(node: ast.Call) -> str | None:
    function = node.func
    name = function.attr if isinstance(function, ast.Attribute) else getattr(function, "id", "")
    first = node.args[0] if node.args else None
    if isinstance(function, ast.Name) and name == "input":
        return "reads stdin"
    if name in ("open", "fdopen", "read") and isinstance(first, ast.Constant):
        if first.value == 0 and first.value is not False:
            return "reads stdin"
    if name == "getattr" and len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
        if node.args[1].value in UNTYPED_ATTRIBUTES:
            return f"uses .{node.args[1].value}, which is not typed"
    keys = sorted({keyword.arg for keyword in node.keywords if keyword.arg} & AGENT_KEYS)
    if name == "dict" and keys:
        return f"has the agents' key {keys[0]}"
    return None


def problems(source: str) -> list[str]:
    tree = ast.parse(source)
    sys_names = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
        if alias.name == "sys"
    }
    found: list[str] = []
    for node in ast.walk(tree):
        texts: list[str | None] = []
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            texts = [_import_problem(name) for name in _imported(node)]
        elif isinstance(node, ast.Attribute):
            texts = [_attribute_problem(node, sys_names)]
        elif isinstance(node, ast.Call):
            texts = [_call_problem(node)]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            texts = [f"has the agents' key {node.value}" if node.value in AGENT_KEYS else None]
        found += [f"line {node.lineno}: {text}" for text in texts if text]
    return found


@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.relative_to(PACKAGE_ROOT).as_posix())
def test_only_the_kit_reads_and_writes_the_agents_json(path: Path) -> None:
    assert problems(path.read_text(encoding="utf-8")) == []


def test_every_hook_has_one_body_and_nothing_else_is_an_entry() -> None:
    specs = load_hook_specs(load_project(PROJECT_ROOT / "agent-hook-kit.toml"))
    assert len(specs) == 18
    for hook_id, spec in specs.items():
        assert spec.module == f"agent_tooling.hooks.scenarios.{hook_id}.body"
    assert not list(PACKAGE_ROOT.glob("adapters/**/*.py"))
    assert not [p for p in PACKAGE_ROOT.rglob("*.ts") if GENERATED not in p.parents]


@pytest.mark.parametrize(
    "source",
    [
        "import sys\nsys.stdin.read()",
        "import sys as s\ns.stdin.buffer",
        "from sys import stdin as source",
        "input()",
        "open(0).read()",
        "import os\nos.read(0, 10)",
        "import os\nos.fdopen(0)",
        "def f(event): return event.raw['x']",
        "def f(event): return event.tool_input",
        "def f(anything): return anything.result",
        "def f(event): return getattr(event, 'raw')",
        "from agent_hook_kit import NativeEvent as E",
        "from agent_hook_kit import NativeOutput",
        "import agent_hook_kit as k\nk.NativeOutput",
        "from agent_hook_kit.claude import claude_payload as read",
        "from agent_hook_kit.codex.payloads import CodexPreToolUse",
        "@hook.native('claude', 'Notification')\ndef f(event): ...",
        "x = {'hookSpecificOutput': {}}",
        "x = dict(additionalContext='')",
        "def f(data): return data.get('tool_input')",
        "import shlex",
        "from shlex import split",
    ],
)
def test_ways_around_the_kit_are_found(source: str) -> None:
    assert problems(source)


@pytest.mark.parametrize(
    "source",
    [
        '"""hookSpecificOutput and sys.stdin are the business of the kit."""',
        "import json\njson.loads(path.read_text())['snooze']",
        "import subprocess\nsubprocess.run(['x'], stdin=subprocess.DEVNULL)",
        "process.stdin.write('x')",
        "from agent_hook_kit.claude import claude_read, ClaudeReplaceResult",
        "def f(event): return event.paths, event.command, event.tool_name",
        "log['tool_name'] = event.tool_name",
        "open(path)",
        "result = run()\nresult.stdout",
    ],
)
def test_ordinary_code_is_left_alone(source: str) -> None:
    assert problems(source) == []
