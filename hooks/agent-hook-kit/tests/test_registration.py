"""The registrations ``snippet`` prints, and ``check-registrations``."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from agent_hook_kit.cli import main
from agent_hook_kit.registration import command

COMMAND_AGENTS = ("claude", "codex", "cursor", "antigravity", "copilot")

# skill-tools registers the same commands and cannot import this package. Its
# tests/test_hook_registrars.py holds the same values: change both.
GUARD = (
    "import os,sys;p=sys.argv[1];del sys.argv[0];sys.path[0]=os.path.dirname(p);"
    "os.path.isfile(p) or sys.exit('hook file not found: '+p);"
    "import runpy;runpy.run_path(p,run_name='__main__')"
)
GUARD_EXIT_0 = (
    "import os,sys;p=sys.argv[1];del sys.argv[0];sys.path[0]=os.path.dirname(p);"
    "os.path.isfile(p) or sys.exit(print('hook file not found: '+p,file=sys.stderr));"
    "import runpy;runpy.run_path(p,run_name='__main__')"
)
UV_GUARD = (
    "import os,sys;del sys.path[0];import subprocess;p=sys.argv[-1];"
    "os.path.isfile(p) or sys.exit('hook file not found: '+p);"
    "sys.exit(subprocess.call(sys.argv[1:]) and 1)"
)
NOT_FOR_COPILOT = {"bash": "exit 0", "powershell": "exit 0"}
CODEX_WINDOWS = (
    'powershell -NoProfile -Command "python (Join-Path (git rev-parse --show-toplevel) '
    "'hooks/x.py')\""
)
PASS_ENTRIES = {
    ("claude", "darwin"): {
        "type": "command",
        "command": "python3",
        "args": ["-c", GUARD, "${CLAUDE_PROJECT_DIR}/hooks/x.py"],
        **NOT_FOR_COPILOT,
    },
    ("claude", "win32"): {
        "type": "command",
        "command": "python",
        "args": ["-c", GUARD, "${CLAUDE_PROJECT_DIR}/hooks/x.py"],
        **NOT_FOR_COPILOT,
    },
    ("codex", "darwin"): {
        "type": "command",
        "command": 'python3 "$(git rev-parse --show-toplevel)/hooks/x.py" || exit 1',
        "commandWindows": CODEX_WINDOWS,
    },
    ("codex", "win32"): {
        "type": "command",
        "command": 'python3 "$(git rev-parse --show-toplevel)/hooks/x.py" || exit 1',
        "commandWindows": CODEX_WINDOWS,
    },
    ("cursor", "darwin"): {"command": "python3 hooks/x.py || exit 1"},
    ("cursor", "win32"): {"command": f'python -c "{GUARD}" hooks/x.py'},
    ("antigravity", "darwin"): {"type": "command", "command": "python3 hooks/x.py"},
    ("antigravity", "win32"): {"type": "command", "command": "python hooks/x.py"},
    ("copilot", "darwin"): {
        "type": "command",
        "command": "python3 hooks/x.py || exit 0",
        "cwd": ".",
    },
    ("copilot", "win32"): {
        "type": "command",
        "command": f'python -c "{GUARD_EXIT_0}" hooks/x.py',
        "cwd": ".",
    },
}


@pytest.mark.parametrize(("agent", "platform"), PASS_ENTRIES)
def test_pass_commands(monkeypatch: pytest.MonkeyPatch, agent: str, platform: str) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    assert command(agent, "hooks/x.py", "pass") == PASS_ENTRIES[agent, platform]


@pytest.mark.parametrize("agent", COMMAND_AGENTS)
def test_deny_commands_start_the_file_directly(agent: str) -> None:
    entry = command(agent, "hooks/x.py", "deny")
    assert "-c" not in entry.get("args", []) and "exit" not in entry["command"]
    assert (entry.get("bash") == "exit 0") == (agent == "claude")


def test_uv_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    root = "${CLAUDE_PROJECT_DIR}"
    git = "$(git rev-parse --show-toplevel)"
    claude = command("claude", "hooks/x.py", "pass", "uv-project")
    assert claude["command"] == "python3"
    assert claude["args"] == ["-c", UV_GUARD, "uv", "run", "--project", root, f"{root}/hooks/x.py"]
    claude = command("claude", "hooks/x.py", "deny", "uv-script")
    assert (claude["command"], claude["args"]) == ("uv", ["run", "--script", f"{root}/hooks/x.py"])
    codex = command("codex", "hooks/x.py", "pass", "uv-project")
    assert codex["command"] == f'uv run --project "{git}" "{git}/hooks/x.py" || exit 1'
    assert codex["commandWindows"] == (
        'powershell -NoProfile -Command "uv run --project (git rev-parse --show-toplevel) '
        "(Join-Path (git rev-parse --show-toplevel) 'hooks/x.py')\""
    )
    cursor = command("cursor", "hooks/x.py", "pass", "uv-script")
    assert cursor["command"] == "uv run --script hooks/x.py || exit 1"
    antigravity = command("antigravity", "hooks/x.py", "pass", "uv-project")
    assert antigravity["command"] == "uv run --project . hooks/x.py"
    monkeypatch.setattr(sys, "platform", "win32")
    cursor = command("cursor", "hooks/x.py", "pass", "uv-script")
    assert cursor["command"] == f'python -c "{UV_GUARD}" uv run --script hooks/x.py'
    assert 'and 0)" uv run' in command("copilot", "hooks/x.py", "pass", "uv-script")["command"]


# --- snippet ---


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A hook project in a subfolder, with spaces, of a repository."""
    root = tmp_path / "my repo"
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    folder = root / "dev tools"
    assert main(["init", str(folder)]) == 0
    write_hook_yaml(folder)
    monkeypatch.chdir(folder)
    return folder


