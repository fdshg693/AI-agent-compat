"""The hooks shown in the skill pass the type check, build without warnings and work."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from importlib import import_module
from pathlib import Path

import pytest

from agent_hook_kit import Agent, Hook
from agent_hook_kit.build import build, load_project
from agent_hook_kit.claude import CLAUDE
from agent_hook_kit.codex import CODEX
from agent_hook_kit.testing import HookTester
from helpers import write

KIT = Path(__file__).resolve().parents[1]
SKILL = KIT.parents[1] / "_plugin/agent-compat-tools/skills/writing-agent-hooks"
TEXT = "\n".join(
    (SKILL / name).read_text(encoding="utf-8") for name in ("SKILL.md", "references/recipes.md")
)
PYTHON = re.findall(r"^```python\n(.*?)^```$", TEXT, re.M | re.S)
YAML = re.findall(r"^```yaml\n(.*?)^```$", TEXT, re.M | re.S)
HOOK_ID = re.compile(r'^hook = Hook\("(\w+)"', re.M)
BODIES = {match[1]: block for block in PYTHON if (match := HOOK_ID.search(block))}
SPECS = {match[1]: block for block in YAML if (match := re.search(r"^id: (\w+)", block, re.M))}
BOTH = pytest.mark.parametrize("agent", [CLAUDE, CODEX], ids=lambda agent: agent.name)


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """A project made of every example, importable as ``agent_hooks``."""
    root = tmp_path_factory.mktemp("recipes")
    write(root / "agent-hook-kit.toml", 'package = "agent_hooks"\n')
    write(root / "agent_hooks/__init__.py", "")
    write(root / "agent_hooks/common/__init__.py", "")
    (shared,) = [block for block in PYTHON if "def git_lines(" in block]
    write(root / "agent_hooks/common/git.py", shared)
    for hook_id, body in BODIES.items():
        folder = root / "agent_hooks/hooks" / hook_id
        write(folder / "body.py", body)
        write(
            folder / "hook.yaml",
            SPECS.get(hook_id)
            or f"id: {hook_id}\ndescription: example\n"
            f"module: agent_hooks.hooks.{hook_id}.body\nagents: {{claude: {{}}, codex: {{}}}}\n",
        )
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(root))
        yield root
    for name in [name for name in sys.modules if name.split(".")[0] == "agent_hooks"]:
        del sys.modules[name]


def test_every_example_is_found() -> None:
    assert set(BODIES) >= {
        "guard_shell",
        "protect_generated",
        "after_edit",
        "docs_for_files",
        "session_context",
        "finish_check",
    }
    assert set(SPECS) == {"guard_shell", "docs_for_files"}


def test_types(root: Path, tmp_path: Path) -> None:
    command = [sys.executable, "-m", "mypy", "--strict", "--python-version", "3.11"]
    command += ["--config-file", "", "--cache-dir", str(tmp_path / "cache"), "agent_hooks"]
    env = {**os.environ, "MYPYPATH": str(KIT)}
    done = subprocess.run(command, capture_output=True, text=True, cwd=root, env=env)
    assert done.returncode == 0, done.stdout + done.stderr


def test_build(root: Path) -> None:
    result = build(load_project(root / "agent-hook-kit.toml"))
    assert result.warnings == []
    assert set(result.records) == {
        (name, agent) for name in BODIES for agent in ("claude", "codex")
    }
    registrations = result.records["docs_for_files", "codex"]["registrations"]
    (before,) = [item for item in registrations if item["event"] == "PreToolUse"]
    assert before["additionalContextLimit"] == 10000, json.dumps(registrations)


@pytest.fixture
def docs_hook(root: Path) -> Hook:
    hook: Hook = import_module("agent_hooks.hooks.docs_for_files.body").hook
    return hook


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    (tmp_path / ".git").mkdir()
    write(tmp_path / "docs/api.md", "API rules")
    write(tmp_path / "docs/sql.md", "SQL rules")
    write(tmp_path / "src/api/a.py", "x")
    write(tmp_path / "src/api/b.sql", "x")
    return tmp_path


@BOTH
def test_document_is_given_once_until_a_compaction(
    agent: Agent, docs_hook: Hook, repository: Path
) -> None:
    tester = HookTester(docs_hook, agent, cwd=repository)
    call = tester.samples.write("src/api/a.py", "x")
    child = {"agent_id": "child", "agent_type": "explore"}
    assert tester.before(call).context == "docs/api.md:\nAPI rules"
    assert tester.before(call).no_opinion
    assert tester.before(call, **child).context
    assert tester.compacted().error is None
    assert tester.before(call).context
    assert tester.before(call, **child).no_opinion
    write(repository / "docs/api.md", "New rules")
    assert tester.before(call).context == "docs/api.md:\nNew rules"


@BOTH
def test_document_for_the_shell_but_not_for_a_folder(
    agent: Agent, docs_hook: Hook, repository: Path
) -> None:
    tester = HookTester(docs_hook, agent, cwd=repository / "src")
    (repository / "src/api/folder").mkdir()
    for command in ("rg foo api/folder", "cat ../docs/api.md", "ls"):
        result = tester.before(tester.samples.shell(command))
        assert result.no_opinion and result.error is None
    assert tester.before(tester.samples.shell("cd api && cat a.py")).context


@BOTH
def test_long_documents(agent: Agent, docs_hook: Hook, repository: Path) -> None:
    tester = HookTester(docs_hook, agent, cwd=repository)
    call = tester.samples.write("src/api/b.sql", "x")
    # Each fits alone, but not both.
    write(repository / "docs/api.md", "a" * 6000)
    write(repository / "docs/sql.md", "s" * 6000)
    assert (tester.before(call).context or "").endswith("a" * 6000)
    assert (tester.before(call).context or "").endswith("s" * 6000)
    assert tester.before(call).no_opinion
    write(repository / "docs/api.md", "a" * 20_000)
    context = tester.before(call).context or ""
    assert context.startswith("docs/api.md") and len(context) < 100
    assert tester.before(call).no_opinion


def test_clear_on_codex(docs_hook: Hook, repository: Path) -> None:
    tester = HookTester(docs_hook, CODEX, cwd=repository)
    call = tester.samples.write("src/api/a.py", "x")
    assert tester.before(call).context
    tester.session_start("startup")
    assert tester.before(call).no_opinion
    tester.session_start("clear")
    assert tester.before(call).context
