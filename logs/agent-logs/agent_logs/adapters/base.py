"""Adapter contract.

Each adapter reads one tool's local logs read-only and yields normalized objects:

- ``detect()``: every storage location it knows (exists or not) as ``SourceInfo``.
- ``iter_sessions(filters)``: ``Session`` objects. Adapters MAY use ``filters`` to skip
  work early (e.g. file mtime < ``filters.since``) but need not apply them exactly;
  ``query.filter_sessions`` applies all filters afterwards. Session token/cost totals
  must already be de-duplicated (prefer the tool's own cumulative values).
- ``Session.origin``: set it with ``set_origin``. Map only values whose meaning was checked;
  an unknown value is passed on as recorded, and a missing one stays ``None``. When
  ``Session.source`` does not tell that a session is a subagent, set ``Session.child``.
- ``parent_session(session)``: the parent of a subagent, with at least ``id``, ``parent_id``,
  ``source`` / ``child`` and the origin. Asked only when ``iter_sessions`` has not returned
  the parent (yet), so it must not depend on the filters.
- ``iter_events(session)``: ``Event`` objects in chronological order for a session
  returned by ``iter_sessions``. Tokens on events are counted once per model response.
- ``iter_activities(session)``: ``Activity`` objects (any order), one per use of a skill,
  subagent or hook. ``activity_kinds`` declares the kinds it can report; a kind left out
  means "not supported", which is not the same as no uses. A kind the tool records only in
  part is declared too, with the missing part in ``activity_gaps``. Set ``Activity.key`` to
  something a forked copy shares with its original. Never keep hook output or input.
- ``iter_tool_events(session)``: like ``iter_events``, with ``Event.ok`` set where the log
  tells whether a tool call worked: on the ``tool_result``, or on the ``tool_call`` when one
  record holds both (never on both). A call refused by a person, a rule or a hook did not
  fail: leave it ``None``. Override it only when finding the outcome needs extra reading.
- ``iter_skill_candidates(session)``: ``(name, time)`` of every skill offered to the model.
  Set ``lists_skill_candidates`` when the tool records them.

Rules: never open credential files, never write, never follow links, keep going on
per-file errors (``self.warn``) instead of raising. Name the file or session in ``self.warn``:
``push`` does not replace a stored session by one that was read with a warning.
"""

from __future__ import annotations

import hashlib
import sys
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any

from agent_logs.model import Activity, Event, Filters, Session, SourceInfo
from agent_logs.timeutil import parse_ts


@dataclass
class RecordTally:
    messages: int = 0
    tool_calls: int = 0
    first_user: str | None = None


def tally_records(
    session: Session, records: Iterable[tuple[dict[str, Any], Event | None]]
) -> RecordTally:
    """Update ``session`` start / end times from ``records`` and count messages and tool calls."""
    tally = RecordTally()
    for rec, ev in records:
        ts = parse_ts(rec.get("timestamp"))
        if ts:
            session.started_at = (
                ts if session.started_at is None or ts < session.started_at else session.started_at
            )
            session.ended_at = (
                ts if session.ended_at is None or ts > session.ended_at else session.ended_at
            )
        if ev is None:
            continue
        if ev.kind == "message" and ev.role in ("user", "assistant"):
            tally.messages += 1
            if ev.role == "user" and tally.first_user is None and ev.text:
                tally.first_user = ev.text
        elif ev.kind == "tool_call":
            tally.tool_calls += 1
    return tally


def set_origin(session: Session, values: Iterable[Any], known: Mapping[str, str | None]) -> None:
    """Set the origin from recorded ``values`` (in order; the first one decides)."""
    raw = list(dict.fromkeys(str(v) for v in values if v))
    session.origin_raw = raw or None
    session.origins = list(dict.fromkeys(o for v in raw if (o := known.get(v, v))))
    session.origin = session.origins[0] if session.origins else None


def derive_origin(session: Session, origin: str | None) -> None:
    """Set an origin that follows from where the session was found, not from a value in it."""
    session.origin = origin
    session.origins = [origin] if origin else []


EXTRA_NOTE = "root named in tags.jsonl"  # SourceInfo.note of an extra root


def error_reason(error: BaseException) -> str:
    """The kind of an error, without its text."""
    reason = type(error).__name__
    if isinstance(error, OSError) and error.strerror:
        return f"{reason}: {error.strerror}"
    # The code of a sqlite error, the module of a failed import.
    name = getattr(error, "sqlite_errorname", None)
    if isinstance(error, ImportError):
        name = error.name
    return f"{reason}: {name}" if name else reason


