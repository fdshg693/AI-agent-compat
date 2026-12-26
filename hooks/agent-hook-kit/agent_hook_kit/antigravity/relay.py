"""Keeps context from ``PreToolUse`` until ``PreInvocation``, which can deliver it.

Tool calls run in parallel, so every context is a file of its own.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import stat
import tempfile
import time
import uuid

from ..agent import _ahk_Decision, _ahk_Parsed


def _ahk_private_folder(name: str) -> str:
    """A folder nobody else can write to: its files end up in front of the model."""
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


def _ahk_antigravity_relay(
    hook_id: str, parsed: _ahk_Parsed, decision: _ahk_Decision
) -> _ahk_Decision:
    name = parsed.native.name
    storing = name == "PreToolUse" and bool(decision.contexts)
    if not storing and name != "PreInvocation":
        return decision
    session = parsed.native.session_id
    if session is None:
        if storing:
            raise ValueError("the payload has no conversationId")
        return decision
    key = hashlib.sha256(json.dumps([hook_id, session]).encode("utf-8")).hexdigest()[:32]
    folder = _ahk_private_folder(key)
    if storing:
        final = os.path.join(folder, f"{time.time_ns():020d}-{uuid.uuid4().hex}.txt")
        # The rename keeps a reader from seeing half a file.
        with open(final + ".part", "w", encoding="utf-8", newline="") as file:
            file.write("\n\n".join(decision.contexts))
        os.replace(final + ".part", final)
        return dataclasses.replace(decision, contexts=())
    kept: list[str] = []
    for entry in sorted(os.listdir(folder)):
        if entry.endswith(".txt"):
            path = os.path.join(folder, entry)
            try:
                with open(path, encoding="utf-8", newline="") as file:
                    text = file.read()
                os.unlink(path)
            except FileNotFoundError:
                # Another call has just delivered it.
                continue
            kept.append(text)
    return dataclasses.replace(decision, contexts=(*decision.contexts, *kept))
