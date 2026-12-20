#!/usr/bin/env python3
"""Claude PreToolUse target for the scoped-rules scenario."""

from __future__ import annotations

import sys

from agent_tooling.adapters.common.rule_context import run_pre_tool_use_rules
from agent_tooling.core.bash import extract_bash_paths
from agent_tooling.core.scoped import tool_input_paths

MAX_CONTEXT_CHARS = 10_000


def _raw_paths(tool_name, tool_input, cwd):
    if tool_name == "Bash":
        return extract_bash_paths((tool_input or {}).get("command", "") or "", cwd)
    return tool_input_paths(tool_input, ("file_path", "path"), cwd)


if __name__ == "__main__":
    sys.exit(run_pre_tool_use_rules(_raw_paths, MAX_CONTEXT_CHARS))
