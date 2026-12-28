"""Which nested AGENTS.md files apply to touched paths."""

import os

from agent_tooling.core.discovery import ancestor_chain

CANDIDATE_NAMES = ("AGENTS.override.md", "AGENTS.md")


def path_to_touched_dir(raw_path, cwd):
    if not isinstance(raw_path, str) or not raw_path:
        return None
    abs_path = raw_path if os.path.isabs(raw_path) else os.path.join(cwd, raw_path)
    abs_path = os.path.normpath(abs_path)
    if os.path.isdir(abs_path):
        return abs_path
    return os.path.dirname(abs_path)


def collect_nested_agents_md(root, touched_dirs, skip_dirs, candidate_names=CANDIDATE_NAMES):
    """Return (repository-relative path, content) of the files that apply, from the root down."""
    done = {os.path.normcase(os.path.normpath(d)) for d in skip_dirs}
    found = []
    for touched_dir in touched_dirs:
        for directory in ancestor_chain(root, touched_dir):
            normalized = os.path.normcase(os.path.normpath(directory))
            if normalized in done:
                continue
            done.add(normalized)
            for name in candidate_names:
                candidate = os.path.join(directory, name)
                if not os.path.isfile(candidate):
                    continue
                try:
                    with open(candidate, "r", encoding="utf-8", errors="replace") as stream:
                        content = stream.read().strip()
                except Exception:
                    content = ""
                if content:
                    relative = os.path.relpath(candidate, root).replace(os.sep, "/")
                    found.append((relative, content))
                break
    return found
