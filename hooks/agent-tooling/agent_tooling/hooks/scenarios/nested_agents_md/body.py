"""Add the nested AGENTS.md files that an agent does not load by itself.

Each agent loads some of them natively; ``SETTINGS`` says which, so that nothing is injected
twice. Written with agent-hook-kit, which reads the payloads and writes the output.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from agent_hook_kit import AddContext, BeforeTool, Hook

from agent_tooling.core.discovery import ancestor_chain, find_repo_root
from agent_tooling.core.nested_context import render_nested_context

from .discovery import collect_nested_agents_md, path_to_touched_dir


@dataclass(frozen=True)
class NestedSettings:
    heading: str
    # The first name that exists in a directory is used.
    candidates: tuple[str, ...] = ("AGENTS.md",)
    limit: int = 16_000
    unit: str = "bytes"
    # The agent loads every file from the repository root down to its cwd, not just the root one.
    loads_down_to_cwd: bool = False
    # A directory that has this file is loaded natively.
    native_name: str | None = None
    # Payload key of the open folders, whose own files are loaded natively.
    folders_key: str | None = None
    # Paths are shown from, and searched up to, the first open folder.
    folder_is_root: bool = False


SETTINGS = {
    "claude": NestedSettings(
        "The following AGENTS.md files apply to files you are about to read or edit but were "
        "outside the cwd -> project-root path Claude Code loads at session start, and the "
        "directory has no CLAUDE.md of its own:",
        limit=10_000,
        unit="chars",
        loads_down_to_cwd=True,
        native_name="CLAUDE.md",
    ),
    "codex": NestedSettings(
        "The following AGENTS.md files apply to files you are about to read or edit but were "
        "outside the project-root -> initial-cwd path Codex loads automatically at session start:",
        candidates=("AGENTS.override.md", "AGENTS.md"),
        loads_down_to_cwd=True,
    ),
    "cursor": NestedSettings(
        "The following nested AGENTS.md files apply to the paths just touched:",
        folders_key="workspace_roots",
    ),
    "antigravity": NestedSettings(
        "The following nested AGENTS.md files apply to paths touched since the last model "
        "invocation:",
        folders_key="workspacePaths",
        folder_is_root=True,
    ),
    "kilo": NestedSettings(
        "The following nested AGENTS.md files apply to the tool call that just ran "
        "(outside the project-root file loaded at session start):",
        candidates=("AGENTS.md", "AGENT.md"),
    ),
}

hook = Hook("nested_agents_md")


@hook.before_tool(tools=("read", "write", "shell"))
def add_nested_agents_md(event: BeforeTool) -> AddContext | None:
    settings = SETTINGS[event.agent]
    touched = [d for d in (path_to_touched_dir(p.path, event.cwd) for p in event.paths) if d]
    if not touched:
        return None
    folders = _open_folders(event, settings)
    root = folders[0] if settings.folder_is_root and folders else find_repo_root(event.cwd)
    found = collect_nested_agents_md(
        root,
        touched,
        {root, *folders, *_loaded_natively(settings, root, event.cwd, touched)},
        event.session_id or "unknown",
        f"nested-agents-md-{event.agent}",
        candidate_names=settings.candidates,
    )
    if not found:
        return None
    return AddContext(render_nested_context(found, settings.heading, settings.limit, settings.unit))


def _open_folders(event: BeforeTool, settings: NestedSettings) -> list[str]:
    value = event.raw.get(settings.folders_key) if settings.folders_key else None
    if not isinstance(value, list):
        return []
    return [os.path.normpath(folder) for folder in value if isinstance(folder, str) and folder]


def _loaded_natively(
    settings: NestedSettings, root: str, cwd: str, touched: list[str]
) -> list[str]:
    skip = ancestor_chain(root, cwd) if settings.loads_down_to_cwd else []
    if settings.native_name:
        for touched_dir in touched:
            for directory in ancestor_chain(root, touched_dir):
                if os.path.isfile(os.path.join(directory, settings.native_name)):
                    skip.append(directory)
    return skip
