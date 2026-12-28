"""Run the ``aim`` CLI (tools/llm/aim, OpenRouter-backed) with a prompt on stdin."""

import os
import subprocess


def run_aim(model, prompt, timeout, *, expand_paths=True):
    """Run `aim` with `prompt` on stdin and return its stdout.

    When `model` is empty, omit `--model` so aim uses that PC's `models.json`
    default. Otherwise run `aim --model <model>`.

    aim replaces `@path` in the prompt with the file's content, and fails when
    the path does not exist. `expand_paths=False` sends the prompt as it is.

    Raises `RuntimeError` if `aim` exits non-zero or returns an empty
    response, and lets `subprocess.TimeoutExpired` and `OSError` through.
    """
    command = ["aim"]
    nickname = model.strip() if isinstance(model, str) else ""
    if nickname:
        command.extend(["--model", nickname])
    if not expand_paths:
        command.append("--no-expand")
    proc = subprocess.run(
        command,
        input=prompt,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    if proc.returncode != 0:
        raise RuntimeError(f"aim exited with code {proc.returncode}: {proc.stderr.strip()}")

    output = proc.stdout.strip()
    if not output:
        raise RuntimeError(f"aim returned empty output: {proc.stderr.strip()}")
    return output
