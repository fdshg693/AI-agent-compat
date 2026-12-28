"""What is particular to Cursor, Copilot, Antigravity and Kilo."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import pytest

from agent_hook_kit import (
    AddContext,
    AfterTool,
    Agent,
    Ask,
    BeforeTool,
    Continue,
    Deny,
    Event,
    Hook,
    NativeEvent,
    NativeOutput,
    PromptSubmit,
    SessionStart,
    Stop,
    ToolEvent,
)
from agent_hook_kit.antigravity import ANTIGRAVITY
from agent_hook_kit.copilot import COPILOT
from agent_hook_kit.cursor import CURSOR
from agent_hook_kit.kilo import KILO
from agent_hook_kit.testing import HookTester, ToolCall

LATE = pytest.mark.parametrize("agent", [CURSOR, COPILOT], ids=lambda agent: agent.name)


@pytest.fixture(autouse=True)
def private_temp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "temp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


def record(agent: Agent, cwd: Path) -> tuple[HookTester, list[ToolEvent]]:
    hook = Hook("record")
    events: list[ToolEvent] = []

    @hook.before_tool()
    def before(event: BeforeTool) -> Deny | None:
        events.append(event)
        return None

    @hook.after_tool()
    def after(event: AfterTool) -> None:
        events.append(event)

    return HookTester(hook, agent, cwd=cwd), events


TOOLS = [
    (CURSOR, "Read", {"path": "a"}, "read", "read"),
    (CURSOR, "Read", {"file_path": "a"}, "read", "read"),
    (CURSOR, "Grep", {"pattern": "x", "path": "a"}, "read", "read"),
    (CURSOR, "Write", {"file_path": "a"}, "write", "write"),
    (CURSOR, "Delete", {"path": "a"}, "write", "delete"),
    (CURSOR, "ApplyPatch", {"any": "*** Begin Patch\n*** Add File: a\n+x"}, "write", "write"),
    (COPILOT, "view", {"path": "a"}, "read", "read"),
    (COPILOT, "create", {"path": "a", "file_text": ""}, "write", "write"),
    (COPILOT, "edit", '{"path": "a"}', "write", "write"),
    (COPILOT, "apply_patch", "*** Begin Patch\n*** Delete File: a\n", "write", "delete"),
    (ANTIGRAVITY, "read_file", {"Path": "a"}, "read", "read"),
    (ANTIGRAVITY, "view_file", {"AbsolutePath": "a"}, "read", "read"),
    (ANTIGRAVITY, "edit_file", {"Path": "a"}, "write", "write"),
    (ANTIGRAVITY, "write_to_file", {"TargetFile": "a"}, "write", "write"),
    (KILO, "read", {"filePath": "a"}, "read", "read"),
    (KILO, "edit", {"filePath": "a"}, "write", "write"),
    (KILO, "apply_patch", {"patchText": "*** Update File: a\n@@\n"}, "write", "write"),
]


@pytest.mark.parametrize(("agent", "name", "arguments", "kind", "operation"), TOOLS)
def test_tools(
    tmp_path: Path, agent: Agent, name: str, arguments: object, kind: str, operation: str
) -> None:
    tester, events = record(agent, tmp_path)
    tester.before(ToolCall(name, arguments))  # type: ignore[arg-type]
    (event,) = events
    assert event.kind == kind
    assert name in agent.tool_names[event.kind]
    (path,) = event.paths
    assert (path.path, path.operation, path.certain) == (str(tmp_path / "a"), operation, True)


@pytest.mark.parametrize(("agent", "name"), [(CURSOR, "Grep"), (COPILOT, "glob"), (KILO, "grep")])
def test_search_without_a_path(tmp_path: Path, agent: Agent, name: str) -> None:
    tester, events = record(agent, tmp_path)
    tester.before(ToolCall(name, {"pattern": "x"}))
    assert [p.path for p in events[0].paths] == [str(tmp_path)]


@pytest.mark.parametrize(
    ("agent", "key"),
    [(CURSOR, "working_directory"), (ANTIGRAVITY, "Cwd"), (KILO, "workdir")],
)
def test_shell_paths_start_in_the_folder_of_the_call(
    tmp_path: Path, agent: Agent, key: str
) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg/a").write_text("")
    tester, events = record(agent, tmp_path)
    call = tester.samples.shell("cat a")
    tester.before(ToolCall(call.name, {**call.input, key: "pkg"}))
    assert [p.path for p in events[0].paths] == [str(tmp_path / "pkg/a")]


@pytest.mark.parametrize("agent", [CURSOR, COPILOT, ANTIGRAVITY], ids=lambda agent: agent.name)
def test_failed_tool(tmp_path: Path, agent: Agent) -> None:
    tester, events = record(agent, tmp_path)
    tester.after(tester.samples.shell("false"), "exit 1", failed=True)
    tester.after(tester.samples.shell("true"), "fine")
    failed, ok = events
    assert isinstance(failed, AfterTool) and isinstance(ok, AfterTool)
    assert (failed.outcome, failed.error) == ("failed", "exit 1")
    assert (ok.outcome, ok.error) == ("succeeded", None)


# --- output ---

DENY = [
    (CURSOR, {"permission": "deny", "user_message": "no", "agent_message": "no"}),
    (COPILOT, {"permissionDecision": "deny", "permissionDecisionReason": "no"}),
    (ANTIGRAVITY, {"decision": "deny", "reason": "no"}),
    (KILO, {"deny": "no"}),
]
ASK = [
    (COPILOT, {"permissionDecision": "ask", "permissionDecisionReason": "no"}),
    (ANTIGRAVITY, {"decision": "ask", "reason": "no"}),
]


@pytest.mark.parametrize(
    ("agent", "response", "output"),
    [(a, Deny("no"), o) for a, o in DENY] + [(a, Ask("no"), o) for a, o in ASK],
)
def test_decision_output(
    tmp_path: Path, agent: Agent, response: Deny | Ask, output: dict[str, str]
) -> None:
    hook = Hook("decide")

    @hook.before_tool()
    def decide(event: BeforeTool) -> Deny | Ask | None:
        return response

    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.before(tester.samples.shell("ls")).output == output


CONTEXT = [
    (CURSOR, {"additional_context": "x"}, {"followup_message": "x"}),
    (COPILOT, {"additionalContext": "x"}, {"decision": "block", "reason": "x"}),
    (
        ANTIGRAVITY,
        {"injectSteps": [{"systemMessage": {"systemMessage": "x"}}]},
        {"decision": "continue", "reason": "x"},
    ),
    (KILO, {"additionalContext": "x"}, None),
]


@pytest.mark.parametrize(("agent", "context", "keep_going"), CONTEXT)
def test_context_and_continue_output(
    tmp_path: Path, agent: Agent, context: object, keep_going: object
) -> None:
    hook = Hook("text")

    @hook.session_start()
    def start(event: SessionStart) -> AddContext:
        return AddContext("x")

    @hook.stop()
    def stop(event: Stop) -> Continue:
        return Continue("x")

    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.session_start().output == context
    assert tester.stop().output == keep_going


def test_cursor_prompt_denial(tmp_path: Path) -> None:
    hook = Hook("prompt")

    @hook.prompt_submit()
    def prompt(event: PromptSubmit) -> Deny:
        return Deny("no")

    result = HookTester(hook, CURSOR, cwd=tmp_path).prompt("x")
    assert result.output == {"continue": False, "user_message": "no"}


# --- context before a tool, on agents that take it later ---


def context_hook() -> tuple[Hook, list[Event]]:
    hook = Hook("context")
    events: list[Event] = []

    @hook.before_tool(tools=("shell",))
    def add(event: BeforeTool) -> AddContext | None:
        events.append(event)
        return AddContext(f"about {event.command}")

    return hook, events


@LATE
def test_context_is_added_after_a_successful_call(tmp_path: Path, agent: Agent) -> None:
    hook, events = context_hook()
    tester = HookTester(hook, agent, cwd=tmp_path)
    call = tester.samples.shell("ls")
    assert tester.before(call).context == "about ls"
    # The function still gets the event it was written for.
    assert [type(event) for event in events] == [BeforeTool]
    (step,) = tester.before_steps(call)
    assert step.payload == {**step.payload, **tester.samples.after(call, "", failed=False)}


@LATE
@pytest.mark.parametrize("wrong", ["context", "deny"])
def test_annotation_that_hides_a_response(
    tmp_path: Path, agent: Agent, wrong: str, capsys: pytest.CaptureFixture[str]
) -> None:
    hook = Hook("lie")
    if wrong == "context":

        @hook.before_tool()
        def context(event: BeforeTool) -> Deny | None:
            return AddContext("x")  # type: ignore[return-value]
    else:

        @hook.before_tool()
        def deny(event: BeforeTool) -> AddContext | None:
            return Deny("x")  # type: ignore[return-value]

    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.before(tester.samples.shell("ls")).no_opinion
    expected = "takes no context before a tool" if wrong == "context" else "has already run"
    assert expected in capsys.readouterr().err


def stored(private_temp: Path) -> list[Path]:
    return [path for path in private_temp.rglob("*") if path.is_file()]


def test_antigravity_keeps_context_until_the_next_model_call(
    tmp_path: Path, private_temp: Path
) -> None:
    hook, _ = context_hook()
    tester = HookTester(hook, ANTIGRAVITY, cwd=tmp_path)
    other = HookTester(hook, ANTIGRAVITY, cwd=tmp_path)
    for command in ("one", "two"):
        first = tester.send(tester.samples.before(tester.samples.shell(command)))
        assert first.output == {"decision": "allow"}
    assert len(stored(private_temp)) == 2
    invocation = tester.samples.relayed() or {}
    # Another conversation does not get it.
    assert other.send(invocation).output == {}
    assert tester.send(invocation).context == "about one\n\nabout two"
    assert tester.send(invocation).output == {}
    assert stored(private_temp) == []


def test_antigravity_drops_the_context_of_a_denied_call(tmp_path: Path, private_temp: Path) -> None:
    hook, _ = context_hook()

    @hook.before_tool()
    def deny(event: BeforeTool) -> Deny:
        return Deny("no")

    tester = HookTester(hook, ANTIGRAVITY, cwd=tmp_path)
    result = tester.before(tester.samples.shell("ls"))
    assert (result.deny_reason, result.context) == ("no", None)
    assert stored(private_temp) == []


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_antigravity_does_not_trust_a_folder_others_can_write_to(
    tmp_path: Path, private_temp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = private_temp / f"agent-hook-kit-{os.getuid()}"
    folder.mkdir()
    folder.chmod(0o777)
    hook, _ = context_hook()

    @hook.before_tool()
    def ask(event: BeforeTool) -> Ask:
        return Ask("sure?")

    tester = HookTester(hook, ANTIGRAVITY, cwd=tmp_path)
    # Losing the context must not lose the question.
    assert tester.before(tester.samples.shell("ls")).ask_reason == "sure?"
    assert "the context was lost" in capsys.readouterr().err


# --- identity and events ---


def test_antigravity_always_prints_json(tmp_path: Path) -> None:
    tester = HookTester(Hook("silent"), ANTIGRAVITY, cwd=tmp_path)
    assert tester.send_text("{").output == {"decision": "allow"}
    assert tester.before(tester.samples.shell("ls")).output == {"decision": "allow"}
    assert tester.after(tester.samples.shell("ls")).output == {}
    assert tester.stop().output == {}


SUBAGENTS = [
    (CURSOR, {}, ("unknown", None)),
    (COPILOT, {}, ("no", None)),
    (COPILOT, {"agentId": "a", "parentAgentId": "p"}, ("yes", "a")),
    (ANTIGRAVITY, {}, ("no", None)),
    (ANTIGRAVITY, {"conversationId": "c"}, ("yes", "c")),
    (ANTIGRAVITY, {"rootConversationId": None}, ("unknown", None)),
    (KILO, {}, ("no", None)),
    (KILO, {"session_id": "c", "parent_id": "p"}, ("yes", "c")),
]


@pytest.mark.parametrize(("agent", "extra", "expected"), SUBAGENTS)
def test_subagent(
    tmp_path: Path, agent: Agent, extra: dict[str, object], expected: tuple[str, str | None]
) -> None:
    tester, events = record(agent, tmp_path)
    tester.before(tester.samples.shell("ls"), **extra)
    assert (events[0].subagent, events[0].subagent_id) == expected


def test_kilo_session_that_could_not_be_read(tmp_path: Path) -> None:
    tester, events = record(KILO, tmp_path)
    payload = tester.samples.before(tester.samples.shell("ls"))
    text = json.dumps({**payload, "session_id": "s", "cwd": str(tmp_path)})
    tester.send_text(text)
    assert events[0].subagent == "unknown"


def test_cursor_working_directory(tmp_path: Path) -> None:
    tester, events = record(CURSOR, tmp_path)
    call = tester.samples.shell("ls")
    tester.before(call, cwd="")
    tester.before(call, cwd="/elsewhere")
    tester.before(call, workspace_roots=[])
    assert [event.cwd for event in events] == [str(tmp_path), "/elsewhere", os.getcwd()]


COPILOT_EVENTS = [
    ({"source": "startup", "initialPrompt": "x"}, "sessionStart"),
    ({"reason": "complete"}, "sessionEnd"),
    ({"prompt": "x"}, "userPromptSubmitted"),
    ({"prompt": "x", "transformedPrompt": "y"}, "userPromptTransformed"),
    ({"toolName": "bash", "toolArgs": {}}, "preToolUse"),
    ({"toolName": "bash", "toolArgs": {}, "toolResult": {}}, "postToolUse"),
    ({"toolName": "bash", "toolArgs": {}, "error": "x"}, "postToolUseFailure"),
    ({"hookName": "permissionRequest", "toolName": "bash", "toolInput": {}}, "permissionRequest"),
    ({"stopReason": "end_turn"}, "agentStop"),
    ({"stopReason": "end_turn", "agentName": "x"}, "subagentStop"),
    ({"agentName": "x"}, "subagentStart"),
    ({"hook_event_name": "Notification", "notification_type": "x"}, "notification"),
    ({"trigger": "auto"}, "preCompact"),
    ({"error": {}, "errorContext": "x"}, "errorOccurred"),
]


@pytest.mark.parametrize(("payload", "name"), COPILOT_EVENTS, ids=[n for _, n in COPILOT_EVENTS])
def test_copilot_event_is_told_from_the_keys(
    tmp_path: Path, payload: dict[str, object], name: str
) -> None:
    hook = Hook("native")
    seen: list[str] = []
    for _, other in COPILOT_EVENTS:

        @hook.native("copilot", other)
        def native(event: NativeEvent) -> None:
            seen.append(event.name)

    HookTester(hook, COPILOT, cwd=tmp_path).send(payload)
    assert seen == [name]


def test_kilo_takes_no_native_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    hook = Hook("native")

    @hook.native("kilo", "permission.asked")
    def asked(event: NativeEvent) -> NativeOutput:
        return NativeOutput({"x": 1})

    tester = HookTester(hook, KILO, cwd=tmp_path)
    assert tester.send({"hook_event_name": "permission.asked"}).output is None
    assert "takes no output from a native handler" in capsys.readouterr().err