class ReadWarning(str):
    """The text shown to the user, with what ``push`` needs to know about it.

    ``kind`` and ``file`` (or ``session``) identify a warning a person has accepted, so do not
    rename a kind. ``index`` is a file shared by many sessions, such as a database of titles:
    every session of the adapter may be incomplete then. ``broken-line`` is a flaw at a place
    named in the text, that stays the same while the rest of the file grows."""

    kind: str
    file: str | None
    session: str | None
    tool: str
    hint: str  # what to do about it, shown whatever the error is
    error: BaseException | None  # the one being handled when the warning was made

    def __new__(
        cls,
        text: str,
        kind: str,
        file: object = None,
        session: str | None = None,
        *,
        tool: str = "",
        hint: str = "",
    ):
        self = super().__new__(cls, text)
        self.kind, self.session, self.tool, self.hint = kind, session, tool, hint
        self.file = None if file is None else str(file)
        self.error = sys.exc_info()[1]
        return self

    @property
    def safe(self) -> str:
        """Without the text of the error, which can quote the log (sqlite does). The only form
        to show; the full text is for ``signature``."""
        hint = f"; {self.hint}" if self.hint else ""
        if self.error is None:
            return f"{self}{hint}"
        tool = f"{self.tool}: " if self.tool else ""
        where = self.file or self.session or "all sessions"
        return f"{tool}{self.kind}: {where}: {error_reason(self.error)}{hint}"

    @property
    def signature(self) -> str:
        """Changes when the same file gets another problem, or a new one after a repair."""
        stamp = ""
        if self.file and self.kind != "broken-line":
            try:
                st = Path(self.file).stat()
                stamp = f"{st.st_size} {st.st_mtime_ns}"
            except OSError:
                pass
        return hashlib.sha256(f"{self}\0{stamp}".encode("utf-8", "replace")).hexdigest()[:16]

    @property
    def key(self) -> tuple[str, str]:
        return self.kind, self.file or self.session or ""


class Adapter:
    name: str = ""
    env_var: str = ""  # AGENT_LOGS_<TOOL>_DIR
    activity_kinds: tuple[str, ...] = ()  # kinds iter_activities can report
    # kind -> what is missing, for a kind that can be read only in part (shown to the user)
    activity_gaps: dict[str, str] = {}
    lists_skill_candidates: bool = False  # iter_skill_candidates is supported
    mcp_tool_names: bool = False  # MCP tools are recorded as mcp__<server>__<tool>
    # Activity.tokens_total of a subagent covers its whole run, so it can stand in for a
    # child session that does not exist or is not known.
    subagent_totals: bool = False
    # Recorded value -> origin, for a tool that can record several in one session: a stored
    # session has only the recorded values of the later ones.
    origin_names: Mapping[str, str | None] = MappingProxyType({})
    is_copy: bool = False  # reads what ``pull`` got, not the logs of a tool (archive.py)
    device: str | None = None  # the one the sessions ran on, set by the caller when it matters
    # Session id -> tags, set by the caller (see tags.py). Adapters do not use it.
    tags: Mapping[str, dict[str, str]] = MappingProxyType({})
    # The adapter can read a home other than the usual one: root() returns ``extra_root`` when
    # it is set, and every other file is then looked up under it too, whatever the environment.
    reads_extra_roots: bool = False
    extra_root: Path | None = None  # set by adapters.with_extra_roots

    def __init__(self) -> None:
        self.warnings: list[ReadWarning] = []

    def warn(
        self,
        message: str,
        *,
        kind: str = "read",
        file: str | Path | None = None,
        session: str | None = None,
        hint: str = "",
    ) -> None:
        tool = f"{self.name} ({self.extra_root})" if self.extra_root else self.name
        self.warnings.append(
            ReadWarning(f"{tool}: {message}", kind, file, session, tool=tool, hint=hint)
        )

    def root(self) -> Path:
        raise NotImplementedError

    def places(self) -> list[Path]:
        """The folders or databases that hold the sessions, whether they exist or not. ``push``
        reads everything again when one appears, and warns when one cannot be opened."""
        raise NotImplementedError

    def detect(self) -> list[SourceInfo]:
        raise NotImplementedError

    def detect_extra(self) -> SourceInfo:
        """One row for ``extra_root``: there can be many, and one may be gone."""
        rows = [r for r in self.detect() if r.count is not None]
        notes = dict.fromkeys(n for r in rows if r.note for n in r.note.split("; "))
        return SourceInfo(
            self.name,
            "extra",
            str(self.extra_root),
            self.extra_root.is_dir(),
            sum(r.count for r in rows),
            max((r.last_modified for r in rows if r.last_modified), default=None),
            note="; ".join(notes),
        )

    def iter_sessions(self, filters: Filters) -> Iterator[Session]:
        raise NotImplementedError

    def preference(self, session: Session) -> tuple:
        """Which one to use of several sessions with the same id and end: the largest."""
        return (2,)

    def parent_session(self, session: Session) -> Session | None:
        return None

    def iter_events(self, session: Session) -> Iterator[Event]:
        raise NotImplementedError

    def iter_tool_events(self, session: Session) -> Iterator[Event]:
        return self.iter_events(session)

    def iter_activities(self, session: Session) -> Iterator[Activity]:
        return iter(())

    def iter_skill_candidates(self, session: Session) -> Iterator[tuple[str, datetime | None]]:
        return iter(())
