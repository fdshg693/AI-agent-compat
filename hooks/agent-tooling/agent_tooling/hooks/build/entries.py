"""Every generated hook: one ``Entry`` per agent and scenario. Register new hooks here."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Entry:
    name: str
    source: str
    output: str
    copies: tuple[tuple[str, str], ...] = ()

    @property
    def key(self) -> tuple[str, str]:
        """``(agent, hook id)`` parsed from ``name`` (``"<agent>:<hook id>"``)."""
        agent, _, hook_id = self.name.partition(":")
        return agent, hook_id


ENTRIES: tuple[Entry, ...] = (
    Entry(
        name="codex:nested_agents_md",
        source="adapters/codex/nested_agents_md.py",
        output="hooks/generated/codex/nested_agents_md.py",
    ),
    Entry(
        name="claude:nested_agents_md",
        source="adapters/claude/nested_agents_md.py",
        output="hooks/generated/claude/nested_agents_md.py",
    ),
    Entry(
        name="cursor:nested_agents_md",
        source="adapters/cursor/nested_agents_md.py",
        output="hooks/generated/cursor/nested_agents_md.py",
    ),
    Entry(
        name="antigravity:nested_agents_md",
        source="adapters/antigravity/nested_agents_md.py",
        output="hooks/generated/antigravity/nested_agents_md.py",
    ),
    Entry(
        name="kilo:nested_agents_md",
        source="adapters/kilo/nested_agents_md.py",
        output="hooks/generated/kilo/nested_agents_md.py",
        copies=(("adapters/kilo/nested_agents_md.ts", "hooks/generated/kilo/nested_agents_md.ts"),),
    ),
    Entry(
        name="claude:scoped_rules",
        source="adapters/claude/scoped_rules.py",
        output="hooks/generated/claude/scoped_rules.py",
    ),
    Entry(
        name="codex:scoped_rules",
        source="adapters/codex/scoped_rules.py",
        output="hooks/generated/codex/scoped_rules.py",
    ),
    Entry(
        name="cursor:scoped_rules",
        source="adapters/cursor/scoped_rules.py",
        output="hooks/generated/cursor/scoped_rules.py",
    ),
    Entry(
        name="antigravity:scoped_rules",
        source="adapters/antigravity/scoped_rules.py",
        output="hooks/generated/antigravity/scoped_rules.py",
    ),
    Entry(
        name="kilo:scoped_rules",
        source="adapters/kilo/scoped_rules.py",
        output="hooks/generated/kilo/scoped_rules.py",
        copies=(("adapters/kilo/scoped_rules.ts", "hooks/generated/kilo/scoped_rules.ts"),),
    ),
    Entry(
        name="claude:agent_sessions",
        source="adapters/claude/agent_sessions.py",
        output="hooks/generated/claude/agent_sessions.py",
    ),
    Entry(
        name="codex:agent_sessions",
        source="adapters/codex/agent_sessions.py",
        output="hooks/generated/codex/agent_sessions.py",
    ),
    Entry(
        name="cursor:agent_sessions",
        source="adapters/cursor/agent_sessions.py",
        output="hooks/generated/cursor/agent_sessions.py",
    ),
    Entry(
        name="antigravity:agent_sessions",
        source="adapters/antigravity/agent_sessions.py",
        output="hooks/generated/antigravity/agent_sessions.py",
    ),
    Entry(
        name="copilot:agent_sessions",
        source="adapters/copilot/agent_sessions.py",
        output="hooks/generated/copilot/agent_sessions.py",
    ),
    Entry(
        name="kilo:agent_sessions",
        source="adapters/kilo/agent_sessions.py",
        output="hooks/generated/kilo/agent_sessions.py",
        copies=(("adapters/kilo/agent_sessions.ts", "hooks/generated/kilo/agent_sessions.ts"),),
    ),
    Entry(
        name="claude:notify",
        source="adapters/claude/notify.py",
        output="hooks/generated/claude/notify.py",
    ),
    Entry(
        name="codex:notify",
        source="adapters/codex/notify.py",
        output="hooks/generated/codex/notify.py",
    ),
    Entry(
        name="antigravity:notify",
        source="adapters/antigravity/notify.py",
        output="hooks/generated/antigravity/notify.py",
    ),
    Entry(
        name="copilot:notify",
        source="adapters/copilot/notify.py",
        output="hooks/generated/copilot/notify.py",
    ),
    Entry(
        name="kilo:notify",
        source="adapters/kilo/notify.py",
        output="hooks/generated/kilo/notify.py",
        copies=(("adapters/kilo/notify.ts", "hooks/generated/kilo/notify.ts"),),
    ),
    Entry(
        name="claude:agent_mailbox",
        source="adapters/claude/agent_mailbox.py",
        output="hooks/generated/claude/agent_mailbox.py",
    ),
    Entry(
        name="codex:agent_mailbox",
        source="adapters/codex/agent_mailbox.py",
        output="hooks/generated/codex/agent_mailbox.py",
    ),
    Entry(
        name="antigravity:agent_mailbox",
        source="adapters/antigravity/agent_mailbox.py",
        output="hooks/generated/antigravity/agent_mailbox.py",
    ),
    Entry(
        name="kilo:agent_mailbox",
        source="adapters/kilo/agent_mailbox.py",
        output="hooks/generated/kilo/agent_mailbox.py",
        copies=(("adapters/kilo/agent_mailbox.ts", "hooks/generated/kilo/agent_mailbox.ts"),),
    ),
    Entry(
        name="kilo:stop_alert",
        source="adapters/kilo/stop_alert.py",
        output="hooks/generated/kilo/stop_alert.py",
        copies=(("adapters/kilo/stop_alert.ts", "hooks/generated/kilo/stop_alert.ts"),),
    ),
    *(
        Entry(
            name=f"claude:{hook_id}",
            source=f"adapters/claude/{hook_id}.py",
            output=f"hooks/generated/claude/{hook_id}.py",
        )
        # Claude-only hooks (formerly .claude/hooks/*.py); helpers in adapters/claude/common/.
        for hook_id in (
            "block_large_read",
            "inject_env_vars",
            "long_run_collector",
            "long_run_statement_collector",
            "stop_alert",
            "task_tracker_session",
            "summarize_read",
            "summarize_webfetch",
            "translate_prompt",
            "recommend_skills",
            "skill_usage_tracker",
            "skill_enquete_stop",
        )
    ),
)
