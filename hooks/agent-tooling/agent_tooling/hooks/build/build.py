#!/usr/bin/env python3
"""Build generated/ with agent-hook-kit, as ``agent-hook-kit.toml`` describes."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]
# The checkout this file is in wins over the installed editable kit, which in a worktree
# still points at the main checkout.
sys.path.insert(0, str(PROJECT.parent / "agent-hook-kit"))

from agent_hook_kit.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(["build", "--project", str(PROJECT), *sys.argv[1:]]))
