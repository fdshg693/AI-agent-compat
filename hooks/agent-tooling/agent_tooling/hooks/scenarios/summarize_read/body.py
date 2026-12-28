"""Replace a long ``Read`` result with a summary made by the ``aim`` CLI (tools/llm/aim).

The file has been read by then; only what the model sees changes. When there is nothing to
summarize or ``aim`` fails (not on PATH, no OPENROUTER_API_KEY, timeout), the result stays.

環境変数（すべて省略可）:
- `AIM_SUMMARY_MODEL`           `aim --model` に渡すモデルの略記（`aim --list-models`）。未設定なら
                                その PC の `models.json` の default に任せる。
- `AIM_SUMMARY_THRESHOLD`       要約を始める文字数（既定 4000）。
- `AIM_SUMMARY_MAX_INPUT_CHARS` aim に送る本文の上限。超えた分は末尾を切り捨てる（既定 40000）。
- `AIM_SUMMARY_TIMEOUT`         aim を待つ秒数（既定 120）。
- `HOOK_LOG`                    結果を配置先の `logs/summarize_read/` に書き出すか（既定 false。
                                配置先の `.env` にも書ける）。
"""

from __future__ import annotations

import os
import shutil
import subprocess

from agent_hook_kit import AddContext, AfterTool, Hook
from agent_hook_kit.claude import ClaudeReadResult, ClaudeReplaceResult, claude_read_result

from agent_tooling.hooks.common.aim_client import run_aim
from agent_tooling.hooks.common.env import env_int
from agent_tooling.hooks.common.hook_log import debug_log

DEFAULT_THRESHOLD = 4000
DEFAULT_MAX_INPUT_CHARS = 40000
DEFAULT_TIMEOUT = 120

SYSTEM_PROMPT = (
    "You are a summarization assistant embedded in a coding tool. You will "
    "be given an excerpt read from a file. Summarize it concisely so another "
    "AI coding assistant can use the summary as context instead of the full "
    "text. Preserve exact identifiers (function/class/variable names), "
    "signatures, important constants, and structural landmarks (section "
    "headings, line ranges they cover). Use bullet points. Do not omit "
    "details a coding assistant would need to answer questions about this "
    "content. If the excerpt is prose/documentation rather than code, "
    "summarize the key points and structure instead."
)

hook = Hook("summarize_read")


@hook.after_tool(tools=("read",))
def summarize_read(event: AfterTool) -> tuple[ClaudeReplaceResult | AddContext, ...] | None:
    with debug_log(hook.id) as log:
        log["tool_name"] = event.tool_name
        if shutil.which("aim") is None:
            log["reason"] = "aim command not found on PATH"
            return None
        read = claude_read_result(event)
        if read is None or not read.content:
            log["reason"] = "no text in the result (image/pdf/notebook/etc.)"
            return None
        chars = len(read.content)
        threshold = env_int("AIM_SUMMARY_THRESHOLD", DEFAULT_THRESHOLD)
        log.update(file_path=read.path, content_chars=chars, threshold=threshold)
        if chars < threshold:
            log["reason"] = "below threshold, no need to summarize"
            return None

        model = os.environ.get("AIM_SUMMARY_MODEL", "").strip()
        max_input_chars = env_int("AIM_SUMMARY_MAX_INPUT_CHARS", DEFAULT_MAX_INPUT_CHARS)
        timeout = env_int("AIM_SUMMARY_TIMEOUT", DEFAULT_TIMEOUT)
        label = model or "default"
        log.update(model=label, max_input_chars=max_input_chars, timeout=timeout)
        try:
            summary = run_aim(model, build_prompt(read, max_input_chars), timeout)
        except (subprocess.TimeoutExpired, RuntimeError, OSError) as error:
            log.update(reason="aim CLI failure", error=repr(error))
            return None

        log.update(reason="summarized", summary=summary)
        lines = line_range(read)
        return (
            read.replaced(
                f"[aim summary ({label}) of lines {lines} of {read.total_lines} total, "
                f"{chars} chars original]\n\n{summary}"
            ),
            AddContext(
                f"The content of {read.path} (lines {lines}) was large ({chars} "
                "chars) and has been replaced with an aim-generated "
                "summary below. Re-read a narrower offset/limit range on "
                "the same file if exact text (e.g. precise line numbers or "
                "verbatim code) is needed."
            ),
        )


def line_range(read: ClaudeReadResult) -> str:
    return f"{read.start_line}-{read.start_line + read.num_lines - 1}"


def build_prompt(read: ClaudeReadResult, max_input_chars: int) -> str:
    truncated = len(read.content) > max_input_chars
    return (
        f"{SYSTEM_PROMPT}\n\n"
        f"File: {read.path}\n"
        f"Lines {line_range(read)} of {read.total_lines} total."
        + (" (excerpt truncated before summarization)" if truncated else "")
        + f"\n\n---\n{read.content[:max_input_chars]}\n---\n\nSummarize the above."
    )
