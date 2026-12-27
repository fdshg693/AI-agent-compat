"""Hooks written with the kit: registrations, refused responses, and the built file."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from agent_hook_kit.build import BuildError, build
from agent_hook_kit.build.hook_specs import load_hook_specs
from agent_hook_kit.build.kit_hooks import load_agent, load_hook
from agent_hook_kit.build.project import KIT_ROOT
from agent_hook_kit.testing import HookResult, HookTester
from agent_hook_kit.testing.samples import samples_for
from helpers import kit_project, place, write
from test_process import oldest_python, payload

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

# Functions for hooks that need several of them.
NAMES = "AddContext, AfterTool, BeforeTool, Deny, SessionStart"
GUARD = handler('before_tool(tools=("shell",))', "BeforeTool", "Deny | None", "guard")
AFTER = handler("after_tool()", "AfterTool", "None")
EXPLAIN = handler("before_tool()", "BeforeTool", "AddContext | None", "explain")
START = handler("session_start()", "SessionStart", "None", "start")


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


def test_search_tools_can_be_left_out(tmp_path: Path) -> None:
    look = handler(
        'before_tool(tools=("read",), searches=False)', "BeforeTool", "Deny | None", "look"
    )
    agents = "{claude: {}, copilot: {}, cursor: {}}"
    assert registered(tmp_path / "a", body(NAMES, look), agents) == {
        "claude": [{"event": "PreToolUse", "matcher": "^(Read)$"}],
        "copilot": [{"event": "preToolUse", "matcher": "^(view)$"}],
        "cursor": [{"event": "preToolUse", "matcher": "^(Read)$"}],
    }
    # Another function still wants them.
    every = handler('before_tool(tools=("read",))', "BeforeTool", "None", "every")
    assert registered(tmp_path / "b", body(NAMES, look + every), "{claude: {}}") == {
        "claude": [{"event": "PreToolUse", "matcher": "^(Read|Glob|Grep)$"}]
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


def test_hook_yaml_adds_values_to_the_derived_registrations(tmp_path: Path) -> None:
    text = body(NAMES, GUARD + AFTER + START)
    agents = (
        "{codex: {registration_defaults: {timeout: 10, statusMessage: Checking},"
        " registration_overrides: {PreToolUse: {additionalContextLimit: 9, timeout: 5},"
        " SessionStart: {matcher: startup}}}, claude: {registration_defaults: {timeout: 7}}}"
    )
    both = {"timeout": 10, "statusMessage": "Checking"}
    assert registered(tmp_path, text, agents) == {
        "claude": [
            {"event": "PreToolUse", "matcher": "^(Bash|PowerShell)$", "timeout": 7},
            {"event": "PostToolUse", "timeout": 7},
            {"event": "PostToolUseFailure", "timeout": 7},
            {"event": "SessionStart", "timeout": 7},
        ],
        "codex": [
            {
                "event": "PreToolUse",
                "matcher": "^(Bash)$",
                **both,
                "timeout": 5,
                "additionalContextLimit": 9,
            },
            {"event": "PostToolUse", **both},
            {"event": "SessionStart", "matcher": "startup", **both},
        ],
    }


def test_an_override_replaces_the_derived_matcher(tmp_path: Path) -> None:
    agents = "{claude: {registration_overrides: {PreToolUse: {matcher: Bash}}}}"
    assert registered(tmp_path, DENY, agents) == {
        "claude": [{"event": "PreToolUse", "matcher": "Bash"}]
    }


def test_values_reach_the_event_that_delivers_the_context(tmp_path: Path) -> None:
    agents = "{antigravity: {registration_overrides: {PreInvocation: {timeout: 5}}}}"
    assert registered(tmp_path, body(NAMES, EXPLAIN), agents) == {
        "antigravity": [{"event": "PreToolUse"}, {"event": "PreInvocation", "timeout": 5}]
    }


@pytest.mark.parametrize(
    ("event", "agent"),
    # A typo, an event of another function, and the name before the tool on an agent that
    # calls the function after it.
    [("PreTooluse", "claude"), ("Stop", "claude"), ("preToolUse", "cursor")],
)
def test_an_override_for_an_event_that_is_not_derived(
    tmp_path: Path, event: str, agent: str
) -> None:
    agents = f"{{{agent}: {{registration_overrides: {{{event}: {{timeout: 5}}}}}}}}"
    with pytest.raises(BuildError, match=f"registration_overrides has {event} on {agent}"):
        build(kit_project(tmp_path, body(NAMES, EXPLAIN), agents))


def test_handler_an_agent_never_calls_is_reported(tmp_path: Path) -> None:
    text = body(
        "BeforeTool, SessionStart",
        handler('before_tool(tools=("read",))', "BeforeTool", "None", "look")
        + handler("session_start()", "SessionStart", "None", "start"),
    )
    result = build(kit_project(tmp_path, text))
    assert result.warnings == ["demo: codex never calls look: it has no read tool"]


@pytest.mark.parametrize(
    ("text", "agent", "events", "missing"),
    [
        (GUARD + START, "claude", ["PreToolUse"], "start: * SessionStart"),
        # The other event of AfterTool may be left out on purpose.
        (AFTER, "claude", ["PostToolUseFailure"], None),
        (AFTER + START, "claude", ["SessionStart"], "f: * PostToolUse or PostToolUseFailure"),
        # Cursor calls it after the tool, so that is the event to register.
        (GUARD + EXPLAIN, "cursor", ["preToolUse"], "explain: * postToolUse"),
        (GUARD + EXPLAIN, "cursor", ["preToolUse", "postToolUse"], None),
        # PreInvocation only delivers the context; PreToolUse calls the function.
        (EXPLAIN, "antigravity", ["PreInvocation"], "explain: * PreToolUse"),
        (EXPLAIN, "antigravity", ["PreToolUse", "PreInvocation"], None),
    ],
)
def test_function_missing_from_the_registrations_is_reported(
    tmp_path: Path, text: str, agent: str, events: list[str], missing: str | None
) -> None:
    listed = ", ".join(f"{{event: {event}}}" for event in events)
    result = build(
        kit_project(tmp_path, body(NAMES, text), f"{{{agent}: {{registrations: [{listed}]}}}}")
    )
    expected = missing and missing.replace("*", "the registrations in hook.yaml do not have")
    assert result.warnings == ([f"demo: {agent} never calls {expected}"] if expected else [])


READ = handler('before_tool(tools=("read",))', "BeforeTool", "Deny | None")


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
        (
            body("Ask, BeforeTool", handler("before_tool()", "BeforeTool", "Ask | None")),
            "{cursor: {}}",
            "cannot return Ask for BeforeTool on cursor: .*without asking",
        ),
        (
            body(
                "AddContext, BeforeTool, Deny",
                handler("before_tool()", "BeforeTool", "Deny | AddContext | None"),
            ),
            "{copilot: {}}",
            "demo: f cannot both stop a tool and add context on copilot.*Split it",
        ),
        (
            body(
                "AddContext, BeforeTool",
                handler("before_tool()", "BeforeTool", "AddContext | None"),
                ', on_error="deny"',
            ),
            "{cursor: {}}",
            'on_error="deny" does nothing on cursor',
        ),
        (
            body(
                "AddContext, BeforeTool",
                handler("before_tool()", "BeforeTool", "AddContext | None"),
            ),
            "{antigravity: {registrations: [{event: PreToolUse}]}}",
            "must also register PreInvocation on antigravity",
        ),
        (
            body(
                "NativeEvent, NativeOutput",
                handler('native("kilo", "permission.asked")', "NativeEvent", "NativeOutput"),
            ),
            "{kilo: {}}",
            "cannot return NativeOutput for NativeEvent on kilo",
        ),
        (
            body("SessionEnd", handler("session_end()", "SessionEnd", "None")),
            "{kilo: {}}",
            "kilo would never call this hook",
        ),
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
    python = oldest_python() if old else sys.executable
    if python is None:
        pytest.skip("the oldest supported Python is not on this machine")
    script = place(build(kit_project(tmp_path, DENY)), f"{agent}/demo.py", tmp_path)
    denied = run(script, payload("rm"), python)
    assert denied is not None and "no rm" in json.dumps(denied)
    assert run(script, payload("ls"), python) is None
    assert "failed" in json.dumps(run(script, b"{", python))


ALL = "{claude: {}, codex: {}, cursor: {}, antigravity: {}, copilot: {}, kilo: {}}"
AGENTS = ["claude", "codex", "cursor", "antigravity", "copilot", "kilo"]
# One hook that stops some calls and explains others.
BOTH = body(
    "AddContext, BeforeTool, Deny",
    '\n@hook.before_tool(tools=("shell",))\n'
    "def protect(event: BeforeTool) -> Deny | None:\n"
    '    return Deny(f"no {event.command}") if event.command == "rm" else None\n'
    '\n@hook.before_tool(tools=("shell",))\n'
    "def explain(event: BeforeTool) -> AddContext | None:\n"
    '    return AddContext(f"about {event.command}")\n',
    ', on_error="deny"',
)


def test_registrations_on_every_agent(tmp_path: Path) -> None:
    registrations = registered(tmp_path, BOTH, ALL)
    assert registrations == {
        "claude": [{"event": "PreToolUse", "matcher": "^(Bash|PowerShell)$"}],
        "codex": [{"event": "PreToolUse", "matcher": "^(Bash)$"}],
        "cursor": [
            {"event": "preToolUse", "matcher": "^(Shell)$"},
            {"event": "postToolUse", "matcher": "^(Shell)$"},
        ],
        "antigravity": [
            {"event": "PreToolUse", "matcher": "^(run_command)$"},
            {"event": "PreInvocation"},
        ],
        "copilot": [
            {"event": "preToolUse", "matcher": "^(bash|powershell)$"},
            {"event": "postToolUse", "matcher": "^(bash|powershell)$"},
        ],
        # The plugin holds them.
        "kilo": [],
    }


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("old", [False, True])
def test_one_hook_on_every_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, agent: str, old: bool
) -> None:
    python = oldest_python() if old else sys.executable
    if python is None:
        pytest.skip("the oldest supported Python is not on this machine")
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    project = kit_project(tmp_path, BOTH, ALL)
    script = place(build(project), f"{agent}/demo.py", tmp_path)
    tester = HookTester(
        load_hook(project, load_hook_specs(project)["demo"]), load_agent(agent), cwd=tmp_path
    )
    samples = tester.samples

    def answers(command: str) -> list[HookResult]:
        """What the installed file prints for each payload of one call."""
        return [
            samples.interpret(run(script, json.dumps(step.payload).encode(), python), False)
            for step in tester.before_steps(samples.shell(command))
        ]

    assert answers("rm")[0].deny_reason == "no rm"
    explained = answers("ls")
    assert [a.context for a in explained if a.context] == ["about ls"]
    assert all(a.deny_reason is None for a in explained)
    # Unreadable input: the hook asked for a denial.
    assert samples.interpret(run(script, b"{", python), False).deny_reason


@pytest.mark.parametrize("agent", ["cursor", "antigravity", "copilot", "kilo"])
def test_old_python_on_the_other_agents(tmp_path: Path, agent: str) -> None:
    project = kit_project(tmp_path, BOTH, ALL)
    script = too_old(place(build(project), f"{agent}/demo.py", tmp_path))
    samples = samples_for(load_agent(agent))
    call = samples.shell("ls")
    before = json.dumps(samples.before(call)).encode()
    after = json.dumps(samples.after(call, "x", False)).encode()
    assert samples.interpret(run(script, before), False).deny_reason
    assert samples.interpret(run(script, b"{"), False).deny_reason
    assert samples.interpret(run(script, after), False).no_opinion


def test_old_python_still_answers_antigravity(tmp_path: Path) -> None:
    text = DENY.replace(', on_error="deny"', "")
    result = build(kit_project(tmp_path, text, "{antigravity: {}}"))
    script = too_old(place(result, "antigravity/demo.py", tmp_path))
    assert run(script, b'{"hookEventName": "PreToolUse"}') == {"decision": "allow"}
    assert run(script, b"{") == {"decision": "allow"}


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("denies", [True, False])
def test_crash_while_loading_follows_on_error(tmp_path: Path, agent: str, denies: bool) -> None:
    """The kind of failure that only shows on the user's machine."""
    text = DENY if denies else DENY.replace(', on_error="deny"', "")
    text += "\nimport os\nif os.environ.get('CRASH'):\n    raise RuntimeError('boom')\n"
    script = place(build(kit_project(tmp_path, text, ALL)), f"{agent}/demo.py", tmp_path)
    samples = samples_for(load_agent(agent))
    call = {**samples.base("s", str(tmp_path)), **samples.before(samples.shell("ls"))}
    variables = ("CURSOR_VERSION", "CLAUDECODE", "COPILOT_CLI", "GROK_HOOK_EVENT")
    clean = {k: v for k, v in os.environ.items() if k not in variables}
    done = subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps(call).encode(),
        capture_output=True,
        env={**clean, "CRASH": "1"},
    )
    assert (done.returncode, b"boom" in done.stderr) == (0, True)
    answer = samples.interpret(json.loads(done.stdout or b"null"), False)
    assert (answer.deny_reason is not None) == denies


