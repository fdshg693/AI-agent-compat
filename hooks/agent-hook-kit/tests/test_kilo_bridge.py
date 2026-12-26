"""Runs the built Kilo plugin in Node, with the real Python hook behind it."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from agent_hook_kit.build import build
from helpers import kit_project

HERE = Path(__file__).resolve().parent
BODY = """
from __future__ import annotations

import json
import os

from agent_hook_kit import (
    AddContext, AfterTool, BeforeTool, Deny, Hook, NativeEvent, PromptSubmit, SessionStart, Stop
)

hook = Hook("demo_hook"OPTIONS)


def note(event) -> None:
    with open(os.environ["RESULT"], "a", encoding="utf-8") as file:
        file.write(json.dumps([type(event).__name__, event.subagent, event.cwd, dict(event.raw)]) + "\\n")


@hook.session_start()
def start(event: SessionStart) -> AddContext:
    note(event)
    return AddContext("welcome")


@hook.prompt_submit()
def prompt(event: PromptSubmit) -> AddContext | None:
    note(event)
    return AddContext("about " + event.prompt) if "?" in event.prompt else None


@hook.before_tool(tools=("shell",))
def guard(event: BeforeTool) -> Deny | None:
    return Deny("no \\u65e5\\u672c") if event.command == "rm" else None


@hook.before_tool(tools=("shell",))
def before(event: BeforeTool) -> AddContext | None:
    note(event)
    return AddContext("before") if event.command == "ls" else None


@hook.after_tool()
def after(event: AfterTool) -> AddContext | None:
    note(event)
    return AddContext("after") if event.kind != "read" else None


@hook.stop()
def stop(event: Stop) -> None:
    note(event)


@hook.native("kilo", "permission.asked")
def asked(event: NativeEvent) -> None:
    note(event)
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_bridge(tmp_path: Path) -> None:
    environment = {**os.environ, "RESULT": str(tmp_path / "result")}
    for name, options in (("OPEN", ""), ("CLOSED", ', on_error="deny"')):
        root = tmp_path / name
        body = BODY.replace("OPTIONS", options).replace('"demo_hook"', '"demo"')
        files = build(kit_project(root, body, "{kilo: {}}")).files
        folder = root / "plugin"
        folder.mkdir()
        for suffix in ("py", "ts"):
            (folder / f"demo.{suffix}").write_bytes(files[f"kilo/demo.{suffix}"])
        environment[name] = str(folder)
    result = subprocess.run(
        ["node", "--test", str(HERE / "kilo/bridge.test.mjs")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=environment,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
