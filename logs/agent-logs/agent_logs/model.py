"""Normalized schema shared by every adapter.

Values an adapter cannot obtain stay ``None`` (never ``0``) so "not recorded" and
"recorded as zero" remain distinguishable. All datetimes are timezone-aware UTC.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from typing import Any

from agent_logs.timeutil import parse_ts

# Event.kind values
KINDS = (
    "message",
    "reasoning",
    "tool_call",
    "tool_result",
    "system",
    "summary",
    "usage",
    "turn_end",
    "raw",
)
# Event.role values (None when a record has no meaningful role)
ROLES = ("user", "assistant", "system", "tool")
# Activity.kind / Activity.status values
ACTIVITY_KINDS = ("skill", "subagent", "hook")
ACTIVITY_STATUSES = ("ok", "error", "blocked")
# Session.source values of a session that another session started
SUBAGENT_SOURCES = ("subagent", "workflow")


@dataclass
class Session:
    id: str
    tool: str  # adapter name: claude / cursor / cline / kilo / antigravity / codex / copilot
    source: str | None = None  # sub-system within the tool (cli, ide, vscode-legacy, subagent, ...)
    project: str | None = None  # normalized project path (see paths.normalize_path)
    cwd: str | None = None  # raw cwd as recorded
    started_at: datetime | None = None
    ended_at: datetime | None = None
    model: str | None = None  # main / last model
    title: str | None = None
    parent_id: str | None = None
    message_count: int | None = None  # user + assistant message events
    tool_call_count: int | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    tokens_cache_read: int | None = None
    tokens_cache_write: int | None = None
    cost: float | None = None  # USD
    path: str | None = None  # main file / DB the session was read from
    # Where it was started: terminal, vscode, ide, desktop, print, sdk, or the recorded value
    # when its meaning is not known. A guess: a value can be inherited from the parent process.
    origin: str | None = None
    origin_raw: list[str] | None = None  # values as recorded, in the order they appear
    tags: dict[str, str] = field(default_factory=dict)  # see tags.py; set by ``query``
    # Name of the device it ran on, None when not known. Not in ``to_dict``: a bundle has it in
    # the envelope, and one more field here would change the hash of every stored session.
    device: str | None = field(default=None, compare=False)
    # ``origin_raw`` in the vocabulary of ``origin`` (never serialized; for --origin).
    origins: list[str] = field(default_factory=list, repr=False, compare=False)
    # Set by adapters whose ``source`` does not tell a subagent (never serialized).
    child: bool = field(default=False, repr=False, compare=False)
    # The adapter that read it (never serialized; set by ``query``). Use this, not the tool
    # name, to read more of the session: one tool can have several adapters.
    adapter: Any = field(default=None, repr=False, compare=False)
    # Adapter-private locator (never serialized): whatever iter_events needs.
    ref: Any = field(default=None, repr=False, compare=False)

    @property
    def is_subagent(self) -> bool:
        """Not the same as having ``parent_id``, which can also name the origin of a fork."""
        return self.child or self.source in SUBAGENT_SOURCES

    def to_dict(self) -> dict[str, Any]:
        out = {}
        for f in fields(self):
            if f.name in _NOT_STORED:
                continue
            out[f.name] = _jsonable(getattr(self, f.name))
        return out

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Session:
        """The reverse of ``to_dict``. A value of another type is dropped, not guessed."""
        found = {}
        for f in fields(cls):
            if f.name in _NOT_STORED or d.get(f.name) is None:
                continue
            value = _typed(d[f.name], str(f.type))
            if value is not None:
                found[f.name] = value
        return cls(**found)


_NOT_STORED = ("device", "ref", "adapter", "origins", "child")


@dataclass
class Event:
    session_id: str
    tool: str
    ts: datetime | None = None
    role: str | None = None
    kind: str = "message"
    tool_name: str | None = None  # for tool_call / tool_result
    call_id: str | None = None
    text: str | None = None  # searchable text (tool_call: serialized input)
    model: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    tokens_cache_read: int | None = None
    tokens_cache_write: int | None = None
    cost: float | None = None
    # Whether the tool call worked, for ``stats``; None when not recorded or when the call was
    # refused. Never serialized: ``export`` rows must not change. See ``iter_tool_events``.
    ok: bool | None = field(default=None, repr=False)
    raw: Any = field(default=None, repr=False)  # original record; only emitted with --raw

    def to_dict(self, *, include_raw: bool = False) -> dict[str, Any]:
        d = {k: _jsonable(v) for k, v in asdict(self).items() if k not in ("raw", "ok")}
        if include_raw:
            d["raw"] = self.raw
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Event:
        """The reverse of ``to_dict``. Called for every line of a bundle, so it checks little."""
        text = d.get("text")
        return cls(
            d.get("session_id") or "",
            d.get("tool") or "",
            parse_ts(d.get("ts")),
            d.get("role"),
            d.get("kind") or "raw",
            d.get("tool_name"),
            d.get("call_id"),
            text if isinstance(text, str) else None,
            d.get("model"),
            d.get("tokens_in"),
            d.get("tokens_out"),
            d.get("tokens_cache_read"),
            d.get("tokens_cache_write"),
            d.get("cost"),
        )


@dataclass
class Activity:
    """One use of a skill, subagent or hook. Hook output, input and command lines are
    never kept here: they can hold conversation text and secrets."""

    session_id: str  # the session that used it
    tool: str
    kind: str  # see ACTIVITY_KINDS
    ts: datetime | None = None
    name: str | None = None  # skill / subagent type / hook script file name
    # skill: model, user, preload, file-read; subagent: model, workflow;
    # hook: event and target tool (PreToolUse:Bash)
    trigger: str | None = None
    status: str | None = None  # see ACTIVITY_STATUSES; None when not recorded
    duration_ms: int | None = None
    call_id: str | None = None  # the tool call that made it, or that the hook ran for
    child_id: str | None = None  # session id of the child it ran in
    tokens_total: int | None = None  # only when the tool records just a total
    evidence: str = "recorded"  # or "inferred"
    # Same for the original and its copies in forked sessions (never serialized).
    key: tuple | None = field(default=None, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        return {k: _jsonable(v) for k, v in asdict(self).items() if k != "key"}


@dataclass
class SourceInfo:
    """One storage location an adapter knows about (``agent-logs sources``)."""

    tool: str
    source: str
    path: str
    exists: bool
    count: int | None = None  # sessions / files found (None when not counted)
    last_modified: datetime | None = None
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: _jsonable(v) for k, v in asdict(self).items()}


@dataclass
class Filters:
    tools: list[str] | None = None
    since: datetime | None = None
    until: datetime | None = None
    undated: bool = False  # keep sessions without any time, whatever ``since`` says
    project: str | None = None  # case-insensitive substring of the normalized project path
    role: str | None = None
    origins: set[str] | None = None  # any of the session's origins
    tags: list[tuple[str, str | None]] | None = None  # all of them; None = any value
    devices: set[str] | None = None


def _typed(value: Any, annotation: str) -> Any:
    if annotation.startswith("datetime"):
        return parse_ts(value)
    if annotation.startswith("list"):
        return [v for v in value if isinstance(v, str)] if isinstance(value, list) else None
    if annotation.startswith("dict"):
        if not isinstance(value, dict):
            return None
        return {k: v for k, v in value.items() if isinstance(v, str)}
    if isinstance(value, bool):
        return None
    wanted = {"str": str, "int": int, "float": (int, float)}[annotation.partition(" ")[0]]
    return value if isinstance(value, wanted) else None


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat().replace("+00:00", "Z")
    return value
