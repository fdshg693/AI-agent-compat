"""Must type-check with no error."""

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
    NativeEvent,
    NativeOutput,
    PermissionRequest,
    PromptSubmit,
    Question,
    SessionEnd,
    SessionStart,
    Stop,
    SubagentStart,
    SubagentStop,
    TellUser,
    run_hook,
)
from agent_hook_kit.claude import (
    CLAUDE,
    ClaudeAllowWithInput,
    ClaudeCwdChanged,
    ClaudePromptExpansion,
    ClaudeReplaceResult,
    claude_allow_with_command,
    claude_payload,
    claude_read_result,
)
from agent_hook_kit.codex import CODEX, codex_payload
from agent_hook_kit.state import Once

hook = Hook("right", on_error="deny")


@hook.session_start()
def start(event: SessionStart) -> AddContext | None:
    raw = claude_payload(event)
    return AddContext(raw["model"]) if raw is not None and "model" in raw else None


@hook.session_end()
def end(event: SessionEnd) -> None:
    print(event.reason)


@hook.prompt_submit()
def prompt(event: PromptSubmit) -> Deny | AddContext | None:
    return Deny("no") if event.prompt == "" else None


@hook.before_tool(tools=("write", "shell"))
def before(event: BeforeTool) -> Deny | Ask | AddContext | None:
    return Ask("sure?") if event.kind == "shell" and event.command else None


@hook.before_tool(tools=("read",), searches=False)
def deny_only(event: BeforeTool) -> Deny | None:
    return Deny("no") if any(path.operation == "write" for path in event.files) else None


@hook.after_tool()
def after(event: AfterTool) -> AddContext | None:
    raw = codex_payload(event)
    if raw is not None:
        print(raw.get("turn_id"))
    return AddContext(event.error or "") if event.outcome == "failed" else None


@hook.stop()
def stop(event: Stop) -> Continue | None:
    return None if event.continued else Continue("more")


@hook.native("claude", "Notification")
def notify(event: NativeEvent) -> NativeOutput | None:
    return NativeOutput({"terminalSequence": "x"})


@hook.before_tool(agents=("claude",))
def together(event: BeforeTool) -> tuple[Ask | AddContext, ...] | None:
    return Ask("sure?"), AddContext("careful")


@hook.before_tool(agents=("claude", "antigravity"))
def pair(event: BeforeTool) -> tuple[Ask, AddContext]:
    return Ask("sure?"), AddContext("careful")


@hook.session_start(agents=("claude", "codex"))
def both_readers(event: SessionStart) -> tuple[AddContext | TellUser, ...] | None:
    return AddContext("for the model"), TellUser("for the user")


@hook.subagent_start()
def child_starts(event: SubagentStart) -> AddContext | TellUser | None:
    return AddContext("rules") if event.agent_type == "Explore" else None


@hook.subagent_stop()
def child_stops(event: SubagentStop) -> Continue | None:
    raw = claude_payload(event)
    print(raw.get("agent_transcript_path") if raw else None, event.last_message)
    return None if event.continued else Continue("more")


@hook.compacted()
def compacted(event: Compacted) -> TellUser | None:
    raw = codex_payload(event)
    return TellUser(raw.get("trigger", "")) if raw is not None else None


@hook.question()
def asked(event: Question) -> None:
    print(event.text, event.parent_session_id, event.folders)


@hook.permission_request(agents=("claude", "codex"))
def waiting(event: PermissionRequest) -> None:
    print(event.tool_name, event.target, event.message)


@hook.on(ClaudeCwdChanged)
def moved(event: ClaudeCwdChanged) -> None:
    print(event.new_cwd)


@hook.on(ClaudePromptExpansion)
def expanded(event: ClaudePromptExpansion) -> AddContext | None:
    return AddContext(event.command_args)


@hook.before_tool(agents=("claude",))
def change(event: BeforeTool) -> tuple[ClaudeAllowWithInput | TellUser, ...] | None:
    return claude_allow_with_command(event, "ls"), TellUser("changed")


@hook.after_tool(agents=("claude",))
def shorten(event: AfterTool) -> ClaudeReplaceResult | None:
    read = claude_read_result(event)
    return read.replaced(read.content[:10]) if read else None


@hook.command("--again")
def again(command: Command) -> int | None:
    return len(command.args) if command.agent == "claude" else None


@hook.command("--show")
def show(command: Command) -> None:
    print(*command.args)


@hook.session_start()
def once(event: SessionStart) -> AddContext | None:
    return AddContext("x") if Once(hook.id, event, scope="agent").claim("x") else None


def call_directly(event: BeforeTool) -> str:
    # The decorator keeps the function's own type.
    response = deny_only(event)
    return response.reason if response else ""


run_hook(hook, CLAUDE)
run_hook(hook, CODEX)
