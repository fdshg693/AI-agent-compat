"""Settings: one file of this user. ``.env`` and files of the open repository are never read, so
running inside an unknown repository cannot send conversations somewhere else.

``$XDG_CONFIG_HOME/agent-logs/config.toml`` (ignored when ``AGENT_LOGS_HOME`` is set), else
``~/.config/agent-logs/config.toml``, on every OS. See ``config.example.toml``.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from agent_logs.bundle import valid_device
from agent_logs.paths import home
from agent_logs.remote.stores import TYPE_NAMES, Store, store_type

NAME_RULE = "use up to 40 of a-z 0-9 - (not first)"
ENV = "env:"


class ConfigError(Exception):
    """A setting is missing or unusable. The message never holds a value that can be secret."""


@dataclass
class Config:
    device: str = ""
    # name -> its table, ``type`` included. Not shown by repr: values can be secret.
    remotes: dict[str, dict[str, str]] = field(default_factory=dict, repr=False)


def config_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    # Relative values are ignored, as the XDG specification says: they would name a file in
    # whatever folder is open.
    if xdg and Path(xdg).is_absolute() and not os.environ.get("AGENT_LOGS_HOME"):
        return Path(xdg) / "agent-logs" / "config.toml"
    return home() / ".config" / "agent-logs" / "config.toml"


def load() -> Config:
    path = config_path()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"{path} does not exist: run `agent-logs init` in a terminal") from None
    except (OSError, ValueError) as exc:
        # A TOML error gives a position and at most one character of the file.
        raise ConfigError(f"{path}: cannot be read ({exc})") from None
    unknown = sorted(data.keys() - {"device", "remotes"})
    if unknown:
        raise ConfigError(f"{path}: unknown key(s): {', '.join(unknown)}")
    device, remotes = data.get("device"), data.get("remotes", {})
    if not valid_device(device):
        raise ConfigError(f"{path}: device is missing or not a usable name: {NAME_RULE}")
    if not isinstance(remotes, dict) or not all(isinstance(r, dict) for r in remotes.values()):
        raise ConfigError(f"{path}: write a remote as [remotes.<name>]")
    return Config(device, {name: _checked(name, table, path) for name, table in remotes.items()})


def _checked(name: str, table: dict, path: Path) -> dict[str, str]:
    where = f"{path}: [remotes.{name}]"
    if not valid_device(name):  # it becomes a file name
        raise ConfigError(f"{where}: not a usable name: {NAME_RULE}")
    if table.get("type") not in TYPE_NAMES:
        raise ConfigError(f"{where}: type must be one of: {', '.join(TYPE_NAMES)}")
    wanted = {"type", *(s.name for s in store_type(table["type"]).settings)}
    if table.keys() != wanted:
        odd = ", ".join(sorted(table.keys() ^ wanted))
        raise ConfigError(f"{where}: missing or unknown: {odd}")
    bad = sorted(k for k, v in table.items() if not isinstance(v, str) or not v.strip())
    if bad:
        raise ConfigError(f"{where}: must be text that is not empty: {', '.join(bad)}")
    return dict(table)


def pick(config: Config, name: str | None) -> str:
    """The remote to use; it can be left out when there is only one."""
    if name is None and len(config.remotes) == 1:
        return next(iter(config.remotes))
    if name in config.remotes:
        return name
    known = ", ".join(sorted(config.remotes)) or "none"
    reason = f"no remote is called {name!r}" if name else "choose one with --remote"
    raise ConfigError(f"{reason} (in {config_path()}: {known})")


def open_store(config: Config, name: str) -> Store:
    table = config.remotes[name]
    cls = store_type(table["type"])
    values = dict(table)
    for setting in cls.settings:
        if setting.secret and values[setting.name].startswith(ENV):
            values[setting.name] = _from_env(
                values[setting.name], f"[remotes.{name}]", setting.name
            )
    try:
        return cls(values)
    except ValueError as exc:
        raise ConfigError(f"[remotes.{name}]: {exc}") from None


def _from_env(value: str, where: str, key: str) -> str:
    name = value.removeprefix(ENV)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):  # not quoted: it may be the secret
        raise ConfigError(f"{where}: {key}: write {ENV}NAME with the name of a variable")
    found = os.environ.get(name, "").strip()
    if not found:
        raise ConfigError(f"{where}: {key}: the environment variable {name} is not set")
    return found


def save(config: Config) -> Path:
    """Replace the file in one step; it is never readable by others, not even for a moment."""
    lines = ["# Written by `agent-logs init`. It can hold a secret: do not share or commit it."]
    lines.append("# Do not copy it to another device: each one needs its own name.")
    lines.append(f"device = {_toml(config.device)}")
    for name, table in config.remotes.items():
        lines += ["", f"[remotes.{name}]", *(f"{k} = {_toml(v)}" for k, v in table.items())]
    path = config_path()
    write_private(path, "\n".join(lines) + "\n")
    return path


def write_private(path: Path, text: str) -> None:
    target = path.resolve()  # keep a symlink that points at the real file
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{path.name}-")  # mode 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _toml(value: str) -> str:
    # The characters JSON escapes are escaped the same way in TOML; DEL is the one it leaves.
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")
