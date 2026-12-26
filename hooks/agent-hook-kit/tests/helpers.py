"""Temporary projects for the build tests."""

from __future__ import annotations

from pathlib import Path

from agent_hook_kit.build import build, load_project
from agent_hook_kit.build.builder import Build
from agent_hook_kit.build.project import Project

SHEBANG = "#!/usr/bin/env python3\n"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def adapter_project(root: Path, files: dict[str, str], hook_yaml: str | None = None) -> Project:
    """A project with one Claude Code hook, ``adapters/claude/demo.py``."""
    write(root / "agent-hook-kit.toml", 'package = "demo_hooks"\n')
    write(
        root / "demo_hooks/hooks/demo/hook.yaml",
        hook_yaml
        or "id: demo\ndescription: demo hook\nagents:\n  claude:\n"
        "    registrations: [{event: PreToolUse, matcher: Read}]\n",
    )
    for name, text in files.items():
        write(root / "demo_hooks" / name, text)
    return load_project(root / "agent-hook-kit.toml")


def kit_project(
    root: Path, body: str, agents: str = "{claude: {}, codex: {}}", config: str = ""
) -> Project:
    """A project with one kit hook, ``kit_hooks/hooks/demo/body.py``."""
    write(root / "agent-hook-kit.toml", 'package = "kit_hooks"\n' + config)
    write(root / "kit_hooks/__init__.py", "")
    write(
        root / "kit_hooks/hooks/demo/hook.yaml",
        f"id: demo\ndescription: demo hook\nmodule: kit_hooks.hooks.demo.body\nagents: {agents}\n",
    )
    write(root / "kit_hooks/hooks/demo/body.py", body)
    return load_project(root / "agent-hook-kit.toml")


def built_text(project: Project, name: str = "claude/demo.py") -> str:
    return build(project).files[name].decode("utf-8")


def place(result: Build, name: str, directory: Path) -> Path:
    path = directory / "installed" / name.replace("/", "_")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(result.files[name])
    return path
