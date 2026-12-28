"""Events that wait for the user, the last reply, and the fields the agents name differently."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_hook_kit import (
    AddContext,
    AfterTool,
    Agent,
    BeforeTool,
    Continue,
    Event,
    Hook,
    PermissionRequest,
    Question,
    SessionStart,
    Stop,
    TellUser,
)
from agent_hook_kit.antigravity import ANTIGRAVITY
from agent_hook_kit.build import build
from agent_hook_kit.claude import CLAUDE
from agent_hook_kit.codex import CODEX
from agent_hook_kit.copilot import COPILOT
from agent_hook_kit.cursor import CURSOR
from agent_hook_kit.kilo import KILO
from agent_hook_kit.testing import HookTester, ToolCall
from helpers import kit_project

ASKED = {"questions": [{"question": "Which one?", "header": "Pick"}]}


def notification(kind: str, message: str) -> dict[str, object]:
    return {"hook_event_name": "Notification", "notification_type": kind, "message": message}


def tool(name: str, tool_input: dict[str, object], event: str = "PreToolUse") -> dict[str, object]:
    return {"hook_event_name": event, "tool_name": name, "tool_input": tool_input}


@pytest.mark.parametrize(
    ("agent", "payload"),
    [
        (CLAUDE, tool("AskUserQuestion", ASKED)),
        (CODEX, tool("request_user_input", ASKED)),
        (COPILOT, notification("elicitation_dialog", "Which one?")),
        (
            ANTIGRAVITY,
            {"hookEventName": "PreToolUse", "toolCall": {"name": "ask_question", "args": ASKED}},
        ),
        (KILO, {"hook_event_name": "question.asked", "properties": ASKED}),
    ],
    ids=lambda value: value.name if isinstance(value, Agent) else "",
)
def test_question(agent: Agent, payload: dict[str, object], tmp_path: Path) -> None:
    hook = Hook("ask")
    seen: list[Event] = []
    texts = []

    @hook.question()
    def asked(event: Question) -> None:
        texts.append(event.text)

    @hook.before_tool()
    def also_a_tool(event: BeforeTool) -> None:
        seen.append(event)

    @hook.permission_request()
    def never(event: PermissionRequest) -> None:
        raise AssertionError

    result = HookTester(hook, agent, cwd=tmp_path).send(payload)
    assert (texts, result.error) == (["Which one?"], None)
    # Where the question is a tool call, the functions for tools still see it.
    assert len(seen) == (agent in (CLAUDE, CODEX, ANTIGRAVITY))


@pytest.mark.parametrize(
    ("agent", "payload", "expected"),
    [
        (
            CLAUDE,
            tool("Bash", {"command": "git push"}, "PermissionRequest"),
            ("Bash", "git push", None),
        ),
        (
            CLAUDE,
            tool("WebFetch", {"url": "https://a"}, "PermissionRequest"),
            ("WebFetch", "https://a", None),
        ),
        (
            CODEX,
            tool("Bash", {"command": "ls", "description": "why"}, "PermissionRequest"),
            ("Bash", "ls", "why"),
        ),
        (COPILOT, notification("permission_prompt", "Allow?"), (None, None, "Allow?")),
        (
            KILO,
            {
                "hook_event_name": "permission.asked",
                "properties": {"permission": "bash", "patterns": ["git push", "ls"]},
            },
            ("bash", "git push ls", None),
        ),
    ],
)
def test_permission_request(
    agent: Agent, payload: dict[str, object], expected: tuple[str | None, ...], tmp_path: Path
) -> None:
    hook = Hook("allow")
    seen = []

    @hook.permission_request()
    def waiting(event: PermissionRequest) -> None:
        seen.append((event.tool_name, event.target, event.message))

    assert HookTester(hook, agent, cwd=tmp_path).send(payload).error is None
    assert seen == [expected]


def test_registrations_name_only_the_calls_that_wait(tmp_path: Path) -> None:
    text = """
