"""Paths named by an ``apply_patch`` body. One patch can touch several files."""

from __future__ import annotations

import os
import re

from ..events import PathOperation, TouchedPath

_ahk_PATCH_HEADER_RE = re.compile(r"\*\*\* (Add File|Update File|Delete File|Move to): (.+)")


def _ahk_patch_paths(patch: str, cwd: str) -> tuple[TouchedPath, ...]:
    """A move is reported as deleting the old path and writing the new one."""
    found: list[TouchedPath] = []
    # Codex accepts indented headers, except inside an update, where a leading space
    # marks an unchanged line of the file (which may itself quote a patch).
    in_update = False
    previous = ""
    for line in patch.splitlines():
        match = _ahk_PATCH_HEADER_RE.match(line)
        if match is None:
            indented = _ahk_PATCH_HEADER_RE.match(line.strip())
            move = indented is not None and indented.group(1) == "Move to"
            if not in_update or (move and previous == "Update File"):
                match = indented
        previous = match.group(1) if match else ""
        if match is None:
            continue
        action, raw_path = match.group(1), match.group(2).strip()
        path = os.path.normpath(os.path.join(cwd, raw_path))
        if action == "Move to" and found:
            found[-1] = TouchedPath(found[-1].path, "delete", certain=True)
        operation: PathOperation = "delete" if action == "Delete File" else "write"
        found.append(TouchedPath(path, operation, certain=True))
        in_update = action in ("Update File", "Move to")
    return tuple(found)
