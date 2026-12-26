#!/usr/bin/env python3
"""Build generated/ with agent-hook-kit. The builder is ``agent_hook_kit.build``."""

from __future__ import annotations

import sys
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
# The checkout this file is in wins over the installed editable one, which in a worktree
# still points at the main checkout.
sys.path[:0] = [str(PACKAGE_ROOT.parent), str(PACKAGE_ROOT.parents[1] / "agent-hook-kit")]

from agent_hook_kit.build.builder import main  # noqa: E402
from agent_tooling.hooks.build.entries import ENTRIES  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(PACKAGE_ROOT, ENTRIES))
