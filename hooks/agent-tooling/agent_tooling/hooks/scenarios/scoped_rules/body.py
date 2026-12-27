"""Add the Claude Rules (``.claude/rules/**/*.md``) whose ``paths`` match a touched file.

Each Rule is added once per agent (the main one and every subagent), and again when its text
changes or the conversation was compacted.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from agent_hook_kit import AddContext, BeforeTool, Compacted, Hook, SessionStart
from agent_hook_kit.state import Once

from agent_tooling.core.discovery import find_repo_root
from agent_tooling.core.new_texts import render_new_texts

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
    found = discover_scoped_rules(Path(root), [touched.path for touched in event.files])
    text = render_new_texts(
        (
            (
                f"{rule.rule_path}\0{rule.content_fingerprint}",
                f"{rule.rule_path} (matched {rule.file_path}):\n{rule.content}\n",
            )
            for rule in found
        ),
        settings.heading,
        settings.max_chars,
        f"(truncated: remaining Rules omitted, over {settings.max_chars} chars)",
        Once(hook.id, event, scope="agent").claim,
    )
    return AddContext(text) if text else None


# The other agents have no event after a compaction.
@hook.compacted(agents=("claude", "codex", "kilo"))
def forget_rules(event: Compacted) -> None:
    Once(hook.id, event, scope="agent").reset()


# Codex is not known to change the session ID at /clear.
@hook.session_start(agents=("codex",))
def forget_rules_at_clear(event: SessionStart) -> None:
    if event.source == "clear":
        Once(hook.id, event, scope="agent").reset()
