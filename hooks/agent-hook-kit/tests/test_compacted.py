"""The end of a compaction, which the agents tell in different ways."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_hook_kit import Agent, Compacted, Event, Hook, NativeEvent, SessionStart, TellUser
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

CHILD = {"agent_id": "child", "agent_type": "explore"}


def names(value: object) -> str:
    return value.name if isinstance(value, Agent) else ""


def watcher() -> tuple[Hook, list[Event]]:
    hook = Hook("watch")
    seen: list[Event] = []

    @hook.compacted()
    def compacted(event: Compacted) -> None:
        seen.append(event)

    return hook, seen


@pytest.mark.parametrize(
    ("agent", "payload", "child"),
    [
        (CLAUDE, {"hook_event_name": "SessionStart", "source": "compact"}, CHILD),
        (CODEX, {"hook_event_name": "PostCompact", "trigger": "auto"}, CHILD),
        (
            KILO,
            {"hook_event_name": "session.compacted", "properties": {}},
            {"session_id": "child", "parent_id": "root"},
        ),
    ],
    ids=names,
)
def test_main_and_subagent(
    agent: Agent, payload: dict[str, object], child: dict[str, object], tmp_path: Path
) -> None:
    hook, seen = watcher()
    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.send(payload).error is None
    assert tester.send({**payload, **child}).error is None
    assert [type(event) for event in seen] == [Compacted, Compacted]
    assert [(event.subagent, event.subagent_id) for event in seen] == [
        ("no", None),
        ("yes", "child"),
    ]


@pytest.mark.parametrize(
    ("agent", "payload"),
    [
        # The other event of the same compaction, or one that is not a compaction.
        (CLAUDE, {"hook_event_name": "PostCompact", "trigger": "auto"}),
        (CLAUDE, {"hook_event_name": "PreCompact", "trigger": "auto"}),
        (CLAUDE, {"hook_event_name": "SessionStart", "source": "startup"}),
        (CLAUDE, {"hook_event_name": "SessionStart", "source": "clear"}),
        (CODEX, {"hook_event_name": "SessionStart", "source": "compact"}),
        (CODEX, {"hook_event_name": "PreCompact", "trigger": "auto"}),
        (CURSOR, {"hook_event_name": "preCompact", "trigger": "auto"}),
        (COPILOT, {"trigger": "auto"}),
    ],
    ids=names,
)
def test_only_the_end_and_only_once(
    agent: Agent, payload: dict[str, object], tmp_path: Path
) -> None:
    hook, seen = watcher()
    assert HookTester(hook, agent, cwd=tmp_path).send(payload).error is None
    assert seen == []


@pytest.mark.parametrize("agent", [CLAUDE, CODEX], ids=names)
def test_text_for_the_user(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("tell")

    @hook.compacted()
    def compacted(event: Compacted) -> TellUser:
        return TellUser("cleared")

    # Codex rejects any other key here.
    assert HookTester(hook, agent, cwd=tmp_path).compacted().output == {"systemMessage": "cleared"}


def test_claude_calls_both_functions_in_order(tmp_path: Path) -> None:
    hook, seen = watcher()

    @hook.session_start()
    def start(event: SessionStart) -> None:
        seen.append(event)

    @hook.native("claude", "SessionStart")
    def native(event: NativeEvent) -> None:
        seen.append(event)

    tester = HookTester(hook, CLAUDE, cwd=tmp_path)
    tester.compacted()
    assert [type(event) for event in seen] == [Compacted, SessionStart, NativeEvent]
    seen.clear()
    tester.session_start("resume")
    assert [type(event) for event in seen] == [SessionStart, NativeEvent]


@pytest.mark.parametrize("agent", [CURSOR, COPILOT, ANTIGRAVITY], ids=names)
def test_agents_without_the_event(agent: Agent, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="has no Compacted event"):
        HookTester(watcher()[0], agent, cwd=tmp_path).compacted()


BODY = """
from __future__ import annotations
from agent_hook_kit import Compacted, Hook, SessionStart, TellUser
hook = Hook("demo")
@hook.compacted(agents=("claude", "codex"))
def compacted(event: Compacted) -> TellUser:
    return TellUser("cleared")
@hook.compacted(agents=("kilo",))
def quiet(event: Compacted) -> None: ...
"""
START = """
@hook.session_start()
def start(event: SessionStart) -> None: ...
"""


def test_registrations(tmp_path: Path) -> None:
    def registered(name: str, body: str) -> dict[str, object]:
        result = build(kit_project(tmp_path / name, body, "{claude: {}, codex: {}, kilo: {}}"))
        assert result.warnings == []
        assert '"session.compacted": null' in result.files["kilo/demo.ts"].decode()
        return {agent: record["registrations"] for (_, agent), record in result.records.items()}

    assert registered("alone", BODY) == {
        "claude": [{"event": "SessionStart", "matcher": "^(compact)$"}],
        "codex": [{"event": "PostCompact"}],
        "kilo": [],
    }
    # Every start is wanted now, and there is still one registration for the event.
    assert registered("both", BODY + START) == {
        "claude": [{"event": "SessionStart"}],
        "codex": [{"event": "PostCompact"}, {"event": "SessionStart"}],
        "kilo": [],
    }


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_run(agent: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    kit_project(tmp_path, BODY)
    command = ["run", "demo", "--project", str(tmp_path), "--agent", agent, "--compacted"]
    assert main(command) == 0
    assert "cleared" in capsys.readouterr().out
