"""Which git repository a folder belongs to, read from the files without running git.

A worktree counts as its main repository. A submodule is a repository of its own.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_CORE_WORKTREE = re.compile(r"^\s*worktree\s*=\s*(.+?)\s*$", re.MULTILINE)


class RepoFinder:
    """``find(cwd)`` with one lookup per distinct folder."""

    def __init__(self) -> None:
        self._cache: dict[str, str | None] = {}

    def find(self, cwd: str | None) -> str | None:
        if not cwd:
            return None
        if cwd not in self._cache:
            try:
                self._cache[cwd] = _find(cwd)
            except (OSError, ValueError):
                self._cache[cwd] = None
        return self._cache[cwd]


def _find(cwd: str) -> str | None:
    # A deleted folder still resolves, so a removed worktree inside a repository
    # falls back to the repository around it.
    start = Path(os.path.realpath(cwd))
    for folder in (start, *start.parents):
        marker = folder / ".git"
        if marker.is_dir():
            if (marker / "HEAD").exists():
                return str(folder)
        elif marker.is_file():
            return str(_from_gitfile(folder, marker))
    return None


def _from_gitfile(folder: Path, marker: Path) -> Path:
    """``.git`` is a file in worktrees and submodules: ``gitdir: <path>``."""
    key, _, value = _read(marker).partition(":")
    if key.strip() != "gitdir" or not value.strip():
        return folder
    git_dir = _resolve(folder, value.strip())
    common = _read(git_dir / "commondir").strip()
    if not common:  # only worktrees have this file, so this is a submodule
        return folder
    common_dir = _resolve(git_dir, common)
    if common_dir.name == ".git":
        return common_dir.parent
    # A worktree of a submodule (<umbrella>/.git/modules/<name>) or of a bare repository
    configured = _CORE_WORKTREE.search(_read(common_dir / "config"))
    return _resolve(common_dir, configured.group(1).strip('"')) if configured else common_dir


def _resolve(base: Path, value: str) -> Path:
    return Path(os.path.realpath(base / value))


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def same_folder(a: str | None, b: str | None) -> bool:
    """Same folder, also when the spelling differs (case-insensitive file systems)."""
    if not a or not b:
        return False
    if a == b:
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False
