"""agent_tooling/notify/: OS ごとの振り分けと Windows／macOS／WSL バックエンドの分岐。

実際の音・ウィンドウ・通知は出さない（winsound・subprocess を差し替える）。
"""

from __future__ import annotations

import subprocess
import sys
import types
from pathlib import Path

import pytest

from agent_tooling import notify
from agent_tooling.notify import macos as notify_macos
from agent_tooling.notify import project as notify_project
from agent_tooling.notify import windows as notify_windows
from agent_tooling.notify import wsl as notify_wsl


@pytest.fixture(autouse=True)
def _not_wsl(monkeypatch):
    """WSL 上で実行しても `sys.platform = "linux"` が素の Linux として振る舞うようにする。"""
    monkeypatch.setattr(notify, "_wsl_interop_available", lambda: False)


# ---------------------------------------------------------------------------
# 振り分け
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("platform", ["linux", "freebsd", "cygwin"])
def test_unsupported_platform_returns_unsupported(monkeypatch, platform):
    monkeypatch.setattr(notify.sys, "platform", platform)
    expected = {"ok": False, "mode": "unsupported", "detail": f"platform={platform}"}
    assert notify.notify_sound(None) == expected
    assert (
        notify.notify_popup("t", 1, "p", entry_script=Path("x.py"), popup_flag="--popup")
        == expected
    )
    assert notify.run_notify_popup("t", 1, "p", "App") is None


def test_unsupported_wins_over_disabled(monkeypatch):
    monkeypatch.setattr(notify.sys, "platform", "linux")
    assert notify.notify_sound(None, enabled=False)["mode"] == "unsupported"


def test_disabled_on_supported_platform(monkeypatch):
    monkeypatch.setattr(notify.sys, "platform", "win32")
    assert notify.notify_sound(None, enabled=False) == {"ok": False, "mode": "disabled"}
    popup = notify.notify_popup(
        "t", 1, "p", entry_script=Path("x.py"), popup_flag="--popup", enabled=False
    )
    assert popup == {"ok": False, "mode": "disabled"}


def test_dispatch_selects_backend_by_platform(monkeypatch):
    calls = []
    monkeypatch.setattr(notify.sys, "platform", "win32")
    monkeypatch.setitem(
        notify._SOUND_BACKENDS, "win32", lambda path: calls.append(path) or {"ok": True}
    )
    assert notify.notify_sound(Path("a.wav")) == {"ok": True}
    assert calls == [Path("a.wav")]


