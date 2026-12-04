#!/usr/bin/env python3
"""Stop hook that plays an alert sound and shows a visual notification when
Claude finishes a turn.

- Windows: plays `alert.wav` next to the installed hook if present (or the
  path in `STOP_ALERT_SOUND`); otherwise falls back to a system beep. Also
  spawns a detached, auto-closing tkinter popup (bottom-right, always-on-top)
  that runs in a child process re-executing this same file with `--popup`.
  The popup is a normal window (minimize to the taskbar, resize, maximize)
  that does not steal focus, replaces the previous popup of the same session,
  and offers snooze / mute buttons honored by the next alerts.
- macOS: plays the same sound file (or a system sound) with `afplay` without
  waiting, and posts a Notification Center notification (title = project,
  subtitle = cwd). With the ClaudeNotify helper .app built
  (`just --justfile agent-compat/hooks/agent-tooling/justfile notify-helper-mac`),
  the notification is keyed by `session_id` so each session keeps only its
  latest one; otherwise it falls back to `osascript`.
- WSL (with interop): plays the sound and shows a Windows toast notification
  through `powershell.exe`, detached (no snooze / mute buttons).
- Other OSes: does nothing (`unsupported`).

Never blocks the stop (always exits 0). Honors `stop_hook_active` to avoid
Stop-hook re-entry loops even though this hook does not block.

手動確認（配置済みファイルに対して実行する）:
- `python stop_alert.py --sound` 音だけ鳴らして結果を表示する（0=成功、1=失敗）
- `python stop_alert.py --popup "テスト" 5 my-project` ポップアップをその場で表示する
- `python stop_alert.py --popup "テスト" 60 my-project test-session "%LOCALAPPDATA%\\agent-tooling\\notify"`
  置き換え・スヌーズ／消音のボタンも含めて確認する（同じ session_id で 2 回実行すると古い窓が閉じる）
"""

"""
環境変数（省略可）:
- `STOP_ALERT_SOUND`         再生する音ファイルの絶対／相対パス（Windows は WAV のみ）。未設定なら
                              配置先ディレクトリの `alert.wav` を探し、無ければシステムの音
                              （Windows はビープ、macOS は Glass）。
- `STOP_ALERT_SOUND_ENABLED` 音そのものを鳴らすかどうか（true/false等）。未設定なら true。
                              false にするとポップアップ通知のみになる。
- `STOP_ALERT_POPUP`         ポップアップ通知を出すかどうか（true/false等）。未設定なら true。
                              macOS では通知センター、WSL では Windows のトースト通知を出すかどうか。
- `STOP_ALERT_POPUP_SECONDS` ポップアップが自動で閉じるまでの秒数。未設定なら 300。
                              macOS では使わない（表示時間は通知センターの設定に従う）。WSL では
                              トーストが通知センターから消えるまでの秒数。
- `STOP_ALERT_POPUP_TEXT`    ポップアップに表示するメッセージ。未設定なら既定文言。
- `STOP_ALERT_STATE_DIR`     Windows のポップアップの状態（同じセッションの古い窓の置き換え用の記録と、
                              ボタンで選んだスヌーズ・消音の `state.json`）を置くディレクトリ。未設定なら `%LOCALAPPDATA%\\agent-tooling\\notify`。
- `HOOK_LOG`                 このフックの「デバッグログ」を配置先ディレクトリの`logs/stop_alert/`
                              に書き出すかどうか（true/false等）。フック自体の有効/無効ではない
                              （そちらは登録の有無で決まる）。
                              未設定ならスクリプト先頭の`ENABLE_HOOK_LOG`に従う。
                              配置先ディレクトリの`.env`に設定されていればそちらが優先。
"""
import json
import os
import sys
from pathlib import Path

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

from .common.hook_log import is_log_enabled, resolve_bool_flag
from .common.paths import hook_dir
from .common.runtime import configure_utf8_stdio, make_finish

# Debug-log ON/OFF only (writes to logs/stop_alert/ next to this hook) --
# NOT whether this hook itself runs (that's whether it is registered).
# HOOK_LOG in the `.env` next to this hook, if set, overrides this default.
ENABLE_HOOK_LOG = False

SCRIPT_NAME = os.path.splitext(os.path.basename(__file__))[0]


SOUND_FLAG = "--sound"
POPUP_FLAG = "--popup"
APP_NAME = "Claude Code"
# macOS の通知ヘルパー（`notify-helper-mac claude` でビルドする .app の名前）
MAC_HELPER_NAME = "ClaudeNotify"
DEFAULT_SOUND_NAME = "alert.wav"
DEFAULT_POPUP_TEXT = "Claude Codeの応答が完了しました"
DEFAULT_POPUP_SECONDS = 300.0


