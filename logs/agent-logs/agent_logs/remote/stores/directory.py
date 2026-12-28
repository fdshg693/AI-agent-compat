"""``type = "dir"``: a folder, for example on an external disk or a synced drive.

``init`` puts a marker file in it. Without the marker nothing is read or written: the folder a
disk is mounted on often stays, empty, when the disk is gone.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from agent_logs.remote.stores import Setting, Stored, StoreError

_PARTIAL = ".partial-"
MARKER = ".agent-logs-store"


class DirectoryStore:
    settings = (Setting("path", "folder (absolute path)"),)

    def __init__(self, values: Mapping[str, str]) -> None:
        self.root = Path(values["path"]).expanduser()
        if not self.root.is_absolute():
            raise ValueError("path must be absolute")

    def target(self) -> str:
        return f"dir:{self.root}"

    def create(self) -> None:
        with _errors(str(self.root)):
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            (self.root / MARKER).touch(mode=0o600)

    def put(self, key: str, path: Path) -> None:
        self._check_root()
        dest = self._path(key)
        with _errors(key):
            self._make_dirs(dest.parent)
            for left in dest.parent.glob(f"{_PARTIAL}*"):  # by a push that was killed
                left.unlink(missing_ok=True)
            fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=_PARTIAL)  # mode 0600
            try:
                with os.fdopen(fd, "wb") as out, open(path, "rb") as src:
                    shutil.copyfileobj(src, out)
                    out.flush()
                    os.fsync(out.fileno())  # an older version is deleted after this
                os.replace(tmp, dest)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise

    def get(self, key: str, path: Path) -> None:
        self._check_root()
        with _errors(key):
            shutil.copyfile(self._path(key), path)

    def list(self, prefix: str) -> Iterator[Stored]:
        self._check_root()
        folder = prefix.rpartition("/")[0]
        base = self._path(folder) if folder else self.root
        with _errors(prefix):
            if not base.exists():
                return
            for dir_path, _dirs, names in os.walk(base, onerror=_raise):
                for name in names:
                    path = Path(dir_path) / name
                    key = path.relative_to(self.root).as_posix()
                    if name.startswith((_PARTIAL, MARKER)) or not key.startswith(prefix):
                        continue
                    st = path.stat()
                    yield Stored(key, st.st_size, datetime.fromtimestamp(st.st_mtime, timezone.utc))

    def delete(self, key: str) -> None:
        self._check_root()
        with _errors(key):
            self._path(key).unlink(missing_ok=True)

    def _check_root(self) -> None:
        with _errors(str(self.root)):
            try:
                (self.root / MARKER).stat()
            except FileNotFoundError:
                raise StoreError(
                    f"{self.root}: not a store: {MARKER} is missing. Is the disk connected? "
                    "`agent-logs init` makes a new store"
                ) from None

    def _make_dirs(self, folder: Path) -> None:
        for part in reversed([folder, *folder.parents]):
            if part != self.root and self.root in part.parents:
                part.mkdir(exist_ok=True, mode=0o700)

    def _path(self, key: str) -> Path:
        parts = key.split("/")
        if any(p in ("", ".", "..") or "\\" in p or ":" in p for p in parts):
            raise StoreError(f"{key!r}: not a usable key")
        return self.root.joinpath(*parts)


def _raise(error: OSError) -> None:
    raise error


@contextmanager
def _errors(what: str) -> Iterator[None]:
    try:
        yield
    except OSError as exc:
        raise StoreError(f"{what}: {type(exc).__name__}: {exc.strerror or exc}") from None
