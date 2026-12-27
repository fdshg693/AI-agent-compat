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
    Compacted,
    Continue,
    Deny,
    Hook,
    NativeEvent,
    NativeOutput,
    PromptSubmit,
    SessionEnd,
    SessionStart,
    Stop,
    SubagentStart,
    SubagentStop,
    TellUser,
)
from agent_hook_kit.antigravity import ANTIGRAVITY, antigravity_payload
from agent_hook_kit.claude import CLAUDE, claude_payload
from agent_hook_kit.codex import CODEX, codex_payload
from agent_hook_kit.copilot import COPILOT, copilot_payload
from agent_hook_kit.cursor import CURSOR, cursor_payload
from agent_hook_kit.kilo import KILO, kilo_payload
from agent_hook_kit.testing import HookTester, ToolCall

AGENTS = [CLAUDE, CODEX, CURSOR, COPILOT, ANTIGRAVITY, KILO]
# They share one payload and output format.
CLAUDE_LIKE = pytest.mark.parametrize("agent", [CLAUDE, CODEX], ids=lambda agent: agent.name)
# What the type of each decorator allows.
RESPONSES = {
    SessionStart: {AddContext, TellUser},
    SessionEnd: set(),
    PromptSubmit: {Deny, AddContext, TellUser},
    BeforeTool: {Deny, Ask, AddContext, TellUser},
    AfterTool: {AddContext, TellUser},
    Stop: {Continue, TellUser},
    SubagentStart: {AddContext, TellUser},
    SubagentStop: {Continue, TellUser},
    Compacted: {TellUser},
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
        # An event the agent does not have takes no response either.
        assert agent.events[event] or not supported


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
    assert tester.before(tester.samples.write("src/a.py", "x")).no_opinion
    # Another kind of tool does not reach the handler.
    assert tester.before(tester.samples.shell("cat generated/a.py")).no_opinion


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
    assert tester.before(tester.samples.shell("ls")).no_opinion


def test_every_common_event_and_response(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("all")
    seen: list[object] = []

    @hook.session_start()
    def start(event: SessionStart) -> AddContext:
        return AddContext(f"started in {event.cwd}")

    @hook.session_end()
    def end(event: SessionEnd) -> None:
        seen.append(event.reason)

    @hook.prompt_submit()
    def prompt(event: PromptSubmit) -> Deny | AddContext | None:
        seen.append(event.prompt)
        if Deny in agent.responses[PromptSubmit] and "password" in event.prompt:
            return Deny("secret")
        return AddContext("ok") if AddContext in agent.responses[PromptSubmit] else None

    @hook.after_tool(tools=("shell",))
    def after(event: AfterTool) -> AddContext | None:
        seen.append((event.command, event.outcome))
        return AddContext("after") if AddContext in agent.responses[AfterTool] else None

    @hook.stop()
    def stop(event: Stop) -> Continue | None:
        seen.append(event.continued)
        if event.continued or Continue not in agent.responses[Stop]:
            return None
        return Continue("run the tests")

    def take() -> object:
        (value,) = seen
        seen.clear()
        return value

    def supported(event: type, response: type) -> bool:
        return response in agent.responses[event]

    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.session_start().context == f"started in {tmp_path}"
    if agent.events[SessionEnd]:
        assert tester.session_end("other").no_opinion
        assert take() == "other"
    else:
        with pytest.raises(ValueError, match="has no SessionEnd event"):
            tester.session_end()
    if agent.events[PromptSubmit]:
        denied = tester.prompt("my password").deny_reason
        assert denied == ("secret" if supported(PromptSubmit, Deny) else None)
        assert take() == "my password"
        context = tester.prompt("hello").context
        assert context == ("ok" if supported(PromptSubmit, AddContext) else None)
        assert take() == "hello"
    context = tester.after(tester.samples.shell("ls"), "a.py").context
    assert context == ("after" if supported(AfterTool, AddContext) else None)
    assert take() == ("ls", "unknown" if agent in (CODEX, KILO) else "succeeded")
    first = tester.stop()
    assert first.continue_reason == ("run the tests" if supported(Stop, Continue) else None)
    assert first.deny_reason is None
    assert take() is False
    if agent is not KILO:  # A Kilo session never goes on because of a hook.
        assert tester.stop(continued=True).no_opinion
        assert take() is True


@CLAUDE_LIKE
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

    @hook.subagent_start()
    def subagent_start(event: SubagentStart) -> AddContext | None:
        return responses[0]  # type: ignore[return-value]

    @hook.subagent_stop()
    def subagent_stop(event: SubagentStop) -> Continue | None:
        return responses[0]  # type: ignore[return-value]

    @hook.compacted()
    def compacted(event: Compacted) -> TellUser | None:
        return responses[0]  # type: ignore[return-value]

    tester = HookTester(hook, agent, cwd=tmp_path)
    call = tester.samples.shell("ls")
    sends = {
        SessionStart: tester.session_start,
        PromptSubmit: lambda: tester.prompt("x"),
        BeforeTool: lambda: tester.before(call),
        AfterTool: lambda: tester.after(call),
        Stop: tester.stop,
        SubagentStart: tester.subagent_start,
        SubagentStop: tester.subagent_stop,
        Compacted: tester.compacted,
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
    if Continue in agent.responses[Stop]:
        assert (tester.stop().continue_reason or "").strip()
    assert tester.session_start().no_opinion


def test_several_handlers_are_merged(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("merge")
    calls: list[str] = []

    @hook.before_tool()
    def one(event: BeforeTool) -> AddContext:
        return AddContext("one")

    @hook.before_tool(tools=("shell",))
    def two(event: BeforeTool) -> AddContext:
        return AddContext("two")

    @hook.before_tool()
    def deny(event: BeforeTool) -> Deny | None:
        return Deny("no") if event.command == "rm" else None

    @hook.before_tool()
    def last(event: BeforeTool) -> None:
        calls.append("last")

    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.before(tester.samples.shell("ls")).context == "one\n\ntwo"
    denied = tester.before(tester.samples.shell("rm"))
    assert denied.deny_reason == "no"
    assert denied.context is None
    assert calls == ["last"]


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
        results = [tester.before(tester.samples.shell("ls"))]
        if Deny in agent.responses[PromptSubmit]:
            results.append(tester.prompt("x"))
        for result in results:
            assert (result.deny_reason is not None) == (mode == "deny")
        # A failing hook must never keep the agent running.
        assert tester.stop().no_opinion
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


@pytest.mark.parametrize("broken", ["no name", "odd name", "no input", "odd input", "no command"])
def test_incomplete_tool_payload_follows_on_error(
    agent: Agent, tmp_path: Path, broken: str
) -> None:
    for mode in ("pass", "deny"):
        hook = Hook("incomplete", on_error=mode)  # type: ignore[arg-type]

        @hook.before_tool(tools=("shell",))
        def before(event: BeforeTool) -> None:
            raise AssertionError("must not be called")

        tester = HookTester(hook, agent, cwd=tmp_path)
        good = tester.samples.shell("ls")
        call = {
            "no name": ToolCall("", good.input),
            "odd name": ToolCall(3, good.input),  # type: ignore[arg-type]
            "no input": ToolCall(good.name, None),  # type: ignore[arg-type]
            "odd input": ToolCall(good.name, "ls"),  # type: ignore[arg-type]
            "no command": ToolCall(good.name, {}),
        }[broken]
        assert (tester.before(call).deny_reason is not None) == (mode == "deny")


def test_incomplete_payload_of_another_tool_is_not_denied(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("write_only", on_error="deny")

    @hook.before_tool(tools=("write",))
    def before(event: BeforeTool) -> None:
        return None

    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.before(ToolCall(tester.samples.shell("").name, {})).no_opinion


def test_unknown_event_and_unknown_tool_pass(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("unknown", on_error="deny")
    kinds: list[str] = []

    @hook.before_tool()
    def before(event: BeforeTool) -> None:
        kinds.append(event.kind)

    tester = HookTester(hook, agent, cwd=tmp_path)
    if agent is not COPILOT:  # It sends no name; test_agents.py covers its events.
        name = {"hook_event_name": "BrandNew", "hookEventName": "BrandNew"}
        assert tester.send(name).no_opinion
    assert tester.before(ToolCall("mcp__x__y", {"a": 1})).no_opinion
    assert kinds == ["other"]


@CLAUDE_LIKE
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


@CLAUDE_LIKE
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


@CLAUDE_LIKE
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
    if not agent.native_output:
        pytest.skip("takes no native output")
    name = agent.events[BeforeTool][0]
    hook = Hook("both")

    @hook.before_tool()
    def before(event: BeforeTool) -> Deny:
        return Deny("policy")

    @hook.native(agent.name, name)
    def native(event: NativeEvent) -> NativeOutput:
        return NativeOutput({"systemMessage": "hi"})

    @hook.before_tool(tools=("write",))
    def context(event: BeforeTool) -> AddContext:
        return AddContext("x")

    tester = HookTester(hook, agent, cwd=tmp_path)
    assert tester.before(tester.samples.shell("ls")).deny_reason == "policy"

    reversed_order = Hook("both")
    reversed_order.native(agent.name, name)(native)
    reversed_order.before_tool()(before)
    tester = HookTester(reversed_order, agent, cwd=tmp_path)
    assert tester.before(tester.samples.shell("ls")).deny_reason == "policy"
    assert "native output was dropped" in capsys.readouterr().err


def test_typed_payload_is_only_for_its_agent(agent: Agent, tmp_path: Path) -> None:
    readers = [
        claude_payload,
        codex_payload,
        cursor_payload,
        copilot_payload,
        antigravity_payload,
        kilo_payload,
    ]
    hook = Hook("payload")
    seen: list[list[bool]] = []

    @hook.session_start()
    def start(event: SessionStart) -> None:
        seen.append([reader(event) is not None for reader in readers])

    HookTester(hook, agent, cwd=tmp_path).session_start()
    assert seen == [[other is agent for other in AGENTS]]


def test_bad_registration_is_an_error() -> None:
    hook = Hook("bad")
    for tools in ("write", (), ("writes",)):
        with pytest.raises(ValueError):
            hook.before_tool(tools=tools)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Hook("")
    with pytest.raises(ValueError):
        Hook("x", on_error="block")  # type: ignore[arg-type]


def test_a_function_is_only_called_for_its_agents(agent: Agent, tmp_path: Path) -> None:
    hook = Hook("some")
    called = []

    @hook.stop(agents=("claude", "kilo"))
    def some(event: Stop) -> None:
        called.append(event.agent)

    HookTester(hook, agent, cwd=tmp_path).stop()
    assert called == ([agent.name] if agent in (CLAUDE, KILO) else [])


def test_a_response_for_other_agents_does_not_count(tmp_path: Path) -> None:
    # Kilo cannot ask, and context would make the function late there.
    hook = Hook("split")

    @hook.before_tool(agents=("claude",))
    def asks(event: BeforeTool) -> tuple[Ask | AddContext, ...]:
        return Ask("sure?"), AddContext("careful")

    @hook.before_tool(agents=("kilo",))
    def adds(event: BeforeTool) -> AddContext:
        return AddContext("noted")

    claude = HookTester(hook, CLAUDE, cwd=tmp_path)
    result = claude.before(claude.samples.shell("ls"))
    assert (result.ask_reason, result.context, result.error) == ("sure?", "careful", None)
    kilo = HookTester(hook, KILO, cwd=tmp_path)
    result = kilo.before(kilo.samples.shell("ls"))
    assert (result.ask_reason, result.context, result.error) == (None, "noted", None)


def test_a_denial_survives_a_bad_response_next_to_it(tmp_path: Path) -> None:
    hook = Hook("bad")

    @hook.before_tool()
    def both(event: BeforeTool) -> tuple[Deny | Continue, ...]:  # not allowed by the types
        return Deny("no"), Continue("x")

    tester = HookTester(hook, CLAUDE, cwd=tmp_path)
    assert tester.before(tester.samples.shell("ls")).deny_reason == "no"


@pytest.mark.parametrize("agents", [(), ("gemini",), "claude"])
def test_agents_must_be_known_names(agents: object) -> None:
    with pytest.raises(ValueError, match="agents must be"):
        Hook("x").stop(agents=agents)  # type: ignore[arg-type]
