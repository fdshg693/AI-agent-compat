"""Folders under the temporary folder that no other user can write to."""

from __future__ import annotations

import os
import stat
import tempfile


def _ahk_private_folder(name: str) -> str:
    """A folder nobody else can write to: what is in it decides what the model gets."""
    owner = os.getuid() if hasattr(os, "getuid") else None
    suffix = "" if owner is None else f"-{owner}"
    parent = os.path.join(tempfile.gettempdir(), f"agent-hook-kit{suffix}")
    folder = os.path.join(parent, name)
    for path in (parent, folder):
        os.makedirs(path, mode=0o700, exist_ok=True)
        if owner is not None:
            status = os.lstat(path)
            if not stat.S_ISDIR(status.st_mode) or status.st_uid != owner:
                raise PermissionError(f"{path} belongs to someone else")
            if status.st_mode & 0o022:
                raise PermissionError(f"{path} can be written by others")
    return folder