def test_backend_exception_does_not_escape(monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(notify.sys, "platform", "win32")
    monkeypatch.setitem(notify._SOUND_BACKENDS, "win32", boom)
    monkeypatch.setitem(notify._POPUP_SPAWNERS, "win32", boom)
    assert notify.notify_sound(None) == {"ok": False, "mode": "error", "detail": "boom"}
    popup = notify.notify_popup("t", 1, "p", entry_script=Path("x.py"), popup_flag="--popup")
    assert popup == {"ok": False, "mode": "spawn_failed", "detail": "boom"}


def test_backend_tables_cover_the_same_platforms():
    assert set(notify._SOUND_BACKENDS) == set(notify._POPUP_SPAWNERS) == {"win32", "darwin", "wsl"}
    # 後から消せるのは macOS のヘルパー経由と WSL のトーストだけ
    assert set(notify._POST_BACKENDS) == set(notify._REMOVE_BACKENDS) == {"darwin", "wsl"}
    # 子プロセスで描くのは Windows だけ
    assert set(notify._POPUP_WINDOWS) <= set(notify._POPUP_SPAWNERS)


def test_darwin_dispatches_popup_to_mac_backend(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(notify.sys, "platform", "darwin")
    monkeypatch.setitem(
        notify._POPUP_SPAWNERS, "darwin", lambda *args, **kwargs: calls.append((args, kwargs))
    )
    notify.notify_popup(
        "t",
        1,
        "p",
        entry_script=Path("x.py"),
        popup_flag="--popup",
        subtitle="~/w",
        notification_id="sid",
        helper_app=tmp_path / "X.app",
    )
    ((args, kwargs),) = calls
    assert args == ("t", 1, "p", Path("x.py"), "--popup")
    assert kwargs == {
        "subtitle": "~/w",
        "notification_id": "sid",
        "helper_app": tmp_path / "X.app",
        "session_id": "",
        "state_dir": None,
    }


def test_run_notify_popup_passes_session_and_state_dir(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(notify.sys, "platform", "win32")
    monkeypatch.setitem(
        notify._POPUP_WINDOWS, "win32", lambda *args, **kwargs: calls.append((args, kwargs))
    )
    notify.run_notify_popup("t", 1, "p", "App", session_id="sid", state_dir=tmp_path)
    assert calls == [(("t", 1, "p", "App"), {"session_id": "sid", "state_dir": tmp_path})]


def test_notify_state_dir():
    assert notify.notify_state_dir("C:/Users/u/AppData/Local") == Path(
        "C:/Users/u/AppData/Local/agent-tooling/notify"
    )
    assert notify.notify_state_dir("") is None
    assert notify.notify_state_dir("  ") is None
    assert notify.notify_state_dir(None) is None


def test_notify_suppression_reads_state_only_where_buttons_exist(monkeypatch, tmp_path):
    import time

    from agent_tooling.notify import state

    until = time.time() + 600
    state._state_set(tmp_path, "snooze", "global", until)
    monkeypatch.setattr(notify.sys, "platform", "win32")
    assert notify.notify_suppression(tmp_path, "sid") == {
        "snooze": {"scope": "global", "until": until},
        "mute": None,
    }
    assert notify.notify_suppression(None, "sid") == {"snooze": None, "mute": None}
    # macOS の挙動は変えない（判定しない）
    monkeypatch.setattr(notify.sys, "platform", "darwin")
    assert notify.notify_suppression(tmp_path, "sid") == {"snooze": None, "mute": None}


def test_notify_suppression_swallows_exceptions(monkeypatch, tmp_path):
    def boom(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(notify.sys, "platform", "win32")
    monkeypatch.setattr(notify, "_state_check", boom)
    assert notify.notify_suppression(tmp_path, "sid") == {"snooze": None, "mute": None}


def test_suppression_reason():
    assert notify.suppression_reason({"snooze": None, "mute": None}) == ""
    both = {"snooze": {"scope": "global", "until": 1}, "mute": {"scope": "session", "until": 1}}
    assert notify.suppression_reason(both) == "snooze:global,mute:session"


@pytest.mark.parametrize(
    "seconds, expected",
    [
        (1, "あと 1分"),
        (60, "あと 1分"),
        (61, "あと 2分"),
        (3600, "あと 1時間"),
        (3900, "あと 1時間5分"),
    ],
)
def test_win_format_remaining(seconds, expected):
    assert notify_windows._win_format_remaining(seconds) == expected


def test_win_suppression_text():
    assert notify_windows._win_suppression_text({"snooze": None, "mute": None}, 0) == ""
    text = notify_windows._win_suppression_text(
        {"snooze": {"scope": "global", "until": 900}, "mute": {"scope": "session", "until": 60}}, 0
    )
    assert text == "スヌーズ中（すべて・あと 15分）　消音中（このセッション・あと 1分）"


# ---------------------------------------------------------------------------
# Windows バックエンド（winsound を偽物に差し替える）
# ---------------------------------------------------------------------------


class FakeWinsound(types.ModuleType):
    SND_FILENAME = 0x1
    SND_SYNC = 0x2
    MB_ICONASTERISK = 0x40

    def __init__(self, *, play_fails=False, message_beep_fails=False, beep_fails=False):
        super().__init__("winsound")
        self.calls: list[tuple] = []
        self._play_fails = play_fails
        self._message_beep_fails = message_beep_fails
        self._beep_fails = beep_fails

    def PlaySound(self, path, flags):  # noqa: N802 - winsound の名前に合わせる
        self.calls.append(("PlaySound", path, flags))
        if self._play_fails:
            raise RuntimeError("bad wav")

    def MessageBeep(self, kind):  # noqa: N802
        self.calls.append(("MessageBeep", kind))
        if self._message_beep_fails:
            raise RuntimeError("no beep")

    def Beep(self, freq, dur):  # noqa: N802
        self.calls.append(("Beep", freq, dur))
        if self._beep_fails:
            raise RuntimeError("no tone")


@pytest.fixture
def fake_winsound(monkeypatch):
    def install(**kwargs):
        fake = FakeWinsound(**kwargs)
        monkeypatch.setitem(sys.modules, "winsound", fake)
        return fake

    return install


def test_win_plays_file_when_given(fake_winsound, tmp_path):
    fake = fake_winsound()
    wav = tmp_path / "a.wav"
    result = notify_windows._win_play_sound(wav)
    assert result == {"ok": True, "mode": "file", "path": str(wav)}
    assert fake.calls == [("PlaySound", str(wav), 0x3)]


def test_win_falls_back_to_beep_when_file_fails(fake_winsound, monkeypatch, tmp_path):
    fake_winsound(play_fails=True)
    monkeypatch.setattr(notify_windows, "_win_asterisk_sound_configured", lambda: True)
    result = notify_windows._win_play_sound(tmp_path / "a.wav")
    assert result["mode"] == "beep"
    assert result["ok"] is True
    assert result["detail"] == "bad wav"
    assert result["path"] == str(tmp_path / "a.wav")


def test_win_beeps_without_file(fake_winsound, monkeypatch):
    fake = fake_winsound()
    monkeypatch.setattr(notify_windows, "_win_asterisk_sound_configured", lambda: True)
    assert notify_windows._win_play_sound(None) == {"ok": True, "mode": "beep", "path": None}
    assert fake.calls == [("MessageBeep", 0x40)]


def test_win_tone_when_asterisk_unassigned(fake_winsound, monkeypatch):
    fake = fake_winsound()
    monkeypatch.setattr(notify_windows, "_win_asterisk_sound_configured", lambda: False)
    assert notify_windows._win_play_sound(None) == {"ok": True, "mode": "tone", "path": None}
    assert fake.calls == [("Beep", 880, 300)]


def test_win_tone_fallback_when_message_beep_fails(fake_winsound, monkeypatch):
    fake_winsound(message_beep_fails=True)
    monkeypatch.setattr(notify_windows, "_win_asterisk_sound_configured", lambda: True)
    result = notify_windows._win_play_sound(None)
    assert result["mode"] == "tone_fallback"
    assert result["ok"] is True


def test_win_beep_failed_when_everything_fails(fake_winsound, monkeypatch):
    fake_winsound(message_beep_fails=True, beep_fails=True)
    monkeypatch.setattr(notify_windows, "_win_asterisk_sound_configured", lambda: True)
    result = notify_windows._win_play_sound(None)
    assert result == {"ok": False, "mode": "beep_failed", "detail": "no beep; no tone"}


def test_win_spawn_popup_reruns_entry_script(monkeypatch):
    spawned = []
    monkeypatch.setattr(notify_windows.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr(notify_windows.subprocess, "CREATE_NEW_PROCESS_GROUP", 0, raising=False)
    monkeypatch.setattr(
        notify_windows.subprocess, "Popen", lambda argv, **kwargs: spawned.append(argv)
    )
    result = notify_windows._win_spawn_popup("hi", 5.0, "proj", Path("hooks/x.py"), "--popup")
    assert result == {
        "ok": True,
        "mode": "spawned",
        "text": "hi",
        "seconds": 5.0,
        "project": "proj",
    }
    (argv,) = spawned
    assert argv == [
        sys.executable,
        str(Path("hooks/x.py").resolve()),
        "--popup",
        "hi",
        "5.0",
        "proj",
        "",
        "",
    ]


def test_win_spawn_popup_passes_session_and_state_dir(monkeypatch, tmp_path):
    spawned = []
    monkeypatch.setattr(notify_windows.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr(notify_windows.subprocess, "CREATE_NEW_PROCESS_GROUP", 0, raising=False)
    monkeypatch.setattr(
        notify_windows.subprocess, "Popen", lambda argv, **kwargs: spawned.append(argv)
    )
    notify_windows._win_spawn_popup(
        "hi",
        5.0,
        "proj",
        Path("x.py"),
        "--popup",
        session_id="sid",
        state_dir=tmp_path,
        subtitle="~/w",  # macOS 用の引数は無視する
    )
    (argv,) = spawned
    assert argv[-2:] == ["sid", str(tmp_path)]


# ---------------------------------------------------------------------------
# Windows: 同じセッションの古いポップアップの置き換え（プロセス操作は差し替える）
# ---------------------------------------------------------------------------


@pytest.fixture
def fake_processes(monkeypatch):
    """pid → 起動時刻 の表でプロセスを模す。終了した pid を `terminated` に記録する。"""
    started = {notify_windows.os.getpid(): 1000}
    terminated = []
    monkeypatch.setattr(notify_windows, "_win_process_started", started.get)
    monkeypatch.setattr(
        notify_windows, "_win_terminate", lambda pid: terminated.append(pid) or True
    )
    return started, terminated


def _write_record(path: Path, pid: int, started: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'{{"pid": {pid}, "started": {started}}}', encoding="utf-8")


def test_win_popup_record_path_sanitizes_session_id(tmp_path):
    path = notify_windows._win_popup_record_path(tmp_path, "a/b:c d")
    assert path == tmp_path / "popup-a_b_c_d.json"


def test_win_replace_terminates_previous_popup_and_records_self(fake_processes, tmp_path):
    started, terminated = fake_processes
    started[4242] = 77
    record = notify_windows._win_popup_record_path(tmp_path, "sid")
    _write_record(record, 4242, 77)

    assert notify_windows._win_replace_previous_popup(tmp_path, "sid") == record
    assert terminated == [4242]
    me = notify_windows.os.getpid()
    assert notify_windows._win_read_popup_record(record) == {"pid": me, "started": 1000}
    assert list(tmp_path.glob("*.tmp")) == []


def test_win_replace_skips_reused_pid(fake_processes, tmp_path):
    """pid が再利用された（起動時刻が違う）プロセスは終了しない。"""
    started, terminated = fake_processes
    started[4242] = 99
    _write_record(notify_windows._win_popup_record_path(tmp_path, "sid"), 4242, 77)
    notify_windows._win_replace_previous_popup(tmp_path, "sid")
    assert terminated == []


@pytest.mark.parametrize("content", ["", "not json", "[]", '{"pid": "1", "started": 2}'])
def test_win_replace_ignores_broken_record(fake_processes, tmp_path, content):
    _, terminated = fake_processes
    record = notify_windows._win_popup_record_path(tmp_path, "sid")
    record.write_text(content, encoding="utf-8")
    assert notify_windows._win_replace_previous_popup(tmp_path, "sid") == record
    assert terminated == []


@pytest.mark.parametrize("session_id, use_dir", [("", True), ("sid", False)])
def test_win_replace_does_nothing_without_session_or_dir(
    fake_processes, tmp_path, session_id, use_dir
):
    _, terminated = fake_processes
    state_dir = tmp_path if use_dir else None
    assert notify_windows._win_replace_previous_popup(state_dir, session_id) is None
    assert terminated == []
    assert list(tmp_path.iterdir()) == []


def test_win_forget_popup_keeps_newer_record(tmp_path):
    record = tmp_path / "popup-sid.json"
    _write_record(record, notify_windows.os.getpid() + 1, 5)  # 新しい窓が上書きした
    notify_windows._win_forget_popup(record)
    assert record.exists()

    _write_record(record, notify_windows.os.getpid(), 5)
    notify_windows._win_forget_popup(record)
    assert not record.exists()
    notify_windows._win_forget_popup(None)  # 何もしない


# ---------------------------------------------------------------------------
# macOS バックエンド（subprocess を差し替え、渡る引数だけを見る）
# ---------------------------------------------------------------------------


class FakeRun:
    """`subprocess.run` の代わり。argv を記録し、プログラム名ごとの終了コードを返す。"""

    def __init__(self, codes: dict[str, int] | None = None):
        self.calls: list[list[str]] = []
        self.codes = codes or {}

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        code = self.codes.get(Path(argv[0]).name, 0)
        return subprocess.CompletedProcess(argv, code, stdout="", stderr="err" if code else "")


@pytest.fixture
def helper_app(tmp_path):
    app = tmp_path / "ClaudeNotify.app"
    binary = app / "Contents" / "MacOS" / "ClaudeNotify"
    binary.parent.mkdir(parents=True)
    binary.write_text("")
    return app


@pytest.fixture
def fake_run(monkeypatch):
    def install(**codes):
        fake = FakeRun(codes)
        monkeypatch.setattr(notify_macos.subprocess, "run", fake)
        return fake

    return install


def test_mac_post_uses_helper_with_id(fake_run, helper_app):
    fake = fake_run()
    result = notify_macos._mac_post(
        "T", "~/w", "B", sound="Glass", notification_id="sid", helper_app=helper_app
    )
    assert result == {"ok": True, "mode": "helper"}
    (argv,) = fake.calls
    assert argv == [
        str(helper_app / "Contents" / "MacOS" / "ClaudeNotify"),
        *("post", "--id", "sid", "--title", "T", "--subtitle", "~/w", "--body", "B"),
        *("--sound", "Glass"),
    ]


def test_mac_post_falls_back_to_osascript_without_helper(fake_run, tmp_path):
    fake = fake_run()
    result = notify_macos._mac_post(
        "T", "S", "B", notification_id="sid", helper_app=tmp_path / "Missing.app"
    )
    assert result["mode"] == "osascript"
    assert result["helper"]["mode"] == "helper_missing"
    (argv,) = fake.calls
    assert argv[:2] == ["osascript", "-e"]
    # 値は argv で渡す（スクリプトに埋め込まない）
    assert argv[3:] == ["T", "S", "B", ""]


@pytest.mark.parametrize("code", [1, 2])
def test_mac_post_falls_back_when_helper_fails(fake_run, helper_app, code):
    fake = fake_run(ClaudeNotify=code)
    result = notify_macos._mac_post("T", "S", "B", notification_id="sid", helper_app=helper_app)
    assert result["mode"] == "osascript"
    assert result["helper"]["mode"] == "helper_failed"
    assert [Path(argv[0]).name for argv in fake.calls] == ["ClaudeNotify", "osascript"]


def test_mac_post_does_nothing_when_denied(fake_run, helper_app):
    fake = fake_run(ClaudeNotify=3)
    result = notify_macos._mac_post("T", "S", "B", notification_id="sid", helper_app=helper_app)
    assert result["mode"] == "helper_denied"
    assert result["ok"] is False
    assert len(fake.calls) == 1


def test_mac_post_without_id_skips_helper(fake_run, helper_app):
    fake = fake_run()
    assert notify_macos._mac_post("T", "S", "B", helper_app=helper_app)["mode"] == "osascript"
    assert [argv[0] for argv in fake.calls] == ["osascript"]


def test_mac_post_reports_osascript_failure(fake_run):
    fake_run(osascript=1)
    result = notify_macos._mac_post("T", "S", "B")
    assert result["ok"] is False
    assert result["mode"] == "osascript_failed"


def test_mac_helper_timeout_is_reported(monkeypatch, helper_app):
    def slow(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    monkeypatch.setattr(notify_macos.subprocess, "run", slow)
    result = notify_macos._mac_remove("sid", helper_app=helper_app, timeout=2)
    assert result == {"ok": False, "mode": "helper_timeout", "detail": "2s"}


def test_mac_post_passes_timeout_to_helper_and_osascript(monkeypatch, helper_app):
    seen = []

    def run(argv, **kwargs):
        seen.append((Path(argv[0]).name, kwargs["timeout"]))
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="err")

    monkeypatch.setattr(notify_macos.subprocess, "run", run)
    notify_macos._mac_post("T", "S", "B", notification_id="sid", helper_app=helper_app, timeout=2)
    notify_macos._mac_post("T", "S", "B")
    assert seen == [
        ("ClaudeNotify", 2),
        ("osascript", 2),
        ("osascript", notify_macos._MAC_TIMEOUT_SECONDS),
    ]


def test_mac_remove(fake_run, helper_app):
    fake = fake_run()
    assert notify_macos._mac_remove("", helper_app=helper_app) == {"ok": False, "mode": "no_id"}
    assert notify_macos._mac_remove("sid", helper_app=helper_app) == {"ok": True, "mode": "helper"}
    assert fake.calls[0][1:] == ["remove", "--id", "sid"]


def test_mac_play_sound_detaches_afplay(monkeypatch, tmp_path):
    spawned = []
    monkeypatch.setattr(
        notify_macos.subprocess, "Popen", lambda argv, **kwargs: spawned.append((argv, kwargs))
    )
    wav = tmp_path / "alert.wav"
    assert notify_macos._mac_play_sound(wav) == {"ok": True, "mode": "afplay", "path": str(wav)}
    assert notify_macos._mac_play_sound(None)["path"] == str(notify_macos._MAC_DEFAULT_SOUND)
    (argv, kwargs), _ = spawned
    assert argv == ["afplay", str(wav)]
    assert kwargs["start_new_session"] is True


def test_mac_spawn_popup_posts_without_sound(monkeypatch, helper_app):
    posted = []
    monkeypatch.setattr(
        notify_macos, "_mac_post", lambda *args, **kwargs: posted.append((args, kwargs)) or {}
    )
    notify_macos._mac_spawn_popup(
        "line1\n  line2",
        300,
        "proj",
        Path("x.py"),
        "--popup",
        subtitle="~/w",
        notification_id="sid",
        helper_app=helper_app,
    )
    ((args, kwargs),) = posted
    assert args == ("proj", "~/w", "line1 line2")
    assert kwargs == {"notification_id": "sid", "helper_app": helper_app}


def test_mac_spawn_popup_ignores_windows_only_arguments(monkeypatch, helper_app, tmp_path):
    posted = []
    monkeypatch.setattr(
        notify_macos, "_mac_post", lambda *args, **kwargs: posted.append((args, kwargs)) or {}
    )
    notify_macos._mac_spawn_popup(
        "t", 300, "proj", Path("x.py"), "--popup", session_id="sid", state_dir=tmp_path
    )
    assert len(posted) == 1


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_post_and_remove_unsupported_outside_macos_and_wsl(monkeypatch, platform):
    monkeypatch.setattr(notify.sys, "platform", platform)
    expected = {"ok": False, "mode": "unsupported", "detail": f"platform={platform}"}
    assert notify.notify_post("T", "S", "B", notification_id="sid") == expected
    assert notify.notify_remove("sid") == expected


def test_notify_post_truncates_body_and_passes_sound(monkeypatch, fake_run, helper_app):
    monkeypatch.setattr(notify.sys, "platform", "darwin")
    fake = fake_run()
    result = notify.notify_post(
        "T", "S", "a\n  b" + "x" * 200, sound="Hero", notification_id="sid", helper_app=helper_app
    )
    assert result == {"ok": True, "mode": "helper"}
    argv = fake.calls[0]
    body = argv[argv.index("--body") + 1]
    assert body.startswith("a b") and body.endswith("…") and len(body) == 121
    assert argv[argv.index("--sound") + 1] == "Hero"


def test_notify_remove_passes_timeout(monkeypatch, helper_app):
    seen = []
    monkeypatch.setattr(notify.sys, "platform", "darwin")
    monkeypatch.setitem(
        notify._REMOVE_BACKENDS,
        "darwin",
        lambda nid, **kwargs: seen.append((nid, kwargs)) or {"ok": True},
    )
    notify.notify_remove("sid", helper_app=helper_app)
    notify.notify_remove("sid", helper_app=helper_app, timeout=2)
    assert seen == [
        ("sid", {"helper_app": helper_app}),
        ("sid", {"helper_app": helper_app, "timeout": 2}),
    ]


def test_notify_post_passes_timeout_only_when_given(monkeypatch):
    seen = []
    monkeypatch.setattr(notify.sys, "platform", "darwin")
    monkeypatch.setitem(
        notify._POST_BACKENDS,
        "darwin",
        lambda *args, **kwargs: seen.append(kwargs.get("timeout")) or {"ok": True},
    )
    notify.notify_post("T", "S", "B", notification_id="sid")
    notify.notify_post("T", "S", "B", notification_id="sid", timeout=2)
    assert seen == [None, 2]


def test_notify_post_and_remove_swallow_exceptions(monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(notify.sys, "platform", "darwin")
    monkeypatch.setitem(notify._POST_BACKENDS, "darwin", boom)
    monkeypatch.setitem(notify._REMOVE_BACKENDS, "darwin", boom)
    assert notify.notify_post("T", "S", "B")["mode"] == "error"
    assert notify.notify_remove("sid")["mode"] == "error"


def test_mac_helper_app_default_location():
    app = notify.mac_helper_app("ClaudeNotify")
    assert app.name == "ClaudeNotify.app"
    assert app.is_absolute()


# ---------------------------------------------------------------------------
# 文字列の整形
# ---------------------------------------------------------------------------


def test_truncate_body_collapses_whitespace_and_limits_length():
    assert notify.truncate_body("a\n  b\tc") == "a b c"
    assert notify.truncate_body("x" * 130) == "x" * 120 + "…"
    assert notify.truncate_body("x" * 120) == "x" * 120


@pytest.mark.parametrize(
    ("cwd", "expected"),
    [
        ("/Users/me/C/AI", "✅ 完了 [AI]"),
        ("/Users/me/C/AI/", "✅ 完了 [AI]"),
        ("/", "✅ 完了 [/]"),
        ("", "✅ 完了 [.]"),
    ],
)
def test_format_title(cwd, expected):
    assert notify.format_title("✅ 完了", cwd) == expected


def test_shorten_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Windows の expanduser は USERPROFILE を見る
    assert notify.shorten_home(str(tmp_path / "w")) == "~/w"
    assert notify.shorten_home(str(tmp_path)) == "~"
    assert notify.shorten_home(str(tmp_path) + "x") == str(tmp_path) + "x"
    assert notify.shorten_home("") == ""


# ---------------------------------------------------------------------------
# プロジェクト名
# ---------------------------------------------------------------------------


def test_project_title_prefers_given_dir():
    assert notify.resolve_project_title("/work/my-project") == "my-project"


def test_project_title_falls_back_to_git(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.chdir(repo / "sub")
    assert notify.resolve_project_title("  ") == "repo"


def test_project_title_falls_back_to_marker_then_unknown(tmp_path, monkeypatch):
    def no_git(*_args, **_kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(notify_project.subprocess, "run", no_git)
    hooks = tmp_path / "proj" / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    anchor = hooks / "stop_alert.py"
    assert notify.resolve_project_title(None, anchor=anchor, marker=".claude") == "proj"
    assert notify.resolve_project_title(None, anchor=anchor) == notify.UNKNOWN_PROJECT_TITLE


# ---------------------------------------------------------------------------
# WSL
# ---------------------------------------------------------------------------


def test_platform_key_distinguishes_wsl(monkeypatch):
    monkeypatch.setattr(notify.sys, "platform", "linux")
    assert notify._platform_key() == "linux"
    monkeypatch.setattr(notify, "_wsl_interop_available", lambda: True)
    assert notify._platform_key() == "wsl"
    # interop の印があっても linux 以外ではそのまま
    monkeypatch.setattr(notify.sys, "platform", "win32")
    assert notify._platform_key() == "win32"


def test_wsl_dispatches_to_wsl_backends(monkeypatch):
    monkeypatch.setattr(notify.sys, "platform", "linux")
    monkeypatch.setattr(notify, "_wsl_interop_available", lambda: True)
    calls = []
    monkeypatch.setitem(
        notify._SOUND_BACKENDS, "wsl", lambda path: calls.append(path) or {"ok": True}
    )
    assert notify.notify_sound(None) == {"ok": True}
    assert notify.notify_sound(None, enabled=False) == {"ok": False, "mode": "disabled"}
    assert calls == [None]
    # 抑止のボタンを持たないので抑止なし
    assert notify.notify_suppression(Path("."), "sid") == {"snooze": None, "mute": None}
    # post は本文を整形して WSL のバックエンドへ、remove は timeout を渡す
    posted, removed = [], []
    monkeypatch.setitem(
        notify._POST_BACKENDS, "wsl", lambda *a, **k: posted.append((a, k)) or {"ok": True}
    )
    monkeypatch.setitem(
        notify._REMOVE_BACKENDS, "wsl", lambda *a, **k: removed.append((a, k)) or {"ok": True}
    )
    assert notify.notify_post("T", "S", "a\n  b", sound="Glass", notification_id="sid") == {
        "ok": True
    }
    assert posted == [
        (("T", "S", "a b"), {"sound": "Glass", "notification_id": "sid", "helper_app": None})
    ]
    assert notify.notify_remove("sid", timeout=2) == {"ok": True}
    assert removed == [(("sid",), {"helper_app": None, "timeout": 2})]


def test_wsl_interop_available_checks_markers(monkeypatch, tmp_path):
    marker = tmp_path / "WSLInterop-late"
    monkeypatch.setattr(notify_wsl, "_WSL_INTEROP_MARKERS", (tmp_path / "WSLInterop", marker))
    assert notify_wsl._wsl_interop_available() is False
    marker.write_text("enabled", encoding="utf-8")
    assert notify_wsl._wsl_interop_available() is True


def _decode_command(argv):
    import base64

    assert argv[:4] == ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand"]
    return base64.b64decode(argv[4]).decode("utf-16-le")


def _b64(value):
    import base64

    return base64.b64encode(value.encode("utf-8")).decode("ascii")


@pytest.fixture
def fake_powershell(monkeypatch):
    spawned = []
    monkeypatch.setattr(notify_wsl, "_wsl_powershell", lambda: "powershell.exe")
    monkeypatch.setattr(
        notify_wsl.subprocess, "Popen", lambda argv, **kwargs: spawned.append((argv, kwargs))
    )
    return spawned


def test_wsl_play_sound_converts_path_and_detaches(fake_powershell, monkeypatch, tmp_path):
    monkeypatch.setattr(notify_wsl, "_wsl_windows_path", lambda path: r"\\wsl.localhost\x\a.wav")
    result = notify_wsl._wsl_play_sound(tmp_path / "a.wav")
    assert result == {"ok": True, "mode": "powershell", "path": r"\\wsl.localhost\x\a.wav"}
    ((argv, kwargs),) = fake_powershell
    assert _b64(r"\\wsl.localhost\x\a.wav") in _decode_command(argv)
    assert kwargs["start_new_session"] is True
    assert kwargs["stdout"] is subprocess.DEVNULL


def test_wsl_play_sound_falls_back_to_default_when_wslpath_fails(fake_powershell, monkeypatch):
    monkeypatch.setattr(notify_wsl, "_wsl_windows_path", lambda path: None)
    result = notify_wsl._wsl_play_sound(Path("a.wav"))
    assert result["ok"] is True and result["path"] is None
    assert "wslpath failed" in result["detail"]
    assert notify_wsl._wsl_play_sound(None) == {"ok": True, "mode": "powershell", "path": None}
    for argv, _ in fake_powershell:
        script = _decode_command(argv)
        assert "$path = D ''" in script
        # Asterisk が未割り当て（サウンドスキーム「なし」など）なら Windows 版と同じくトーン
        assert "SystemAsterisk" in script and "[Console]::Beep(880, 300)" in script


def test_wsl_powershell_missing(monkeypatch):
    monkeypatch.setattr(notify_wsl, "_wsl_powershell", lambda: None)
    expected = {"ok": False, "mode": "powershell_missing"}
    assert notify_wsl._wsl_play_sound(None) == expected
    assert notify_wsl._wsl_spawn_popup("t", 1, "p", Path("x.py"), "--popup") == expected


def test_wsl_spawn_popup_embeds_values_as_base64(fake_powershell):
    result = notify_wsl._wsl_spawn_popup(
        "line1\n  it\u2019s 'q'",
        300,
        "proj [x]",
        Path("x.py"),
        "--popup",
        subtitle="~/w",
        notification_id="s" * 80,
        helper_app=Path("A.app"),
        session_id="sid",
        state_dir=Path("."),
    )
    assert result == {"ok": True, "mode": "toast"}
    ((argv, _),) = fake_powershell
    script = _decode_command(argv)
    assert _b64("proj [x]") in script
    assert _b64("line1 it\u2019s 'q'") in script  # truncate_body で空白を潰す
    assert _b64("~/w") in script
    assert _b64("s" * 64) in script  # Tag は 64 文字まで
    assert "$seconds = 300" in script
    assert '<toast duration="long">' in script and '<audio silent="true"/>' in script
    # 値は base64 でしか入らない（引用符が生で埋め込まれない）
    assert "it\u2019s" not in script and "'q'" not in script


def test_wsl_post_shows_tagged_toast_without_expiry(fake_powershell):
    result = notify_wsl._wsl_post(
        "❓ 質問 [x]",
        "~/w",
        "it\u2019s 'q'",
        sound="Glass",
        notification_id="s" * 80,
        helper_app=Path("A.app"),
    )
    assert result == {"ok": True, "mode": "toast"}
    ((argv, kwargs),) = fake_powershell
    script = _decode_command(argv)
    assert _b64("❓ 質問 [x]") in script and _b64("~/w") in script
    assert _b64("it\u2019s 'q'") in script and "'q'" not in script
    assert _b64("s" * 64) in script and "$toast.Group = 'agent-tooling'" in script
    assert "$seconds = 0" in script  # 消すまで残す
    assert "ms-winsoundevent:Notification.Default" in script
    assert kwargs["start_new_session"] is True


def test_wsl_post_without_sound_is_silent(fake_powershell):
    notify_wsl._wsl_post("T", "S", "B", notification_id="sid")
    ((argv, _),) = fake_powershell
    assert '<audio silent="true"/>' in _decode_command(argv)


def test_wsl_remove_uses_history_with_same_tag_and_group(fake_powershell):
    assert notify_wsl._wsl_remove("s" * 80, timeout=2) == {"ok": True, "mode": "toast_remove"}
    ((argv, _),) = fake_powershell
    script = _decode_command(argv)
    assert "History.Remove((D '" + _b64("s" * 64) + "'), 'agent-tooling'," in script
    assert _b64(notify_wsl._WSL_TOAST_APP_ID) in script


def test_wsl_remove_without_id_does_nothing(fake_powershell):
    assert notify_wsl._wsl_remove("") == {"ok": False, "mode": "no_id"}
    assert fake_powershell == []


def test_wsl_post_and_remove_report_missing_powershell(monkeypatch):
    monkeypatch.setattr(notify_wsl, "_wsl_powershell", lambda: None)
    expected = {"ok": False, "mode": "powershell_missing"}
    assert notify_wsl._wsl_post("T", "S", "B", notification_id="sid") == expected
    assert notify_wsl._wsl_remove("sid") == expected


def test_wsl_windows_path_uses_wslpath(monkeypatch, tmp_path):
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="C:\\a.wav\n", stderr="")

    monkeypatch.setattr(notify_wsl.subprocess, "run", fake_run)
    assert notify_wsl._wsl_windows_path(tmp_path / "a.wav") == "C:\\a.wav"
    assert calls == [["wslpath", "-w", str(tmp_path / "a.wav")]]

    monkeypatch.setattr(
        notify_wsl.subprocess,
        "run",
        lambda argv, **kwargs: subprocess.CompletedProcess(argv, 1, stdout="", stderr="x"),
    )
    assert notify_wsl._wsl_windows_path(tmp_path / "a.wav") is None
