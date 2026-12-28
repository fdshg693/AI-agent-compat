"""The one error the build reports to its user."""

from __future__ import annotations


class BuildError(Exception):
    """The hooks cannot be built, or generated/ does not match them."""
