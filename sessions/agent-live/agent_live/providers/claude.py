"""Claude Code: ``<config dir>/sessions/<pid>.json``, one file per running process.

The format is not documented. ``claude agents --json`` is, but it deletes the records of
dead processes and leaves out where a session was started, so it is only the fallback
for when none of the files can be understood.

Not opened: ``sessions/*.key`` (credentials) and ``projects/`` (conversations).
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent_live import process
from agent_live.model import Session
from agent_live.providers.base import Provider, home, tool_root

_ORIGINS = {
    "cli": "terminal",
    "claude-vscode": "vscode",
    "sdk-cli": "print",  # claude -p
    "sdk-py": "sdk",
    "sdk-ts": "sdk",
}
_BACKGROUND_KINDS = ("bg", "background")  # in the files / in the command's output
_START_TOLERANCE_SECONDS = 2
_COMMAND_TIMEOUT_SECONDS = 10


class ClaudeProvider(Provider):
    name = "claude"

    def __init__(self) -> None:
        super().__init__()
        self.root = tool_root("claude", home() / ".claude", "CLAUDE_CONFIG_DIR")

    def sessions(self) -> list[Session]:
        records, unreadable = self._read_files()
        if unreadable and not records:
            self.warn("no session file could be understood; asking `claude agents --json` instead")
            records = self._ask_command()
        elif unreadable:
            self.warn(f"skipped unreadable session file(s): {', '.join(unreadable)}")
        alive = process.probe(record["pid"] for record in records)
        return [
            _to_session(record, alive[record["pid"]])
            for record in records
            if record["pid"] in alive and _same_process(record, alive[record["pid"]])
        ]

    def _read_files(self) -> tuple[list[dict[str, Any]], list[str]]:
        """Usable records, and the names of the files that are not."""
        folder = self.root / "sessions"
        try:
            names = sorted(
                entry.name for entry in os.scandir(folder) if entry.is_file(follow_symlinks=False)
            )
        except FileNotFoundError:
            return [], []
        records, unreadable = [], []
        for name in names:
            stem, suffix = os.path.splitext(name)
            if suffix != ".json" or not stem.isdigit():
                continue
            try:
                record = json.loads((folder / name).read_text(encoding="utf-8"))
            except FileNotFoundError:
                continue  # the session ended while we were reading
            except (OSError, ValueError):
                unreadable.append(name)
                continue
            if _usable(record) and record["pid"] == int(stem):
                records.append(record)
            else:
                unreadable.append(name)
        return records, unreadable

    def _ask_command(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(run_agents_command(self.root))
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            self.warn(f"`claude agents --json` failed ({type(exc).__name__})")
            return []
        records = [r for r in data if _usable(r)] if isinstance(data, list) else []
        if not records and data != []:
            self.warn("the output of `claude agents --json` could not be understood")
        return records


def run_agents_command(config_dir: Path) -> str:
    env = dict(os.environ)
    if config_dir != Path.home() / ".claude":
        env["CLAUDE_CONFIG_DIR"] = str(config_dir)
    return subprocess.run(
        ["claude", "agents", "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=_COMMAND_TIMEOUT_SECONDS,
        check=True,
        env=env,
    ).stdout


def _usable(record: Any) -> bool:
    return (
        isinstance(record, dict)
        and type(record.get("pid")) is int
        and record["pid"] > 0
        and isinstance(record.get("sessionId"), str)
        and bool(record["sessionId"])
    )


def _same_process(record: dict[str, Any], started: float | None) -> bool:
    """False when the PID now belongs to a process other than the recorded one."""
    if started is None:
        return True  # cannot be checked; the basis says so
    recorded = _parse_proc_start(record.get("procStart"))
    if recorded is not None:
        return abs(recorded - started) <= _START_TOLERANCE_SECONDS
    # Without procStart: a process cannot have started after its own session did.
    opened = _from_ms(record.get("startedAt"))
    return opened is None or started <= opened.timestamp() + _START_TOLERANCE_SECONDS


def _parse_proc_start(value: Any) -> float | None:
    """``Sun Dec 27 04:04:11 2026``, in UTC (``ps`` prints local time)."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(" ".join(value.split()), "%a %b %d %H:%M:%S %Y")
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc).timestamp()


def _to_session(record: dict[str, Any], started: float | None) -> Session:
    state, basis = _state(record)
    if started is None:
        basis += "; process start time not checked"
    return Session(
        tool="claude",
        id=record["sessionId"],
        state=state,
        state_basis=basis,
        name=_text(record.get("name")),
        cwd=_text(record.get("cwd")),
        origin=_origin(record),
        pid=record["pid"],
        pid_shared=False,
        started_at=_from_ms(record.get("startedAt")),
        last_activity_at=_from_ms(record.get("statusUpdatedAt"))
        or _from_ms(record.get("updatedAt")),
    )


def _state(record: dict[str, Any]) -> tuple[str, str]:
    status = record.get("status")
    if status in ("busy", "idle"):
        return status, f"status: {status}"
    if status == "waiting":
        reason = _text(record.get("waitingFor"))
        return "waiting", f"status: waiting ({reason})" if reason else "status: waiting"
    if status is None or status == "":
        return "unknown", "no status recorded (normal right after startup)"
    return "unknown", f"unrecognized status: {status!r}"


def _origin(record: dict[str, Any]) -> str:
    if record.get("kind") in _BACKGROUND_KINDS:
        return "background"
    entrypoint = _text(record.get("entrypoint"))
    return _ORIGINS.get(entrypoint, entrypoint) if entrypoint else "unknown"


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _from_ms(value: Any) -> datetime | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(value / 1000, timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None
