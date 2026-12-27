"""Add the nested AGENTS.md files that an agent does not load by itself.

Each agent loads some of them natively; ``SETTINGS`` says which, so that nothing is injected
twice. A file is given once per agent (the main one and every subagent), and again when the
conversation was compacted; a file that appears later is still found.

Written with agent-hook-kit, which reads the payloads and writes the output.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from agent_hook_kit import AddContext, BeforeTool, Compacted, Hook, SessionStart
from agent_hook_kit.state import Once

from agent_tooling.core.discovery import ancestor_chain, find_repo_root
from agent_tooling.core.new_texts import render_new_texts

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
    ),
    "antigravity": NestedSettings(
        "The following nested AGENTS.md files apply to paths touched since the last model "
        "invocation:",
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
    root = (
        event.folders[0] if settings.folder_is_root and event.folders else find_repo_root(event.cwd)
    )
    found = collect_nested_agents_md(
        root,
        touched,
        {root, *event.folders, *_loaded_natively(settings, root, event.cwd, touched)},
        settings.candidates,
    )
    text = render_new_texts(
        ((os.path.join(root, name), f"{name}:\n{content}\n") for name, content in found),
        settings.heading,
        settings.limit,
        f"(truncated: remaining AGENTS.md files omitted, over {settings.limit} {settings.unit})",
        Once(hook.id, event, scope="agent").claim,
    )
    return AddContext(text) if text else None


# The other agents have no event after a compaction.
@hook.compacted(agents=("claude", "codex", "kilo"))
def forget_files(event: Compacted) -> None:
    Once(hook.id, event, scope="agent").reset()


# Codex is not known to change the session ID at /clear.
@hook.session_start(agents=("codex",))
def forget_files_at_clear(event: SessionStart) -> None:
    if event.source == "clear":
        Once(hook.id, event, scope="agent").reset()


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
