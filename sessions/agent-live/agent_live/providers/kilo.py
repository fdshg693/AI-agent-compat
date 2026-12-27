"""Kilo Code: ``<state home>/kilo/session-turn/<session id>.<pid>``, one file per running turn.

Kilo creates the file when a session starts to answer and removes it at the end, in every
way of running it. After a crash it stays, so the process must be alive and older than the
file. ``kilo.db`` gives folder, name and parent.

Nothing tells an idle session that is open from a closed one, so only running sessions are
listed. An approval prompt is part of the turn and looks busy.

Not opened: ``auth.json``, the tables with messages, and the servers' API (needs a password).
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
from agent_live.providers.base import (
    Provider,
    from_epoch,
    from_ms,
    home,
    modified,
    query,
    text,
)

_TURN_FILE = re.compile(r"(ses_\w+)\.(\d+)")


class KiloProvider(Provider):
    name = "kilo"

    def __init__(self) -> None:
        super().__init__()
        self.data = _folder("AGENT_LIVE_KILO_DIR", "XDG_DATA_HOME", ".local/share")
        self.state = _folder("AGENT_LIVE_KILO_STATE_DIR", "XDG_STATE_HOME", ".local/state")

    def idle_note(self) -> str | None:
        if not (self.data / "kilo.db").is_file():
            return None
        return "kilo: idle sessions are not listed, open and closed ones look the same"

    def sessions(self) -> list[Session]:
        folder = self.state / "session-turn"
        if not folder.is_dir():
            if (self.data / "kilo.db").is_file():
                self.warn(f"running sessions cannot be detected: no folder {folder}")
            return []
        turns = []
        for path in sorted(folder.iterdir()):
            match = _TURN_FILE.fullmatch(path.name)
            began = modified(path)
            if match and began is not None:
                turns.append((match[1], int(match[2]), began))
        alive = process.probe(pid for _, pid, _ in turns)
        turns = [
            turn
            for turn in turns
            if turn[1] in alive and process.started_before(alive[turn[1]], turn[2])
        ]
        if not turns:
            return []
        rows = self._rows([session_id for session_id, _, _ in turns])
        commands = process.command_lines(pid for _, pid, _ in turns)
        top_level = Counter(
            pid for id_, pid, _ in turns if not text(rows.get(id_, {}).get("parent_id"))
        )
        found = []
        for session_id, pid, began in turns:
            row = rows.get(session_id, {})
            origin = _origin(commands.get(pid))
            parent_id = text(row.get("parent_id"))
            basis = "session-turn file (an approval prompt looks the same)"
            if alive[pid] is None:
                basis += "; process start time not checked"
            found.append(
                Session(
                    tool=self.name,
                    id=session_id,
                    state="busy",
                    state_basis=basis,
                    name=text(row.get("title")),
                    cwd=text(row.get("directory")),
                    origin=origin,
                    pid=pid,
                    pid_shared=_shared(origin, top_level[pid], parent_id),
                    parent_id=parent_id,
                    started_at=from_ms(row.get("time_created")),
                    last_activity_at=from_ms(row.get("time_updated")) or from_epoch(began),
                )
            )
        return found

    def send_action(self, session: Session) -> Action:
        return Action(False, "not supported for Kilo; send it in the window where it runs")

    def stop_action(self, session: Session) -> Action:
        return Action(False, "not supported for Kilo; stop it in the window where it runs")

    def _rows(self, ids: list[str]) -> dict[str, dict[str, Any]]:
        marks = ",".join("?" * len(ids))
        sql = f"""
            SELECT id, parent_id, directory, title, time_created, time_updated
            FROM session WHERE id IN ({marks})"""
        try:
            return {row["id"]: dict(row) for row in query(self.data / "kilo.db", sql, ids)}
        except (OSError, sqlite3.Error) as exc:
            self.warn(f"names and folders are missing, kilo.db is not readable ({exc})")
            return {}


def _folder(own: str, xdg: str, default: str) -> Path:
    if os.environ.get(own):
        return Path(os.environ[own])
    base = os.environ.get(xdg)
    return (Path(base) if base else home() / default) / "kilo"


def _origin(arguments: Sequence[str] | None) -> str:
    if not arguments:
        return "unknown"
    program = arguments[0].replace("\\", "/")
    if program.rsplit("/", 1)[-1] not in ("kilo", "kilo.exe"):
        return "unknown"
    command = next((a for a in arguments[1:] if not a.startswith("-")), None)
    if command == "serve":
        # Extension users also start this binary by hand; the extension passes --port 0.
        from_extension = "/extensions/kilocode.kilo-code-" in program
        return "vscode" if from_extension and _has_port_zero(arguments) else "server"
    if command in ("daemon", "acp", "web"):
        return "server"
    return "print" if command == "run" else "terminal"


def _has_port_zero(arguments: Sequence[str]) -> bool:
    return "--port=0" in arguments or ("--port", "0") in zip(arguments, arguments[1:], strict=False)


def _shared(origin: str, top_level: int, parent_id: str | None) -> bool | None:
    if parent_id or top_level > 1 or origin in ("vscode", "server"):
        return True
    # The terminal UI can have further sessions open that are idle and thus invisible.
    return False if origin == "print" else None
