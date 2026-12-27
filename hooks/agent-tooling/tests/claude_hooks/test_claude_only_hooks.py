"""Remaining Claude-only hooks and the install-location path contract (common/paths.py)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from agent_hook_kit.claude import CLAUDE
from agent_hook_kit.kilo import KILO
from agent_hook_kit.testing import HookTester, ToolCall
from agent_tooling import notify
from agent_tooling.hooks.common import paths
from agent_tooling.hooks.common.aim_client import run_aim
from agent_tooling.hooks.common.long_run_state import load_state, session_paths
from agent_tooling.hooks.scenarios.stop_alert import body as stop_alert
from agent_tooling.hooks.scenarios.summarize_read import body as summarize_read
from agent_tooling.hooks.scenarios.summarize_webfetch import body as summarize_webfetch
from agent_tooling.hooks.scenarios.translate_prompt import body as translate_prompt
from agent_tooling.notify import windows as notify_windows

# ---------------------------------------------------------------------------
# common/paths.py
# ---------------------------------------------------------------------------


def test_resolve_project_dir_prefers_env(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path / "env"))
    assert paths.resolve_project_dir(str(tmp_path / "cwd")) == tmp_path / "env"


def test_resolve_project_dir_falls_back_to_payload_cwd(tmp_path, clean_hook_env):
    assert paths.resolve_project_dir(str(tmp_path)) == tmp_path


def test_resolve_project_dir_falls_back_to_git_toplevel(tmp_path, clean_hook_env, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.chdir(repo / "sub")
    assert paths.resolve_project_dir().resolve() == repo.resolve()


def test_generated_hook_writes_debug_log_next_to_itself(install_hook, tmp_path):
    hook_ = install_hook("block_large_read")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    result = hook_.run(
        {"hook_event_name": "PreToolUse", "tool_name": "Grep", "tool_input": {}},
        env={"HOOK_LOG": "true", "CLAUDE_PROJECT_DIR": str(elsewhere)},
    )
    assert result.returncode == 0
    logs = list((hook_.hooks_dir / "logs" / "block_large_read").glob("*.log"))
    assert len(logs) == 1
    assert json.loads(logs[0].read_text(encoding="utf-8"))["reason"] == "not a Read call"
    assert not (elsewhere / ".claude").exists()


# ---------------------------------------------------------------------------
# block_large_read
# ---------------------------------------------------------------------------


def _read(path):
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": "Read",
        "tool_input": {"file_path": str(path)},
    }


def test_block_large_read_blocks_over_threshold(install_hook):
    hook_ = install_hook("block_large_read")
    big = hook_.project / "big.txt"
    big.write_text("x" * 100 + "\n" * 1 + ("y" * 100 + "\n") * 30, encoding="utf-8")
    result = hook_.run(_read(big))
    assert result.returncode == 0
    output = json.loads(result.stdout)["hookSpecificOutput"]
    assert output["permissionDecision"] == "deny"
    assert "サブエージェント" in output["permissionDecisionReason"]


def test_block_large_read_passes_small_file(install_hook):
    hook_ = install_hook("block_large_read")
    small = hook_.project / "small.txt"
    small.write_text("hello\n", encoding="utf-8")
    result = hook_.run(_read(small))
    assert result.returncode == 0
    assert result.stdout == ""


# ---------------------------------------------------------------------------
# long_run_collector / long_run_statement_collector
# ---------------------------------------------------------------------------


def _tool_payload(event, tool="Bash", session_id="sess-1"):
    return {
        "hook_event_name": event,
        "tool_name": tool,
        "tool_input": {"command": "ls"},
        "session_id": session_id,
    }


def test_long_run_collector_nudges_on_failure_streak(install_hook):
    hook_ = install_hook("long_run_collector")
    env = {"LONG_RUN_FAILURE_STREAK_THRESHOLD": "2", "LONG_RUN_OP_THRESHOLD": "100"}
    first = hook_.run(_tool_payload("PostToolUseFailure"), env=env)
    assert first.returncode == 0 and first.stdout == ""
    second = hook_.run(_tool_payload("PostToolUseFailure"), env=env)
    output = json.loads(second.stdout)
    assert output["decision"] == "block"
    assert "2回連続" in output["reason"]

    state_file, log_file = session_paths(hook_.hooks_dir, "sess-1")
    assert state_file.parent == hook_.hooks_dir / "state" / "long_run"
    assert load_state(state_file)["failure_streak"] == 0
    assert len(log_file.read_text(encoding="utf-8").splitlines()) == 2


def test_long_run_pair_share_state_and_log(install_hook, tmp_path):
    collector = install_hook("long_run_collector")
    statement = install_hook("long_run_statement_collector")
    assert collector.hooks_dir == statement.hooks_dir
    collector.run(_tool_payload("PostToolUse", session_id="sess-2"))

    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(
        json.dumps(
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "done"}]}}
        )
        + "\n",
        encoding="utf-8",
    )
    payload = {
        "hook_event_name": "Stop",
        "session_id": "sess-2",
        "transcript_path": str(transcript),
    }
    assert statement.run(payload).returncode == 0
    assert statement.run(payload).returncode == 0  # re-fire must not re-log

    state_file, log_file = session_paths(collector.hooks_dir, "sess-2")
    records = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    assert [r["type"] for r in records] == ["command", "statement"]
    assert load_state(state_file)["transcript_offset"] == 1


# ---------------------------------------------------------------------------
# task_tracker_session
# ---------------------------------------------------------------------------


def _expansion(args, session_id="sess-1", **extra):
    return {
        "hook_event_name": "UserPromptExpansion",
        "command_name": "task-tracker",
        "expansion_type": "slash_command",
        "command_args": args,
        "session_id": session_id,
        **extra,
    }


def test_task_tracker_records_session_under_project(install_hook):
    hook_ = install_hook("task_tracker_session")
    assert hook_.run(_expansion("my-task")).returncode == 0
    assert hook_.run(_expansion("my-task")).returncode == 0  # duplicate not appended
    sessions = hook_.project / ".claude" / "tasks" / "my-task" / "sessions.md"
    lines = sessions.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# task-tracker sessions: my-task"
    assert [line for line in lines if line.startswith("- ")][0].endswith(" sess-1")
    assert len([line for line in lines if line.startswith("- ")]) == 1


def test_task_tracker_uses_payload_cwd_without_project_env(install_hook, tmp_path):
    hook_ = install_hook("task_tracker_session")
    other = tmp_path / "other-project"
    other.mkdir()
    result = hook_.run(_expansion("t1", cwd=str(other)), project_env=False)
    assert result.returncode == 0
    assert (other / ".claude" / "tasks" / "t1" / "sessions.md").is_file()


def test_task_tracker_invalid_name_warns(install_hook):
    hook_ = install_hook("task_tracker_session")
    result = hook_.run(_expansion("-bad"))
    assert result.returncode == 0
    context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "-bad" in context
    assert not (hook_.project / ".claude" / "tasks").exists()


# ---------------------------------------------------------------------------
# aim-based hooks fall through when `aim` is not on PATH
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("hook_id", "payload"),
    [
        (
            "summarize_read",
            {
                "hook_event_name": "PostToolUse",
                "tool_name": "Read",
                "tool_input": {"file_path": "/x/a.py"},
                "tool_response": {"type": "text", "file": {"content": "x" * 10000}},
            },
        ),
        (
            "summarize_webfetch",
            {
                "hook_event_name": "PostToolUse",
                "tool_name": "WebFetch",
                "tool_input": {"url": "https://example.com"},
                "tool_response": {"result": "x" * 10000},
            },
        ),
        ("translate_prompt", {"hook_event_name": "UserPromptSubmit", "prompt": "こんにちは"}),
    ],
)
def test_aim_hooks_noop_without_aim(install_hook, tmp_path, hook_id, payload):
    hook_ = install_hook(hook_id)
    empty_path = tmp_path / "empty-path"
    empty_path.mkdir()
    result = hook_.run(payload, env={"PATH": str(empty_path)})
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""


@pytest.fixture
def summarizing(monkeypatch, clean_hook_env):
    """``aim`` is installed and answers "SUMMARY"; returns the prompts it was given."""
    prompts = []

    def answer(model, prompt, timeout):
        prompts.append(prompt)
        return "SUMMARY"

    for body in (summarize_read, summarize_webfetch, translate_prompt):
        monkeypatch.setattr(body, "run_aim", answer)
        monkeypatch.setattr(body.shutil, "which", lambda name: f"/bin/{name}")
    return prompts


def test_summarize_read_replaces_only_the_text(tmp_path, summarizing):
    tester = HookTester(summarize_read.hook, CLAUDE, cwd=tmp_path)
    file = {"filePath": "/x/a.py", "content": "y" * 50000}
    file |= {"startLine": 3, "numLines": 9, "totalLines": 99}
    result = tester.after(tester.samples.read("/x/a.py"), {"type": "text", "file": file})
    assert result.error is None
    assert result.output["hookSpecificOutput"]["updatedToolOutput"] == {
        "type": "text",
        "file": {
            **file,
            "content": "[aim summary (default) of lines 3-11 of 99 total, "
            "50000 chars original]\n\nSUMMARY",
        },
    }
    assert "/x/a.py (lines 3-11)" in result.context
    assert "y" * 40000 in summarizing[0] and "y" * 40001 not in summarizing[0]


def test_summarize_webfetch_keeps_the_full_text_in_a_file(tmp_path, summarizing, monkeypatch):
    monkeypatch.setattr(summarize_webfetch, "hook_dir", lambda: tmp_path)
    tester = HookTester(summarize_webfetch.hook, CLAUDE, cwd=tmp_path)
    page = {"bytes": 5, "code": 200, "codeText": "OK", "result": "z" * 5000, "url": "https://b"}
    call = ToolCall("WebFetch", {"url": "https://a", "prompt": "p"})
    result = tester.after(call, page)
    assert result.error is None
    (saved,) = (tmp_path / "logs" / "webfetch_fulltext").iterdir()
    assert saved.read_text(encoding="utf-8").endswith("---\n" + "z" * 5000)
    updated = result.output["hookSpecificOutput"]["updatedToolOutput"]
    assert {**updated, "result": page["result"]} == page
    assert "SUMMARY" in updated["result"] and str(saved) in updated["result"]
    assert str(saved) in result.context


def test_translate_prompt_adds_the_translation(tmp_path, summarizing):
    result = HookTester(translate_prompt.hook, CLAUDE, cwd=tmp_path).prompt("直して")
    assert result.context.endswith("SUMMARY")
    assert "直して" in summarizing[0]


def _fake_aim_run(seen):
    def fake_run(argv, **kwargs):
        seen["argv"] = list(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="summary\n", stderr="")

    return fake_run


def test_run_aim_omits_model_when_empty(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        "agent_tooling.hooks.common.aim_client.subprocess.run",
        _fake_aim_run(seen),
    )
    assert run_aim("", "prompt", 30) == "summary"
    assert seen["argv"] == ["aim"]
    assert run_aim(None, "prompt", 30) == "summary"
    assert seen["argv"] == ["aim"]
    assert run_aim("   ", "prompt", 30) == "summary"
    assert seen["argv"] == ["aim"]


def test_run_aim_passes_stripped_model(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        "agent_tooling.hooks.common.aim_client.subprocess.run",
        _fake_aim_run(seen),
    )
    assert run_aim("  some-alias  ", "prompt", 30) == "summary"
    assert seen["argv"] == ["aim", "--model", "some-alias"]


def test_run_aim_can_leave_at_paths_alone(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        "agent_tooling.hooks.common.aim_client.subprocess.run",
        _fake_aim_run(seen),
    )
    assert run_aim("some-alias", "@a.py", 30, expand_paths=False) == "summary"
    assert seen["argv"] == ["aim", "--model", "some-alias", "--no-expand"]


# ---------------------------------------------------------------------------
# stop_alert (sound/popup backends: agent_tooling/notify/, see tests/test_notify.py)
# ---------------------------------------------------------------------------


@pytest.fixture(params=[CLAUDE, KILO], ids=["claude", "kilo"])
def alerting(request, tmp_path, monkeypatch, clean_hook_env):
    return HookTester(stop_alert.hook, request.param, cwd=tmp_path)


@pytest.fixture
def backends(monkeypatch):
    """What reaches agent_tooling.notify: ("sound" | "popup", arguments, options)."""
    calls = []
    for name in ("sound", "popup"):

        def record(*args, _name=name, **options):
            calls.append((_name, args, options))
            return {"ok": True, "mode": "fake"}

        monkeypatch.setattr(stop_alert, f"notify_{name}", record)
    return calls


def test_stop_alert_skips_when_stop_hook_active(tmp_path, backends, clean_hook_env):
    tester = HookTester(stop_alert.hook, CLAUDE, cwd=tmp_path)
    assert tester.stop(continued=True).no_opinion
    assert backends == []
    assert tester.stop().no_opinion
    assert [name for name, _, _ in backends] == ["sound", "popup"]


def test_stop_alert_does_nothing_when_disabled(install_hook):
    hook_ = install_hook("stop_alert")
    env = {"HOOK_LOG": "true", "STOP_ALERT_SOUND_ENABLED": "false", "STOP_ALERT_POPUP": "false"}
    assert hook_.run({"hook_event_name": "Stop"}, env=env).returncode == 0
    (log,) = (hook_.hooks_dir / "logs" / "stop_alert").glob("*.log")
    record = json.loads(log.read_text(encoding="utf-8"))
    # 対応 OS では disabled、未対応 OS では unsupported（OS の判定が先）
    expected = "disabled" if notify._platform_key() in notify._SOUND_BACKENDS else "unsupported"
    assert record["sound"]["mode"] == expected
    expected = "disabled" if notify._platform_key() in notify._POPUP_SPAWNERS else "unsupported"
    assert record["popup"]["mode"] == expected


def test_stop_alert_disabled_flags(alerting, backends, monkeypatch):
    monkeypatch.setenv("STOP_ALERT_SOUND_ENABLED", "false")
    monkeypatch.setenv("STOP_ALERT_POPUP", "false")
    alerting.stop()
    assert [options["enabled"] for _, _, options in backends] == [False, False]


@pytest.mark.parametrize(
    ("chosen", "expected"),
    [(None, [True, True]), ("mute", [False, True]), ("snooze", [False, False])],
)
def test_stop_alert_suppressed_disables_backends(alerting, backends, monkeypatch, chosen, expected):
    entry = {"scope": "session", "until": 0}
    state = {kind: entry if kind == chosen else None for kind in ("snooze", "mute")}
    monkeypatch.setattr(stop_alert, "notify_suppression", lambda state_dir, session_id: state)
    alerting.stop()
    assert [options["enabled"] for _, _, options in backends] == expected


@pytest.mark.skipif(sys.platform != "win32", reason="抑止の判定は Windows だけ")
@pytest.mark.parametrize("kind", ["snooze", "mute"])
def test_stop_alert_honors_suppression_state(install_hook, tmp_path, kind):
    """スヌーズ・消音のどちらでも音は止まり、ログに理由が残る。"""
    import time

    from agent_tooling.notify import state

    state_dir = tmp_path / "state"
    state._state_set(state_dir, kind, "session", time.time() + 600, session_id="sid")
    hook_ = install_hook("stop_alert")
    env = {"HOOK_LOG": "true", "STOP_ALERT_STATE_DIR": str(state_dir), "STOP_ALERT_POPUP": "false"}
    assert hook_.run({"hook_event_name": "Stop", "session_id": "sid"}, env=env).returncode == 0
    (log,) = (hook_.hooks_dir / "logs" / "stop_alert").glob("*.log")
    record = json.loads(log.read_text(encoding="utf-8"))
    assert record["suppressed"] == f"{kind}:session"
    assert record["sound"]["mode"] == "disabled"
    # 窓は STOP_ALERT_POPUP=false で実際には出さない（スヌーズで止まるかは test_notify で見る）
    assert record["popup"]["mode"] == "disabled"


def test_sound_file_prefers_env_then_hook_dir(tmp_path, alerting, backends, monkeypatch):
    monkeypatch.setattr(stop_alert, "hook_dir", lambda: tmp_path)

    def played():
        backends.clear()
        alerting.stop()
        return backends[0][1][0]

    assert played() is None
    (tmp_path / "alert.wav").write_bytes(b"RIFF")
    assert played() == tmp_path / "alert.wav"
    wav = tmp_path / "custom.wav"
    monkeypatch.setenv("STOP_ALERT_SOUND", str(wav))
    assert played() == tmp_path / "alert.wav"
    wav.write_bytes(b"RIFF")
    assert played() == wav


def test_popup_respawns_running_hook_with_popup_flag(tmp_path, monkeypatch, clean_hook_env):
    """After inlining, the body's own module file no longer exists: it must
    re-run the entry script (sys.argv[0]) with --popup, not ``__file__``."""
    spawned = []
    monkeypatch.setattr(notify.sys, "platform", "win32")
    monkeypatch.setattr(stop_alert.sys, "argv", ["C:/hooks/stop_alert.py"])
    monkeypatch.setattr(notify_windows.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr(notify_windows.subprocess, "CREATE_NEW_PROCESS_GROUP", 0, raising=False)
    monkeypatch.setattr(
        notify_windows.subprocess, "Popen", lambda argv, **kwargs: spawned.append(argv)
    )
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work/my-project")
    monkeypatch.setenv("STOP_ALERT_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("STOP_ALERT_SOUND_ENABLED", "false")
    monkeypatch.setenv("STOP_ALERT_POPUP_TEXT", "hi")
    monkeypatch.setenv("STOP_ALERT_POPUP_SECONDS", "5")

    tester = HookTester(stop_alert.hook, CLAUDE, cwd=tmp_path)
    assert tester.stop(session_id="sid").error is None
    (argv,) = spawned
    assert argv[0] == sys.executable
    assert Path(argv[1]) == Path("C:/hooks/stop_alert.py").resolve()
    assert argv[2:] == ["--popup", "hi", "5.0", "my-project", "sid", str(tmp_path / "state")]


def test_state_dir_prefers_env_then_localappdata(alerting, backends, monkeypatch, tmp_path):
    def used():
        backends.clear()
        alerting.stop()
        return backends[1][2]["state_dir"]

    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert used() is None
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert used() == tmp_path / "agent-tooling" / "notify"
    monkeypatch.setenv("STOP_ALERT_STATE_DIR", str(tmp_path / "s"))
    assert used() == tmp_path / "s"


@pytest.mark.parametrize(
    "argv, session_id, state_dir",
    [
        (["hi", "5", "p"], "", None),
        (["hi", "5", "p", "sid", ""], "sid", None),
        (["hi", "5", "p", "sid", "C:/state"], "sid", Path("C:/state")),
    ],
)
def test_popup_command_reads_its_arguments(alerting, monkeypatch, argv, session_id, state_dir):
    calls = []
    monkeypatch.setattr(
        stop_alert, "run_notify_popup", lambda *args, **kwargs: calls.append((args, kwargs))
    )
    assert alerting.command("--popup", *argv) == 0
    app = stop_alert.SETTINGS[alerting.agent.name].app
    assert calls == [
        (("hi", 5.0, "p", app), {"session_id": session_id, "state_dir": state_dir}),
    ]


def test_popup_command_without_arguments(alerting, monkeypatch):
    calls = []
    monkeypatch.setattr(stop_alert, "run_notify_popup", lambda *args, **kwargs: calls.append(args))
    assert alerting.command("--popup") == 0
    app = stop_alert.SETTINGS[alerting.agent.name].app
    assert calls[0][:2] == (f"{app}の応答が完了しました", 300.0) and calls[0][3] == app


@pytest.mark.parametrize("ok", [True, False])
def test_sound_command_reports_the_result(alerting, monkeypatch, capsys, ok):
    monkeypatch.setattr(stop_alert, "notify_sound", lambda path, *, enabled: {"ok": ok})
    assert alerting.command("--sound") == (0 if ok else 1)
    assert str({"ok": ok}) in capsys.readouterr().out


@pytest.mark.parametrize(
    ("agent", "text", "project", "helper"),
    [
        (CLAUDE, "Claude Codeの応答が完了しました", "my-project", "ClaudeNotify"),
        (KILO, "Kilo Codeの応答が完了しました", "w", "KiloNotify"),
    ],
    ids=["claude", "kilo"],
)
def test_popup_on_macos_posts_keyed_by_session(
    monkeypatch, clean_hook_env, tmp_path, agent, text, project, helper
):
    """macOS: no child process; the notification is keyed by session_id and
    shows the cwd (home shortened) as its subtitle."""
    calls = []
    monkeypatch.setattr(notify.sys, "platform", "darwin")
    monkeypatch.setitem(
        notify._POPUP_SPAWNERS, "darwin", lambda *args, **kwargs: calls.append((args, kwargs))
    )
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Windows の expanduser は USERPROFILE を見る
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work/my-project")
    monkeypatch.setenv("STOP_ALERT_SOUND_ENABLED", "false")

    HookTester(stop_alert.hook, agent, cwd=tmp_path / "w").stop(session_id="sid")
    ((args, kwargs),) = calls
    assert args[0] == text
    assert args[2] == project
    assert kwargs["subtitle"] == "~/w"
    assert kwargs["notification_id"] == "sid"
    assert kwargs["helper_app"].name == f"{helper}.app"


# ---------------------------------------------------------------------------
# kilo:stop_alert (the same body, started by the bridge when a session goes idle)
# ---------------------------------------------------------------------------

GENERATED_KILO = (
    Path(__file__).resolve().parents[2] / "agent_tooling" / "hooks" / "generated" / "kilo"
)


def test_kilo_stop_alert_logs_and_exits_zero(tmp_path, clean_hook_env):
    plugin_dir = tmp_path / ".kilo" / "plugin"
    plugin_dir.mkdir(parents=True)
    script = plugin_dir / "stop_alert.py"
    script.write_bytes((GENERATED_KILO / "stop_alert.py").read_bytes())
    env = {
        **__import__("os").environ,
        "HOOK_LOG": "true",
        "STOP_ALERT_SOUND_ENABLED": "false",
        "STOP_ALERT_POPUP": "false",
    }
    result = subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps(
            {
                "hook_event_name": "session.status.idle",
                "session_id": "s1",
                "cwd": str(tmp_path / "proj"),
                "parent_id": None,
            }
        ),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=30,
    )
    assert result.returncode == 0
    assert result.stdout == ""
    (log,) = (plugin_dir / "logs" / "stop_alert").glob("*.log")
    record = json.loads(log.read_text(encoding="utf-8"))
    assert record["session_id"] == "s1"
    assert record["sound"]["mode"] in {"disabled", "unsupported"}
    assert record["popup"]["mode"] in {"disabled", "unsupported"}


def test_kilo_stop_alert_skips_subagents(tmp_path, backends, clean_hook_env):
    tester = HookTester(stop_alert.hook, KILO, cwd=tmp_path)
    tester.stop(parent_id="ses_root")
    assert backends == []
    tester.stop()
    assert len(backends) == 2


def test_kilo_does_not_wait_for_the_alert():
    """The sound may play to its end in Python, so the bridge must not hold up Kilo."""
    text = (GENERATED_KILO / "stop_alert.ts").read_text(encoding="utf-8")
    assert '"session.status.idle"' in text and "spawnSync" not in text
