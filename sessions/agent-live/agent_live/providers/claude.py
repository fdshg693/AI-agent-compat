"""Claude Code: ``<config dir>/sessions/<pid>.json``, one file per running process.

The format is not documented. ``claude agents --json`` is, but it deletes the records of
dead processes and leaves out where a session was started, so it is only the fallback
for when none of the files can be understood.

Running subagents: ``projects/<folder>/<sessionId>/subagents/agent-<id>.meta.json``. Its
``finished`` is missing until the subagent ends, and stays missing when Claude Code is
killed, so it only counts while the parent works and when it is younger than the process.

Stopping: ``claude stop <job id>`` for background sessions, a signal to the process for the
others. Every record belongs to one process, so no other session is affected.

Sending: background sessions take a message from a second ``claude --resume``, which needs a
terminal. The others have a socket, whose format is not documented and which never answers.
Either way the message shows up in the conversation as ``queue-operation: enqueue``; one that
is held for approval leaves no trace. A closed session continues with ``claude --bg --resume``,
which makes a copy, with exit code 0, when the session is still open. It also does so when a
session that was in the background before (it has a folder in ``jobs/``) is given options.

Not opened: ``sessions/*.key`` (credentials). The conversations (``*.jsonl`` in ``projects/``)
are opened only for sending: for the folder and origin of the session, and for the message.
"""

from __future__ import annotations