def resolve_sound_path() -> Path | None:
    """再生する WAV: `STOP_ALERT_SOUND` → 配置先の `alert.wav` → 無ければ None（既定音）。"""
    env_path = os.environ.get("STOP_ALERT_SOUND", "").strip()
    if env_path:
        candidate = Path(env_path)
        if candidate.is_file():
            return candidate

    default = hook_dir() / DEFAULT_SOUND_NAME
    if default.is_file():
        return default
    return None


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _project_title() -> str:
    """`CLAUDE_PROJECT_DIR` → git → この配置ファイルから上の `.claude` → "unknown"。"""
    return resolve_project_title(
        os.environ.get("CLAUDE_PROJECT_DIR"), anchor=Path(__file__), marker=".claude"
    )


def play_alert(*, suppressed: bool = False) -> dict:
    """アラート音を鳴らす（`STOP_ALERT_SOUND_ENABLED`・`STOP_ALERT_SOUND` を解決して渡す）。

    `suppressed` はポップアップで選んだスヌーズ・消音が効いているとき True（鳴らさない）。
    """
    enabled = resolve_bool_flag("STOP_ALERT_SOUND_ENABLED", True) and not suppressed
    return notify_sound(resolve_sound_path(), enabled=enabled)


def show_popup(
    text: str | None = None,
    seconds: float | None = None,
    *,
    session_id: str = "",
    cwd: str = "",
    suppressed: bool = False,
) -> dict:
    """視覚通知を出す（`STOP_ALERT_POPUP*` を解決して渡す）。

    Windows は別プロセスのポップアップ。macOS は通知センターで、`session_id` を
    identifier にして同じセッションの通知を置き換え、サブタイトルに `cwd` を出す。
    `suppressed` はスヌーズが効いているとき True（出さない）。
    """
    message = text or os.environ.get("STOP_ALERT_POPUP_TEXT", "").strip() or DEFAULT_POPUP_TEXT
    duration = (
        seconds
        if seconds is not None
        else _env_float("STOP_ALERT_POPUP_SECONDS", DEFAULT_POPUP_SECONDS)
    )
    return notify_popup(
        message,
        duration,
        _project_title(),
        # インライン化後は notify/ のファイルが無いので、実行中のこのフックを再実行させる
        entry_script=Path(sys.argv[0]),
        popup_flag=POPUP_FLAG,
        enabled=resolve_bool_flag("STOP_ALERT_POPUP", True) and not suppressed,
        subtitle=shorten_home(cwd or os.getcwd()),
        notification_id=session_id,
        helper_app=mac_helper_app(MAC_HELPER_NAME),
        session_id=session_id,
        state_dir=resolve_state_dir(),
    )


def resolve_state_dir() -> Path | None:
    """通知の状態を置くディレクトリ: `STOP_ALERT_STATE_DIR` → `%LOCALAPPDATA%\\agent-tooling\\notify`。"""
    env_dir = os.environ.get("STOP_ALERT_STATE_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return notify_state_dir(os.environ.get("LOCALAPPDATA"))


def run_popup_window(argv: list[str]) -> None:
    """`--popup` 付きで起動された子プロセスの本体。

    argv は `[text, seconds, project, session_id, state_dir]`（後ろから省略可、空文字は未指定）。
    """
    text = argv[0] if len(argv) > 0 else DEFAULT_POPUP_TEXT
    seconds = float(argv[1]) if len(argv) > 1 else DEFAULT_POPUP_SECONDS
    project = argv[2] if len(argv) > 2 else _project_title()
    session_id = argv[3] if len(argv) > 3 else ""
    state_dir = Path(argv[4]) if len(argv) > 4 and argv[4] else None
    run_notify_popup(text, seconds, project, APP_NAME, session_id=session_id, state_dir=state_dir)


def main():
    if sys.argv[1:2] == [POPUP_FLAG]:
        run_popup_window(sys.argv[2:])
        return
    if sys.argv[1:2] == [SOUND_FLAG]:
        result = play_alert()
        print(result)
        sys.exit(0 if result.get("ok") else 1)

    configure_utf8_stdio()

    log_enabled = is_log_enabled(ENABLE_HOOK_LOG)
    log = {}
    finish = make_finish(SCRIPT_NAME, log, log_enabled)

    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        # stdin が空／壊れていても音だけは鳴らす（手動テストやパイプ漏れ対策）
        payload = {}
        log["stdin"] = "unparsable"

    # Stop フックが自分自身を再トリガーしている最中は何もしない（無限ループ回避）
    if payload.get("stop_hook_active"):
        finish(0, reason="stop_hook_active, skipped")

    session_id = str(payload.get("session_id") or "")
    # ポップアップのボタンで選んだ抑止（Windows だけ）。スヌーズ＝音も窓も、消音＝音だけ止める
    suppression = notify_suppression(resolve_state_dir(), session_id)
    sound_result = play_alert(suppressed=bool(suppression["snooze"] or suppression["mute"]))
    popup_result = show_popup(
        session_id=session_id,
        cwd=str(payload.get("cwd") or ""),
        suppressed=bool(suppression["snooze"]),
    )
    finish(
        0,
        reason="played",
        sound=sound_result,
        popup=popup_result,
        suppressed=suppression_reason(suppression),
    )


if __name__ == "__main__":
    main()
