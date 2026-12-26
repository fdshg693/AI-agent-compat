"""When a turn ends, add what the agent said to the log of ``long_run_collector``.

No event carries every message of a turn, so this reads the transcript from the line where
the last run stopped. It never keeps the agent working.

環境変数（省略可。配置先の `.env` にも書ける）:
- `HOOK_LOG` 結果を配置先の `logs/long_run_statement_collector/` に書き出すか（既定 false）。
"""

from __future__ import annotations

import json

from agent_hook_kit import Hook, Stop

from agent_tooling.hooks.common.hook_log import debug_log
from agent_tooling.hooks.common.long_run_state import (
    append_log,
    load_state,
    save_state,
    session_paths,
)
from agent_tooling.hooks.common.paths import hook_dir

hook = Hook("long_run_statement_collector")


@hook.stop()
def collect_statements(event: Stop) -> None:
    with debug_log(hook.id) as log:
        log["session_id"] = event.session_id
        if event.continued:
            log["reason"] = "stop_hook_active, skipping"
            return
        if not event.session_id or not event.transcript_path:
            log["reason"] = "missing session_id/transcript_path"
            return
        state_file, log_file = session_paths(hook_dir(), event.session_id)
        state = load_state(state_file)
        texts, state["transcript_offset"] = extract_assistant_texts(
            event.transcript_path, state["transcript_offset"]
        )
        for text in texts:
            append_log(log_file, {"type": "statement", "text": text})
        save_state(state_file, state)
        log.update(reason="recorded", statements=len(texts))


def extract_assistant_texts(transcript_path: str, start_line: int) -> tuple[list[str], int]:
    """The agent's texts from ``start_line`` on, and the line to start from next time.

    Lines that cannot be read are skipped: a broken transcript must not break the hook.
    """
    texts: list[str] = []
    line_count = start_line
    try:
        with open(transcript_path, encoding="utf-8") as file:
            for index, line in enumerate(file):
                if index < start_line:
                    continue
                line_count = index + 1
                texts.extend(_texts_of(line))
    except OSError:
        return texts, start_line
    return texts, line_count


def _texts_of(line: str) -> list[str]:
    try:
        entry = json.loads(line)
    except ValueError:
        return []
    if not isinstance(entry, dict) or entry.get("type") != "assistant":
        return []
    message = entry.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    found = [
        item.get("text")
        for item in (content if isinstance(content, list) else [])
        if isinstance(item, dict) and item.get("type") == "text"
    ]
    return [text for text in found if isinstance(text, str) and text.strip()]
