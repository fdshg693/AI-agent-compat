"""Deny a ``Read`` that would return a lot of text, and have a subagent read it instead.

環境変数（省略可。配置先の `.env` にも書ける）:
- `HOOK_LOG` 判断の記録を配置先の `logs/block_large_read/` に書き出すか（既定 false）。
"""

from __future__ import annotations

from agent_hook_kit import BeforeTool, Deny, Hook
from agent_hook_kit.claude import claude_read

from agent_tooling.hooks.common.hook_log import debug_log

CHAR_THRESHOLD = 2000
DEFAULT_LIMIT = 2000  # the Read tool's own page size, in lines

hook = Hook("block_large_read")


@hook.before_tool(tools=("read",))
def block_large_read(event: BeforeTool) -> Deny | None:
    with debug_log(hook.id) as log:
        log["tool_name"] = event.tool_name
        read = claude_read(event)
        if read is None:
            log["reason"] = "not a Read call"
            return None
        log.update(file_path=read.path, offset=read.offset, limit=read.limit)
        try:
            with open(read.path, encoding="utf-8", errors="replace") as file:
                lines = file.readlines()
        except OSError as error:
            log.update(reason="OSError opening file", error=str(error))
            return None

        start = max((read.offset or 0) - 1, 0)
        selected = lines[start : start + (read.limit or DEFAULT_LIMIT)]
        char_count = sum(len(line) for line in selected)
        log.update(char_count=char_count, char_threshold=CHAR_THRESHOLD)
        if char_count < CHAR_THRESHOLD:
            log["reason"] = "below threshold, passed through"
            return None
        log["reason"] = "blocked: over threshold"
        return Deny(
            f"このファイル({read.path})の読み取り内容は{char_count}文字あり、"
            "巨大な読み取り内容です。メインの会話コンテキストを圧迫するため、"
            "直接Readするのではなく、サブエージェント(Agent tool)に読ませて"
            "要約・該当箇所の抽出をさせてください。"
        )
