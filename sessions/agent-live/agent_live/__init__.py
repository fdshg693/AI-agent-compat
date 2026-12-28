"""agent-live: the AI coding agent sessions that are open on this machine right now."""

import tomllib
from pathlib import Path

# Read from the manifest, not importlib.metadata: an editable install keeps the
# metadata of install time, which goes stale when pre-commit bumps the version.
_PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"

__version__ = str(tomllib.loads(_PYPROJECT.read_text(encoding="utf-8"))["project"]["version"])
