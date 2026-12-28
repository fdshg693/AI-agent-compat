"""Empty files that remember something about a session between two runs of the hook.

They are at ``<temp>/agent-tooling-notify/<agent>/<session id><suffix>``.
"""

from __future__ import annotations

import contextlib
import re
import tempfile
from pathlib import Path


def mark_path(agent: str, session_id: str, suffix: str = "") -> Path | None:
    """None when the ID has no character that a file name can hold."""
    safe = re.sub(r"[^A-Za-z0-9_-]", "", session_id)
    if not safe:
        return None
    return Path(tempfile.gettempdir()) / "agent-tooling-notify" / agent / (safe + suffix)


def set_mark(path: Path | None) -> None:
    if path is not None:
        with contextlib.suppress(OSError):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()


def has_mark(path: Path | None) -> bool:
    return path is not None and path.is_file()


def clear_mark(path: Path | None) -> bool:
    """Whether there was one."""
    found = has_mark(path)
    if path is not None:
        with contextlib.suppress(OSError):
            path.unlink()
    return found
