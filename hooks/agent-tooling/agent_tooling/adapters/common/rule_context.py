"""Shared scoped-rules PreToolUse flow for adapters."""

from __future__ import annotations

import json
import os
import sys

from agent_tooling.core.discovery import find_repo_root
from agent_tooling.core.scoped import normalize_touched_paths, render_rule_context
from agent_tooling.hooks.scenarios.scoped_rules.discovery import discover_scoped_rules


def find_event_rules(event, raw_paths, session_id):
    """The Claude Rules that apply to the paths touched by a tool-call event."""
    cwd = event.get("cwd") or os.getcwd()
    root = find_repo_root(cwd)
    paths = normalize_touched_paths(
        root, raw_paths(event.get("tool_name", ""), event.get("tool_input", {}), cwd)
    )
    return discover_scoped_rules(root, paths, session_id=session_id)


def run_pre_tool_use_rules(raw_paths, max_context):
    """Print the PreToolUse context for the event on stdin. Never fails the tool call."""
    try:
        event = json.load(sys.stdin)
        found = find_event_rules(event, raw_paths, event.get("session_id", "unknown"))
        if not found:
            return 0
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "additionalContext": render_rule_context(
                            found,
                            "The following Claude Rules apply to paths you are about to read or edit:",
                            max_context,
                        ),
                    }
                }
            )
        )
    except Exception:
        return 0
    return 0
