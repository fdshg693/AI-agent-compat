"""Put ``export KEY='value'`` (``$env:KEY='value'`` for PowerShell) in front of each command.

The variables come from ``config/inject_env_vars.yaml`` next to the installed hook; its
comments describe the format. The command always runs: a variable that cannot be resolved is
skipped, and the user is told.

The values may be secrets. Only the names go to the log and to the user.

環境変数（省略可。配置先の `.env` にも書ける）:
- `NOTIFY_INJECTED_VARS` 注入した環境変数の名前をユーザーに表示するか（既定 true）。
- `HOOK_LOG`             注入した名前などを配置先の `logs/inject_env_vars/` に書き出すか（既定 false）。
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from agent_hook_kit import BeforeTool, Hook, TellUser
from agent_hook_kit.claude import ClaudeAllowWithInput, claude_allow_with_command

from agent_tooling.hooks.common.dotenv import load_dotenv_value, strip_quotes
from agent_tooling.hooks.common.hook_log import TRUTHY, debug_log, resolve_bool_flag
from agent_tooling.hooks.common.paths import hook_dir

# Not pyyaml: this runs before every command, so it must start with a bare python3.
# Supported: a top-level `override` scalar and a top-level `vars` mapping of `KEY: value`,
# one level deep. The colon needs a space after it, so values may contain ":" (URLs).
TOP_KEY_RE = re.compile(r"^(\S+):\s*(.*)$")
NESTED_KEY_RE = re.compile(r"^\s+(\S+):\s*(.*)$")

hook = Hook("inject_env_vars")


@hook.before_tool(tools=("shell",))
def inject_env_vars(event: BeforeTool) -> tuple[ClaudeAllowWithInput | TellUser, ...] | None:
    with debug_log(hook.id) as log:
        log["tool_name"] = event.tool_name
        if not event.command:
            log["reason"] = "no command in tool_input"
            return None
        config_path = hook_dir() / "config" / f"{hook.id}.yaml"
        if not config_path.is_file():
            log.update(reason="config not found", path=str(config_path))
            return None
        try:
            text = config_path.read_text(encoding="utf-8")
        except OSError as error:
            log.update(reason="failed to read config", error=str(error))
            return None

        override, declared = parse_env_yaml(text)
        warnings: list[str] = []
        values = resolve_values(declared, override, config_path.parent, warnings)
        log.update(override=override, declared_keys=list(declared), injected=list(values))
        log["warnings"] = warnings
        messages = list(warnings)
        if values and resolve_bool_flag("NOTIFY_INJECTED_VARS", True):
            messages.append("[inject-env-vars] 環境変数を注入しました: " + ", ".join(values))
        told = tuple(TellUser(message) for message in messages)
        if not values:
            log["reason"] = "nothing to inject"
            return told
        command = f"{build_export_prefix(event.tool_name, values)}\n{event.command}"
        return (claude_allow_with_command(event, command), *told)


def parse_env_yaml(text: str) -> tuple[bool, dict[str, str]]:
    """``override`` and ``vars`` of the config. The last of duplicate keys wins, as in YAML."""
    override = False
    env_vars: dict[str, str] = {}
    section = None

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        if line[:1].isspace():
            nested = NESTED_KEY_RE.match(line)
            if nested and section == "vars":
                env_vars[nested.group(1)] = strip_quotes(nested.group(2))
            continue

        top = TOP_KEY_RE.match(line)
        if not top:
            continue
        key, value = top.group(1), strip_quotes(top.group(2))
        if key == "vars":
            section = "vars"
            continue
        section = None
        if key == "override":
            override = value.lower() in TRUTHY

    return override, env_vars


def resolve_values(
    declared: dict[str, str], override: bool, base_dir: Path, warnings: list[str]
) -> dict[str, str]:
    values = {}
    for key, raw_value in declared.items():
        if not override and key in os.environ:
            continue
        resolved = resolve_value(key, raw_value, base_dir, warnings)
        if resolved is not None:
            values[key] = resolved
    return values


def resolve_value(key: str, raw_value: str, base_dir: Path, warnings: list[str]) -> str | None:
    """The value itself, or for ``@<file>`` the value ``key`` has in that dotenv file."""
    if not raw_value.startswith("@"):
        return raw_value

    ref_path = (base_dir / raw_value[1:]).resolve()
    resolved = load_dotenv_value(ref_path, key)
    if resolved is None:
        warnings.append(
            f"[inject-env-vars] {key}: 参照先 '{ref_path}' にキー '{key}' が見つからないか、"
            "ファイルを読めませんでした。このキーの注入をスキップしました。"
        )
    return resolved


def build_export_prefix(tool_name: str, values: dict[str, str]) -> str:
    if tool_name == "PowerShell":
        lines = ["$env:{}='{}'".format(k, v.replace("'", "''")) for k, v in values.items()]
    else:
        lines = ["export {}='{}'".format(k, v.replace("'", "'\\''")) for k, v in values.items()]
    return "\n".join(lines)
