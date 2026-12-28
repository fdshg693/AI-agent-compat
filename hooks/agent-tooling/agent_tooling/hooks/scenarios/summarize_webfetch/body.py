"""Replace a long ``WebFetch`` result with a summary made by the ``aim`` CLI (tools/llm/aim).

WebFetch already runs the page through a small model, but the answer can still be huge. The
full text is saved to ``logs/webfetch_fulltext/`` next to the installed hook first, and the
summary names that file. When there is nothing to summarize or ``aim`` fails (not on PATH, no
OPENROUTER_API_KEY, timeout), the result stays.

環境変数（すべて省略可）:
- `AIM_WEBFETCH_SUMMARY_MODEL`           `aim --model` に渡すモデルの略記（`aim --list-models`）。
                                         未設定ならその PC の `models.json` の default に任せる。
- `AIM_WEBFETCH_SUMMARY_THRESHOLD`       要約を始める文字数（既定 4000）。
- `AIM_WEBFETCH_SUMMARY_MAX_INPUT_CHARS` aim に送る本文の上限。超えた分は末尾を切り捨てる
                                         （既定 40000）。保存する全文は切らない。
- `AIM_WEBFETCH_SUMMARY_TIMEOUT`         aim を待つ秒数（既定 120）。
- `HOOK_LOG`                             結果を配置先の `logs/summarize_webfetch/` に書き出すか
                                         （既定 false。配置先の `.env` にも書ける）。全文の保存には
                                         関係しない。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

from agent_hook_kit import AddContext, AfterTool, Hook
from agent_hook_kit.claude import (
    ClaudeReplaceResult,
    ClaudeWebFetchResult,
    claude_web_fetch_result,
)

from agent_tooling.hooks.common.aim_client import run_aim
from agent_tooling.hooks.common.env import env_int
from agent_tooling.hooks.common.hook_log import debug_log
from agent_tooling.hooks.common.paths import hook_dir

FULLTEXT_DIR_NAME = "webfetch_fulltext"
DEFAULT_THRESHOLD = 4000
DEFAULT_MAX_INPUT_CHARS = 40000
DEFAULT_TIMEOUT = 120

SYSTEM_PROMPT = (
    "You are a summarization assistant embedded in a coding tool. You will "
    "be given the result of fetching and processing a web page. Summarize "
    "it concisely so another AI coding assistant can use the summary as "
    "context instead of the full text. Preserve concrete facts, numbers, "
    "names, code snippets, and structural landmarks (headings, list items) "
    "that a coding assistant would need. Use bullet points. Do not omit "
    "details relevant to the original fetch prompt."
)

hook = Hook("summarize_webfetch")


@hook.after_tool()
def summarize_webfetch(event: AfterTool) -> tuple[ClaudeReplaceResult | AddContext, ...] | None:
    with debug_log(hook.id) as log:
        log["tool_name"] = event.tool_name
        if shutil.which("aim") is None:
            log["reason"] = "aim command not found on PATH"
            return None
        page = claude_web_fetch_result(event)
        if page is None or not page.text:
            log["reason"] = "no result text in tool_response"
            return None
        chars = len(page.text)
        threshold = env_int("AIM_WEBFETCH_SUMMARY_THRESHOLD", DEFAULT_THRESHOLD)
        log.update(url=page.url, content_chars=chars, threshold=threshold)
        if chars < threshold:
            log["reason"] = "below threshold, no need to summarize"
            return None
        try:
            saved = save_full_text(page)
        except OSError as error:
            log.update(reason="failed to write full-text log", error=repr(error))
            return None
        log["fulltext_log_path"] = str(saved)

        model = os.environ.get("AIM_WEBFETCH_SUMMARY_MODEL", "").strip()
        max_input_chars = env_int("AIM_WEBFETCH_SUMMARY_MAX_INPUT_CHARS", DEFAULT_MAX_INPUT_CHARS)
        timeout = env_int("AIM_WEBFETCH_SUMMARY_TIMEOUT", DEFAULT_TIMEOUT)
        label = model or "default"
        log.update(model=label, max_input_chars=max_input_chars, timeout=timeout)
        try:
            summary = run_aim(model, build_prompt(page, max_input_chars), timeout)
        except (subprocess.TimeoutExpired, RuntimeError, OSError) as error:
            log.update(reason="aim CLI failure", error=repr(error))
            return None

        log.update(reason="summarized", summary=summary)
        return (
            page.replaced(
                f"[aim summary ({label}) of WebFetch result for {page.url} "
                f"({page.code} {page.code_text}), {chars} chars original]\n\n"
                f"{summary}\n\n"
                f"Full original result saved to: {saved}"
            ),
            AddContext(
                f"The WebFetch result for {page.url} was large ({chars} "
                "chars) and has been replaced with an aim-generated summary "
                f"below. The full original text was saved to {saved} -- "
                "read that file if exact/verbatim content is needed."
            ),
        )


def save_full_text(page: ClaudeWebFetchResult) -> Path:
    folder = hook_dir() / "logs" / FULLTEXT_DIR_NAME
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{time.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}.log"
    header = (
        f"URL: {page.url}\n"
        f"Prompt: {page.prompt}\n"
        f"HTTP: {page.code} {page.code_text}\n"
        f"Bytes fetched: {page.num_bytes}\n"
        f"Result chars: {len(page.text)}\n"
        "---\n"
    )
    path.write_text(header + page.text, encoding="utf-8")
    return path


def build_prompt(page: ClaudeWebFetchResult, max_input_chars: int) -> str:
    truncated = len(page.text) > max_input_chars
    return (
        f"{SYSTEM_PROMPT}\n\n"
        f"URL: {page.url}\n"
        f"Original fetch prompt: {page.prompt}\n"
        f"HTTP status: {page.code} {page.code_text}\n"
        + (" (result truncated before summarization)" if truncated else "")
        + f"\n\n---\n{page.text[:max_input_chars]}\n---\n\nSummarize the above."
    )
