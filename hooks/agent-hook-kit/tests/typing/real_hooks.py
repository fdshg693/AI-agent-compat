"""Outlines of the hooks agent-tooling distributes. Must type-check with no error.

They show that the types cover real hooks without ``raw``, ``tool_input``, ``result`` or
``NativeEvent``. What a hook does is left out.
"""

from __future__ import annotations

from agent_hook_kit import (
    AddContext,
    AfterTool,
    BeforeTool,
    Command,
    Continue,
    Deny,
    Event,
    Hook,
    PermissionRequest,
    PromptSubmit,
    Question,
    SessionEnd,
    SessionStart,
    Stop,
    TellUser,
)
from agent_hook_kit.antigravity import (
    AntigravityModelCall,
    AntigravityStopped,
    antigravity_asks_review,
)
from agent_hook_kit.claude import (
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
from agent_hook_kit.codex import CodexInterrupt
from agent_hook_kit.kilo import (
    KiloAnswered,
    KiloSessionChanged,
    KiloSessionDeleted,
    kilo_headless,
    kilo_needs,
    kilo_root_session,
)


def use(*values: object) -> str:
    return " ".join(map(str, values))


scoped_rules = Hook("scoped_rules")


@scoped_rules.before_tool(tools=("read", "write", "shell"))
def add_rules(event: BeforeTool) -> AddContext | None:
    root = event.folders[0] if event.folders else event.cwd
    return AddContext(use(root, event.session_id, *(p.path for p in event.paths)))


agent_mailbox = Hook("agent_mailbox")


@agent_mailbox.session_start(agents=("claude", "codex"))
def tell_both(event: SessionStart) -> tuple[TellUser | AddContext, ...] | None:
    use(event.cwd, event.transcript_path)
    return TellUser("arrived"), AddContext("arrived")


@agent_mailbox.session_start(agents=("antigravity", "kilo"))
def tell_model(event: SessionStart) -> AddContext | None:
    return None if event.subagent == "yes" or kilo_headless(event) else AddContext("arrived")


agent_sessions = Hook("agent_sessions")


@agent_sessions.session_start(agents=("claude", "codex", "cursor", "copilot"))
def started(event: SessionStart) -> None:
    use(event.session_id, event.folders[0] if event.folders else event.cwd, event.subagent)


@agent_sessions.session_end(agents=("claude", "codex", "cursor", "copilot"))
def ended(event: SessionEnd) -> None:
    use(event.session_id)


@agent_sessions.on(ClaudeCwdChanged)
def moved(event: ClaudeCwdChanged) -> None:
    use(event.new_cwd or event.cwd)


@agent_sessions.on(AntigravityModelCall)
def first_call(event: AntigravityModelCall) -> None:
    use(event.invocation == 0)


@agent_sessions.before_tool(tools=("shell",), agents=("antigravity",))
def command_folder(event: BeforeTool) -> None:
    use(event.command_cwd)


@agent_sessions.on(AntigravityStopped)
def idle(event: AntigravityStopped) -> None:
    use(event.fully_idle)


@agent_sessions.on(KiloSessionChanged)
def changed(event: KiloSessionChanged) -> None:
    use(event.change, event.directory, event.pid)


notify = Hook("notify")


def identifier(event: Event) -> str | None:
    root = kilo_root_session(event)
    return root.id if root else event.parent_session_id or event.session_id


@notify.question()
@kilo_needs("root_session")
def question(event: Question) -> None:
    use(identifier(event), event.text)


@notify.permission_request(agents=("claude", "codex", "copilot", "kilo"))
@kilo_needs("root_session")
def permission(event: PermissionRequest) -> None:
    use(identifier(event), event.message, event.tool_name, event.target)


@notify.before_tool(agents=("claude",))
def plan(event: BeforeTool) -> None:
    use(event.tool_name == "ExitPlanMode")


@notify.before_tool(tools=("write",), agents=("antigravity",))
def review(event: BeforeTool) -> None:
    use(antigravity_asks_review(event))


@notify.on(ClaudeNotification)
def dialog(event: ClaudeNotification) -> None:
    use(event.title, event.message)


@notify.stop(agents=("claude", "codex", "copilot", "kilo"))
@kilo_needs("root_session", "last_message")
def done(event: Stop) -> None:
    use(event.last_message, event.subagent)


@notify.on(AntigravityStopped)
def stopped(event: AntigravityStopped) -> None:
    use(event.reason, event.error, event.last_message)


@notify.on(AntigravityModelCall, CodexInterrupt, KiloAnswered, KiloSessionDeleted)
@notify.prompt_submit(agents=("claude", "codex", "copilot", "kilo"))
@notify.after_tool(agents=("claude", "codex", "copilot", "antigravity"))
@notify.session_end(agents=("claude", "codex", "copilot"))
@kilo_needs("root_session")
def remove(event: Event) -> None:
    use(identifier(event))


stop_alert = Hook("stop_alert")


@stop_alert.stop()
def alert(event: Stop) -> None:
    use(event.session_id, event.cwd, event.subagent)


@stop_alert.command("--sound")
def sound(command: Command) -> int:
    return 0 if command.agent == "kilo" else 1


@stop_alert.command("--popup")
def popup(command: Command) -> None:
    use(*command.args)


block_large_read = Hook("block_large_read")


@block_large_read.before_tool(tools=("read",))
def too_large(event: BeforeTool) -> Deny | None:
    read = claude_read(event)
    return Deny(read.path) if read and (read.limit or 2000) - (read.offset or 0) > 0 else None


inject_env_vars = Hook("inject_env_vars")


@inject_env_vars.before_tool(tools=("shell",))
def inject(event: BeforeTool) -> tuple[ClaudeAllowWithInput | TellUser, ...] | None:
    if not event.command:
        return None
    return claude_allow_with_command(event, f"export A=1\n{event.command}"), TellUser("done")


task_tracker_session = Hook("task_tracker_session")


@task_tracker_session.on(ClaudePromptExpansion)
def record_task(event: ClaudePromptExpansion) -> AddContext | None:
    return AddContext(event.command_args) if event.command_name == "task-tracker" else None


summarize_read = Hook("summarize_read")


@summarize_read.after_tool(tools=("read",))
def shorter_file(event: AfterTool) -> tuple[ClaudeReplaceResult | AddContext, ...] | None:
    read = claude_read_result(event)
    return (read.replaced(read.content[:9]), AddContext(use(read.start_line))) if read else None


summarize_webfetch = Hook("summarize_webfetch")


@summarize_webfetch.after_tool()
def shorter_page(event: AfterTool) -> tuple[ClaudeReplaceResult | AddContext, ...] | None:
    page = claude_web_fetch_result(event)
    return (page.replaced(page.text[:9]), AddContext(use(page.url, page.code))) if page else None


# translate_prompt has the same shape.
recommend_skills = Hook("recommend_skills")


@recommend_skills.prompt_submit()
def recommend(event: PromptSubmit) -> AddContext | None:
    return AddContext(use(event.prompt, event.cwd))


long_run_collector = Hook("long_run_collector")


@long_run_collector.after_tool()
def count(event: AfterTool) -> ClaudeFeedback | None:
    use(event.tool_name, event.command, *(p.path for p in event.paths))
    return ClaudeFeedback("check in") if event.outcome == "failed" else None


long_run_statement_collector = Hook("long_run_statement_collector")


@long_run_statement_collector.stop()
def collect(event: Stop) -> None:
    use(event.continued, event.transcript_path)


skill_usage_tracker = Hook("skill_usage_tracker")


@skill_usage_tracker.after_tool()
def track(event: AfterTool) -> None:
    read = claude_read(event)
    use(claude_skill(event), read.path if read else None)


skill_enquete_stop = Hook("skill_enquete_stop")


@skill_enquete_stop.stop()
def survey(event: Stop) -> Continue | TellUser | None:
    return TellUser("gave up") if event.continued else Continue("answer it")
