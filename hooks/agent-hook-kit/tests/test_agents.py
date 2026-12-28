"""What is particular to one agent."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_hook_kit import (
    AfterTool,
    Agent,
    Ask,
    BeforeTool,
    Hook,
    NativeEvent,
    NativeOutput,
    Stop,
    ToolEvent,
    ToolKind,
)
from agent_hook_kit.claude import CLAUDE
from agent_hook_kit.codex import CODEX
from agent_hook_kit.kilo import KILO
from agent_hook_kit.testing import HookTester, ToolCall


def record(agent: Agent, cwd: Path) -> tuple[HookTester, list[ToolEvent]]:
    hook = Hook("record")
    events: list[ToolEvent] = []

    @hook.before_tool()
    def before(event: BeforeTool) -> None:
        events.append(event)

    @hook.after_tool()
    def after(event: AfterTool) -> None:
        events.append(event)

    return HookTester(hook, agent, cwd=cwd), events


def test_claude_output_shapes(tmp_path: Path) -> None:
    hook = Hook("ask")

    @hook.before_tool()
    def before(event: BeforeTool) -> Ask:
        return Ask("sure?")

    result = HookTester(hook, CLAUDE, cwd=tmp_path).before(ToolCall("Bash", {"command": "ls"}))
    assert result.ask_reason == "sure?"
    assert result.output == {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": "sure?",
        }
    }


@pytest.mark.parametrize(
    ("name", "key", "kind"),
    [
        ("Read", "file_path", "read"),
        ("Grep", "path", "read"),
        ("Write", "file_path", "write"),
        ("Edit", "file_path", "write"),
        ("NotebookEdit", "notebook_path", "write"),
    ],
)
def test_claude_file_tools(tmp_path: Path, name: str, key: str, kind: str) -> None:
    tester, events = record(CLAUDE, tmp_path)
    tester.before(ToolCall(name, {key: "a/../b.txt"}))
    (event,) = events
    assert event.kind == kind
    assert name in CLAUDE.tool_names[event.kind]
    (path,) = event.paths
    assert (path.path, path.operation, path.certain) == (str(tmp_path / "b.txt"), kind, True)


def test_claude_search_without_a_path_covers_the_working_directory(tmp_path: Path) -> None:
    tester, events = record(CLAUDE, tmp_path)
    tester.before(ToolCall("Grep", {"pattern": "x"}))
    assert [p.path for p in events[0].paths] == [str(tmp_path)]


@pytest.mark.parametrize("tools", [None, ("read",)])
@pytest.mark.parametrize(
    ("agent", "search", "read", "key"),
    [(CLAUDE, "Grep", "Read", "file_path"), (KILO, "glob", "read", "filePath")],
)
def test_search_tools_can_be_left_out(
    tmp_path: Path,
    agent: Agent,
    search: str,
    read: str,
    key: str,
    tools: tuple[ToolKind, ...] | None,
) -> None:
    hook = Hook("no-searches")
    seen: list[tuple[str, str]] = []

    @hook.before_tool(tools=tools, searches=False)
    def before(event: BeforeTool) -> None:
        seen.append(("before", event.tool_name))

    @hook.after_tool(tools=tools, searches=False)
    def after(event: AfterTool) -> None:
        seen.append(("after", event.tool_name))

    @hook.before_tool(tools=("read",))
    def every(event: BeforeTool) -> None:
        seen.append(("every", event.tool_name))

    tester = HookTester(hook, agent, cwd=tmp_path)
    for call in (ToolCall(search, {"pattern": "x"}), ToolCall(read, {key: "a.txt"})):
        tester.before(call)
        tester.after(call, "x")
    assert seen == [("every", search), ("before", read), ("every", read), ("after", read)]


def test_files_leaves_out_folders(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "a.txt").write_text("x")
    tester, events = record(CLAUDE, tmp_path)
    tester.before(ToolCall("Grep", {"pattern": "x"}))
    tester.before(ToolCall("Grep", {"pattern": "x", "path": "a.txt"}))
    tester.before(tester.samples.shell("rg x pkg a.txt"))
    # Not written yet.
    tester.before(tester.samples.write("new.txt", "x"))
    assert [[(Path(p.path).name, p.is_folder) for p in e.paths] for e in events] == [
        [(tmp_path.name, True)],
        [("a.txt", False)],
        [("pkg", True), ("a.txt", False)],
        [("new.txt", False)],
    ]
    names = [[Path(p.path).name for p in e.files] for e in events]
    assert names == [[], ["a.txt"], ["a.txt"], ["new.txt"]]


def test_claude_failure_is_a_separate_event(tmp_path: Path) -> None:
    tester, events = record(CLAUDE, tmp_path)
    call = tester.samples.shell("false")
    tester.after(call, {"stdout": ""})
    tester.after(call, "exit 1", failed=True)
    ok, failed = events
    assert isinstance(ok, AfterTool) and isinstance(failed, AfterTool)
    assert (ok.outcome, ok.result, ok.error) == ("succeeded", {"stdout": ""}, None)
    assert (failed.outcome, failed.result, failed.error) == ("failed", None, "exit 1")


def test_codex_outcome_is_unknown_except_for_mcp(tmp_path: Path) -> None:
    tester, events = record(CODEX, tmp_path)
    tester.after(tester.samples.shell("false"), "exit 1", failed=True)
    tester.after(ToolCall("mcp__a__b", {}), "bad", failed=True)
    tester.after(ToolCall("mcp__a__b", {}), {"content": [], "isError": False})
    assert [e.outcome for e in events if isinstance(e, AfterTool)] == [
        "unknown",
        "failed",
        "succeeded",
    ]


PATCH = """*** Begin Patch
*** Add File: new.py
+*** Delete File: not-a-header.py
*** Update File: old.py
*** Move to: moved.py
@@
 *** Add File: quoted.py
