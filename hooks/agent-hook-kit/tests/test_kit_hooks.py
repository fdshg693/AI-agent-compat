"""Hooks written with the kit: registrations, refused responses, and the built file."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from agent_hook_kit.build import BuildError, build
from agent_hook_kit.build.project import KIT_ROOT
from helpers import kit_project, place, write
from test_process import payload, python39

HEAD = """\
from __future__ import annotations

from agent_hook_kit import *NAMES*

hook = Hook("demo"*OPTIONS*)

"""


def body(names: str, functions: str, options: str = "") -> str:
    return HEAD.replace("*NAMES*", f"Hook, {names}").replace("*OPTIONS*", options) + functions


def handler(decorator: str, event: str, returns: str, name: str = "f") -> str:
    return f"\n@hook.{decorator}\ndef {name}(event: {event}) -> {returns}:\n    return None\n"


DENY = body(
    "BeforeTool, Deny",
    '\n@hook.before_tool(tools=("shell",))\n'
    "def protect(event: BeforeTool) -> Deny | None:\n"
    '    return Deny(f"no {event.command}") if event.command != "ls" else None\n',
    ', on_error="deny"',
)


def registered(root: Path, text: str, agents: str = "{claude: {}, codex: {}}") -> dict[str, object]:
    result = build(kit_project(root, text, agents))
    return {agent: record["registrations"] for (_, agent), record in result.records.items()}


def test_registrations_follow_from_the_handlers(tmp_path: Path) -> None:
    text = body(
        "AddContext, AfterTool, BeforeTool, Deny, NativeEvent, SessionStart",
        handler('before_tool(tools=("write",))', "BeforeTool", "Deny | None", "a")
        + handler('before_tool(tools=("write", "shell"))', "BeforeTool", "Deny | None", "b")
        + handler("after_tool()", "AfterTool", "AddContext | None", "c")
        + handler("session_start()", "SessionStart", "AddContext | None", "d")
        + handler('native("claude", "Notification")', "NativeEvent", "None", "e"),
    )
    assert registered(tmp_path, text) == {
        "claude": [
            {"event": "PreToolUse", "matcher": "^(Write|Edit|NotebookEdit|Bash|PowerShell)$"},
            {"event": "PostToolUse"},
            {"event": "PostToolUseFailure"},
            {"event": "SessionStart"},
            {"event": "Notification"},
        ],
        "codex": [
            {"event": "PreToolUse", "matcher": "^(apply_patch|Bash)$"},
            {"event": "PostToolUse"},
            {"event": "SessionStart"},
        ],
    }


@pytest.mark.parametrize("second", ["before_tool()", 'before_tool(tools=("other",))'])
def test_one_handler_for_every_tool_removes_the_matcher(tmp_path: Path, second: str) -> None:
    text = body(
        "BeforeTool",
        handler(second, "BeforeTool", "None", "a")
        + handler('before_tool(tools=("write",))', "BeforeTool", "None", "b"),
    )
    assert registered(tmp_path, text, "{claude: {}}") == {"claude": [{"event": "PreToolUse"}]}


def test_hook_yaml_overrides_the_registrations(tmp_path: Path) -> None:
    agents = "{claude: {registrations: [{event: PreToolUse, matcher: Bash, timeout: 5}]}}"
    assert registered(tmp_path, DENY, agents) == {
        "claude": [{"event": "PreToolUse", "matcher": "Bash", "timeout": 5}]
    }
    with pytest.raises(BuildError, match="registers Stop on claude, but no function handles it"):
        registered(tmp_path / "b", DENY, "{claude: {registrations: [{event: Stop}]}}")


def test_handler_an_agent_never_calls_is_reported(tmp_path: Path) -> None:
    text = body(
        "BeforeTool, SessionStart",
        handler('before_tool(tools=("read",))', "BeforeTool", "None", "look")
        + handler("session_start()", "SessionStart", "None", "start"),
    )
    result = build(kit_project(tmp_path, text))
    assert result.warnings == ["demo: codex never calls look: it has no read tool"]


READ = handler('before_tool(tools=("read",))', "BeforeTool", "Deny | None")
START = handler("session_start()", "SessionStart", "None", "start")


@pytest.mark.parametrize(
    ("text", "agents", "message"),
    [
        (
            body("Ask, BeforeTool", handler("before_tool()", "BeforeTool", "Ask | None")),
            "{codex: {}}",
            "f cannot return Ask for BeforeTool on codex: .*Return Deny",
        ),
        (
            body(
                "BeforeTool, BeforeToolResponse",
                handler("before_tool()", "BeforeTool", "BeforeToolResponse | None"),
            ),
            "{codex: {}}",
            "cannot return Ask",
        ),
        (
            body("Deny, Stop", handler("stop()", "Stop", "Deny | None")),
            "{claude: {}}",
            "cannot return Deny for Stop",
        ),
        (
            body("Stop", "\n@hook.stop()\ndef f(event: Stop):\n    return None\n"),
            "{claude: {}}",
            "annotate what it returns",
        ),
        (
            body("Stop", handler("stop()", "Stop", "Missing")),
            "{claude: {}}",
            "cannot read its annotations",
        ),
        (body("BeforeTool, Deny", READ), "{codex: {}}", "codex would never call this hook"),
        (
            body("BeforeTool, Deny, SessionStart", READ + START, ', on_error="deny"'),
            "{codex: {}}",
            'on_error="deny" does nothing on codex',
        ),
        (
            body("SessionStart", START, ', on_error="deny"'),
            "{claude: {}}",
            'on_error="deny" does nothing on claude',
        ),
        (body("Stop", ""), "{claude: {}}", "no handlers"),
        (DENY, "{cursor: {}}", "cannot build for cursor"),
        (DENY.replace('Hook("demo"', 'Hook("other"'), "{claude: {}}", "id is 'other'"),
        (
            DENY.replace("hook = ", "thing = ").replace("@hook", "@thing"),
            "{claude: {}}",
            "must def",
        ),
        ("raise RuntimeError('boom')\n", "{claude: {}}", "cannot import .*boom"),
    ],
)
def test_hooks_that_cannot_work(tmp_path: Path, text: str, agents: str, message: str) -> None:
    with pytest.raises(BuildError, match=message):
        build(kit_project(tmp_path, text, agents))


def run(script: Path, stdin: bytes, python: str = sys.executable) -> dict[str, object] | None:
    # -I: neither the kit nor the project can be imported.
    result = subprocess.run([python, "-I", str(script)], input=stdin, capture_output=True)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout) if result.stdout else None


@pytest.mark.parametrize("agent", ["claude", "codex"])
@pytest.mark.parametrize("old", [False, True])
def test_built_hook_runs_alone(tmp_path: Path, agent: str, old: bool) -> None:
    python = python39() if old else sys.executable
    if python is None:
        pytest.skip("no Python 3.9 on this machine")
    script = place(build(kit_project(tmp_path, DENY)), f"{agent}/demo.py", tmp_path)
    denied = run(script, payload("rm"), python)
    assert denied is not None and "no rm" in json.dumps(denied)
    assert run(script, payload("ls"), python) is None
    assert "failed" in json.dumps(run(script, b"{", python))


def test_only_the_used_agent_is_in_the_file(tmp_path: Path) -> None:
    files = build(kit_project(tmp_path, DENY)).files
    assert b"_ahk_codex" not in files["claude/demo.py"]
    assert b"_ahk_claude" not in files["codex/demo.py"]


def too_old(script: Path) -> Path:
    """Pretend that the running Python is older than the hook allows."""
    text = script.read_text(encoding="utf-8")
    assert text.count("version_info < (3, 9)") == 1
    # What an old Python would trip over must come after the guard.
    text = text.replace("version_info < (3, 9)", "version_info < (3, 99)")
    script.write_text(text.replace("\nimport json\n", "\nimport not_there\n"), encoding="utf-8")
    return script


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_old_python_denies_only_what_the_hook_guards(tmp_path: Path, agent: str) -> None:
    text = DENY.replace("Hook, ", "Hook, Stop, ") + handler("stop()", "Stop", "None", "g")
    script = too_old(place(build(kit_project(tmp_path, text)), f"{agent}/demo.py", tmp_path))
    for stdin in (payload("ls"), b"{"):
        assert "cannot run on this Python" in json.dumps(run(script, stdin))
    assert run(script, b'{"hook_event_name": "Stop"}') is None


def test_old_python_lets_everything_through_by_default(tmp_path: Path) -> None:
    text = DENY.replace(', on_error="deny"', "")
    script = too_old(place(build(kit_project(tmp_path, text)), "codex/demo.py", tmp_path))
    result = subprocess.run([sys.executable, str(script)], input=payload("rm"), capture_output=True)
    assert (result.returncode, result.stdout) == (0, b"")
    assert result.stderr.decode().splitlines() == [
        "[demo] needs Python 3.9 or newer; the hook did nothing"
    ]


def kit_segments(files: dict[str, bytes]) -> list[dict[str, object]]:
    (record,) = [
        r for r in json.loads(files["sourcemap.json"])["files"] if r["path"] == "codex/demo.py"
    ]
    return [s for s in record["segments"] if s["kind"] == "kit" or "kitsrc" in s["source"]]


def test_sourcemap_of_kit_lines(tmp_path: Path) -> None:
    outside = kit_segments(build(kit_project(tmp_path / "a", DENY)).files)
    assert outside and all(
        s["source"] == "agent-hook-kit.toml" and "sourceStart" not in s for s in outside
    )
    project = kit_project(tmp_path / "b", DENY, config='kit_source = "kitsrc"\n')
    inside = kit_segments(build(project).files)
    assert inside and all("sourceStart" in s for s in inside)


def test_check_notices_a_changed_kit(tmp_path: Path) -> None:
    kit = tmp_path / "kit/agent_hook_kit"
    shutil.copytree(KIT_ROOT, kit, ignore=shutil.ignore_patterns("__pycache__"))
    kit_project(tmp_path / "p", DENY)

    def cli(*arguments: str) -> subprocess.CompletedProcess[str]:
        # The copy must win over the installed kit, which -c with sys.path makes sure of.
        code = (
            f"import sys; sys.path.insert(0, {str(kit.parent)!r}); "
            "from agent_hook_kit.cli import main; sys.exit(main(sys.argv[1:]))"
        )
        return subprocess.run(
            [sys.executable, "-c", code, *arguments, "--project", str(tmp_path / "p")],
            capture_output=True,
            text=True,
        )

    assert cli("build").returncode == 0
    assert cli("build", "--check").returncode == 0
    runtime = kit / "runtime.py"
    write(runtime, runtime.read_text(encoding="utf-8").replace("gave no reason", "said nothing"))
    result = cli("build", "--check")
    assert result.returncode == 1
    assert "differs: codex/demo.py" in result.stderr
