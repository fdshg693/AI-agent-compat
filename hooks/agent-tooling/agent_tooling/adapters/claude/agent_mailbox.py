#!/usr/bin/env python3
"""Claude Code adapter for the ``agent_mailbox`` scenario: at SessionStart, tell the user
(``systemMessage``) and Claude (``additionalContext``) which work requests and replies
arrived for this device, repository and branch.

Register it for ``startup|resume|clear``; ``compact`` and ``fork`` continue the same work.
Headless runs (``claude -p``, the Agent SDK) are skipped because nobody can be asked.
``AGENT_MAILBOX_DISABLE=1`` turns the hook off. Prints nothing when nothing arrived or
this device is not set up. Fail-open: always exits 0.

Copy the built file from agent_tooling/hooks/generated/claude/agent_mailbox.py and
register it as scenarios/agent_mailbox/hook.yaml says.
"""

import json
import os
import sys

from agent_tooling.hooks.scenarios.agent_mailbox.check import check_inbox

AGENT = "claude"


def is_headless():
    """Neither variable is a documented contract; unknown values count as interactive.

    CLAUDE_CODE_ENTRYPOINT is inherited from a parent Claude Code, so it only decides for
    versions without CLAUDE_CODE_SESSION_ATTENDED.
    """
    attended = os.environ.get("CLAUDE_CODE_SESSION_ATTENDED")
    if attended is not None:
        return attended == "0"
    return os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk-")


def _run():
    event = json.loads(sys.stdin.buffer.read())
    if is_headless():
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
