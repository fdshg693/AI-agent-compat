"""Add the Claude Rules (``.claude/rules/**/*.md``) whose ``paths`` match a touched file.

Each Rule is added once per session, and again when its text changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from agent_hook_kit import AddContext, BeforeTool, Hook

from agent_tooling.core.discovery import find_repo_root
from agent_tooling.core.scoped import normalize_touched_paths, render_rule_context

from .discovery import discover_scoped_rules


@dataclass(frozen=True)
class RuleSettings:
    heading: str
    max_chars: int = 16_000
    # Paths are matched from the first open folder.
    folder_is_root: bool = False


ABOUT_TO_RUN = "The following Claude Rules apply to paths you are about to read or edit:"

SETTINGS = {
    "claude": RuleSettings(ABOUT_TO_RUN, max_chars=10_000),
    "codex": RuleSettings(ABOUT_TO_RUN),
    "cursor": RuleSettings("The following Claude Rules apply to the paths just touched:"),
    "antigravity": RuleSettings(
        "The following Claude Rules apply to paths touched since the last model invocation:",
        folder_is_root=True,
    ),
    "kilo": RuleSettings("The following Claude Rules apply to the tool call that just ran:"),
}

hook = Hook("scoped_rules")


@hook.before_tool(tools=("read", "write", "shell"))
def add_scoped_rules(event: BeforeTool) -> AddContext | None:
    settings = SETTINGS[event.agent]
    use_folder = settings.folder_is_root and event.folders
    root = event.folders[0] if use_folder else find_repo_root(event.cwd)
    found = discover_scoped_rules(
        Path(root),
        normalize_touched_paths(root, [touched.path for touched in event.paths]),
        session_id=event.session_id or "unknown",
    )
    if not found:
        return None
    return AddContext(render_rule_context(found, settings.heading, settings.max_chars))
