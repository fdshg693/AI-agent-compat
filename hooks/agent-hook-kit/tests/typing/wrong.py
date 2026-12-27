"""Every line marked ``# E: <code>`` must be a type error, and no other line."""

from __future__ import annotations

from agent_hook_kit import (
    AddContext,
    AfterTool,
    Ask,
    BeforeTool,
    Command,
    Compacted,
    Continue,
    Deny,
    Hook,
    PromptSubmit,
    Question,
    SessionEnd,
    SessionStart,
    Stop,
    SubagentStart,
    SubagentStop,
)
from agent_hook_kit.kilo import kilo_needs
from agent_hook_kit.claude import (
    ClaudeAllowWithInput,
    ClaudeCwdChanged,
    ClaudePromptExpansion,
    claude_payload,
)
from agent_hook_kit.state import Once

hook = Hook("wrong", on_error="block")  # E: arg-type


@hook.session_start()  # E: type-var
def denies_session(event: SessionStart) -> Deny | None:
    return None


@hook.prompt_submit()  # E: type-var
def asks_prompt(event: PromptSubmit) -> Ask | None:
    return None


@hook.after_tool()  # E: type-var
def denies_afterwards(event: AfterTool) -> Deny | None:
    return None


@hook.stop()  # E: type-var
def context_on_stop(event: Stop) -> AddContext | None:
    return None


@hook.before_tool()  # E: type-var
def wrong_event(event: AfterTool) -> Deny | None:
    return None


@hook.before_tool(tools=("writes",))  # E: arg-type
def wrong_kind(event: BeforeTool) -> Deny | None:
    return None


@hook.after_tool(searches="no")  # E: arg-type
def wrong_searches(event: AfterTool) -> None:
    return None


@hook.before_tool()
def undeclared_response(event: BeforeTool) -> Deny | None:
    return AddContext("x")  # E: return-value


@hook.before_tool()
def wrong_values(event: BeforeTool) -> Deny | None:
    print(event.tool)  # E: attr-defined
    if event.subagent == "maybe":  # E: comparison-overlap
        return None
    for path in event.paths:
        path.certain = True  # E: misc
    raw = claude_payload(event)
    if raw is not None:
        print(raw["tool_nam"])  # E: typeddict-item
    return Deny(1)  # E: arg-type


@hook.stop()
def wrong_reason(event: Stop) -> Continue | None:
    return Continue(None)  # E: arg-type


@hook.stop(agents=("gemini",))  # E: arg-type
def wrong_agent(event: Stop) -> None:
    return None


@hook.after_tool()  # E: type-var
def wrong_in_tuple(event: AfterTool) -> tuple[AddContext, Deny]:
    return AddContext("x"), Deny("y")


@hook.subagent_start()  # E: type-var
def denies_a_subagent(event: SubagentStart) -> Deny | None:
    return None


@hook.subagent_stop()  # E: type-var
def takes_the_wrong_stop(event: Stop) -> Continue | None:
    return None


@hook.compacted()  # E: type-var
def context_after_compaction(event: Compacted) -> AddContext | None:
    return None


@hook.question()  # E: type-var
def answers(event: Question) -> Deny | None:
    return None


@hook.after_tool()  # E: type-var
def changes_afterwards(event: AfterTool) -> ClaudeAllowWithInput | None:
    return None


@hook.on(ClaudeCwdChanged)  # E: arg-type
def takes_another(event: ClaudePromptExpansion) -> None:
    print(event.command_args)


@hook.on(ClaudeCwdChanged, ClaudePromptExpansion)  # E: arg-type
def takes_one_of_two(event: ClaudeCwdChanged) -> None:
    return None


@hook.command("--x")  # E: type-var
def answers_a_command(command: Command) -> Deny | None:
    return None


@kilo_needs("root")  # E: arg-type
def needs_something_else(event: Stop) -> None:
    return None


@hook.on(ClaudeCwdChanged)
def misreads(event: ClaudeCwdChanged) -> None:
    print(event.cwd_new)  # E: attr-defined


@hook.session_end()
def unknown_scope(event: SessionEnd) -> None:
    Once(hook.id, event, scope="subagent").reset()  # E: arg-type
