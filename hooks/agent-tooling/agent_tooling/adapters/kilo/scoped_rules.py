#!/usr/bin/env python3
"""Kilo helper target for the scoped-rules scenario."""

from __future__ import annotations

import json
import sys

from agent_tooling.adapters.common.rule_context import find_event_rules
from agent_tooling.core.bash import extract_bash_paths
from agent_tooling.core.scoped import (
    extract_patch_paths,
    render_rule_context,
    tool_input_paths,
)

MAX_CONTEXT_BYTES = 16_000


def _raw_paths(tool_name, tool_input, cwd):
    if tool_name == "apply_patch":
        return extract_patch_paths(tool_input, cwd)
    if tool_name in ("bash", "Bash"):
        return extract_bash_paths((tool_input or {}).get("command", "") or "", cwd)
    return tool_input_paths(tool_input, ("filePath", "file_path", "path"), cwd)


def _run():
    try:
        event = json.load(sys.stdin)
        found = find_event_rules(event, _raw_paths, event.get("session_id") or "unknown")
        context = (
            render_rule_context(
                found,
                "The following Claude Rules apply to the tool call that just ran:",
                MAX_CONTEXT_BYTES,
            )
            if found
            else ""
        )
        print(json.dumps({"additionalContext": context}))
    except Exception:
        print(json.dumps({"additionalContext": ""}))
    return 0


if __name__ == "__main__":
    sys.exit(_run())
