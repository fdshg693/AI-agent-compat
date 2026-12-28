"""Provider registry."""

from __future__ import annotations

from collections.abc import Sequence

from agent_live.providers.base import Provider
from agent_live.providers.claude import ClaudeProvider
from agent_live.providers.cline import ClineProvider
from agent_live.providers.codex import CodexProvider
from agent_live.providers.copilot import CopilotProvider
from agent_live.providers.kilo import KiloProvider
from agent_live.providers.registry import AntigravityProvider, CursorProvider

PROVIDERS: dict[str, type[Provider]] = {
    "claude": ClaudeProvider,
    "codex": CodexProvider,
    "copilot": CopilotProvider,
    "kilo": KiloProvider,
    "cursor": CursorProvider,
    "antigravity": AntigravityProvider,
    "cline": ClineProvider,
}
TOOL_NAMES = tuple(PROVIDERS)


def load(tools: Sequence[str] | None = None) -> list[Provider]:
    return [cls() for name, cls in PROVIDERS.items() if not tools or name in tools]
