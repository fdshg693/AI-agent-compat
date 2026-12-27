"""OpenAI Codex: the locks in ``<codex home>/thread-writer-locks/<thread id>.lock``.

A thread is open while a process holds its lock. The files themselves stay behind after a
crash, so their existence says nothing. Which process holds the lock tells how the thread
was started; the ``threads`` table of ``state_5.sqlite`` gives folder, name and parent.

State: the last ``task_started`` / ``task_complete`` / ``turn_aborted`` of the rollout. The
file is searched from its end for these records only, the conversation is not parsed.
Approval prompts leave no record, so a thread waiting for one looks busy.

Stopping: a signal, only for ``codex`` in a terminal and ``codex exec`` with no other thread
in the process. In a terminal Codex ends at once and leaves its running commands behind.
While the app server daemon runs, most terminals only show a thread that lives in the daemon:
its lock, and so its origin here, is the server's.

Not opened: ``auth.json``, and the app server's socket.
"""

from __future__ import annotations

import os
import re
import sqlite3
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from agent_live import process
from agent_live.model import Action, Session
from agent_live.providers import registry
from agent_live.providers.base import (
    Provider,
    from_epoch,
    from_ms,
    home,
    modified,
    query,
    shell_command,
    signal_action,
    text,
    tool_root,
)

_BLOCK_BYTES = 1 << 20
# Quotes inside conversation text are escaped, so this cannot match there.
_TURN = re.compile(rb'"payload":\{"type":"(task_started|task_complete|turn_aborted)"')
_TURN_MAX_BYTES = 64
_VALUE_OPTIONS = frozenset(
    "-c --config --enable --disable --remote --remote-auth-token-env --env -i --image -m --model "
    "--local-provider -p --profile -s --sandbox -C --cd --add-dir -a --ask-for-approval".split()
)
_SUBCOMMANDS = {"exec": "print", "e": "print", "review": "print", "app-server": "server"}
_SHARING_ORIGINS = ("server", "vscode")
_NOT_STOPPABLE = {
    "vscode": "the extension cannot be told from outside; use the stop button in its panel",
    "server": "it runs in the Codex app server, which is not supported; "
    "interrupt it in the terminal or app that shows it",
}


