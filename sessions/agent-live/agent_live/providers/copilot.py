"""GitHub Copilot (CLI and VS Code): ``<copilot home>/session-state/<id>/inuse.<pid>.lock``.

The lock disappears on a normal exit and stays forever after a crash, so the process must
be alive and older than the lock. One process can hold several sessions, also in the CLI
(``/fork``).

State: the order of the records in ``events.jsonl``. The kind of a record is read from the
first bytes of its line; only permission, question and subagent records are parsed.

Stopping: a signal, only for the CLI and only while its process holds one single lock.

Sending: impossible while it runs. A closed session continues with ``copilot --resume -p``,
which runs until the answer, cannot ask for permission, and refuses a session that is open.

Not opened: ``session.db``, ``config.json`` and other files with settings or credentials.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from agent_live import process
from agent_live.model import Action, Delivery, Saved, Session
from agent_live.providers.base import (
    Provider,
    Watch,
    from_epoch,
    home,
    modified,
    run_to_the_end,
    shell_command,
    signal_action,
    text,
    tool_env,
    tool_root,
)

_LOCK = re.compile(r"inuse\.(\d+)\.lock")
_TYPE = re.compile(rb'\{"type":"([a-z_.]+)"')
# Written after "data", so it is near the end of the line.
_AGENT_ID = re.compile(
    rb'\},"agentId":"[^"]+",(?:"[A-Za-z]+":(?:"[^"]*"|null|true|false),?)*\}\s*$'
)
_LINE_END_BYTES = 600
_WORKING = ("user.message", "assistant.turn_start", "tool.execution_start")
_RESTING = ("session.usage_checkpoint", "session.shutdown", "abort")
_QUESTION_TOOL = b'"ask_user"'
_NOT_STOPPABLE = {
    "vscode": "the extension cannot be told from outside; use the stop button in its chat",
    "server": "not supported for a Copilot server; interrupt it in the client that uses it",
}


@dataclass
class _Progress:
    """What ``events.jsonl`` says about the current request."""

    last: str | None = None  # the record that decided whether it is working
    working: bool = False
    permissions: set[str] = field(default_factory=set)
    questions: set[str] = field(default_factory=set)
    subagents: dict[str, dict[str, Any]] = field(default_factory=dict)


class CopilotProvider(Provider):
    name = "copilot"

    def __init__(self) -> None:
        super().__init__()
        self.root = tool_root("copilot", home() / ".copilot", "COPILOT_HOME")

    def sessions(self) -> list[Session]:
        locks = []
        for path in sorted((self.root / "session-state").glob("*/inuse.*.lock")):
            match = _LOCK.fullmatch(path.name)
            locked_at = modified(path)
            if match and locked_at is not None:
                locks.append((path.parent, int(match[1]), locked_at))
        alive = process.probe(pid for _, pid, _ in locks)
        held = [
            (folder, pid)
            for folder, pid, locked_at in locks
            if pid in alive and process.started_before(alive[pid], locked_at)
        ]
        # Sessions without a message count too: they are open in that process as well.
        per_process = Counter(pid for _, pid in held)
        commands = process.command_lines(per_process)
        found = []
        for folder, pid in held:
            events = folder / "events.jsonl"
            if not events.is_file():
                continue  # an empty screen: nothing has been sent yet
            origin = _origin(commands.get(pid))
            about = _read_flat_yaml(folder / "workspace.yaml")
            try:
                progress = _read_events(events)
            except OSError as exc:
                self.warn(f"{folder.name}: events.jsonl is not readable ({type(exc).__name__})")
                progress = None
            state, basis = _state(progress)
            if alive[pid] is None:
                basis += "; process start time not checked"
            session = Session(
                tool=self.name,
                id=folder.name,
                state=state,
                state_basis=basis,
                name=about.get("name"),
                cwd=about.get("cwd"),
                origin=origin,
                pid=pid,
                pid_shared=_shared(origin, per_process[pid]),
                started_at=_parse_time(about.get("created_at")),
                last_activity_at=from_epoch(modified(events)),
            )
            found.append(session)
            if progress and state in ("busy", "waiting"):
                found += [_subagent(session, *item) for item in progress.subagents.items()]
        return found

    def stop_action(self, session: Session) -> Action:
        return signal_action(session, ("terminal", "print"), _NOT_STOPPABLE)

    def after_stop(self, session: Session) -> list[str]:
        return [f"continue: {shell_command(session.cwd, 'copilot', f'--resume={session.id}')}"]

    def send_action(self, session: Session) -> Action:
        if session.parent_id:
            return Action(False, f"a subagent takes no messages; its parent is {session.parent_id}")
        if self.stop_action(session).available:
            return Action(
                False,
                "Copilot takes no messages from outside while it runs; "
                "--restart stops it and continues with it",
            )
        return Action(
            False, "Copilot takes no messages from outside while it runs; send it where it runs"
        )

    def restart_action(self, session: Session) -> Action:
        return self.stop_action(session)

    def saved(self, session_id: str) -> Saved | None:
        folder = self.root / "session-state" / session_id
        events = folder / "events.jsonl"
        if not events.is_file():
            return None
        return Saved(session_id, events, _read_flat_yaml(folder / "workspace.yaml").get("cwd"))

    def resume_command(self, saved: Saved, message: str, extra: Sequence[str]) -> list[str]:
        return ["copilot", f"--resume={saved.id}", *extra, f"--prompt={message}"]

    def resume(self, saved: Saved, message: str, extra: Sequence[str]) -> Delivery:
        return run_to_the_end(
            self.resume_command(saved, message, extra),
            saved,
            tool_env("COPILOT_HOME", self.root, Path.home() / ".copilot"),
            Watch(saved.path, message),
            lambda r: (
                r.get("type") == "user.message" and (r.get("data") or {}).get("content") == message
            ),
        )


def _read_events(path: Path) -> _Progress:
    now = _Progress()
    with open(path, "rb") as file:
        for line in file:
            match = _TYPE.match(line)
            if not match:
                continue
            kind = match[1].decode()
            if kind in ("session.start", "session.resume", "session.shutdown"):
                # Whatever an earlier process left unfinished is over.
                now = _Progress(last=kind)
            elif kind.startswith(("permission.", "subagent.")):
                _follow(now, kind, line)
            elif kind == "tool.execution_start" and _QUESTION_TOOL in line:
                data = _parse(line).get("data") or {}
                if data.get("toolName") == "ask_user":
                    now.questions.add(str(data.get("toolCallId")))
            elif kind == "tool.execution_complete" and now.questions:
                data = _parse(line).get("data") or {}
                now.questions.discard(str(data.get("toolCallId")))
            if kind in _WORKING or kind in _RESTING:
                if _AGENT_ID.search(line[-_LINE_END_BYTES:]):
                    continue  # a subagent's own turn
                now.last = kind
                now.working = kind in _WORKING
                if not now.working:
                    now.permissions.clear()
                    now.questions.clear()
    return now


def _follow(now: _Progress, kind: str, line: bytes) -> None:
    record = _parse(line)
    data = record.get("data") or {}
    if kind == "permission.requested":
        now.permissions.add(str(data.get("requestId")))
    elif kind == "permission.completed":
        now.permissions.discard(str(data.get("requestId")))
    elif agent_id := text(record.get("agentId")):
        if kind == "subagent.started":
            now.subagents[agent_id] = record
        elif kind in ("subagent.completed", "subagent.failed"):
            now.subagents.pop(agent_id, None)


def _parse(line: bytes) -> dict[str, Any]:
    try:
        record = json.loads(line)
    except ValueError:
        return {}  # the last line can be half written
    return record if isinstance(record, dict) else {}


def _state(progress: _Progress | None) -> tuple[str, str]:
    if progress is None:
        return "unknown", "events.jsonl is not readable"
    if progress.permissions:
        return "waiting", "events: permission.requested without an answer"
    if progress.questions:
        return "waiting", "events: ask_user without an answer"
    if progress.last is None:
        return "unknown", "events: nothing recognized"
    return "busy" if progress.working else "idle", f"events: {progress.last}"


def _subagent(parent: Session, agent_id: str, record: dict[str, Any]) -> Session:
    data = record.get("data") or {}
    return replace(
        parent,
        id=agent_id,
        parent_id=parent.id,
        state="busy",
        state_basis="events: subagent.started without an end",
        name=text(data.get("agentDisplayName")) or text(data.get("agentName")),
        pid_shared=True,
        started_at=_parse_time(record.get("timestamp")),
    )


def _origin(arguments: Sequence[str] | None) -> str:
    if not arguments:
        return "unknown"
    # The path of the program can contain spaces ("Visual Studio Code.app").
    command = " ".join(arguments).replace("\\", "/")
    program = command.partition(" --")[0]
    if program.endswith("/copilot-runtime"):
        is_vscode = "/Visual Studio Code" in program or "/.vscode" in program
        return "vscode" if is_vscode else "server"
    if not any(part.rsplit("/", 1)[-1] in ("copilot", "copilot.exe") for part in arguments[:2]):
        return "unknown"
    if any(a in ("-p", "--prompt") or a.startswith("--prompt=") for a in arguments):
        return "print"
    return "server" if "--acp" in arguments else "terminal"


def _shared(origin: str, sessions: int) -> bool | None:
    if sessions > 1 or origin in ("vscode", "server"):
        return True
    return None if origin == "unknown" else False


def _read_flat_yaml(path: Path) -> dict[str, str]:
    """The top-level ``key: value`` lines; block values and quoting errors are left out."""
    values = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    for line in lines:
        key, colon, value = line.partition(":")
        value = value.strip()
        if not colon or not re.fullmatch(r"\w+", key) or not value or value[0] in "|>":
            continue
        if value[0] == '"':
            try:
                value = json.loads(value)
            except ValueError:
                continue
        elif value[0] == "'":
            value = value[1:-1].replace("''", "'")
        if value and value != "null":
            values[key] = value
    return values


def _parse_time(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
