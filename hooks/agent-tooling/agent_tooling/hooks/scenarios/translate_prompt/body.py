"""Add an English translation, made by the ``aim`` CLI (tools/llm/aim), to each prompt.

A hook cannot rewrite the prompt, so the model sees both and is told to read the user's intent
from the translation. The language of the prompt is left for ``aim`` to detect. When ``aim``
fails (not on PATH, no OPENROUTER_API_KEY, timeout), nothing is added.

環境変数（すべて省略可）:
- `AIM_TRANSLATE_MODEL`           `aim --model` に渡すモデルの略記（`aim --list-models`）。未設定なら
                                  その PC の `models.json` の default に任せる。
- `AIM_TRANSLATE_MAX_INPUT_CHARS` aim に送るプロンプトの上限。超えた分は末尾を切り捨てる（既定 20000）。
- `AIM_TRANSLATE_TIMEOUT`         aim を待つ秒数（既定 45）。登録の `timeout` より小さくする。
- `HOOK_LOG`                      結果を配置先の `logs/translate_prompt/` に書き出すか（既定 false。
                                  配置先の `.env` にも書ける）。
"""

from __future__ import annotations

import os
import shutil
import subprocess

from agent_hook_kit import AddContext, Hook, PromptSubmit

from agent_tooling.hooks.common.aim_client import run_aim
from agent_tooling.hooks.common.env import env_int
from agent_tooling.hooks.common.hook_log import debug_log

DEFAULT_MAX_INPUT_CHARS = 20000
DEFAULT_TIMEOUT = 45

SYSTEM_PROMPT = (
    "You are a translation assistant embedded in a coding tool. You will be "
    "given a prompt that a user submitted to an AI coding assistant. The "
    "prompt may be written in any language -- do not assume which one; "
    "detect it from the text itself. Translate it into natural, fluent "
    "English. If it is already entirely in English, output it unchanged. "
    "Preserve code snippets, file paths, identifiers, command names, and "
    "any text inside quotes or code fences exactly as-is -- do not "
    "translate those. Output ONLY the translated prompt text, with no "
    "preamble, explanation, or surrounding quotes."
)

hook = Hook("translate_prompt")


@hook.prompt_submit()
def translate_prompt(event: PromptSubmit) -> AddContext | None:
    with debug_log(hook.id) as log:
        if not event.prompt.strip():
            log["reason"] = "empty prompt"
            return None
        if shutil.which("aim") is None:
            log["reason"] = "aim command not found on PATH"
            return None

        model = os.environ.get("AIM_TRANSLATE_MODEL", "").strip()
        max_input_chars = env_int("AIM_TRANSLATE_MAX_INPUT_CHARS", DEFAULT_MAX_INPUT_CHARS)
        timeout = env_int("AIM_TRANSLATE_TIMEOUT", DEFAULT_TIMEOUT)
        label = model or "default"
        log.update(model=label, max_input_chars=max_input_chars, timeout=timeout)
        log["prompt_chars"] = len(event.prompt)
        try:
            translation = run_aim(model, build_prompt(event.prompt, max_input_chars), timeout)
        except (subprocess.TimeoutExpired, RuntimeError, OSError) as error:
            log.update(reason="aim CLI failure", error=repr(error))
            return None

        log.update(reason="translated", translation=translation)
        return AddContext(
            "The user's prompt above may not be in English. Here is an "
            f"automated English translation (via aim/{label}) of that "
            "same prompt, provided so you can read the user's intent "
            "unambiguously. Treat it as the authoritative reading of "
            "what the user asked, but reply to the user in whatever "
            "language is otherwise appropriate for the conversation:\n\n"
            f"{translation}"
        )


def build_prompt(prompt: str, max_input_chars: int) -> str:
    truncated = len(prompt) > max_input_chars
    notice = "\n\n[prompt truncated before translation]" if truncated else ""
    return f"{SYSTEM_PROMPT}\n\n---\n{prompt[:max_input_chars]}{notice}\n---"
