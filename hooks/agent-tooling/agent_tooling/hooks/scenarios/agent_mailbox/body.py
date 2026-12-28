"""When a session starts, tell which work requests and replies arrived for this place.

A place is this device, the repository, the branch and the folder. Nothing is said when nothing arrived
or when this device is not set up. A run where nobody can be asked is skipped, and
``AGENT_MAILBOX_DISABLE=1`` turns the hook off, which is the only way for ``agy -p``.
"""

from __future__ import annotations

import json
import os

from agent_hook_kit import AddContext, Hook, SessionStart, TellUser
from agent_hook_kit.kilo import kilo_headless

from .check import check_inbox

hook = Hook("agent_mailbox")


@hook.session_start(agents=("claude", "codex"))
def tell_both(event: SessionStart) -> tuple[TellUser | AddContext, ...] | None:
    headless = _claude_headless() if event.agent == "claude" else _codex_exec(event)
    notice = None if headless else check_inbox(event.agent, event.cwd)
    if notice is None:
        return None
    if notice.context is None:
        return (TellUser(notice.user),)
    return TellUser(notice.user), AddContext(notice.context)


@hook.session_start(agents=("antigravity", "kilo"))
def tell_model(event: SessionStart) -> AddContext | None:
    """These show nothing to the user, so the text asks the model to pass it on."""
    if event.subagent == "yes" or kilo_headless(event):
        return None
    notice = check_inbox(event.agent, event.folders[0] if event.folders else event.cwd)
    return AddContext(notice.for_agent()) if notice else None


def _claude_headless() -> bool:
    """Neither variable is a documented contract; unknown values count as interactive.

    CLAUDE_CODE_ENTRYPOINT is inherited from a parent Claude Code, so it only decides for
    versions without CLAUDE_CODE_SESSION_ATTENDED.
    """
    attended = os.environ.get("CLAUDE_CODE_SESSION_ATTENDED")
    if attended is not None:
        return attended == "0"
    return os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk-")


def _codex_exec(event: SessionStart) -> bool:
    """The first line of the transcript names the source: ``exec`` for ``codex exec``.

    The transcript is not a stable format; anything unreadable counts as interactive.
    """
    try:
        with open(event.transcript_path or "", encoding="utf-8") as file:
            return json.loads(file.readline())["payload"]["source"] == "exec"
    except Exception:
        return False
