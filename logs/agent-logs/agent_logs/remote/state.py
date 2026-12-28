"""What ``push`` remembers per remote: ``<state dir>/push/<remote>.json``.

``tools.<tool>.succeeded_at`` is read by other programs (a check that uploads still run), so
keep its place and form (``YYYY-MM-DDTHH:MM:SSZ``).

- ``device`` and ``target``: what the rest is about. When either differs from the settings, the
  state is about another place and is not used.
- ``tools.<tool>.sessions``: session id -> hash -> [events, characters of text], of the versions
  this device has put. Only these may be deleted.
- ``tools.<tool>.places``: the log folders that existed at the last success. ``succeeded_at``
  says nothing about any other.
- ``tools.<tool>.accepted``: warnings a person has accepted. ``signature`` is a hash.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent_logs import tags
from agent_logs.remote.config import write_private

VERSION = 1


class StateError(Exception):
    pass


class AlreadyRunning(Exception):
    pass


def state_path(remote: str) -> Path:
    return tags.state_dir() / "push" / f"{remote}.json"


def new(device: str, target: str) -> dict[str, Any]:
    return {"version": VERSION, "device": device, "target": target, "tools": {}}


def load(remote: str, device: str, target: str) -> dict[str, Any] | None:
    """``None`` when nothing is known about this device at this place."""
    path = state_path(remote)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise StateError(f"{path}: cannot be read ({type(exc).__name__})") from None
    if (
        not isinstance(data, dict)
        or data.get("version") != VERSION
        or not isinstance(data.get("tools"), dict)
        or not all(isinstance(t, dict) for t in data["tools"].values())
    ):
        raise StateError(f"{path}: not a state file of this version")
    if (data.get("device"), data.get("target")) != (device, target):
        return None
    return data


def save(remote: str, data: dict[str, Any]) -> None:
    write_private(state_path(remote), json.dumps(data, indent=1, sort_keys=True) + "\n")


def succeeded_at(tool_state: dict[str, Any]) -> datetime | None:
    raw = tool_state.get("succeeded_at")
    if raw is None:
        return None
    try:
        when = datetime.fromisoformat(raw)
        if when.tzinfo is None:
            raise ValueError
    except (TypeError, ValueError):
        raise StateError(f"succeeded_at is not a time: {raw!r}") from None
    return when


def work_dir(remote: str) -> Path:
    """For unfinished objects. Only used, and emptied, by who holds the lock."""
    return tags.state_dir() / "push" / f"{remote}.tmp"


def stamp(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@contextmanager
def lock(remote: str, command: str = "push") -> Iterator[None]:
    """Held by the OS, so it ends with the process, however that ends. The file stays."""
    path = tags.state_dir() / command / f"{remote}.lock"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise AlreadyRunning(f"another {command} with {remote!r} is running") from None
        yield
    finally:
        os.close(fd)
