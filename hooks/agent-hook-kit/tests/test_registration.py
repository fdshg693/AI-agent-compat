"""The registrations ``snippet`` prints, and ``check-registrations``."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from agent_hook_kit import registration
from agent_hook_kit.cli import main
from agent_hook_kit.registration import KILO_PLUGINS, REGISTRATION, command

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
    write_hook_yaml(folder, "claude")
    monkeypatch.chdir(folder)
    return folder


def write_hook_yaml(folder: Path, *agents: str, runner: str = "python", extra: str = "") -> None:
    """The template's hook for ``agents`` only: every one makes each build slower."""
    path = folder / "agent_hooks/hooks/protect_generated/hook.yaml"
    text = path.read_text(encoding="utf-8").split("agents:")[0]
    options = f"{{runner: {runner}{', dependencies: [pyyaml]' * (runner == 'uv-script')}{extra}}}"
    if runner == "uv-project":
        text = text.replace("module:", "distributable: false\nmodule:")
    lines = [f"  {agent}: {options if agent != 'kilo' else '{}'}\n" for agent in agents]
    path.write_text(text + "agents:\n" + "".join(lines), encoding="utf-8")


def edit_body(folder: Path, old: str, new: str) -> None:
    path = folder / "agent_hooks/hooks/protect_generated/body.py"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")
    # Each command is a process of its own outside the tests and imports the hook again.
    for name in [name for name in sys.modules if name.split(".")[0] == "agent_hooks"]:
        del sys.modules[name]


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
    write_hook_yaml(project, agent)
    if on_error == "pass":
        edit_body(project, ', on_error="deny"', "")
    assert main(["build"]) == 0
    entry = entry_of(agent, snippet(capsys, agent, "--in-place"))
    root = project.parent
    words = [w.replace("${CLAUDE_PROJECT_DIR}", str(root)) for w in entry.get("args", [])]
    guards = ("COPILOT_CLI", "CURSOR_VERSION", "GROK_HOOK_EVENT")
    clean = {k: v for k, v in os.environ.items() if k not in guards}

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
    write_hook_yaml(project, agent, runner=runner)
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

    write_hook_yaml(project, "kilo")
    assert ".kilo/plugin/" in error("kilo")
    (project / "agent_hooks/hooks/protect_generated/c.yaml").write_text("a: 1\n")
    write_hook_yaml(
        project, "claude", extra=", seed_files: [{source: c.yaml, path: config/c.yaml}]"
    )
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


# --- check-registrations ---


def merge(old: Any, new: Any) -> Any:
    if isinstance(old, dict) and isinstance(new, dict):
        return {**old, **{key: merge(old.get(key), value) for key, value in new.items()}}
    return [*old, *new] if isinstance(old, list) else new


def register(project: Path, agent: str, printed: Any, file: str | None = None) -> Path:
    """Merge what snippet printed into the agent's settings, as its message says."""
    path = project.parent / (file or REGISTRATION[agent][1])
    path.parent.mkdir(parents=True, exist_ok=True)
    old = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    path.write_text(json.dumps(merge(old, printed)), encoding="utf-8")
    return path


def copy(project: Path, agent: str) -> Path:
    """Copy the built hook to the agent's folder; return that folder."""
    folder = project.parent / (KILO_PLUGINS if agent == "kilo" else REGISTRATION[agent][0])
    folder.mkdir(parents=True, exist_ok=True)
    for path in (project / f"agent_hooks/generated/{agent}").glob("protect_generated.*"):
        (folder / path.name).write_bytes(path.read_bytes())
    return folder


def check(capsys: pytest.CaptureFixture[str], *options: str) -> tuple[int, str, str]:
    capsys.readouterr()
    code = main(["check-registrations", *options])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def errors(capsys: pytest.CaptureFixture[str], *options: str) -> str:
    code, _, err = check(capsys, *options)
    assert code == 1
    assert "  fix: " in err
    return err


@pytest.fixture
def claude(project: Path, capsys: pytest.CaptureFixture[str]) -> Path:
    """The settings file of a project whose copied hook is registered for Claude Code."""
    assert main(["build"]) == 0
    copy(project, "claude")
    return register(project, "claude", snippet(capsys, "claude"))


