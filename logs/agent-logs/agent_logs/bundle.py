"""The archive format: one gzip NDJSON object per session. Nothing here uses a network.

Lines, in order: ``envelope`` (format version, agent-logs version, device), ``session``, then
its ``event`` lines, the same as ``export``. The key is
``v2/<device>/<tool>/<session id>/<sha256 of the uncompressed lines>.jsonl.gz``.

The same content must give the same hash, or every run would upload it again. So the envelope
has no upload time: use the time the store keeps for the object. When the format changes, raise
``VERSION`` and keep reading the old ones.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_logs import __version__
from agent_logs.model import Event, Session

VERSION = 2
SUFFIX = ".jsonl.gz"
_DEVICE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_DIGEST = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Bundle:
    path: Path
    digest: str
    events: int
    chars: int  # of text in the events
    size: int  # compressed bytes


@dataclass(frozen=True)
class Key:
    device: str
    tool: str
    session_id: str
    digest: str

    def __str__(self) -> str:
        return f"{prefix(self.device, self.tool)}{self.session_id}/{self.digest}{SUFFIX}"


def valid_device(name: object) -> bool:
    return isinstance(name, str) and _DEVICE.fullmatch(name) is not None


def valid_session_id(value: object) -> bool:
    """Usable as one folder name on every OS, so that a key can always become a path."""
    if not isinstance(value, str) or not value or len(value) > 200:
        return False
    if value.startswith(".") or value.endswith((".", " ")):
        return False
    return not any(ord(ch) < 32 or ch in '/\\:*?"<>|' for ch in value)


def prefix(device: str, tool: str | None = None) -> str:
    """Ends with ``/``: an id or a device name can be the beginning of another one."""
    return f"v{VERSION}/{device}/" + (f"{tool}/" if tool else "")


def parse_key(key: str) -> Key | None:
    """``None`` for anything that is not a key of this version."""
    parts = key.split("/")
    if len(parts) != 5 or parts[0] != f"v{VERSION}" or not parts[4].endswith(SUFFIX):
        return None
    _v, device, tool, session_id, name = parts
    digest = name.removesuffix(SUFFIX)
    if not (valid_device(device) and valid_device(tool) and valid_session_id(session_id)):
        return None
    return Key(device, tool, session_id, digest) if _DIGEST.fullmatch(digest) else None


def write(
    dest: Path, session: Session, events: Iterable[Event], device: Mapping[str, Any]
) -> Bundle:
    """Stream to ``dest``: one session can be larger than is good to hold in memory."""
    hasher = hashlib.sha256()
    count = chars = 0
    # No file name and no time in the gzip header.
    with open(dest, "wb") as out, gzip.GzipFile("", "wb", fileobj=out, mtime=0) as gz:

        def put(item: dict[str, Any]) -> None:
            # A log can hold half of a surrogate pair, which UTF-8 cannot; same as ``export``.
            line = (json.dumps(item, ensure_ascii=False) + "\n").encode("utf-8", "replace")
            hasher.update(line)
            gz.write(line)

        put(
            {
                "record": "envelope",
                "v": VERSION,
                "agent_logs": __version__,
                "device": dict(device),
            }
        )
        put({"record": "session", **session.to_dict()})
        for event in events:
            put({"record": "event", **event.to_dict()})
            count += 1
            chars += len(event.text or "")
    return Bundle(dest, hasher.hexdigest(), count, chars, dest.stat().st_size)
