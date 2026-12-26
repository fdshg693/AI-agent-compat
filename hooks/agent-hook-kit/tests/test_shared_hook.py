"""One hook body, run through every agent."""

from __future__ import annotations

import os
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
    Hook,
    NativeEvent,
    NativeOutput,
    PromptSubmit,
    SessionEnd,
    SessionStart,
    Stop,
)
from agent_hook_kit.claude import CLAUDE, claude_payload
from agent_hook_kit.codex import CODEX, codex_payload
from agent_hook_kit.testing import HookTester, ToolCall

AGENTS = [CLAUDE, CODEX]
# What the type of each decorator allows.
RESPONSES = {
    SessionStart: {AddContext},
    SessionEnd: set(),
    PromptSubmit: {Deny, AddContext},
    BeforeTool: {Deny, Ask, AddContext},
    AfterTool: {AddContext},
    Stop: {Continue},
}


@pytest.fixture(params=AGENTS, ids=lambda agent: agent.name)
def agent(request: pytest.FixtureRequest) -> Agent:
    return request.param


def test_support_table_covers_every_combination(agent: Agent) -> None:
    for event, allowed in RESPONSES.items():
        supported = set(agent.responses[event])
        refused = {response for (e, response) in agent.unsupported if e is event}
        assert supported | refused == allowed
        assert not supported & refused
        assert agent.events[event]