def test_function_that_only_watches_stays_out_of_copilots_pre_tool_use(tmp_path: Path) -> None:
    text = body("BeforeTool", handler("before_tool()", "BeforeTool", "None"))
    assert registered(tmp_path, text, "{copilot: {}}") == {"copilot": [{"event": "postToolUse"}]}


@pytest.mark.parametrize(
    ("env", "runs"),
    [
        ({}, True),
        ({"CURSOR_VERSION": "1"}, False),
        ({"CURSOR_VERSION": "1", "CLAUDECODE": "1"}, True),
        ({"COPILOT_CLI": "1"}, False),
        ({"GROK_HOOK_EVENT": "pre_tool_use"}, False),
        # ``grok`` started from a shell of Claude Code inherits ``CLAUDECODE``.
        ({"GROK_HOOK_EVENT": "pre_tool_use", "CLAUDECODE": "1"}, False),
        ({"GROK_HOOK_EVENT": ""}, True),
        # Claude Code started from a shell of ``grok``.
        ({"GROK_AGENT": "1"}, True),
    ],
)
def test_claude_file_is_quiet_under_other_agents(
    tmp_path: Path, env: dict[str, str], runs: bool
) -> None:
    script = place(build(kit_project(tmp_path, DENY)), "claude/demo.py", tmp_path)
    variables = ("CURSOR_VERSION", "CLAUDECODE", "COPILOT_CLI", "GROK_HOOK_EVENT")
    clean = {k: v for k, v in os.environ.items() if k not in variables}
    result = subprocess.run(
        [sys.executable, str(script)], input=payload("rm"), capture_output=True, env=clean | env
    )
    assert result.returncode == 0
    assert (b"no rm" in result.stdout) == runs
    assert runs or not result.stdout


