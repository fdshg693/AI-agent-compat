#!/usr/bin/env python3
"""Codex PreToolUse target for the scoped-rules scenario."""

from __future__ import annotations

import sys

from agent_tooling.adapters.common.rule_context import run_pre_tool_use_rules
from agent_tooling.core.bash import extract_bash_paths
from agent_tooling.core.scoped import extract_patch_paths

MAX_CONTEXT_BYTES = 16_000


def _raw_paths(tool_name, tool_input, cwd):
    if tool_name == "apply_patch":
        return extract_patch_paths(tool_input, cwd)
    if tool_name == "Bash":
        return extract_bash_paths((tool_input or {}).get("command", "") or "", cwd)
    return []


if __name__ == "__main__":
    sys.exit(run_pre_tool_use_rules(_raw_paths, MAX_CONTEXT_BYTES))
