"""Events, responses and tool arguments that belong to one agent."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_hook_kit import (
    AddContext,
    AfterTool,
    Agent,
    AgentEvent,
    Ask,
    BeforeTool,
    Deny,
    Event,
    Hook,
    PromptSubmit,
    Stop,
    TellUser,
)
from agent_hook_kit.antigravity import (
    ANTIGRAVITY,
    AntigravityModelCall,
    AntigravityStopped,
    antigravity_asks_review,
)
from agent_hook_kit.build import BuildError, build
from agent_hook_kit.claude import (
    CLAUDE,
    ClaudeAllowWithInput,
    ClaudeCwdChanged,
    ClaudeFeedback,
    ClaudeNotification,
    ClaudePromptExpansion,
    ClaudeReplaceResult,
    claude_allow_with_command,
    claude_read,
    claude_read_result,
    claude_skill,
    claude_web_fetch_result,
)
from agent_hook_kit.codex import CODEX, CodexInterrupt
from agent_hook_kit.kilo import (
    KILO,
    KiloAnswered,
    KiloSession,
    KiloSessionChanged,
    KiloSessionDeleted,
    kilo_headless,
    kilo_needs,
    kilo_root_session,
)
from agent_hook_kit.testing import HookTester, ToolCall
from helpers import kit_project


@pytest.mark.parametrize(
    ("agent", "event_type", "payload", "expected"),
    [
        (
            CLAUDE,
            ClaudeCwdChanged,
            {"hook_event_name": "CwdChanged", "new_cwd": "/n"},
            {"new_cwd": "/n"},
        ),
        (
            CLAUDE,
            ClaudePromptExpansion,
            {
                "hook_event_name": "UserPromptExpansion",
                "expansion_type": "slash_command",
                "command_name": "task",
                "command_args": "a b",
            },
            {"expansion_type": "slash_command", "command_name": "task", "command_args": "a b"},
        ),
        (
            CLAUDE,
            ClaudeNotification,
            {"hook_event_name": "Notification", "title": "T", "message": 1},
            {"title": "T", "message": None, "notification_type": None},
        ),
        (CODEX, CodexInterrupt, {"hook_event_name": "Interrupt"}, {}),
        (
            ANTIGRAVITY,
            AntigravityModelCall,
            {"hookEventName": "PreInvocation", "invocationNum": 0},
            {"invocation": 0},
        ),
        (
            ANTIGRAVITY,
            AntigravityStopped,
            {
                "hookEventName": "Stop",
                "terminationReason": "ERROR",
                "error": "e",
                "fullyIdle": True,
            },
            {"reason": "ERROR", "error": "e", "fully_idle": True, "last_message": None},
        ),
        (
            KILO,
            KiloSessionChanged,
            {
                "hook_event_name": "session.deleted",
                "properties": {"info": {"directory": "/d"}},
                "pid": 7,
            },
            {"change": "deleted", "directory": "/d", "pid": 7},
        ),
        (KILO, KiloSessionDeleted, {"hook_event_name": "session.deleted"}, {}),
        (KILO, KiloAnswered, {"hook_event_name": "question.rejected"}, {}),
    ],
    ids=lambda value: getattr(value, "__name__", None),
)
def test_event(
    agent: Agent,
    event_type: type[AgentEvent],
    payload: dict[str, object],
    expected: dict[str, object],
    tmp_path: Path,
) -> None:
    hook = Hook("own")
    seen: list[AgentEvent] = []

    @hook.on(event_type)
    def take(event: AgentEvent) -> None:
        seen.append(event)

    tester = HookTester(hook, agent, cwd=tmp_path)
    tester.session_start()
    assert not seen
    assert tester.send(payload).error is None
    assert type(seen[0]) is event_type
    assert {key: getattr(seen[0], key) for key in expected} == expected
    assert (seen[0].agent, seen[0].session_id) == (agent.name, tester.session_id)


def test_context_for_an_own_event(tmp_path: Path) -> None:
    hook = Hook("expand")

    @hook.on(ClaudePromptExpansion)
    def expand(event: ClaudePromptExpansion) -> AddContext | None:
        return AddContext("noted")

    result = HookTester(hook, CLAUDE, cwd=tmp_path).send({"hook_event_name": "UserPromptExpansion"})
    assert result.output == {
        "hookSpecificOutput": {"hookEventName": "UserPromptExpansion", "additionalContext": "noted"}
    }


def test_changed_command(tmp_path: Path) -> None:
    hook = Hook("env")

    @hook.before_tool(tools=("shell",), agents=("claude",))
    def change(event: BeforeTool) -> tuple[ClaudeAllowWithInput | TellUser | Ask, ...]:
        changed = claude_allow_with_command(event, f"export A=1\n{event.command}")
        if event.command == "rm":
            return changed, Ask("sure?")
        return changed, TellUser("injected")

    tester = HookTester(hook, CLAUDE, cwd=tmp_path)
    assert tester.before(ToolCall("Bash", {"command": "ls", "timeout": 5})).output == {
        "systemMessage": "injected",
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "updatedInput": {"command": "export A=1\nls", "timeout": 5},
        },
    }
    # The approval that comes with the change must not override the question.
    asked = tester.before(tester.samples.shell("rm")).output
    assert asked is not None
    assert asked["hookSpecificOutput"]["permissionDecision"] == "ask"
    assert asked["hookSpecificOutput"]["updatedInput"] == {"command": "export A=1\nrm"}


def test_denial_wins_over_a_changed_command(tmp_path: Path) -> None:
    hook = Hook("both")

    @hook.before_tool(agents=("claude",))
    def change(event: BeforeTool) -> ClaudeAllowWithInput:
        return claude_allow_with_command(event, "x")

    @hook.before_tool()
    def deny(event: BeforeTool) -> Deny:
        return Deny("no")

    tester = HookTester(hook, CLAUDE, cwd=tmp_path)
    assert tester.before(tester.samples.shell("ls")).output == {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "no",
        }
    }


def test_results_can_be_replaced(tmp_path: Path) -> None:
    hook = Hook("sum")

    @hook.after_tool(agents=("claude",))
    def replace(event: AfterTool) -> tuple[ClaudeReplaceResult | AddContext, ...] | None:
        read, page = claude_read_result(event), claude_web_fetch_result(event)
        if read is not None:
            return read.replaced("short"), AddContext(f"was {read.content}")
        return (page.replaced(f"{page.prompt} {page.code}"),) if page else None

    def specific(call: ToolCall, result: object) -> dict[str, object] | None:
        output = HookTester(hook, CLAUDE, cwd=tmp_path).after(call, result).output
        return output["hookSpecificOutput"] if output else None

    file = {"filePath": "/a", "content": "long", "startLine": 3, "numLines": 1, "totalLines": 9}
    assert specific(ToolCall("Read", {"file_path": "/a"}), {"type": "text", "file": file}) == {
        "hookEventName": "PostToolUse",
        "additionalContext": "was long",
        "updatedToolOutput": {"type": "text", "file": {**file, "content": "short"}},
    }
    fetched = {"url": "u", "code": 200, "codeText": "OK", "bytes": 4, "result": "text", "new": 1}
    assert specific(ToolCall("WebFetch", {"url": "u", "prompt": "p"}), fetched) == {
        "hookEventName": "PostToolUse",
        "updatedToolOutput": {**fetched, "result": "p 200"},
    }
    for odd in ("text", {"type": "image", "file": {}}, {"type": "text", "file": 1}):
        assert specific(ToolCall("Read", {"file_path": "/a"}), odd) is None


def test_feedback_after_a_failed_tool(tmp_path: Path) -> None:
    hook = Hook("nudge")

    @hook.after_tool(agents=("claude",))
    def nudge(event: AfterTool) -> ClaudeFeedback:
        return ClaudeFeedback("stop repeating")

    tester = HookTester(hook, CLAUDE, cwd=tmp_path)
    assert tester.after(tester.samples.shell("ls"), "x", failed=True).output == {
        "decision": "block",
        "reason": "stop repeating",
    }


def test_arguments(tmp_path: Path) -> None:
    hook = Hook("args")
    seen: list[object] = []

    @hook.before_tool(agents=("claude", "antigravity"))
    def read(event: BeforeTool) -> None:
        seen.append((claude_read(event), claude_skill(event), antigravity_asks_review(event)))

    def of(agent: Agent, name: str, **values: object) -> object:
        HookTester(hook, agent, cwd=tmp_path).before(ToolCall(name, values))
        return seen[-1]

    found, _, _ = of(CLAUDE, "Read", file_path="a", offset=2, limit="x")  # type: ignore[misc]
    assert (found.path, found.offset, found.limit) == ("a", 2, None)
    assert of(CLAUDE, "Skill", skill=" p:name ") == (None, "p:name", False)
    assert of(CLAUDE, "Skill", skill="") == (None, None, False)
    review = {"RequestFeedback": True}
    assert of(ANTIGRAVITY, "write_file", Path="a", ArtifactMetadata=review) == (None, None, True)


def test_the_build_knows_them(tmp_path: Path) -> None:
    text = """