import glob
import json
import os
import re
import socket
import stat
import subprocess
import sys
from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent_live import process
from agent_live.model import AVAILABLE, Action, Delivery, Saved, Session
from agent_live.providers.base import (
    ArrivedError,
    Provider,
    Watch,
    from_epoch,
    from_ms,
    home,
    modified,
    shell_command,
    signal_action,
    text,
    tool_env,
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
_ARRIVE_SECONDS = 5.0  # through the socket; 0.1 s when it is not held
_ATTACH_SECONDS = 20.0
_READ_SECONDS = 3.0
_RESUME_SECONDS = 30.0
_BACKGROUNDED = re.compile(r"^backgrounded\W+([0-9a-f]{8,})", re.MULTILINE)
_LIVE_ORIGINS = ("terminal", "vscode")
_BY_RESTART = "it cannot take a message while it runs; --restart stops it and continues with it"


class ClaudeProvider(Provider):
    name = "claude"

    def __init__(self) -> None:
        super().__init__()
        self.root = tool_root("claude", home() / ".claude", "CLAUDE_CONFIG_DIR")
        self._jobs: dict[int, str] = {}  # PID -> id that `claude stop` takes
        self._sockets: dict[int, str] = {}  # PID -> where it takes messages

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
        self._sockets = {
            r["pid"]: path for r in records if (path := text(r.get("messagingSocketPath")))
        }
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

    def send_action(self, session: Session) -> Action:
        if session.parent_id:
            return Action(False, f"a subagent takes no messages; its parent is {session.parent_id}")
        if session.origin in ("print", "sdk"):
            return Action(False, _BY_RESTART)
        if session.origin not in ("background", *_LIVE_ORIGINS):
            return Action(False, "cannot tell how it was started; send it where it runs")
        if sys.platform == "win32":
            return Action(False, "not supported on this operating system")
        if session.origin in _LIVE_ORIGINS and (session.pid or 0) not in self._sockets:
            return Action(False, "it does not take messages from outside")
        return AVAILABLE

    def restart_action(self, session: Session) -> Action:
        if session.origin == "vscode" and not session.parent_id:
            return Action(
                False,
                "its tab would not show the continued conversation; "
                "stop it with `agent-live stop`, then send the message in the same tab",
            )
        return self.stop_action(session)

    def message_problem(self, message: str, *, resuming: bool, origin: str) -> str | None:
        # The socket takes any text; a command line runs these as commands.
        if (resuming or origin == "background") and message[0] in "/!":
            return f"a message starting with {message[0]!r} would be run as a command"
        return None

    def send(self, session: Session, saved: Saved, message: str) -> Delivery:
        watch = Watch(saved.path, message)

        def arrived() -> bool:
            return watch.seen(lambda r: _queued(r, message) or _read(r, message))

        if session.origin == "background":
            held, printed = process.run_on_screen(
                ["claude", "--resume", session.id, "--", message],
                cwd=saved.cwd or os.getcwd(),
                env=self._env(),
                until=arrived,
                timeout=_ATTACH_SECONDS,
            )
            if not held:
                last = " ".join(printed.split())[-300:]
                return Delivery(False, "the message was not seen to arrive", (f"screen: {last}",))
        else:
            _post(self._sockets[session.pid or 0], message)
            if not watch.wait(lambda r: _queued(r, message) or _read(r, message), _ARRIVE_SECONDS):
                where = "its tab" if session.origin == "vscode" else "its terminal"
                return Delivery(
                    False,
                    "waiting for approval, or not delivered; which one cannot be told from outside",
                    (
                        f"look at {where}: a held message arrives when you choose Deliver there, "
                        "and expires after 5 minutes",
                        "sessions that skip permission prompts hold every message",
                    ),
                )
        if watch.wait(lambda r: _read(r, message), _READ_SECONDS):
            return Delivery(True, "delivered")
        return Delivery(True, "arrived; it is read when the current step ends")

    def saved(self, session_id: str) -> Saved | None:
        pattern = f"*/{glob.escape(session_id)}.jsonl"
        for path in sorted((self.root / "projects").glob(pattern)):
            cwd = origin = None
            with open(path, "rb") as file:
                for line in file:
                    try:
                        record = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(record, dict):
                        continue
                    # The first folder is the one it was started in; later ones can differ.
                    cwd = cwd or text(record.get("cwd"))
                    origin = origin or text(record.get("entrypoint"))
                    if cwd and origin:
                        break
            if cwd:
                return Saved(session_id, path, cwd, _ORIGINS.get(origin or "", "unknown"))
        return None

    def extra_problem(self, saved: Saved, extra: Sequence[str]) -> str | None:
        if extra and (self.root / "jobs" / saved.id[:_JOB_ID_LENGTH]).exists():
            return (
                "it has been in the background and keeps the options it had there; "
                "with --resume-arg claude would continue a copy instead"
            )
        return None

    def resume_command(self, saved: Saved, message: str, extra: Sequence[str]) -> list[str]:
        return ["claude", "--bg", "--resume", saved.id, *extra, "--", message]

    def resume(self, saved: Saved, message: str, extra: Sequence[str]) -> Delivery:
        watch = Watch(saved.path, message)
        printed = _resume_in_background(
            self.resume_command(saved, message, extra), saved.cwd, self._env()
        )
        match = _BACKGROUNDED.search(printed)
        job = match[1] if match else saved.id[:_JOB_ID_LENGTH]
        if not saved.id.startswith(job):
            raise ArrivedError(
                f"claude made a copy, {job}, and the message went there instead "
                f"(to end the copy: claude stop {job})"
            )
        notes = [
            f"it runs in the background now; to watch it or answer its questions: "
            f"claude attach {job}"
        ]
        if saved.origin == "vscode":
            notes.append("do not continue it in its old VS Code tab, that would open it twice")
        if watch.wait(lambda r: _read(r, message), _RESUME_SECONDS):
            return Delivery(True, "delivered", tuple(notes))
        return Delivery(
            False, "it was started again, but the message was not seen to arrive", tuple(notes)
        )

    def _env(self) -> dict[str, str]:
        return tool_env("CLAUDE_CONFIG_DIR", self.root, Path.home() / ".claude")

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
    return subprocess.run(
        ["claude", *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=_COMMAND_TIMEOUT_SECONDS,
        check=True,
        env=tool_env("CLAUDE_CONFIG_DIR", config_dir, Path.home() / ".claude"),
    ).stdout


def _resume_in_background(command: list[str], cwd: str | None, env: dict[str, str]) -> str:
    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=_RESUME_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise OSError("`claude --bg --resume` did not answer") from exc
    if result.returncode:
        said = " ".join((result.stderr or result.stdout).split())
        raise OSError(f"`claude --bg --resume` failed: {said or result.returncode}")
    return result.stdout


def _post(path: str, message: str) -> None:
    """The socket of the session. It says nothing back, whatever becomes of the message."""
    info = os.lstat(path)
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
        raise OSError(f"not a socket of this user: {path}")
    line = {"type": "user", "message": {"role": "user", "content": message}}
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(_COMMAND_TIMEOUT_SECONDS)
        connection.connect(path)
        connection.sendall(json.dumps(line).encode() + b"\n")


def _queued(record: dict[str, Any], message: str) -> bool:
    return (
        record.get("type") == "queue-operation"
        and record.get("operation") == "enqueue"
        and record.get("content") == message
    )


def _read(record: dict[str, Any], message: str) -> bool:
    """Handed to the model: as a request of its own, or taken from the queue during one."""
    if record.get("type") == "queue-operation":
        return record.get("operation") == "remove" and record.get("content") == message
    if record.get("type") != "user":
        return False
    content = (record.get("message") or {}).get("content")
    if isinstance(content, str):
        # A message from outside is wrapped in an explanation.
        return content == message or (bool(record.get("origin")) and message in content)
    return isinstance(content, list) and any(
        isinstance(part, dict) and part.get("type") == "text" and part.get("text") == message
        for part in content
    )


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
