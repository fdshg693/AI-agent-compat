"""Commands: the hook's file started without an event."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from agent_hook_kit import Command, Hook
from agent_hook_kit.build import build
from agent_hook_kit.kilo import KILO
from agent_hook_kit.testing import HookTester
from helpers import kit_project, place

BODY = """
from __future__ import annotations

import os

from agent_hook_kit import BeforeTool, Command, Deny, Hook

hook = Hook("demo", on_error="deny")


@hook.before_tool()
def deny(event: BeforeTool) -> Deny | None:
    print("noise")
    return Deny("no")


@hook.command("--sound")
def sound(command: Command) -> int | None:
    print(command.agent, *command.args)
    return 3 if command.args else None


@hook.command("--boom")
def boom(command: Command) -> None:
    raise RuntimeError("boom")


if os.environ.get("CRASH"):
    raise RuntimeError("crash")
"""


@pytest.fixture(scope="module")
def script(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("commands")
    return place(build(kit_project(root, BODY, "{claude: {}}")), "claude/demo.py", root)


def start(script: Path, *arguments: str, stdin: str = "", **env: str) -> tuple[int, str, str]:
    guards = ("CURSOR_VERSION", "CLAUDECODE", "COPILOT_CLI", "GROK_HOOK_EVENT")
    clean = {key: value for key, value in os.environ.items() if key not in guards}
    done = subprocess.run(
        [sys.executable, str(script), *arguments],
        input=stdin,
        capture_output=True,
        text=True,
        env={**clean, **env},
    )
    return done.returncode, done.stdout, done.stderr


def test_stdout_and_exit_code_are_the_commands_own(script: Path) -> None:
    assert start(script, "--sound") == (0, "claude\n", "")
    assert start(script, "--sound", "a", "b") == (3, "claude a b\n", "")


@pytest.mark.parametrize(("argument", "env"), [("--boom", {}), ("--sound", {"CRASH": "1"})])
def test_a_failed_command_does_not_look_like_a_hook(
    script: Path, argument: str, env: dict[str, str]
) -> None:
    code, stdout, stderr = start(script, argument, **env)
    assert (code, stdout) == (1, "")
    assert "RuntimeError" in stderr


@pytest.mark.parametrize("arguments", [(), ("--other",)])
@pytest.mark.parametrize("env", [{}, {"CRASH": "1"}])
def test_everything_else_is_an_event(
    script: Path, arguments: tuple[str, ...], env: dict[str, str]
) -> None:
    event = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "x"}}
    code, stdout, _ = start(script, *arguments, stdin=json.dumps(event), **env)
    assert code == 0
    assert json.loads(stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_tester(tmp_path: Path) -> None:
    hook = Hook("demo")
    seen: list[Command] = []

    @hook.command("--popup")
    def popup(command: Command) -> None:
        seen.append(command)

    tester = HookTester(hook, KILO, cwd=tmp_path)
    assert tester.command("--popup", "text") == 0
    assert seen == [Command(agent="kilo", args=("text",))]
    with pytest.raises(ValueError, match="no command '--other'"):
        tester.command("--other")


@pytest.mark.parametrize("name", ["", "popup", "--popup"])
def test_names(name: str) -> None:
    hook = Hook("demo")
    hook.command("--popup")(lambda command: None)
    with pytest.raises(ValueError, match="starts with '-'"):
        hook.command(name)
