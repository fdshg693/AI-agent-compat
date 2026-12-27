"""The commands, and the whole way from ``init`` to a hook an installer placed."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from agent_hook_kit.cli import _command, main

# Only there when the kit is checked out inside the umbrella repository.
SKILL_TOOLS = Path(__file__).resolve().parents[4] / "tools/skill-tools"
KIT = Path(__file__).resolve().parents[1]


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repo"
    assert main(["init", str(root)]) == 0
    monkeypatch.chdir(root)
    return root


def test_init_never_overwrites(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mine = tmp_path / "registry/repo-hooks.yaml"
    mine.parent.mkdir()
    mine.write_text("mine")
    assert main(["init", str(tmp_path)]) == 1
    assert "nothing was written" in capsys.readouterr().err
    assert mine.read_text() == "mine"
    assert [p.name for p in tmp_path.iterdir()] == ["registry"]


def test_init_with_a_package_name(tmp_path: Path) -> None:
    assert main(["init", str(tmp_path), "--package", "my_hooks"]) == 0
    assert main(["build", "--project", str(tmp_path)]) == 0
    assert (tmp_path / "my_hooks/generated/codex/protect_generated.py").is_file()
    assert main(["init", str(tmp_path / "b"), "--package", "not-a-name"]) == 1


def test_build_and_check(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["build", "--check"]) == 1
    assert "missing: claude/protect_generated.py" in capsys.readouterr().err
    assert main(["build"]) == 0
    assert main(["build", "--check"]) == 0


def test_generated_tests_pass(project: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(KIT)},
    )
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_run(project: Path, capsys: pytest.CaptureFixture[str], agent: str) -> None:
    command = ["run", "protect_generated", "--agent", agent]
    assert main([*command, "--write", "generated/a.py"]) == 0
    assert "is generated" in capsys.readouterr().out
    assert main([*command, "--write", "src/a.py"]) == 0
    assert "(empty: no opinion)" in capsys.readouterr().out
    assert main([*command, "--prompt", "x", "--after"]) == 1
    # Nothing is left in the project.
    assert not (project / "agent_hooks/generated").exists()


def test_run_with_a_payload_file(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    Path("payload.json").write_text("{")
    command = ["run", "protect_generated", "--agent", "codex", "--payload"]
    assert main([*command, "payload.json"]) == 0
    assert '"deny"' in capsys.readouterr().out
    assert main([*command, "missing.json"]) == 1


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--agent", "codex", "--read", "a"], "Codex has no read tool"),
        (["--agent", "cursor", "--shell", "ls"], "has no cursor in hook.yaml"),
    ],
)
def test_run_errors(
    project: Path, capsys: pytest.CaptureFixture[str], arguments: list[str], message: str
) -> None:
    assert main(["run", "protect_generated", *arguments]) == 1
    assert message in capsys.readouterr().err


def test_snippet_only_prints(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before = sorted(project.rglob("*.json"))
    assert main(["snippet", "protect_generated", "--agent", "claude"]) == 0
    ((event, [group]),) = json.loads(capsys.readouterr().out)["hooks"].items()
    assert (event, group["matcher"]) == ("PreToolUse", "^(Write|Edit|NotebookEdit)$")
    path = "${CLAUDE_PROJECT_DIR}/.claude/hooks/protect_generated.py"
    assert group["hooks"][0]["args"] == [path]
    assert main(["snippet", "protect_generated", "--agent", "codex"]) == 0
    entry = json.loads(capsys.readouterr().out)["hooks"]["PreToolUse"][0]["hooks"][0]
    assert entry["command"].endswith('/.codex/hooks/protect_generated.py"')
    assert "commandWindows" in entry
    assert sorted(project.rglob("*.json")) == before
    assert main(["snippet", "nothing", "--agent", "claude"]) == 1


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
    assert _command(agent, "hooks/x.py", "pass") == PASS_ENTRIES[agent, platform]


@pytest.mark.parametrize("agent", ["claude", "codex", "cursor", "antigravity", "copilot"])
def test_deny_commands_start_the_file_directly(agent: str) -> None:
    entry = _command(agent, "hooks/x.py", "deny")
    assert "-c" not in entry.get("args", []) and "exit" not in entry["command"]
    assert (entry.get("bash") == "exit 0") == (agent == "claude")


def never_blocks(project: Path) -> None:
    """Make the hook of the template an ``on_error="pass"`` one."""
    path = project / "agent_hooks/hooks/protect_generated/body.py"
    text = path.read_text(encoding="utf-8")
    assert ', on_error="deny"' in text
    path.write_text(text.replace(', on_error="deny"', ""), encoding="utf-8")


def every_agent(project: Path) -> None:
    path = project / "agent_hooks/hooks/protect_generated/hook.yaml"
    text = path.read_text(encoding="utf-8").split("agents:")[0]
    agents = ("claude", "codex", "cursor", "antigravity", "copilot", "kilo")
    path.write_text(text + "agents:\n" + "".join(f"  {a}: {{}}\n" for a in agents))


@pytest.mark.parametrize("agent", ["cursor", "antigravity", "copilot", "kilo"])
def test_run_on_the_other_agents(
    project: Path, capsys: pytest.CaptureFixture[str], agent: str
) -> None:
    every_agent(project)
    command = ["run", "protect_generated", "--agent", agent]
    assert main([*command, "--write", "generated/a.py"]) == 0
    out = capsys.readouterr().out
    assert "is generated" in out
    # A denied call has no later step.
    assert out.count("payload:") == 1
    assert main([*command, "--write", "src/a.py"]) == 0
    assert "is generated" not in capsys.readouterr().out


def test_run_shows_context_that_arrives_later(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TMPDIR", str(project))
    every_agent(project)
    (project / "agent_hooks/hooks/protect_generated/body.py").write_text(
        "from agent_hook_kit import AddContext, BeforeTool, Hook\n"
        'hook = Hook("protect_generated")\n'
        "@hook.before_tool()\n"
        "def f(event: BeforeTool) -> AddContext:\n"
        '    return AddContext("CONTEXT")\n'
    )
    for agent, steps in (("cursor", 1), ("antigravity", 2), ("kilo", 1)):
        assert main(["run", "protect_generated", "--agent", agent, "--shell", "ls"]) == 0
        out = capsys.readouterr().out
        assert (out.count("payload:"), out.count("CONTEXT")) == (steps, 1)


def test_kilo_snippet_only_says_where_to_copy(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    every_agent(project)
    assert main(["snippet", "protect_generated", "--agent", "kilo"]) == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "kilo/protect_generated.py, kilo/protect_generated.ts to .kilo/plugin/" in captured.err


@pytest.mark.skipif(
    not SKILL_TOOLS.is_dir() or shutil.which("uv") is None, reason="needs the umbrella and uv"
)
@pytest.mark.parametrize("on_error", ["deny", "pass"])
def test_installer_accepts_every_agent(
    project: Path, capsys: pytest.CaptureFixture[str], on_error: str
) -> None:
    every_agent(project)
    if on_error == "pass":
        never_blocks(project)
    assert main(["build"]) == 0
    target = project.parent / "target"
    target.mkdir()
    subprocess.run(["git", "init", "-q", str(target)], check=True)
    installed = subprocess.run(
        ["uv", "run", "--frozen", "--project", str(SKILL_TOOLS), "skill-tools"]
        + ["hooks", "install", "--source", "local", "--repo", str(project)]
        + ["--project-dir", str(target), "--agent", "cursor,antigravity,copilot,kilo"]
        + ["protect_generated"],
        capture_output=True,
        text=True,
        cwd=target,
    )
    assert installed.returncode == 0, installed.stdout + installed.stderr
    capsys.readouterr()
    for agent, file in (
        ("cursor", ".cursor/hooks.json"),
        ("antigravity", ".agents/hooks.json"),
        ("copilot", ".github/hooks/agent-tooling.json"),
    ):
        assert main(["snippet", "protect_generated", "--agent", agent]) == 0
        printed = json.loads(capsys.readouterr().out)
        assert json.loads((target / file).read_text(encoding="utf-8")) == printed
    for name in ("protect_generated.py", "protect_generated.ts"):
        assert (target / ".kilo/plugin" / name).is_file()


def test_outside_a_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["build"]) == 1
    assert "agent-hook-kit init" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform == "win32", reason="runs the registered command in a POSIX shell")
@pytest.mark.skipif(
    not SKILL_TOOLS.is_dir() or shutil.which("uv") is None, reason="needs the umbrella and uv"
)
@pytest.mark.parametrize("on_error", ["deny", "pass"])
def test_init_build_install_run(
    project: Path, capsys: pytest.CaptureFixture[str], on_error: str
) -> None:
    if on_error == "pass":
        never_blocks(project)
    assert main(["build"]) == 0
    target = project.parent / "target"
    target.mkdir()
    subprocess.run(["git", "init", "-q", str(target)], check=True)
    skill_tools = ["uv", "run", "--frozen", "--project", str(SKILL_TOOLS), "skill-tools"]
    installed = subprocess.run(
        [*skill_tools, "hooks", "install", "--source", "local", "--repo", str(project)]
        + ["--project-dir", str(target), "--agent", "claude,codex", "protect_generated"],
        capture_output=True,
        text=True,
        cwd=target,
    )
    assert installed.returncode == 0, installed.stdout + installed.stderr
    capsys.readouterr()
    clean = {k: v for k, v in os.environ.items() if k not in ("COPILOT_CLI", "PYTHONPATH")}
    for agent, file in (("claude", ".claude/settings.json"), ("codex", ".codex/hooks.json")):
        registered = json.loads((target / file).read_text(encoding="utf-8"))["hooks"]
        # What snippet prints is what the installer registers.
        assert main(["snippet", "protect_generated", "--agent", agent]) == 0
        assert registered == json.loads(capsys.readouterr().out)["hooks"]
        entry = registered["PreToolUse"][0]["hooks"][0]
        words = " ".join([entry["command"], *(f'"{item}"' for item in entry.get("args", []))])
        tool = (
            {"tool_name": "Write", "tool_input": {"file_path": "generated/a.py", "content": ""}}
            if agent == "claude"
            else {
                "tool_name": "apply_patch",
                "tool_input": {
                    "command": "*** Begin Patch\n*** Add File: generated/a.py\n+x\n*** End Patch\n"
                },
            }
        )
        payload = json.dumps({"hook_event_name": "PreToolUse", "cwd": str(target), **tool})

        def start(words: str = words, payload: str = payload) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                words,
                shell=True,
                input=payload,
                capture_output=True,
                text=True,
                cwd=target,
                env={**clean, "CLAUDE_PROJECT_DIR": str(target)},
            )

        result = start()
        assert "is generated" in result.stdout, result.stderr
        # Without its file, only a hook that exists to block may end with 2, a denial.
        (target / f".{agent}/hooks/protect_generated.py").unlink()
        assert start().returncode == (1 if on_error == "pass" else 2)