from __future__ import annotations
from agent_hook_kit import Hook, PermissionRequest, Question
hook = Hook("demo")
@hook.question()
def a(event: Question) -> None: ...
@hook.permission_request(agents=("claude", "codex", "copilot"))
def b(event: PermissionRequest) -> None: ...
"""
    result = build(
        kit_project(tmp_path, text, "{claude: {}, codex: {}, copilot: {}, antigravity: {}}")
    )
    assert {agent: record["registrations"] for (_, agent), record in result.records.items()} == {
        "claude": [
            {"event": "PreToolUse", "matcher": "^(AskUserQuestion)$"},
            {"event": "PermissionRequest"},
        ],
        "codex": [
            {"event": "PreToolUse", "matcher": "^(request_user_input)$"},
            {"event": "PermissionRequest"},
        ],
        "copilot": [
            {"event": "notification", "matcher": "^(elicitation_dialog|permission_prompt)$"}
        ],
        "antigravity": [{"event": "PreToolUse", "matcher": "^(ask_question)$"}],
    }
    assert result.warnings == []


def last_message(agent: Agent, cwd: Path, **extra: object) -> str | None:
    hook = Hook("reply")
    seen = []

    @hook.stop()
    def stop(event: Stop) -> None:
        seen.append(event.last_message)

    assert HookTester(hook, agent, cwd=cwd).stop(**extra).error is None
    return seen[0]


def test_last_message(tmp_path: Path) -> None:
    assert last_message(CLAUDE, tmp_path, last_assistant_message="done") == "done"
    assert last_message(CURSOR, tmp_path) is None
    log = tmp_path / "log.jsonl"
    records = [
        {"type": "assistant.message", "data": {"content": "old"}},
        {"type": "assistant.message", "data": {"content": " done "}},
        {"type": "assistant.message", "data": {"content": "child"}, "agentId": "x"},
        {"type": "assistant.message", "data": {"content": ""}},
    ]
    log.write_text("".join(json.dumps(r) + "\n" for r in records) + "{broken", encoding="utf-8")
    assert last_message(COPILOT, tmp_path, transcriptPath=str(log)) == "done"
    log.write_text(
        # Longer than the part that is read, so the first line arrives cut off.
        json.dumps({"type": "PLANNER_RESPONSE", "content": "x" * 300_000})
        + "\n"
        + json.dumps({"type": "PLANNER_RESPONSE", "content": "done"}),
        encoding="utf-8",
    )
    assert last_message(ANTIGRAVITY, tmp_path, transcriptPath=str(log)) == "done"
    assert last_message(COPILOT, tmp_path, transcriptPath=str(tmp_path / "none")) is None


@pytest.mark.parametrize("agent", [CLAUDE, CODEX], ids=lambda agent: agent.name)
def test_text_for_the_user(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("tell")

    @hook.session_start()
    def start(event: SessionStart) -> tuple[AddContext, TellUser]:
        return AddContext("model"), TellUser("user")

    @hook.stop()
    def stop(event: Stop) -> TellUser | Continue:
        return TellUser("gave up") if event.continued else Continue("more")

    tester = HookTester(hook, agent, cwd=tmp_path)
    result = tester.session_start()
    assert (result.context, result.user_text) == ("model", "user")
    assert tester.stop().continue_reason == "more"
    # Codex rejects any other key here.
    assert tester.stop(continued=True).output == {"systemMessage": "gave up"}


def test_fields_the_agents_name_differently(tmp_path: Path) -> None:
    hook = Hook("fields")
    seen: list[Event] = []

    @hook.session_start()
    def start(event: SessionStart) -> None:
        seen.append(event)

    def send(agent: Agent, **extra: object) -> Event:
        HookTester(hook, agent, cwd=tmp_path).session_start(**extra)
        return seen[-1]

    assert send(CURSOR, workspace_roots=["/a/", "/b", 1]).folders == ("/a", "/b")
    assert send(ANTIGRAVITY, workspacePaths=["/a"]).folders == ("/a",)
    assert send(CODEX, transcript_path="/t").transcript_path == "/t"
    assert send(COPILOT, parentAgentId="p").parent_session_id == "p"
    child = send(ANTIGRAVITY, conversationId="c", rootConversationId="r")
    assert (child.session_id, child.parent_session_id) == ("c", "r")
    assert send(KILO, parent_id="p").parent_session_id == "p"
    assert send(CLAUDE).parent_session_id is None


def test_every_finished_call_is_counted(tmp_path: Path) -> None:
    hook = Hook("count")
    seen = []

    @hook.after_tool()
    def count(event: AfterTool) -> None:
        seen.append((event.tool_name, event.paths))

    result = HookTester(hook, CLAUDE, cwd=tmp_path).after(ToolCall("Read", {}))
    assert (seen, result.error) == ([("Read", ())], None)
