"""agent-logs: read-only search and stats over local AI coding agent logs."""

import tomllib
from importlib.metadata import version
from pathlib import Path

# Read from the manifest when it is there: an editable install keeps the metadata of
# install time, which goes stale when pre-commit bumps the version. An ordinary install
# has no manifest next to the package, and its metadata is right.
_PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"

try:
    __version__ = str(tomllib.loads(_PYPROJECT.read_text(encoding="utf-8"))["project"]["version"])
except FileNotFoundError:
    __version__ = version("agent-logs")
