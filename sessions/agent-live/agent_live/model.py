"""The normalized shape of one open session."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Display order: what needs the user first, what is resting last.
STATES = ("waiting", "busy", "unknown", "idle")


@dataclass(frozen=True)
class Action:
    """Whether an operation is possible on a session, and why not when it is not."""

    available: bool
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"available": self.available, "reason": self.reason}


AVAILABLE = Action(True)
NOT_IMPLEMENTED = Action(False, "agent-live does not support this yet")
NOT_VERIFIED = Action(False, "not supported: never verified with this tool")


@dataclass(frozen=True)
class Saved:
    """The conversation of a session on disk, whether the session is open or not."""

    id: str
    path: Path  # the file that a new message is written to
    cwd: str | None
    origin: str = "unknown"


@dataclass(frozen=True)
class Delivery:
    """What became of a message. ``confirmed``: it was seen in the conversation."""

    confirmed: bool
    summary: str
    notes: tuple[str, ...] = ()


@dataclass
class Session:
    tool: str
    id: str
    state: str  # one of STATES
    state_basis: str  # what the state was read from
    name: str | None = None
    cwd: str | None = None
    repo: str | None = None  # filled in by query.collect
    origin: str = "unknown"  # terminal / vscode / background / print / sdk / ...
    pid: int | None = None
    pid_shared: bool | None = None  # None: unknown, treat as shared
    parent_id: str | None = None
    started_at: datetime | None = None
    last_activity_at: datetime | None = None
    stop: Action = NOT_IMPLEMENTED
    send: Action = NOT_IMPLEMENTED

    @property
    def ref(self) -> str:
        return f"{self.tool}:{self.id}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "id": self.id,
            "state": self.state,
            "state_basis": self.state_basis,
            "name": self.name,
            "cwd": self.cwd,
            "repo": self.repo,
            "origin": self.origin,
            "pid": self.pid,
            "pid_shared": self.pid_shared,
            "parent_id": self.parent_id,
            "started_at": _iso(self.started_at),
            "last_activity_at": _iso(self.last_activity_at),
            "stop": self.stop.to_dict(),
            "send": self.send.to_dict(),
        }


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
