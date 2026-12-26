"""Debug log and stderr messages. Nothing here may raise."""

from __future__ import annotations

import datetime
import json
import os
import re
import sys
import typing

_ahk_LOG_VARIABLE = "AGENT_HOOK_KIT_LOG"


def _ahk_warn(hook_id: str, message: str) -> None:
    try:
        print(f"[{hook_id}] {message}", file=sys.stderr)
    except Exception:
        pass


def _ahk_write_log(hook_id: str, record: typing.Mapping[str, object]) -> None:
    """Append one JSON line to ``$AGENT_HOOK_KIT_LOG/<hook id>.jsonl``, if the variable is set.

    Callers leave payload values out: they can hold prompts and secrets.
    """
    directory = os.environ.get(_ahk_LOG_VARIABLE)
    if not directory:
        return
    try:
        os.makedirs(directory, exist_ok=True)
        name = re.sub(r"[^A-Za-z0-9._-]", "_", hook_id)
        time = datetime.datetime.now().astimezone().isoformat()
        line = json.dumps({"time": time, "hook": hook_id, **record}, default=str)
        with open(os.path.join(directory, f"{name}.jsonl"), "a", encoding="utf-8") as file:
            file.write(line + "\n")
    except Exception:
        pass
