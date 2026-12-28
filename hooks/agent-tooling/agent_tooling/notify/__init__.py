"""端末種別ごとの通知（音・視覚通知）。フック本体ではない。

フックの本体（`hooks/scenarios/stop_alert/body.py` など）から呼ぶ共通処理。
`_platform_key()`（`sys.platform`。interop が有効な WSL だけ `wsl`）で下の表から
バックエンドを選び、表に無い OS では
`{"ok": False, "mode": "unsupported"}` を返すだけにする。

約束事（詳細は同じディレクトリの AGENTS.md）:
- 環境変数・`.env`・`hook_dir()` を読まない。設定値は引数で受け取る
- 例外を外に出さない。stdout に書かない
- 結果は `ok`／`mode`（／`detail`）を持つ dict で返す（ログ・テスト用）
"""

from __future__ import annotations

import sys
from pathlib import Path

from .macos import _mac_helper_app, _mac_play_sound, _mac_post, _mac_remove, _mac_spawn_popup
from .project import UNKNOWN_PROJECT_TITLE as UNKNOWN_PROJECT_TITLE
from .project import resolve_project_title as resolve_project_title
from .text import format_title as format_title
from .text import shorten_home as shorten_home
from .state import _state_check
from .text import truncate_body as truncate_body
from .windows import _win_play_sound, _win_run_popup, _win_spawn_popup
from .wsl import _wsl_interop_available, _wsl_play_sound, _wsl_post, _wsl_remove, _wsl_spawn_popup

# OS ごとのバックエンド（キーは `_platform_key()`）。OS を足すときはモジュールを足してここに 1 行ずつ足す。
# `_SOUND_BACKENDS` と `_POPUP_SPAWNERS` の OS 集合は揃える。`_POPUP_WINDOWS` は
# 視覚通知を子プロセスで描く OS（Windows）だけが持つ。
_SOUND_BACKENDS = {"win32": _win_play_sound, "darwin": _mac_play_sound, "wsl": _wsl_play_sound}
_POPUP_SPAWNERS = {"win32": _win_spawn_popup, "darwin": _mac_spawn_popup, "wsl": _wsl_spawn_popup}
_POPUP_WINDOWS = {"win32": _win_run_popup}
# identifier 付きで出す・消す（同じ id の通知を置き換え・削除できる）。後から消せる仕組みを
# 持つ OS だけが持つ（macOS の通知センター、WSL のトーストの Tag）。Windows のポップアップは
# 別プロセスで後から消せないので載せない。`_POST_BACKENDS` と `_REMOVE_BACKENDS` の OS 集合は揃える。
_POST_BACKENDS = {"darwin": _mac_post, "wsl": _wsl_post}
_REMOVE_BACKENDS = {"darwin": _mac_remove, "wsl": _wsl_remove}


def _platform_key() -> str:
    """バックエンドの表を引くキー。`sys.platform`、ただし interop が有効な WSL は `wsl`。"""
    if sys.platform == "linux" and _wsl_interop_available():
        return "wsl"
    return sys.platform


def _unsupported() -> dict:
    return {"ok": False, "mode": "unsupported", "detail": f"platform={sys.platform}"}


def notify_sound(sound_path: Path | None, *, enabled: bool = True) -> dict:
    """通知音を鳴らす。`sound_path` は再生するファイル（無ければ OS の既定音）。

    Windows は再生が終わるまで待つ（WAV のみ）。macOS は afplay を、WSL は Windows 側の
    `powershell.exe` を切り離して待たない。
    """
    backend = _SOUND_BACKENDS.get(_platform_key())
    if backend is None:
        return _unsupported()
    if not enabled:
        return {"ok": False, "mode": "disabled"}
    try:
        return backend(sound_path)
    except Exception as exc:
        return {"ok": False, "mode": "error", "detail": str(exc)}


def notify_popup(
    text: str,
    seconds: float,
    project: str,
    *,
    entry_script: Path,
    popup_flag: str,
    enabled: bool = True,
    subtitle: str = "",
    notification_id: str = "",
    helper_app: Path | None = None,
    session_id: str = "",
    state_dir: Path | None = None,
) -> dict:
    """視覚通知を出す（呼び出し元を長くブロックしない）。

    - Windows: `entry_script`（実行中のフック。インライン化後は `sys.argv[0]`）を
      `popup_flag text seconds project session_id state_dir` 付きの別プロセスで再実行する。
      子プロセス側は呼び出し元のエントリが argv を分岐して `run_notify_popup()` を呼ぶ。
      同じ `session_id` の古い窓は、`state_dir`（`notify_state_dir()`）に残した記録を
      使って閉じてから出す。`subtitle`・`notification_id`・`helper_app` は使わない
    - macOS: 通知センターへ同期で出す（タイトル=`project`、サブタイトル=`subtitle`、
      本文=`text` を整形したもの）。`notification_id` が同じ通知は置き換わる。
      `helper_app` は通知ヘルパー `<Name>.app`（`mac_helper_app()`）。
      `seconds`・`session_id`・`state_dir` は使わない
    - WSL: Windows のトースト通知を `powershell.exe` で出す（切り離して待たない）。
      タイトル=`project`、本文=`text`、下段=`subtitle`。`notification_id` が同じ通知は置き換わり、
      `seconds` 後に通知センターから消える。`entry_script`・`helper_app`・`session_id`・`state_dir` は使わない
    """
    backend = _POPUP_SPAWNERS.get(_platform_key())
    if backend is None:
        return _unsupported()
    if not enabled:
        return {"ok": False, "mode": "disabled"}
    try:
        return backend(
            text,
            seconds,
            project,
            entry_script,
            popup_flag,
            subtitle=subtitle,
            notification_id=notification_id,
            helper_app=helper_app,
            session_id=session_id,
            state_dir=state_dir,
        )
    except Exception as exc:
        return {"ok": False, "mode": "spawn_failed", "detail": str(exc)}