def test_kilo_plugin_lines_in_the_sourcemap(tmp_path: Path) -> None:
    project = kit_project(tmp_path, BOTH, "{kilo: {}}", config='kit_source = "kitsrc"\n')
    files = build(project).files
    lines = files["kilo/demo.ts"].decode().splitlines()
    template = (KIT_ROOT / "kilo/bridge.ts").read_text(encoding="utf-8").splitlines()
    (record,) = [
        r for r in json.loads(files["sourcemap.json"])["files"] if r["path"] == "kilo/demo.ts"
    ]
    assert record["segments"][-1]["end"] == len(lines)
    copied = [s for s in record["segments"] if "sourceStart" in s]
    assert {s["source"] for s in copied} == {"kitsrc/kilo/bridge.ts"}
    for s in copied:
        assert lines[s["start"] - 1 : s["end"]] == template[s["sourceStart"] - 1 : s["sourceEnd"]]


def test_only_the_used_agent_is_in_the_file(tmp_path: Path) -> None:
    files = build(kit_project(tmp_path, DENY)).files
    assert b"_ahk_codex" not in files["claude/demo.py"]
    assert b"_ahk_claude" not in files["codex/demo.py"]


def too_old(script: Path) -> Path:
    """Pretend that the running Python is older than the hook allows."""
    text = script.read_text(encoding="utf-8")
    assert text.count("version_info < (3, 11)") == 1
    # What an old Python would trip over must come after the guard.
    text = text.replace("version_info < (3, 11)", "version_info < (3, 99)")
    script.write_text(text.replace("\nimport json\n", "\nimport not_there\n"), encoding="utf-8")
    return script


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_old_python_denies_only_what_the_hook_guards(tmp_path: Path, agent: str) -> None:
    text = DENY.replace("Hook, ", "Hook, Stop, ") + handler("stop()", "Stop", "None", "g")
    script = too_old(place(build(kit_project(tmp_path, text)), f"{agent}/demo.py", tmp_path))
    for stdin in (payload("ls"), b"{"):
        assert "cannot start" in json.dumps(run(script, stdin))
    assert run(script, b'{"hook_event_name": "Stop"}') is None


