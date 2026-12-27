"""``Once``: what is recorded, for whom, and what happens when it cannot be."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from agent_hook_kit import AddContext, Agent, BeforeTool, Command, Compacted, Event, Hook
from agent_hook_kit.build import build
from agent_hook_kit.claude import CLAUDE
from agent_hook_kit.codex import CODEX
from agent_hook_kit.copilot import COPILOT
from agent_hook_kit.cursor import CURSOR
from agent_hook_kit.state import Once, _ahk_STATE_DAYS
from agent_hook_kit.testing import HookTester
from helpers import built_text, kit_project

VARIABLE = "AGENT_HOOK_KIT_STATE"


@pytest.fixture(autouse=True)
def state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "state"
    monkeypatch.setenv(VARIABLE, str(folder))
    return folder


def event(
    session: str | None = "s", child: str | None = None, agent: Agent = CLAUDE, **changes: object
) -> Event:
    fields: dict[str, object] = {
        "agent": agent.name,
        "session_id": session,
        "cwd": "/",
        "subagent": "yes" if child else "no",
        "subagent_id": child,
        "parent_session_id": None,
        "folders": (),
        "transcript_path": None,
        "raw": {},
        **changes,
    }
    return Event(**fields)  # type: ignore[arg-type]


def test_only_the_first_claim_of_a_key() -> None:
    once = Once("demo", event(), scope="session")
    assert [once.claim(key) for key in ("a", "a", "b", "")] == [True, False, True, True]
    # The next run of the hook.
    assert not Once("demo", event(), scope="session").claim("a")


@pytest.mark.parametrize("key", ["x" * 5000, "../../a:*?\n\0", "日本語", "\udcff"])
def test_any_text_can_be_a_key(key: str) -> None:
    once = Once("demo", event(), scope="agent")
    assert (once.claim(key), once.claim(key)) == (True, False)


def test_records_are_apart() -> None:
    assert Once("demo", event(), scope="session").claim("a")
    assert Once("other", event(), scope="session").claim("a")
    assert Once("demo", event("s2"), scope="session").claim("a")
    assert Once("demo", event(agent=CODEX), scope="session").claim("a")
    assert Once("demo", event(), scope="agent").claim("a")
    assert Once("demo", event(child="c1"), scope="agent").claim("a")
    assert Once("demo", event(child="c2"), scope="agent").claim("a")
    # One session, so the subagent shares the record.
    assert not Once("demo", event(child="c1"), scope="session").claim("a")


def test_reset_forgets_only_its_own_scope() -> None:
    parent = Once("demo", event(), scope="agent")
    child = Once("demo", event(child="c"), scope="agent")
    session = Once("demo", event(), scope="session")
    for once in (parent, child, session):
        once.reset()  # Nothing recorded yet.
        assert once.claim("a")
    child.reset()
    assert (child.claim("a"), parent.claim("a"), session.claim("a")) == (True, False, False)


def test_unknown_owner_is_never_recorded(state: Path) -> None:
    unknown_child = event(subagent="yes")
    for once in (
        Once("demo", event(None), scope="session"),
        Once("demo", event(None), scope="agent"),
        Once("demo", unknown_child, scope="agent"),
    ):
        assert once.claim("a") and once.claim("a")
        once.reset()
    assert not state.exists()


def test_unwritable_place_claims_every_time(state: Path) -> None:
    state.write_text("a file")
    once = Once("demo", event(), scope="session")
    assert once.claim("a") and once.claim("a")
    once.reset()


def test_old_records_are_deleted_with_the_next_new_one(state: Path) -> None:
    def folders() -> set[Path]:
        return set((state / "once").iterdir())

    old = Once("demo", event("old"), scope="session")
    assert old.claim("a")
    (old_folder,) = folders()
    recent = Once("demo", event("recent"), scope="session")
    assert recent.claim("a")
    foreign = state / "once" / "not-a-record"
    foreign.mkdir()
    (foreign / "file").write_text("keep")
    past = time.time() - (_ahk_STATE_DAYS + 1) * 24 * 60 * 60
    for folder in (old_folder, foreign):
        os.utime(folder, (past, past))
    # A session that already has a record does not look for old ones.
    assert recent.claim("b")
    assert old_folder.exists()
    assert Once("demo", event("new"), scope="session").claim("a")
    assert not old_folder.exists()
    assert (foreign / "file").exists()
    assert not recent.claim("a")
    assert old.claim("a")


CLAIM = """
import sys, time
from pathlib import Path
from agent_hook_kit.state import Once
from test_state import event
ready, go = Path(sys.argv[1]), Path(sys.argv[2])
once = Once("demo", event(), scope="session")
ready.touch()
while not go.exists():
    time.sleep(0.001)
print("".join("1" if once.claim(str(n)) else "0" for n in range(50)))
if len(sys.argv) > 3:
    for _ in range(50):
        once.reset()
        once.claim("x")
