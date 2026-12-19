#!/usr/bin/env python3
"""Codex adapter for the ``agent_mailbox`` scenario: at SessionStart, tell the user
(``systemMessage``) and Codex (``additionalContext``) which work requests and replies
arrived for this device, repository and branch.

Codex fires SessionStart with the first input, not when it opens. Register it for
``startup|resume|clear``. ``codex exec`` is skipped because nobody can be asked.
``AGENT_MAILBOX_DISABLE=1`` turns the hook off. Prints nothing when nothing arrived or
this device is not set up. Fail-open: always exits 0.

Copy the built file from agent_tooling/hooks/generated/codex/agent_mailbox.py and
register it as scenarios/agent_mailbox/hook.yaml says.
"""

import json
import sys

from agent_tooling.hooks.scenarios.agent_mailbox.check import check_inbox

AGENT = "codex"


def is_headless(event):
    """``source`` in the first line of the transcript is ``exec`` for ``codex exec``.

    The transcript is not a stable format; anything unreadable counts as interactive.
    """
    try:
        with open(event["transcript_path"], encoding="utf-8") as file:
            return json.loads(file.readline())["payload"]["source"] == "exec"
    except Exception:
        return False


def _run():
    event = json.loads(sys.stdin.buffer.read())
    if is_headless(event):
        return
    notice = check_inbox(AGENT, event.get("cwd"))
    if notice is None:
        return
    output = {"systemMessage": notice.user}
    if notice.context is not None:
        output["hookSpecificOutput"] = {
            "hookEventName": "SessionStart",
            "additionalContext": notice.context,
        }
    print(json.dumps(output))


def main():
    try:
        _run()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
