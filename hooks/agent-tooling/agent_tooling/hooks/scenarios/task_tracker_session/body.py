"""Record the session of each ``/task-tracker <task>`` in ``.claude/tasks/<task>/sessions.md``.

The command always runs: for a bad task name the model is only told that nothing was recorded.

環境変数（省略可。配置先の `.env` にも書ける）:
- `HOOK_LOG` 結果を配置先の `logs/task_tracker_session/` に書き出すか（既定 false）。
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from agent_hook_kit import AddContext, Hook
from agent_hook_kit.claude import ClaudePromptExpansion

from agent_tooling.hooks.common.hook_log import debug_log
from agent_tooling.hooks.common.paths import resolve_project_dir

# The task-tracker skill checks its argument with the same rule.
TASK_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")

hook = Hook("task_tracker_session")


@hook.on(ClaudePromptExpansion)
def record_session(event: ClaudePromptExpansion) -> AddContext | None:
    with debug_log(hook.id) as log:
        log.update(command_name=event.command_name, expansion_type=event.expansion_type)
        # Not left to the matcher: some versions of Claude Code took one with a hyphen as an
        # unanchored regex, which also matches other commands.
        if event.command_name != "task-tracker":
            log["reason"] = "command_name is not task-tracker"
            return None
        if event.expansion_type != "slash_command":
            log["reason"] = "not a slash_command expansion"
            return None

        task_name = next(iter(event.command_args.split()), "")
        log["task_name"] = task_name
        if not TASK_NAME_RE.match(task_name):
            log["reason"] = "invalid task name"
            return AddContext(
                f"[task-tracker] タスク名 '{task_name}' が不正か空です"
                "（英数字・ハイフン・アンダースコアのみ、先頭は英数字である必要があります）。"
                "セッションIDの記録はスキップされました。ユーザーに正しいタスク名での再実行を促してください。"
            )
        if not event.session_id:
            log["reason"] = "no session_id in payload"
            return None

        task_dir = resolve_project_dir(event.cwd) / ".claude" / "tasks" / task_name
        added = append_session(task_dir, event.session_id)
        log["reason"] = "session recorded" if added else "duplicate session_id, not appended"
        log.update(task_dir=str(task_dir), session_id=event.session_id)
        return None


def append_session(task_dir: Path, session_id: str) -> bool:
    """False when the session is already the last one in the file."""
    task_dir.mkdir(parents=True, exist_ok=True)
    path = task_dir / "sessions.md"
    is_new = not path.exists()
    if not is_new:
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if lines and lines[-1].rsplit(" ", 1)[-1] == session_id:
            return False
    with open(path, "a", encoding="utf-8") as file:
        if is_new:
            file.write(f"# task-tracker sessions: {task_dir.name}\n\n")
        file.write(f"- {datetime.now().astimezone().isoformat()} {session_id}\n")
    return True
