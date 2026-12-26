"""Events only Kilo Code has. They come from its event bus and take no answer."""

from __future__ import annotations

import dataclasses
import typing

from ..events import AgentEvent
from ..payload import _ahk_text


@dataclasses.dataclass(frozen=True)
class KiloSessionChanged(AgentEvent):
    only_agent = "kilo"
    names = ("session.created", "session.updated", "session.deleted")

    change: typing.Literal["created", "updated", "deleted"]
    # The session's folder, when the event says it.
    directory: str | None

    @classmethod
    def _ahk_fields(cls, name: str, raw: typing.Mapping[str, typing.Any]) -> dict[str, typing.Any]:
        properties = raw.get("properties")
        info = properties.get("info") if isinstance(properties, dict) else None
        directory = _ahk_text(info, "directory") if isinstance(info, dict) else None
        return {"change": name.rsplit(".", 1)[1], "directory": directory or None}


@dataclasses.dataclass(frozen=True)
class KiloAnswered(AgentEvent):
    """The user answered or dismissed what ``Question`` or ``PermissionRequest`` announced."""

    only_agent = "kilo"
    names = ("question.replied", "question.rejected", "permission.replied")

    @classmethod
    def _ahk_fields(cls, name: str, raw: typing.Mapping[str, typing.Any]) -> dict[str, typing.Any]:
        return {}
