"""Claude Code: ``<config dir>/sessions/<pid>.json``, one file per running process.

The format is not documented. ``claude agents --json`` is, but it deletes the records of
dead processes and leaves out where a session was started, so it is only the fallback
for when none of the files can be understood.

Running subagents: ``projects/<folder>/<sessionId>/subagents/agent-<id>.meta.json``. Its
``finished`` is missing until the subagent ends, and stays missing when Claude Code is
killed, so it only counts while the parent works and when it is younger than the process.

Stopping: ``claude stop <job id>`` for background sessions, a signal to the process for the
others. Every record belongs to one process, so no other session is affected.

Not opened: ``sessions/*.key`` (credentials) and ``*.jsonl`` in ``projects/`` (conversations).
"""

from __future__ import annotations

import glob
import json
import os
import subprocess
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent_live import process
from agent_live.model import AVAILABLE, Action, Session
from agent_live.providers.base import (
    Provider,
    from_epoch,
    from_ms,
    home,
    modified,
    shell_command,
    signal_action,
    text,
    tool_root,
)

_ORIGINS = {
    "cli": "terminal",
    "claude-vscode": "vscode",
    "sdk-cli": "print",  # claude -p
    "sdk-py": "sdk",
    "sdk-ts": "sdk",
}
_BACKGROUND_KINDS = ("bg", "background")  # in the files / in the command's output
_AGENT_PREFIX, _AGENT_SUFFIX = "agent-", ".meta.json"
_COMMAND_TIMEOUT_SECONDS = 10
_JOB_ID_LENGTH = 8


class ClaudeProvider(Provider):
    name = "claude"

    def __init__(self) -> None:
        super().__init__()
        self.root = tool_root("claude", home() / ".claude", "CLAUDE_CONFIG_DIR")
        self._jobs: dict[int, str] = {}  # PID -> id that `claude stop` takes

    def sessions(self) -> list[Session]:
        records, unreadable = self._read_files()
        if unreadable and not records:
            self.warn("no session file could be understood; asking `claude agents --json` instead")
            records = self._ask_command()
        elif unreadable:
            self.warn(f"skipped unreadable session file(s): {', '.join(unreadable)}")
        alive = process.probe(record["pid"] for record in records)
        found = [
            _to_session(record, alive[record["pid"]])
            for record in records
            if record["pid"] in alive and _same_process(record, alive[record["pid"]])
        ]
        self._jobs = {r["pid"]: job for r in records if (job := text(r.get("jobId")))}
        for parent in tuple(found):
            if parent.state in ("busy", "waiting"):
                found.extend(self._subagents(parent, alive[parent.pid]))
        return found

    def stop_action(self, session: Session) -> Action:
        if session.origin == "background" and not session.parent_id:
            return AVAILABLE
        return signal_action(session, ("terminal", "vscode", "print", "sdk"))

    def stops_by_signal(self, session: Session) -> bool:
        return session.origin != "background"

    def stop(self, session: Session) -> None:
        if self.stops_by_signal(session):
            super().stop(session)
        else:
            run_stop_command(self.root, self._job(session))

    def after_stop(self, session: Session) -> list[str]:
        if session.origin == "vscode":
            return [
                "Its tab now says that Claude Code stopped unexpectedly. That is expected: "
                "send a message in the same tab to continue."
            ]
        if session.origin == "background":
            return [f"continue: claude attach {self._job(session)}"]
        return [f"continue: {shell_command(session.cwd, 'claude', '--resume', session.id)}"]

    def _job(self, session: Session) -> str:
        return self._jobs.get(session.pid or 0) or session.id[:_JOB_ID_LENGTH]

    def _subagents(self, parent: Session, started: float | None) -> Iterator[Session]:
        pattern = f"*/{glob.escape(parent.id)}/subagents/{_AGENT_PREFIX}*{_AGENT_SUFFIX}"
        for path in sorted((self.root / "projects").glob(pattern)):
            launched = modified(path)
            if launched is None or not process.started_before(started, launched):
                continue
            try:
                meta = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue  # being written, or gone
            if not isinstance(meta, dict) or meta.get("finished"):
                continue
            agent_id = path.name[len(_AGENT_PREFIX) : -len(_AGENT_SUFFIX)]
            conversation = path.with_name(f"{_AGENT_PREFIX}{agent_id}.jsonl")
            yield replace(
                parent,
                id=agent_id,
                parent_id=parent.id,
                state="busy",
                state_basis="subagent not marked finished, and its parent is working",
                name=text(meta.get("description")) or text(meta.get("agentType")),
                pid_shared=True,
                started_at=from_epoch(launched),
                last_activity_at=from_epoch(modified(conversation)),
            )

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
    return _run_claude(config_dir, "agents", "--json")


def run_stop_command(config_dir: Path, job_id: str) -> None:
    try:
        _run_claude(config_dir, "stop", job_id)
    except subprocess.CalledProcessError as exc:
        said = (exc.stderr or exc.stdout or "").strip()
        raise OSError(f"`claude stop {job_id}` failed: {said or exc.returncode}") from exc
    except subprocess.TimeoutExpired as exc:
        raise OSError(f"`claude stop {job_id}` did not answer") from exc


def _run_claude(config_dir: Path, *arguments: str) -> str:
    env = dict(os.environ)
    if config_dir != Path.home() / ".claude":
        env["CLAUDE_CONFIG_DIR"] = str(config_dir)
    return subprocess.run(
        ["claude", *arguments],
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
        return abs(recorded - started) <= process.START_TOLERANCE_SECONDS
    # Without procStart: a process cannot have started after its own session did.
    opened = from_ms(record.get("startedAt"))
    return opened is None or process.started_before(started, opened.timestamp())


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
        name=text(record.get("name")),
        cwd=text(record.get("cwd")),
        origin=_origin(record),
        pid=record["pid"],
        pid_shared=False,
        started_at=from_ms(record.get("startedAt")),
        last_activity_at=from_ms(record.get("statusUpdatedAt")) or from_ms(record.get("updatedAt")),
    )


def _state(record: dict[str, Any]) -> tuple[str, str]:
    status = record.get("status")
    if status in ("busy", "idle"):
        return status, f"status: {status}"
    if status == "waiting":
        reason = text(record.get("waitingFor"))
        return "waiting", f"status: waiting ({reason})" if reason else "status: waiting"
    if status is None or status == "":
        return "unknown", "no status recorded (normal right after startup)"
    return "unknown", f"unrecognized status: {status!r}"


def _origin(record: dict[str, Any]) -> str:
    if record.get("kind") in _BACKGROUND_KINDS:
        return "background"
    entrypoint = text(record.get("entrypoint"))
    return _ORIGINS.get(entrypoint, entrypoint) if entrypoint else "unknown"
