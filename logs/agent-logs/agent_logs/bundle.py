"""The archive format: one gzip NDJSON object per session. Nothing here uses a network.

Lines, in order: ``envelope`` (format version, agent-logs version, device), ``session``, then
its ``event`` lines, the same as ``export``. The key is
``v2/<device>/<tool>/<session id>/<sha256 of the uncompressed lines>.jsonl.gz``.

The same content must give the same hash, or every run would upload it again. So the envelope
has no upload time: use the time the store keeps for the object. When the format changes, raise
``VERSION`` and keep reading the old ones.

Before ``v2`` another program used ``<tool>/<session id>/<sha256>.jsonl.gz`` without an
``envelope``: which device it came from is not known (``Key.device`` is ``None``). Read only.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import zlib
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_logs import __version__
from agent_logs.model import Event, Session

VERSION = 2
SUFFIX = ".jsonl.gz"
_DEVICE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_VERSION_DIR = re.compile(r"v[0-9]+")


class BadBundle(ValueError):
    """Not what its key says. The message never holds text of the session."""


@dataclass(frozen=True)
class Bundle:
    path: Path
    digest: str
    events: int
    chars: int  # of text in the events
    size: int  # compressed bytes


@dataclass(frozen=True)
class Key:
    device: str | None  # None: the old format, which does not tell
    tool: str
    session_id: str
    digest: str

    def __str__(self) -> str:
        head = f"{self.tool}/" if self.device is None else prefix(self.device, self.tool)
        return f"{head}{self.session_id}/{self.digest}{SUFFIX}"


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


def parse_any_key(key: str) -> Key | None:
    """Also a key of the old format."""
    parts = key.split("/")
    if len(parts) != 3 or not parts[2].endswith(SUFFIX):
        return parse_key(key)
    tool, session_id, name = parts
    digest = name.removesuffix(SUFFIX)
    # A folder ``v3`` would be a later version of the format, not a tool.
    if not valid_device(tool) or _VERSION_DIR.fullmatch(tool) or not valid_session_id(session_id):
        return None
    return Key(None, tool, session_id, digest) if _DIGEST.fullmatch(digest) else None


def is_newer(key: str) -> bool:
    """Written by a later version of agent-logs, in a format this one does not know."""
    head = key.partition("/")[0]
    return _VERSION_DIR.fullmatch(head) is not None and int(head[1:]) > VERSION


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


def verify(path: Path, key: Key) -> None:
    """Raise ``BadBundle`` unless ``path`` holds exactly the content that ``key`` names."""
    hasher = hashlib.sha256()
    with _reading(), gzip.open(path, "rb") as fh:
        _head(fh, key)
        fh.seek(0)
        while chunk := fh.read(1 << 20):
            hasher.update(chunk)
    if hasher.hexdigest() != key.digest:
        raise BadBundle("the content does not match the hash in its name")


def read_session(path: Path, key: Key) -> dict[str, Any]:
    """The session line; the events are not read."""
    with _reading(), gzip.open(path, "rb") as fh:
        return _head(fh, key)


def read_events(path: Path, key: Key) -> Iterator[dict[str, Any]]:
    with _reading(), gzip.open(path, "rb") as fh:
        _head(fh, key)
        for line in fh:
            record = _parse(line)
            if record.get("record") != "event":
                raise BadBundle("a line is not an event")
            yield record


def _head(fh: Any, key: Key) -> dict[str, Any]:
    first = _parse(fh.readline())
    if key.device is not None:
        device = first.get("device")
        if first.get("record") != "envelope" or first.get("v") != VERSION:
            raise BadBundle("no envelope of the version in its key")
        if not isinstance(device, dict) or device.get("name") != key.device:
            raise BadBundle("made by another device than its key says")
        first = _parse(fh.readline())
    if first.get("record") != "session":
        raise BadBundle("no session line")
    if (first.get("tool"), first.get("id")) != (key.tool, key.session_id):
        raise BadBundle("holds another session than its key says")
    return first


def _parse(line: bytes) -> dict[str, Any]:
    try:
        record = json.loads(line)
    except (ValueError, RecursionError):
        record = None
    if not isinstance(record, dict):
        raise BadBundle("a line is not a JSON object")
    return record


@contextmanager
def _reading() -> Iterator[None]:
    try:
        yield
    except (gzip.BadGzipFile, EOFError, zlib.error):
        raise BadBundle("damaged or cut off") from None


def content_size(path: Path) -> int:
    """Bytes before compression (modulo 4 GiB), from the end of the gzip file."""
    with open(path, "rb") as fh:
        fh.seek(-4, 2)
        return int.from_bytes(fh.read(4), "little")
