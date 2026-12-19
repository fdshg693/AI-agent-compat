#!/usr/bin/env python3
"""Kilo plugin helper for the ``agent_mailbox`` scenario: ``{"cwd"}`` in on stdin,
``{"additionalContext"}`` out (empty when there is nothing to say).

Spawned by the sibling agent_mailbox.ts on the first message of a session; the plugin
decides about subagents and headless runs. Kilo has no output for the user alone, so the
text asks the agent to report. ``AGENT_MAILBOX_DISABLE=1`` turns the hook off.

Copy both agent_tooling/hooks/generated/kilo/agent_mailbox.py and its .ts sidecar into the
plugin folder of Kilo.
"""

import json
import sys

from agent_tooling.hooks.scenarios.agent_mailbox.check import check_inbox

AGENT = "kilo"


def _run():
    event = json.loads(sys.stdin.buffer.read())
    notice = check_inbox(AGENT, event.get("cwd"))
    return notice.for_agent() if notice else ""


def main():
    try:
        text = _run()
    except Exception:
        text = ""
    print(json.dumps({"additionalContext": text}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
