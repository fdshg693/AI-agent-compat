"""Tags on sessions: an append-only file next to, never inside, the tools' own logs.

``<state dir>/tags.jsonl``, one JSON object per line. Other programs write it too, without
importing this package, so the format is public (README). When it changes, raise ``VERSION``
and update the writers; an optional field that a reader may ignore needs no new version.

- State dir: ``AGENT_LOGS_STATE_DIR`` > ``$XDG_STATE_HOME/agent-logs`` (ignored when
  ``AGENT_LOGS_HOME`` is set) > ``~/.local/state/agent-logs``, on every OS.
- A later line wins per key; a ``null`` value removes the key.
- ``root`` (optional) is the tool's home the session was run in, when it is not the usual one.
  Every ``root`` in the file is read, whatever later lines say (``adapters.with_extra_roots``).
- Several processes append at once: a line is written with one ``write`` and never changed.
  A line that cannot be used therefore stays forever, so it is counted, not warned about: a
  warning would make every later ``export`` exit 2.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent_logs.paths import home
from agent_logs.timeutil import parse_ts

VERSION = 1
MAX_VALUE = 200
_KEY = re.compile(r"[a-z0-9._-]{1,40}")
# control characters, line / paragraph separators, lone surrogates
_BAD_CATEGORIES = {"Cc", "Zl", "Zp", "Cs"}


def state_dir() -> Path:
    env = os.environ.get("AGENT_LOGS_STATE_DIR")
    if env:
        return Path(env)
    xdg = os.environ.get("XDG_STATE_HOME")
    if xdg and not os.environ.get("AGENT_LOGS_HOME"):
        return Path(xdg) / "agent-logs"
    return home() / ".local" / "state" / "agent-logs"


def tags_path() -> Path:
    return state_dir() / "tags.jsonl"


def check_key(key: object) -> str:
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        raise ValueError(f"bad tag key {key!r}: use up to 40 of a-z 0-9 . _ -")
    return key


def check_value(value: object) -> str:
    if not isinstance(value, str) or len(value) > MAX_VALUE:
        raise ValueError(f"bad tag value: use text of up to {MAX_VALUE} characters")
    if any(unicodedata.category(c) in _BAD_CATEGORIES for c in value):
        raise ValueError("bad tag value: line breaks and control characters are not allowed")
    return value


def check_root(root: object) -> str:
    if (
        not isinstance(root, str)
        or not Path(root).is_absolute()
        or any(unicodedata.category(c) in _BAD_CATEGORIES for c in root)
    ):
        raise ValueError("bad root: use an absolute path")
    return root


@dataclass
class Tags:
    by_tool: dict[str, dict[str, dict[str, str]]] = field(default_factory=dict)
    roots: dict[str, list[str]] = field(default_factory=dict)  # tool -> homes, as first seen
    # tool -> session id -> ``ts`` of its last line that has a usable one
    tagged_at: dict[str, dict[str, datetime]] = field(default_factory=dict)
    problem: str | None = None  # what could not be read, for a note
    broken: int = 0  # lines that were skipped
    unreadable: bool = False  # the file as a whole, so any tag can be missing

    def of(self, tool: str) -> dict[str, dict[str, str]]:
        """Session id -> tags."""
        return self.by_tool.get(tool, {})


def load() -> Tags:
    out = Tags()
    path = tags_path()
    broken = 0
    try:
        with open(path, encoding="utf-8", errors="replace", newline="\n") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    tool, session_id, tags, root, ts = _parse(line)
                except (ValueError, RecursionError):
                    broken += 1
                    continue
                if root is not None and root not in out.roots.setdefault(tool, []):
                    out.roots[tool].append(root)
                if ts is not None:
                    times = out.tagged_at.setdefault(tool, {})
                    times[session_id] = max(ts, times.get(session_id, ts))
                kept = out.by_tool.setdefault(tool, {}).setdefault(session_id, {})
                for key, value in tags.items():
                    if value is None:
                        kept.pop(key, None)
                    else:
                        kept[key] = value
    except FileNotFoundError:
        return out
    except OSError as exc:
        out.problem = f"tags were not read ({type(exc).__name__}: {exc})"
        out.unreadable = True
        return out
    out.broken = broken
    if broken:
        out.problem = f"{path}: skipped {broken} line(s) that are not valid tags"
    return out


def _parse(line: str) -> tuple[str, str, dict[str, str | None], str | None, datetime | None]:
    rec: Any = json.loads(line)
    if not isinstance(rec, dict) or rec.get("v") != VERSION:
        raise ValueError("not a tag line of a known version")
    tool, session_id, tags = rec.get("tool"), rec.get("session_id"), rec.get("tags")
    if not (isinstance(tool, str) and tool and isinstance(session_id, str) and session_id):
        raise ValueError("no session")
    if not isinstance(tags, dict):
        raise ValueError("no tags")
    for key, value in tags.items():
        check_key(key)
        if value is not None:
            check_value(value)
    root = rec.get("root")
    if root is not None:
        check_root(root)
    return tool, session_id, tags, root, parse_ts(rec.get("ts"))


def append(tool: str, session_id: str, tags: Mapping[str, str | None]) -> None:
    """Add one line; ``None`` removes a key."""
    for key, value in tags.items():
        check_key(key)
        if value is not None:
            check_value(value)
    rec = {
        "v": VERSION,
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "tool": tool,
        "session_id": session_id,
        "tags": dict(tags),
    }
    data = (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8")
    path = tags_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if _cut_off(path):
        data = b"\n" + data
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o600)
    try:
        if os.write(fd, data) != len(data):
            raise OSError(f"{path}: the line was only written in part")
    finally:
        os.close(fd)


def _cut_off(path: Path) -> bool:
    """True when the last writer died in the middle of a line; this one must not join it."""
    try:
        with open(path, "rb") as fh:
            if fh.seek(0, os.SEEK_END) == 0:
                return False
            fh.seek(-1, os.SEEK_END)
            return fh.read(1) != b"\n"
    except FileNotFoundError:
        return False