def test_protected_file_is_denied_and_others_pass(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("protect", on_error="deny")

    @hook.before_tool(tools=("write",))
    def protect(event: BeforeTool) -> Deny | None:
        for path in event.paths:
            if path.certain and Path(path.path).parent.name == "generated":
                return Deny(f"{path.path} is generated")
        return None

    tester = HookTester(hook, agent, cwd=tmp_path)
    target = str(tmp_path / "generated" / "a.py")
    assert tester.before(tester.samples.write(target, "x")).deny_reason == f"{target} is generated"
    assert tester.before(tester.samples.edit("generated/a.py", "x", "y")).deny_reason
    assert tester.before(tester.samples.write("src/a.py", "x")).output is None
    # Another kind of tool does not reach the handler.
    assert tester.before(tester.samples.shell("cat generated/a.py")).output is None


def test_context_for_a_file_read_through_the_shell(agent: Agent, tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("x")
    hook = Hook("context")

    @hook.before_tool(tools=("read", "shell"))
    def add(event: BeforeTool) -> AddContext | None:
        return AddContext("\n".join(p.path for p in event.paths)) if event.paths else None

    tester = HookTester(hook, agent, cwd=tmp_path)
    result = tester.before(tester.samples.shell("cd pkg && cat a.py"))
    assert result.context == str(tmp_path / "pkg" / "a.py")
    assert result.deny_reason is None
    assert tester.before(tester.samples.shell("ls")).output is None


def test_every_common_event_and_response(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("all")
    seen: list[object] = []

    @hook.session_start()
    def start(event: SessionStart) -> AddContext:
        return AddContext(f"source={event.source}")

    @hook.session_end()
    def end(event: SessionEnd) -> None:
        seen.append(event.reason)

    @hook.prompt_submit()
    def prompt(event: PromptSubmit) -> Deny | AddContext:
        return Deny("secret") if "password" in event.prompt else AddContext("ok")

    @hook.after_tool(tools=("shell",))
    def after(event: AfterTool) -> AddContext:
        return AddContext(f"{event.command}: {event.result}")

    @hook.stop()
    def stop(event: Stop) -> Continue | None:
        return None if event.continued else Continue("run the tests")

    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.session_start("resume").context == "source=resume"
    assert tester.session_end("other").output is None
    assert seen == ["other"]
    assert tester.prompt("my password").deny_reason == "secret"
    assert tester.prompt("hello").context == "ok"
    assert tester.after(tester.samples.shell("ls"), "a.py").context == "ls: a.py"
    first = tester.stop()
    assert first.continue_reason == "run the tests"
    assert first.deny_reason is None
    assert tester.stop(continued=True).output is None


def test_output_uses_only_keys_codex_accepts(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("keys")
    responses: list[object] = []

    @hook.session_start()
    def start(event: SessionStart) -> AddContext | None:
        return responses[0]  # type: ignore[return-value]

    @hook.prompt_submit()
    def prompt(event: PromptSubmit) -> Deny | AddContext | None:
        return responses[0]  # type: ignore[return-value]

    @hook.before_tool()
    def before(event: BeforeTool) -> Deny | AddContext | None:
        return responses[0]  # type: ignore[return-value]

    @hook.after_tool()
    def after(event: AfterTool) -> AddContext | None:
        return responses[0]  # type: ignore[return-value]

    @hook.stop()
    def stop(event: Stop) -> Continue | None:
        return responses[0]  # type: ignore[return-value]

    tester = HookTester(hook, agent, cwd=tmp_path)
    call = tester.samples.shell("ls")
    sends = {
        SessionStart: tester.session_start,
        PromptSubmit: lambda: tester.prompt("x"),
        BeforeTool: lambda: tester.before(call),
        AfterTool: lambda: tester.after(call),
        Stop: tester.stop,
    }
    for event, send in sends.items():
        name = agent.events[event][0]
        top, specific = CODEX.output_keys[name]
        for response in set(agent.responses[event]) - {Ask}:
            responses[:] = [response("text")]
            output = send().output
            assert output, (name, response)
            assert set(output) <= top
            inner = output.get("hookSpecificOutput", {})
            assert set(inner) <= specific
            assert not inner or inner["hookEventName"] == name


def test_blank_reasons_get_a_default_and_blank_context_is_nothing(
    agent: Agent, tmp_path: Path
) -> None:
    hook = Hook("blank")

    @hook.before_tool()
    def before(event: BeforeTool) -> Deny:
        return Deny(" ")

    @hook.stop()
    def stop(event: Stop) -> Continue:
        return Continue("")

    @hook.session_start()
    def start(event: SessionStart) -> AddContext:
        return AddContext("\n")

    tester = HookTester(hook, agent, cwd=tmp_path)
    assert (tester.before(tester.samples.shell("ls")).deny_reason or "").strip()
    assert (tester.stop().continue_reason or "").strip()
    assert tester.session_start().output is None


def test_several_handlers_are_merged(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("merge")
    calls: list[str] = []

    @hook.before_tool()
    def one(event: BeforeTool) -> AddContext:
        return AddContext("one")

    @hook.before_tool(tools=("shell",))
    def two(event: BeforeTool) -> AddContext | Deny:
        return Deny("no") if event.command == "rm" else AddContext("two")

    @hook.before_tool()
    def three(event: BeforeTool) -> None:
        calls.append("three")

    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.before(tester.samples.shell("ls")).context == "one\n\ntwo"
    denied = tester.before(tester.samples.shell("rm"))
    assert denied.deny_reason == "no"
    assert denied.context is None
    assert calls == ["three"]


@pytest.mark.parametrize("error", [RuntimeError("boom"), SystemExit(2)])
def test_exception_follows_on_error(
    agent: Agent, tmp_path: Path, error: BaseException, capsys: pytest.CaptureFixture[str]
) -> None:
    for mode in ("pass", "deny"):
        hook = Hook("broken", on_error=mode)  # type: ignore[arg-type]

        @hook.before_tool()
        def before(event: BeforeTool) -> None:
            raise error

        @hook.prompt_submit()
        def prompt(event: PromptSubmit) -> None:
            raise error

        @hook.stop()
        def stop(event: Stop) -> None:
            raise error

        tester = HookTester(hook, agent, cwd=tmp_path)
        for result in (tester.before(tester.samples.shell("ls")), tester.prompt("x")):
            assert (result.deny_reason is not None) == (mode == "deny")
        # A failing hook must never keep the agent running.
        assert tester.stop().output is None
        assert "[broken]" in capsys.readouterr().err


def test_one_failure_does_not_hide_another_handlers_denial(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("mixed")

    @hook.before_tool()
    def broken(event: BeforeTool) -> None:
        raise RuntimeError("boom")

    @hook.before_tool()
    def deny(event: BeforeTool) -> Deny:
        return Deny("policy")

    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.before(tester.samples.shell("ls")).deny_reason == "policy"


UNREADABLE = ["", "{", "[]", "null", "[" * 100_000, '{"tool_name": "Bash"}']


@pytest.mark.parametrize("text", UNREADABLE, ids=range(len(UNREADABLE)))
def test_unreadable_input_follows_on_error(agent: Agent, tmp_path: Path, text: str) -> None:
    for mode in ("pass", "deny"):
        hook = Hook("unreadable", on_error=mode)  # type: ignore[arg-type]

        @hook.before_tool()
        def before(event: BeforeTool) -> None:
            raise AssertionError("must not be called")

        result = HookTester(hook, agent, cwd=tmp_path).send_text(text)
        assert (result.deny_reason is not None) == (mode == "deny")


BROKEN_TOOL_FIELDS = [
    {"tool_input": {"command": "ls"}},
    {"tool_name": 3, "tool_input": {"command": "ls"}},
    {"tool_name": "Bash"},
    {"tool_name": "Bash", "tool_input": "ls"},
    {"tool_name": "Bash", "tool_input": {}},
]


@pytest.mark.parametrize("fields", BROKEN_TOOL_FIELDS, ids=range(len(BROKEN_TOOL_FIELDS)))
def test_incomplete_tool_payload_follows_on_error(
    agent: Agent, tmp_path: Path, fields: dict[str, object]
) -> None:
    for mode in ("pass", "deny"):
        hook = Hook("incomplete", on_error=mode)  # type: ignore[arg-type]

        @hook.before_tool(tools=("shell",))
        def before(event: BeforeTool) -> None:
            raise AssertionError("must not be called")

        result = HookTester(hook, agent, cwd=tmp_path).send(
            {"hook_event_name": "PreToolUse", **fields}
        )
        assert (result.deny_reason is not None) == (mode == "deny")


def test_incomplete_payload_of_another_tool_is_not_denied(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("write_only", on_error="deny")

    @hook.before_tool(tools=("write",))
    def before(event: BeforeTool) -> None:
        return None

    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.before(ToolCall("Bash", {})).output is None


def test_unknown_event_and_unknown_tool_pass(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("unknown", on_error="deny")
    kinds: list[str] = []

    @hook.before_tool()
    def before(event: BeforeTool) -> None:
        kinds.append(event.kind)

    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.send({"hook_event_name": "BrandNew"}).output is None
    assert tester.before(ToolCall("mcp__x__y", {"a": 1})).output is None
    assert kinds == ["other"]


def test_optional_fields_of_the_wrong_type_are_ignored(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("types")
    events: list[Stop] = []

    @hook.stop()
    def stop(event: Stop) -> None:
        events.append(event)

    HookTester(hook, agent, cwd=tmp_path).send(
        {
            "hook_event_name": "Stop",
            "session_id": 1,
            "cwd": None,
            "stop_hook_active": "yes",
            "new_key": [1],
        }
    )
    (event,) = events
    assert event.session_id is None
    assert event.cwd == os.getcwd()
    assert event.continued is False
    assert event.raw["new_key"] == [1]


def test_subagent_id_is_kept_next_to_the_session_id(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("subagent")
    seen: list[tuple[str, str | None]] = []

    @hook.before_tool()
    def before(event: BeforeTool) -> None:
        seen.append((event.subagent, event.subagent_id))

    tester = HookTester(hook, agent, cwd=tmp_path)
    call = tester.samples.shell("ls")
    tester.before(call, agent_id="a1", agent_type="Explore")
    tester.before(call, agent_type="custom")
    assert seen == [("yes", "a1"), ("no", None)]


def test_native_handler_runs_only_for_its_agent(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("native")
    output = {"systemMessage": "hi"}

    @hook.native("claude", "PermissionRequest")
    def request(event: NativeEvent) -> NativeOutput:
        assert event.name == "PermissionRequest"
        return NativeOutput(output)

    result = HookTester(hook, agent, cwd=tmp_path).send({"hook_event_name": "PermissionRequest"})
    assert result.output == (output if agent is CLAUDE else None)


def test_native_output_never_replaces_a_common_response(
    agent: Agent, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    hook = Hook("both")

    @hook.before_tool()
    def before(event: BeforeTool) -> Deny:
        return Deny("policy")

    @hook.native(agent.name, "PreToolUse")
    def native(event: NativeEvent) -> NativeOutput:
        return NativeOutput({"systemMessage": "hi"})

    @hook.before_tool(tools=("write",))
    def context(event: BeforeTool) -> AddContext:
        return AddContext("x")

    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.before(tester.samples.shell("ls")).deny_reason == "policy"

    reversed_order = Hook("both")
    reversed_order.native(agent.name, "PreToolUse")(native)
    reversed_order.before_tool()(before)
    tester = HookTester(reversed_order, agent, cwd=tmp_path)
    assert tester.before(tester.samples.shell("ls")).deny_reason == "policy"
    assert "native output was dropped" in capsys.readouterr().err


def test_typed_payload_is_only_for_its_agent(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("payload")
    seen: list[tuple[bool, bool]] = []

    @hook.session_start()
    def start(event: SessionStart) -> None:
        seen.append((claude_payload(event) is not None, codex_payload(event) is not None))

    HookTester(hook, agent, cwd=tmp_path).session_start()
    assert seen == [(agent is CLAUDE, agent is CODEX)]


def test_bad_registration_is_an_error() -> None:
    hook = Hook("bad")
    for tools in ("write", (), ("writes",)):
        with pytest.raises(ValueError):
            hook.before_tool(tools=tools)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Hook("")
    with pytest.raises(ValueError):
        Hook("x", on_error="block")  # type: ignore[arg-type]