"""


def race(tmp_path: Path, count: int, *extra: str) -> list[str]:
    """What each of ``count`` processes prints when all start to claim at the same time."""
    root = Path(__file__).resolve().parent
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(root), str(root.parent)])}
    go = tmp_path / "go"
    ready = [tmp_path / f"ready-{n}" for n in range(count)]
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", CLAIM, str(path), str(go), *extra],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        for path in ready
    ]
    try:
        deadline = time.monotonic() + 60
        while not all(path.exists() for path in ready):
            assert time.monotonic() < deadline
            assert all(process.poll() is None for process in processes)
            time.sleep(0.01)
        go.touch()
        results = [process.communicate(timeout=60) for process in processes]
    finally:
        for process in processes:
            process.kill()
    assert [process.returncode for process in processes] == [0] * count, results
    return [out.strip() for out, _ in results]


def test_one_of_many_processes_gets_each_key(tmp_path: Path) -> None:
    printed = race(tmp_path, 6)
    assert [sum(line[n] == "1" for line in printed) for n in range(50)] == [1] * 50


def test_reset_and_claim_at_the_same_time_never_fail(tmp_path: Path) -> None:
    race(tmp_path, 4, "reset")


def once_hook() -> Hook:
    hook = Hook("demo")

    @hook.before_tool(tools=("shell",))
    def add(event: BeforeTool) -> AddContext | None:
        once = Once(hook.id, event, scope="agent")
        return AddContext("rule") if once.claim("rule") else None

    @hook.compacted()
    def compacted(event: Compacted) -> None:
        Once(hook.id, event, scope="agent").reset()

    @hook.command("--where")
    def where(command: Command) -> None:
        print(os.environ[VARIABLE])

    return hook


@pytest.mark.parametrize("agent", [CLAUDE, CODEX], ids=lambda agent: agent.name)
def test_context_comes_again_only_after_the_agents_own_compaction(
    agent: Agent, tmp_path: Path
) -> None:
    tester = HookTester(once_hook(), agent, cwd=tmp_path)
    call = tester.samples.shell("ls")
    child = {"agent_id": "child", "agent_type": "explore"}
    assert tester.before(call).context == "rule"
    assert tester.before(call).context is None
    assert tester.before(call, **child).context == "rule"
    assert tester.compacted(**child).error is None
    assert tester.before(call).context is None
    assert tester.before(call, **child).context == "rule"
    tester.compacted()
    assert tester.before(call).context == "rule"


def test_copilot_subagent_has_one_record_under_two_session_ids() -> None:
    start = event("parent", "child", COPILOT, parent_session_id="parent")
    tool = event("child", "child", COPILOT, parent_session_id="parent")
    assert Once("demo", start, scope="agent").claim("a")
    assert not Once("demo", tool, scope="agent").claim("a")


def test_cursor_agents_are_told_apart_by_session_only() -> None:
    unknown = event("s", agent=CURSOR, subagent="unknown")
    assert Once("demo", unknown, scope="agent").claim("a")
    assert not Once("demo", unknown, scope="agent").claim("a")


def test_tester_has_its_own_records(
    tmp_path: Path, state: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    hook = once_hook()
    first = HookTester(hook, CLAUDE, cwd=tmp_path)
    second = HookTester(hook, CLAUDE, cwd=tmp_path)
    second.session_id = first.session_id
    call = first.samples.shell("ls")
    assert first.before(call).context == "rule"
    assert second.before(call).context == "rule"
    first.command("--where")
    assert capsys.readouterr().out.strip() == first.state_folder
    # The real place is untouched, and the variable is as it was.
    assert not state.exists()
    assert os.environ[VARIABLE] == str(state)
    folder = Path(first.state_folder)
    assert folder.is_dir()
    del first
    assert not folder.exists()


def test_default_place_is_private(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(VARIABLE)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    once = Once("demo", event(), scope="session")
    assert once.claim("a") and not once.claim("a")
    (parent,) = tmp_path.glob("agent-hook-kit*")
    assert [path.name for path in parent.iterdir()] == ["once"]
    if hasattr(os, "getuid"):
        (parent / "once").chmod(0o777)
        assert once.claim("a")


BODY = """
from __future__ import annotations
from agent_hook_kit import AddContext, Hook, SessionStart
{0}
hook = Hook("demo")
@hook.session_start()
def start(event: SessionStart) -> AddContext | None:
    return AddContext("hello") if {1} else None
"""
IMPORT = "from agent_hook_kit.state import Once"


def test_built_hook(tmp_path: Path) -> None:
    claim = 'Once(hook.id, event, scope="agent").claim("hello")'
    project = kit_project(tmp_path / "with", BODY.format(IMPORT, claim))
    assert build(project).warnings == []
    script = tmp_path / "demo.py"
    script.write_text(built_text(project), encoding="utf-8")

    def run() -> str:
        payload = '{"hook_event_name": "SessionStart", "session_id": "s", "source": "startup"}'
        return subprocess.run(
            [sys.executable, "-I", str(script)],
            input=payload,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    assert "hello" in run()
    assert run() == ""
    # A hook that does not use it does not carry it.
    assert "class Once" not in built_text(
        kit_project(tmp_path / "without", BODY.format("", "True"))
    )
