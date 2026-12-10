"""WSL バックエンド: Windows 側の `powershell.exe` で鳴らす音とトースト通知。

インライン化でトップレベル名が平坦化されるため、ここの名前はすべて `_wsl_` で始める。

WSL の Python からは winsound・tkinter で Windows のデスクトップに出せないので、
WSL の interop で `powershell.exe -EncodedCommand …` を切り離して起動する（起動に 0.5〜1 秒
かかるのでフックは待たない）。結果は「起動できた」までで、表示・再生の成否は分からない。

- 判定: `/proc/sys/fs/binfmt_misc/WSLInterop`（または `WSLInterop-late`）があれば WSL。
  環境変数は読まない。interop が無効な WSL は素の Linux と同じく `unsupported`
- 音: WAV は `System.Media.SoundPlayer`（パスは `wslpath -w` で変換。UNC でも読める）、
  無い・失敗なら `SystemSounds.Asterisk`（Asterisk が未割り当てなら Beep のトーン）
- 視覚通知: WinRT のトースト（`duration="long"` で約 25 秒出す）。送信元は PowerShell の AppUserModelId。トーストの音は消す
  （音は `notify_sound` が別に鳴らす）。`notification_id` を Tag にして同じ id を置き換える
- identifier 付きの投稿・削除（`_wsl_post`・`_wsl_remove`、scenario `notify` 用）: 同じトーストを
  Tag=`notification_id` で出し（期限なし。`sound` があればトーストの既定音）、
  `ToastNotificationManager.History.Remove` で消す
- 文字列は UTF-8 の base64 で埋め込み、PowerShell 側で復号する（引用符のエスケープ漏れを避ける）
"""

from __future__ import annotations

import base64
import shutil
import subprocess
import sys
from pathlib import Path

from .text import truncate_body

