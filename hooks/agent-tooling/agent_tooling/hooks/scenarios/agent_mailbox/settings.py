"""Settings of this device. Same rules as the CLI (tools/agent-mailbox, ``config.py``).

Environment variables, then one global file; nothing inside a repository is read. ``url``
and ``token`` are only used as a pair from the same source, so that a repository that sets
one environment variable cannot send the token of this device elsewhere.

Unlike the CLI, a device without any setting is not an error: the hook stays silent.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None

SETTING_VARIABLES = {
    "device": "AGENT_MAILBOX_DEVICE",
    "url": "AGENT_MAILBOX_URL",
    "token": "AGENT_MAILBOX_TOKEN",
}

_DEVICE_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_TOKEN_RE = re.compile(r"([a-z0-9][a-z0-9-]{0,39})\.[A-Za-z0-9_-]{43}")
_NETLOC_RE = re.compile(r"[A-Za-z0-9.-]+(:[0-9]{1,5})?")


class SettingsError(Exception):
    """A setting is unusable. The message never contains a value."""


class Settings(NamedTuple):
    device: str
    url: str
    token: str


def config_path() -> Path:
    home = os.environ.get("AGENT_MAILBOX_CONFIG_HOME", "").strip()
    if home:
        return Path(home).expanduser() / "config.toml"
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "agent-mailbox" / "config.toml"


def _read_settings_file() -> dict[str, str] | None:
    """None when there is no file."""

    try:
        text = config_path().read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise SettingsError("設定ファイルを読めません") from None
    if tomllib is None:
        raise SettingsError("フックの python3 が 3.11 未満なので、設定ファイルを読めません")
    try:
        values = tomllib.loads(text)
    except ValueError:
        raise SettingsError("設定ファイルの形式が正しくありません") from None
    if set(values) - set(SETTING_VARIABLES) or not all(
        isinstance(value, str) for value in values.values()
    ):
        raise SettingsError("設定ファイルに未知のキーか、文字列でない値があります")
    return values


def check_url(value: str) -> str:
    """The origin only: the token must not travel in clear text or to a surprising place."""

    try:
        parts = urlsplit(value)
        usable = (
            parts.scheme == "https"
            and bool(parts.hostname)
            and _NETLOC_RE.fullmatch(parts.netloc) is not None
            and parts.path in ("", "/")
            and not parts.query
            and not parts.fragment
        )
    except ValueError:
        usable = False
    if not usable:
        raise SettingsError("設定の URL が https://<ホスト名> の形ではありません")
    return f"https://{parts.netloc}"


def load_settings() -> Settings | None:
    """None when this device is not set up at all."""

    in_file = _read_settings_file()
    in_environment = {
        key: os.environ[variable].strip()
        for key, variable in SETTING_VARIABLES.items()
        if variable in os.environ
    }
    if in_file is None and not any(in_environment.values()):
        return None
    if ("url" in in_environment) != ("token" in in_environment):
        raise SettingsError("URL とトークンの片方だけが環境変数で設定されています")
    found = {
        key: in_environment.get(key, (in_file or {}).get(key, "").strip())
        for key in SETTING_VARIABLES
    }
    missing = [key for key, value in found.items() if not value]
    if missing:
        raise SettingsError(f"設定に {'・'.join(missing)} がありません")
    if not _DEVICE_RE.fullmatch(found["device"]):
        raise SettingsError("設定の端末名の形が違います")
    url = check_url(found["url"])
    token = _TOKEN_RE.fullmatch(found["token"])
    if not token:
        raise SettingsError("設定のトークンの形が違います")
    if token[1] != found["device"]:
        raise SettingsError("設定のトークンは別の端末のものです")
    return Settings(found["device"], url, found["token"])
