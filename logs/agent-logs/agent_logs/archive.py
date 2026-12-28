"""Read the copies that ``pull`` got. Nothing here uses a network or changes a file.

``<archive_dir>/<remote>/<key>``, with the same keys as in the store. All versions of a session
that are there are listed; ``query`` uses the one that ended last, and of several with the same
end the local log, then ``v2``, then the old format, then the one with the most content.

A copy has less than the log it was made from: no ``Event.ok``, no ``Activity`` and no ``raw``.
So whatever counts those refuses to read copies, instead of showing 0.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from agent_logs import bundle
from agent_logs.adapters import TOOL_NAMES, load
from agent_logs.adapters.base import Adapter
from agent_logs.model import Event, Filters, Session
from agent_logs.paths import archive_dir, config_path, list_dir, walk_files


@dataclass(frozen=True)
class _Copy:
    path: Path
    key: bundle.Key


class ArchiveAdapter(Adapter):
    """The copies of one tool, of every device and from every remote."""

    is_copy = True

    def __init__(self, tool: str, folders: list[Path]) -> None:
        super().__init__()
        self.name = tool
        self._folders = folders  # (one per remote)
        if tool in TOOL_NAMES:
            self.origin_names = load(tool).origin_names

    def places(self) -> list[Path]:
        return self._folders

    def iter_sessions(self, filters: Filters) -> Iterator[Session]:
        for copy in self._copies():
            if filters.devices and copy.key.device not in filters.devices:
                continue
            try:
                session = Session.from_dict(bundle.read_session(copy.path, copy.key))
            except (OSError, ValueError, TypeError) as exc:
                self._unreadable(copy.path, exc)
                continue
            session.device = copy.key.device
            session.ref = copy
            # ``origin`` is the name of the first value; the others are stored as recorded.
            others = (self.origin_names.get(v, v) for v in (session.origin_raw or [])[1:])
            session.origins = [o for o in dict.fromkeys([session.origin, *others]) if o]
            yield session

    def iter_events(self, session: Session) -> Iterator[Event]:
        copy: _Copy = session.ref
        try:
            for record in bundle.read_events(copy.path, copy.key):
                yield Event.from_dict(record)
        except (OSError, ValueError) as exc:
            self._unreadable(copy.path, exc)

    def preference(self, session: Session) -> tuple:
        copy: _Copy = session.ref
        try:
            content = bundle.content_size(copy.path)
        except OSError:
            content = 0
        return (0 if copy.key.device is None else 1, content, copy.key.digest)

    def _copies(self) -> Iterator[_Copy]:
        for folder in self._folders:
            devices = [d for d in list_dir(folder / f"v{bundle.VERSION}") if d.is_dir()]
            for base in [*(d / self.name for d in devices), folder / self.name]:
                for path in walk_files(base, suffixes=(bundle.SUFFIX,)):
                    key = bundle.parse_any_key(path.relative_to(folder).as_posix())
                    if key is not None:
                        yield _Copy(path, key)

    def _unreadable(self, path: Path, exc: Exception) -> None:
        reason = f"{exc}; " if isinstance(exc, bundle.BadBundle) else ""  # one of our own texts
        self.warn(f"{path}: {exc}", file=path, hint=f"{reason}delete the file and pull again")


def adapters(tools: Iterable[str] | None = None) -> list[Adapter]:
    """One per tool that has copies. A tool this version does not know is read too."""
    folders = [p for p in sorted(list_dir(archive_dir())) if p.is_dir()]
    found: set[str] = set()
    for folder in folders:
        version = folder / f"v{bundle.VERSION}"
        for parent in (folder, *list_dir(version)):
            found.update(p.name for p in list_dir(parent) if p != version and p.is_dir())
    names = [t for t in sorted(found) if bundle.valid_device(t)]
    return [ArchiveAdapter(t, folders) for t in names if tools is None or t in tools]


def this_device() -> str | None:
    """The name of this device in the settings. Nothing else of that file is used or shown."""
    import tomllib

    try:
        name = tomllib.loads(config_path().read_text(encoding="utf-8")).get("device")
    except (OSError, ValueError):
        return None
    return name if bundle.valid_device(name) else None


def make_dirs(folder: Path) -> None:
    """Folders under ``archive_dir`` that only this user can read."""
    top = archive_dir().parent
    top.parent.mkdir(parents=True, exist_ok=True)
    for part in reversed([folder, *folder.parents]):
        if part == top or top in part.parents:
            part.mkdir(mode=0o700, exist_ok=True)
            if os.name == "posix" and part.stat().st_mode & 0o077:
                part.chmod(0o700)
