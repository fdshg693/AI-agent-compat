"""Events only Codex has."""

from __future__ import annotations

import dataclasses
import typing

from ..events import AgentEvent


@dataclasses.dataclass(frozen=True)
class CodexInterrupt(AgentEvent):
    """The user stopped the turn."""

    only_agent = "codex"
    names = ("Interrupt",)

    @classmethod
    def _ahk_fields(cls, name: str, raw: typing.Mapping[str, typing.Any]) -> dict[str, typing.Any]:
        return {}
