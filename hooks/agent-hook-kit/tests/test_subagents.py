"""Subagents that start and stop. The payloads are what the agents sent (Cursor's: documented)."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_hook_kit import (
    AddContext,
    Agent,
    Continue,
    Event,
    Hook,
    NativeEvent,
    Stop,
    SubagentStart,
    SubagentStop,
    TellUser,
)
from agent_hook_kit.antigravity import ANTIGRAVITY
from agent_hook_kit.build import build
from agent_hook_kit.claude import CLAUDE
from agent_hook_kit.cli import main
from agent_hook_kit.codex import CODEX
from agent_hook_kit.copilot import COPILOT
from agent_hook_kit.cursor import CURSOR
from agent_hook_kit.kilo import KILO
from agent_hook_kit.testing import HookTester
from helpers import kit_project

CHILD = {"session_id": "parent", "agent_id": "child", "agent_type": "explore"}
COPILOT_CHILD = {
    "sessionId": "parent",
    "agentId": "child",
    "agentType": "explore",
    "agentName": "explore",
    "parentAgentId": "parent",
}
STARTS = [
    (CLAUDE, {"hook_event_name": "SubagentStart", **CHILD}),
    (CODEX, {"hook_event_name": "SubagentStart", "turn_id": "t", **CHILD}),
    (
        CURSOR,
        {
            "hook_event_name": "subagentStart",
            "conversation_id": "parent",
            "subagent_id": "child",
            "subagent_type": "explore",
            "parent_conversation_id": "parent",
        },
    ),
    (COPILOT, COPILOT_CHILD),
]
ANSWER = {"stop_hook_active": True, "last_assistant_message": "done"}
STOPS = [
    (CLAUDE, {"hook_event_name": "SubagentStop", **CHILD, **ANSWER}),
    (CODEX, {"hook_event_name": "SubagentStop", **CHILD, **ANSWER}),
    (
        CURSOR,
        {
            "hook_event_name": "subagentStop",
            "conversation_id": "parent",
            "subagent_type": "explore",
            "status": "completed",
            "summary": "done",
            "loop_count": 1,
        },
    ),
    (
        COPILOT,
        {**COPILOT_CHILD, "response": "done", "stopReason": "end_turn", "stop_hook_active": True},
    ),
]


def names(value: object) -> str:
    return value.name if isinstance(value, Agent) else ""


def watcher() -> tuple[Hook, list[Event]]:
    hook = Hook("watch")
    seen: list[Event] = []

    @hook.subagent_start()
    def start(event: SubagentStart) -> None:
        seen.append(event)

    @hook.subagent_stop()
    def stop(event: SubagentStop) -> None:
        seen.append(event)

    @hook.stop()
    def main_stop(event: Stop) -> None:
        seen.append(event)

    return hook, seen


@pytest.mark.parametrize(("agent", "payload"), STARTS, ids=names)
def test_start(agent: Agent, payload: dict[str, object], tmp_path: Path) -> None:
    hook, seen = watcher()
    assert HookTester(hook, agent, cwd=tmp_path).send(payload).error is None
    (event,) = seen
    assert isinstance(event, SubagentStart)
    assert (event.agent_type, event.session_id) == ("explore", "parent")
    assert (event.subagent, event.subagent_id) == ("yes", "child")
    known = agent in (CURSOR, COPILOT)
    assert event.parent_session_id == ("parent" if known else None)


@pytest.mark.parametrize(("agent", "payload"), STOPS, ids=names)
def test_stop(agent: Agent, payload: dict[str, object], tmp_path: Path) -> None:
    hook, seen = watcher()
    assert HookTester(hook, agent, cwd=tmp_path).send(payload).error is None
    (event,) = seen
    assert isinstance(event, SubagentStop)
    assert (event.agent_type, event.continued, event.last_message) == ("explore", True, "done")
    assert (event.session_id, event.subagent) == ("parent", "yes")
    assert event.subagent_id == (None if agent is CURSOR else "child")


@pytest.mark.parametrize("agent", [CLAUDE, CODEX, CURSOR, COPILOT], ids=names)
def test_responses(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("answer")

    @hook.subagent_start(agents=("claude", "codex", "copilot"))
    def start(event: SubagentStart) -> AddContext:
        return AddContext(f"rules for {event.agent_type}")

    @hook.subagent_stop()
    def stop(event: SubagentStop) -> Continue | None:
        return None if event.continued else Continue("more")

    tester = HookTester(hook, agent, cwd=tmp_path)
    context = None if agent is CURSOR else "rules for Explore"
    assert tester.subagent_start("Explore").context == context
    result = tester.subagent_stop()
    assert (result.continue_reason, result.deny_reason, result.error) == ("more", None, None)
    assert tester.subagent_stop(continued=True).output is None
    # Reading the output of a raw payload gives the same answer.
    raw = tester.samples.subagent_stop("x", "parent", False)
    assert tester.send(raw).continue_reason == "more"


@pytest.mark.parametrize("agent", [CLAUDE, CODEX], ids=names)
def test_text_for_the_user(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("tell")

    @hook.subagent_start()
    def start(event: SubagentStart) -> tuple[AddContext, TellUser]:
        return AddContext("model"), TellUser("user")

    @hook.subagent_stop()
    def stop(event: SubagentStop) -> TellUser:
        return TellUser("ended")

    tester = HookTester(hook, agent, cwd=tmp_path)
    result = tester.subagent_start()
    assert (result.context, result.user_text) == ("model", "user")
    # Codex rejects any other key here.
    assert tester.subagent_stop().output == {"systemMessage": "ended"}


def test_claude_helpers_are_not_subagents(tmp_path: Path) -> None:
    hook, seen = watcher()
    raw: list[str] = []

    @hook.native("claude", "SubagentStop")
    def native(event: NativeEvent) -> None:
        raw.append(event.name)

    tester = HookTester(hook, CLAUDE, cwd=tmp_path)
    assert tester.subagent_stop("").error is None
    assert (seen, raw) == ([], ["SubagentStop"])


def test_copilot_also_stops_inside_the_subagent(tmp_path: Path) -> None:
    hook, seen = watcher()
    payload = {key: value for key, value in COPILOT_CHILD.items() if key != "agentName"}
    payload["sessionId"] = "child"
    HookTester(hook, COPILOT, cwd=tmp_path).send({**payload, "stopReason": "end_turn"})
    (event,) = seen
    assert isinstance(event, Stop)
    assert (event.session_id, event.subagent_id) == ("child", "child")


@pytest.mark.parametrize("agent", [ANTIGRAVITY, KILO], ids=names)
def test_agents_without_the_events(agent: Agent, tmp_path: Path) -> None:
    tester = HookTester(watcher()[0], agent, cwd=tmp_path)
    with pytest.raises(ValueError, match="has no SubagentStart event"):
        tester.subagent_start()
    with pytest.raises(ValueError, match="has no SubagentStop event"):
        tester.subagent_stop()


BODY = """
from __future__ import annotations
from agent_hook_kit import AddContext, Hook, Stop, SubagentStart, SubagentStop
hook = Hook("demo")
@hook.subagent_start(agents=("claude", "codex", "copilot"))
def start(event: SubagentStart) -> AddContext:
    return AddContext(f"rules for {event.agent_type}")
