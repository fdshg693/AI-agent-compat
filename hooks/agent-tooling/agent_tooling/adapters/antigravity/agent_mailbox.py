#!/usr/bin/env python3
"""Antigravity adapter for the ``agent_mailbox`` scenario: at SessionStart, tell the agent
which work requests and replies arrived for this device, repository and branch.

SessionStart fires once per conversation, before the first model call. There is no output
for the user alone, so the injected text asks the agent to report. Subagent conversations
(``conversationId`` != ``rootConversationId``) are skipped. ``agy -p`` cannot be told from
an interactive run: whoever starts it sets ``AGENT_MAILBOX_DISABLE=1``.

Always prints one JSON object (``{}`` when there is nothing to say) and exits 0.

Copy the built file from agent_tooling/hooks/generated/antigravity/agent_mailbox.py and
register it as scenarios/agent_mailbox/hook.yaml says.
"""

import json
import sys

from agent_tooling.hooks.scenarios.agent_mailbox.check import check_inbox

AGENT = "antigravity"


def _session_folder(event):
    paths = event.get("workspacePaths")
    if isinstance(paths, list) and paths and isinstance(paths[0], str) and paths[0]:
        return paths[0]
    return event.get("cwd")


def _run():
    event = json.loads(sys.stdin.buffer.read())
    root = event.get("rootConversationId")
    if root and root != event.get("conversationId"):
        return {}
    notice = check_inbox(AGENT, _session_folder(event))
    if notice is None:
        return {}
    return {"injectSteps": [{"systemMessage": {"systemMessage": notice.for_agent()}}]}


def main():
    try:
        output = _run()
    except Exception:
        output = {}
    print(json.dumps(output))
    return 0


if __name__ == "__main__":
    sys.exit(main())