-a
+b
*** Update File: no-marker.py
 *** Delete File: quoted-too.py
-a
*** Delete File: gone.py
  *** Add File: indented.py
+x
*** End Patch
"""


def test_codex_patch_lists_every_file(tmp_path: Path) -> None:
    tester, events = record(CODEX, tmp_path)
    tester.before(ToolCall("apply_patch", {"command": PATCH}))
    (event,) = events
    assert event.kind == "write"
    assert event.command is None
    assert all(path.certain for path in event.paths)
    assert [(Path(p.path).name, p.operation) for p in event.paths] == [
        ("new.py", "write"),
        ("old.py", "delete"),
        ("moved.py", "write"),
        ("no-marker.py", "write"),
        ("gone.py", "delete"),
        ("indented.py", "write"),
    ]


def test_codex_patch_without_a_path_cannot_be_judged(tmp_path: Path) -> None:
    hook = Hook("strict", on_error="deny")

    @hook.before_tool(tools=("write",))
    def before(event: BeforeTool) -> None:
        return None

    tester = HookTester(hook, CODEX, cwd=tmp_path)
    assert tester.before(ToolCall("apply_patch", {"command": "new format"})).deny_reason


def test_codex_ask_is_refused_not_sent(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for mode in ("pass", "deny"):
        hook = Hook("ask", on_error=mode)  # type: ignore[arg-type]

        @hook.before_tool()
        def before(event: BeforeTool) -> Ask:
            return Ask("sure?")

        tester = HookTester(hook, CODEX, cwd=tmp_path)
        result = tester.before(tester.samples.shell("ls"))
        assert result.ask_reason is None
        assert (result.deny_reason is not None) == (mode == "deny")
        assert "BeforeTool cannot return Ask" in capsys.readouterr().err


def test_codex_native_output_with_an_unknown_key_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    hook = Hook("native")

    @hook.native("codex", "PermissionRequest")
    def request(event: NativeEvent) -> NativeOutput:
        return NativeOutput(
            {
                "terminalSequence": "x",
                "hookSpecificOutput": {"hookEventName": event.name, "additionalContext": "x"},
            }
        )

    result = HookTester(hook, CODEX, cwd=tmp_path).send({"hook_event_name": "PermissionRequest"})
    assert result.output is None
    assert "hookSpecificOutput.additionalContext, terminalSequence" in capsys.readouterr().err


def test_codex_stop_does_not_say_whether_it_is_a_subagent(tmp_path: Path) -> None:
    hook = Hook("stop")
    states: list[str] = []

    @hook.stop()
    def stop(event: Stop) -> None:
        states.append(event.subagent)

    HookTester(hook, CODEX, cwd=tmp_path).stop()
    HookTester(hook, CLAUDE, cwd=tmp_path).stop()
    assert states == ["unknown", "no"]


def test_codex_has_no_read_sample(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="shell"):
        HookTester(Hook("x"), CODEX, cwd=tmp_path).samples.read("a")
