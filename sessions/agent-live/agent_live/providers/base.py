"""Provider contract: one tool's source of open sessions.

``sessions()`` returns the sessions that are open now, idle ones included, without
filtering. A provider

- only reads: it never writes to, starts or stops anything of the tool,
- never opens credential files and never reads conversation text,
- checks that the process (or lock) behind a record is really alive,
- reports what it cannot read with ``warn`` and carries on.
"""

from __future__ import annotations

import os
from pathlib import Path

from agent_live.model import Session


class Provider:
    name: str = ""

    def __init__(self) -> None:
        self.warnings: list[str] = []

    def warn(self, message: str) -> None:
        self.warnings.append(f"{self.name}: {message}")

    def sessions(self) -> list[Session]:
        raise NotImplementedError


def home() -> Path:
    """``AGENT_LIVE_HOME`` replaces the user home for every provider."""
    env = os.environ.get("AGENT_LIVE_HOME")
    return Path(env) if env else Path.home()


def tool_root(tool: str, default: Path, native_env: str | None = None) -> Path:
    """``AGENT_LIVE_<TOOL>_DIR``, then the tool's own variable, then ``default``."""
    for key in (f"AGENT_LIVE_{tool.upper()}_DIR", native_env):
        value = os.environ.get(key) if key else None
        if value:
            return Path(value)
    return default