class CodexProvider(Provider):
    name = "codex"

    def __init__(self) -> None:
        super().__init__()
        self.root = tool_root("codex", home() / ".codex", "CODEX_HOME")

    def sessions(self) -> list[Session]:
        files = {
            path: path.stem
            for path in sorted((self.root / "thread-writer-locks").glob("*.lock"))
            if not path.name.startswith(".")
        }
        if not files:
            return []
        locks = process.held_locks(files)
        if locks is None:
            self.warn(
                "open threads cannot be detected on this operating system; "
                "only those recorded by the agent_sessions hook are listed"
            )
            return registry.open_sessions(self.name, self.warn)
        holders = {files[path]: pid for path, pid in locks.items()}
        if not holders:
            return []
        rows = self._threads(list(holders))
        parents = {thread_id: _parent(row) for thread_id, row in rows.items()}
        # Threads without a row count as sessions: better to call a process shared.
        top_level = Counter(pid for id_, pid in holders.items() if pid and not parents.get(id_))
        commands = process.command_lines(pid for pid in holders.values() if pid)
        found = []
        for thread_id, pid in holders.items():
            row = rows.get(thread_id, {})
            rollout = self._rollout(thread_id, row)
            if rollout is None:
                continue  # an empty screen: locked, but nothing has been sent yet
            state, basis = _state(rollout)
            origin = _origin(commands.get(pid)) if pid else "unknown"
            parent_id = parents.get(thread_id)
            found.append(
                Session(
                    tool=self.name,
                    id=thread_id,
                    state=state,
                    state_basis=basis,
                    name=text(row.get("name")),
                    cwd=text(row.get("cwd")),
                    origin=origin,
                    pid=pid,
                    pid_shared=_shared(origin, top_level[pid], parent_id) if pid else None,
                    parent_id=parent_id,
                    started_at=from_ms(row.get("created_at_ms")),
                    last_activity_at=from_epoch(modified(rollout)),
                )
            )
        return found

    def stop_action(self, session: Session) -> Action:
        return signal_action(session, ("terminal", "print"), _NOT_STOPPABLE)

    def after_stop(self, session: Session) -> list[str]:
        return [f"continue: {shell_command(session.cwd, 'codex', 'resume', session.id)}"]

    def _threads(self, ids: list[str]) -> dict[str, dict[str, Any]]:
        native = os.environ.get("CODEX_SQLITE_HOME")
        moved = native and not os.environ.get("AGENT_LIVE_CODEX_DIR")
        path = (Path(native) if native and moved else self.root) / "state_5.sqlite"
        marks = ",".join("?" * len(ids))
        # An unnamed thread has its first message as title: that is conversation text.
        sql = f"""
            SELECT t.id, t.rollout_path, t.cwd, t.created_at_ms, e.parent_thread_id AS parent,
                   coalesce(nullif(t.name, ''),
                            CASE WHEN t.title <> t.first_user_message THEN t.title END) AS name
            FROM threads t LEFT JOIN thread_spawn_edges e ON e.child_thread_id = t.id
            WHERE t.id IN ({marks})"""
        try:
            return {row["id"]: dict(row) for row in query(path, sql, ids)}
        except (OSError, sqlite3.Error) as exc:
            self.warn(f"names and folders are missing, {path.name} is not readable ({exc})")
            return {}

    def _rollout(self, thread_id: str, row: dict[str, Any]) -> Path | None:
        recorded = text(row.get("rollout_path"))
        if recorded:
            return Path(recorded) if os.path.isfile(recorded) else None
        # <year>/<month>/<day>/rollout-<time>-<thread id>.jsonl
        matches = (self.root / "sessions").glob(f"*/*/*/rollout-*-{thread_id}.jsonl")
        return max(matches, default=None)


def _parent(row: dict[str, Any]) -> str | None:
    return text(row.get("parent"))


def _state(rollout: Path) -> tuple[str, str]:
    try:
        last = _last_turn_record(rollout)
    except OSError as exc:
        return "unknown", f"the rollout is not readable ({type(exc).__name__})"
    if last is None:
        return "unknown", "no turn recorded in the rollout"
    if last == "task_started":
        return "busy", "rollout: task_started (an approval prompt looks the same)"
    return "idle", f"rollout: {last}"


def _last_turn_record(path: Path) -> str | None:
    with open(path, "rb") as file:
        end = file.seek(0, os.SEEK_END)
        following = b""
        while end > 0:
            start = max(end - _BLOCK_BYTES, 0)
            file.seek(start)
            block = file.read(end - start)
            matches = _TURN.findall(block + following)
            if matches:
                return matches[-1].decode()
            following = block[:_TURN_MAX_BYTES]
            end = start
    return None


def _origin(arguments: Sequence[str] | None) -> str:
    if not arguments:
        return "unknown"
    program = arguments[0].replace("\\", "/")
    if program.rsplit("/", 1)[-1] not in ("codex", "codex.exe"):
        return "unknown"
    kind = "terminal"  # `codex`, `codex <prompt>`, `codex resume`, `codex fork`
    skip = False
    for argument in arguments[1:]:
        if skip:
            skip = False
        elif argument in _VALUE_OPTIONS:
            skip = True
        elif not argument.startswith("-"):
            kind = _SUBCOMMANDS.get(argument, kind)
            break
    if kind == "server" and "/extensions/openai.chatgpt-" in program:
        return "vscode"
    return kind


def _shared(origin: str, top_level: int, parent_id: str | None) -> bool | None:
    if parent_id or top_level > 1 or origin in _SHARING_ORIGINS:
        return True
    return None if origin == "unknown" else False
