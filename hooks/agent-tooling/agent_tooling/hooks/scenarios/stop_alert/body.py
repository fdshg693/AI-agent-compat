"""When the agent has finished its turn, play a sound and show a notification.

How is in ``agent_tooling.notify``: a popup with snooze and mute buttons on Windows, which is
this file started again with ``--popup``; Notification Center on macOS (one per session with
the helper .app of ``just notify-helper-mac``); a toast on WSL. Elsewhere nothing happens.

``notify`` also announces the end of a turn; install only one of the two.

環境変数（省略可。真偽値の 3 つは配置先の `.env` にも書ける）:
- `STOP_ALERT_SOUND`         再生する音ファイル（Windows は WAV のみ）。未設定なら配置先の `alert.wav`、
                             それも無ければシステムの音（Windows はビープ、macOS は Glass）。
- `STOP_ALERT_SOUND_ENABLED` 音を鳴らすか（既定 true）。
- `STOP_ALERT_POPUP`         視覚通知を出すか（既定 true）。
- `STOP_ALERT_POPUP_SECONDS` 通知が消えるまでの秒数（既定 300）。macOS では使わない。
- `STOP_ALERT_POPUP_TEXT`    通知の本文。
- `STOP_ALERT_STATE_DIR`     Windows のポップアップの状態（置き換え用の記録、スヌーズ・消音）の置き場所。
                             既定は `%LOCALAPPDATA%\\agent-tooling\\notify` で、全ツールで共有する。
- `HOOK_LOG`                 結果を配置先の `logs/stop_alert/` に書き出すか（既定 false）。

手動確認（配置したファイルに対して）:
- `python stop_alert.py --sound` 音だけ鳴らして結果を表示する（0=成功、1=失敗）
- `python stop_alert.py --popup "テスト" 60 my-project test-session "%LOCALAPPDATA%\\agent-tooling\\notify"`
  ポップアップをその場で出す。同じ session で 2 回実行すると古い窓が閉じる。引数は後ろから省ける。
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from agent_hook_kit import Command, Hook, Stop

from agent_tooling.hooks.common.hook_log import is_log_enabled, resolve_bool_flag, write_log
from agent_tooling.hooks.common.paths import hook_dir
from agent_tooling.notify import (
    mac_helper_app,
    notify_popup,
    notify_sound,
    notify_state_dir,
    notify_suppression,
    resolve_project_title,
    run_notify_popup,
    shorten_home,
    suppression_reason,
)

POPUP_FLAG = "--popup"
DEFAULT_SECONDS = 300.0


@dataclass(frozen=True)
class AlertSettings:
    app: str
    # The name of the macOS helper .app.
    helper: str
    # The folder the hook is installed under, in the project.
    marker: str
    # Where the project's folder is. None: the session's own folder.
    project_variable: str | None = None


SETTINGS = {
    "claude": AlertSettings("Claude Code", "ClaudeNotify", ".claude", "CLAUDE_PROJECT_DIR"),
    "kilo": AlertSettings("Kilo Code", "KiloNotify", ".kilo"),
}

hook = Hook("stop_alert")


@hook.stop()
def alert(event: Stop) -> None:
    if event.continued or event.subagent == "yes":
        return
    settings = SETTINGS[event.agent]
    session_id = event.session_id or ""
    state_dir = _state_dir()
    # Chosen with the popup's buttons: snooze stops both, mute only the sound.
    suppression = notify_suppression(state_dir, session_id)
    sound = _play(suppressed=bool(suppression["snooze"] or suppression["mute"]))
    popup = notify_popup(
        os.environ.get("STOP_ALERT_POPUP_TEXT", "").strip() or _default_text(settings),
        _seconds(os.environ.get("STOP_ALERT_POPUP_SECONDS", "")),
        _project_title(settings, event.cwd),
        entry_script=Path(sys.argv[0]),
        popup_flag=POPUP_FLAG,
        enabled=resolve_bool_flag("STOP_ALERT_POPUP", True) and not suppression["snooze"],
        subtitle=shorten_home(event.cwd),
        notification_id=session_id,
        helper_app=mac_helper_app(settings.helper),
        session_id=session_id,
        state_dir=state_dir,
    )
    if is_log_enabled(False):
        record = {"session_id": session_id, "sound": sound, "popup": popup}
        write_log(hook.id, {**record, "suppressed": suppression_reason(suppression)})


@hook.command("--sound")
def play_now(command: Command) -> int:
    result = _play()
    print(result)
    return 0 if result.get("ok") else 1


@hook.command(POPUP_FLAG)
def show_window(command: Command) -> None:
    """The popup's own process. Returns when the window is closed."""
    settings = SETTINGS[command.agent]
    text, seconds, project, session_id, state_dir = (*command.args, *[""] * 5)[:5]
    run_notify_popup(
        text or _default_text(settings),
        _seconds(seconds),
        project or _project_title(settings, ""),
        settings.app,
        session_id=session_id,
        state_dir=Path(state_dir) if state_dir else None,
    )


def _play(*, suppressed: bool = False) -> dict:
    enabled = resolve_bool_flag("STOP_ALERT_SOUND_ENABLED", True) and not suppressed
    chosen = os.environ.get("STOP_ALERT_SOUND", "").strip()
    candidates = [Path(chosen)] if chosen else []
    candidates.append(hook_dir() / "alert.wav")
    return notify_sound(
        next((path for path in candidates if path.is_file()), None), enabled=enabled
    )


def _default_text(settings: AlertSettings) -> str:
    return f"{settings.app}の応答が完了しました"


def _seconds(value: str) -> float:
    try:
        return float(value)
    except ValueError:
        return DEFAULT_SECONDS


def _project_title(settings: AlertSettings, cwd: str) -> str:
    variable = settings.project_variable
    folder = os.environ.get(variable) if variable else cwd
    return resolve_project_title(folder, anchor=Path(__file__), marker=settings.marker)


def _state_dir() -> Path | None:
    chosen = os.environ.get("STOP_ALERT_STATE_DIR", "").strip()
    return Path(chosen) if chosen else notify_state_dir(os.environ.get("LOCALAPPDATA"))