def write_hook_yaml(folder: Path, runner: str = "python", extra: str = "") -> None:
    """The template's hook for every agent."""
    path = folder / "agent_hooks/hooks/protect_generated/hook.yaml"
    text = path.read_text(encoding="utf-8").split("agents:")[0]
    options = f"{{runner: {runner}{', dependencies: [pyyaml]' * (runner == 'uv-script')}{extra}}}"
    if runner == "uv-project":
        text = text.replace("module:", "distributable: false\nmodule:")
    lines = [f"  {agent}: {options}\n" for agent in COMMAND_AGENTS]
    path.write_text(text + "agents:\n" + "".join(lines) + "  kilo: {}\n", encoding="utf-8")


def edit_body(folder: Path, old: str, new: str) -> None:
    path = folder / "agent_hooks/hooks/protect_generated/body.py"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def snippet(capsys: pytest.CaptureFixture[str], agent: str, *options: str) -> Any:
    capsys.readouterr()
    assert main(["snippet", "protect_generated", "--agent", agent, *options]) == 0
    return json.loads(capsys.readouterr().out)


def entry_of(agent: str, printed: Any) -> dict[str, Any]:
    """The one entry of a printed registration."""
    (events,) = [v for k, v in printed.items() if k != "version"]
    ((item,),) = events.values()
    entry: dict[str, Any] = item["hooks"][0] if "hooks" in item else item
    return entry


@pytest.mark.skipif(sys.platform == "win32", reason="runs the commands in a POSIX shell")
@pytest.mark.parametrize("on_error", ["deny", "pass"])
@pytest.mark.parametrize("agent", COMMAND_AGENTS)
def test_in_place_commands_start_the_built_file(
    project: Path, capsys: pytest.CaptureFixture[str], agent: str, on_error: str
) -> None:
    if on_error == "pass":
        edit_body(project, ', on_error="deny"', "")
    assert main(["build"]) == 0
    entry = entry_of(agent, snippet(capsys, agent, "--in-place"))
    root = project.parent
    words = [w.replace("${CLAUDE_PROJECT_DIR}", str(root)) for w in entry.get("args", [])]
    clean = {k: v for k, v in os.environ.items() if k not in ("COPILOT_CLI", "CURSOR_VERSION")}

    def start() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [entry["command"], *words] if words else entry["command"],
            shell=not words,
            # Only Codex starts hooks somewhere else than at the top.
            cwd=project if agent == "codex" else root,
            input="{",
            capture_output=True,
            text=True,
            env=clean,
        )

    # Input it cannot read: the hook itself answers, with 0.
    result = start()
    assert result.returncode == 0, result.stderr
    assert "protect_generated" in result.stderr
    (project / f"agent_hooks/generated/{agent}/protect_generated.py").unlink()
    passed = {"copilot": 0, "antigravity": 2}.get(agent, 1)
    assert start().returncode == (passed if on_error == "pass" else 2)


@pytest.mark.parametrize("runner", ["uv-script", "uv-project"])
@pytest.mark.parametrize("agent", COMMAND_AGENTS)
def test_snippet_for_uv(
    project: Path, capsys: pytest.CaptureFixture[str], agent: str, runner: str
) -> None:
    write_hook_yaml(project, runner)
    copied = entry_of(agent, snippet(capsys, agent))
    text = " ".join([copied["command"], *copied.get("args", [])])
    assert "uv run --" + runner.removeprefix("uv-") in text
    in_place = entry_of(agent, snippet(capsys, agent, "--in-place"))
    text = " ".join([in_place["command"], *in_place.get("args", [])])
    assert f"dev tools/agent_hooks/generated/{agent}/protect_generated.py" in text


def test_in_place_errors(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def error(agent: str) -> str:
        capsys.readouterr()
        assert main(["snippet", "protect_generated", "--agent", agent, "--in-place"]) == 1
        captured = capsys.readouterr()
        assert captured.out == ""
        return captured.err

    assert ".kilo/plugin/" in error("kilo")
    (project / "agent_hooks/hooks/protect_generated/c.yaml").write_text("a: 1\n")
    write_hook_yaml(project, extra=", seed_files: [{source: c.yaml, path: config/c.yaml}]")
    assert "seed_files" in error("claude")


def test_in_place_needs_a_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    folder = tmp_path / "a"
    assert main(["init", str(folder)]) == 0
    command = ["snippet", "protect_generated", "--agent", "claude", "--project", str(folder)]
    assert main([*command, "--in-place"]) == 1
    assert "not in a git repository" in capsys.readouterr().err
    assert main(command) == 0


def test_in_place_refuses_a_path_no_shell_can_quote(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    folder = tmp_path / "it's"
    assert main(["init", str(folder)]) == 0
    command = ["snippet", "protect_generated", "--agent", "codex", "--project", str(folder)]
    assert main([*command, "--in-place"]) == 1
    assert "every shell" in capsys.readouterr().err