@hook.subagent_stop()
def stop(event: SubagentStop) -> None: ...
@hook.stop(agents=("kilo",))
def other(event: Stop) -> None: ...
"""


def test_build(tmp_path: Path) -> None:
    agents = "{claude: {}, codex: {}, cursor: {}, copilot: {}, kilo: {}}"
    result = build(kit_project(tmp_path, BODY, agents))
    found = {
        agent: [r["event"] for r in record["registrations"]]
        for (_, agent), record in result.records.items()
    }
    assert found == {
        "claude": ["SubagentStart", "SubagentStop"],
        "codex": ["SubagentStart", "SubagentStop"],
        "cursor": ["subagentStop"],
        "copilot": ["subagentStart", "subagentStop"],
        "kilo": [],
    }
    assert result.warnings == ["demo: kilo never calls stop: it has no SubagentStop event"]


@pytest.mark.parametrize("agent", ["claude", "codex", "copilot"])
def test_run(agent: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    kit_project(tmp_path, BODY, "{claude: {}, codex: {}, copilot: {}}")
    command = ["run", "demo", "--project", str(tmp_path), "--agent", agent]
    assert main([*command, "--subagent-start", "Explore"]) == 0
    assert "rules for Explore" in capsys.readouterr().out
    assert main([*command, "--subagent-stop", "Explore"]) == 0
    assert "no opinion" in capsys.readouterr().out