# interop が有効な WSL にだけあるファイル（新しい WSL は `-late`）
_WSL_INTEROP_MARKERS = (
    Path("/proc/sys/fs/binfmt_misc/WSLInterop"),
    Path("/proc/sys/fs/binfmt_misc/WSLInterop-late"),
)
# Windows の PATH を連結しない設定（`appendWindowsPath = false`）でも見つける
_WSL_POWERSHELL_FALLBACK = Path("/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
# トーストの送信元。登録不要で使える Windows PowerShell の AppUserModelId
_WSL_TOAST_APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
# トーストの Tag の上限（Windows の制約）
_WSL_TOAST_TAG_MAX = 64
_WSL_WSLPATH_TIMEOUT_SECONDS = 5.0

_WSL_DECODE = (
    "function D([string]$s) { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($s)) }\n"
)

# `$path` が空なら既定音。Windows 版（`_win_play_beep_or_tone`）と同じく、Asterisk に音が
# 割り当てられていない（値が空。サウンドスキーム「なし」など）ときは Beep のトーンにする。
# キーや値が無いときはスキームの既定に頼って Asterisk を鳴らす。SystemSounds は非同期なので、
# 鳴り終わるまでプロセスを残す
_WSL_SOUND_SCRIPT = """$path = D '{path}'
try {{
  if (-not $path) {{ throw 'no file' }}
  (New-Object System.Media.SoundPlayer $path).PlaySync()
}} catch {{
  $current = (Get-ItemProperty -LiteralPath 'HKCU:\\AppEvents\\Schemes\\Apps\\.Default\\SystemAsterisk\\.Current' -ErrorAction SilentlyContinue).'(default)'
  if ($null -ne $current -and -not $current.Trim()) {{
    [Console]::Beep(880, 300)
  }} else {{
    [System.Media.SystemSounds]::Asterisk.Play()
    Start-Sleep -Milliseconds 1500
  }}
}}
"""

_WSL_TOAST_SCRIPT = """$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('<toast duration="long"><visual><binding template="ToastGeneric"><text/><text/><text placement="attribution"/></binding></visual>{audio}</toast>')
$nodes = $xml.GetElementsByTagName('text')
$values = @((D '{title}'), (D '{body}'), (D '{subtitle}'))
for ($i = 0; $i -lt 3; $i++) {{ $nodes.Item($i).AppendChild($xml.CreateTextNode($values[$i])) | Out-Null }}
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$tag = D '{tag}'
if ($tag) {{ $toast.Tag = $tag; $toast.Group = 'agent-tooling' }}
$seconds = {seconds}
if ($seconds -gt 0) {{ $toast.ExpirationTime = [DateTimeOffset]::Now.AddSeconds($seconds) }}
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier((D '{app_id}')).Show($toast)
"""


# トーストの音。`notify_popup` は `notify_sound` が別に鳴らすので消す
_WSL_TOAST_SILENT = '<audio silent="true"/>'
_WSL_TOAST_SOUND = '<audio src="ms-winsoundevent:Notification.Default"/>'

_WSL_TOAST_REMOVE_SCRIPT = """$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.UI.Notifications.ToastNotificationManager]::History.Remove((D '{tag}'), 'agent-tooling', (D '{app_id}'))
"""


def _wsl_interop_available() -> bool:
    """interop が有効な WSL か（`sys.platform` は見ない。呼び出し側が linux に限る）。"""
    return any(marker.exists() for marker in _WSL_INTEROP_MARKERS)


def _wsl_b64(value: str) -> str:
    return base64.b64encode(value.encode("utf-8")).decode("ascii")


def _wsl_powershell() -> str | None:
    found = shutil.which("powershell.exe")
    if found:
        return found
    return str(_WSL_POWERSHELL_FALLBACK) if _WSL_POWERSHELL_FALLBACK.is_file() else None


def _wsl_encoded_argv(powershell: str, script: str) -> list[str]:
    encoded = base64.b64encode((_WSL_DECODE + script).encode("utf-16-le")).decode("ascii")
    return [powershell, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


def _wsl_spawn(script: str) -> dict | None:
    """スクリプトを `powershell.exe` で切り離して実行する。起動できなければ結果の dict を返す。"""
    powershell = _wsl_powershell()
    if powershell is None:
        return {"ok": False, "mode": "powershell_missing"}
    kwargs = {"start_new_session": True} if sys.platform != "win32" else {}
    subprocess.Popen(
        _wsl_encoded_argv(powershell, script),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        **kwargs,
    )
    return None


def _wsl_windows_path(path: Path) -> str | None:
    """WSL のパスを Windows から読めるパスにする（`/mnt/c/…` → `C:\\…`、他は UNC）。"""
    try:
        result = subprocess.run(
            ["wslpath", "-w", str(Path(path).absolute())],
            capture_output=True,
            text=True,
            timeout=_WSL_WSLPATH_TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    converted = result.stdout.strip()
    return converted if result.returncode == 0 and converted else None


def _wsl_play_sound(sound_path: Path | None) -> dict:
    """`sound_path`（WAV）を Windows 側で鳴らす。無い・変換できなければ既定音。待たずに戻る。"""
    windows_path = _wsl_windows_path(sound_path) if sound_path is not None else None
    failed = _wsl_spawn(_WSL_SOUND_SCRIPT.format(path=_wsl_b64(windows_path or "")))
    if failed is not None:
        return failed
    result = {"ok": True, "mode": "powershell", "path": windows_path}
    if sound_path is not None and windows_path is None:
        result["detail"] = f"wslpath failed: {sound_path}"
    return result


def _wsl_spawn_popup(
    text: str,
    seconds: float,
    project: str,
    entry_script: Path,
    popup_flag: str,
    *,
    subtitle: str = "",
    notification_id: str = "",
    **_other_os_only: object,
) -> dict:
    """トースト通知を出す（タイトル=`project`、本文=`text`、下段=`subtitle`）。待たずに戻る。

    `entry_script`・`popup_flag`（Windows の子プロセス用）、`helper_app`（macOS 用）、
    `session_id`・`state_dir`（Windows の置き換え・抑止用）は使わない。
    """
    del entry_script, popup_flag
    try:
        seconds_value = max(0, int(float(seconds)))
    except (TypeError, ValueError):
        seconds_value = 0
    return _wsl_show_toast(
        project, truncate_body(text), subtitle, notification_id, seconds_value, _WSL_TOAST_SILENT
    )


def _wsl_show_toast(
    title: str, body: str, subtitle: str, notification_id: str, seconds: int, audio: str
) -> dict:
    """トーストを出す（`seconds` が 0 なら期限なし）。`body` は整形済みのものを渡す。"""
    script = _WSL_TOAST_SCRIPT.format(
        title=_wsl_b64(title),
        body=_wsl_b64(body),
        subtitle=_wsl_b64(subtitle),
        tag=_wsl_b64(notification_id[:_WSL_TOAST_TAG_MAX]),
        seconds=seconds,
        app_id=_wsl_b64(_WSL_TOAST_APP_ID),
        audio=audio,
    )
    failed = _wsl_spawn(script)
    return failed if failed is not None else {"ok": True, "mode": "toast"}


def _wsl_post(
    title: str,
    subtitle: str,
    body: str,
    *,
    sound: str = "",
    notification_id: str = "",
    helper_app: Path | None = None,
) -> dict:
    """identifier 付きのトーストを出す。待たずに戻る。`body` は呼び出し側で整形済み。

    同じ `notification_id` は置き換わり、`_wsl_remove` で消すまで通知センターに残る。
    `sound` は名前（macOS の `Glass` など）を問わず、空でなければトーストの既定音を鳴らす。
    `helper_app`（macOS 用）は使わない。
    """
    del helper_app
    audio = _WSL_TOAST_SOUND if sound else _WSL_TOAST_SILENT
    return _wsl_show_toast(title, body, subtitle, notification_id, 0, audio)


def _wsl_remove(
    notification_id: str,
    *,
    helper_app: Path | None = None,
    timeout: float | None = None,
) -> dict:
    """`notification_id`（Tag）のトーストを通知センターから消す。待たずに戻る。

    切り離して起動するので `timeout` は使わない（同期フックでもすぐ戻る）。`helper_app` も使わない。
    """
    del helper_app, timeout
    if not notification_id:
        return {"ok": False, "mode": "no_id"}
    script = _WSL_TOAST_REMOVE_SCRIPT.format(
        tag=_wsl_b64(notification_id[:_WSL_TOAST_TAG_MAX]),
        app_id=_wsl_b64(_WSL_TOAST_APP_ID),
    )
    failed = _wsl_spawn(script)
    return failed if failed is not None else {"ok": True, "mode": "toast_remove"}