def test_old_python_lets_everything_through_by_default(tmp_path: Path) -> None:
    text = DENY.replace(', on_error="deny"', "")
    script = too_old(place(build(kit_project(tmp_path, text)), "codex/demo.py", tmp_path))
    result = subprocess.run([sys.executable, str(script)], input=payload("rm"), capture_output=True)
    assert (result.returncode, result.stdout) == (0, b"")
    assert result.stderr.decode().splitlines() == [
        "[demo] needs Python 3.11 or newer; the hook did nothing"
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


def test_functions_for_other_agents_are_neither_registered_nor_checked(tmp_path: Path) -> None:
    text = body(
        "AddContext, Ask, BeforeTool, SessionEnd, Stop",
        # Codex cannot ask, and Kilo has no SessionEnd.
        handler(
            'before_tool(agents=("claude",))', "BeforeTool", "tuple[Ask | AddContext, ...]", "a"
        )
        + handler('session_end(agents=("claude",))', "SessionEnd", "None", "b")
        + handler('stop(agents=("codex", "kilo"))', "Stop", "None", "c"),
    )
    result = build(kit_project(tmp_path, text, "{claude: {}, codex: {}, kilo: {}}"))
    found = {agent: record["registrations"] for (_, agent), record in result.records.items()}
    assert found == {
        "claude": [{"event": "PreToolUse"}, {"event": "SessionEnd"}],
        "codex": [{"event": "Stop"}],
        "kilo": [],
    }
    assert result.warnings == []


def test_a_hook_without_a_function_for_the_agent_is_an_error(tmp_path: Path) -> None:
    text = body("Stop", handler('stop(agents=("codex",))', "Stop", "None"))
    with pytest.raises(BuildError, match="claude would never call"):
        build(kit_project(tmp_path, text))


def test_a_response_inside_a_tuple_is_checked(tmp_path: Path) -> None:
    text = body(
        "AddContext, Ask, BeforeTool",
        handler("before_tool()", "BeforeTool", "tuple[AddContext, Ask] | None"),
    )
    with pytest.raises(BuildError, match="cannot return Ask"):
        build(kit_project(tmp_path, text, "{codex: {}}"))


LIBRARY = body(
    "PromptSubmit",
    "import yaml\n\n\n@hook.prompt_submit()\ndef f(event: PromptSubmit) -> None:\n"
    '    print("parsed", yaml.safe_load(event.prompt))\n',
)
UV_SCRIPT = '{claude: {runner: uv-script, dependencies: ["PyYAML>=6"]}}'


def test_declared_dependencies(tmp_path: Path) -> None:
    result = build(kit_project(tmp_path, LIBRARY, UV_SCRIPT))
    record = result.records["demo", "claude"]
    assert (record["runner"], record["dependencies"]) == ("uv-script", ["PyYAML>=6"])
    script = place(result, "claude/demo.py", tmp_path)
    assert script.read_text(encoding="utf-8").startswith(
        '#!/usr/bin/env python3\n# /// script\n# requires-python = ">=3.11"\n'
        '# dependencies = ["PyYAML>=6"]\n# ///\n"""demo hook"""\n'
    )
    event = {"hook_event_name": "UserPromptSubmit", "prompt": "[1, 2]", "cwd": str(tmp_path)}
    done = subprocess.run(
        [sys.executable, "-I", str(script)], input=json.dumps(event).encode(), capture_output=True
    )
    assert (done.returncode, done.stdout) == (0, b""), done.stderr
    assert done.stderr.split() == [b"parsed", b"[1,", b"2]"]


def test_project_imports(tmp_path: Path) -> None:
    text = LIBRARY.replace(
        "    print", "    from project_library import call\n    call()\n    print"
    )
    agents = "{claude: {runner: uv-project, project_imports: [yaml, project_library]}}"
    project = kit_project(tmp_path, text, agents)
    path = tmp_path / "kit_hooks/hooks/demo/hook.yaml"
    write(path, path.read_text(encoding="utf-8") + "distributable: false\n")
    result = build(project)
    assert result.records["demo", "claude"]["runner"] == "uv-project"
    assert b"# /// script" not in result.files["claude/demo.py"]


@pytest.mark.parametrize(
    ("agents", "message"),
    [
        ("{claude: {}}", "import yaml is outside kit_hooks/ and not declared"),
        ("{claude: {runner: uv-script}}", "uv-script and dependencies go together"),
        ("{claude: {dependencies: [pyyaml]}}", "uv-script and dependencies go together"),
        ("{claude: {runner: uv-script, dependencies: [requests]}}", "import yaml is outside"),
        ("{kilo: {runner: uv-script, dependencies: [pyyaml]}}", "plain python"),
    ],
)
def test_undeclared_dependencies(tmp_path: Path, agents: str, message: str) -> None:
    with pytest.raises(BuildError, match=message):
        build(kit_project(tmp_path, LIBRARY, agents))


def test_a_block_in_the_body_is_refused(tmp_path: Path) -> None:
    text = '# /// script\n# dependencies = ["pyyaml"]\n# ///\n' + LIBRARY
    with pytest.raises(BuildError, match="list the dependencies in hook.yaml"):
        build(kit_project(tmp_path, text, UV_SCRIPT))
