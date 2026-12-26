"""Events only Antigravity has, and what its own keys say."""

from __future__ import annotations

import dataclasses
import typing

from ..events import AgentEvent, ToolEvent
from ..payload import _ahk_text
from ..transcript import _ahk_records_from_end


def _ahk_antigravity_reply(transcript_path: str | None) -> str | None:
    for record in _ahk_records_from_end(transcript_path):
        if record.get("type") == "PLANNER_RESPONSE":
            text = (_ahk_text(record, "content") or "").strip()
            if text:
                return text
    return None


@dataclasses.dataclass(frozen=True)
class AntigravityModelCall(AgentEvent):
    """The model is about to be called: once per step, so many times per prompt."""

    only_agent = "antigravity"
    names = ("PreInvocation",)

    # 0 for the first call of a conversation.
    invocation: int | None

    @classmethod
    def _ahk_fields(cls, name: str, raw: typing.Mapping[str, typing.Any]) -> dict[str, typing.Any]:
        number = raw.get("invocationNum")
        return {"invocation": number if isinstance(number, int) else None}


@dataclasses.dataclass(frozen=True)
class AntigravityStopped(AgentEvent):
    """``Stop`` with the reason. Use ``hook.stop()`` when the reason does not matter."""

    only_agent = "antigravity"
    names = ("Stop",)

    # NO_TOOL_CALL (finished), USER_CANCELED, ERROR, MAX_INVOCATIONS and others
    reason: str | None
    # False while work goes on in the background.
    fully_idle: bool
    error: str | None

    @property
    def last_message(self) -> str | None:
        return _ahk_antigravity_reply(self.transcript_path)

    @classmethod
    def _ahk_fields(cls, name: str, raw: typing.Mapping[str, typing.Any]) -> dict[str, typing.Any]:
        return {
            "reason": _ahk_text(raw, "terminationReason"),
            "fully_idle": raw.get("fullyIdle") is True,
            "error": _ahk_text(raw, "error") or None,
        }


def antigravity_asks_review(event: ToolEvent) -> bool:
    """The call writes a document, such as a plan, that the user is asked to review."""
    metadata = event.tool_input.get("ArtifactMetadata") if event.agent == "antigravity" else None
    return isinstance(metadata, dict) and metadata.get("RequestFeedback") is True