def change(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


@pytest.mark.parametrize("in_place", [False, True])
@pytest.mark.parametrize("on_error", ["deny", "pass"])
@pytest.mark.parametrize("runner", ["python", "uv-script", "uv-project"])
def test_what_snippet_prints_passes(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    in_place: bool,
    on_error: str,
    runner: str,
) -> None:
    write_hook_yaml(project, *COMMAND_AGENTS, "kilo", runner=runner)
    if on_error == "pass":
        edit_body(project, ', on_error="deny"', "")
    assert main(["build"]) == 0
    for agent in COMMAND_AGENTS:
        register(project, agent, snippet(capsys, agent, *(["--in-place"] if in_place else [])))
        if not in_place:
            copy(project, agent)
    copy(project, "kilo")
    code, out, err = check(capsys)
    assert (code, err) == (0, "")
    agents = [*COMMAND_AGENTS, "kilo"]
    assert sorted(out.splitlines()) == sorted(f"{a}: protect_generated" for a in agents)


@pytest.mark.parametrize("runner", ["python", "uv-script"])
def test_commands_written_on_windows_pass(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, runner: str
) -> None:
    """Settings are committed, so CI on another system reads them."""
    agents = ("claude", "cursor", "copilot")
    write_hook_yaml(project, *agents, runner=runner)
    edit_body(project, ', on_error="deny"', "")
    assert main(["build"]) == 0
    with monkeypatch.context() as patch:
        patch.setattr(registration, "sys", SimpleNamespace(platform="win32"))
        for agent in agents:
            register(project, agent, snippet(capsys, agent, "--in-place"))
    assert check(capsys) == (0, "".join(f"{a}: protect_generated\n" for a in agents), "")


def test_nothing_registered(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = check(capsys)
    assert (code, "no hook" in out) == (0, True)
    err = errors(capsys, "--require", "protect_generated")
    assert "protect_generated is not registered for any agent" in err
    assert check(capsys, "--require", "typo")[0] == 1


def test_a_required_hook_of_kilo_is_only_placed(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_hook_yaml(project, "kilo")
    assert main(["build"]) == 0
    folder = copy(project, "kilo")
    assert check(capsys, "--require", "protect_generated")[0] == 0
    (folder / "protect_generated.py").unlink()
    assert ".kilo/plugin/protect_generated.py does not exist" in errors(capsys)


@pytest.mark.parametrize("agent", COMMAND_AGENTS)
def test_a_missing_or_old_copy(
    project: Path, capsys: pytest.CaptureFixture[str], agent: str
) -> None:
    write_hook_yaml(project, agent)
    assert main(["build"]) == 0
    path = copy(project, agent) / "protect_generated.py"
    register(project, agent, snippet(capsys, agent))
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert check(capsys)[0] == 0
    path.write_text("old")
    err = errors(capsys)
    assert "is not what the build makes now" in err
    assert f"fix: agent-hook-kit snippet protect_generated --agent {agent}\n" in err
    path.unlink()
    assert f"{REGISTRATION[agent][0]}/protect_generated.py does not exist" in errors(capsys)


def test_an_old_file_in_place(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_hook_yaml(project, "codex")
    assert main(["build"]) == 0
    register(project, "codex", snippet(capsys, "codex", "--in-place"))
    edit_body(project, "is generated.", "is made.")
    err = errors(capsys)
    assert "fix: agent-hook-kit build\n" in err
    err = errors(capsys, "--project", str(project))
    assert f'fix: agent-hook-kit build --project "{project}"' in err
    assert main(["build"]) == 0
    assert check(capsys)[0] == 0


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("NotebookEdit", "Other", "the build has"),
        ('"type": "command"', '"type": "command", "timeout": 5', '"timeout": 5}, the build has'),
        ("PreToolUse", "PostToolUse", "is not registered for PreToolUse"),
        ("PreToolUse", "PostToolUse", "is not registered here by the build"),
        ('"command": "python3"', '"command": "uv run"', "must be started with python3"),
        ('"bash"', '"other"', "Copilot CLI"),
        ('protect_generated.py"]', 'protect_generated.py", "|| exit 1"]', "lets tools run"),
    ],
)
def test_a_changed_registration(
    claude: Path, capsys: pytest.CaptureFixture[str], old: str, new: str, message: str
) -> None:
    change(claude, old, new)
    assert message in errors(capsys)


@pytest.mark.parametrize("agent", ["claude", "codex", "cursor", "copilot"])
def test_a_command_that_blocks_when_the_file_is_missing(
    project: Path, capsys: pytest.CaptureFixture[str], agent: str
) -> None:
    """A registration from before ``on_error`` had an effect on the command."""
    write_hook_yaml(project, agent)
    assert main(["build"]) == 0
    register(project, agent, snippet(capsys, agent))
    edit_body(project, ', on_error="deny"', "")
    assert main(["build"]) == 0
    copy(project, agent)
    assert "can block the agent when its file is missing" in errors(capsys)


def test_copilot_denies_on_any_exit_code(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_hook_yaml(project, "copilot")
    edit_body(project, ', on_error="deny"', "")
    assert main(["build"]) == 0
    copy(project, "copilot")
    path = register(project, "copilot", snippet(capsys, "copilot"))
    command = "python3 .github/hooks/agent-tooling/protect_generated.py"
    data = json.loads(path.read_text(encoding="utf-8"))
    entry = data["hooks"]["preToolUse"][0]
    for ending, code in (("|| exit 0", 0), ("|| true", 0), ("|| exit 1", 1)):
        entry["command"] = f"{command} {ending}"
        path.write_text(json.dumps(data))
        assert check(capsys)[0] == code


def test_both_claude_files_are_read(
    project: Path, claude: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    local = claude.with_name("settings.local.json")
    claude.rename(local)
    assert check(capsys, "--require", "protect_generated")[0] == 0
    register(project, "claude", json.loads(local.read_text()))
    assert "is registered more than once" in errors(capsys)


def test_every_copilot_file_is_read(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_hook_yaml(project, "copilot")
    assert main(["build"]) == 0
    register(project, "copilot", snippet(capsys, "copilot"), ".github/hooks/mine.json")
    assert ".github/hooks/agent-tooling/protect_generated.py does not exist" in errors(capsys)


@pytest.mark.parametrize(
    "command",
    [
        "python3 .claude/hooks/mine.py",
        'python3 "$CLAUDE_PROJECT_DIR"/.claude/hooks/mine.py',
        'python3 "${CLAUDE_PROJECT_DIR}/.claude/hooks/mine.py" --log .claude/hooks/log.txt',
        "ROOT/.claude/hooks/mine.py",
    ],
)
def test_the_users_own_hook_only_has_to_exist(
    project: Path, claude: Path, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    command = command.replace("ROOT", project.parent.resolve().as_posix().replace("my repo", ""))
    entry = {"type": "command", "command": command}
    register(project, "claude", {"hooks": {"Stop": [{"hooks": [entry]}]}})
    if not command.startswith("python3"):
        # In another repository.
        assert check(capsys)[0] == 0
        return
    err = errors(capsys)
    assert ".claude/settings.json: Stop: .claude/hooks/mine.py does not exist" in err
    assert "remove this registration from .claude/settings.json" in err
    (claude.parent / "hooks/mine.py").write_text("")
    assert check(capsys)[0] == 0


def test_other_hooks_are_not_looked_at(
    project: Path, claude: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    commands = ["say hi", "python3 ~/.claude/hooks/x.py", "python3 $X/.claude/hooks/x.py"]
    commands += ["python3 .claude/hooks/$NAME.py", "python3 scripts/none.py"]
    hooks = [{"type": "command", "command": text} for text in commands]
    register(project, "claude", {"hooks": {"Stop": [{"hooks": [*hooks, {"type": "prompt"}]}]}})
    register(project, "claude", {"env": {"A": "1"}, "permissions": {}})
    assert check(capsys)[0] == 0


def test_a_hook_that_was_renamed(
    project: Path, claude: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    register(project, "claude", snippet(capsys, "claude", "--in-place"))
    assert "is registered more than once" in errors(capsys)
    hooks = project / "agent_hooks/hooks"
    (hooks / "protect_generated").rename(hooks / "guard")
    change(hooks / "guard/hook.yaml", "protect_generated", "guard")
    change(hooks / "guard/body.py", '"protect_generated"', '"guard"')
    # The copy is still there and runs, so it counts as the user's own; the built one goes away.
    err = errors(capsys)
    assert "the build does not make dev tools/agent_hooks/generated/claude/protect" in err
    (claude.parent / "hooks/protect_generated.py").unlink()
    assert ".claude/hooks/protect_generated.py does not exist" in errors(capsys)


def test_a_file_built_for_another_agent(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_hook_yaml(project, "claude", "codex")
    assert main(["build"]) == 0
    printed = json.dumps(snippet(capsys, "claude", "--in-place"))
    register(project, "claude", json.loads(printed.replace("/claude/", "/codex/")))
    err = errors(capsys)
    assert "is built for codex, not for claude" in err
    assert "--agent claude --in-place" in err


def test_seed_files(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["build"]) == 0
    in_place = snippet(capsys, "claude", "--in-place")
    (project / "agent_hooks/hooks/protect_generated/c.yaml").write_text("a: 1\n")
    write_hook_yaml(
        project, "claude", extra=", seed_files: [{source: c.yaml, path: config/c.yaml}]"
    )
    assert main(["build"]) == 0
    path = register(project, "claude", in_place)
    assert "cannot run in place" in errors(capsys)
    path.unlink()
    register(project, "claude", snippet(capsys, "claude"))
    folder = copy(project, "claude")
    assert ".claude/hooks/config/c.yaml does not exist" in errors(capsys)
    (folder / "config").mkdir()
    (folder / "config/c.yaml").write_text("a: mine\n")
    assert check(capsys)[0] == 0


@pytest.mark.parametrize("text", ["{", "// x\n{}"])
def test_broken_settings(claude: Path, capsys: pytest.CaptureFixture[str], text: str) -> None:
    claude.write_text(text)
    assert ".claude/settings.json: cannot be read as JSON" in errors(capsys)


@pytest.mark.parametrize(
    "data", [[], {"hooks": []}, {"hooks": {"Stop": {}}}, {"hooks": {"a": [1]}}]
)
def test_odd_settings_do_not_crash(
    claude: Path, capsys: pytest.CaptureFixture[str], data: Any
) -> None:
    claude.write_text(json.dumps(data))
    assert check(capsys)[0] == 0
