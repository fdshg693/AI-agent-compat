"""Cline (CLI and the SDK based VS Code extension): ``<data dir>/sessions/<id>/<id>.json``.

Never tried with a real session; taken from Cline's source. The file holds the ``pid`` of the
process, and ``ended_at`` exists only while the session is over. After a crash it is missing
too, so the process must be alive and older than the last write. ``started_at`` cannot be
used for that: a resumed session keeps the original one.

The recorded ``status`` is only shown as part of the basis, the state stays ``unknown``.

The file also contains the first prompt and the system prompt. They are not used, not even
as a name. Not opened: ``*.messages.json`` (conversations), ``secrets.json``, ``settings/``.
Tasks of the older extension record no process and are left out.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from agent_live import process
from agent_live.model import NOT_VERIFIED, Session
from agent_live.providers.base import Provider, from_epoch, home, modified, text, tool_root

_ORIGINS = {"cli": "terminal", "vscode": "vscode"}


class ClineProvider(Provider):
    name = "cline"

    def __init__(self) -> None:
        super().__init__()
        self.root = tool_root("cline", home() / ".cline" / "data", "CLINE_DATA_DIR")

    def sessions(self) -> list[Session]:
        records = []
        for path in sorted((self.root / "sessions").glob("*/*.json")):
            if path.stem != path.parent.name:
                continue
            written = modified(path)
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                self.warn(f"skipped unreadable session file: {path.name}")
                continue
            if written is None or not isinstance(record, dict) or record.get("ended_at"):
                continue
            if type(record.get("pid")) is int and record["pid"] > 0:
                records.append((path.stem, record, written))
        alive = process.probe(record["pid"] for _, record, _ in records)
        return [
            _to_session(session_id, record, written)
            for session_id, record, written in records
            if record["pid"] in alive and process.started_before(alive[record["pid"]], written)
        ]


def _to_session(session_id: str, record: dict[str, Any], written: float) -> Session:
    metadata = record.get("metadata")
    source = text(record.get("source"))
    return Session(
        tool="cline",
        id=session_id,
        state="unknown",
        state_basis=f"no ended_at and its process is alive; recorded status: "
        f"{text(record.get('status')) or 'none'} (not verified)",
        name=text(metadata.get("title")) if isinstance(metadata, dict) else None,
        cwd=text(record.get("cwd")),
        origin=_ORIGINS.get(source, source) if source else "unknown",
        pid=record["pid"],
        pid_shared=None,
        started_at=_parse_time(record.get("started_at")),
        last_activity_at=from_epoch(written),
        stop=NOT_VERIFIED,
        send=NOT_VERIFIED,
    )


def _parse_time(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
