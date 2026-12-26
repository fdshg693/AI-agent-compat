"""Log every tool call, and have the agent check itself when it has gone on for long.

Two counters per session (``hooks/common/long_run_state.py``): the calls since the last
question to the user, where a failure weighs more, and the failures in a row. When one
reaches its limit it starts over, and the agent gets a text to deal with. The log is shared
with ``long_run_statement_collector``.

環境変数（省略可）:
- `LONG_RUN_OP_THRESHOLD`             ユーザーへの質問なしで、加重操作量（成功 +1・失敗 +3）が
                                      いくつに達したら自己点検を促すか（既定 30）。
- `LONG_RUN_FAILURE_STREAK_THRESHOLD` 失敗が連続何回で促すか（既定 3）。
- `HOOK_LOG`                          結果を配置先の `logs/long_run_collector/` に書き出すか
                                      （既定 false。配置先の `.env` にも書ける）。
"""

from __future__ import annotations

from agent_hook_kit import AfterTool, Hook
from agent_hook_kit.claude import ClaudeFeedback, claude_read

from agent_tooling.hooks.common.env import env_int
from agent_tooling.hooks.common.hook_log import debug_log
from agent_tooling.hooks.common.long_run_state import record_and_maybe_nudge
from agent_tooling.hooks.common.paths import hook_dir

DEFAULT_WEIGHTED_THRESHOLD = 30
DEFAULT_FAILURE_STREAK_THRESHOLD = 3

hook = Hook("long_run_collector")


@hook.after_tool()
def collect(event: AfterTool) -> ClaudeFeedback | None:
    with debug_log(hook.id) as log:
        log["tool_name"] = event.tool_name
        if not event.tool_name or not event.session_id:
            log["reason"] = "no tool_name/session_id in payload"
            return None
        log["success"] = event.outcome != "failed"
        weighted_count, failure_streak, nudge = record_and_maybe_nudge(
            hook_dir(),
            event.session_id,
            log_entry(event),
            weighted_threshold=env_int("LONG_RUN_OP_THRESHOLD", DEFAULT_WEIGHTED_THRESHOLD),
            failure_streak_threshold=env_int(
                "LONG_RUN_FAILURE_STREAK_THRESHOLD", DEFAULT_FAILURE_STREAK_THRESHOLD
            ),
        )
        log.update(weighted_count=weighted_count, failure_streak=failure_streak)
        log["reason"] = "recorded" if nudge is None else "threshold reached, nudge sent"
        return None if nudge is None else ClaudeFeedback(nudge)


def log_entry(event: AfterTool) -> dict[str, object]:
    """What the log says about one call. Calls without a type of their own are ``tool_call``."""
    entry: dict[str, object] = {"type": "tool_call", "tool": event.tool_name}
    if event.tool_name == "Read":
        read = claude_read(event)
        entry.update(type="read_file", file_path=read.path if read else None)
    elif event.kind == "shell":
        entry.update(type="command", command=event.command)
    elif event.tool_name == "AskUserQuestion":
        entry["type"] = "ask_user_question"
    entry["success"] = event.outcome != "failed"
    return entry
