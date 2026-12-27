"""Provider registry."""

from __future__ import annotations

from collections.abc import Sequence

from agent_live.providers.base import Provider
from agent_live.providers.claude import ClaudeProvider

PROVIDERS: dict[str, type[Provider]] = {
    "claude": ClaudeProvider,
}
TOOL_NAMES = tuple(PROVIDERS)


def load(tools: Sequence[str] | None = None) -> list[Provider]:
    return [cls() for name, cls in PROVIDERS.items() if not tools or name in tools]
