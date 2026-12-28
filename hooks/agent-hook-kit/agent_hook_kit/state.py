"""``Once``: do something once per session or per agent, such as adding a text.

Import it from here; the package itself does not export it.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import time
import typing

from .events import Event
from .folders import _ahk_private_folder

_ahk_STATE_VARIABLE = "AGENT_HOOK_KIT_STATE"
# A conversation that is resumed later than this gets everything once more.
_ahk_STATE_DAYS = 14


class Once:
    """Remembers keys between runs of a hook. Hooks may run at the same time.

    ``scope="session"`` keeps one record per ``session_id``, which Claude Code and Codex share
    with their subagents. ``scope="agent"`` keeps the main agent and every subagent apart; use
    it for context, because a subagent does not see what was added to its parent.
    """

    def __init__(
        self, hook_id: str, event: Event, *, scope: typing.Literal["session", "agent"]
    ) -> None:
        self._owner = _ahk_record_owner(hook_id, event, scope)

    def claim(self, key: str) -> bool:
        """True the first time for ``key``, and whenever it cannot be recorded.

        Claim only what is really delivered: a claimed text that is then cut off is lost.
        """
        if self._owner is None:
            return True
        try:
            folder = _ahk_record_folder(self._owner)
            path = os.path.join(folder, _ahk_digest(key))
        except OSError:
            return True
        try:
            # Of several processes, only one can create the file.
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            return False
        except OSError:
            return True
        return True

    def reset(self) -> None:
        """Forget the keys of this scope, such as after a compaction."""
        if self._owner is not None:
            with contextlib.suppress(OSError):
                _ahk_empty_folder(os.path.join(_ahk_records_root(), self._owner))


def _ahk_digest(text: str) -> str:
    # A path may hold bytes that are not valid text.
    return hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()


def _ahk_record_owner(hook_id: str, event: Event, scope: str) -> str | None:
    """The folder name of a record. None when the payload does not tell whose it is."""
    session = event.session_id
    if session is None:
        return None
    if scope == "session":
        return _ahk_digest(json.dumps([hook_id, event.agent, scope, session]))
    if event.subagent == "yes":
        if event.subagent_id is None:
            return None
        # Copilot reports the parent's session at the start and the end of a subagent, and the
        # subagent's own in between.
        session = event.parent_session_id or session
    return _ahk_digest(json.dumps([hook_id, event.agent, scope, session, event.subagent_id]))


def _ahk_records_root() -> str:
    chosen = os.environ.get(_ahk_STATE_VARIABLE)
    if not chosen:
        return _ahk_private_folder("once")
    # A folder of its own, because old folders in it are deleted.
    root = os.path.join(chosen, "once")
    os.makedirs(root, exist_ok=True)
    return root


def _ahk_record_folder(owner: str) -> str:
    root = _ahk_records_root()
    folder = os.path.join(root, owner)
    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        return folder
    _ahk_delete_old_records(root)
    return folder


def _ahk_delete_old_records(root: str) -> None:
    oldest = time.time() - _ahk_STATE_DAYS * 24 * 60 * 60
    for name in os.listdir(root):
        folder = os.path.join(root, name)
        # Another process may be deleting the same folder.
        with contextlib.suppress(OSError):
            if re.fullmatch("[0-9a-f]{64}", name) and os.stat(folder).st_mtime < oldest:
                _ahk_empty_folder(folder)
                os.rmdir(folder)


def _ahk_empty_folder(folder: str) -> None:
    for name in os.listdir(folder):
        # Already deleted by another process, or still open in one on Windows.
        with contextlib.suppress(OSError):
            os.unlink(os.path.join(folder, name))
