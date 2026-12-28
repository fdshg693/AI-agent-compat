"""Compatibility exports for core and nested-agents-md discovery."""

from agent_tooling.core.discovery import ancestor_chain, find_repo_root
from agent_tooling.hooks.scenarios.nested_agents_md.discovery import (
    CANDIDATE_NAMES,
    collect_nested_agents_md,
    path_to_touched_dir,
)

__all__ = [
    "CANDIDATE_NAMES",
    "ancestor_chain",
    "collect_nested_agents_md",
    "find_repo_root",
    "path_to_touched_dir",
]