def run_notify_popup(
    text: str,
    seconds: float,
    project: str,
    app_name: str,
    *,
    session_id: str = "",
    state_dir: Path | None = None,
) -> None:
    """`notify_popup()` が起動した子プロセスの本体。ウィンドウを閉じるまで戻らない。

    手で実行したときに見えるよう、窓の例外はそのまま出す（子プロセスの出力は捨てている）。
    """
    backend = _POPUP_WINDOWS.get(_platform_key())
    if backend is not None:
        backend(text, seconds, project, app_name, session_id=session_id, state_dir=state_dir)


def notify_state_dir(local_app_data: str | None) -> Path | None:
    """通知の状態ファイルを置く既定のディレクトリ（`<LOCALAPPDATA>/agent-tooling/notify`）。

    `local_app_data` は呼び出し元が環境変数から読んで渡す。空なら None（置き換え等をしない）。
    フックの配置先（プロジェクト・グローバル、Claude・Kilo）によらず 1 つで済ませる。
    """
    if not local_app_data or not local_app_data.strip():
        return None
    return Path(local_app_data.strip()) / "agent-tooling" / "notify"


def notify_suppression(state_dir: Path | None, session_id: str = "") -> dict:
    """今効いている抑止（ポップアップのボタンで選んだスヌーズ・消音）。

    戻り値は `{"snooze": {"scope": "global"|"session", "until": <epoch 秒>} | None,
    "mute": 同じ形 | None}`。スヌーズは音も窓も、消音は音だけを止める合図で、
    `notify_sound`／`notify_popup` の `enabled` への合成はフックの本体が行う。
    抑止のボタンを持つ OS（`_POPUP_WINDOWS` にある OS＝Windows）だけで判定し、
    それ以外の OS・`state_dir` が無い・状態ファイルが読めないときは抑止なしを返す。
    """
    none = {"snooze": None, "mute": None}
    if _platform_key() not in _POPUP_WINDOWS or state_dir is None:
        return none
    try:
        return _state_check(state_dir, session_id)
    except Exception:
        return none


def suppression_reason(suppression: dict) -> str:
    """`notify_suppression()` の結果をログ用の 1 語にする（例: `snooze:global,mute:session`）。

    抑止が無ければ空文字。
    """
    return ",".join(
        f"{kind}:{entry['scope']}"
        for kind in ("snooze", "mute")
        if (entry := suppression.get(kind))
    )


def notify_post(
    title: str,
    subtitle: str,
    body: str,
    *,
    sound: str = "",
    notification_id: str = "",
    helper_app: Path | None = None,
    timeout: float | None = None,
) -> dict:
    """identifier 付きの通知を出す（同期。上限付きで、呼び出し元を長くブロックしない）。

    `body` はここで整形する（`truncate_body()`）。`notification_id` が同じ通知は
    置き換わる（空なら置き換えの対象にしない）。`sound` は通知の音の名前（macOS は
    `Glass`・`Hero` などのシステムサウンド名。空なら音なし）。`helper_app` は通知ヘルパー
    `<Name>.app`（`mac_helper_app()`）。`timeout` はヘルパー・osascript それぞれの上限秒数
    （省略時は既定の上限）。対応は macOS と WSL（トースト。待たずに戻る。
    `sound` は名前を問わず、空でなければトーストの既定音）で、それ以外は `unsupported`。
    """
    backend = _POST_BACKENDS.get(_platform_key())
    if backend is None:
        return _unsupported()
    kwargs: dict = {"sound": sound, "notification_id": notification_id, "helper_app": helper_app}
    if timeout is not None:
        kwargs["timeout"] = timeout
    try:
        return backend(title, subtitle, truncate_body(body), **kwargs)
    except Exception as exc:
        return {"ok": False, "mode": "error", "detail": str(exc)}


def notify_remove(
    notification_id: str,
    *,
    helper_app: Path | None = None,
    timeout: float | None = None,
) -> dict:
    """`notification_id` の通知を消す。`timeout` 秒（省略時は既定の上限）で打ち切る。

    id が空なら何もしない（`no_id`）。対応は macOS のヘルパー経由（ヘルパーが無いと消せない。
    `helper_missing`）と WSL（トーストの Tag で消す。待たずに戻り `timeout` は使わない）で、
    それ以外は `unsupported`。
    """
    backend = _REMOVE_BACKENDS.get(_platform_key())
    if backend is None:
        return _unsupported()
    try:
        if timeout is None:
            return backend(notification_id, helper_app=helper_app)
        return backend(notification_id, helper_app=helper_app, timeout=timeout)
    except Exception as exc:
        return {"ok": False, "mode": "error", "detail": str(exc)}


def mac_helper_app(name: str) -> Path:
    """macOS の通知ヘルパー `<name>.app` の既定のパス（存在するとは限らない）。

    ビルドは `just --justfile agent-compat/hooks/agent-tooling/justfile notify-helper-mac`。
    """
    return _mac_helper_app(name)