from __future__ import annotations
from agent_hook_kit import AddContext, BeforeTool, Hook
from agent_hook_kit.claude import ClaudeAllowWithInput, ClaudePromptExpansion
from agent_hook_kit.kilo import KiloAnswered
hook = Hook("demo")
@hook.on(ClaudePromptExpansion)
def a(event: ClaudePromptExpansion) -> AddContext | None:
    return None
@hook.on(KiloAnswered)
def b(event: KiloAnswered) -> None: ...
@hook.before_tool(agents=("claude",))
def c(event: BeforeTool) -> ClaudeAllowWithInput | None:
    return None
"""
    result = build(kit_project(tmp_path, text, "{claude: {}, kilo: {}}"))
    assert result.records["demo", "claude"]["registrations"] == [
        {"event": "UserPromptExpansion"},
        {"event": "PreToolUse"},
    ]
    assert b"question.replied" in result.files["kilo/demo.ts"]
    # A shared body must not drag the conversions of other agents into a hook.
    assert b"_ahk_kilo_parse" not in result.files["claude/demo.py"]
    with pytest.raises(BuildError, match="codex.*another agent's response"):
        everywhere = text.replace('agents=("claude",)', "")
        build(kit_project(tmp_path / "x", everywhere, "{codex: {}}"))


def test_one_function_for_several_events(tmp_path: Path) -> None:
    hook = Hook("many")
    seen = []

    @hook.on(CodexInterrupt, KiloAnswered)
    @hook.stop()
    def take(event: Event) -> None:
        seen.append(type(event).__name__)

    HookTester(hook, CODEX, cwd=tmp_path).send({"hook_event_name": "Interrupt"})
    kilo = HookTester(hook, KILO, cwd=tmp_path)
    kilo.send({"hook_event_name": "permission.replied"})
    kilo.stop()
    assert seen == ["CodexInterrupt", "KiloAnswered", "Stop"]


def test_what_kilo_is_asked_for_must_be_declared(tmp_path: Path) -> None:
    plain, declared = Hook("plain"), Hook("declared")
    seen: list[object] = []

    @plain.stop()
    def message(event: Stop) -> None:
        seen.append(event.last_message)

    @plain.prompt_submit()
    def root(event: PromptSubmit) -> None:
        seen.append(kilo_root_session(event))

    @declared.prompt_submit()
    @declared.stop()
    @kilo_needs("last_message")
    @kilo_needs("root_session")
    def both(event: Event) -> None:
        seen.append(kilo_root_session(event))
        if isinstance(event, Stop):
            seen.append(event.last_message)

    tester = HookTester(plain, KILO, cwd=tmp_path)
    assert "@kilo_needs('last_message')" in (tester.stop().error or "")
    assert "@kilo_needs('root_session')" in (tester.prompt("x").error or "")
    with pytest.raises(ValueError, match="only to a function with @kilo_needs"):
        tester.stop(last_message="done")
    assert seen == []

    # Another agent has the message anyway, and no root to give.
    claude = HookTester(plain, CLAUDE, cwd=tmp_path)
    assert claude.stop(last_assistant_message="done").error is None
    assert claude.prompt("x").error is None
    assert seen == ["done", None]
    seen.clear()

    tester = HookTester(declared, KILO, cwd=tmp_path)
    own = KiloSession(tester.session_id, str(tmp_path))
    for result in (
        tester.stop(),
        tester.stop(last_message="done", parent_id="top"),
        tester.prompt("x", root_session=None),
    ):
        assert result.error is None
    assert seen == [own, None, KiloSession("top", str(tmp_path)), "done", None]
    with pytest.raises(ValueError, match="only to a function"):
        tester.prompt("x", last_message="done")


def test_kilo_headless(tmp_path: Path) -> None:
    hook = Hook("headless")
    seen: list[object] = []

    @hook.prompt_submit()
    def take(event: PromptSubmit) -> None:
        seen.append(kilo_headless(event))

    kilo = HookTester(hook, KILO, cwd=tmp_path)
    kilo.prompt("x")
    kilo.prompt("x", headless=True)
    kilo.prompt("x", headless=None)
    HookTester(hook, CLAUDE, cwd=tmp_path).prompt("x", headless=True)
    assert seen == [False, True, None, None]


def test_kilo_needs_names() -> None:
    for names in ((), ("root",)):
        with pytest.raises(ValueError, match="name one or more"):
            kilo_needs(*names)
