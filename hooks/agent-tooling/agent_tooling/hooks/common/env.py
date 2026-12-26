"""Numbers from environment variables."""

import os


def env_int(name, default):
    """``default`` when the variable is missing or is not a number."""
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default
